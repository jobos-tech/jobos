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

LATER = ("The {noun} starts once the file is corrected, at the next login or with `jobos "
         "{role} autostart on` again.")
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

    def the_program_says(self, role):
        """The one line with which `jobos ROLE run` refuses its settings, without the
        `jobos: ` in front. A program that went on to start would fail the test."""
        went_on = AssertionError(f"`jobos {role} run` took the settings and went on to start")
        with mock.patch.object(run, "Store", side_effect=went_on), \
                mock.patch.object(supervisor, "Ring", side_effect=went_on):
            code, out, err = self.run_command(role, "run")
        self.assertEqual((code, out), (1, ""), err)
        [line] = err.splitlines()
        self.assertTrue(line.startswith("jobos: "), line)
        return line.removeprefix("jobos: ")

    def kept_from_starting(self, role):
        """`on` for a role whose settings are refused: what it raises."""
        with self.assertRaises(autostart.NotRunning) as raised:
            autostart.on(role)
        return raised.exception


class Refusals:
    """The tests of `on` beside a settings file that the role's program refuses. A class for
    each system gives them its way of starting at login: `how` names the entry, and
    `left_installed` holds that the entry is in place and that nothing was started."""

    def installed(self, role):
        """The sentence that says that the entry of `role` is installed."""
        how = self.how(role)
        return f"{how[0].upper()}{how[1:]} is installed: the {NOUN[role]} starts when you log in."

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

    def test_a_file_that_cannot_be_opened_is_left_to_the_servers_start(self):
        """The server has no sentence for a settings file that it cannot open: it fails on
        the system's error. So nothing is said of the file here, and the server is started."""
        self.settings("server").mkdir()
        self.assertIn("The server was started now.", autostart.on("server").splitlines())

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

    def left_installed(self, role):
        label = f"{stand_ins.AGENT}.{role}"
        self.assertTrue((self.home / "Library" / "LaunchAgents" / f"{label}.plist").is_file())
        self.assertEqual(self.changes(), [], "launchd was told to load the agent")


class WithTheRunKey(Refusals, Account):
    """Windows: a value of the account's `Run` key."""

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
                      mock.patch.object(autostart, "_detached", self.started.append),
                      mock.patch.object(autostart, "POLL_SECONDS", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)

    def how(self, role):
        return f'the value "JobOS {role}" of the registry key HKCU\\{stand_ins.RUN}'

    def left_installed(self, role):
        self.assertEqual(self.registry.keys[stand_ins.RUN][f"JobOS {role}"],
                         f'"{self.pythonw}" -m jobos {role} run')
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


class TheNames(unittest.TestCase):
    def test_a_role_that_does_not_run_is_no_refusal_of_the_systems_tool(self):
        """Code that handles `Failed` reads the text as what a tool answered."""
        self.assertFalse(issubclass(autostart.NotRunning, autostart.Failed))
        kept = autostart.NotRunning("The entry is installed.", "The file is refused.")
        self.assertEqual((kept.installed, str(kept)),
                         ("The entry is installed.", "The file is refused."))


if __name__ == "__main__":
    unittest.main()
