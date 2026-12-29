"""What `jobos server|client autostart on` says became of the role that it was to start.

The ways of starting a program at login are those of `tests/test_autostart.py`: a stand-in
script for `systemctl`, `loginctl` and `launchctl`, a stand-in object for the registry of
Windows, and temporary directories for the account. Nothing is started here.
"""

import logging
import unittest
from unittest import mock

from jobos import autostart, paths
from jobos.client.recorder import macos, supervisor, windows
from jobos.server import run
from tests import test_autostart as stand_ins

LATER = ("The {noun} starts once that is corrected, at the next login or with `jobos {role} "
         "autostart on` again.")
LOOKS = autostart._came_up      # how `on` looks for the role it has started, unreplaced
NOUN = {"server": "server", "client": "recorder"}

REFUSED = {
    "server": {
        "text in another encoding": '{"listen": "127.0.0.1:0"}'.encode("utf-16"),
        "no JSON": b'{"listen": ',
        "JSON that is no object": b"[1]",
        "a value of another kind": b'{"listen": 8760}',
        "an address that is none": b'{"listen": "nowhere"}',
        "days that are no number": b'{"keep_video_days": "many"}',
    },
    "client": {
        "text in another encoding": '{"fps": 5}'.encode("utf-16"),
        "no JSON": b'{"fps": ',
        "JSON that is no object": b"[1]",
    },
}
"""Settings files that the program of each role refuses when it starts."""


class Account(stand_ins.Fixture):
    """An account whose entries are the stand-ins, with the settings file of each role."""

    def setUp(self):
        super().setUp()
        # `jobos ROLE run` sets up logging for its process, which here is the test run.
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        self.addCleanup(root.setLevel, level)
        self.addCleanup(lambda: [root.removeHandler(handler) for handler in root.handlers[:]
                                 if handler not in handlers])

    def settings(self, role):
        name = "server.json" if role == "server" else "recorder.json"
        return paths.prepare(paths.dirs()).config / name

    def the_program_says(self, role, status=None):
        """The one line with which `jobos ROLE run` refuses its settings, without the
        `jobos: ` in front. The recorder has a status of its own for that; a test names the
        `status` where something else keeps it. A program that went on to start would fail the
        test."""
        if status is None:
            status = supervisor.SETTINGS_REFUSED if role == "client" else 1
        went_on = AssertionError(f"`jobos {role} run` took the settings and went on to start")
        with mock.patch.object(run, "Store", side_effect=went_on), \
                mock.patch.object(supervisor, "Ring", side_effect=went_on):
            code, out, err = self.run_command(role, "run")
        self.assertEqual((code, out), (status, ""), err)
        [line] = err.splitlines()
        self.assertTrue(line.startswith("jobos: "), line)
        return line.removeprefix("jobos: ")

    def kept_from_starting(self, role):
        """`on` for a role whose settings are refused: what it raises."""
        with self.assertRaises(autostart.NotRunning) as raised:
            autostart.on(role)
        self.assertIs(raised.exception.started, False)
        return raised.exception

    def looking(self, *answers):
        """Have `on` look for the role that it starts as it does unreplaced, without the
        wait between two looks. `answers` are what it finds, look by look, and the last of
        them at every look after that. The first look is the one before the start."""
        left = list(answers)
        self.looks = []

        def runs(role):
            self.looks.append(role)
            return left.pop(0) if len(left) > 1 else left[0]

        return mock.patch.multiple(autostart, _came_up=LOOKS, runs=runs, STARTED_SECONDS=0.05,
                                   POLL_SECONDS=0.01)


