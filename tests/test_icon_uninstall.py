"""`jobos uninstall` and JobOS's icon: what starts it at login goes, it ends after the recorder and
before the application of a Mac that it runs as, and its files go with the others.

The computer is that of `tests/care_uninstall_support.py`, as a Mac, which is the system that has an
icon.
"""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, paths, uninstall
from jobos.client import icon
from jobos.client.recorder import macos, supervisor
from tests.care_uninstall_support import Computer, RunKeys

LABEL = "tech.jobos.icon"
ENDED = ("The icon has ended, and nothing starts it at login any more: the launchd agent "
         f"{LABEL} is removed.")

ICON = """
import os, signal, sys, time
from jobos import files, paths
from jobos.client import icon
from jobos.client.recorder import supervisor
ends = signal.SIG_IGN if sys.argv[1] == "deaf" else lambda *_: sys.exit()
signal.signal(signal.SIGTERM, ends)
front = files.private_dir(icon._front(paths.dirs()))
held = supervisor.claim(front, icon.LOCK)
files.write_json(front / icon.NOTE, {
    "pid": os.getpid(), "started": supervisor.process_start(os.getpid())})
print("ready", flush=True)
time.sleep(120)
"""
"""A program that is the icon of this copy to every command. It is asked to end by a signal."""


