"""What `jobos client status` says of a server that does not answer.

The two computers are those of `tests/test_client_cli.py`: a real server in a thread, and a
client whose commands run as a person runs them. A server that does not answer is the
client's own interface raising what it raises then.
"""

import json
import time
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import pairing
from jobos.client import run as client_run
from jobos.client.api import Api, Unreachable
from tests import test_client_cli as their

T0 = their.T0


class Computers(their.TwoComputers):
    """The server and the client of `tests/test_client_cli.py`, with the client paired. The
    tests of that module are run there and not here a second time."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.join()[0], 0)
        self.known = pairing.load(self.client_dirs)

    def away(self):
        """Let no request of the client be answered for as long as the block runs."""
        def ask(api, method, path, body=None, headers=None):
            raise Unreachable(f"{api.server} did not answer: [Errno 111] Connection refused")
        return mock.patch.object(Api, "_ask", ask)


for _name in dir(their.TwoComputers):
    if _name.startswith("test_"):
        setattr(Computers, _name, None)


class TheServerThatDoesNotAnswer(Computers):
    def setUp(self):
        super().setUp()
        self.note = client_run.unanswered_file(self.client_dirs)

    def loop(self, report_every=0.0):
        """The upload loop of `jobos client run`, for the test to make its passes. With 0
        every pass reports to the server."""
        loop = client_run._Loop(self.client_dirs, 15.0, report_every)
        self.addCleanup(loop.close)
        return loop

    def unanswered(self, loop):
        with self.away(), self.assertRaises(Unreachable):
            loop.step()

    def noted(self):
        return json.loads(self.note.read_text(encoding="utf-8"))

    def said(self, since):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(since))
        return (f"The server at {self.url} has not answered since {when}. What is recorded "
                "waits in the ring until it does.")

    def status(self):
        code, out, err = self.client("status")
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def server_line(self):
        """The line that the status has for a server that does not answer, or None."""
        found = [line for line in self.status() if line.startswith("The server at ")]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def test_nothing_is_said_of_a_server_that_answers(self):
        self.record("v", T0)
        self.record("v", T0 + 300)
        loop = self.loop()
        loop.step()
        self.assertEqual(loop.last.sent, [ring.segment_name("v", T0),
                                          ring.segment_name("v", T0 + 300)])
        self.assertIsNone(self.server_line())
        self.assertFalse(self.note.exists())

    def test_the_status_says_since_when_the_server_has_not_answered(self):
        self.record("v", T0)
        before = int(time.time())
        self.unanswered(self.loop())
        note = self.noted()
        self.assertEqual(note, {"server": self.url, "client": self.known.client,
                                "since": note["since"]})
        self.assertIs(type(note["since"]), int)
        self.assertTrue(before <= note["since"] <= time.time(), note)
        lines = self.status()
        self.assertIn(self.said(note["since"]), lines)
        # It stands with the line that counts what waits, after what is said of the recorder.
        at = lines.index(self.said(note["since"]))
        self.assertEqual(lines[at - 1][:13], "The recorder ")
        self.assertIn(" in the ring at ", lines[at + 1])

    def test_the_moment_is_that_of_the_first_pass_that_was_not_answered(self):
        loop = self.loop()
        self.unanswered(loop)
        files.write_json(self.note, dict(self.noted(), since=T0))
        self.unanswered(loop)
        self.assertEqual(self.noted()["since"], T0)
        self.assertEqual(self.server_line(), self.said(T0))

    def test_the_line_is_gone_once_a_recording_has_gone_through(self):
        loop = self.loop(report_every=3600.0)
        loop.step()                         # the first pass reports, and no later one here
        name = self.record("v", T0)
        self.unanswered(loop)
        self.assertIsNotNone(self.server_line())
        loop.step()
        self.assertEqual(loop.last.sent, [name])
        self.assertIsNone(self.server_line())
        self.assertFalse(self.note.exists())

    def test_the_line_is_gone_once_a_report_has_gone_through(self):
        """A computer whose screen is locked records nothing, and still hears the server."""
        loop = self.loop()
        self.unanswered(loop)
        self.assertIsNotNone(self.server_line())
        loop.step()
        self.assertEqual(loop.last.sent, [])
        self.assertIsNone(self.server_line())
        self.assertFalse(self.note.exists())

    def test_a_pass_that_asks_the_server_nothing_leaves_the_line(self):
        loop = self.loop(report_every=3600.0)
        loop.step()
        name = self.record("v", T0)
        self.unanswered(loop)
        (pairing.ring_dir(self.client_dirs) / name).unlink()
        with mock.patch.object(Api, "_ask", side_effect=AssertionError("nothing is asked")):
            loop.step()
        self.assertEqual(self.server_line(), self.said(self.noted()["since"]))

    def test_a_note_of_another_pairing_says_nothing_of_this_server(self):
        self.unanswered(self.loop())
        note = self.noted()
        for other in ({"client": "another"}, {"server": "http://192.0.2.10:8760"}):
            with self.subTest(other):
                files.write_json(self.note, dict(note, **other))
                self.assertIsNone(self.server_line())
        files.write_json(self.note, note)
        self.assertIsNotNone(self.server_line())
        pairing.clear(self.client_dirs)
        self.assertEqual(self.status()[0], "Not paired. Pair this computer with: jobos client "
                                           "join SERVER CODE")
        self.assertIsNone(self.server_line())

    def test_a_note_that_cannot_be_read_says_nothing_of_the_server(self):
        self.unanswered(self.loop())
        note = self.noted()
        for content in (b'{"server": ', b"[1]", b"\xff\xfe", b""):
            with self.subTest(content):
                self.note.write_bytes(content)
                self.assertIsNone(self.server_line())
        for since in ("yesterday", None, True, [T0], T0 + 0.5):
            with self.subTest(since=since):
                files.write_json(self.note, dict(note, since=since))
                self.assertIsNone(self.server_line())
        files.write_json(self.note, note)
        real = files.read_json

        def refused(path, default=None):
            if path == self.note:
                raise PermissionError(13, "Permission denied")
            return real(path, default)

        with mock.patch.object(files, "read_json", refused):
            self.assertIsNone(self.server_line())
            self.assertIsNone(client_run.unanswered_since(self.client_dirs, self.known))
        self.assertEqual(self.server_line(), self.said(note["since"]))

    def test_a_note_that_cannot_be_kept_or_removed_does_not_end_the_pass_another_way(self):
        loop = self.loop()
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "No space left")):
            self.unanswered(loop)
        self.assertFalse(self.note.exists())
        self.unanswered(loop)
        with mock.patch.object(files, "remove", side_effect=PermissionError(13, "in use")):
            loop.step()
        self.assertTrue(self.note.exists())
        loop.step()
        self.assertFalse(self.note.exists())

    def test_the_pass_after_the_recorders_end_keeps_the_note_as_the_loop_does(self):
        name = self.record("v", T0)
        with self.away(), self.assertRaises(Unreachable):
            client_run.deliver_the_rest(self.client_dirs)
        self.assertEqual(self.server_line(), self.said(self.noted()["since"]))
        self.assertEqual(client_run.deliver_the_rest(self.client_dirs).sent, [name])
        self.assertIsNone(self.server_line())
        self.assertFalse(self.note.exists())

    def test_the_last_report_alone_removes_the_note_and_its_failure_writes_none(self):
        """Nothing waits in the ring then, which is what the line would say."""
        with mock.patch.object(Api, "status", side_effect=Unreachable("it did not answer")), \
                self.assertLogs("jobos.client", level="WARNING"):
            client_run.deliver_the_rest(self.client_dirs)
        self.assertFalse(self.note.exists())
        self.unanswered(self.loop())
        self.assertEqual(client_run.deliver_the_rest(self.client_dirs).sent, [])
        self.assertFalse(self.note.exists())

    def test_a_recording_that_the_last_pass_delivered_removes_the_note_without_a_report(self):
        name = self.record("v", T0)
        self.unanswered(self.loop())
        with mock.patch.object(Api, "status", side_effect=Unreachable("it did not answer")), \
                self.assertLogs("jobos.client", level="WARNING"):
            self.assertEqual(client_run.deliver_the_rest(self.client_dirs).sent, [name])
        self.assertFalse(self.note.exists())

    def test_a_pass_by_hand_keeps_the_note_as_the_loop_does(self):
        self.record("v", T0)
        with self.away():
            code, out, err = self.client("upload", "--once")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"jobos: {self.url} did not answer: [Errno 111] Connection "
                              "refused\n")
        self.assertEqual(self.server_line(), self.said(self.noted()["since"]))
        code, out, err = self.client("upload", "--once")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Sent 1 recording", out)
        self.assertIsNone(self.server_line())
        self.assertFalse(self.note.exists())

    def test_the_status_for_a_program_does_not_tell_of_it(self):
        self.unanswered(self.loop())
        code, out, err = self.client("status", "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(sorted(json.loads(out)), [
            "agent_entries", "call", "client", "deletions", "deletions_unreadable", "pairing",
            "paused", "recorder", "ring", "waiting"])


if __name__ == "__main__":
    unittest.main()
