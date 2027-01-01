"""The entry that starts JobOS's icon at login: `jobos client icon on|off|status`, and how it comes
and goes with the recorder's.

The systems' ways of starting a program at login are the stand-ins of `tests/test_autostart.py`.
No icon is started here: one runs where the stand-in of the system says that its entry was started,
or where a test says so.
"""

import json
import os
import plistlib
import sys
import unittest
from unittest import mock

from jobos import autostart, files, paths
from jobos.client import icon, icon_linux, icon_windows
from jobos.client.recorder import macos
from tests import test_autostart as stand_ins
from tests.test_icon_watch import Clock

ON = "JobOS's icon is there, and starts at login from now on.\n"
OFF = ("JobOS's icon is gone and does not come back at login. Nobody tells you now when the "
       "recording stops. `jobos client icon on` brings it back.\n")
STANDS = "The icon runs, and starts at login.\n"
ASKS = ("macOS asks whether JobOS may give notifications. The question stands at the top right of "
        "the screen, maybe between others, with the title \"JobOS\" Notifications. Put the mouse "
        "on it, choose Options, and then Allow. A click anywhere else on it counts as a no, and so "
        "does a question that nobody has answered once the icon ends.\n")
ASKS_SOON = ("Once JobOS has recorded for a minute or two, macOS asks at the top right of the "
             "screen whether JobOS may show notifications. Put the mouse on that question, choose "
             "Options, and then Allow. A click anywhere else on it counts as a no, and macOS does "
             "not ask again.\n")
SHOWS_NONE = ("macOS shows no notifications of JobOS, so its icon alone says when nothing is "
              "recorded. To change that, open System Settings, Notifications, JobOS, and switch on "
              "Allow notifications.\n")
UNSEEN = ("JobOS tells you with a notification from now on when nothing is recorded although you "
          "are at the computer.\n")
NO_PLACE = ("This desktop has no place for JobOS's icon. On GNOME the extension AppIndicator gives "
            "it one.\n")
NO_BINDINGS = ("JobOS's icon needs a Python with the GLib bindings, which this computer lacks, so "
               "nobody tells you when the recording stops. Debian and Ubuntu: sudo apt install "
               "python3-gi, then run `jobos client icon on`.")

HELPER = """
import os, sys
if sys.argv[1:] == ["face"]:
    sys.exit(2 if os.environ.get("FAKE_HELPER") == "old" else 0)
if sys.argv[1] == "agent":
    print("off" if os.environ.get("FAKE_HELPER") == "off" else "on")
"""
"""A stand-in for the helper application: whether it knows the word `face`, and whether the person
has switched off under Login Items what launchd starts through it."""


class Account(stand_ins.Fixture):
    """An account on which the test says whether an icon runs that no entry has started."""

    def setUp(self):
        super().setUp()
        self.by_hand, self.notes = False, [{"pid": 4711, "notifications": "allowed"}]
        os.environ.pop("FAKE_HELPER", None)
        # On a Mac without Apple's tools /usr/bin/python3 asks the person to install them.
        asks = mock.Mock(side_effect=AssertionError("only Linux needs a Python for the icon"))
        for change in (mock.patch.object(icon, "runs", lambda dirs: self.by_hand or self.up()),
                       mock.patch.object(icon, "told", self.told),
                       mock.patch.object(icon_linux, "command", asks),
                       mock.patch.object(autostart, "POLL_SECONDS", 0.01)):
            change.start()
            self.addCleanup(change.stop)

    def told(self, dirs):
        """What the icon has said of itself: one of the notes after the other, and then the last."""
        return self.notes.pop(0) if len(self.notes) > 1 else self.notes[0]

    def icon(self, *words):
        return self.run_command("client", "icon", *words)

    def tells(self, code, said, error=""):
        """What a command is to return and print."""
        return code, said, f"jobos: {error}\n" if error else ""