class OnAMac(Computer):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        self.programs |= {"tccutil", "defaults"}
        self.runs = True        # whether the icon runs where launchd has its agent loaded
        self.place = self.home / "Applications" / "JobOS.app"
        for change in (mock.patch.dict(icon._FACES, {"darwin": icon._of_the_application}),
                       mock.patch.object(macos, "app_dirs",
                                         lambda: (self.place.parent, self.tmp / "Applications")),
                       mock.patch.object(macos, "allowed", lambda app: {}),
                       mock.patch.object(uninstall, "GONE_SECONDS", 0),
                       mock.patch.object(icon, "STOP_SECONDS", 1),
                       mock.patch.object(autostart, "POLL_SECONDS", 0.01)):
            self.enterContext(change)
        paths.prepare(self.dirs)

    def icon_by_its_entry(self):
        """The icon runs, started by launchd, for as long as that has its agent loaded. Returns the
        agent's file."""
        way = self.entry("icon")
        self.tool("launchctl", "bootstrap", "gui/4242", str(way.path))
        self.enterContext(mock.patch.object(
            icon, "runs", lambda dirs: self.runs and LABEL in self.manager()["loaded"]))
        return way.path

    def icon_without_an_entry(self, how="well"):
        """Another program is the icon, as one whose agent somebody has removed. Returns it."""
        process = subprocess.Popen([sys.executable, "-B", "-c", ICON, how],
                                   stdout=subprocess.PIPE, cwd=Path(__file__).parent.parent)
        self.addCleanup(self.ended, process)
        self.assertEqual(process.stdout.readline().strip(), b"ready")
        return process

    def test_an_uninstall_takes_its_entry(self):
        plist, application = self.icon_by_its_entry(), self.app(self.place)
        beside = self.neighbor(plist)
        self.assertEqual([str(thing) for thing in uninstall.look(self.dirs).removed][0],
                         "the icon, which runs now, and what starts it at login")
        status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 0, out)
        self.assertIn("Ending the icon.\n", out)
        self.assertIn(f"  {ENDED}\n", out)
        self.assertFalse(plist.exists() or application.exists())
        self.assertNotIn(LABEL, self.manager()["loaded"])
        self.whole(beside)

    def test_the_icon_ends_after_the_two_roles_and_before_the_application_goes(self):
        """Until then it shows how the two others stand, and it runs as the application."""
        self.icon_by_its_entry()
        self.app(self.place)
        for role in uninstall.ROLES:
            self.entry(role)
        there, end = [], uninstall._end

        def ends(role, *more):
            there.append((role, self.place.exists()))
            return end(role, *more)

        with mock.patch.object(uninstall, "_end", ends):
            self.uninstall("--yes")
        self.assertEqual(there, [
            ("client", True), ("server", True), ("icon", True),
            ("client", False), ("server", False), ("icon", False)])

    def test_one_that_does_not_run_loses_what_starts_it(self):
        self.runs = False
        plist = self.icon_by_its_entry()
        self.assertIn("what starts the icon at login",
                      map(str, uninstall.look(self.dirs).removed))
        _, out, _ = self.uninstall("--yes")
        self.assertIn("  Nothing starts the icon at login any more: the launchd agent "
                      f"{LABEL} is removed.\n", out)
        self.assertFalse(plist.exists())

    def test_its_files_go_and_a_persons_beside_them_stays(self):
        front = self.dirs.state / "front"
        own = [self.put(front / name) for name in ("icon.json", "icon.lock", "icon.png")]
        own += [self.put(self.dirs.state / name) for name in ("icon.log", "icon.log.1")]
        mine = self.neighbor(own[0])
        self.assertIn(f"mine.txt in {front}", uninstall.look(self.dirs).others)
        self.uninstall("--yes")
        self.assertEqual([path for path in own if path.exists()], [])
        self.whole(mine)
        mine.unlink()
        self.uninstall("--yes")
        self.assertFalse(self.dirs.state.exists())

    @unittest.skipIf(sys.platform == "win32", "Windows has no signal that asks a program to end")
    def test_one_that_no_entry_has_started_is_asked_to_end(self):
        """Its process is known by the number that it has noted, and by its start: the system gives
        a number out again."""
        process = self.icon_without_an_entry()
        note = icon.told(self.dirs)
        self.assertEqual(icon.pid(self.dirs), process.pid)
        files.write_json(self.dirs.state / "front" / "icon.json", {**note, "started": "another"})
        self.assertIsNone(icon.pid(self.dirs))
        self.assertFalse(icon.stop(self.dirs))
        self.assertIsNone(process.poll(), "it may be another program's number")
        files.write_json(self.dirs.state / "front" / "icon.json", note)
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, process.wait(20)), (0, 0), out)
        self.assertIn("  The icon has ended.\n", out)
        self.assertIsNone(icon.pid(self.dirs))

    def test_a_note_without_an_icon_names_no_process(self):
        """An icon that was killed leaves its note. Windows tells of no process when it started, so
        there the lock alone says that the note is of one that runs."""
        files.write_json(files.private_dir(self.dirs.state / "front") / "icon.json",
                         {"pid": 4713, "started": None})
        with mock.patch.object(supervisor, "process_start", lambda pid: None):
            self.assertIsNone(icon.pid(self.dirs))
            with mock.patch.object(icon, "runs", lambda dirs: True):
                self.assertEqual(icon.pid(self.dirs), 4713)

    @unittest.skipIf(sys.platform == "win32", "Windows has no signal that asks a program to end")
    def test_while_it_runs_everything_that_it_uses_stays(self):
        self.app(self.place)
        self.recording()
        process = self.icon_without_an_entry("deaf")
        self.listed = [uninstall.Process(process.pid, 1, "icon", self.dirs)]
        status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual(status, 1)
        self.assertIn("  The icon still runs. End it with Ctrl-C in the terminal that it runs in. "
                      "The reason: the icon did not end within 1 seconds. Until then everything "
                      "that the icon uses stays. ", out)
        self.assertIn(f"  {self.place} stays with the icon.\n", out)
        self.assertIn("is not deleted, because JobOS's files stay as long as the icon runs or "
                      "starts at login; ", out)
        self.assertTrue(self.place.exists() and (self.dirs.state / "front").exists())

    def test_its_command_line_is_told_from_the_recorders(self):
        python, helper = "/opt/py/bin/python3", "/x/JobOS.app/Contents/MacOS/JobOS"
        for words, told in (
                ([python, "-m", "jobos", "client", "icon", "run"], ("icon", "")),
                ([python, "-m", "jobos", "--home", "/h", "client", "icon", "run"], ("icon", "/h")),
                ([helper, "face", python, "-m", "jobos", "client", "icon", "run"], ("icon", "")),
                ([helper, "run", python, "-m", "jobos", "client", "run"], ("client", "")),
                (["jobos", "client", "icon", "run"], ("icon", "")),
                (["jobos", "client", "icon", "on"], None),
                (["jobos", "client", "icon"], None),
                (["jobos", "icon", "run"], None)):
            with self.subTest(words):
                self.assertEqual(uninstall._role_of(words), told)
        with mock.patch.dict(icon._FACES, clear=True):
            self.assertIsNone(uninstall._role_of([python, "-m", "jobos", "client", "icon", "run"]))

    def test_both_processes_of_the_icon_are_this_homes(self):
        """The helper application, which launchd starts, and its child, which notes its number. The
        list of a Mac shows no home."""
        files.write_json(files.private_dir(self.dirs.state / "front") / "icon.json", {"pid": 4713})
        self.listed = [uninstall.Process(4712, 1, "icon", None),
                       uninstall.Process(4713, 4712, "icon", None)]
        plan = uninstall.look(self.dirs)
        self.assertEqual((plan.pids, plan.sharing), ({4712, 4713}, ""))
        self.assertEqual([(role.name, role.runs) for role in plan.roles], [("icon", True)])

    def test_the_application_stays_for_the_icon_of_another_home(self):
        self.app(self.place)
        self.listed = [uninstall.Process(11, 1, "icon", paths.dirs(
            {"JOBOS_HOME": str(self.tmp / "another")}))]
        self.assertEqual(uninstall.look(self.dirs).sharing,
                         f"the JobOS in {self.tmp / 'another'} (its icon runs)")
        self.uninstall("--yes")
        self.assertTrue(self.place.exists())
        self.listed = []
        with self.copy(self.tmp / "a copy"):
            other = self.entry("icon").path
        self.assertIn(other.name.removesuffix(".plist"), uninstall.look(self.dirs).sharing)

    def test_an_entry_of_a_persons_for_the_icon_keeps_the_application(self):
        """It has the name of JobOS's and runs something else."""
        self.app(self.place)
        plist = self.entry("icon").path
        plist.write_bytes(plist.read_bytes().replace(b"<string>icon</string>",
                                                     b"<string>picture</string>"))
        plan = uninstall.look(self.dirs)
        self.assertNotIn("JobOS.app", str(plan.removed))
        self.assertIn(f"The launchd agent {LABEL} does not run the icon as JobOS has it run",
                      " ".join(plan.notes))
        _, out, _ = self.uninstall("--yes")
        self.assertTrue(plist.exists() and self.place.exists(), out)

    def test_one_that_was_started_since_is_named(self):
        """Somebody has started it while the files went. It works on without them."""
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        with mock.patch.object(icon, "runs", lambda dirs: True):
            uninstall._started_since(plan, set(), True, report)
        self.assertEqual(len(report.left), 1)
        self.assertTrue(report.left[0].startswith(
            "The icon runs: it was started after this command had looked for one. "))

    def test_what_macos_keeps_of_the_notifications_is_said(self):
        """A person who had said no would wait for the question after a new installation."""
        self.app(self.place)
        self.entry("client")
        [rows] = uninstall.look(self.dirs).system
        self.entry("icon")
        self.assertEqual(list(uninstall.look(self.dirs).system), [rows, (
            "your answer to whether JobOS may give notifications",
            "macOS remembers whether JobOS may give notifications, and does not ask again when "
            "JobOS is installed anew.")])


