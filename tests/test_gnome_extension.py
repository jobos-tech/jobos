"""The extension of GNOME that JobOS brings: how it is installed, what a person is told while it
does not tell the windows, and how it goes again. `gnome_stand_in.Gnome` stands in for the desktop.
"""

import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

from jobos import files, uninstall
from jobos.client import cli as client_cli
from jobos.client import describe, leave_out, leave_out_cli, screens_cli
from jobos.client import told as what_is_told
from jobos.client.recorder import (counted, front, front_gnome, gnome_extension, linux, screens,
                                   supervisor)
from tests import care_uninstall_support as uninstalls
from tests import test_leave_out_commands as commands
from tests import test_setup as setups
from tests.gnome_stand_in import Gnome
from tests.test_front_gnome import PLACE, told, window

UUID, SAID = gnome_extension.UUID, gnome_extension.SENTENCES
INSTALL = ["gnome-extensions install --force tech.jobos.windows.shell-extension.zip"]
ON = 'gsettings set org.gnome.shell enabled-extensions ["dock@example.com", "it\'s@example.com"'

on_linux = unittest.skipUnless(sys.platform == "linux", "GNOME is a desktop of Linux")


@on_linux
class Case(Gnome, unittest.TestCase):
    def installed(self):
        """An extension that runs, on a desktop on which nothing was asked for yet."""
        gnome_extension.install()
        self.logs_in()
        self.assertEqual(gnome_extension.state(), "runs")
        self.ran()


class HowItStands(Case):
    def test_several_screens_can_be_chosen_from_the_install_on(self):
        self.assertFalse(gnome_extension.records_all())
        gnome_extension.install()
        self.assertTrue(gnome_extension.records_all())      # the permission is kept for then
        self.logs_in()
        self.assertTrue(gnome_extension.records_all())
        self.session = "none"       # logind is late, and whoever asks knows the desktop
        self.assertTrue(gnome_extension.records_all())
        self.session = "wayland"
        self.settings(enabled_extensions=[])
        self.logs_in()
        self.assertFalse(gnome_extension.records_all())

    def test_from_the_first_look_to_the_login_that_makes_it_count(self):
        self.assertEqual(gnome_extension.state(), "missing")
        gnome_extension.install()
        self.assertEqual(gnome_extension.state(), "waits")
        self.logs_in()
        self.assertEqual(gnome_extension.state(), "runs")
        self.assertEqual(gnome_extension.sentences(), [])

    def test_where_it_does_not_tell_the_windows(self):
        self.installed()
        for state, change in (
                ("off", {"enabled_extensions": []}), ("off", {"disabled_extensions": [UUID]}),
                ("all off", {"disable_user_extensions": True}), ("fails", {})):
            with self.subTest(state, **change):
                was = self.settings()
                self.settings(**change)
                self.logs_in(runs=False)
                self.assertEqual(gnome_extension.state(), state)
                self.assertEqual(gnome_extension.sentences(), [SAID[state]])
                self.settings(**was)

    def test_a_desktop_that_could_not_run_it_is_asked_for_nothing(self):
        for version in ("44.9", "3.38.6"):
            self.bus.says["ShellVersion"] = version
            self.assertEqual(gnome_extension.state(), "", version)
        self.bus.says["ShellVersion"] = "50.beta"
        self.assertEqual(gnome_extension.state(), "missing")
        self.session = "x11"        # which tells its windows by itself
        self.assertEqual(gnome_extension.state(), "")
        self.session = "wayland"
        del self.bus.says["ShellVersion"]
        self.assertEqual(gnome_extension.state(), "")
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nowhere"
        self.assertEqual(gnome_extension.state(), "")
        self.assertEqual(gnome_extension.sentences(), [])

    def test_every_sentence_says_what_is_recorded_and_what_can_be_done(self):
        for state, said in SAID.items():
            self.assertIn("your password manager is recorded like everything else", said, state)
            self.assertIn("`", said, state)
        self.assertIn("counts from your next login on, and until then the recording is as before",
                      SAID["waits"])


