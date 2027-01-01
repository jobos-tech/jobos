"""`jobos setup` on a computer that is paired already: it looks whether the recorder runs, and gets
one going that does not.

The computer, the person and what starts a role are the stand-ins of `tests/test_setup.py`. The
steps of a first run that have no place here fail the test where one of them is taken.
"""

import unittest
from unittest import mock

from jobos import setup
from jobos.client import pairing
from tests import test_setup as stand_ins

PAIRED = ("This computer is already paired: what it records is for Acme Ltd and goes to "
          "http://192.0.2.10:8760.")
AWAY = "The recorder does not run, and nothing is recorded until it does."
NOTHING = "There is nothing to set up. `jobos client status` says what the recorder is doing."
LEAVE = ("There is nothing to set up. `jobos client status` says what the recorder is doing, and "
         "`jobos client leave` ends this pairing first where this computer is to record for "
         "another server.")
LEAVE_JOB = LEAVE.replace("another server", "another job")
ASKS = "Start the recorder now and at every login?"
RECORDS = "The recorder is recording the screen and the sound."
LATER = ("`jobos client status` says later how it stands, and `jobos client check` whether "
         "something that it needs is missing.")

OF_A_FIRST_RUN = ("where", "which_job", "serve", "pair", "first_recording", "agent", "summary",
                  "answers", "other")
"""What the setup does on a computer that is not paired and has no place on one that is."""


class Paired(stand_ins.Computer):
    """A computer that is paired with a server elsewhere, and whose recorder has stopped."""

    def setUp(self):
        super().setUp()
        self.made = pairing.Pairing(
            server="http://192.0.2.10:8760", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"})
        pairing.save(self.dirs, self.made)
        self.recorder(state="stopped")
        # What is said of applications that are left out is that of the system of these tests.
        self.enterContext(mock.patch.object(setup.Setup, "what_is_left_out"))
        for step in OF_A_FIRST_RUN:
            self.enterContext(mock.patch.object(setup.Setup, step, side_effect=AssertionError(
                f"the step {step} of a first run was taken")))

    def again(self, answers=(), **options):
        """`jobos setup` once more. Returns its status, what it said below the three lines on
        what JobOS does here, and its errors."""
        code, out, err = self.first_run(answers, **options)
        self.assertEqual(pairing.load(self.dirs), self.made, "the pairing is left as it is")
        lines = out.splitlines()
        self.assertEqual(lines[3:4], [""], f"JobOS says what it does here first, not {err}")
        return code, lines[4:], err


class WhoseRecorderDoesNotRun(Paired):
    def test_the_recorder_is_started_and_nothing_else_of_a_first_run_is_done(self):
        code, said, err = self.again([None])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(said, [
            PAIRED, AWAY, "This computer has what the recorder needs.", ASKS, "  1  Yes.",
            "  2  No: I start it myself, with `jobos client run` in a terminal.",
            "The client is started and starts at every login, says the stand-in.", RECORDS])
        self.assertEqual(self.starts.roles, ["client"])
        self.assertEqual(self.person.questions, [ASKS])
        self.assertEqual(self.checked, ["linux"])

    def test_no_sentence_says_that_the_computer_records_before_its_recorder_runs(self):
        _, said, _ = self.again([None])
        before = " ".join(said[:said.index(ASKS)])
        for words in ("records for", "is recording", "nothing to set up"):
            self.assertNotIn(words, before)

    def test_a_recorder_that_never_runs_gives_status_1(self):
        self.starts.forgets.add("client")
        code, said, err = self.again([None])
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(self.starts.roles, ["client"])
        self.assertEqual(self.clock.now, stand_ins.NOW + setup.WAIT_SECONDS)
        self.assertTrue(said[-2].startswith("The recorder is stopped since "), said[-2])
        self.assertTrue(said[-2].endswith(". Start it with: jobos client autostart on"), said[-2])
        self.assertEqual(said[-1], LATER)

    def test_a_recorder_that_runs_and_does_not_record_yet_gives_status_0(self):
        self.gate = "locked"
        code, said, err = self.again([None])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(said[-2:], ["The recorder runs. The screen is locked, so nothing is "
                                     "recorded.", LATER])

    def test_settings_that_cannot_be_read_give_status_1_and_start_nothing(self):
        settings = self.dirs.config / "recorder.json"
        settings.write_text("[1, 2]", encoding="utf-8")
        code, said, err = self.again()
        self.assertEqual((code, said), (1, [PAIRED, AWAY]))
        self.assertTrue(err.startswith(f"jobos: cannot read {settings}: "), err)
        self.assertEqual(self.starts.roles, [])

    def test_where_nobody_can_be_asked_the_recorder_is_started_as_in_a_first_run(self):
        """The setup does not ask here where the recordings go, so no option has to say it."""
        for options in ({"yes": True}, {"terminal": False}, {"yes": True, "job": "Acme Ltd"}):
            with self.subTest(options):
                self.recorder(state="stopped")
                self.starts.roles.clear()
                code, said, err = self.again(**options)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(said[3:], [
                    "Starting the recorder, now and at every login.",
                    "The client is started and starts at every login, says the stand-in.", RECORDS])
                self.assertEqual((self.person.questions, self.starts.roles), ([], ["client"]))

    def test_a_person_who_starts_it_by_hand_is_waited_for(self):
        for runs, options in ((True, {}), (False, {}), (True, {"autostart": False})):
            with self.subTest(runs=runs, options=options):
                self.recorder(state="stopped")
                began = self.clock.now
                if runs:
                    self.clock.after(200, self.recorder)
                code, said, err = self.again([] if options else ["No"], **options)
                self.assertEqual((code, err), (0 if runs else 1, ""))
                self.assertIn("    jobos client run", said)
                self.assertEqual(self.clock.now - began, 200 if runs else setup.BY_HAND_SECONDS)
        self.assertEqual(self.starts.roles, [])

    def test_the_system_has_its_question_asked_on_the_way(self):
        self.gate = "consent_needed"
        code, said, err = self.again([None, ""])        # the Enter that brings the dialog
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.allowed, ["consent_needed"])
        self.assertEqual(said[-2:], ["The stand-in for the system allows the recording.", RECORDS])


