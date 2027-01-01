"""The rule of KDE Plasma that hides notifications while a program shares the screen: what the setup
and the status say of it, how JobOS switches it off, and how `jobos uninstall` puts it back.

`Plasma` stands in for the desktop. Its two commands keep the rule in a file, which is not there
where the person has never touched the rule.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, uninstall
from jobos.client import plasma
from jobos.client.recorder import linux
from tests import care_uninstall_support as uninstalls
from tests import test_setup as setups

on_linux = unittest.skipUnless(sys.platform == "linux", "KDE Plasma is a desktop of Linux")

READS = """#!/bin/sh
echo "reads $*" >> '{at}/asked'
[ -e '{at}/fails' ] && {{ echo 'the stand-in' >&2; echo '  does not do that' >&2; exit 1; }}
[ "$*" = '--file plasmanotifyrc --group DoNotDisturb --key WhenScreenSharing --default true' ] \\
    || exit 9
if [ -e '{at}/rule' ]; then read -r rule < '{at}/rule'; echo "$rule"; else echo true; fi
"""
WRITES = """#!/bin/sh
echo "writes $*" >> '{at}/asked'
[ -e '{at}/fails' ] && {{ echo 'the stand-in' >&2; echo '  does not do that' >&2; exit 1; }}
case "$*" in
    '--file plasmanotifyrc --group DoNotDisturb --key WhenScreenSharing false')
        echo false > '{at}/rule' ;;
    '--file plasmanotifyrc --group DoNotDisturb --key WhenScreenSharing --delete ')
        : > '{at}/rule'; echo true > '{at}/rule' ;;
    *) exit 9 ;;
esac
"""


class Plasma:
    """A login on KDE Plasma on Wayland. It goes before another test case in the bases."""

    def setUp(self):
        super().setUp()
        self.plasma = Path(self.enterContext(tempfile.TemporaryDirectory()))
        programs = self.plasma / "bin"
        programs.mkdir()
        for name, text in (("kreadconfig6", READS), ("kwriteconfig6", WRITES)):
            (programs / name).write_text(text.format(at=self.plasma))
            (programs / name).chmod(0o755)
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": os.pathsep.join((str(programs), os.environ.get("PATH", ""))),
            "XDG_CURRENT_DESKTOP": "KDE"}))
        self.kind = "wayland"
        self.enterContext(mock.patch.object(linux, "local_session",
                                            lambda: ("2", self.kind, False)))

    def rule(self, says=None):
        """What Plasma's settings have for the rule, which is `says` from now on."""
        if says is not None:
            (self.plasma / "rule").write_text(f"{says}\n")
        try:
            return (self.plasma / "rule").read_text().strip()
        except FileNotFoundError:
            return None

    def fails(self):
        (self.plasma / "fails").touch()