class WhatIsRecordedNow(Case):
    """What the module for Linux answers a command that asks how applications are left out."""

    def setUp(self):
        super().setUp()
        self.cfg = {"state_dir": str(self.data)}

    def report(self, ago=0, **said):
        files.write_json(self.data / "capture.json", {"updated_at": time.time() - ago, **said})

    def how(self):
        return linux.Capture.leaves_out(self.cfg)

    def test_without_a_recorder_the_desktop_is_asked(self):
        self.assertEqual(self.how(), "")
        self.installed()
        self.assertEqual(self.how(), "plain")
        self.report()       # nothing is recorded at this moment, as while the screen is locked
        self.assertEqual(self.how(), "plain")
        self.session = "none"
        self.assertEqual(self.how(), "")

    def test_the_film_that_is_recorded_counts_and_not_whether_the_extension_answers_now(self):
        self.installed()
        self.report(leaves_out="")
        self.assertEqual(self.how(), "")
        self.bus.windows, self.session = OSError("it is busy"), "none"      # and logind is as well
        self.report(leaves_out="plain")
        self.assertEqual(self.how(), "plain")

    def test_an_old_report_is_none(self):
        self.installed()
        for ago, how in ((9, ""), (11, "plain"), (-11, "plain")):
            self.report(ago, leaves_out="")
            self.assertEqual(self.how(), how, ago)


class Installing(Case):
    def test_it_is_unpacked_and_switched_on_beside_the_others(self):
        self.assertEqual(gnome_extension.install(), "waits")
        self.assertEqual(self.ran(), [*INSTALL, f'{ON}, "{UUID}"]'])
        self.assertEqual(self.settings()["enabled-extensions"],
                         [*self.OTHERS["enabled-extensions"], UUID])
        self.assertEqual(self.settings()["disabled-extensions"], self.OTHERS["disabled-extensions"])
        self.assertEqual({file.name: file.read_bytes() for file in self.place.iterdir()},
                         {name: (gnome_extension.SOURCE / name).read_bytes()
                          for name in gnome_extension.FILES})
        self.assertEqual(json.loads((self.place / "metadata.json").read_text())["uuid"], UUID)

    def test_the_first_extension_of_a_person_goes_onto_an_empty_list(self):
        self.settings(enabled_extensions=[])
        gnome_extension.install()
        self.assertEqual(self.settings()["enabled-extensions"], [UUID])

    def test_one_that_the_person_had_switched_off_comes_off_that_list(self):
        self.installed()
        self.settings(enabled_extensions=["dock@example.com"],
                      disabled_extensions=[UUID, "old@example.com"])
        self.bus.windows = OSError("nobody")

        def comes_up():     # the running shell knows it, and starts it once it is switched on
            while UUID in self.settings()["disabled-extensions"]:
                time.sleep(0.01)
            self.bus.windows = told()
        shell = threading.Thread(target=comes_up)
        shell.start()
        with mock.patch.object(gnome_extension, "UP_SECONDS", 60):
            self.assertEqual(gnome_extension.install(), "runs")
        shell.join()
        self.assertEqual(self.settings()["enabled-extensions"], ["dock@example.com", UUID])
        self.assertEqual(self.settings()["disabled-extensions"], ["old@example.com"])

    def test_one_that_does_not_come_up_is_not_waited_for_without_end(self):
        self.installed()
        self.bus.windows = OSError("it broke")
        self.assertEqual(gnome_extension.install(), "fails")

    def test_what_keeps_it_from_that_is_said_and_no_setting_is_lost(self):
        for command, says in (
                ("gnome-extensions install", "`gnome-extensions install` failed: the stand-in does "
                                             "not do that"),
                ("gsettings set", "`gsettings set` failed: the stand-in does not do that")):
            self.fails(command)
            with self.assertRaises(OSError) as refused:
                gnome_extension.install()
            self.assertEqual(str(refused.exception), says)
        self.fails("nothing")
        for said in ("nonsense", "(1, 2)", "[1]", "['a'"):
            self.settings(enabled_extensions=said)
            with self.assertRaisesRegex(OSError, "enabled-extensions cannot be read"):
                gnome_extension.install()
            self.assertEqual(self.settings()["enabled-extensions"], said)
        os.environ["PATH"] = "/nowhere"
        with self.assertRaisesRegex(OSError, "it is not installed"):
            gnome_extension.install()


