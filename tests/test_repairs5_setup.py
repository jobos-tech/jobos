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


class ARoleThatItsSettingsKeepFromStarting(stand_ins.Computer):
    def test_without_the_server_the_setup_ends_and_waits_for_nothing(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT)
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
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, KEPT)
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
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT)
        code, out, err = self.first_run(["On this computer", "Acme Ltd", None])
        self.assertEqual(code, 1)
        self.assertInOrder(out, ["Start the JobOS server now and at every login?", INSTALLED])
        self.assertIn("jobos: the settings file of the role is refused", err)


class TheStarter(unittest.TestCase):
    """The setup's own way to start a role, against a stand-in for `jobos.autostart`."""

    def setUp(self):
        module = types.ModuleType("jobos.autostart")

        class Unsupported(Exception):
            pass

        class Failed(Exception):
            pass

        class NotRunning(Exception):
            def __init__(self, installed, said):
                super().__init__(said)
                self.installed = installed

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
        self.answer = self.module.NotRunning(INSTALLED, KEPT)
        with self.assertRaises(setup.NotRunning) as raised:
            setup.Starter().start("server")
        self.assertEqual((raised.exception.installed, str(raised.exception)), (INSTALLED, KEPT))
        self.assertNotIsInstance(raised.exception, (setup.Failed, setup.Unsupported))

    def test_what_the_module_refuses_is_still_raised_as_a_refusal(self):
        for theirs, ours in ((self.module.Unsupported, setup.Unsupported),
                             (self.module.Failed, setup.Failed)):
            with self.subTest(ours):
                self.answer = theirs("A sentence that says why.")
                with self.assertRaises(ours):
                    setup.Starter().start("client")


if __name__ == "__main__":
    unittest.main()