@on_linux
class TheRule(Plasma, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.dirs = mock.Mock(state=self.plasma)
        self.note = self.plasma / plasma.FILE

    def test_it_is_on_where_nobody_has_touched_it(self):
        self.assertTrue(plasma.hides())

    def test_a_value_is_read_as_kde_reads_it(self):
        for says, on in (("true", True), ("1", True), ("yes", True), ("false", False),
                         ("False", False), ("0", False), ("no", False), ("off", False)):
            with self.subTest(says):
                self.rule(says)
                self.assertIs(plasma.hides(), on)

    def test_only_a_share_on_kde_is_concerned(self):
        self.kind = "x11"
        self.assertFalse(plasma.hides())
        self.kind = "wayland"
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
            self.assertFalse(plasma.hides())
        self.assertFalse((self.plasma / "asked").exists())
        with mock.patch.object(sys, "platform", "win32"):
            self.assertFalse(plasma.hides())

    def test_nothing_is_said_of_settings_that_cannot_be_read(self):
        self.fails()
        self.assertFalse(plasma.hides())
        (self.plasma / "bin" / "kreadconfig6").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.plasma / "bin")}):
            self.assertFalse(plasma.hides())

    def test_jobos_switches_it_off_and_puts_it_back(self):
        plasma.switch_off(self.dirs)
        self.assertEqual((self.rule(), plasma.hides()), ("false", False))
        self.assertTrue(plasma.switched_off(self.dirs))
        self.assertEqual(self.note.stat().st_mode & 0o777, 0o600)
        plasma.put_back(self.dirs)
        self.assertEqual((self.rule(), plasma.switched_off(self.dirs)), ("true", False))
        self.assertFalse(self.note.exists())

    def test_what_somebody_else_has_done_to_it_is_theirs(self):
        self.rule("false")
        self.assertFalse(plasma.switched_off(self.dirs))
        plasma.switch_off(self.dirs)
        self.rule("true")
        self.assertFalse(plasma.switched_off(self.dirs))

    def test_a_refusal_of_kde_is_a_sentence_and_nothing_is_noted(self):
        self.fails()
        with self.assertRaisesRegex(OSError, "^`kwriteconfig6` failed: the stand-in does not do "
                                             "that$"):
            plasma.switch_off(self.dirs)
        self.assertFalse(self.note.exists())
        files.write_json(self.note, {})
        with self.assertRaises(OSError):
            plasma.put_back(self.dirs)
        self.assertTrue(self.note.exists(), "the next `jobos uninstall` tries it again")

    def test_a_kde_without_the_command_is_told_so(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.plasma)}), \
                self.assertRaisesRegex(OSError, "^`kwriteconfig6` is not installed$"):
            plasma.switch_off(self.dirs)


@on_linux
class TheStatus(Plasma, unittest.TestCase):
    OPEN = {"capture": {"portal": "open"}}

    def test_it_says_what_hides_them_and_what_ends_that_while_the_screen_is_shared(self):
        [said] = plasma.in_the_status(self.OPEN)
        self.assertEqual(
            said, "While JobOS records, KDE Plasma shows you no notifications, because it switches "
                  '"Do Not Disturb" on for every shared screen. `kwriteconfig6 --file '
                  "plasmanotifyrc --group DoNotDisturb --key WhenScreenSharing false` ends that. "
                  "It counts from the next share on: after `jobos client pause` and `jobos client "
                  "resume`, or from your next login.")

    def test_nothing_is_said_where_nothing_is_hidden(self):
        for status in (None, {}, {"capture": None}, {"capture": {"portal": "closed"}}):
            with self.subTest(status):
                self.assertEqual(plasma.in_the_status(status), [])
        self.assertFalse((self.plasma / "asked").exists())
        self.rule("false")
        self.assertEqual(plasma.in_the_status(self.OPEN), [])


