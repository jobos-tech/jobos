"""What `jobos client status` says of JobOS's icon: that none runs, that macOS does not show its
notifications, and what a Linux computer lacks for it. An icon by which the person misses nothing is
not spoken of.

The computer is that of `tests/care_client_support.py`. The system that the test runs on has an icon
here, and the test says whether one runs.
"""

import sys
import unittest
from unittest import mock

from jobos import autostart, files
from jobos.client import icon, icon_linux, pairing
from tests import care_client_support as support

MISSING = ("The icon does not run, so nobody tells you when the recording stops. `jobos client "
           "icon on` starts it.")
REFUSED = ("macOS shows no notifications of JobOS, so its icon alone says when nothing is "
           "recorded. To change that, open System Settings, Notifications, JobOS, and switch on "
           "Allow notifications.")
ASKED = ("macOS asks whether JobOS may give notifications. The question stands at the top right of "
         "the screen, maybe between others, with the title \"JobOS\" Notifications. Put the mouse "
         "on it, choose Options, and then Allow. A click anywhere else on it counts as a no, and "
         "so does a question that nobody has answered once the icon ends.")


class OfTheIcon(support.Computer):
    def setUp(self):
        super().setUp()
        self.runs, self.shows = False, ["the face"]
        self.enterContext(mock.patch.dict(icon._FACES, {autostart._system(): None}, clear=True))
        self.enterContext(mock.patch.object(icon, "runs", lambda dirs: self.runs))
        self.enterContext(mock.patch.object(icon, "_locked", lambda: False))
        self.enterContext(mock.patch.object(icon_linux, "command", lambda: self.shows))

    def tells(self, notifications, place=None):
        """The icon runs and has said this of its notifications and of its place."""
        self.runs = True
        files.write_json(files.private_dir(self.dirs.state / "front") / "icon.json",
                         {"pid": 4713, "notifications": notifications, "place": place})

    def says(self):
        """The lines between the one on the ring and the one on the reader of the chats, which is
        the last."""
        status, out, err = self.command("status")
        self.assertEqual((status, err), (0, ""))
        lines = out.splitlines()
        [at] = [number for number, line in enumerate(lines) if " in the ring at " in line]
        self.assertEqual(lines[-1], "The reader of your chats is off.")
        self.assertNotIn("icon", " ".join(lines[:at]))
        return lines[at + 1:-1]

    def test_that_none_runs_is_said_with_what_is_missed_and_what_starts_it(self):
        self.assertEqual(self.says(), [MISSING])

    def test_one_that_runs_as_it_should_is_not_spoken_of(self):
        """None is what an icon has told that has started a moment ago, and what one of a system
        tells that asks nobody."""
        for notifications in ("allowed", "unasked", None):
            with self.subTest(notifications):
                self.tells(notifications)
                self.assertEqual(self.says(), [])

    def test_notifications_that_macos_does_not_show_are_said_with_the_way_to_them(self):
        for notifications, said in (("refused", REFUSED), ("asked", ASKED)):
            with self.subTest(notifications):
                self.tells(notifications)
                self.assertEqual(self.says(), [said])

    def test_what_an_icon_had_told_that_was_killed_counts_no_more(self):
        self.tells("refused")
        self.runs = False
        self.assertEqual(self.says(), [MISSING])

    @unittest.skipUnless(sys.platform == "linux", "of the desktops of Linux")
    def test_what_a_linux_computer_lacks_for_it_is_said(self):
        self.tells(None, place=True)
        self.assertEqual(self.says(), [])
        self.tells(None, place=False)
        self.assertEqual(self.says(), [icon_linux.NO_PLACE])
        # That none runs is not all then: the command that starts it would only say this.
        self.runs, self.shows = False, []
        self.assertEqual(self.says(), [icon_linux.NO_BINDINGS])

    def test_a_computer_that_is_not_paired_misses_nothing(self):
        """It is not meant to record, and the icon would tell it nothing either."""
        pairing.settings_file(self.dirs).unlink()
        _, out, _ = self.command("status")
        self.assertTrue(out.startswith("Not paired."), out)
        self.assertNotIn("icon", out)

    def test_a_system_that_has_no_icon_has_no_word_of_one(self):
        with mock.patch.dict(icon._FACES, clear=True):
            self.assertEqual(self.says(), [])


if __name__ == "__main__":
    unittest.main()