class Refusals:
    """The tests of `on` beside a settings file that the role's program refuses. A class for
    each system gives them its way of starting at login: `how` names the entry, and
    `left_installed` holds that the entry is in place and that nothing was started."""

    def installed(self, role):
        """The sentence that says that the entry of `role` is installed."""
        how = self.how(role)
        return f"{how[0].upper()}{how[1:]} is installed: the {NOUN[role]} starts when you log in."

    def test_a_role_that_runs_after_its_start_was_started(self):
        for role in autostart.ROLES:
            with self.subTest(role=role), self.looking(False, False, True):
                said = autostart.on(role).splitlines()
                self.assertEqual(said[:2], [self.installed(role),
                                            f"The {NOUN[role]} was started now."])
                self.assertEqual(self.looks, [role] * 3)
                self.was_started(role)

    def test_a_role_that_does_not_run_after_its_start_is_said_to_have_ended(self):
        for role in autostart.ROLES:
            with self.subTest(role=role), self.looking(False):
                with self.assertRaises(autostart.NotRunning) as raised:
                    autostart.on(role)
                ended = raised.exception
                self.assertEqual((ended.installed, ended.started), (self.installed(role), True))
                self.assertEqual(str(ended), f"the {NOUN[role]} ended right after its start. "
                                             f"{self.printed(role)}")
                self.assertGreater(len(self.looks), 2, "it was looked for once and no more")
                self.was_started(role)

    def test_the_command_says_so_in_one_line_and_ends_with_status_1(self):
        for role in autostart.ROLES:
            with self.subTest(role=role), self.looking(False):
                code, out, err = self.run_command(role, "autostart", "on")
                self.assertEqual(code, 1)
                self.assertEqual(out.splitlines(), [self.installed(role)])
                self.assertEqual(err.splitlines(), [
                    f"jobos: the {NOUN[role]} ended right after its start. "
                    f"{self.printed(role)}"])

    def test_the_entry_is_installed_and_the_programs_own_sentence_is_said(self):
        for role, refused in REFUSED.items():
            for what, content in refused.items():
                with self.subTest(role=role, file=what):
                    self.settings(role).write_bytes(content)
                    kept = self.kept_from_starting(role)
                    self.assertEqual(kept.installed, self.installed(role))
                    first, second = str(kept).splitlines()
                    self.assertEqual(first, self.the_program_says(role))
                    self.assertEqual(second, LATER.format(noun=NOUN[role], role=role))
                    self.left_installed(role)

    def test_the_command_prints_both_and_ends_with_status_1(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.settings(role).write_bytes(b"[1]")
                code, out, err = self.run_command(role, "autostart", "on")
                self.assertEqual(code, 1)
                self.assertEqual(out.splitlines(), [self.installed(role)])
                self.assertEqual(err.splitlines(), [
                    f"jobos: {self.the_program_says(role)}",
                    LATER.format(noun=NOUN[role], role=role)])
                self.assertNotIn("was started now", out + err)
                self.left_installed(role)

    def test_settings_that_the_program_takes_do_not_keep_it_from_being_started(self):
        """A byte order mark in front of the text is read past by both programs."""
        mark = b"\xef\xbb\xbf"
        for role, content in (("server", mark + b'{"listen": "127.0.0.1:0"}'),
                              ("client", mark + b'{"fps": 5}')):
            with self.subTest(role=role):
                self.settings(role).write_bytes(content)
                self.assertIn(f"The {NOUN[role]} was started now.",
                              autostart.on(role).splitlines())

    def test_a_file_that_cannot_be_opened_keeps_the_server_from_being_started(self):
        """The server refuses it in a sentence, as it refuses one that holds no settings."""
        self.settings("server").mkdir()
        first, second = str(self.kept_from_starting("server")).splitlines()
        self.assertTrue(first.startswith(
            f"the settings file {self.settings('server')} cannot be read: "), first)
        self.assertEqual(second, LATER.format(noun="server", role="server"))
        self.left_installed("server")

    def test_a_copy_of_its_own_is_held_against_its_own_settings(self):
        self.settings("server").write_bytes(b"[1]")
        with self.copy(self.tmp / "second"):
            self.assertIn("The server was started now.", autostart.on("server").splitlines())
            self.settings("server").write_bytes(b"[1]")
            self.assertIn(str(self.settings("server")), str(self.kept_from_starting("server")))

    def test_a_role_that_a_person_started_is_left_alone_and_its_settings_are_not_read(self):
        """Nothing is started beside a role that runs, so there is no start to speak of."""
        self.recorder_runs()
        self.settings("client").write_bytes(b"[1]")
        said = autostart.on("client")
        self.assertIn("The recorder runs already, started by hand, and was left alone.", said)


class WithSystemd(Refusals, Account):
    """Linux: a systemd user unit."""

    def how(self, role):
        return f"the systemd user unit jobos-{role}.service"

    def printed(self, role):
        return f"`journalctl --user -u jobos-{role}.service` shows what it printed."

    def was_started(self, role):
        self.assertIn(stand_ins.systemctl("restart", f"jobos-{role}.service"), self.changes())

    def left_installed(self, role):
        unit = f"jobos-{role}.service"
        self.assertTrue((self.home / ".config" / "systemd" / "user" / unit).is_file())
        found = self.manager()
        self.assertIn(unit, found["enabled"])
        self.assertNotIn(unit, found["active"])
        self.assertEqual([call for call in found["calls"] if "restart" in call], [])

    def test_a_unit_that_runs_from_an_older_file_is_neither_stopped_nor_started_anew(self):
        autostart.on("client")
        self.recorder_runs()
        unit = self.home / ".config" / "systemd" / "user" / stand_ins.CLIENT
        unit.write_text("[Unit]\nDescription=an older text\n", encoding="utf-8")
        before = self.changes()
        self.settings("client").write_bytes(b"[1]")
        self.kept_from_starting("client")
        self.assertEqual(self.changes()[len(before):], [
            stand_ins.RELOAD, stand_ins.systemctl("enable", stand_ins.CLIENT)])
        self.assertIn("ExecStart=", unit.read_text(encoding="utf-8"))
        self.assertEqual(self.manager()["active"], [stand_ins.CLIENT])


class WithLaunchd(Refusals, Account):
    """macOS: a launchd agent."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        # The helper application, where a recorder without settings looks for it.
        program = self.home / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        for patch in (mock.patch.object(autostart, "POLL_SECONDS", 0.01),
                      mock.patch.object(macos, "app_dirs", lambda: (
                          self.home / "Applications", self.tmp / "Applications"))):
            patch.start()
            self.addCleanup(patch.stop)

    def how(self, role):
        return f"the launchd agent {stand_ins.AGENT}.{role}"

    def printed(self, role):
        return f"What it printed is in {paths.dirs().state / f'{role}.log'}."

    def was_started(self, role):
        self.assertIn("bootstrap", [call[1] for call in self.changes()
                                    if call[-1].endswith(f"{role}.plist")])

    def left_installed(self, role):
        label = f"{stand_ins.AGENT}.{role}"
        self.assertTrue((self.home / "Library" / "LaunchAgents" / f"{label}.plist").is_file())
        self.assertEqual(self.changes(), [], "launchd was told to load the agent")


class Ended:
    """A stand-in for a process that this program has started, and that has ended."""

    def poll(self):
        return 1


class RunKeyAccount(Account):
    """An account on Windows: the registry is the stand-in, and what a value starts is
    noted in `started`. Nothing is started, so its process is one that has ended."""

    SYSTEM = "win32"
    TOOLS = ()

    def setUp(self):
        super().setUp()
        self.registry = stand_ins.Registry()
        scripts = self.tmp / "Program Files" / "Python"
        scripts.mkdir(parents=True)
        for name in ("python.exe", "pythonw.exe"):
            (scripts / name).write_text("a stand-in for the program", encoding="utf-8")
        self.python = str(scripts / "python.exe")
        self.pythonw = str(scripts / "pythonw.exe")
        self.started = []
        for patch in (mock.patch.object(autostart, "_winreg", lambda: self.registry),
                      mock.patch.object(autostart, "_detached",
                                        lambda words: self.started.append(words) or Ended()),
                      mock.patch.object(autostart, "POLL_SECONDS", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)


class WithTheRunKey(Refusals, RunKeyAccount):
    """Windows: a value of the account's `Run` key."""

    def how(self, role):
        return f'the value "JobOS {role}" of the registry key HKCU\\{stand_ins.RUN}'

    def printed(self, role):
        return f"What it printed is in {paths.dirs().state / f'{role}.log'}."

    def was_started(self, role):
        self.assertIn([self.pythonw, "-P", "-m", "jobos", role, "run"], self.started)

    def test_a_role_that_ended_is_not_said_to_run_without_a_window(self):
        with self.looking(False):
            code, out, err = self.run_command("server", "autostart", "on")
        self.assertNotIn("It runs", out + err)

    def left_installed(self, role):
        self.assertEqual(self.registry.keys[stand_ins.RUN][f"JobOS {role}"],
                         f'"{self.pythonw}" -P -m jobos {role} run')
        self.assertEqual(self.started, [])

    def test_a_recorder_that_an_older_value_started_is_not_ended(self):
        """Its settings were taken when it started. Ended now, it would not come back."""
        self.registry.keys[stand_ins.RUN] = {
            "JobOS client": "C:\\old\\pythonw.exe -m jobos client run"}
        self.recorder_runs()
        self.without_a_terminal("client")
        self.settings("client").write_bytes(b"[1]")
        # Asked all the same, the stand-in says at once that no recorder is left to ask.
        with mock.patch.object(windows, "request_stop", return_value=False) as asked:
            self.kept_from_starting("client")
        asked.assert_not_called()
        self.left_installed("client")


class OnASystemWithoutAWay(Account):
    SYSTEM = "sunos5"

    def test_what_has_no_entry_is_said_as_before_whatever_the_settings_hold(self):
        self.settings("server").write_bytes(b"[1]")
        with self.assertRaises(autostart.Unsupported):
            autostart.on("server")


class WhatKeepsARole(Account):
    def test_the_recorders_sentence_for_a_file_that_cannot_be_opened_is_its_own_too(self):
        """The recorder refuses a settings file that it cannot open in a sentence, as it
        refuses one that holds no JSON."""
        with mock.patch.object(supervisor, "load_config",
                               side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(autostart._refusal("client"), self.the_program_says("client"))

    def test_settings_that_are_taken_keep_no_role(self):
        for role in autostart.ROLES:
            self.assertIsNone(autostart._refusal(role))
            self.settings(role).write_bytes(b"{}")
            self.assertIsNone(autostart._refusal(role))


class Way(stand_ins.Way):
    """The stand-in for a system's way, which also says where a role's words are and that
    its process has ended."""

    def printed(self):
        return "Its words are where the stand-in keeps them."

    def alive(self):
        return False


class Clock:
    """A clock for `on` that moves only when `on` waits."""

    def __init__(self):
        self.now = 1000.0
        self.waits = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class HowLongARoleIsLookedFor(unittest.TestCase):
    """`on` against a stand-in for the system's way, a role that says when it runs, and a
    clock that the test reads."""

    def on(self, runs_after, active=False):
        """Turn the recorder on. Its start is the first look after which it is started, and
        it says that it runs from `runs_after` seconds after that; never, if that is None."""
        self.way, self.clock, self.looks = Way(False, active), Clock(), []
        began = []

        def runs(role):
            self.looks.append(self.clock.now)
            if not began:
                began.append(self.clock.now)
                return active
            return runs_after is not None and self.clock.now - began[0] >= runs_after

        with mock.patch.multiple(autostart, _way=lambda role: self.way, runs=runs,
                                 _refusal=lambda role: None, time=self.clock):
            return autostart.on("client").splitlines()

    def test_it_is_looked_for_twice_a_second_for_five_seconds(self):
        self.assertEqual((autostart.STARTED_SECONDS, autostart.POLL_SECONDS), (5, 0.5))
        with self.assertRaises(autostart.NotRunning) as raised:
            self.on(runs_after=None)
        self.assertEqual(self.clock.waits, [0.5] * 10)
        self.assertEqual(len(self.looks), 12, "once before the start, and eleven times after")
        self.assertEqual(str(raised.exception), "the recorder ended right after its start. "
                                                "Its words are where the stand-in keeps them.")
        self.assertEqual(self.way.installs, [(True, False)])
        self.assertEqual(self.way.told, [], "a role that ended gets no note on one that runs")

    def test_a_role_that_runs_at_once_is_not_waited_for(self):
        said = self.on(runs_after=0)
        self.assertEqual(said[1], "The recorder was started now.")
        self.assertEqual(self.clock.waits, [])

    def test_a_role_that_runs_by_the_last_look_was_started(self):
        said = self.on(runs_after=5)
        self.assertEqual(said[1:], ["The recorder was started now.",
                                    "A note on a role that the entry started."])
        self.assertEqual(self.clock.waits, [0.5] * 10)

    def test_a_role_that_would_run_only_after_that_is_said_to_have_ended(self):
        with self.assertRaises(autostart.NotRunning):
            self.on(runs_after=5.5)
        self.assertEqual(self.clock.now, 1005.0)

    def test_a_role_that_is_started_anew_from_its_entry_is_looked_for_as_well(self):
        """The entry was there, and not as it is installed now, and its role ran."""
        with self.assertRaises(autostart.NotRunning) as raised:
            self.on(runs_after=None, active=True)
        self.assertEqual(self.way.installs, [(True, True)])
        self.assertIs(raised.exception.started, True)

    def test_a_role_that_a_person_started_is_not_looked_for_again(self):
        way = Way(False, False)
        looked = mock.Mock(side_effect=AssertionError("nothing was started"))
        with mock.patch.multiple(autostart, _way=lambda role: way, runs=lambda role: True,
                                 _refusal=lambda role: None, _came_up=looked):
            said = autostart.on("client").splitlines()
        self.assertIn("The recorder runs already, started by hand, and was left alone.", said[1])

    def test_where_it_cannot_be_told_whether_the_role_runs_it_is_not_said_to_have_ended(self):
        way, answers = Way(False, False), [False, PermissionError(13, "Permission denied")]

        def runs(role):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.multiple(autostart, _way=lambda role: way, runs=runs,
                                 _refusal=lambda role: None):
            said = autostart.on("client").splitlines()
        self.assertEqual(said[1], "The recorder was started now.")
        self.assertEqual(answers, [])


class TheNames(unittest.TestCase):
    def test_a_role_that_does_not_run_is_no_refusal_of_the_systems_tool(self):
        """Code that handles `Failed` reads the text as what a tool answered."""
        self.assertFalse(issubclass(autostart.NotRunning, autostart.Failed))
        kept = autostart.NotRunning("The entry is installed.", "The file is refused.", False)
        self.assertEqual((kept.installed, str(kept), kept.started),
                         ("The entry is installed.", "The file is refused.", False))


if __name__ == "__main__":
    unittest.main()
