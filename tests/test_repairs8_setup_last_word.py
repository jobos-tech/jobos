"""What `jobos setup` says at its end of a computer that does not record, and what comes after
the system's question about the screen: a wait whose seconds are shown, or none.

The computer is that of `tests/test_setup.py`: a temporary JOBOS_HOME, a real server in a
thread, a recorder that is its status file, and a clock that the tests move.
"""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from jobos import paths, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import macos
from tests import test_setup as stand_ins

NOW = stand_ins.NOW
MINUTE = setup.WAIT_SECONDS

RECORDS = "This computer records for Acme Ltd, and the recordings are kept on this computer."
SET_UP = ("This computer is set up for Acme Ltd and is not recording now. What it records is "
          "kept on ")
NOT_ALLOWED = ("The recorder runs, but the desktop has not been allowed to share the screen. "
               "Allow it with: jobos client allow")


def left(seconds):
    """The row of the wait with this many seconds left."""
    return f"Waiting for the recorder to record, {seconds} s left."


class GoesOn(stand_ins.Clock):
    """A clock that goes on by an eighth of a second from one reading to the next."""

    def __call__(self):
        self.now += 0.125
        return self.now


class AfterTheSystemsQuestion(stand_ins.Computer):
    """The recorder waits to be allowed to see the screen, and the setup has the person
    asked."""

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"

    def test_a_refusal_ends_the_wait_and_the_computer_is_not_said_to_record(self):
        self.allows = False
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 0, "the computer is paired")
        self.assertEqual(self.allowed, ["consent_needed"], "asked once")
        self.assertIn("the dialog was closed", err)
        self.assertEqual(self.clock.now, NOW, "nothing changes without the person")
        self.assertEqual(self.person.progressed, [])
        self.assertNotIn("This computer records", out)
        self.assertInOrder(out, [NOT_ALLOWED, "`jobos client status` says later how it stands",
                                 SET_UP + "this computer.\n" + NOT_ALLOWED + "\n",
                                 "The JobOS server starts at every login.",
                                 "What you may need afterward:"])

    def answers_and_records(self, status, after=None):
        """Run the setup with a person whose answer has `jobos client allow` end with
        `status`, and with a recorder that records `after` as many seconds, if it does."""
        def allow(args):
            if after is not None:
                self.clock.after(after, lambda: self.recorder("recording"))
            return status

        with mock.patch.object(client_cli, "_allow", allow):
            return self.first_run(job="Acme Ltd", yes=True, wait=False)

    def test_after_an_answer_that_allows_it_the_seconds_left_are_shown_in_one_row(self):
        code, out, err = self.answers_and_records(0, after=30)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.progressed, [left(n) for n in range(60, 30, -1)])
        self.assertEqual(self.clock.now, NOW + 30, "until it records, and no longer")
        self.assertInOrder(out, ["The recorder is recording the screen and the sound.", RECORDS])

    def test_the_wait_after_such_an_answer_ends_with_its_seconds(self):
        code, out, err = self.answers_and_records(0)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.progressed, [left(n) for n in range(60, 0, -1)])
        self.assertEqual(self.clock.now, NOW + MINUTE)
        self.assertInOrder(out, [NOT_ALLOWED, SET_UP, NOT_ALLOWED])

    def test_a_part_of_a_second_is_shown_as_a_second(self):
        """A real clock is read between two whole seconds. The row begins with the whole
        minute, and it does not say that no second is left while the wait goes on."""
        self.clock = GoesOn(NOW)
        self.clock.passes.append(self.recorder_writes)
        code, out, err = self.answers_and_records(0)
        self.assertEqual((code, err), (0, ""))
        shown = self.person.progressed
        self.assertEqual((shown[0], shown[-1]), (left(60), left(1)))

    def test_the_seconds_are_not_shown_before_the_question(self):
        """Until the system is asked, the recorder is waited for as after every start."""
        self.gate = "opening"
        self.clock.after(20, lambda: self.recorder("consent_needed"))
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.clock.now, self.person.progressed), (NOW + 20, []))
        self.assertIn(RECORDS, out)


class ARecorderInATerminalOnAMac(stand_ins.Computer):
    """The person starts the recorder by hand. It has the permissions of its terminal, which
    the person gives in another window of it, and the setup looks for five minutes whether
    the recorder still waits for them."""

    system = "darwin"

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"
        app = self.tmp / "recorder"
        app.write_text("", encoding="utf-8")
        found = mock.patch.object(macos, "app_program", lambda cfg: str(app))
        found.start()
        self.addCleanup(found.stop)
        self.clock.after(5, self.serve)
        self.clock.after(10, self.recorder)

    def test_five_minutes_without_an_answer_are_not_followed_by_a_sixth(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + 10 + setup.BY_HAND_SECONDS)
        self.assertEqual(self.person.progressed, [])
        self.assertIn(SET_UP, out)

    def test_what_the_person_allows_there_is_followed_by_the_wait_for_the_recording(self):
        self.clock.after(100, lambda: self.recorder("opening"))
        self.clock.after(110, lambda: self.recorder("recording"))
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.progressed, [left(n) for n in range(60, 50, -1)])
        self.assertEqual(self.clock.now, NOW + 110)
        self.assertIn(RECORDS, out)


