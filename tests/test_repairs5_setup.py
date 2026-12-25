"""`jobos setup` where the entry of a role is installed and the role does not run.

The computer is that of `tests/test_setup.py`: a temporary JOBOS_HOME, a real server in a
thread, a recorder that is its status file, and a stand-in for starting a role at login.
"""

import sys
import types
import unittest
from unittest import mock

import jobos
from jobos import setup
from jobos.client import pairing
from tests import test_setup as stand_ins

NOW = stand_ins.NOW
INSTALLED = "The stand-in's entry is installed: the role starts when you log in."
KEPT = ("the settings file of the role is refused\nThe role starts once the file is corrected, "
        "at the next login or with the stand-in's command again.")
ENDED = "the role ended right after its start. Its words are where the stand-in keeps them."


class StartsAndSaysThatItEnded(stand_ins.Starts):
    """A stand-in that starts the role as the system would, and says that it has ended: as
    of a role that takes longer to say that it runs than it was looked for."""

    def start(self, role):
        super().start(role)
        raise setup.NotRunning(INSTALLED, ENDED, True)


class ARoleThatItsSettingsKeepFromStarting(stand_ins.Computer):
    def test_without_the_server_the_setup_ends_and_waits_for_nothing(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertIn(INSTALLED, out.splitlines())
        self.assertEqual(err.splitlines(), [
            "jobos: the settings file of the role is refused",
            "The role starts once the file is corrected, at the next login or with the "
            "stand-in's command again.",
            "jobos: the setup cannot go on without the server. Run `jobos setup` again once "
            "the file is corrected."])
        self.assertEqual(self.clock.now, NOW, "a server that was not started was waited for")
        self.assertEqual(self.starts.roles, ["server"])
        self.assertIsNone(pairing.load(self.dirs))
        # The entry is installed. A server in a terminal beside it would be a second one
        # at the next login.
        self.assertNotIn("jobos server run", out + err)
        self.assertNotIn("Waiting for the server", out)

    def test_without_the_recorder_the_setup_goes_on_and_says_that_the_entry_is_there(self):
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0, "the computer is paired")
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertEqual(err.splitlines(), [
            "jobos: the settings file of the role is refused",
            "The role starts once the file is corrected, at the next login or with the "
            "stand-in's command again."])
        self.assertInOrder(out, [
            INSTALLED, "The recorder has not run yet. Start it with: jobos client autostart on",
            "The JobOS server starts at every login.", "The recorder starts at every login."])
        self.assertNotIn("    jobos client run", out)
        self.assertNotIn("Nothing starts it at login", out)

    def test_a_question_that_was_answered_is_followed_by_the_same_sentences(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(["On this computer", "Acme Ltd", None])
        self.assertEqual(code, 1)
        self.assertInOrder(out, ["Start the JobOS server now and at every login?", INSTALLED])
        self.assertIn("jobos: the settings file of the role is refused", err)


class ARoleThatEndedRightAfterItsStart(stand_ins.Computer):
    """The entry is installed and the role was started. Whether it runs by now is what the
    setup's own wait finds out, as after every start."""

    def test_a_server_that_does_not_answer_ends_the_setup_after_the_wait(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, ENDED, True)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertInOrder(out, [INSTALLED, "Waiting for the server to answer"])
        self.assertEqual(err.splitlines(), [
            f"jobos: {ENDED}",
            f"jobos: the server was started and does not answer at {self.url}. `jobos server "
            "run` in a terminal shows what keeps it; then run `jobos setup` again."])
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS)
        self.assertNotIn("    jobos server run", out)

    def test_a_server_that_answers_by_then_is_paired_with(self):
        self.starts = StartsAndSaysThatItEnded(self)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertEqual(err.splitlines(), [f"jobos: {ENDED}"] * 2, "once for each role")
        self.assertInOrder(out, [
            INSTALLED, "This computer now records for Acme Ltd.", INSTALLED,
            "The recorder is recording the screen and the sound.",
            "The JobOS server starts at every login.", "The recorder starts at every login."])

    def test_a_recorder_that_does_not_come_up_is_said_not_to_run_and_the_setup_ends_well(self):
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, ENDED, True)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err.splitlines()), (0, [f"jobos: {ENDED}"]))
        self.assertInOrder(out, [
            INSTALLED, "Waiting for the recorder to record.",
            "The recorder has not run yet. Start it with: jobos client autostart on",
            "The recorder starts at every login."])
        self.assertNotIn("    jobos client run", out)


class TheStarter(unittest.TestCase):
    """The setup's own way to start a role, against a stand-in for `jobos.autostart`."""

    def setUp(self):
        module = types.ModuleType("jobos.autostart")

        class Unsupported(Exception):
            pass

        class Failed(Exception):
            pass

        class NotRunning(Exception):
            def __init__(self, installed, said, started):
                super().__init__(said)
                self.installed, self.started = installed, started

        def on(role):
            raise self.answer

        module.Unsupported, module.Failed, module.NotRunning = Unsupported, Failed, NotRunning
        module.on = on
        self.module = module
        for patch in (mock.patch.dict(sys.modules, {"jobos.autostart": module}),
                      mock.patch.object(jobos, "autostart", module, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_entry_whose_role_does_not_run_is_raised_as_the_setup_knows_it(self):
        for said, started in ((KEPT, False), (ENDED, True)):
            with self.subTest(started=started):
                self.answer = self.module.NotRunning(INSTALLED, said, started)
                with self.assertRaises(setup.NotRunning) as raised:
                    setup.Starter().start("server")
                found = raised.exception
                self.assertEqual((found.installed, str(found)), (INSTALLED, said))
                self.assertIs(found.started, started)
                self.assertNotIsInstance(found, (setup.Failed, setup.Unsupported))

    def test_what_the_module_refuses_is_still_raised_as_a_refusal(self):
        for theirs, ours in ((self.module.Unsupported, setup.Unsupported),
                             (self.module.Failed, setup.Failed)):
            with self.subTest(ours):
                self.answer = theirs("A sentence that says why.")
                with self.assertRaises(ours):
                    setup.Starter().start("client")


if __name__ == "__main__":
    unittest.main()