class OnWindows(Computer):
    """Windows signs the icon's notifications as JobOS's by a key of the registry, which goes with
    the icon. What Windows itself notes beside it has the person's own choices in it, and stays."""

    SYSTEM = "win32"
    KEY = r"Software\Classes\AppUserModelId\tech.jobos.icon"
    THING = (f"the registry key HKCU\\{KEY}, which has Windows sign the icon's notifications as "
             "JobOS's")
    GONE = (f"  The registry key HKCU\\{KEY} is removed, which had Windows sign the icon's "
            "notifications as JobOS's.\n")
    OF_WINDOWS = (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
                  r"\tech.jobos.icon", r"Control Panel\NotifyIconSettings\4711")

    def setUp(self):
        super().setUp()
        self.registry = RunKeys()
        self.stays = {name: {"DisplayName": "x"} for name in (
            f"{self.KEY}.0123abcd", self.KEY.replace("jobos", "example"), *self.OF_WINDOWS)}
        self.registry.keys = {self.KEY: {"DisplayName": "JobOS"}, **self.stays}
        for change in (mock.patch.dict(icon._FACES, {"win32": None}),
                       mock.patch.object(autostart, "_winreg", lambda: self.registry),
                       mock.patch.object(uninstall, "GONE_SECONDS", 0)):
            self.enterContext(change)
        paths.prepare(self.dirs)

    def test_the_name_of_the_notifications_goes_with_the_icon(self):
        self.entry("icon")
        self.assertEqual([str(thing) for thing in uninstall.look(self.dirs).removed][:2],
                         ["what starts the icon at login", self.THING])
        _, out, _ = self.uninstall("--yes")
        self.assertEqual(out.count(self.GONE), 1, out)
        self.assertEqual(self.registry.keys, {autostart.RUN_KEY: {}, **self.stays})

    def test_that_of_an_icon_from_a_terminal_goes_as_well(self):
        """Such an icon has no entry."""
        self.assertIn(self.THING, map(str, uninstall.look(self.dirs).removed))
        _, out, _ = self.uninstall("--yes")
        self.assertIn(self.GONE, out)
        self.assertEqual(self.registry.keys, self.stays)

    def test_without_one_nothing_is_said_of_it(self):
        self.entry("icon")
        del self.registry.keys[self.KEY]
        self.assertNotIn("registry key", str(uninstall.look(self.dirs).removed))
        self.assertNotIn("sign", self.uninstall("--yes")[1])

    def test_it_stays_with_an_icon_that_does_not_end(self):
        with mock.patch.object(icon, "runs", lambda dirs: True), \
                mock.patch.object(icon, "stop", lambda dirs: False):
            _, out, _ = self.uninstall("--yes")
        self.assertIn("The icon still runs.", out)
        self.assertNotIn(self.GONE, out)
        self.assertIn(self.KEY, self.registry.keys)

    def test_one_that_the_registry_keeps_is_named_with_what_removes_it(self):
        refused = PermissionError(13, "Access is denied")
        with mock.patch.object(self.registry, "DeleteKey", side_effect=refused, create=True):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 1)
        self.assertIn(f"  The registry key HKCU\\{self.KEY} stays: Access is denied. "
                      f"`reg delete HKCU\\{self.KEY} /f` removes it.\n", out)


