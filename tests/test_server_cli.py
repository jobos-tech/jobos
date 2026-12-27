import contextlib
import http.client
import io
import json
import logging
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import retention, run, timeline
from jobos.server.archive import Archive
from jobos.server.store import Store

FFMPEG = shutil.which("ffmpeg")


class ServerCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def test_a_job_is_added_listed_and_invited_to(self):
        code, out, _ = self.run_command("server", "job", "list")
        self.assertEqual(code, 0)
        self.assertIn("No jobs yet", out)
        code, out, _ = self.run_command("server", "job", "add", "acme", "--name", "Acme Ltd")
        self.assertEqual((code, out.strip()), (0, "Added the job acme (Acme Ltd)."))
        code, out, _ = self.run_command("server", "job", "list", "--json")
        self.assertEqual([job["slug"] for job in json.loads(out)], ["acme"])

        code, out, _ = self.run_command("server", "invite", "acme", "--json")
        invite = json.loads(out)
        self.assertEqual(invite["url"], "http://127.0.0.1:8760")
        self.assertEqual(invite["command"], f"jobos client join {invite['url']} {invite['code']}")
        store = Store(run.store_path(paths.dirs()))
        self.addCleanup(store.close)
        client, _ = store.pair(invite["code"], "laptop", "linux")
        self.assertEqual(client.job, "acme")

        code, out, _ = self.run_command("server", "clients")
        self.assertIn(client.id, out)
        self.assertIn("never reported", out)
        code, out, _ = self.run_command("server", "revoke", client.id)
        self.assertEqual(code, 0)
        code, out, _ = self.run_command("server", "clients")
        self.assertIn("revoked", out)

    def test_pairings_that_ended_are_listed_after_those_in_force_with_the_day(self):
        self.run_command("server", "job", "add", "acme")
        store = Store(run.store_path(paths.dirs()))
        self.addCleanup(store.close)
        made = []
        for hour, (name, system) in enumerate((("laptop", "linux"), ("tower", "windows"),
                                               ("netbook", "linux"), ("laptop", "linux"))):
            # The list goes by the moment at which each was made. The identifiers are random, and
            # decide it for those that were made at the same moment.
            store.clock = lambda: 1773468900.0 + 3600 * hour        # 06:15:00 UTC and later
            made.append(store.pair(store.invite("acme"), name, system)[0])
        left, revoked, both, paired = made
        store.clock = lambda: 1773483300.0      # 2026-03-14 10:15:00 UTC
        store.leave(left.id)
        store.revoke(revoked.id)
        store.leave(both.id)
        store.clock = lambda: 1773483300.0 + 3 * 86400
        store.revoke(both.id)
        store.report(paired.id, {})
        day = f"{datetime.fromtimestamp(1773483300):%Y-%m-%d}"
        code, out, _ = self.run_command("server", "clients")
        lines = out.splitlines()
        self.assertEqual([line.split()[0] for line in lines],
                         [paired.id, left.id, revoked.id, both.id], "those in force come first")
        self.assertNotIn("ended", lines[0])
        self.assertTrue(lines[1].endswith(f"laptop                   ended {day} (left)"), lines)
        self.assertTrue(lines[2].endswith(f"ended {day} (revoked)"), lines[2])
        self.assertTrue(lines[3].endswith(f"ended {day} (left)"), "what ended it first")
        code, out, _ = self.run_command("server", "clients", "--json")
        self.assertEqual([(found["id"], found["left_at"], found["revoked_at"])
                          for found in json.loads(out)],
                         [(paired.id, None, None), (left.id, 1773483300.0, None),
                          (revoked.id, None, 1773483300.0),
                          (both.id, 1773483300.0, 1773483300.0 + 3 * 86400)])

    def test_what_the_records_refuse_is_one_line_and_a_failure(self):
        self.run_command("server", "job", "add", "acme")
        for words in (("server", "job", "add", "acme"), ("server", "job", "add", "Bad Name"),
                      ("server", "invite", "nowhere"), ("server", "revoke", "c_missing")):
            code, out, err = self.run_command(*words)
            self.assertEqual(code, 1, words)
            self.assertTrue(err.startswith("jobos: "), err)
            self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_the_address_given_to_clients(self):
        dirs = paths.prepare(paths.dirs())
        self.assertEqual(run.client_url(dirs), "http://127.0.0.1:8760")
        self.assertEqual(run.client_url(dirs, "192.0.2.10:9000"), "http://192.0.2.10:9000")
        self.assertRaises(ValueError, run.client_url, dirs, "[::1]:9000")
        with mock.patch("jobos.server.run.socket.gethostname", return_value="tower"):
            self.assertEqual(run.client_url(dirs, "0.0.0.0:8760"), "http://tower:8760")
        (dirs.config / "server.json").write_text(
            json.dumps({"url": "https://jobos.example.com/", "listen": "0.0.0.0:1"}))
        self.assertEqual(run.client_url(dirs), "https://jobos.example.com")
        code, out, _ = self.run_command("server", "job", "add", "acme")
        code, out, _ = self.run_command("server", "invite", "acme", "--url", "http://tower:8760/")
        self.assertIn("jobos client join http://tower:8760 ", out)

    def test_an_address_to_listen_on_is_host_and_port(self):
        self.assertEqual(run.parse_listen("127.0.0.1:8760"), ("127.0.0.1", 8760))
        self.assertRaises(ValueError, run.parse_listen, "[::1]:80")
        for bad in ("8760", "host:", ":80", "host:port", "host:70000"):
            with self.assertRaises(ValueError, msg=bad):
                run.parse_listen(bad)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_the_servers_files_are_for_their_owner_alone(self):
        self.run_command("server", "job", "add", "acme")
        dirs = paths.dirs()
        for directory in (self.home, dirs.config, dirs.data, dirs.state):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700, directory)
        token = run.owner_token(dirs)
        self.assertEqual(stat.S_IMODE((dirs.config / "owner-token").stat().st_mode), 0o600)
        self.assertEqual(run.owner_token(dirs), token, "the token is made once")