class Removing(Case):
    def test_it_goes_with_its_entries_and_nothing_else_does(self):
        other = self.place.with_name("dock@example.com")
        self.installed()
        other.mkdir()
        gnome_extension.remove()
        self.assertEqual(self.ran(), [f"gnome-extensions uninstall {UUID}", f"{ON}]"])
        self.assertFalse(self.place.exists())
        self.assertTrue(other.is_dir())
        self.assertEqual(self.settings(), self.OTHERS)

    def test_one_that_no_login_has_seen_goes_as_well(self):
        gnome_extension.install()
        gnome_extension.remove()
        self.assertFalse(self.place.exists())
        self.assertEqual(self.settings(), self.OTHERS)

    def test_one_that_was_switched_off_leaves_no_entry_either(self):
        self.installed()
        self.settings(enabled_extensions=["dock@example.com"],
                      disabled_extensions=["old@example.com", UUID])
        gnome_extension.remove()
        self.assertEqual(self.settings()["enabled-extensions"], ["dock@example.com"])
        self.assertEqual(self.settings()["disabled-extensions"], ["old@example.com"])

    def test_where_it_is_not_there_nothing_is_changed(self):
        gnome_extension.remove()
        self.assertEqual((self.ran(), self.settings()), ([], self.OTHERS))


class AfterAnUpdate(Case):
    def test_the_installed_one_becomes_that_of_this_jobos(self):
        """GNOME runs an extension only where that names the version of the shell."""
        self.installed()
        (self.place / "metadata.json").write_text("{}")
        self.settings(enabled_extensions=[])
        gnome_extension.refresh()
        self.assertEqual(self.ran(), INSTALL)     # what the person has switched off stays so
        self.assertEqual((self.place / "metadata.json").read_bytes(),
                         (gnome_extension.SOURCE / "metadata.json").read_bytes())
        gnome_extension.refresh()
        self.assertEqual(self.ran(), [])

    def test_one_that_is_not_there_is_not_installed(self):
        gnome_extension.refresh()
        self.assertEqual(self.ran(), [])
        self.assertFalse(self.place.exists())

    def test_what_keeps_it_from_that_does_not_reach_the_recorder(self):
        self.installed()
        (self.place / "extension.js").unlink()
        gnome_extension.refresh()
        self.assertFalse((self.place / "extension.js").exists())
        (self.place / "extension.js").write_text("older")
        self.fails("gnome-extensions install")
        gnome_extension.refresh()
        self.assertEqual((self.place / "extension.js").read_text(), "older")


