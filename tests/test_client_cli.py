import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client import run as client_run
from jobos.client.api import Refused
from jobos.server import run as server_run
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC


class TwoComputers(unittest.TestCase):
    """A server and a client on this machine, each with its own JOBOS_HOME, driven through the
    command line as a person would."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server_home = Path(tmp.name) / "server"
        self.client_home = Path(tmp.name) / "client"
        with self.at(self.server_home):
            self.server_dirs = paths.prepare(paths.dirs())
        with self.at(self.client_home):
            self.client_dirs = paths.prepare(paths.dirs())

        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=server_run.serve, args=(self.server_dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        running = json.loads((self.server_dirs.state / "server.json").read_text())
        self.url = f"http://127.0.0.1:{running['port']}"

    def at(self, home):
        return mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)})

    def command(self, home, *words):
        out, err = io.StringIO(), io.StringIO()
        with self.at(home), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def server(self, *words):
        return self.command(self.server_home, "server", *words)

    def client(self, *words):
        return self.command(self.client_home, "client", *words)

    def join(self, job="acme"):
        self.server("job", "add", job, "--name", "Acme Ltd")
        _, out, _ = self.server("invite", job, "--url", self.url, "--json")
        invite = json.loads(out)
        return self.command(self.client_home, *invite["command"].split()[1:], "--name", "laptop")

    def record(self, track, start, size=2000):
        root = pairing.ring_dir(self.client_dirs)
        root.mkdir(parents=True, exist_ok=True)
        name = ring.segment_name(track, start)
        (root / name).write_bytes(os.urandom(size))
        os.utime(root / name, (start + ring.PERIOD, start + ring.PERIOD))
        return name

    def test_join_record_upload_status_leave(self):
        code, out, err = self.join()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("now records for Acme Ltd", out)
        self.assertTrue(pairing.paired_flag(self.client_dirs).exists())

        names = [self.record("v", T0), self.record("a", T0), self.record("v", T0 + 300)]
        originals = {n: (pairing.ring_dir(self.client_dirs) / n).read_bytes() for n in names}
        code, out, err = self.client("upload", "--once")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Sent 3 recordings", out)

        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        [paired] = store.clients()
        self.assertEqual((paired.name, paired.job), ("laptop", "acme"))
        archive = Archive(self.server_dirs.data)
        for name, original in originals.items():
            self.assertEqual(archive.path("acme", paired.id, name).read_bytes(), original)
        self.assertEqual(paired.status["ring"]["segments"], 2,
                         "the older picture segment left the ring; the newest of each track stays")
        self.assertEqual(paired.status["waiting"], 0)

        code, out, _ = self.client("status")
        self.assertIn(f"Paired with {self.url}, recording for Acme Ltd.", out)
        self.assertIn("2 recordings", out)
        code, out, _ = self.client("status", "--json")
        shown = json.loads(out)
        self.assertEqual(shown["pairing"]["job"]["slug"], "acme")
        self.assertNotIn("token", out)

        code, out, _ = self.server("clients")
        self.assertIn("laptop", out)
        self.assertRegex(out, r"reported \d+ s ago")

        code, out, _ = self.client("leave")
        self.assertIn("no longer records for Acme Ltd", out)
        self.assertIn("2 recordings", out)
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        code, out, _ = self.client("leave", "--delete-recordings")
        self.assertIn("was not paired", out)
        self.assertEqual(ring.list_segments(pairing.ring_dir(self.client_dirs)), [])

    def test_joining_can_fail_in_ways_a_person_understands(self):
        self.server("job", "add", "acme")
        code, _, err = self.client("join", self.url, "AAAA-AAAA-AAAA")
        self.assertEqual(code, 1)
        self.assertIn("pairing code", err)
        code, _, err = self.client("join", "http://127.0.0.1:9", "AAAA-AAAA-AAAA")
        self.assertEqual(code, 1)
        self.assertIn("did not answer", err)
        code, _, err = self.client("join", "tower", "AAAA-AAAA-AAAA")
        self.assertEqual(code, 1)
        self.assertIn("address", err)
        self.assertIsNone(pairing.load(self.client_dirs))

        self.assertEqual(self.join()[0], 0)
        code, _, err = self.join("beta")
        self.assertEqual(code, 1)
        self.assertIn("jobos client leave", err)
        self.assertEqual(pairing.load(self.client_dirs).job["slug"], "acme")

    def test_pause_and_resume_set_the_flag_the_recorder_watches(self):
        flag = pairing.paused_flag(self.client_dirs)
        self.assertEqual(self.client("pause")[0], 0)
        self.assertTrue(flag.exists())
        self.assertIn("paused", self.client("status")[1])
        self.assertEqual(self.client("resume")[0], 0)
        self.assertFalse(flag.exists())
        self.assertEqual(self.client("resume")[0], 0, "resuming twice is not an error")

    def test_upload_once_needs_a_pairing_and_a_reachable_server(self):
        code, _, err = self.client("upload", "--once")
        self.assertEqual(code, 1)
        self.assertIn("not paired", err)

    def test_the_loop_delivers_then_obeys_a_revocation(self):
        stop = threading.Event()
        with mock.patch.object(client_run, "_WAITS", (0.05,) * 5):
            loop = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                    kwargs={"interval": 0.05, "report_every": 0.0})
            loop.start()
            self.addCleanup(loop.join, 10)
            self.addCleanup(stop.set)

            time.sleep(0.2)                       # running unpaired: it waits
            self.assertEqual(self.join()[0], 0)   # pairing needs no restart of the loop
            name = self.record("v", T0)
            store = Store(server_run.store_path(self.server_dirs))
            self.addCleanup(store.close)
            self.wait_for(lambda: store.segments("acme"))
            [paired] = store.clients()
            self.assertEqual(store.segments("acme")[0]["name"], name)
            self.wait_for(lambda: store.client(paired.id).status)

            with self.assertLogs("jobos.client", level="WARNING") as logged:
                store.revoke(paired.id)
                self.wait_for(lambda: pairing.load(self.client_dirs) is None)
            self.assertIn("ended this computer's pairing", logged.output[0])
            self.assertFalse(pairing.paired_flag(self.client_dirs).exists())

    def test_the_loop_outlives_a_file_it_could_not_touch(self):
        self.assertEqual(self.join()[0], 0)
        name = self.record("v", T0)
        real, refusals = client_run.Uploader.run_once, []

        def run_once(uploader, **more):
            if not refusals:
                refusals.append(1)
                raise PermissionError(13, "in use")
            return real(uploader, **more)

        stop = threading.Event()
        with mock.patch.object(client_run, "_WAITS", (0.05,) * 5), \
                mock.patch.object(client_run.Uploader, "run_once", run_once), \
                self.assertLogs("jobos.client", level="WARNING") as logged:
            loop = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                    kwargs={"interval": 0.05, "report_every": 0.0})
            loop.start()
            self.addCleanup(loop.join, 10)
            self.addCleanup(stop.set)
            store = Store(server_run.store_path(self.server_dirs))
            self.addCleanup(store.close)
            self.wait_for(lambda: store.segments("acme"))
        self.assertEqual(store.segments("acme")[0]["name"], name)
        self.assertIn("in use", logged.output[0])

    def test_a_refusal_that_is_no_revocation_keeps_the_pairing(self):
        self.assertEqual(self.join()[0], 0)
        name = self.record("v", T0)
        real, refusals = client_run.Uploader.run_once, []

        def run_once(uploader, **more):
            if not refusals:
                refusals.append(1)
                raise Refused(507, {"error": "storage", "message": "the server could not store"})
            return real(uploader, **more)

        stop = threading.Event()
        with mock.patch.object(client_run, "_WAITS", (0.05,) * 5), \
                mock.patch.object(client_run.Uploader, "run_once", run_once), \
                self.assertLogs("jobos.client", level="WARNING") as logged:
            loop = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                    kwargs={"interval": 0.05, "report_every": 0.0})
            loop.start()
            self.addCleanup(loop.join, 10)
            self.addCleanup(stop.set)
            store = Store(server_run.store_path(self.server_dirs))
            self.addCleanup(store.close)
            self.wait_for(lambda: store.segments("acme"))
        self.assertEqual(store.segments("acme")[0]["name"], name)
        self.assertIn("the server refused", logged.output[0])
        self.assertIsNotNone(pairing.load(self.client_dirs))
        self.assertTrue(pairing.paired_flag(self.client_dirs).exists())

    def wait_for(self, condition, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail("the condition did not come true in time")


class Sizes(unittest.TestCase):
    def test_sizes_are_shown_in_a_readable_unit(self):
        shown = [client_cli._size(n) for n in (0, 999, 1000, 1_500_000, 2_300_000_000)]
        self.assertEqual(shown, ["0 bytes", "999 bytes", "1.0 KB", "1.5 MB", "2.3 GB"])


if __name__ == "__main__":
    unittest.main()
