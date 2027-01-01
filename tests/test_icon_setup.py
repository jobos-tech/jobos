"""The setup puts JobOS's icon there once the recorder runs, says what it is for, and has the person
look for macOS's question about its notifications.

The computer is that of `tests/test_setup.py`.
"""

import unittest
from unittest import mock

from jobos import autostart, setup
from jobos.client import icon, icon_linux, pairing
from tests import test_setup as stand_ins

THERE = ("JobOS's icon is in the menu bar now. It says whether JobOS records, and lets you pause "
         "it. It also tells you with a notification when nothing is recorded although you are at "
         "the computer.")
ON_WINDOWS = ("JobOS's icon is there now. It says whether JobOS records, and lets you pause it. It "
              "also tells you with a notification when nothing is recorded although you are at the "
              "computer. Windows can hide new icons behind the arrow beside the clock. Drag "
              "JobOS's out of there to see it always.")


class Starts(stand_ins.Starts):
    """A system that has an icon."""

    def icon(self):
        self.roles.append("icon")
        if "icon" in self.refuses:
            raise self.refuses["icon"]
        return "The icon is there, says the stand-in."

    shown = False

    def icon_shown(self):
        return self.shown


class TheSetup(stand_ins.Computer):
    def setUp(self):
        super().setUp()
        self.starts = Starts(self)

    def recorder_ends(self):
        self.recorder_says = None
        (pairing.ring_dir(self.dirs) / "status.json").unlink()

    def test_the_last_lines_name_it_as_the_way_to_the_page_where_it_can_be_seen(self):
        """For somebody who uses no terminal. A desktop can have no place for it."""
        self.starts.shown = True
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertInOrder(out, [
            "  jobos server page --open", "\nThe page opens from JobOS's icon as well: click on it "
            "and choose \"Open the page of today\".\n"])

    def test_and_not_where_it_cannot(self):
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertNotIn("Open the page of today", out)

    def test_the_icon_comes_once_the_recorder_runs(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err, self.starts.roles), (0, "", ["server", "client", "icon"]))
        self.assertLess(out.index("The recorder is recording the screen and the sound.\n"),
                        out.index("The icon is there, says the stand-in.\n"))

    def test_it_comes_before_the_wait_for_the_first_recording(self):
        """That can take five minutes, and the question of macOS stands meanwhile."""
        waited = []
        with mock.patch.object(setup.Setup, "first_recording",
                               lambda flow: waited.append(list(self.starts.roles))):
            self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(waited, [["server", "client", "icon"]])

    def test_what_keeps_it_away_is_said_and_the_setup_goes_on(self):
        self.first_run(job="Acme Ltd", yes=True, wait=False)
        for kept in (setup.Unsupported("there is no application"), setup.Failed("it refused")):
            with self.subTest(kept):
                self.recorder_ends()
                self.starts.refuses["icon"] = kept
                code, out, err = self.first_run(yes=True)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(f"\n{kept}\n", out)

    def test_a_person_who_starts_the_recorder_by_hand_gets_none(self):
        """It comes and goes with what starts the recorder at login."""
        self.clock.after(10, self.serve)
        self.clock.after(20, self.recorder)
        code, _, _ = self.first_run(job="Acme Ltd", yes=True, wait=False, autostart=False)
        self.assertEqual((code, self.starts.roles), (0, []))

    def test_on_a_paired_computer_it_comes_with_the_recorder(self):
        self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.starts.roles.clear()
        self.first_run(yes=True)
        self.assertEqual(self.starts.roles, [], "the recorder runs, and there is nothing to do")
        self.recorder_ends()
        self.first_run(yes=True)
        self.assertEqual(self.starts.roles, ["client", "icon"])


class TheStarter(unittest.TestCase):
    def says(self, system, told):
        """What it says on a system where the icon has come up and has told this of itself."""
        with mock.patch.object(autostart, "_system", lambda: system), \
                mock.patch.object(icon, "has_face", lambda: True), \
                mock.patch.object(autostart, "on") as on, \
                mock.patch.object(icon, "_stands", lambda: True), \
                mock.patch.object(icon, "_locked", lambda: False), \
                mock.patch.object(icon, "told", lambda dirs: told):
            said = setup.Starter().icon()
        on.assert_called_once_with("icon")
        return said

    def test_it_says_what_the_icon_is_for_and_where_macos_asks(self):
        """macOS asks after some recording, so where it keeps the screen from JobOS nobody waits
        for a question that does not come."""
        self.assertEqual(self.says("darwin", {"notifications": "unasked"}), (
            f"{THERE}\nOnce JobOS has recorded for a minute or two, macOS asks at the top right of "
            "the screen whether JobOS may show notifications. Put the mouse on that question, "
            "choose Options, and then Allow. A click anywhere else on it counts as a no, and macOS "
            "does not ask again."))

    def test_each_system_has_a_word_of_its_own_for_where_the_icon_is(self):
        self.assertEqual(self.says("linux", {"place": True}),
                         THERE.replace("in the menu bar", "in the panel"))

    def test_on_windows_it_says_where_the_icon_is(self):
        """Behind the arrow nobody finds it who does not know of it."""
        self.assertEqual(self.says("win32", {}), ON_WINDOWS)

    def test_an_icon_that_the_desktop_does_not_show_is_not_said_to_be_there(self):
        self.assertEqual(self.says("linux", {"place": False}), (
            "JobOS tells you with a notification from now on when nothing is recorded although you "
            f"are at the computer.\n{icon_linux.missing(False)}"))

    def test_an_icon_that_does_not_stand_is_not_said_to(self):
        with mock.patch.object(icon, "has_face", lambda: True), \
                mock.patch.object(autostart, "on", lambda role: "It is switched off."), \
                mock.patch.object(icon, "_stands", lambda: False):
            self.assertEqual(setup.Starter().icon(), "It is switched off.")

    def test_the_person_sees_one_that_runs_and_has_a_place(self):
        for runs, told, shown in ((True, {"place": True}, True), (True, {}, True),
                                  (True, {"place": False}, False), (False, {"place": True}, False)):
            with self.subTest(runs=runs, told=told), \
                    mock.patch.object(icon, "runs", lambda dirs, runs=runs: runs), \
                    mock.patch.object(icon, "told", lambda dirs, told=told: told):
                self.assertIs(setup.Starter().icon_shown(), shown)

    def test_a_system_without_an_icon_has_nothing_to_say(self):
        with mock.patch.object(icon, "has_face", lambda: False), \
                mock.patch.object(autostart, "on", side_effect=AssertionError("it has none")):
            self.assertEqual(setup.Starter().icon(), "")

    def test_what_autostart_refuses_the_setup_understands(self):
        for raised, told in ((autostart.Unsupported("no way"), setup.Unsupported),
                             (autostart.Failed("refused"), setup.Failed),
                             (autostart.NotRunning("It is installed.", "it ended", True),
                              setup.Failed)):
            with self.subTest(raised), mock.patch.object(icon, "has_face", lambda: True), \
                    mock.patch.object(autostart, "on", side_effect=raised), \
                    self.assertRaises(told):
                setup.Starter().icon()


if __name__ == "__main__":
    unittest.main()
