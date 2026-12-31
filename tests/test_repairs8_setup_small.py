"""Four small things that `jobos setup` and `jobos client status` say: that the server has ended
while the first recording is waited for, that another program has the server's port, that the
recorder has not taken up a pause or its end yet, and how many recordings of the ring are still
to be delivered.

The setup runs on the computer of `tests/test_setup.py`, with a real server in a thread and a
clock that the tests move.
"""

import contextlib
import http.client
import io
import json
import os
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, cli, files, paths, ring, setup
from jobos.client import cli as client_cli
from jobos.client import describe, pairing, uploader
from jobos.client import run as client_run
from jobos.client.recorder import needs
from jobos.server import running
from tests import test_client_describe as described
from tests import test_setup as stand_ins
from tests.proof_stand_in import STRANGERS, StandIn

NOW = stand_ins.NOW
OTHER = stand_ins.OTHER     # how the setup asks what else answers, unreplaced

PAUSE = "The recorder runs and has not taken up the pause yet. That takes it a few seconds."
RESUME = ("The recorder runs and has not taken up the end of the pause yet. That takes it a few "
          "seconds.")
NOT_RECORDING = ("This computer is set up for Acme Ltd and is not recording now. What it records "
                 "is kept on this computer.")


class TheServerEnds(stand_ins.Computer):
    """The server ends while the setup waits for the first recording."""

    def ends_after(self, seconds, **options):
        """Run the setup as far as it goes, with a server that ends `seconds` after now."""
        self.clock.after(seconds, lambda: self.assertTrue(running.stop(self.dirs)))
        return self.first_run(job="Acme Ltd", yes=True, **options)

    def said(self, command):
        return (f"The JobOS server does not answer at {self.url} any more, so the waiting has "
                f"ended: {command} starts it again, and what is recorded until then is kept on "
                "this computer.\n")

    def test_the_wait_ends_and_the_entry_at_login_is_named(self):
        code, out, err = self.ends_after(45)
        self.assertEqual((code, err), (0, ""), "this computer is paired and records")
        self.assertEqual(self.clock.now, NOW + 50, "it was asked every ten seconds")
        self.assertInOrder(out, ["Ctrl-C ends the waiting",
                                 self.said("`jobos server autostart on`"),
                                 "This computer records for Acme Ltd", "What you may need"])
        self.assertNotIn("has not arrived", out)

    def test_a_server_that_the_person_started_is_started_again_by_hand(self):
        self.clock.after(90, self.serve)
        self.clock.after(200, self.recorder)
        code, out, err = self.ends_after(245, autostart=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + 250)
        self.assertIn(self.said("`jobos server run` in a terminal"), out)

    def test_a_server_that_ran_before_is_started_as_its_entry_says(self):
        """The setup did not start it, so the system is asked whether an entry does."""
        for entries, command in ((set(), "`jobos server run` in a terminal"),
                                 ({"server"}, "`jobos server autostart on`")):
            with self.subTest(entries=entries):
                pairing.clear(self.dirs)
                self.serve()
                self.starts.entries = entries
                code, out, err = self.ends_after(5)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(self.said(command), out)
                self.assertNotIn("ran already", out)

    def test_the_server_is_asked_every_ten_seconds_of_the_wait_and_not_more(self):
        asked, answers = [], setup.Setup.answers

        def asks(flow):
            asked.append(self.clock.now - NOW)
            return answers(flow)

        self.clock.after(95, lambda: self.deliver(NOW + 3))
        with mock.patch.object(setup.Setup, "answers", asks):
            code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("The first recording has arrived", out)
        self.assertEqual([at for at in asked if at], [10, 20, 30, 40, 50, 60, 70, 80, 90])

    def test_a_recording_that_has_arrived_is_shown_though_the_server_has_ended_since(self):
        self.clock.after(50, lambda: self.deliver(NOW + 3))
        code, out, err = self.ends_after(50)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("The first recording has arrived", out)
        self.assertNotIn("does not answer", out)

    def test_where_nothing_is_waited_for_the_server_is_not_asked(self):
        with mock.patch.object(setup.Setup, "gone", side_effect=AssertionError):
            code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err, self.clock.now), (0, "", NOW))

    def deliver(self, start):
        """Note a recording of this computer in the server's records, without its file."""
        self.records().record_segment(pairing.load(self.dirs).client, "acme-ltd",
                                      ring.segment_name("v", start), "v", start, 1_500_000,
                                      "0" * 64)