class OnAMac(Account):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)
    LABEL = "tech.jobos.icon"

    def setUp(self):
        self.app = None
        super().setUp()
        self.app = self.tmp / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.app.parent.mkdir(parents=True)
        self.app.write_text(HELPER, encoding="utf-8")
        paths.prepare(paths.dirs())
        for change in (mock.patch.object(macos, "app_dirs", lambda: (self.tmp / "Applications",)),
                       mock.patch.dict(icon._FACES, {"darwin": icon._of_the_application})):
            change.start()
            self.addCleanup(change.stop)
        self.plist = self.home / "Library" / "LaunchAgents" / f"{self.LABEL}.plist"
        self.recorders = self.plist.with_name("tech.jobos.client.plist")

    def program(self, name):
        if self.app is not None and name == str(self.app):
            return [sys.executable, name] if self.app.exists() else None
        return super().program(name)

    def up(self):
        return self.LABEL in (self.manager() or {"loaded": []})["loaded"]

    def loads(self, label=LABEL):
        return ["launchctl", "bootstrap", "gui/4242",
                str(self.plist.with_name(f"{label}.plist"))]

    def ends(self, label=LABEL):
        return ["launchctl", "bootout", f"gui/4242/{label}"]

    def agent(self):
        return plistlib.loads(self.plist.read_bytes())

    def test_on_has_launchd_start_it_through_the_helper_application(self):
        """macOS shows the icons and the notifications of applications alone."""
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        log = str(paths.dirs().state / "icon.log")
        self.assertEqual(self.agent(), {
            "Label": "tech.jobos.icon",
            "ProgramArguments": [str(self.app), "face", "/opt/py/bin/python3", "-P", "-m",
                                 "jobos", "client", "icon", "run"],
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ExitTimeOut": 60,
            "ProcessType": "Interactive",
            "StandardOutPath": log,
            "StandardErrorPath": log,
            "EnvironmentVariables": {"PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin"},
        })
        self.assertEqual(self.changes(), [self.loads()])

    def test_on_says_where_macos_asks_about_the_notifications(self):
        """The icon has told of it a moment after its start."""
        self.notes = [{}, {"notifications": None}, {"notifications": "unasked"}]
        self.assertEqual(self.icon("on"), self.tells(0, ON + ASKS_SOON))
        self.assertEqual(len(self.notes), 1)
        self.notes = [{"notifications": "asked"}]
        self.assertEqual(self.icon("on"), self.tells(0, ON + ASKS))
        self.notes = [{"notifications": "refused"}]
        self.assertEqual(self.icon("on"), self.tells(0, ON + SHOWS_NONE))

    def test_on_waits_no_longer_than_for_the_icon_itself(self):
        self.notes = [{"notifications": None}] * 200 + [{"notifications": "asked"}]
        with mock.patch.object(autostart, "STARTED_SECONDS", 0.05):
            self.assertEqual(self.icon("on"), self.tells(0, ON))

    def test_a_second_copy_has_an_icon_of_its_own(self):
        with self.copy(self.tmp / "a copy"):
            words = autostart._Launchd("icon").words()
            label = autostart._Launchd("icon").label
        self.assertRegex(label, "^tech.jobos.icon.[0-9a-f]{8}$")
        self.assertEqual(words[5:], ["jobos", "--home", str(self.tmp / "a copy"), "client", "icon",
                                     "run"])

    def test_the_icon_needs_no_ffmpeg_and_takes_it_along_for_a_recorder(self):
        """`jobos client autostart on` runs from its menu with the PATH of the icon's agent."""
        self.icon("on")
        ffmpeg = self.ffmpeg()
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            self.assertEqual(self.icon("on")[0], 0)
            self.assertIn(str(self.bin), self.agent()["EnvironmentVariables"]["PATH"])
            ffmpeg.unlink()
            self.assertEqual(self.icon("on"), self.tells(0, ON))
            self.assertEqual(self.agent()["EnvironmentVariables"]["PATH"], autostart.SYSTEM_PATH)

    def test_on_a_second_time_changes_nothing(self):
        self.icon("on")
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertEqual(self.changes(), [self.loads()])

    def test_an_icon_that_runs_is_never_ended_by_on(self):
        """The command can be its own child, started from its menu, and would end with it."""
        self.icon("on")
        self.python = "/opt/another/python3"
        for command in (("client", "icon", "on"), ("client", "autostart", "on")):
            with self.subTest(command):
                before = self.agent()
                self.python += "x"
                self.assertEqual(self.run_command(*command)[0], 0)
                self.assertNotEqual(self.agent(), before, "it counts from the next login on")
                self.assertNotIn(self.ends(), self.changes())
                self.assertEqual(self.changes().count(self.loads()), 1)

    def test_one_that_has_ended_is_started_again(self):
        self.icon("on")
        with mock.patch.object(icon, "runs", lambda dirs: len(self.changes()) == 3):
            self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertEqual(self.changes(), [self.loads(), self.ends(), self.loads()])

    def test_the_command_icon_says_what_is_lost_when_it_is_switched_off(self):
        self.icon("on")
        self.assertEqual(self.icon("off"), self.tells(0, OFF))
        self.assertEqual(self.changes(), [self.loads(), self.ends()])
        self.assertFalse(self.plist.exists())
        self.assertEqual(self.icon("off"), self.tells(0, (
            "Nothing starts the icon when you log in: the launchd agent tech.jobos.icon is not "
            "installed. Nothing was changed.\n")))

    def test_status_says_whether_it_runs_and_whether_it_comes_back(self):
        self.assertEqual(self.icon("status"), self.tells(0, (
            "Nothing starts the icon when you log in: the launchd agent tech.jobos.icon is not "
            "installed. `jobos client icon on` installs it.\nThe icon does not run now.\n")))
        self.by_hand = True
        self.assertTrue(self.icon("status")[1].endswith("installs it.\nThe icon runs now.\n"))
        self.by_hand = False
        self.icon("on")
        self.assertEqual(self.icon("status"), self.tells(0, STANDS))
        self.tool("launchctl", "bootout", f"gui/4242/{self.LABEL}")
        self.assertEqual(self.icon("status"), self.tells(0, (
            "The icon starts when you log in: the launchd agent tech.jobos.icon is installed.\n"
            "The icon does not run now.\n")))

    def test_status_says_that_macos_does_not_show_its_notifications(self):
        """Of one that runs. One that was killed leaves what it has told."""
        self.icon("on")
        for notifications, said in (("refused", SHOWS_NONE), ("asked", ASKS), ("unasked", ""),
                                    (None, "")):
            with self.subTest(notifications):
                self.notes = [{"notifications": notifications}]
                self.assertEqual(self.icon("status"), self.tells(0, STANDS + said))
        self.notes = [{"notifications": "refused"}]
        self.tool("launchctl", "bootout", f"gui/4242/{self.LABEL}")
        self.assertTrue(self.icon("status")[1].endswith("The icon does not run now.\n"))

    def test_where_the_person_has_switched_it_off_in_the_system_settings(self):
        os.environ["FAKE_HELPER"] = "off"
        off = ("JobOS is switched off in System Settings, under General, Login Items. Switch it "
               "on there.\n")
        said = ("The launchd agent tech.jobos.icon is installed, but the icon does not start when "
                f"you log in: {off}")
        self.assertEqual(self.icon("on"), self.tells(0, f"{said}The icon was started now.\n"))
        self.python = "/opt/another/python3"
        self.assertEqual(self.icon("on"), self.tells(0, said), "it runs, and is left alone")
        self.assertEqual(self.icon("status"), self.tells(0, (
            "The icon does not start when you log in: the launchd agent tech.jobos.icon is "
            f"installed, but {off}The icon runs now.\n")))

    def test_a_helper_application_that_shows_no_icon_is_not_asked_to(self):
        """It is one of an older JobOS, or none was built yet."""
        os.environ["FAKE_HELPER"] = "old"
        older = (f"The helper application at {self.app} is older than this JobOS and shows no "
                 "icon. Build it anew with `jobos client helper build`, then run `jobos client "
                 "icon on` again.")
        self.assertEqual(self.icon("on"), self.tells(1, "", older))
        self.app.unlink()
        self.assertEqual(self.icon("on"), self.tells(1, "", (
            f"The helper application is not at {self.app}. macOS shows the icons of applications "
            "alone, so that one shows JobOS's. Build it with `jobos client helper build`, then "
            "run `jobos client icon on` again.")))
        self.assertEqual(self.changes(), [])
        self.assertFalse(self.plist.exists())

    def test_without_launchctl_no_way_by_hand_is_named(self):
        """No program in a terminal can show an icon on a Mac."""
        self.tools.clear()
        self.assertEqual(self.icon("on"), self.tells(1, "", (
            "`launchctl`, which is what starts a program at login on this system, was not "
            "found.")))

    def test_an_icon_that_ends_right_after_its_start(self):
        with mock.patch.object(autostart, "_came_up", lambda role: False):
            code, out, err = self.icon("on")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, (
            "jobos: The launchd agent tech.jobos.icon is installed: the icon starts when you log "
            "in. But the icon ended right after its start. What it printed is in "
            f"{paths.dirs().state / 'icon.log'}.\n"))

    def test_one_that_is_slow_is_named_with_the_command_that_says_more(self):
        with mock.patch.dict(os.environ, {"FAKE_PROCESS": "alive"}), \
                mock.patch.object(autostart, "_came_up", lambda role: False), \
                mock.patch.object(icon, "runs", lambda dirs: False):
            code, out, _err = self.icon("on")
        self.assertEqual(code, 0)
        self.assertIn("The icon was started and had not come up within 5 seconds. `jobos client "
                      "icon status` says later whether it runs.", out)

    def test_run_in_a_terminal_says_how_it_is_started(self):
        with mock.patch.object(sys, "stdin", None):
            code, _out, err = self.icon("run")
        self.assertEqual(code, 1)
        self.assertIn("`jobos client icon on` starts the one that shows JobOS's.", err)

    # With the recorder's entry

    def recorder(self, switch):
        return self.run_command("client", "autostart", switch)

    def test_it_comes_and_goes_with_the_entry_of_the_recorder(self):
        code, out, err = self.recorder("on")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(f"(choose Allow).\n{ON}"), out)
        self.assertEqual(self.changes(), [self.loads("tech.jobos.client"), self.loads()])
        code, out, err = self.recorder("off")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(f"What the entry had started is stopped.\n{OFF}"), out)
        self.assertFalse(self.plist.exists() or self.recorders.exists())

    def test_nothing_is_said_of_an_icon_that_stays_as_it_is(self):
        self.recorder("on")
        self.assertNotIn("icon", self.recorder("on")[1])
        self.icon("off"), self.recorder("off")
        self.assertNotIn("icon", self.recorder("off")[1])

    def test_an_icon_that_was_switched_on_for_itself_goes_too(self):
        self.icon("on")
        self.assertTrue(self.recorder("off")[1].endswith(f"Nothing was changed.\n{OFF}"))

    def test_what_keeps_the_icon_away_keeps_no_recorder_from_starting(self):
        os.environ["FAKE_HELPER"] = "old"
        code, out, err = self.recorder("on")
        self.assertEqual(code, 0)
        self.assertIn("The recorder was started now.", out)
        self.assertIn("is older than this JobOS and shows no icon", err)
        self.assertTrue(self.recorders.exists())
        self.assertFalse(self.plist.exists())

    def test_it_comes_too_where_the_recorder_cannot_start(self):
        """It is there to say that nothing is recorded."""
        files.write_json(paths.dirs().config / "recorder.json", {"capture": "none"})
        code, out, err = self.recorder("on")
        self.assertEqual(code, 1)
        self.assertIn("the settings must name", err)
        self.assertTrue(out.endswith(ON), out)

    def test_where_the_recorder_gets_no_entry_the_icon_gets_none(self):
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "bootstrap"}):
            self.assertEqual(self.recorder("on")[0], 1)
        self.assertFalse(self.plist.exists())

    def test_the_server_has_nothing_to_do_with_it(self):
        self.assertEqual(self.run_command("server", "autostart", "on")[0], 0)
        self.assertFalse(self.plist.exists())
        self.icon("on")
        self.assertEqual(self.run_command("server", "autostart", "off")[0], 0)
        self.assertTrue(self.plist.exists())