class OnLinux(Computer):
    """Whose face comes later, with a stand-in for it. And Windows, by the name of its entry."""

    def test_its_entry_is_known_by_its_name(self):
        registry = RunKeys()
        for system, how in (
                ("linux", "the systemd user unit jobos-icon.service"),
                ("win32", 'the value "JobOS icon" of the registry key HKCU\\'
                          f"{autostart.RUN_KEY}")):
            with self.subTest(system), mock.patch.object(type(self), "SYSTEM", system), \
                    mock.patch.dict(icon._FACES, {system: None}), \
                    mock.patch.object(autostart, "_winreg", lambda: registry):
                with self.copy(self.tmp / f"a copy on {system}"):
                    other = autostart._way("icon").how
                    self.entry("icon")
                self.entry("icon")
                plan = uninstall.look(self.dirs)
                self.assertEqual(plan.roles, (uninstall.Role("icon", False, how),))
                self.assertIn(other, plan.sharing)


class NoIconHere(Computer):
    def test_a_system_without_a_face_knows_no_icon(self):
        """An entry with such a name is a person's there."""
        path = autostart._config_home() / "systemd" / "user" / "jobos-icon.service"
        self.put(path)
        plan = uninstall.look(self.dirs)
        self.assertEqual((plan.roles, plan.removed, plan.sharing), ((), (), ""))
        self.uninstall("--yes")
        self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