def program(test, answer):
    """A program that is no JobOS server and listens on a free port of this computer until the
    test `test` ends. It reads a request, sends the bytes `answer` and closes the connection.
    With None it answers nothing and waits for the other side to close. Returns the port."""

    class Handler(socketserver.StreamRequestHandler):
        timeout = 20

        def handle(self):
            while self.rfile.readline().strip():
                pass
            if answer is None:
                self.rfile.read()
            else:
                self.wfile.write(answer)

    listener = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    listener.daemon_threads = False
    thread = threading.Thread(target=listener.serve_forever, args=(0.02,))
    thread.start()
    test.addCleanup(listener.server_close)
    test.addCleanup(thread.join, 10)
    test.addCleanup(listener.shutdown)
    return listener.server_address[1]


def page(status, body):
    """An answer in HTTP with this status line and this text."""
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n{body}".encode("ascii")


PROGRAMS = {
    "a page": page("200 OK", "<html><body>It works!</body></html>"),
    "a refusal": page("404 Not Found", '{"error": "not_found"}'),
    "an answer that says nothing of a server": page("200 OK", "{}"),
    "an answer that is not ok": page("200 OK", '{"ok": false}'),
    "no HTTP": b"SSH-2.0-stand-in\r\n",
    "no answer": b"",
}
"""How a program that is no JobOS server answers what the setup asks, by what it gives."""


class ThePort(stand_ins.Computer):
    """Another program listens where the server of this computer would."""

    def listens_on(self, port):
        """The server's settings name this port, at which something listens."""
        self.port, self.url = port, f"http://127.0.0.1:{port}"
        (self.dirs.config / "server.json").write_text(
            json.dumps({"listen": f"127.0.0.1:{port}"}), encoding="utf-8")
        self.served = True      # so that the setup asks the port itself

    def flow(self):
        """A setup that has come to the step at which it looks for the server."""
        flow = setup.Setup(stand_ins.Person([], True), self.starts)
        flow.dirs, flow.url = self.dirs, self.url
        return flow

    def elsewhere(self):
        """How the server gets another port, as the setup says it."""
        return (f"with the setting listen in {self.dirs.config / 'server.json'}, as in "
                "{\"listen\": \"127.0.0.1:8770\"}, and run `jobos setup` again.")

    def named(self):
        """What the setup says of a program that is no JobOS server."""
        return (f"another program answers at 127.0.0.1:{self.port}, where the JobOS server "
                "would. End that program, or give the server another port " + self.elsewhere())

    def test_it_is_named_and_so_is_the_setting_that_gives_the_server_another_port(self):
        for name, answer in PROGRAMS.items():
            with self.subTest(answers=name):
                self.checked.clear()
                self.listens_on(program(self, answer))
                code, out, err = self.first_run(job="Acme Ltd", yes=True)
                self.assertEqual((code, err), (1, f"jobos: {self.named()}\n"))
                self.assertNotIn("The JobOS server answers", out)
                self.assertNotIn("Waiting for the server", out)
                self.assertEqual(self.starts.roles, [], "a server could not listen there")
                self.assertEqual(self.clock.now, NOW)
                self.assertIsNone(pairing.load(self.dirs))

    def test_one_that_answers_as_a_jobos_server_does_may_be_one(self):
        """This installation's from before an upgrade, for one. It is not said to answer as
        the server, and what ends it is said beside the setting."""
        stand_in = StandIn(self, STRANGERS["no proof"])
        self.listens_on(stand_in.port)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (1, (
            f"jobos: {running.no_proof('127.0.0.1', self.port)} Where another program has the "
            f"port, give the server another one {self.elsewhere()}\n")))
        self.assertNotIn("The JobOS server answers", out)
        self.assertEqual((self.starts.roles, stand_in.credentials()), ([], []))

    def test_the_proof_is_asked_for_once_more_right_before_the_token_is_sent(self):
        """Another program may have taken the port since the server answered there."""
        stand_in = StandIn(self, STRANGERS["a wrong proof"])
        self.listens_on(stand_in.port)
        with mock.patch.object(setup.Setup, "answers", lambda flow: True):
            code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err),
                         (1, f"jobos: {running.no_proof('127.0.0.1', self.port)}\n"))
        self.assertEqual(stand_in.credentials(), [])

    def test_only_what_a_program_did_tells_that_there_is_one(self):
        """The errors with which a request can fail, by whether a program was behind it."""
        program_or_not = {ConnectionResetError: True, ConnectionAbortedError: True,
                          BrokenPipeError: True, http.client.RemoteDisconnected: True,
                          http.client.BadStatusLine: True, http.client.IncompleteRead: True,
                          ConnectionRefusedError: False, TimeoutError: False,
                          PermissionError: False}
        for kind, there in program_or_not.items():
            def health(api):
                raise setup.Unreachable("the stand-in fails") from kind("a part of an answer")

            with self.subTest(kind), mock.patch.object(setup.Api, "health", health):
                self.assertEqual(OTHER(self.flow()), self.named() if there else "")

    def test_a_program_that_gives_no_answer_in_time_is_not_taken_for_another(self):
        """It may be the server of this computer, which has a lot to do. The setup goes on as
        where nothing answers, and what it starts says what keeps it from the port."""
        self.listens_on(program(self, None))
        with mock.patch.object(running, "ANSWER_SECONDS", 0.2):
            self.assertEqual(OTHER(self.flow()), "")
            self.assertIs(stand_ins.ASKS(self.flow()), False)

    def test_a_port_at_which_nothing_listens_has_no_other_program(self):
        self.assertEqual(OTHER(self.flow()), "")

    def test_a_server_that_comes_up_while_the_setup_looks_is_found(self):
        """As at login, where the system starts it at the same time."""
        def comes_up(flow):
            self.serve()
            return OTHER(flow)

        with mock.patch.object(setup.Setup, "other", comes_up):
            code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"The JobOS server answers at {self.url}.\n", out)
        self.assertEqual(self.starts.roles, ["client"])

    def test_the_server_that_answers_is_this_installations_own(self):
        """It alone can show that it holds the owner token."""
        self.serve()
        self.assertIs(stand_ins.ASKS(self.flow()), True)
        (self.dirs.config / "owner-token").write_text("another\n", encoding="utf-8")
        self.assertIs(stand_ins.ASKS(self.flow()), False)