class OnLinux(Account):
    """The program that shows the icon is `jobos.client.icon_linux`. Whether this computer has a
    Python for it is for the test to say (`shows`)."""

    UNIT = "jobos-icon.service"

    def setUp(self):
        super().setUp()
        self.notes, self.shows = [{"place": True, "notifications": None}], ["the face"]
        self.locked = False
        for change in (mock.patch.dict(icon._FACES, {"linux": None}),
                       mock.patch.object(icon, "_locked", lambda: self.locked),
                       mock.patch.object(icon_linux, "command", lambda: self.shows)):
            change.start()
            self.addCleanup(change.stop)

    def up(self):
        return self.UNIT in (self.manager() or {"active": []})["active"]

    def test_on_has_systemd_start_it(self):
        waits = mock.Mock(side_effect=AssertionError("the icon has told of its place"))
        with mock.patch.object(icon, "time", Clock(sleep=waits)):
            self.assertEqual(self.icon("on"), self.tells(0, ON))
        unit = self.home / ".config" / "systemd" / "user" / self.UNIT
        self.assertEqual(unit.read_text(encoding="utf-8"), """[Unit]
Description=JobOS icon

[Service]
ExecStart=/usr/bin/env /opt/py/bin/python3 -P -m jobos client icon run
Restart=on-failure
RestartSec=10
# The stop signal goes to the main process alone, which ends the program that shows the icon.
# What a click has started goes on, such as a browser.
KillMode=process
TimeoutStopSec=60
# Where the memory runs out and Linux ends one of the programs that this one has started, the
# others go on.
OOMPolicy=continue

[Install]
WantedBy=default.target
""")
        self.assertEqual(self.changes(), [
            stand_ins.RELOAD, stand_ins.systemctl("enable", self.UNIT),
            stand_ins.systemctl("restart", self.UNIT)])
        self.assertEqual(self.icon("off"), self.tells(0, OFF))

    def test_a_desktop_without_a_place_for_it_is_said(self):
        """The icon has told of it a moment after its start. Its notifications come all the same."""
        self.notes = [{}, {"place": None}, {"place": False}]
        self.assertEqual(self.icon("on"), self.tells(0, UNSEEN + NO_PLACE))
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(self.icon("status"), self.tells(0, STANDS + NO_PLACE))
        self.notes = [{"place": True}]
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertEqual(self.icon("status"), self.tells(0, STANDS))

    def test_behind_a_locked_screen_a_place_that_is_missing_tells_nothing(self):
        """GNOME ends its extensions there, and starts them again when the screen is unlocked."""
        self.icon("on")
        self.notes, self.locked = [{"place": False}], True
        self.assertEqual(self.icon("status"), self.tells(0, STANDS))
        self.assertEqual(icon.amiss(), "")
        self.locked = False
        self.assertEqual(icon.amiss(), NO_PLACE.rstrip("\n"))

    def test_on_waits_no_longer_than_for_the_icon_itself(self):
        self.notes = [{"place": None}] * 200 + [{"place": False}]
        with mock.patch.object(autostart, "STARTED_SECONDS", 0.05):
            self.assertEqual(self.icon("on"), self.tells(0, ON))

    def test_without_a_python_that_can_show_it_nothing_is_installed(self):
        """An icon could be started again and again there, and nobody would see one."""
        self.shows = []
        self.assertEqual(self.icon("on"), self.tells(1, "", NO_BINDINGS))
        self.assertEqual(self.changes(), [])
        code, out, _err = self.icon("status")
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith(f"\nThe icon does not run now.\n{NO_BINDINGS}\n"), out)
        # The recorder needs neither, and is started all the same.
        code, out, err = self.run_command("client", "autostart", "on")
        self.assertEqual((code, err), (0, f"jobos: {NO_BINDINGS}\n"))
        self.assertIn("the recorder starts when you log in", out)

    def test_an_icon_that_was_there_before_the_bindings_went_can_be_taken_away(self):
        self.icon("on")
        self.shows = []
        self.assertEqual(self.icon("off"), self.tells(0, OFF))

    def test_an_icon_that_runs_is_never_ended_by_on(self):
        self.icon("on")
        self.python = "/opt/another/python3"
        self.assertEqual(self.run_command("client", "autostart", "on")[0], 0)
        self.assertEqual(self.changes().count(stand_ins.systemctl("restart", self.UNIT)), 1)
        self.assertNotIn(stand_ins.systemctl("restart", self.UNIT), self.changes()[3:])

    def test_a_unit_whose_icon_is_still_ending_is_started_again(self):
        """systemd calls it active until its process has ended."""
        self.icon("on")
        with mock.patch.object(icon, "runs", lambda dirs: False):
            self.icon("on")
        self.assertEqual(self.changes().count(stand_ins.systemctl("restart", self.UNIT)), 2)

    def test_one_that_a_person_has_started_is_left_alone(self):
        self.by_hand = True
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertFalse(self.up())
        self.assertEqual(self.icon("off"), self.tells(0, (
            f"The systemd user unit {self.UNIT} is removed: the icon no longer starts when you "
            "log in.\nThe icon that runs now was started by hand and was left alone.\n")))

    def test_a_login_without_a_service_manager_can_start_it_by_hand(self):
        with mock.patch.dict(os.environ, {"FAKE_NO_MANAGER": "1"}):
            code, _out, err = self.icon("on")
        self.assertEqual(code, 1)
        self.assertTrue(err.endswith("Start the icon by hand with: jobos client icon run\n"), err)