class TheSummary(stand_ins.Computer):
    """Whether this computer records is asked anew at the end of the setup."""

    def test_a_computer_that_records_is_said_to(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(RECORDS + "\nThe JobOS server starts at every login.\n", out)
        self.assertNotIn("is set up for", out)

    def test_a_recording_that_ended_during_the_wait_is_not_said_to_go_on(self):
        self.clock.after(100, lambda: self.recorder("share_ended"))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, [
            "The recorder is recording the screen and the sound.",
            SET_UP + "this computer.\nThe recorder runs. The desktop has just ended the sharing "
                     "of the screen.\n", "The recorder starts at every login."])
        self.assertNotIn("This computer records", out)

    def test_a_recorder_that_ended_during_the_wait_is_said_to_start_as_its_entry_starts_it(self):
        self.clock.after(100, lambda: self.recorder(state="stopped"))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        said = out[out.index(SET_UP):].splitlines()[1]
        self.assertRegex(said, r"^The recorder is stopped since [0-9: -]+\. Start it with: "
                               r"jobos client autostart on$")

    def test_a_recorder_that_began_to_record_after_its_minute_is_said_to_record(self):
        self.gate = "locked"
        self.hermes_is_installed()

        def the_screen_is_unlocked():
            self.recorder("recording")
            return "No"

        code, out, err = self.first_run([None, None, the_screen_is_unlocked], job="Acme Ltd")
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["The screen is locked, so nothing is recorded.", RECORDS])
        self.assertNotIn("is set up for", out)

    def test_the_two_roles_that_ran_before_are_said_to_while_they_run(self):
        self.serve()
        self.recorder()
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, [
            RECORDS, "The JobOS server ran already, and this setup did not change how it is "
                     "started.", "The recorder ran already, and this setup did not change how "
                                 "it is started."])

    def test_a_server_that_ran_before_and_has_ended_is_not_said_to_run(self):
        self.serve()
        self.recorder()
        self.clock.after(100, lambda: setattr(self, "served", False))
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, autostart=False)
        self.assertEqual(code, 0)
        self.assertNotIn("The JobOS server ran already", out)
        self.assertInOrder(out, [RECORDS, "The recorder ran already"])

    def test_a_recorder_that_ran_before_and_has_ended_is_not_said_to_run(self):
        self.serve()
        self.recorder()
        self.clock.after(100, lambda: self.recorder(state="stopped"))
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, autostart=False)
        self.assertEqual(code, 0)
        self.assertNotIn("The recorder ran already", out)
        self.assertInOrder(out, [SET_UP, "The recorder is stopped since ",
                                 "Start it with: jobos client run\n",
                                 "The JobOS server ran already"])


class WithAServerOnAnotherComputer(stand_ins.Computer):
    """The server runs elsewhere, here under a second JOBOS_HOME."""

    def test_where_the_recordings_are_kept_is_said_of_a_computer_that_does_not_record(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "server")}):
            elsewhere = paths.prepare(paths.dirs())
        (elsewhere.config / "server.json").write_text(
            json.dumps({"listen": f"127.0.0.1:{self.port}"}), encoding="utf-8")
        self.serve(elsewhere)
        store = self.records(elsewhere)
        store.add_job("acme", "Acme Ltd")
        self.gate = "locked"
        code, out, err = self.first_run(join=f"{self.url} {store.invite('acme')}", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, [f"{SET_UP}the server at {self.url}.\n",
                                 "The recorder runs. The screen is locked, so nothing is "
                                 "recorded.\n"])


class WhatTheRecorderAnswered(unittest.TestCase):
    """`jobos client allow` says every answer of the recorder in a sentence."""

    def said(self, **answer):
        """What the command says of `answer`: its status, its output and its errors."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = client_cli._answered(answer)
        return code, out.getvalue(), err.getvalue()

    def test_a_question_that_was_closed_or_refused_is_said_to_be(self):
        for error in ("", None):
            self.assertEqual(self.said(consent="denied", error=error), (
                1, "", "jobos: the screen is not shared: the desktop's question was closed or "
                       "refused. `jobos client allow` asks again.\n"))

    def test_a_desktop_that_wants_to_ask_first_is_said_to(self):
        self.assertEqual(self.said(consent="needed", error=""), (
            1, "", "jobos: the screen is not shared: the desktop has to ask you first. `jobos "
                   "client allow` has it ask.\n"))

    def test_an_error_of_the_recorder_is_the_sentence(self):
        for consent in ("denied", "needed", "unknown"):
            self.assertEqual(self.said(consent=consent, error="no local graphical session"), (
                1, "", "jobos: the screen is not shared: no local graphical session\n"))

    def test_it_is_also_where_the_desktop_has_shared_the_screen_before(self):
        """The recorder keeps that word for the next time it opens the share."""
        self.assertEqual(
            self.said(consent="granted", portal="closed", error="no local graphical session"),
            (1, "", "jobos: the screen is not shared: no local graphical session\n"))

    def test_a_share_that_is_open_is_said_to_be_whatever_fault_there_is(self):
        code, out, err = self.said(consent="granted", portal="open", error="no picture yet")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("The desktop shares the screen with the recorder", out)

    def test_no_other_word_of_the_recorder_is_shown_to_the_person(self):
        for consent in ("unknown", "a_word_of_a_newer_recorder", None):
            code, out, err = self.said(consent=consent, error="")
            self.assertEqual((code, out), (1, ""))
            self.assertEqual(err, "jobos: the screen is not shared, and the recorder did not "
                                  "say why. `jobos client status` says how it stands.\n")

    def test_the_two_answers_that_need_nothing_more_are_said_as_before(self):
        code, out, err = self.said(consent="granted", error="")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("The desktop shares the screen with the recorder", out)
        code, out, err = self.said(consent="not_needed", error="")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Nothing to allow: on X11", out)


if __name__ == "__main__":
    unittest.main()