class NotTakenUpYet(unittest.TestCase):
    """The recorder's line where a pause was made or ended after its last look."""

    TAKES_A_PAUSE = ("recording", "consent_needed", "locked", "dark", "opening", "share_ended")

    def lines(self, gate, paused=None, **more):
        return describe.lines(described.status(gate, **more), described.NOW, "darwin",
                              **({} if paused is None else {"paused": paused}))

    def test_a_pause_that_was_made_a_moment_ago(self):
        for gate in self.TAKES_A_PAUSE:
            self.assertEqual(self.lines(gate, True), [PAUSE], gate)

    def test_a_pause_that_was_ended_a_moment_ago(self):
        self.assertEqual(self.lines("paused", False), [RESUME])

    def test_where_the_two_agree_the_lines_are_those_from_before(self):
        """And so they are for a caller that does not know whether recording is paused."""
        for paused in (True, None):
            self.assertEqual(self.lines("paused", paused),
                             ["The recorder runs and waits: recording is paused."])
        for gate in (*self.TAKES_A_PAUSE, "unbound", "no_session", "a word of its own"):
            self.assertEqual(self.lines(gate, False), self.lines(gate), gate)

    def test_what_comes_before_a_pause_says_nothing_of_one(self):
        """A recorder that is not paired or has nobody's screen says so, paused or not. Of a
        word that JobOS does not know it is not known what a pause makes of it."""
        for gate in ("unbound", "no_session", "a word of its own"):
            self.assertEqual(self.lines(gate, True), self.lines(gate), gate)

    def test_what_else_the_recorder_reports_is_said_all_the_same(self):
        for gate, paused, line in (("recording", True, PAUSE), ("paused", False, RESUME)):
            said = self.lines(gate, paused, error="no microphone was found")
            self.assertEqual(said, [line, "It reports: no microphone was found"])

    def test_a_recorder_that_does_not_run_takes_nothing_up(self):
        for gate, paused in (("recording", True), ("paused", False)):
            [line] = self.lines(gate, paused, written=described.NOW - 3600)
            self.assertTrue(line.startswith("The recorder is not running"), line)


