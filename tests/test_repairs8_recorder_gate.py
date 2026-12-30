"""What the gate says on Wayland after the share of the screen could not be opened.

The recorder tries again on its own, each time after a longer while. Until a try has succeeded the
status says what the failure left it with, and not in turn that the share is being opened.
"""

import subprocess
import time
import unittest
from unittest import mock

from jobos import files
from jobos.client.recorder import linux
from tests import test_recorder_wayland as wayland

NEEDED = "consent_needed"


class AfterAFailure(wayland.Passes):
    """A recorder whose holder says how each opening went, or ends without a word."""

    def told(self):
        """What the status says after one more pass: the gate, and the fault beside it."""
        status = self.tick()
        return status["gate"], status["error"]

    def fails(self, error="no portal"):
        """The holder at work cannot open the share and ends. Returns what the status says
        then."""
        self.capture.holder.say(error=error)
        return self.told()

    def later(self):
        """The time for the next try has come (`linux.AGAIN_SECONDS`)."""
        self.assertGreater(self.capture.again_at, time.monotonic())
        self.capture.again_at = time.monotonic()

    def opens(self):
        """The holder at work opens the share. Returns what the status says then."""
        self.capture.holder.say(consent="granted")
        return self.told()

    def test_three_failures_in_a_row_are_one_opening_and_then_the_word_of_the_failure(self):
        silent = "the portal holder gave no answer"
        for fault, error in ((lambda holder: holder.say(error="no portal"), "no portal"),
                             (lambda holder: holder.says.close(), silent)):
            with self.subTest(error):
                self.capture, self.writers = wayland.stand_ins.recorder_of(self.cfg)
                self.holders.clear()
                said = []
                for _ in range(3):
                    said.append(self.told())
                    fault(self.capture.holder)
                    said.append(self.told())
                    self.assertEqual(self.told(), (NEEDED, error), "nothing is tried yet")
                    self.later()
                self.assertEqual(said, [("opening", "")] + [(NEEDED, error)] * 5)
                self.assertEqual(len(self.holders), 3)

    def test_the_share_that_opens_after_a_failure_is_recorded(self):
        self.tick()
        self.assertEqual(self.fails(), (NEEDED, "no portal"))
        self.later()
        self.assertEqual(self.told(), (NEEDED, "no portal"))
        self.assertEqual(self.opens(), ("recording", ""))
        self.assertTrue(all(writer.alive() for writer in self.writers))

    def test_once_a_share_has_opened_the_next_opening_is_called_one(self):
        """The desktop ends the share for a change of its screens."""
        self.tick()
        self.fails()
        self.later()
        self.assertEqual(self.ended(closed=True, why="displays")["gate"], "opening")
        self.assertFalse(self.capture.pause.exists())
        self.assertEqual(self.opens(), ("recording", ""))

    def test_a_persons_own_stop_after_a_failure_is_a_pause(self):
        self.tick()
        self.fails()
        self.later()
        self.assertEqual(self.ended(closed=True, why="")["gate"], "paused")
        self.assertTrue(self.capture.pause.exists())
        self.capture.pause.unlink()
        self.assertEqual(self.told(), ("opening", ""))

    def test_a_share_that_cannot_be_opened_again_keeps_the_word_as_well(self):
        """The holder of an open share is told to open a new one for the next feeder."""
        self.recording()
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(self.told(), ("opening", ""))
        self.assertEqual(self.fails(), (NEEDED, "no portal"))
        self.later()
        self.assertEqual(self.told(), (NEEDED, "no portal"))
        self.assertEqual(len(self.holders), 2)

    def test_a_holder_that_could_not_be_started_and_then_can_keeps_the_word_too(self):
        launch, refused = subprocess.Popen, FileNotFoundError(2, "No such file")

        def refuse(command, **options):
            if "hold" in command:
                raise refused
            return launch(command, **options)

        with mock.patch.object(subprocess, "Popen", refuse):
            for _ in range(2):
                self.assertEqual(self.told(), (NEEDED, str(refused)))
                self.later()
        self.assertEqual(self.told(), (NEEDED, str(refused)))
        self.assertEqual(len(self.holders), 1)
        self.assertEqual(self.opens(), ("recording", ""))

    def test_what_else_keeps_it_from_recording_is_said_all_the_same(self):
        self.tick()
        self.fails()
        self.wayland(LockedHint="yes")
        self.assertEqual(self.told()[0], "locked")
        self.wayland()
        self.assertEqual(self.told(), (NEEDED, "no portal"))
        self.capture.pause.touch()
        self.assertEqual(self.told()[0], "paused")
        self.capture.pause.unlink()
        self.assertEqual(self.told(), (NEEDED, "no portal"))
        self.capture.holder.say(waiting="dark")
        self.assertEqual(self.told()[0], "dark")

    def test_a_dialog_that_the_person_grants_ends_it(self):
        """With the wait for the next try, which could be a quarter of an hour by then."""
        self.tick()
        self.fails()
        files.write_json(self.capture.request, {"id": "one"})
        self.assertEqual(self.told(), (NEEDED, "no portal"))
        self.assertEqual(self.capture.holder.args[-1], "ask")
        self.assertEqual(self.opens(), ("recording", ""))
        self.assertEqual(self.ended(closed=True, why="displays")["gate"], "opening")

    def test_a_new_login_begins_anew(self):
        """What failed was the desktop of the login before."""
        self.tick()
        self.fails()
        self.login("wayland", sid="6", environment="WAYLAND_DISPLAY=wayland-4")
        self.assertEqual(self.told(), ("opening", ""))


if __name__ == "__main__":
    unittest.main()