@on_linux
class TheSetup(Plasma, setups.Computer):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(plasma, "hides", setups.HIDES))
        self.question = ("JobOS can switch that one rule off. Then notifications are also seen in "
                         "a call in which you show your screen.")

    def runs(self, *answers, **options):
        """What the setup says, in one row."""
        code, out, err = self.first_run(answers, job="Acme Ltd", wait=False, **options)
        self.assertEqual((code, err), (0, ""))
        return " ".join(out.split())

    def test_enter_switches_it_off_before_the_first_recording(self):
        said = self.runs(None, None, None)
        self.assertInOrder(said, [plasma.HIDDEN, self.question, "Switch the rule off?",
                                  "The rule is off, and the desktop shows notifications while "
                                  "JobOS records. `jobos uninstall` switches it on again.",
                                  "The client is started"])
        self.assertEqual(self.rule(), "false")
        self.assertTrue(plasma.switched_off(self.dirs))

    def test_after_a_no_nothing_is_changed_and_the_command_is_named(self):
        said = self.runs(None, "No. The desktop shows no notifications while JobOS records.", None)
        self.assertIn(f"{plasma.COMMAND} does it later. {plasma.ANEW}", said)
        self.assertIsNone(self.rule())

    def test_where_nobody_is_asked_it_is_said_and_not_changed(self):
        said = self.runs(yes=True)
        self.assertInOrder(said, [
            plasma.HIDDEN, f"{plasma.COMMAND} ends that, and then notifications are also seen in a "
                           f"call in which you show your screen. {plasma.ANEW}",
            "The client is started"])
        self.assertNotIn(self.question, said)
        self.assertIsNone(self.rule())

    def test_a_refusal_keeps_nothing_from_being_recorded(self):
        with mock.patch.object(plasma, "switch_off",
                               side_effect=OSError("`kwriteconfig6` is not installed")):
            said = self.runs(None, None, None)
        self.assertInOrder(said, [
            "The rule is still on. `kwriteconfig6` is not installed. In the System Settings it "
            'stands under Notifications, as "During screen sharing".', "The client is started"])

    def test_nobody_is_asked_where_the_rule_is_off(self):
        self.rule("false")
        self.assertNotIn("KDE Plasma", self.runs(yes=True))

    def test_a_paired_computer_whose_recorder_does_not_run_is_asked_as_well(self):
        self.runs(None, "No.", None)
        self.recorder_says = None       # it has ended, and its last report grows old
        self.clock.now += 3600
        code, out, _ = self.first_run([None, None], wait=False)
        self.assertInOrder(" ".join(out.split()), ["The recorder does not run",
                                                   "Switch the rule off?", "The rule is off"])
        self.assertEqual((code, self.rule()), (0, "false"))


@on_linux
class TheUninstall(Plasma, uninstalls.Computer):
    WHAT = "the rule of KDE Plasma that hides notifications while the screen is shared"

    def setUp(self):
        super().setUp()
        plasma.switch_off(self.dirs)

    def test_it_is_on_again_after_it(self):
        status, out, _ = self.uninstall("--yes")
        said = " ".join(out.split())
        self.assertEqual(status, 0)
        planned = said.index(f"JobOS's change to {self.WHAT}: it is on again then")
        self.assertLess(planned, said.index(f"The{self.WHAT[3:]} is on again."))
        self.assertEqual(self.rule(), "true")

    def step(self, still=(), sharing=""):
        """The one step alone, while the roles `still` run. What it says is removed, kept, left."""
        report = uninstall.Report("")
        with mock.patch.object(uninstall, "_shared_with", lambda *_: sharing):
            uninstall._put_rule_back(mock.Mock(dirs=self.dirs), report, set(still))
        return report.removed, report.kept, report.left

    def test_it_stays_off_with_a_recorder_that_goes_on_and_for_another_home(self):
        name = f"The{self.WHAT[3:]}"
        self.assertEqual(self.step(still=["client"]),
                         ([], [f"{name} stays off with the recorder."], []))
        self.assertEqual(self.step(sharing="the JobOS in /elsewhere"),
                         ([], [f"{name} stays off for the JobOS in /elsewhere."], []))
        self.assertEqual(self.rule(), "false")

    def test_what_keeps_it_off_is_said_with_the_place_of_the_switch(self):
        with mock.patch.object(plasma, "put_back", side_effect=OSError("`kwriteconfig6` failed: "
                                                                       "no")):
            self.assertEqual(self.step(), ([], [], [
                f"The{self.WHAT[3:]} is still off: `kwriteconfig6` failed: no. In the System "
                'Settings it stands under Notifications, as "During screen sharing".']))

    def test_a_rule_that_jobos_has_not_changed_is_not_touched(self):
        plasma.put_back(self.dirs)
        self.rule("false")
        self.assertEqual(self.step(), ([], [], []))
        self.assertNotIn("KDE", self.uninstall("--yes")[1])
        self.assertEqual(self.rule(), "false")


if __name__ == "__main__":
    unittest.main()