class ThisComputer(unittest.TestCase):
    """`jobos client status` on a computer whose recorder is its status file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}))
        self.enterContext(mock.patch.object(client_cli, "_starts_at_login", lambda: False))
        # The programs of the computer on which the tests run are not asked for.
        self.enterContext(mock.patch.object(needs, "programs_gone", lambda *_: []))
        self.dirs = paths.prepare(paths.dirs())
        self.ring = pairing.ring_dir(self.dirs)
        self.ring.mkdir(parents=True)

    def recorder(self, gate):
        found = dict(described.status(gate, written=time.time()), jobos=about.version())
        Path(self.ring, "status.json").write_text(json.dumps(found), encoding="utf-8")

    def client(self, *words):
        """The lines that `jobos client WORDS` prints."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["client", *words])
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue().splitlines()

    def test_the_first_status_after_a_pause_and_after_its_end(self):
        """The recorder writes its status once in a pass, so what `status` finds a moment
        after the command is the state from before it. On a computer that is not paired a recorder
        neither records nor pauses."""
        pairing.save(self.dirs, pairing.Pairing(
            server="http://127.0.0.1:1", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))
        self.recorder("recording")
        self.client("pause")
        paused = "Recording is paused. `jobos client resume` allows it again."
        self.assertEqual(self.client("status")[1:3], [PAUSE, paused])
        self.recorder("paused")
        self.assertEqual(self.client("status")[1:3], [
            "The recorder runs and waits: recording is paused.", paused])
        self.client("resume")
        self.assertEqual(self.client("status")[1], RESUME)
        self.recorder("recording")
        self.assertEqual(self.client("status")[1],
                         "The recorder is recording the screen and the sound.")

    def record(self, track, minutes, content=ring.CLUSTER):
        """A recording in the ring, of 2,000 bytes with its `content`. Returns its name."""
        name = ring.segment_name(track, stand_ins.T0 + minutes * 60)
        (self.ring / name).write_bytes(content.ljust(2000, b"\0"))
        return name

    def delivered(self, *names):
        """Note of these recordings that a server has confirmed them as they are."""
        files.write_json(client_run.uploaded_file(self.dirs), {
            segment.name: uploader._mark(segment) for segment in ring.list_segments(self.ring)
            if segment.name in names})

    def of_the_ring(self):
        """The line of the status about the ring, behind the place of the ring."""
        place = f" in the ring at {self.ring}"
        [line] = [line for line in self.client("status") if place in line]
        return line.replace(place, " /")

    def test_the_line_about_the_ring_says_what_is_still_to_be_delivered(self):
        self.assertEqual(self.of_the_ring(), "0 recordings (0 bytes) /.")
        first = self.record("v", 0)
        self.assertEqual(self.of_the_ring(), "1 recording (2.0 KB) /, 1 still to be delivered.")
        second = self.record("a", 0)
        self.assertEqual(self.of_the_ring(), "2 recordings (4.0 KB) /, 2 still to be delivered.")
        self.delivered(first)
        self.assertEqual(self.of_the_ring(), "2 recordings (4.0 KB) /, 1 still to be delivered.")
        self.delivered(first, second)
        self.assertEqual(self.of_the_ring(),
                         "2 recordings (4.0 KB) /, none still to be delivered.")

    def test_a_file_without_a_picture_or_a_sound_is_never_delivered_and_waits_for_nothing(self):
        self.delivered(self.record("v", 0))
        self.record("v", 5, content=b"a header")
        self.assertEqual(self.of_the_ring(),
                         "2 recordings (4.0 KB) /, none still to be delivered.")


class ThePauseInTheSetup(stand_ins.Computer):
    """The setup says of a pause what `jobos client status` says."""

    def test_a_computer_whose_recorder_has_yet_to_take_up_a_pause_is_not_said_to_record(self):
        pairing.paused_flag(self.dirs).touch()
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["Waiting for the recorder to record.", PAUSE,
                                 f"{NOT_RECORDING}\n{PAUSE}\n"])
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS, "as for one that is paused")
        self.assertNotIn("A recording is closed and delivered every", out)
        self.assertNotIn("This computer records", out)

    def test_a_pause_that_was_ended_is_said_to_have_been(self):
        self.gate = "paused"
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"{NOT_RECORDING}\n{RESUME}\n", out)


if __name__ == "__main__":
    unittest.main()
