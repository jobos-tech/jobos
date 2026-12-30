"""What a person is told of the dialog in which a Linux desktop asks which screen JobOS may see. The
desktop is the variable `XDG_CURRENT_DESKTOP`, and the monitors are files as the kernel has them.

That the setup and `jobos client allow` say it is held by their own tests, and what becomes of a
choice that is no screen by `tests/test_recorder_linux.py`.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.client import dialog
from jobos.client.recorder import linux


def desktop(names):
    """The desktop of this login has these names. Nobody is asked for them."""
    return mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": names})


class Desktops(unittest.TestCase):
    def test_a_desktop_can_have_several_names(self):
        for names, found in (("KDE", ["kde"]), ("ubuntu:GNOME", ["ubuntu", "gnome"])):
            with desktop(names):
                self.assertEqual(linux.desktops(), found)

    def test_a_program_that_the_desktop_did_not_start_has_them_from_the_service_manager(self):
        """As a command that was typed over ssh, and the recorder."""
        for printed, found in (("LANG=C\nXDG_CURRENT_DESKTOP=KDE\n", ["kde"]), ("LANG=C\n", [])):
            with desktop(""), mock.patch.object(linux, "_output", return_value=printed) as asked:
                self.assertEqual(linux.desktops(), found)
                asked.assert_called_once_with("systemctl", "--user", "show-environment")
        with desktop("KDE"), mock.patch.object(linux, "_output", side_effect=AssertionError):
            self.assertEqual(linux.desktops(), ["kde"])


class Words(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.kernel = Path(directory.name)
        self.enterContext(mock.patch.object(dialog, "CONNECTORS", self.kernel))

    def connector(self, name, says):
        (self.kernel / name).mkdir()
        (self.kernel / name / "enabled").write_text(f"{says}\n")

    @staticmethod
    def said():
        return dialog.before_it(), dialog.for_allow(False)

    def test_on_kde_a_click_on_the_monitor_is_the_answer(self):
        with desktop("KDE"):
            before, asked = self.said()
        for text in before, asked:
            self.assertIn("click on your monitor, which stands there under the name of its maker. "
                          "That click is the answer. Leave \"Allow restoring on future sessions\" "
                          "ticked. \"New Virtual Output\" and \"Rectangular Region\" are not your "
                          "screen.", text)
            self.assertNotIn("Share.", text)
        self.assertTrue(before.startswith('KDE\'s is called "Screen Sharing", and the application '
                                          "of which it speaks is JobOS: click"), before)
        self.assertTrue(asked.startswith("If the desktop asks which screen to share, click"), asked)

    def test_kde_has_an_entry_for_all_screens_where_there_are_several(self):
        whole = (', or on "Full Workspace", which is all of your screens in one picture. That '
                 "click is the answer.")
        # The lid of a laptop is closed: its own screen is connected, and it is off.
        for name, says, several in (("card1-eDP-1", "disabled", False),
                                    ("card1-DP-1", "enabled", False),
                                    ("card1-HDMI-A-1", "enabled", True)):
            self.connector(name, says)
            with self.subTest(name), desktop("KDE"):
                for text in self.said():
                    self.assertIs(whole in text, several)
                    self.assertIs("Full Workspace" in text, several)

    def test_a_connector_that_cannot_be_read_does_not_count(self):
        (self.kernel / "card0-DP-1" / "enabled").mkdir(parents=True)
        self.connector("card0-DP-2", "enabled")
        with desktop("KDE"):
            self.assertNotIn("Full Workspace", dialog.before_it())

    def test_the_command_does_not_repeat_what_the_setup_has_just_said(self):
        with desktop("KDE"):
            self.assertEqual(dialog.for_allow(True), "If the desktop asks which screen to share, "
                                                     "click on your monitor.")

    def test_gnome_keeps_its_words(self):
        with desktop("ubuntu:GNOME"):
            before, asked = self.said()
            self.assertEqual(dialog.for_allow(True), asked)
        self.assertEqual(
            before, 'GNOME\'s says "An app wants to share your screen", and that app is JobOS: '
                    "choose the whole screen there, if it is not chosen yet, and click Share.")
        self.assertEqual(
            asked, "If the desktop asks which screen to share, choose the whole screen and allow "
                   "it.")

    def test_no_button_is_promised_on_a_desktop_that_nobody_has_looked_at(self):
        for names in ("sway", "Hyprland", "COSMIC", "none"):
            with desktop(names):
                for text in self.said():
                    self.assertIn("hoose the whole screen", text)
                    for word in ("lick", "Share", "KDE", "GNOME", "Virtual"):
                        self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