class WhoseRecorderRuns(Paired):
    def test_nothing_is_started_and_the_computer_is_told_so(self):
        self.recorder()
        self.starts.entries.add("client")
        for options in ({}, {"yes": True}, {"terminal": False}, {"job": "Acme", "yes": True}):
            with self.subTest(options):
                self.assertEqual(self.again(**options), (0, [PAIRED, NOTHING], ""))
        # The system is asked for the entry, which can be gone or switched off.
        self.assertEqual((self.starts.roles, set(self.starts.asked), self.checked),
                         ([], {"client"}, ["linux"] * 4))


class ThatIsToRecordForAnotherServer(Paired):
    def test_nothing_is_started_for_the_pairing_that_is_to_end(self):
        for state in ("running", "stopped"):
            with self.subTest(recorder=state):
                self.recorder(state=state)
                self.assertEqual(self.again(join="http://192.0.2.20:8760 AAAA-AAAA-AAAA"),
                                 (0, [PAIRED, LEAVE], ""))
        self.assertEqual((self.starts.roles, self.checked), ([], ["linux"] * 2))


class ThatIsToRecordForAnotherJob(Paired):
    """Whoever types the name of a job wants this computer to record for that one."""

    def test_nothing_is_started_for_the_pairing_that_is_to_end(self):
        """The screen of the new job would be recorded for the earlier one, and with `--yes` nobody
        is asked before."""
        self.starts.entries.add("client")
        self.starts.switched_off.add("client")
        for state in ("running", "stopped"):
            for options in ({}, {"yes": True}, {"terminal": False}):
                with self.subTest(recorder=state, options=options):
                    self.recorder(state=state)
                    self.assertEqual(self.again(job="Globex", **options),
                                     (0, [PAIRED, LEAVE_JOB], ""))
                    self.assertEqual(self.checked, ["linux"])
                    self.checked.clear()
        self.assertEqual((self.starts.roles, self.starts.asked), ([], []))

    def test_a_name_that_gives_another_short_name_is_that_of_another_job(self):
        for name in ("acme-ltd", "Acme Ltd 2", "Acm"):
            with self.subTest(name):
                self.assertEqual(self.again(job=name)[1], [PAIRED, LEAVE_JOB])
        self.assertEqual(self.starts.roles, [])

    def test_the_job_of_the_pairing_is_known_by_its_short_name_and_by_its_name(self):
        """The short name need not come from the name: `jobos server job add` is given both."""
        for name in ("acme", "Acme", " ACME ", "Acme Ltd", " Acme  Ltd "):
            with self.subTest(name):
                self.recorder(state="stopped")
                self.starts.roles.clear()
                code, said, err = self.again(job=name, yes=True)
                self.assertEqual((code, err, self.starts.roles), (0, "", ["client"]))
                self.assertEqual(said[:2], [PAIRED, AWAY])


if __name__ == "__main__":
    unittest.main()
