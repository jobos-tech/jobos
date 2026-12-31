import contextlib
import dataclasses
import errno
import io
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, autostart, cli, files, paths, ring
from jobos.client import api as client_api
from jobos.client import cli as client_cli
from jobos.client import deletions, dialog, leave_out_cli, pairing, plasma
from jobos.client import run as client_run
from jobos.client.api import Refused, Unreachable
from jobos.client.recorder import (AlreadyRunning, gnome_extension, helper_environment, linux,
                                   windows)
from jobos.server import run as server_run
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
NOT_TOLD = ("The server could not be told, so it still lists this computer as paired; `jobos "
            "server revoke {}` ends the pairing there.")
NOT_KNOWN = "The server no longer knows this computer: the pairing had already ended there."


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

        # `jobos client status` asks whether an entry starts the recorder at login, which
        # is a question to the system that runs the tests. A stand-in answers it: no entry,
        # unless a test says otherwise.
        self.entry, self.off, self.asked = False, False, []
        asks = mock.patch.object(autostart, "status", self.autostart_status)
        asks.start()
        self.addCleanup(asks.stop)
        # Nor does it tell of a start that failed (`tests/test_recorder_unheard.py`).
        self.enterContext(mock.patch.object(autostart, "unheard", lambda role: ""))

        # `jobos client leave` has the ring delivered before it ends the pairing. The tests
        # here leave with recordings that no server has, as a computer does whose server
        # takes nothing in that time. The delivery has its tests in `test_repairs5_leave`.
        undelivered = mock.patch.object(client_cli, "_deliver_the_last", lambda dirs: False)
        undelivered.start()
        self.addCleanup(undelivered.stop)

        # The recordings of the tests began on a day in the past. The computer was paired before
        # it made them, and sends none that is older than its pairing.
        paired = types.SimpleNamespace(time=lambda: T0 - 86400)
        self.enterContext(mock.patch.object(pairing, "time", paired))

        # `jobos client run` sets up logging for its process. Here that process is the test
        # run, so what one test set up is taken down again before the next.
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        self.addCleanup(root.setLevel, level)
        self.addCleanup(lambda: [root.removeHandler(handler) for handler in root.handlers[:]
                                 if handler not in handlers])

    def autostart_status(self, role):
        """The stand-in for `autostart.status`: whether `self.entry` says that the entry is
        installed, or what it says the asking fails with, and whether `self.off` says that it is
        switched off in the system's settings."""
        self.asked.append(role)
        if isinstance(self.entry, Exception):
            raise self.entry
        return {"installed": self.entry, "starts": self.entry and not self.off, "running": None,
                "how": "the stand-in's entry", "detail": "The entry says this.\nAnd this."}

    def assertNoComplaint(self, err):
        """The log goes to the terminal with the errors; no line there is one."""
        self.assertNotIn("jobos:", err)
        self.assertNotIn("Traceback", err)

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
        (root / name).write_bytes(ring.CLUSTER + os.urandom(size - len(ring.CLUSTER)))
        os.utime(root / name, (start + ring.PERIOD, start + ring.PERIOD))
        return name

    def test_join_record_upload_status_leave(self):
        code, out, err = self.join()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("This computer is paired for Acme Ltd: what it records goes to "
                      f"{self.url}.\n", out)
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
        self.assertIn("2 recordings (", out)
        code, out, _ = self.client("status", "--json")
        shown = json.loads(out)
        self.assertEqual(shown["pairing"]["job"]["slug"], "acme")
        self.assertNotIn("token", out)

        code, out, _ = self.server("clients")
        self.assertIn("laptop", out)
        self.assertRegex(out, r"reported \d+ s ago")

        unsent = self.record("a", T0 + 300)
        self.assertEqual([segment.name for segment in client_run.unsent(self.client_dirs)],
                         [unsent], "the two that stay in the ring as its newest are delivered")
        code, out, _ = self.client("leave")
        self.assertIn("no longer records for Acme Ltd", out)
        self.assertIn("1 recording (2.0 KB) that was not sent is still in", out)
        self.assertEqual([s.name for s in ring.list_segments(pairing.ring_dir(self.client_dirs))],
                         [unsent], "what the server has is not kept on this computer")
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        code, out, _ = self.client("leave", "--delete-recordings")
        self.assertIn("was not paired", out)
        self.assertEqual(ring.list_segments(pairing.ring_dir(self.client_dirs)), [])

    def paired_on_the_server(self):
        """The server's record of the one computer that was paired."""
        store = Store(server_run.store_path(self.server_dirs))
        try:
            [paired] = store.clients()
        finally:
            store.close()
        return paired

    def test_leaving_ends_the_pairing_on_the_server_too(self):
        self.assertEqual(self.join()[0], 0)
        self.assertIsNone(self.paired_on_the_server().ended_at)
        code, out, err = self.client("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "This computer no longer records for Acme Ltd.\n",
                         "and not a word of a server that took note")
        self.assertIsNotNone(self.paired_on_the_server().left_at)
        self.assertRegex(self.server("clients")[1], r"laptop +ended \d{4}-\d\d-\d\d \(left\)")
        # Paired again, the computer is listed once as paired and once as it was.
        self.assertEqual(self.join()[0], 0)
        lines = self.server("clients")[1].splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("never reported", lines[0])
        self.assertIn("(left)", lines[1])
        code, out, _ = self.client("leave")
        code, out, _ = self.client("leave")
        self.assertEqual((code, out.strip()), (0, "This computer was not paired."))

    def test_a_paired_computer_is_told_first_what_leaving_does_with_its_recordings(self):
        """Somebody who wants to pair it anew can have wanted them deleted."""
        self.assertEqual(self.join()[0], 0)
        refused = (f"jobos: this computer is paired with {self.url} for Acme Ltd. Run `jobos "
                   "client leave` first to pair it anew.")
        self.assertEqual(self.join(), (1, "", f"{refused}\n"))
        for track, number, them in (("v", "1 recording (2.0 KB)", "it"),
                                    ("a", "2 recordings (4.0 KB)", "them")):
            self.record(track, T0)
            self.assertEqual(self.join(), (1, "", (
                f"{refused} That offers the server {number} that it does not have yet. `jobos "
                f"client leave --delete-recordings` deletes {them} instead.\n")))
        # Which of them a deletion holds back cannot be told then. Leaving says so.
        deletions.deletions_file(self.client_dirs).write_text("no list")
        self.assertEqual(self.join(), (1, "", f"{refused}\n"))

    def test_a_server_that_cannot_be_told_does_not_keep_the_computer_from_leaving(self):
        self.assertEqual(self.join()[0], 0)
        known = pairing.load(self.client_dirs)
        # Nothing listens at this address.
        pairing.save(self.client_dirs, dataclasses.replace(known, server="http://127.0.0.1:9"))
        code, out, err = self.client("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(),
                         ["This computer no longer records for Acme Ltd.",
                          NOT_TOLD.format(known.client)])
        self.assertEqual(NOT_TOLD.count("."), 1, "one sentence")
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        self.assertIsNone(self.paired_on_the_server().ended_at)

    def test_what_a_server_calls_the_computer_is_one_word_of_the_line(self):
        """The line is typed at the server, and the name came from a server."""
        said = client_cli._the_server(client_api.NOT_TOLD, "c_1; touch x")
        self.assertEqual(said, NOT_TOLD.format("'c_1; touch x'"))

    def test_a_server_that_does_not_know_the_computer_is_not_said_to_list_it(self):
        """The server answers, and says that it does not know the token. It lists no pairing
        that `jobos server revoke` could end."""
        self.assertEqual(self.join()[0], 0)
        known = pairing.load(self.client_dirs)
        pairing.save(self.client_dirs, dataclasses.replace(known, token="not-the-token"))
        code, out, err = self.client("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(),
                         ["This computer no longer records for Acme Ltd.", NOT_KNOWN])
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        self.assertIsNone(self.paired_on_the_server().ended_at,
                          "the pairing of the token that the server knows is not touched")

    def test_a_pairing_the_server_ended_already_is_left_without_a_word_about_the_server(self):
        self.assertEqual(self.join()[0], 0)
        self.assertEqual(self.server("revoke", self.paired_on_the_server().id)[0], 0)
        code, out, err = self.client("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "This computer no longer records for Acme Ltd.\n")
        self.assertIsNone(self.paired_on_the_server().left_at)

    def set_aside(self):
        """The recordings that were set aside, by name."""
        return {path.name: path
                for path in (self.client_dirs.data / "set-aside").rglob("*.mkv")}

    def test_a_recording_made_for_one_job_is_never_sent_for_another(self):
        self.assertEqual(self.join("acme")[0], 0)
        sent = [self.record("v", T0), self.record("v", T0 + 300)]
        self.assertIn("Sent 2 recordings", self.client("upload", "--once")[1])
        unsent = self.record("v", T0 + 600)        # made for acme, and no server has it
        original = (pairing.ring_dir(self.client_dirs) / unsent).read_bytes()
        bare = ring.segment_name("a", T0 + 600)     # a start that got no sound
        (pairing.ring_dir(self.client_dirs) / bare).write_bytes(b"\x1a\x45\xdf\xa3 header")
        code, out, _ = self.client("leave")
        self.assertEqual(code, 0)
        self.assertIn("1 recording (2.0 KB) that was not sent", out, "the empty file is none")

        code, out, err = self.join("globex")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("1 recording (2.0 KB) that was made for acme", out)
        self.assertEqual(ring.list_segments(pairing.ring_dir(self.client_dirs)), [])
        aside = self.set_aside()
        self.assertEqual(list(aside), [unsent], "not what a server has, and not an empty file")
        self.assertEqual(aside[unsent].read_bytes(), original)
        self.assertIn(str(aside[unsent].parent), out)
        self.assertTrue(aside[unsent].parent.name.endswith("-acme"))

        newer = self.record("v", T0 + 900)
        code, out, _ = self.client("upload", "--once")
        self.assertIn("Sent 1 recording (2.0 KB); 0 are waiting.", out)
        self.assertIn("1 recording (2.0 KB) in the ring", self.client("status")[1])
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        self.assertEqual([found["name"] for found in store.segments("globex")], [newer])
        self.assertEqual([found["name"] for found in store.segments("acme")], sent)

    def test_a_pairing_the_server_ended_leaves_nothing_for_the_next_job_either(self):
        """No `leave` ran: the upload loop forgot the server when the server said so."""
        self.assertEqual(self.join("acme")[0], 0)
        self.record("v", T0)
        self.assertIn("Sent 1 recording", self.client("upload", "--once")[1])
        unsent = self.record("v", T0 + 300)
        pairing.clear(self.client_dirs)
        self.assertEqual(self.join("globex")[0], 0)
        self.assertEqual(ring.list_segments(pairing.ring_dir(self.client_dirs)), [])
        self.assertEqual(list(self.set_aside()), [unsent])

    def test_pairing_again_for_the_same_job_sends_what_was_left(self):
        self.assertEqual(self.join("acme")[0], 0)
        unsent = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        code, out, _ = self.join("acme")
        self.assertEqual(code, 0)
        self.assertNotIn("made for", out)
        self.assertEqual(self.set_aside(), {})
        self.assertIn("Sent 1 recording", self.client("upload", "--once")[1])
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        self.assertEqual([found["name"] for found in store.segments("acme")], [unsent])

    def test_the_same_job_on_another_server_is_another_pairing(self):
        self.assertEqual(self.join("acme")[0], 0)
        unsent = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        noted = self.client_dirs.state / "recorded-for.json"
        noted.write_text(json.dumps({"server": "http://tower:8760", "job": "acme"}))
        self.assertEqual(self.join("acme")[0], 0)
        self.assertEqual(list(self.set_aside()), [unsent])

    def test_a_job_name_that_is_no_directory_name_does_not_choose_the_directory(self):
        """The name came from a server once. It must not lead out of the directory."""
        self.assertEqual(self.join("acme")[0], 0)
        unsent = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        noted = self.client_dirs.state / "recorded-for.json"
        noted.write_text(json.dumps({"server": self.url, "job": "../../outside"}))
        self.assertEqual(self.join("acme")[0], 0)
        aside = self.set_aside()
        self.assertEqual(list(aside), [unsent])
        self.assertEqual(aside[unsent].parent.parent, client_run.set_aside_dir(self.client_dirs))
        self.assertTrue(aside[unsent].parent.name.endswith("-unknown"))

    def test_recordings_whose_pairing_is_not_known_are_set_aside(self):
        """A ring that was filled before JobOS kept a note of whom it records for."""
        self.assertEqual(self.join("acme")[0], 0)
        unsent = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        (self.client_dirs.state / "recorded-for.json").unlink()
        self.assertEqual(self.join("acme")[0], 0)
        aside = self.set_aside()
        self.assertEqual(list(aside), [unsent])
        self.assertTrue(aside[unsent].parent.name.endswith("-unknown"))

    def join_that_cannot_set_aside(self, job="globex"):
        """Pair for `job` on a computer whose ring holds a recording of another pairing that
        cannot be moved out of it. Returns what `join` returns and what the server answered
        to the pairing: the server makes the pairing before this computer finds that out."""
        self.assertEqual(self.join("acme")[0], 0)
        self.unsent = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        # Nothing can be moved to a directory that cannot be made.
        client_run.set_aside_dir(self.client_dirs).write_text("in the way", encoding="utf-8")
        answers, pair = [], client_cli.Api.pair

        def noted(api, code, name):
            answers.append(pair(api, code, name))
            return answers[-1]

        with mock.patch.object(client_cli.Api, "pair", noted):
            code, out, err = self.join(job)
        [made] = answers
        return code, out, err, made

    def test_a_recording_that_cannot_be_moved_keeps_the_computer_unpaired(self):
        code, out, err, made = self.join_that_cannot_set_aside()
        self.assertEqual(code, 1)
        self.assertIn("could not be moved", err)
        self.assertIsNone(pairing.load(self.client_dirs), "or it would be sent for globex")
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        self.assertTrue((pairing.ring_dir(self.client_dirs) / self.unsent).exists())
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_a_pairing_that_this_computer_could_not_take_up_is_ended_on_the_server(self):
        """The server made the pairing and issued its token before this computer found that
        it cannot take the pairing up. Nothing will ever use it, and the server is told."""
        code, out, err, made = self.join_that_cannot_set_aside()
        self.assertEqual(code, 1)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        earlier, failed = store.clients()
        self.assertEqual((failed.id, failed.job), (made["client"], "globex"))
        self.assertIsNotNone(failed.left_at, "the server knows that this pairing has ended")
        self.assertIsNone(failed.revoked_at)
        self.assertNotIn("could not be told", out + err)
        # The token is of no use to anybody, and is kept and shown nowhere all the same.
        self.assertNotIn(made["token"], out + err)
        kept = [path for path in self.client_home.parent.rglob("*")
                if path.is_file() and made["token"].encode() in path.read_bytes()]
        self.assertEqual(kept, [])

    def test_a_server_that_cannot_be_told_of_it_is_said_to_list_the_computer_still(self):
        asked = []

        def not_told(server, token, **more):
            asked.append((server, token))
            return client_api.NOT_TOLD

        with mock.patch.object(client_cli.Api, "leave", not_told):
            code, out, err, made = self.join_that_cannot_set_aside()
        self.assertEqual(code, 1)
        # The stand-in was asked once before, when the earlier pairing was left.
        self.assertEqual(asked[1:], [(self.url, made["token"])],
                         "the server is told with the token of the pairing it just made")
        self.assertIn("could not be moved", err)
        self.assertTrue(err.rstrip().endswith(
            " try again once the recorder has closed its files. "
            + NOT_TOLD.format(made["client"])), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn(made["token"], out + err)
        self.assertIsNone(pairing.load(self.client_dirs))

    def test_a_server_that_no_longer_knows_a_pairing_it_just_made_is_said_so(self):
        """Joining reads the server's answer as leaving does."""
        with mock.patch.object(client_cli.Api, "leave",
                               lambda server, token, **more: client_api.NOT_KNOWN):
            code, out, err, made = self.join_that_cannot_set_aside()
            self.assertEqual(code, 1)
            self.assertTrue(err.rstrip().endswith(
                f" try again once the recorder has closed its files. {NOT_KNOWN}"), err)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            client_run.set_aside_dir(self.client_dirs).unlink()
            code, out, err, made = self.join_that_cannot_be_saved("globex")
        self.assertEqual(code, 1)
        self.assertTrue(err.rstrip().endswith(f" make a new one to try again. {NOT_KNOWN}"), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    def join_that_cannot_be_saved(self, job="acme"):
        """Pair for `job` on a computer whose disk is full by the time the pairing is saved:
        the first of its files, which holds the token, is written, and the next is not.
        Returns what `join` returns and what the server answered to the pairing."""
        write, pair, answers = files.write_json, client_cli.Api.pair, []

        def full(path, value, private=False):
            if Path(path) == pairing.recorded_for_file(self.client_dirs):
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            return write(path, value, private=private)

        def noted(api, code, name):
            answers.append(pair(api, code, name))
            return answers[-1]

        with mock.patch.object(files, "write_json", full), \
                mock.patch.object(client_cli.Api, "pair", noted):
            code, out, err = self.join(job)
        [made] = answers
        return code, out, err, made

    def test_a_pairing_that_cannot_be_saved_keeps_the_computer_unpaired(self):
        code, out, err, made = self.join_that_cannot_be_saved()
        self.assertEqual((code, out), (1, ""))
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("jobos: the pairing could not be saved ([Errno 28] No "
                                       "space left on device: "), err)
        self.assertTrue(err.rstrip().endswith(
            "). This computer was not paired. The code is used up: make a new one to try "
            "again."), err)
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.settings_file(self.client_dirs).exists(),
                         "the file that was written is removed")
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())
        self.assertIn("Not paired.", self.client("status")[1])
        # The token is of no use to anybody, and is kept and shown nowhere all the same.
        self.assertNotIn(made["token"], out + err)
        kept = [path for path in self.client_home.parent.rglob("*")
                if path.is_file() and made["token"].encode() in path.read_bytes()]
        self.assertEqual(kept, [])

    def test_a_pairing_that_cannot_be_saved_is_ended_on_the_server(self):
        """The server made the pairing before this computer found that it cannot keep it.
        Nothing will ever use it, and the server is told."""
        code, out, err, made = self.join_that_cannot_be_saved()
        self.assertEqual(code, 1)
        failed = self.paired_on_the_server()
        self.assertEqual((failed.id, failed.job), (made["client"], "acme"))
        self.assertIsNotNone(failed.left_at, "the server knows that this pairing has ended")
        self.assertIsNone(failed.revoked_at)
        self.assertNotIn("could not be told", out + err)

    def test_a_server_that_cannot_be_told_of_a_pairing_that_was_not_saved_is_said_so(self):
        asked = []

        def not_told(server, token, **more):
            asked.append((server, token))
            return client_api.NOT_TOLD

        with mock.patch.object(client_cli.Api, "leave", not_told):
            code, out, err, made = self.join_that_cannot_be_saved()
        self.assertEqual(code, 1)
        self.assertEqual(asked, [(self.url, made["token"])],
                         "the server is told with the token of the pairing it just made")
        self.assertIn("the pairing could not be saved", err)
        self.assertTrue(err.rstrip().endswith(
            " make a new one to try again. " + NOT_TOLD.format(made["client"])), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn(made["token"], out + err)
        self.assertIsNone(pairing.load(self.client_dirs))

    def test_what_was_written_of_a_pairing_and_cannot_be_removed_is_left_to_leave(self):
        """A disk that takes no file may give none up either. The file with the token is
        then still there, and the command that removes a pairing is named."""
        with mock.patch.object(pairing, "clear",
                               side_effect=PermissionError(errno.EACCES, "Permission denied")):
            code, out, err, made = self.join_that_cannot_be_saved()
        self.assertEqual((code, out), (1, ""))
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.rstrip().endswith(
            " make a new one to try again. What was written of the pairing could not be "
            "removed ([Errno 13] Permission denied); `jobos client leave` removes it."), err)
        self.assertIsNotNone(self.paired_on_the_server().left_at, "the server is told")
        code, out, err = self.client("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("could not be told", out)
        self.assertIsNone(pairing.load(self.client_dirs))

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
        self.client("resume")
        self.assertFalse(flag.exists())

    def test_upload_once_needs_a_pairing_and_a_reachable_server(self):
        code, _, err = self.client("upload", "--once")
        self.assertEqual(code, 1)
        self.assertIn("not paired", err)

    def test_upload_once_forgets_a_pairing_that_the_server_has_ended(self):
        """The loop of `jobos client run` forgets such a pairing at its next request. One
        pass by hand learns the same from the server, and leaves this computer as the loop
        would: not paired, with a recorder that no longer records."""
        self.assertEqual(self.join()[0], 0)
        unsent = self.record("v", T0)
        self.assertEqual(self.server("revoke", self.paired_on_the_server().id)[0], 0)
        self.assertIn("Paired with", self.client("status")[1])
        code, out, err = self.client("upload", "--once")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: the server ended this computer's pairing, and this "
                              "computer no longer records for Acme Ltd.\n")
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists(),
                         "the flag is gone, and the recorder stops recording with it")
        said = self.client("status")[1]
        self.assertIn("Not paired.", said)
        self.assertNotIn("Paired with", said)
        self.assertEqual([segment.name for segment in client_run.unsent(self.client_dirs)],
                         [unsent], "what was not sent is still the person's")
        self.assertEqual(self.client("upload", "--once")[2],
                         "jobos: this computer is not paired\n")

    def test_upload_once_forgets_a_pairing_that_this_computer_has_left_on_the_server(self):
        """`jobos client leave` tells the server first. Where it got no further than that,
        the next pass learns from the server's refusal that the pairing is over."""
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        store.leave(self.paired_on_the_server().id)
        code, out, err = self.client("upload", "--once")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: this computer's pairing has ended on the server, and "
                              "this computer no longer records for Acme Ltd.\n")
        self.assertIsNone(pairing.load(self.client_dirs))
        self.assertFalse(pairing.paired_flag(self.client_dirs).exists())

    def test_upload_once_keeps_a_pairing_that_failed_for_another_reason(self):
        self.assertEqual(self.join()[0], 0)
        known = pairing.load(self.client_dirs)
        for change, said in (({"token": "not-the-token"}, "this request needs a client's token"),
                             ({"server": "http://127.0.0.1:9"}, "did not answer")):
            changed = dataclasses.replace(known, **change)
            pairing.save(self.client_dirs, changed)
            code, out, err = self.client("upload", "--once")
            self.assertEqual((code, out), (1, ""), change)
            self.assertTrue(err.startswith("jobos: "), err)
            self.assertIn(said, err)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertNotIn("no longer records", err)
            self.assertEqual(pairing.load(self.client_dirs), changed)
            self.assertTrue(pairing.paired_flag(self.client_dirs).exists())

    def test_upload_once_does_not_remove_a_pairing_that_was_made_since_its_pass_began(self):
        """What was refused is the pairing the pass was made with. A computer that has left
        and been paired anew in the meantime holds another, which stays."""
        self.assertEqual(self.join()[0], 0)
        since = dataclasses.replace(pairing.load(self.client_dirs), client="c_ba9876543210",
                                    token="the token of the pairing made since")

        def run_once(uploader, **more):
            pairing.save(self.client_dirs, since)
            raise Refused(410, {"error": "revoked",
                                "message": "this client is no longer paired with the server"})

        with mock.patch.object(client_run.Uploader, "run_once", run_once):
            code, out, err = self.client("upload", "--once")
        self.assertEqual((code, out, err),
                         (1, "", "jobos: this client is no longer paired with the server\n"))
        self.assertEqual(pairing.load(self.client_dirs), since)
        self.assertTrue(pairing.paired_flag(self.client_dirs).exists())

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
                # The loop forgets the pairing and says so after that. Both are waited for:
                # with the pairing alone, the line can come when nobody listens any more.
                self.wait_for(lambda: pairing.load(self.client_dirs) is None and logged.output)
            self.assertIn("ended this computer's pairing", logged.output[0])
            self.assertFalse(pairing.paired_flag(self.client_dirs).exists())

    def test_a_new_name_of_the_job_comes_with_the_answer_to_a_report(self):
        """The pairing has the name that the job had when it was made."""
        self.assertEqual(self.join()[0], 0)
        loop = client_run._Loop(self.client_dirs, interval=0.0, report_every=0.0)
        self.addCleanup(loop.close)
        loop.step()
        before = pairing.load(self.client_dirs)
        self.assertEqual(self.server("job", "set", "acme", "--name", "Acme Bakery")[0], 0)
        with mock.patch.object(pairing.files, "write_json", side_effect=PermissionError):
            loop.step()             # the pass goes on, and the next report brings it again
        self.assertEqual(pairing.load(self.client_dirs), before)
        loop.step()
        self.assertEqual(pairing.load(self.client_dirs), dataclasses.replace(
            before, job={"slug": "acme", "name": "Acme Bakery"}))
        self.assertIn(", recording for Acme Bakery.\n", self.client("status")[1])

        name = self.record("v", T0)
        loop.step()
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        self.assertEqual([segment["name"] for segment in store.segments("acme")], [name])

    def test_nothing_but_a_name_for_the_same_job_changes_the_pairing(self):
        self.assertEqual(self.join()[0], 0)
        known = pairing.load(self.client_dirs)
        for job in (None, "acme", {}, {"slug": "acme"}, {"slug": "acme", "name": ""},
                    {"slug": "acme", "name": 5}, {"slug": "beta", "name": "Beta"}, known.job):
            with self.subTest(job=job), \
                    mock.patch.object(pairing.files, "write_json", side_effect=AssertionError):
                pairing.renamed(self.client_dirs, known, job)
        since = dataclasses.replace(known, client="c_ba9876543210")
        pairing.save(self.client_dirs, since)
        pairing.renamed(self.client_dirs, known, {"slug": "acme", "name": "Acme Bakery"})
        self.assertEqual(pairing.load(self.client_dirs), since, "it was paired anew meanwhile")
        pairing.clear(self.client_dirs)
        pairing.renamed(self.client_dirs, known, {"slug": "acme", "name": "Acme Bakery"})
        self.assertIsNone(pairing.load(self.client_dirs), "it has left the job meanwhile")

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

    def test_the_loop_forgets_a_pairing_that_the_computer_has_left_on_the_server(self):
        """`jobos client leave` tells the server first. Where it got no further than that,
        the running recorder learns from the server's refusal that the pairing is over."""
        self.assertEqual(self.join()[0], 0)
        stop = threading.Event()
        with mock.patch.object(client_run, "_WAITS", (0.05,) * 5):
            loop = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                    kwargs={"interval": 0.05, "report_every": 0.0})
            loop.start()
            self.addCleanup(loop.join, 10)
            self.addCleanup(stop.set)
            store = Store(server_run.store_path(self.server_dirs))
            self.addCleanup(store.close)
            [paired] = store.clients()
            self.wait_for(lambda: store.client(paired.id).status)

            with self.assertLogs("jobos.client", level="INFO") as logged:
                store.leave(paired.id)
                # The line comes after the pairing is gone, so it is waited for as well.
                self.wait_for(lambda: pairing.load(self.client_dirs) is None and logged.output)
            self.assertEqual(logged.output, ["INFO:jobos.client:this computer's pairing has ended "
                                             "on the server; recording stops"])
            self.assertFalse(pairing.paired_flag(self.client_dirs).exists())

    def refused_for_a_pairing_that_was_replaced(self, word):
        """Have the loop refused with `word` for a pairing that `leave` and `join` replaced
        while its pass was on the way. The pairing made since has to stay and to be used."""
        self.assertEqual(self.join()[0], 0)
        name = self.record("v", T0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        real, since = client_run.Uploader.run_once, []

        def run_once(uploader, **more):
            if not since:
                client, token = store.pair(store.invite("acme"), "laptop", "linux")
                since.append(pairing.Pairing(self.url, client.id, token,
                                             {"slug": "acme", "name": "Acme Ltd"}))
                pairing.save(self.client_dirs, since[0])
                raise Refused(410, {"error": word, "message": "this pairing has ended"})
            return real(uploader, **more)

        stop = threading.Event()
        with mock.patch.object(client_run, "_WAITS", (0.05,) * 5), \
                mock.patch.object(client_run.Uploader, "run_once", run_once):
            loop = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                    kwargs={"interval": 0.05, "report_every": 0.0})
            loop.start()
            self.addCleanup(loop.join, 10)
            self.addCleanup(stop.set)
            self.wait_for(lambda: store.segments("acme"))
        self.assertEqual(pairing.load(self.client_dirs), since[0])
        self.assertTrue(pairing.paired_flag(self.client_dirs).exists())
        self.assertEqual([(found["name"], found["client"]) for found in store.segments("acme")],
                         [(name, since[0].client)], "delivered under the pairing made since")

    def test_a_revocation_of_an_earlier_pairing_does_not_remove_the_one_made_since(self):
        self.refused_for_a_pairing_that_was_replaced("revoked")

    def test_a_leaving_of_an_earlier_pairing_does_not_remove_the_one_made_since(self):
        self.refused_for_a_pairing_that_was_replaced("left")

    def recorder_that_ends(self, when):
        """A stand-in for the supervisor. It has recorded two segments by the time the upload
        loop starts, and its run ends once `when()` is true or it is told to stop. As it ends
        it closes a third, which it wrote until that moment."""
        case = self

        class Recorder:
            def __init__(self, cfg):
                self.cfg, self.stop_flag = cfg, False
                case.recorder = self
                case.recorded = [case.record("v", T0), case.record("v", T0 + 300)]

            def run(self):
                deadline = time.monotonic() + 10
                while not (self.stop_flag or when()) and time.monotonic() < deadline:
                    time.sleep(0.02)
                case.last = case.record("v", T0 + 600)
                os.utime(pairing.ring_dir(case.client_dirs) / case.last)
                return 0
        return Recorder

    def test_run_records_and_delivers_in_one_program(self):
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        with mock.patch.object(supervisor, "Ring",
                               self.recorder_that_ends(lambda: store.segments("acme"))), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            code, out, err = self.client("run")
        self.assertEqual(code, 0)
        self.assertNoComplaint(err)
        self.assertIn("sent ", err, "the log of what was delivered goes to the terminal")
        # A person who starts it in a terminal is told that it runs, how to see what it does
        # and how to end it: the recorder itself writes to its log and not to the terminal.
        self.assertIn("jobos client status", out)
        self.assertIn("jobos client stop", out)
        self.assertEqual([found["name"] for found in store.segments("acme")][:1],
                         self.recorded[:1])
        self.assertEqual(self.recorder.cfg["root"], str(pairing.ring_dir(self.client_dirs)))
        self.assertFalse([thread for thread in threading.enumerate()
                          if thread.name == "uploader"], "the upload loop ended with the recorder")

    def test_run_delivers_what_the_recorder_wrote_last_before_it_ends(self):
        """A running recorder's newest file is open, so the loop leaves it alone until it has
        been still for a while. Once the recorder has ended nothing is written any more, and
        the file goes to the server then, not at the next start."""
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        with mock.patch.object(supervisor, "Ring",
                               self.recorder_that_ends(lambda: store.segments("acme"))), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            code, _, err = self.client("run")
        self.assertEqual(code, 0)
        self.assertNoComplaint(err)
        self.assertIn(self.last, [found["name"] for found in store.segments("acme")])

    def test_run_makes_no_last_pass_over_a_ring_that_was_kept_as_the_recorder_ended(self):
        """`jobos uninstall` keeps the ring as it is while it waits for the recorder to end. The
        pass that is under way then can take longer than the command waits."""
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        kept, there = contextlib.ExitStack(), []

        def ends():
            """The person has said no, and the command asks the recorder to end."""
            if not there:
                there.append(kept.enter_context(client_run.ring_kept(self.client_dirs)))
            return True

        def upload_until(stop, dirs):
            """The pass that is under way. The command has given up before it is through."""
            stop.wait()
            kept.close()

        with mock.patch.object(supervisor, "Ring", self.recorder_that_ends(ends)), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run, "upload_until", upload_until):
            code, _, err = self.client("run")
        self.assertEqual(code, 0)
        self.assertNoComplaint(err)
        self.assertFalse(client_run.ring_is_kept(self.client_dirs), "it is given up by now")
        self.assertEqual([one.name for one in ring.list_segments(
            pairing.ring_dir(self.client_dirs))], [*self.recorded, self.last])
        self.assertEqual(store.segments("acme"), [])
        self.assertIn("the ring is kept as it is, so the last recordings stay in it", err)

    def test_run_tells_the_server_that_the_recorder_has_ended(self):
        """The loop reports once a minute. Without a report after the recorder's end, the
        server would go on showing what the computer said while it still recorded."""
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        status = pairing.ring_dir(self.client_dirs) / "status.json"

        def told(state):
            said = store.clients()[0].status or {}
            return ((said.get("recorder") or {}).get("video") or {}).get("state") == state

        class Recorder(self.recorder_that_ends(lambda: told("running"))):
            """One that writes its status as the supervisor does: while it runs, and as it
            ends."""

            def write(self, state):
                status.write_text(json.dumps({"video": {"state": state},
                                              "audio": {"state": state}}), encoding="utf-8")

            def run(self):
                self.write("running")
                try:
                    return super().run()
                finally:
                    self.write("stopped")

        with mock.patch.object(supervisor, "Ring", Recorder), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            code, _, err = self.client("run")
        self.assertEqual(code, 0)
        self.assertNoComplaint(err)
        self.assertTrue(told("stopped"), store.clients()[0].status)

    def test_a_last_report_that_fails_is_not_taken_for_recordings_that_stay(self):
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        real_status, real_pass = client_run.Api.status, client_run.Uploader.run_once
        delivered = []

        def run_once(uploader, **more):
            done = real_pass(uploader, **more)
            if more.get("quiet") == 0.0:        # the pass after the recorder's end
                delivered.append(True)
            return done

        def status(api, body):
            if delivered:
                raise Unreachable("the server at http://127.0.0.1:1 does not answer")
            return real_status(api, body)

        with mock.patch.object(supervisor, "Ring",
                               self.recorder_that_ends(lambda: store.segments("acme"))), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run.Uploader, "run_once", run_once), \
                mock.patch.object(client_run.Api, "status", status), \
                self.assertLogs("jobos.client", level="WARNING") as logged:
            code, _, _ = self.client("run")
        self.assertEqual(code, 0)
        self.assertEqual(delivered, [True])
        self.assertIn(self.last, [found["name"] for found in store.segments("acme")])
        self.assertIn("was not told", logged.output[-1])
        self.assertNotIn("stay in the ring", " ".join(logged.output))

    def test_run_gives_the_recorder_the_door_of_the_upload_loop(self):
        """By it a file of the sound that was closed is sent at once (`supervisor.Ring.ask`)."""
        from jobos.client.recorder import supervisor
        with mock.patch.object(supervisor, "Ring", self.recorder_that_ends(lambda: True)), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            self.assertEqual(self.client("run")[0], 0)
        request = client_run.request_file(self.client_dirs)
        self.assertFalse(request.exists())
        self.recorder.wake()
        self.assertTrue(request.exists())

    def test_run_ends_as_the_recorder_did_on_a_computer_that_is_not_paired(self):
        from jobos.client.recorder import supervisor
        with mock.patch.object(supervisor, "Ring", self.recorder_that_ends(lambda: True)), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            code, _, err = self.client("run")
        self.assertEqual(code, 0)
        self.assertNoComplaint(err)
        self.assertTrue((pairing.ring_dir(self.client_dirs) / self.last).exists())

    def test_run_ends_as_the_recorder_did_when_the_last_files_cannot_be_delivered(self):
        from jobos.client.recorder import supervisor
        self.assertEqual(self.join()[0], 0)

        def away(dirs, **more):
            raise Unreachable("the server at http://127.0.0.1:1 does not answer")

        with mock.patch.object(supervisor, "Ring", self.recorder_that_ends(lambda: True)), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run, "deliver_the_rest", away), \
                self.assertLogs("jobos.client", level="WARNING") as logged:
            code, _, _ = self.client("run")
        self.assertEqual(code, 0)
        self.assertIn("stay in the ring", logged.output[-1])
        self.assertTrue((pairing.ring_dir(self.client_dirs) / self.last).exists())

    def test_run_ends_with_an_error_when_the_upload_loop_dies(self):
        from jobos.client.recorder import supervisor

        def dies(stop, dirs):
            raise RuntimeError("a fault in the loop")

        with mock.patch.object(supervisor, "Ring", self.recorder_that_ends(lambda: False)), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run, "upload_until", dies), \
                self.assertLogs("jobos.client", level="ERROR") as logged:
            code, _, _ = self.client("run")
        self.assertEqual(code, 1)
        self.assertTrue(self.recorder.stop_flag, "the recorder was told to stop")
        self.assertTrue(self.recorder.failed, "its status is to say that nobody stopped it")
        self.assertIn("the upload loop ended", logged.output[0])

    def recorder_whose_run(self, ends):
        """A stand-in for the supervisor whose run is `ends()`: it returns the recorder's
        status or raises. The upload loops that ran at that moment are kept."""
        case = self

        class Recorder:
            def __init__(self, cfg):
                self.cfg, self.stop_flag = cfg, False

            def run(self):
                case.loops = [thread for thread in threading.enumerate()
                              if thread.name == "uploader"]
                return ends()
        return Recorder

    def run_that_fails(self, ring, out=None):
        """`jobos client run` with `ring` in the supervisor's place, which fails. Returns the
        program's status, what it printed, its one line of complaint, the pass that delivers
        a recorder's last files, and the recorder's log."""
        from jobos.client.recorder import supervisor
        out, err = out or io.StringIO(), io.StringIO()
        began = time.monotonic()
        with mock.patch.object(supervisor, "Ring", ring), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run, "deliver_the_rest", return_value=None) as last, \
                self.at(self.client_home), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(["client", "run"])
        self.assertLess(time.monotonic() - began, 15, "it ended without waiting for anything")
        self.assertFalse([thread for thread in threading.enumerate()
                          if thread.name == "uploader"], "no thread is left behind")
        said = err.getvalue()
        self.assertNotIn("Traceback", said)
        self.assertEqual((said.count("\n"), said[:7]), (1, "jobos: "), said)
        log = self.client_dirs.state / "recorder.log"
        return (code, out.getvalue(), said, last,
                log.read_text(encoding="utf-8") if log.exists() else "")

    @staticmethod
    def a_fault():
        raise KeyError("consent")

    def test_run_says_in_one_line_that_the_recorder_could_not_start(self):
        ring = mock.Mock(side_effect=PermissionError(13, "Permission denied", "/the/ring"))
        code, out, said, last, log = self.run_that_fails(ring)
        self.assertEqual((code, out), (1, ""), "nothing runs, so nothing is said to run")
        self.assertEqual(said, "jobos: the recorder could not start: PermissionError: [Errno 13] "
                               "Permission denied: '/the/ring'. Its log has the traceback: "
                               f"{self.client_dirs.state / 'recorder.log'}\n")
        # The traceback is for whoever looks into the fault, not for the terminal.
        self.assertIn("the recorder could not start\nTraceback", log)
        self.assertIn("PermissionError: [Errno 13]", log)
        last.assert_not_called()

    def test_run_ends_in_one_line_when_the_recorder_fails_while_it_runs(self):
        code, _, said, last, log = self.run_that_fails(self.recorder_whose_run(self.a_fault))
        self.assertEqual(code, 1)
        self.assertTrue(self.loops, "the upload loop ran when the recorder failed")
        self.assertEqual(said, "jobos: the recorder failed: KeyError: 'consent'. Its log has the "
                               f"traceback: {self.client_dirs.state / 'recorder.log'}\n")
        self.assertRegex(log, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ the recorder failed\nTraceback")
        self.assertIn("KeyError: 'consent'", log)
        # What such a recorder wrote last may not be closed. It waits for the next start.
        last.assert_not_called()

    def test_a_failure_is_said_where_the_log_cannot_take_the_traceback(self):
        (self.client_dirs.config / "recorder.json").write_text(json.dumps(
            {"log_path": str(self.client_home / "no such directory" / "recorder.log")}),
            encoding="utf-8")
        code, _, said, _, _ = self.run_that_fails(self.recorder_whose_run(self.a_fault))
        self.assertEqual((code, said), (1, "jobos: the recorder failed: KeyError: 'consent'\n"))

    def test_run_ends_with_the_status_of_a_recorder_that_says_it_failed(self):
        code, _, said, last, _ = self.run_that_fails(self.recorder_whose_run(lambda: 3))
        self.assertEqual(code, 3)
        self.assertEqual(said, "jobos: the recorder ended with status 3. Its log may say why: "
                               f"{self.client_dirs.state / 'recorder.log'}\n")
        # It ended by itself, so its files are closed and the last of them are delivered.
        last.assert_called_once()

    def test_run_leaves_no_upload_loop_when_it_cannot_say_that_it_runs(self):
        class Closed(io.StringIO):
            """A standard output whose reader has gone away."""

            def write(self, text):
                raise BrokenPipeError(32, "Broken pipe")

        ran = mock.Mock(return_value=0)
        code, _, said, _, _ = self.run_that_fails(self.recorder_whose_run(ran), Closed())
        self.assertEqual(code, 1)
        self.assertIn("BrokenPipeError", said)
        ran.assert_not_called()

    def test_run_says_at_once_what_keeps_the_recorder_from_working(self):
        from jobos.client.recorder import supervisor
        settings = self.client_dirs.config / "recorder.json"
        settings.write_text(json.dumps({"ffmpeg": str(self.client_home / "no-such-ffmpeg")}),
                            encoding="utf-8")
        # A recorder that is started all the same must not run on for the length of the tests.
        started = mock.Mock(side_effect=AssertionError("the recorder was started"))
        with mock.patch.object(supervisor, "Ring", started):
            code, out, err = self.client("run")
            self.assertEqual(code, 1)
            self.assertEqual(out, "", "nothing runs, so nothing is said to run")
            self.assertIn("cannot find ffmpeg", err)
            self.assertIn(str(settings), err)
            settings.write_text("[1, 2]", encoding="utf-8")
            code, _, err = self.client("run")
            self.assertEqual(code, supervisor.SETTINGS_REFUSED)
            self.assertIn("cannot read", err)
        started.assert_not_called()

    def test_run_is_refused_in_one_line_while_a_recorder_runs(self):
        """However the system keeps a second recorder out, the person reads the same line,
        and nothing was started by then."""
        from jobos.client.recorder import supervisor
        deliver = mock.Mock(side_effect=AssertionError("the upload loop was started"))
        with mock.patch.object(supervisor, "Ring", side_effect=AlreadyRunning()), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(client_run, "upload_until", deliver):
            code, out, err = self.client("run")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: a recorder already runs on this computer. "
                              "`jobos client stop` ends it.\n")
        deliver.assert_not_called()

    def a_recorder(self):
        """`jobos client run` as a program of its own, for the client's directories. It
        records nothing: the computer is not paired."""
        started = subprocess.Popen(
            [sys.executable, "-B", "-m", "jobos", "client", "run"], cwd=self.client_home,
            env=helper_environment(dict(os.environ, JOBOS_HOME=str(self.client_home))),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def end():
            if started.poll() is None:
                started.kill()
            started.wait()
            for pipe in (started.stdout, started.stderr):
                pipe.close()
        self.addCleanup(end)
        return started

    @unittest.skipUnless(os.name == "posix", "on Windows a second recorder is kept out by a "
                                             "name of the login session, not by a file lock")
    def test_a_second_run_ends_at_once_and_a_killed_one_keeps_nobody_out(self):
        # Settings that load no capture module and name devices that do not exist; the
        # program named as ffmpeg is never started, because nothing is recorded.
        (self.client_dirs.config / "recorder.json").write_text(json.dumps({
            "capture": "none", "display": ":7", "far_source": "far", "near_source": "near",
            "ffmpeg": sys.executable}), encoding="utf-8")
        status = pairing.ring_dir(self.client_dirs) / "status.json"

        def has_the_ring(program):
            return client_cli._read(status).get("pid") == program.pid

        # Each recorder is a real program, whose start alone takes seconds on a busy computer.
        # It has a minute for what is waited for here, which only one that hangs uses up.
        first = self.a_recorder()
        self.wait_for(lambda: has_the_ring(first), 60, "the first recorder to take the ring")
        second = self.a_recorder()
        out, err = second.communicate(timeout=60)
        self.assertEqual((second.returncode, out, err), (
            1, "", "jobos: a recorder already runs on this computer. "
                   "`jobos client stop` ends it.\n"))
        self.assertIsNone(first.poll(), "the running recorder was not disturbed")
        self.assertTrue(has_the_ring(first), "and the status is still its own")
        # A recorder that is killed cannot give up its claim. The system does that for it.
        first.kill()
        first.wait(30)
        third = self.a_recorder()
        self.wait_for(lambda: has_the_ring(third), 60, "the third recorder to take the ring")
        third.send_signal(signal.SIGTERM)
        self.assertEqual(third.wait(60), 0)
        self.assertNotIn("Traceback", third.stderr.read())

    def test_the_ring_is_where_the_recorders_settings_put_it(self):
        elsewhere = self.client_home / "other disk" / "ring"
        (self.client_dirs.config / "recorder.json").write_text(
            json.dumps({"root": str(elsewhere)}), encoding="utf-8")
        self.assertEqual(pairing.ring_dir(self.client_dirs), elsewhere)
        self.record("v", T0)
        self.assertTrue((elsewhere / ring.segment_name("v", T0)).exists())
        self.assertIn(str(elsewhere), self.client("status")[1])

    @unittest.skipIf(os.name == "nt", "on Windows the recorder is stopped through a named event")
    def test_stop_ends_the_recorder_the_status_file_names(self):
        self.assertIn("No recorder runs", self.client("stop")[1])

        from jobos.client.recorder import supervisor
        root = pairing.ring_dir(self.client_dirs)
        root.mkdir(parents=True, exist_ok=True)
        recorder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(recorder.kill)
        # What a recorder writes of itself: its number and when it started.
        status = {"pid": recorder.pid, "started": supervisor.process_start(recorder.pid)}
        self.assertTrue(status["started"])
        (root / "status.json").write_text(json.dumps(status), encoding="utf-8")
        code, out, _ = self.client("stop")
        self.assertEqual((code, out.strip()), (0, "The recorder has ended."))
        self.assertEqual(recorder.wait(5), -signal.SIGTERM)

    @unittest.skipIf(os.name == "nt", "on Windows the recorder is stopped through a named event")
    def test_stop_ends_a_recorder_that_ctrl_z_has_stopped_in_its_terminal(self):
        """The signal that ends it reaches it only once it goes on. The recorder that follows says
        in its log that it was asked, as the real one closes its files."""
        from jobos.client.recorder import supervisor
        root, noted = pairing.ring_dir(self.client_dirs), self.client_home / "noted"
        root.mkdir(parents=True, exist_ok=True)
        recorder = subprocess.Popen([sys.executable, "-c", (
            "import pathlib, signal, sys, time\n"
            "def ends(*_):\n"
            "    pathlib.Path(sys.argv[1]).write_text('asked')\n"
            "    sys.exit(0)\n"
            "signal.signal(signal.SIGTERM, ends)\n"
            "print('ready', flush=True)\n"
            "time.sleep(60)\n"), str(noted)], stdout=subprocess.PIPE)
        self.addCleanup(recorder.stdout.close)
        self.addCleanup(recorder.wait, 5)
        self.addCleanup(recorder.kill)
        recorder.stdout.readline()
        (root / "status.json").write_text(json.dumps({
            "pid": recorder.pid, "started": supervisor.process_start(recorder.pid)}),
            encoding="utf-8")
        recorder.send_signal(signal.SIGSTOP)
        with mock.patch.object(client_cli, "STOP_SECONDS", 10):
            code, out, err = self.client("stop")
        self.assertEqual((code, out.strip(), err), (0, "The recorder has ended.", ""))
        self.assertEqual((recorder.wait(5), noted.read_text()), (0, "asked"))

    @unittest.skipIf(os.name == "nt", "on Windows the recorder is stopped through a named event")
    def test_stop_says_that_a_recorder_has_ended_which_ends_before_the_signal(self):
        with mock.patch.object(client_cli, "_recorder", return_value=(4711, "a start")), \
                mock.patch.object(os, "kill", side_effect=ProcessLookupError(3, "No such")):
            code, out, err = self.client("stop")
        self.assertEqual((code, out.strip(), err), (0, "The recorder has ended.", ""))

    @unittest.skipIf(os.name == "nt", "on Windows the recorder is stopped through a named event")
    def test_stop_leaves_another_program_with_the_recorders_old_number_alone(self):
        """A status file outlives a recorder that was killed, and its number may by then
        belong to another program. Here that is one whose command line names JobOS, as the
        server's does and as every program does that runs from a directory called jobos."""
        root = pairing.ring_dir(self.client_dirs)
        root.mkdir(parents=True, exist_ok=True)
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                                  "jobos", "client", "run"])
        self.addCleanup(other.wait, 5)
        self.addCleanup(other.kill)
        for said in ({"started": "another moment"}, {"started": None}, {}, {"started": 7}):
            with self.subTest(said):
                (root / "status.json").write_text(json.dumps({"pid": other.pid, **said}),
                                                  encoding="utf-8")
                code, out, _ = self.client("stop")
                self.assertEqual((code, out.strip()), (0, "No recorder runs on this computer."))
                time.sleep(0.2)
                self.assertIsNone(other.poll(), "the other program still runs")
        # A number that no process has is not sent a signal either, with or without a start.
        other.kill()
        other.wait(5)
        for said in ({}, {"started": None}, {"started": "another moment"}):
            with self.subTest(said, ended=True):
                (root / "status.json").write_text(json.dumps({"pid": other.pid, **said}),
                                                  encoding="utf-8")
                code, out, err = self.client("stop")
                self.assertEqual((code, out.strip(), err),
                                 (0, "No recorder runs on this computer.", ""))

    def test_on_windows_stop_asks_the_recorder_of_its_own_ring(self):
        """A second copy of JobOS in the same login session has a ring and a recorder of its
        own, which this stop must not reach."""
        asked = mock.Mock(side_effect=[True, False, False])
        with mock.patch.object(client_cli, "_system", lambda: "win32"), \
                mock.patch.object(windows, "request_stop", asked):
            code, out, _ = self.client("stop")
        self.assertEqual((code, out.strip()), (0, "The recorder has ended."))
        self.assertEqual({call.args for call in asked.call_args_list},
                         {(pairing.ring_dir(self.client_dirs),)})

    def recorder_status(self, **more):
        """The status file of a recorder that runs on the client, was started from the JobOS
        that is installed, and wrote it just now."""
        root = pairing.ring_dir(self.client_dirs)
        root.mkdir(parents=True, exist_ok=True)
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "jobos": about.version(),
                  "video": {"state": "running"}, "audio": {"state": "running"},
                  "capture": {"gate": "recording", "error": ""}}
        status.update(more)
        (root / "status.json").write_text(json.dumps(status), encoding="utf-8")

    def test_status_says_what_the_recorder_does(self):
        self.assertIn("The recorder has not run yet.", self.client("status")[1])
        self.recorder_status()
        self.assertIn("The recorder is recording the screen and the sound.",
                      self.client("status")[1])
        self.recorder_status(capture={"gate": "locked", "error": ""})
        self.assertIn("The screen is locked", self.client("status")[1])
        self.recorder_status(video={"state": "stopped"}, audio={"state": "stopped"})
        self.assertIn("The recorder is stopped", self.client("status")[1])

    def recorder_line(self):
        """What `jobos client status` says of the recorder."""
        code, out, err = self.client("status")
        self.assertEqual((code, err), (0, ""))
        [line] = [line for line in out.splitlines() if line.startswith("The recorder ")]
        return line

    def test_status_names_the_command_that_starts_the_recorder_as_it_is_started_here(self):
        """Where an entry starts the recorder at login, `jobos client run` would run a second
        recorder in a terminal beside it. What starts the entry's recorder is `jobos client
        autostart on`."""
        ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))
        for begins, said in (
                ("The recorder has not run yet.", None),
                ("The recorder is stopped since ",
                 {"video": {"state": "stopped"}, "audio": {"state": "stopped"}}),
                ("The recorder is not running: ", {"written_at": ago})):
            if said is not None:
                self.recorder_status(**said)
            for entry, command in ((False, "jobos client run"),
                                   (True, "jobos client autostart on")):
                with self.subTest(begins, entry=entry):
                    self.entry, self.asked = entry, []
                    line = self.recorder_line()
                    self.assertTrue(line.startswith(begins), line)
                    self.assertTrue(line.endswith(f". Start it with: {command}"), line)
                    self.assertEqual(self.asked, ["client"], "the recorder's entry is asked")

    def test_a_system_that_cannot_be_asked_about_the_entry_reads_as_one_without_it(self):
        for refusal in (autostart.Unsupported("JobOS knows no way of starting a program at "
                                              "login on this system."),
                        autostart.Failed("the program `systemctl` was not found")):
            with self.subTest(refusal):
                self.entry = refusal
                self.assertEqual(self.recorder_line(), "The recorder has not run yet. Start it "
                                                       "with: jobos client run")

    def test_status_asks_about_the_entry_only_where_it_names_a_command_that_starts(self):
        """Asking may start a tool of the system. A recorder that runs needs no start, and
        the status for a program says no sentence at all."""
        self.entry = True
        self.recorder_status()
        with mock.patch.object(client_cli, "_system", lambda: "linux"):
            self.assertEqual(self.recorder_line(),
                             "The recorder is recording the screen and the sound.")
        self.recorder_status(video={"state": "stopped"}, audio={"state": "stopped"})
        self.assertEqual(self.client("status", "--json")[0], 0)
        self.assertEqual(self.asked, [])

    def test_status_says_what_the_desktop_hides_while_jobos_records(self):
        self.enterContext(mock.patch.object(leave_out_cli, "in_the_status", return_value=[]))
        with mock.patch.object(plasma, "in_the_status", return_value=["This is hidden."]) as asks:
            self.recorder_status()
            self.assertIn("The recorder is recording the screen and the sound.\nThis is hidden.\n",
                          self.client("status")[1])
            self.assertEqual(asks.call_args.args[0]["capture"]["gate"], "recording")
            self.recorder_status(capture={"gate": "locked", "error": ""})
            self.assertNotIn("This is hidden.", self.client("status")[1])

    def test_status_says_of_a_recorder_that_runs_where_the_next_login_does_not_start_it(self):
        """A person can switch its entry off in the settings of macOS and of Windows, and alone
        there is the system asked: once, also where the recorder was started from another JobOS
        and the command that starts it is named. What is left out of the recording comes before
        that."""
        says = ("The recorder is recording the screen and the sound.\nThis is left out.\n"
                "The entry says this.\n")
        self.enterContext(mock.patch.object(leave_out_cli, "in_the_status",
                                            return_value=["This is left out."]))
        for system in ("darwin", "win32", "linux"):
            for entry, off, more in ((True, True, {}), (True, False, {}), (False, False, {}),
                                     (True, True, {"jobos": "0.0.1 (0000000)"})):
                with self.subTest(system=system, entry=entry, off=off, more=more), \
                        mock.patch.object(client_cli, "_system", lambda: system):
                    self.entry, self.off, self.asked = entry, off, []
                    self.recorder_status(**more)
                    code, out, err = self.client("status")
                    self.assertEqual((code, err), (0, ""))
                    told = system != "linux" and entry and off and not more
                    self.assertEqual(says in out, told)
                    self.assertEqual("The entry says" in out, told)
                    self.assertNotIn("And this.", out)
                    self.assertEqual(self.asked,
                                     ["client"] if more or system != "linux" else [])

    def answering(self, **answer):
        """A stand-in for the recorder's side of `allow`: it answers the request it finds. It
        looks for one as long as `answered` lets the command wait for the answer."""
        request = self.client_dirs.state / "allow-screen.request"

        def answer_it():
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    asked = json.loads(request.read_text(encoding="utf-8"))["id"]
                except (OSError, ValueError):
                    time.sleep(0.01)
                    continue
                (self.client_dirs.state / "capture.json").write_text(
                    json.dumps(dict(answer, consent_request=asked)), encoding="utf-8")
                return

        thread = threading.Thread(target=answer_it)
        thread.start()
        self.addCleanup(thread.join, 40)

    def allow(self, system="linux", seconds=1.0):
        """`jobos client allow`, with `seconds` to wait for the recorder's answer. A second is
        for the tests in which no answer comes and the wait has to run out."""
        with mock.patch.object(client_cli, "_system", lambda: system), \
                mock.patch.object(client_cli, "ALLOW_SECONDS", seconds):
            return self.client("allow")

    def answered(self, **answer):
        """`jobos client allow` while a recorder runs whose stand-in gives this answer. The
        command has half a minute to see it. Only a command that hangs uses that up, where a
        second ran out on a busy computer before the two threads had found each other."""
        self.recorder_status()
        self.answering(**answer)
        return self.allow(seconds=30)

    def test_allow_asks_through_the_recorder_and_tells_the_answer(self):
        code, out, err = self.answered(consent="granted", error="")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("shares the screen", out)

        code, out, err = self.answered(consent="denied", error="the dialog was closed")
        self.assertEqual(code, 1)
        self.assertIn("the dialog was closed", err)

        code, out, err = self.answered(consent="not_needed", error="")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Nothing to allow", out)

    def test_allow_says_what_to_choose_in_the_words_of_the_desktop(self):
        with mock.patch.object(gnome_extension, "state", return_value=""), \
                mock.patch.object(dialog, "for_allow", return_value="Click there.") as words:
            _, out, _ = self.answered(consent="granted", error="")
        self.assertEqual(out.splitlines()[0], "Click there.")
        words.assert_called_once_with(False)

    def test_allow_says_why_a_choice_that_is_no_screen_was_not_taken(self):
        code, _, err = self.answered(consent="needed", portal="error", error=linux.NOT_THEIRS)
        self.assertEqual((code, err), (
            1, "jobos: the screen is not shared: a new virtual screen was chosen in the desktop's "
               "dialog, on which there is nothing to record, and not your monitor. `jobos client "
               "allow` asks again.\n"))

    def test_allow_takes_no_earlier_answer_for_its_own(self):
        self.recorder_status()
        (self.client_dirs.state / "capture.json").write_text(
            json.dumps({"consent": "granted", "consent_request": "an earlier one"}),
            encoding="utf-8")
        code, _, err = self.allow()
        self.assertEqual(code, 1)
        self.assertIn("no answer", err)
        self.assertFalse((self.client_dirs.state / "allow-screen.request").exists(),
                         "the request is withdrawn, so that no dialog opens later")

    def test_check_lists_what_is_there_and_what_is_missing(self):
        from jobos.client.recorder import needs
        found = [needs.Need("ffmpeg", True, "/usr/bin/ffmpeg"),
                 needs.Need("ffmpeg's libopus", True),
                 needs.Need("xdpyinfo", False, "it tells whether the display answers")]
        with mock.patch.object(needs, "check", lambda cfg, system: found):
            code, out, _ = self.client("check")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[:3], [
            "ok       ffmpeg: /usr/bin/ffmpeg", "ok       ffmpeg's libopus",
            "missing  xdpyinfo: it tells whether the display answers"])
        self.assertIn("1 of 3 missing", out)
        with mock.patch.object(needs, "check", lambda cfg, system: found[:2]):
            code, out, _ = self.client("check")
        self.assertEqual(code, 0)
        self.assertIn("has what the recorder needs", out)

    def test_allow_needs_a_running_recorder(self):
        code, _, err = self.allow()
        self.assertEqual(code, 1)
        self.assertIn("jobos client run", err)
        self.assertFalse((self.client_dirs.state / "allow-screen.request").exists())

    def test_allow_names_the_command_that_starts_the_recorder_as_status_does(self):
        """Where an entry starts the recorder at login, `jobos client run` would run a second
        recorder in a terminal beside the one that the entry starts."""
        for entry, command in ((False, "jobos client run"), (True, "jobos client autostart on")):
            with self.subTest(entry=entry):
                self.entry, self.asked = entry, []
                code, out, err = self.allow()
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, "jobos: the recorder is not running, and it is the "
                                      "recorder that asks the desktop. Start it with: "
                                      f"{command}\n")
                self.assertEqual(self.asked, ["client"], "the recorder's entry is asked")

    def test_allow_asks_about_the_entry_only_for_a_recorder_that_does_not_run(self):
        """Asking may start a tool of the system, and a recorder that runs needs no start.
        Here it runs, and nobody answers the desktop's question."""
        self.entry = True
        self.recorder_status()
        code, out, err = self.allow()
        self.assertEqual(code, 1)
        self.assertIn("no answer", err)
        self.assertEqual(self.asked, [])

    def test_allow_on_windows_has_nothing_to_ask(self):
        with mock.patch.object(windows, "microphone_allowed", lambda: True):
            code, out, err = self.allow("win32")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Nothing to allow", out)
        self.assertFalse((self.client_dirs.state / "allow-screen.request").exists())

    def wait_for(self, condition, seconds=10, what="the condition"):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail(f"waited {seconds} s for {what}")


class Sizes(unittest.TestCase):
    def test_sizes_are_shown_in_a_readable_unit(self):
        shown = [client_cli._size(n) for n in (0, 999, 1000, 1_500_000, 2_300_000_000)]
        self.assertEqual(shown, ["0 bytes", "999 bytes", "1.0 KB", "1.5 MB", "2.3 GB"])


if __name__ == "__main__":
    unittest.main()