@on_linux
class WhatAPersonIsTold(Gnome, commands.Computer):
    """`jobos client leave-out` and `jobos client status`."""

    def setUp(self):
        super().setUp()
        self.how = ""
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "linux"))

    def flat(self, *words):
        return " ".join(self.says(*words).split())

    def test_the_list_and_the_status_say_how_it_stands(self):
        for state, change in (("missing", lambda: None), ("waits", gnome_extension.install),
                              ("fails", lambda: self.logs_in(runs=False)),
                              ("off", lambda: self.settings(enabled_extensions=[]))):
            with self.subTest(state):
                change()
                self.assertTrue(self.flat().startswith(
                    SAID[state] + " On the list for when it does:"))
                self.assertEqual(leave_out_cli.in_the_status(
                    self.dirs, commands.described.status(), self.clock.now), [SAID[state]])

    def test_a_film_without_the_windows_is_told_of_until_the_recorder_begins_the_next(self):
        gnome_extension.install()
        self.logs_in()
        self.assertEqual(leave_out.asked(self.dirs), ("", [SAID["fails"]]))
        self.how = "plain"
        self.assertEqual(leave_out.asked(self.dirs), ("plain", front.sentences("plain", True)))

    def test_the_command_installs_it(self):
        """And says that the log of the windows comes with it, which begins without another word."""
        log = ("With it JobOS also notes which window is in front, with its title, and from when "
               "to when nobody touches the keys or the mouse. `jobos client leave-out titles off` "
               "has it note the application without the title.")
        self.assertEqual(self.flat("extension", "on"), f"{SAID['waits']} {log}")
        self.assertEqual(gnome_extension.state(), "waits")
        self.assertEqual(what_is_told.of_the_log(self.dirs)[0].text, log.removeprefix("With it "))
        self.assertEqual(what_is_told._remembered(self.dirs),
                         {what_is_told._digest(leave_out_cli.NOTED[True])},
                         "an update does not say it once more")
        self.logs_in()
        self.ran()
        self.assertEqual(self.flat("extension", "on"), "GNOME tells JobOS the open windows. `jobos "
                         f"client leave-out` says what is left out. {log}")
        self.assertEqual(self.ran(), [])
        leave_out.keep_titles(self.dirs, False)
        self.assertTrue(self.flat("extension", "on").endswith(
            f"With it {leave_out_cli.NOTED[False]}"))

    def test_and_takes_it_away(self):
        self.assertIn("not installed", self.flat("extension", "off"))
        gnome_extension.install()
        self.assertEqual(self.flat("extension", "off"), "The extension is gone, and so is its "
                         f"entry in GNOME's settings. {SAID['missing']}")
        self.assertEqual(self.settings(), self.OTHERS)

    def test_after_the_command_nobody_is_told_what_it_has_said(self):
        """The recorder keeps that the list has counted, to tell its end. Here a person ends it."""
        kept = leave_out.kept_in(self.dirs) / "front" / counted.FILE
        gnome_extension.install()
        self.logs_in()
        for was, wanted in (("runs", "off"), ("missing", "on")):
            files.write_json(kept, {"counts": True})
            with self.subTest(wanted):
                self.assertEqual(gnome_extension.state(), was)
                self.flat("extension", wanted)
                self.assertFalse(kept.exists())
            self.logs_in(runs=False)

    def test_one_that_runs_already_keeps_what_is_known(self):
        gnome_extension.install()
        self.logs_in()
        kept = leave_out.kept_in(self.dirs) / "front" / counted.FILE
        files.write_json(kept, {"counts": True})
        self.flat("extension", "on")
        self.assertTrue(kept.exists())

    def test_where_it_does_not_run_after_that_the_command_fails_and_says_why(self):
        self.settings(disable_user_extensions=True)
        code, out, err = self.command("leave-out", "extension", "on")
        self.assertEqual((code, " ".join(out.split()), err), (1, SAID["all off"], ""))
        self.fails("gnome-extensions install")
        self.assertIn("`gnome-extensions install` failed: the stand-in does not do that.",
                      " ".join(self.refuses("extension", "on").split()))

    def test_another_desktop_has_no_such_extension(self):
        self.session = "x11"
        for wanted in ("on", "off"):
            self.assertIn("for GNOME from version 45 on", self.refuses("extension", wanted))
        self.assertEqual(self.ran(), [])

    def test_with_a_module_of_the_persons_own_it_is_no_matter_of_gnomes(self):
        (self.dirs.config / "recorder.json").write_text(json.dumps({"capture": "none"}))
        self.assertEqual(leave_out.sentences(self.dirs), [front.NOT_YET])
        self.assertFalse(leave_out.lacks_extension(self.dirs))