class OnWindows(Account):
    SYSTEM = "win32"
    TOOLS = ()
    KEY = stand_ins.RUN
    NAME = r"Software\Classes\AppUserModelId\tech.jobos.icon"

    def setUp(self):
        super().setUp()
        self.registry, self.asked, self.pid = stand_ins.Registry(), 0, None
        self.notes = None
        folder = self.tmp / "Program Files"
        folder.mkdir()
        self.python = str(folder / "python.exe")
        self.pythonw = folder / "pythonw.exe"
        self.pythonw.write_text("", encoding="utf-8")
        self.stubborn = 1       # how often it has to be asked to end
        for change in (
                mock.patch.dict(icon._FACES, {"win32": None}),
                mock.patch.object(autostart, "_winreg", lambda: self.registry),
                mock.patch.object(autostart, "_detached", self.start),
                mock.patch.object(icon, "STOP_SECONDS", 0.2),
                mock.patch.object(icon_windows, "request_stop", self.request_stop)):
            change.start()
            self.addCleanup(change.stop)

    def up(self):
        return self.pid is not None

    def told(self, dirs):
        return autostart._wrote(dirs.state / "front" / "icon.json")

    def start(self, words, pid=4711, terminal=False):
        """The icon notes its process, and beside its log too where it has no terminal. Its face has
        Windows sign the notifications as JobOS's."""
        self.words, self.pid = words, pid
        self.registry.keys[self.NAME] = {"DisplayName": "JobOS"}
        state = paths.prepare(paths.dirs()).state
        files.write_json(files.private_dir(state / "front") / "icon.json", {"pid": pid})
        if not terminal:
            (state / "icon.log.pid").write_text(f"{pid}\n", encoding="utf-8")
        return mock.Mock(poll=lambda: None)

    def request_stop(self):
        self.asked += 1
        if self.asked >= self.stubborn:
            self.pid = None
        return True

    def test_on_writes_the_value_and_starts_it_and_off_has_its_face_end(self):
        self.stubborn = 3
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertEqual(self.registry.keys[self.KEY], {
            "JobOS icon": f'"{self.pythonw}" -P -m jobos client icon run'})
        self.assertEqual(self.words, [str(self.pythonw), "-P", "-m", "jobos", "client", "icon",
                                      "run"])
        self.assertEqual(self.icon("off"), self.tells(0, OFF))
        self.assertEqual((self.registry.keys, self.asked), ({self.KEY: {}}, 3))

    def test_on_waits_for_nothing_that_the_icon_does_not_tell(self):
        waits = mock.Mock(side_effect=AssertionError("there is no word to wait for"))
        with mock.patch.object(icon, "time", Clock(sleep=waits)):
            self.assertEqual(self.icon("on"), self.tells(0, ON))

    def test_an_icon_that_runs_is_never_ended_by_on(self):
        self.icon("on")
        self.registry.keys[self.KEY]["JobOS icon"] = "another command"
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertIn("client icon run", self.registry.keys[self.KEY]["JobOS icon"])
        self.assertEqual((self.asked, self.pid), (0, 4711))

    def test_one_that_does_not_end_is_said(self):
        self.stubborn = 200
        self.icon("on")
        code, out, err = self.icon("off")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: the icon did not end within 0.2 seconds\n")

    def test_one_in_a_terminal_is_left_alone(self):
        self.start([], 4712, terminal=True)
        self.assertEqual(self.icon("on"), self.tells(0, ON))
        self.assertEqual(self.pid, 4712)
        self.assertIn("was started by hand and was left alone.\n", self.icon("off")[1])
        self.assertEqual((self.asked, self.pid), (0, 4712))
        self.assertIn(self.NAME, self.registry.keys, "its notifications would lose their name")

    def test_a_registry_that_keeps_the_name_is_said(self):
        self.icon("on")
        refused = PermissionError(13, "Access is denied")
        with mock.patch.object(self.registry, "DeleteKey", side_effect=refused):
            code, out, err = self.icon("off")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: The icon has ended and does not start at login any more. But "
                              f"the registry key HKCU\\{self.NAME} could not be removed: Access "
                              "is denied\n")

    def test_one_that_has_ended_is_not_asked(self):
        self.icon("on")
        self.pid = None
        self.assertEqual(self.icon("off"), self.tells(0, OFF))
        self.assertEqual(self.asked, 0)


class WhereNoFaceIs(Account):
    """A system that has no line in `icon._FACES`."""

    def setUp(self):
        super().setUp()
        change = mock.patch.dict(icon._FACES, clear=True)
        change.start()
        self.addCleanup(change.stop)

    def up(self):
        return False

    def test_the_command_says_so(self):
        for system in ("linux", "win32"):
            self.SYSTEM = system
            for switch in ("on", "off", "status", "run"):
                with self.subTest(system, switch=switch):
                    self.assertEqual(self.icon(switch), self.tells(
                        1, "", "JobOS has no icon on this system yet."))
        self.assertIsNone(self.manager())

    def test_nothing_else_speaks_of_one_or_makes_one(self):
        for switch in ("on", "status", "off"):
            _code, out, err = self.run_command("client", "autostart", switch)
            self.assertNotIn("icon", out + err)
        self.assertNotIn("icon", json.dumps(self.manager()))


if __name__ == "__main__":
    unittest.main()