class Serving(unittest.TestCase):
    def test_the_server_runs_answers_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp}):
                dirs = paths.prepare(paths.dirs())
            stop, ready = threading.Event(), threading.Event()
            thread = threading.Thread(
                target=run.serve, args=(dirs,), kwargs={"listen": "127.0.0.1:0", "stop": stop,
                                                        "ready": ready})
            thread.start()
            try:
                self.assertTrue(ready.wait(10))
                running = json.loads((dirs.state / "server.json").read_text())
                connection = http.client.HTTPConnection("127.0.0.1", running["port"], timeout=10)
                connection.request("GET", "/v1/owner/jobs",
                                   headers={"Authorization": f"Bearer {run.owner_token(dirs)}"})
                response = connection.getresponse()
                self.assertEqual((response.status, json.loads(response.read())),
                                 (200, {"jobs": []}))
                connection.close()
            finally:
                stop.set()
                thread.join(10)
            self.assertFalse(thread.is_alive())
            self.assertFalse((dirs.state / "server.json").exists())

    def test_an_address_that_another_program_has_ends_the_server_with_one_sentence(self):
        """`jobos server run` says in one line that it cannot listen there. By then it had
        opened the records: they are closed again, and nothing says that a server runs."""
        closed = []

        class Records(Store):
            def close(self):
                closed.append(self)
                super().close()

        with tempfile.TemporaryDirectory() as tmp, socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen(1)
            taken = f"127.0.0.1:{other.getsockname()[1]}"
            out, err = io.StringIO(), io.StringIO()
            # The command sets up logging for its process, which here is the test run.
            with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp}), \
                    mock.patch.object(run, "Store", Records), \
                    mock.patch.object(logging, "basicConfig"), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["server", "run", "--listen", taken])
                said_to_run = (paths.dirs().state / "server.json").exists()
        self.assertEqual((code, out.getvalue()), (1, ""), err.getvalue())
        self.assertRegex(err.getvalue(),
                         rf"\Ajobos: the server cannot listen on {re.escape(taken)}: \S.*\n\Z")
        self.assertEqual(len(closed), 1, "the records that the server had opened")
        self.assertFalse(said_to_run)