@on_linux
class TheWindows(Gnome, commands.Computer):
    """With the extension the commands that look at the windows work, with the real module."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "linux"))
        self.enterContext(mock.patch.object(supervisor, "capture_module", lambda: linux))
        self.bus.windows = told(
            window("firefox_firefox", "firefox", name="Firefox"),
            window("org.keepassxc.KeePassXC", "keepassxc", name="KeePassXC", number=2,
                   shows=False))

    def test_the_list_is_in_force(self):
        self.assertEqual(leave_out.asked(self.dirs), ("plain", front.sentences("plain", True)))
        self.assertTrue(self.says().startswith("Left out of what this computer records:"))

    def test_they_are_shown_each_once_by_the_name_that_is_on_the_list(self):
        (self.dirs.state / "front").mkdir(parents=True, exist_ok=True)
        (self.dirs.state / "front/list.json").write_text(json.dumps({"apps": ["keepassxc"]}))
        windows, places = leave_out.look(self.dirs)
        self.assertEqual([(one.app, one.name, one.box) for one in windows], [
            ("firefox_firefox", "Firefox", tuple(PLACE)),
            ("keepassxc", "KeePassXC", front_gnome.NOWHERE)])
        self.assertEqual(places, [front_gnome.EVERYWHERE])
        self.assertIn("  Firefox (firefox_firefox): can be seen\n"
                      "  KeePassXC (keepassxc): cannot be seen\n", self.says("windows"))
        # Each window is named to the extension, so that it says it of those at the top bar too.
        self.assertEqual([one[2:] for one in self.bus.asked][-3:],
                         [(), ("[1, 2]",), ("[1, 2]",)])

    def test_an_application_with_a_window_can_be_added_by_its_name(self):
        self.assertIn("Firefox (firefox_firefox) is left out from now on.",
                      self.says("add", "Firefox"))

    def test_without_an_answer_the_command_says_so(self):
        self.enterContext(mock.patch.object(front_gnome, "there", lambda: True))
        self.bus.windows = OSError("it broke")
        self.assertIn("GNOME did not tell which windows are open: ", self.refuses("windows"))


@on_linux
class SeveralScreens(Gnome, commands.Computer):
    """On Wayland the desktop asks which of them JobOS may see, and with the extension each that
    the person chooses is recorded."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "linux"))
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "linux"))
        self.enterContext(mock.patch.object(supervisor, "capture_module", lambda: linux))
        self.enterContext(mock.patch.object(describe, "runs", lambda *_: True))
        self.enterContext(mock.patch.object(client_cli, "ALLOW_SECONDS", 0))

    def each(self):
        for state, change in (("missing", lambda: None), ("waits", gnome_extension.install),
                              ("runs", self.logs_in)):
            change()
            with self.subTest(state):
                yield state

    def test_the_command_that_asks_says_what_to_choose(self):
        said = {"missing": "If the desktop asks which screen to share, choose the whole screen and "
                           "allow it.",
                "waits": "If the desktop asks which screens to share, choose each one that is to "
                         "be recorded and allow it. Until your next login one of them is recorded, "
                         "and all of them after it.",
                "runs": "If the desktop asks which screens to share, choose each one that is to be "
                        "recorded and allow it."}
        for state in self.each():
            self.assertEqual(self.command("allow")[1], said[state] + "\n")

    def test_the_command_for_the_screens_says_who_decides(self):
        for state in self.each():
            _, out, _ = self.command("screens")
            self.assertEqual("Those are recorded, in one picture. `jobos client allow` has it ask "
                             "again." in " ".join(out.split()), state == "runs")
            code, _, err = self.command("screens", "main")
            self.assertEqual(code, 1)
            self.assertIn("your desktop asks you which", " ".join(err.split()))

    def test_the_status_names_the_command_that_changes_it(self):
        self.logs_in()
        files.write_json(self.dirs.state / screens.SINCE, {"at": self.clock.now - 60})
        for kind, says in (("wayland", "`jobos client allow` has your desktop ask again which ones "
                                       "JobOS may see."), ("x11", "`jobos client screens main` ")):
            status = commands.described.status(
                session_type=kind, screens={"recorded": 2, "says": "Both of them."})
            [said] = screens_cli.in_the_status(self.dirs, status, self.clock.now)
            self.assertTrue(said.startswith(f"Both of them. {says}"), said)
        told = linux.PARTLY.format(2, 3, "are")         # which names the command itself
        status = commands.described.status(session_type="wayland",
                                           screens={"recorded": 2, "says": told})
        self.assertEqual(screens_cli.in_the_status(self.dirs, status, self.clock.now), [told])


@on_linux
class TheSetup(Gnome, setups.Computer):
    """`jobos setup` offers it in front of the first recording."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "linux"))
        self.enterContext(mock.patch.object(leave_out, "lacks_extension", setups.LACKS))
        self.enterContext(mock.patch.object(what_is_told, "now", setups.TOLD))

    def runs(self, *answers, **options):
        """What the setup says, in one row."""
        code, out, err = self.first_run(answers, job="Acme Ltd", wait=False, **options)
        self.assertEqual((code, err), (0, ""))
        return " ".join(out.split())

    def test_after_a_yes_it_is_installed_and_the_next_login_is_named(self):
        self.assertInOrder(self.runs(None, "Yes.", None), [
            "Password managers are recorded here like everything else, because GNOME tells no "
            "program which windows are open.", "It comes up before the first recording.",
            "GNOME tells no program which windows are open. JobOS brings a small extension of the "
            "desktop that tells it to JobOS alone. It counts from your next login on.",
            SAID["waits"], "`jobos client leave-out extension off` takes the extension away again.",
            "The client is started"])
        self.assertEqual(gnome_extension.state(), "waits")

    def test_after_a_no_nothing_is_changed(self):
        said = self.runs(None, "No. Password managers are recorded then.", None)
        self.assertIn("`jobos client leave-out extension on` installs it later.", said)
        self.assertEqual((self.ran(), self.settings()), ([], self.OTHERS))

    def test_where_nobody_is_asked_it_is_installed(self):
        self.assertIn(SAID["waits"], self.runs(yes=True))
        self.assertEqual(gnome_extension.state(), "waits")

    def test_an_extension_that_gnome_does_not_take_keeps_nothing_from_being_recorded(self):
        self.fails("gnome-extensions install")
        self.assertInOrder(self.runs(yes=True), [
            "The extension is not installed. `gnome-extensions install` failed: the stand-in does "
            "not do that. `jobos client leave-out extension on` tries it again.",
            "The client is started"])

    def test_where_it_is_there_or_cannot_be_nobody_is_asked(self):
        gnome_extension.install()
        self.ran()
        said = self.runs(yes=True)
        self.assertIn(SAID["waits"], said)          # what is so is said at the beginning
        self.assertNotIn("JobOS brings a small extension", said)
        self.assertEqual(self.ran(), [])

    def test_a_paired_computer_whose_recorder_does_not_run_is_asked_as_well(self):
        self.runs(None, "No.", None)
        self.recorder_says = None       # it has ended, and its last report grows old
        self.clock.now += 3600
        code, out, _ = self.first_run(["Yes.", None], wait=False)
        self.assertInOrder(" ".join(out.split()), [
            "The recorder does not run", "Install the extension?", SAID["waits"]])
        self.assertEqual((code, gnome_extension.state()), (0, "waits"))


@on_linux
class TheUninstall(Gnome, uninstalls.Computer):
    WHAT = "the extension of GNOME that tells JobOS the open windows"

    def setUp(self):
        super().setUp()
        gnome_extension.install()
        self.logs_in()

    def test_it_goes_with_jobos_and_the_other_extensions_stay(self):
        status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 0)
        self.assertIn(f"{self.WHAT}, with its entry in GNOME's settings", " ".join(out.split()))
        self.assertIn(f"The{self.WHAT[3:]} is removed, and its entry in GNOME's settings.",
                      " ".join(out.split()))
        self.assertFalse(self.place.exists())
        self.assertEqual(self.settings(), self.OTHERS)

    def removes(self, still=(), sharing=""):
        """The one step alone, while the roles `still` run. What it says is removed, kept, left."""
        report = uninstall.Report("")
        with mock.patch.object(uninstall, "_shared_with", lambda *_: sharing):
            uninstall._remove_extension(None, report, set(still))
        return report.removed, report.kept, report.left

    def test_it_stays_with_a_recorder_that_goes_on_and_for_another_home(self):
        name = f"The{self.WHAT[3:]}"
        self.assertEqual(self.removes(still=["client"]), ([], [f"{name} stays with the recorder."],
                                                          []))
        self.assertEqual(self.removes(sharing="the JobOS in /elsewhere"),
                         ([], [f"{name} stays for the JobOS in /elsewhere."], []))
        self.assertTrue(self.place.is_dir())
        self.assertIn(gnome_extension.UUID, self.settings()["enabled-extensions"])

    def test_what_keeps_it_there_is_said_with_what_removes_it(self):
        self.fails("gnome-extensions uninstall")
        removed, kept, [said] = self.removes()
        self.assertEqual((removed, kept), ([], []))
        self.assertIn("is not removed: `gnome-extensions uninstall` failed: the stand-in does not "
                      "do that. `", said)
        self.assertIn(str(self.place), said)

    def test_without_it_nothing_is_said(self):
        gnome_extension.remove()
        self.assertEqual(self.removes(), ([], [], []))
        self.assertNotIn("extension", self.uninstall("--yes")[1])


if __name__ == "__main__":
    unittest.main()