class KeepingVideo(unittest.TestCase):
    """The setting `keep_video_days`, as the running server reads it."""

    T0 = 1773483300  # 2026-03-14 10:15:00 UTC, long ago by the server's clock

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}):
            self.dirs = paths.prepare(paths.dirs())

    def configure(self, **settings):
        (self.dirs.config / "server.json").write_text(json.dumps(settings), encoding="utf-8")

    def recorded(self):
        """An old picture and its sound in the archive. Returns the two paths."""
        store = Store(run.store_path(self.dirs))
        self.addCleanup(store.close)
        store.add_job("acme")
        client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        found = []
        for track in "va":
            name = ring.segment_name(track, self.T0)
            path = Archive(self.dirs.data).path("acme", client.id, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"recorded")
            store.record_segment(client.id, "acme", name, track, self.T0, 8, "0" * 64)
            found.append(path)
        return found

    def serve(self):
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        return stop, thread

    def test_a_running_server_deletes_the_video_that_is_older_than_the_setting_allows(self):
        picture, sound = self.recorded()
        self.configure(keep_video_days=30)
        stop, thread = self.serve()
        deadline = time.monotonic() + 10
        while picture.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(picture.exists(), "the pass at the server's start")
        self.assertTrue(sound.exists())
        stop.set()
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual([found.name for found in threading.enumerate() if found.name == "keep"],
                         [], "the pass ended with the server")

    def test_without_the_setting_a_server_keeps_everything(self):
        picture, _ = self.recorded()
        self.configure(listen="127.0.0.1:0")
        with mock.patch.object(retention, "prune", side_effect=AssertionError("a pass ran")):
            stop, thread = self.serve()
            stop.set()
            thread.join(10)
        self.assertTrue(picture.exists())

    def test_a_setting_that_is_no_number_of_days_keeps_the_server_from_starting(self):
        picture, _ = self.recorded()
        self.configure(keep_video_days="30")
        stop, refused = threading.Event(), []
        stop.set()      # a server that starts all the same ends at once

        def serve():
            try:
                run.serve(self.dirs, listen="127.0.0.1:0", stop=stop)
            except ValueError as error:
                refused.append(str(error))

        thread = threading.Thread(target=serve)
        thread.start()
        thread.join(20)
        self.assertEqual(len(refused), 1, "the server started")
        self.assertIn("keep_video_days", refused[0])
        self.assertTrue(picture.exists())
        self.assertFalse((self.dirs.state / "server.json").exists())


class WhatWasRecorded(unittest.TestCase):
    """`jobos server timeline` and `frame`, on recordings that are filed by hand."""

    T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.out = Path(tmp.name) / "out"
        self.out.mkdir()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        # In the directory for output: `frame` without `-o` writes where it is run.
        with contextlib.chdir(self.out), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def index(self, track, start, size=1_500_000, ended=None):
        name = ring.segment_name(track, start)
        self.store.record_segment(self.client.id, "acme", name, track, start, size, "0" * 64,
                                  ended=ended)
        return name

    def video(self, start, client=None, source="testsrc"):
        """An archived video segment of four seconds, 320 by 240, made here."""
        client = client or self.client
        name = ring.segment_name("v", start)
        self.store.record_segment(client.id, "acme", name, "v", start, 1_500_000, "0" * 64)
        path = Archive(self.dirs.data).path("acme", client.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"{source}=size=320x240:rate=5", "-t", "4", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "5", str(path)], check=True)

    def picture(self, *words):
        """What `jobos server frame acme` with these words writes: the exit status, the
        picture if one was written, what was printed and what was complained of."""
        target = self.out / "picture.jpg"
        target.unlink(missing_ok=True)
        code, out, err = self.run_command("server", "frame", "acme", *words, "-o", str(target))
        return code, target.read_bytes() if target.exists() else None, out, err

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_name_stands_for_a_computer_across_its_pairings(self):
        """The laptop ended its pairing and was paired anew, so the server knows it under
        two identifiers and one name."""
        self.video(self.T0, source="testsrc")
        self.store.leave(self.client.id)
        self.store.clock = lambda: time.time() + 60
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

        def said(seconds):
            return f"({datetime.fromtimestamp(seconds):%Y-%m-%d %H:%M:%S})"

        # Without a moment, the newest recording of all its pairings is meant.
        code, earlier, out, err = self.picture("--client", "laptop")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(said(self.T0), out)
        self.video(self.T0 + 3000, client=again, source="smptebars")
        code, later, out, err = self.picture("--client", "laptop")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(said(self.T0 + 3000), out)
        self.assertNotEqual(later, earlier)

        # With a moment, the pairing that recorded around it.
        for at, client in ((self.T0 + 2, self.client), (self.T0 + 3002, again)):
            code, by_name, _, err = self.picture("--client", "laptop", "--at", str(at))
            self.assertEqual((code, err), (0, ""), at)
            self.assertEqual(by_name, self.picture("--client", client.id, "--at", str(at))[1])

        # Where both recorded around one moment, only an identifier tells them apart.
        self.video(self.T0 + 5900, source="testsrc")
        self.video(self.T0 + 6000, client=again, source="smptebars")
        for words in (("--client", "laptop"), ()):
            code, written, _, err = self.picture(*words, "--at", str(self.T0 + 6002))
            self.assertEqual((code, written), (1, None), words)
            self.assertIn(self.client.id, err)
            self.assertIn(again.id, err)
            self.assertIn("--client", err)
        code, written, _, _ = self.picture("--client", again.id, "--at", str(self.T0 + 6002))
        self.assertEqual((code, written[:2]), (0, b"\xff\xd8"))
        # The newest recording is the newest, whatever else was recorded around it.
        code, newest, out, err = self.picture("--client", "laptop")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(said(self.T0 + 6000), out)
        self.assertEqual(newest, self.picture("--client", again.id)[1])

    def test_the_timeline_lists_stretches_with_the_computers_name(self):
        code, out, _ = self.run_command("server", "timeline", "acme")
        self.assertEqual((code, out.strip()), (0, "Nothing is recorded for acme yet."))
        self.index("v", self.T0)
        self.index("a", self.T0, size=40_000)
        self.index("v", self.T0 + 300)
        self.index("v", self.T0 + 3000)
        code, out, _ = self.run_command("server", "timeline", "acme")
        lines = out.splitlines()
        self.assertEqual((code, len(lines)), (0, 2))
        self.assertIn("laptop", lines[0])
        self.assertIn("3.0 MB picture, 0.0 MB sound", lines[0])
        code, out, _ = self.run_command("server", "timeline", "acme", "--json")
        self.assertEqual([(s["start"], s["end"]) for s in json.loads(out)],
                         [(self.T0, self.T0 + 600), (self.T0 + 3000, self.T0 + 3300)])
        code, _, err = self.run_command("server", "timeline", "nowhere")
        self.assertEqual(code, 1)
        self.assertIn("nowhere", err)

    def test_the_timeline_ends_a_stretch_where_the_recording_really_ended(self):
        self.index("v", self.T0, ended=self.T0 + 300)
        self.index("v", self.T0 + 300, ended=self.T0 + 530)
        code, out, _ = self.run_command("server", "timeline", "acme")
        self.assertEqual(code, 0)
        self.assertIn(f"{datetime.fromtimestamp(self.T0):%H:%M:%S} to "
                      f"{datetime.fromtimestamp(self.T0 + 530):%H:%M:%S}  ", out)
        code, out, _ = self.run_command("server", "timeline", "acme", "--json")
        self.assertEqual([(s["start"], s["end"]) for s in json.loads(out)],
                         [(self.T0, self.T0 + 530)])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_frame_is_saved_for_a_moment_or_for_the_newest_recording(self):
        self.video(self.T0)
        self.video(self.T0 + 300)
        target = self.out / "now.jpg"
        code, out, err = self.run_command("server", "frame", "acme", "-o", str(target))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(target.read_bytes()[:2], b"\xff\xd8")
        self.assertIn(str(target), out)
        newest = datetime.fromtimestamp(self.T0 + 300)
        self.assertIn(f"({newest:%Y-%m-%d %H:%M:%S})", out, "the newest recording's start")

        moment = datetime.fromtimestamp(self.T0 + 2).isoformat(timespec="seconds")
        for at in (str(self.T0 + 2), moment):
            target = self.out / f"{len(at)}.jpg"
            code, _, err = self.run_command("server", "frame", "acme", "--at", at,
                                            "--width", "160", "-o", str(target))
            self.assertEqual((code, err), (0, ""), at)
            self.assertEqual(target.read_bytes()[:2], b"\xff\xd8")

        code, _, err = self.run_command("server", "frame", "acme", "--at", str(self.T0 + 200),
                                        "-o", str(self.out / "none.jpg"))
        self.assertEqual(code, 1)
        self.assertIn("stopped", err)
        self.assertFalse((self.out / "none.jpg").exists())
        code, _, err = self.run_command("server", "frame", "acme", "--at", "teatime")
        self.assertEqual(code, 1)
        self.assertIn("not a moment", err)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_with_two_computers_recorded_the_frame_command_says_which_to_name(self):
        other, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.video(self.T0)
        self.video(self.T0, client=other)
        code, _, err = self.run_command("server", "frame", "acme", "--at", str(self.T0 + 2),
                                        "-o", str(self.out / "none.jpg"))
        self.assertEqual(code, 1)
        self.assertIn("--client", err)
        self.assertIn("laptop", err)
        self.assertIn("tower", err)
        for named in ("tower", other.id):
            target = self.out / f"{named}.jpg"
            code, _, err = self.run_command("server", "frame", "acme", "--at", str(self.T0 + 2),
                                            "--client", named, "-o", str(target))
            self.assertEqual((code, err), (0, ""), named)
            self.assertEqual(target.read_bytes()[:2], b"\xff\xd8")
        # Without a moment, the newest recording of the named computer is meant.
        self.video(self.T0 + 300)
        code, out, _ = self.run_command("server", "frame", "acme", "--client", "tower",
                                        "-o", str(self.out / "newest.jpg"))
        self.assertEqual(code, 0)
        self.assertIn(f"({datetime.fromtimestamp(self.T0):%Y-%m-%d %H:%M:%S})", out)
        code, _, err = self.run_command("server", "frame", "acme", "--client", "nobody",
                                        "-o", str(self.out / "none.jpg"))
        self.assertEqual(code, 1)
        self.assertIn("nobody", err)
        self.assertIn("tower", err)
        # A name that two computers have does not choose one of them.
        twin, _ = self.store.pair(self.store.invite("acme"), "tower", "linux")
        code, _, err = self.run_command("server", "frame", "acme", "--client", "tower",
                                        "-o", str(self.out / "none.jpg"))
        self.assertEqual(code, 1)
        self.assertIn(other.id, err)
        self.assertIn(twin.id, err)
        # That stays so when one of the two has ended its pairing: both recorded under it.
        self.store.leave(twin.id)
        code, _, err = self.run_command("server", "frame", "acme", "--client", "tower",
                                        "--at", str(self.T0 + 2), "-o", str(self.out / "one.jpg"))
        self.assertEqual(code, 1)
        self.assertIn(other.id, err)
        self.assertIn(twin.id, err)
        code, _, err = self.run_command("server", "frame", "acme", "--client", "nobody",
                                        "-o", str(self.out / "none.jpg"))
        self.assertIn("there are: laptop, tower\n", err, "each name once")

    @unittest.skipUnless(os.name == "posix", "the mode bits of a file mean nothing on Windows")
    def test_a_frame_is_written_for_its_owner_alone(self):
        """A picture of the screen is recorded content, wherever the person has it written."""
        self.index("v", self.T0)
        new, there = self.out / "new.jpg", self.out / "there.jpg"
        there.write_bytes(b"what was there before")
        there.chmod(0o664)
        with mock.patch.object(timeline, "frame", return_value=b"\xff\xd8 a picture"):
            for words in (("-o", str(new)), ("-o", str(there)), ()):
                code, _, err = self.run_command("server", "frame", "acme", *words)
                self.assertEqual((code, err), (0, ""), words)
        written = sorted(self.out.iterdir())
        self.assertEqual(len(written), 3, "the two that were named and one named by the command")
        for path in written:
            self.assertEqual(path.read_bytes(), b"\xff\xd8 a picture", path.name)
            self.assertEqual(oct(stat.S_IMODE(path.stat().st_mode)), "0o600", path.name)

    def test_a_frame_that_is_no_longer_kept_is_refused_with_the_setting(self):
        self.index("v", self.T0)
        retention.prune(self.store, Archive(self.dirs.data), 1, self.T0 + 3 * 86400)
        for words in (("--at", str(self.T0 + 2)), ()):
            code, _, err = self.run_command("server", "frame", "acme", *words)
            self.assertEqual(code, 1)
            self.assertIn("no longer kept", err)
            self.assertIn("keep_video_days", err)
        self.assertEqual(list(self.out.iterdir()), [])
        code, out, _ = self.run_command("server", "timeline", "acme")
        self.assertEqual((code, len(out.splitlines())), (0, 1), "the stretch is still listed")

    def test_a_frame_of_a_job_without_recordings_is_refused_plainly(self):
        code, _, err = self.run_command("server", "frame", "acme")
        self.assertEqual(code, 1)
        self.assertIn("nothing is recorded", err)


if __name__ == "__main__":
    unittest.main()
