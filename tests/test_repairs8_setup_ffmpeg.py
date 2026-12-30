"""`jobos ROLE autostart on` in a shell that finds no ffmpeg: beside an entry that names a
directory with one, beside none, and beside a setting that names one.

The three ways of starting a program at login are the stand-ins of `tests/test_autostart.py`.
What is called ffmpeg here is an empty file that may be run, and nothing runs it.
"""

import os
import plistlib
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, paths, programs
from jobos.client.recorder import macos, windows
from tests import test_autostart as stand_ins

SYSTEMS_OWN = "/usr/bin:/bin:/usr/sbin:/sbin"
NOUN = {"server": "server", "client": "recorder"}


def none_here(role):
    """What `on` says where the shell finds no ffmpeg and nothing else names one."""
    return (f"This shell finds no ffmpeg, which the {NOUN[role]} needs, so nothing was changed: "
            f"run `jobos {role} autostart on` in a terminal in which `ffmpeg -version` answers.")


class Account(stand_ins.Fixture):
    """An account whose shell finds no ffmpeg, unless a test puts one on its `PATH`."""

    def setUp(self):
        super().setUp()
        for there in self.bin.glob("ffmpeg*"):
            there.unlink()

    def program_in(self, directory, name="ffmpeg"):
        """Put a program of that name into `directory`. Returns its path."""
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (f"{name}.exe" if os.name == "nt" else name)
        path.write_text("", encoding="utf-8")
        path.chmod(0o755)
        return path

    def set(self, role, **settings):
        """Write the settings file of `role`."""
        name = "server.json" if role == "server" else "recorder.json"
        files.write_json(paths.prepare(paths.dirs()).config / name, settings)

    def refused(self, role):
        """`on` where it is to change nothing: the command's one line, and its status."""
        with self.assertRaises(autostart.Unsupported) as raised:
            autostart.on(role)
        self.assertEqual(str(raised.exception), none_here(role))
        code, out, err = self.run_command(role, "autostart", "on")
        self.assertEqual((code, out, err), (1, "", f"jobos: {none_here(role)}\n"))


class WithLaunchd(Account):
    """macOS: the agent's file holds the `PATH` that its program gets."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        applications = self.home / "Applications"
        program = applications / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        self.enterContext(mock.patch.object(macos, "app_dirs", lambda: (applications,)))
        self.enterContext(mock.patch.object(autostart, "POLL_SECONDS", 0.01))
        self.brew = self.tmp / "brew" / "bin"

    def file(self, role):
        return self.home / "Library" / "LaunchAgents" / f"{stand_ins.AGENT}.{role}.plist"

    def path_of(self, role):
        """The `PATH` that the agent's file holds."""
        return plistlib.loads(self.file(role).read_bytes())["EnvironmentVariables"]["PATH"]

    def on_from_a_terminal(self, role):
        """`on` in a shell whose `PATH` has the directory of the package manager."""
        with mock.patch.dict(os.environ, {"PATH": f"{self.brew}{os.pathsep}{self.bin}"}):
            return autostart.on(role)

    def test_the_directory_that_the_agent_names_is_kept_while_an_ffmpeg_is_in_it(self):
        self.program_in(self.brew)
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.on_from_a_terminal(role)
                self.assertEqual(self.path_of(role), f"{self.brew}:{SYSTEMS_OWN}")
                self.python = f"/opt/a newer python/for the {role}/bin/python3"
                self.assertIn(f"The {NOUN[role]} was started now.", autostart.on(role))
                self.assertEqual(self.path_of(role), f"{self.brew}:{SYSTEMS_OWN}")
                self.assertIn(self.python, plistlib.loads(self.file(role).read_bytes())[
                    "ProgramArguments"])

    def test_an_agent_that_is_as_it_should_be_and_runs_is_left_alone(self):
        self.program_in(self.brew)
        self.on_from_a_terminal("client")
        self.recorder_runs()
        before = self.changes()
        self.assertIn("Nothing was changed.", autostart.on("client"))
        self.assertEqual(self.changes(), before, "the recorder that records was ended")

    def test_the_shells_own_ffmpeg_comes_before_the_one_that_the_agent_names(self):
        self.program_in(self.brew)
        self.on_from_a_terminal("server")
        self.program_in(self.bin)
        autostart.on("server")
        self.assertEqual(self.path_of("server"), f"{self.bin}:{SYSTEMS_OWN}")

    def test_where_neither_has_one_that_of_homebrew_is_taken_and_its_directory_is_named(self):
        """As in the terminal in which Homebrew was installed, which does not have that directory on
        its `PATH`."""
        self.enterContext(mock.patch.object(programs, "HOMEBREW", (str(self.brew),)))
        self.refused("client")
        self.program_in(self.brew)
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.assertIn(f"The {NOUN[role]} was started now.", autostart.on(role))
                self.assertEqual(self.path_of(role), f"{self.brew}:{SYSTEMS_OWN}")

    @unittest.skipIf(os.name == "nt", "Python looks there first on Windows, for every program")
    def test_one_in_the_directory_in_which_the_command_is_run_hides_none(self):
        """Somebody has downloaded one and is where it lies. An empty place on a `PATH` is that
        directory, and without an entry there is no second place to look in."""
        self.program_in(self.brew)
        self.program_in(self.tmp / "downloads")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp / "downloads")
        with mock.patch.object(programs, "HOMEBREW", (str(self.brew),)):
            for path in (str(self.tmp / "nothing"), ""):
                with self.subTest(path=path), mock.patch.dict(os.environ, {"PATH": path}):
                    self.assertEqual(autostart._way("client").ffmpeg(), str(self.brew))

    def test_that_of_homebrew_comes_after_the_one_that_the_agent_names(self):
        """Whoever has ffmpeg from elsewhere keeps it, also where `on` is run over SSH."""
        ports = self.tmp / "ports" / "bin"
        self.program_in(ports)
        with mock.patch.dict(os.environ, {"PATH": str(ports)}):
            autostart.on("client")
        self.program_in(self.brew)
        with mock.patch.object(programs, "HOMEBREW", (str(self.brew),)):
            autostart.on("client")
            self.assertEqual(self.path_of("client"), f"{ports}:{SYSTEMS_OWN}")
            (ports / f"ffmpeg{'.exe' if os.name == 'nt' else ''}").unlink()
            autostart.on("client")
        self.assertEqual(self.path_of("client"), f"{self.brew}:{SYSTEMS_OWN}")

    def test_an_agent_whose_ffmpeg_is_gone_is_left_as_it_is(self):
        ffmpeg = self.program_in(self.brew)
        for role in autostart.ROLES:
            self.on_from_a_terminal(role)
        ffmpeg.unlink()
        self.python = "/opt/another/bin/python3"
        for role in autostart.ROLES:
            with self.subTest(role=role):
                before, called = self.file(role).read_bytes(), self.changes()
                self.refused(role)
                self.assertEqual((self.file(role).read_bytes(), self.changes()),
                                 (before, called))

    def test_without_an_agent_none_is_installed(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.refused(role)
                self.assertFalse(self.file(role).exists())
        self.assertEqual(self.changes(), [])

    def test_an_agent_that_names_no_directory_of_its_own_has_none_to_keep(self):
        """The directories of the system are in every agent, and an ffmpeg in one of them is
        no reason to name that directory twice. A file that is no agent's names none either."""
        self.file("server").parent.mkdir(parents=True)
        for content in (plistlib.dumps({"EnvironmentVariables": {"PATH": SYSTEMS_OWN}}),
                        plistlib.dumps({"Label": "an agent without a PATH"}),
                        plistlib.dumps(["no agent"]), b"no property list", b""):
            with self.subTest(content):
                self.file("server").write_bytes(content)
                self.refused("server")
                self.assertEqual(self.file("server").read_bytes(), content)

    def test_a_setting_that_names_an_ffmpeg_by_its_path_is_enough(self):
        named = str(self.program_in(self.tmp / "elsewhere"))
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.set(role, ffmpeg=named)
                self.assertIn(f"The {NOUN[role]} was started now.", autostart.on(role))
                self.assertEqual(self.path_of(role), SYSTEMS_OWN)

    def test_a_setting_that_names_a_path_where_nothing_is_is_not_enough(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.set(role, ffmpeg=str(self.tmp / "nowhere" / "ffmpeg"))
                self.refused(role)
                self.assertFalse(self.file(role).exists())
        # The ffmpeg that this shell finds says nothing of the one in the settings. The role
        # refuses such a setting in a sentence of its own once it is started.
        self.program_in(self.bin)
        autostart.on("client")
        self.assertEqual(self.path_of("client"), f"{self.bin}:{SYSTEMS_OWN}")

    def test_a_setting_that_names_a_program_is_looked_up_by_that_name(self):
        self.program_in(self.brew, "ffmpeg-7")
        self.program_in(self.bin)
        self.set("client", ffmpeg="ffmpeg-7")
        self.on_from_a_terminal("client")
        self.assertEqual(self.path_of("client"), f"{self.brew}:{SYSTEMS_OWN}")
        self.python = "/opt/another/bin/python3"
        autostart.on("client")
        self.assertEqual(self.path_of("client"), f"{self.brew}:{SYSTEMS_OWN}",
                         "the agent that is installed names it")

    def test_a_program_in_the_settings_that_is_not_found_is_left_to_the_role(self):
        """Its start refuses the setting in a sentence of its own. That this shell finds no
        ffmpeg would not be true."""
        self.program_in(self.bin)
        self.set("client", ffmpeg="ffmpeg-7")
        self.assertIn("The recorder was started now.", autostart.on("client"))
        self.assertEqual(self.path_of("client"), f"{self.bin}:{SYSTEMS_OWN}")

    def test_settings_that_name_no_program_are_those_of_a_role_without_the_setting(self):
        for value in (None, "", 7, ["ffmpeg"]):
            with self.subTest(value):
                self.set("client", ffmpeg=value)
                self.refused("client")

    def test_a_recorder_that_a_person_started_does_not_spare_the_agent_its_ffmpeg(self):
        """Nothing is started then, and the agent's file is written for the next login."""
        self.recorder_runs()
        self.refused("client")
        self.assertFalse(self.file("client").exists())


class WithSystemd(Account):
    """Linux: a user unit has the `PATH` of the account's service manager, and nothing of the
    shell that ran `on`."""

    def test_the_unit_is_the_same_whatever_the_shell_finds(self):
        for role in autostart.ROLES:
            unit = self.home / ".config" / "systemd" / "user" / f"jobos-{role}.service"
            for beside in ("no unit", "a unit", "a setting"):
                with self.subTest(role=role, beside=beside):
                    if beside == "a setting":
                        self.set(role, ffmpeg=str(self.program_in(self.tmp / "elsewhere")))
                    self.assertIn(f"The {NOUN[role]} was started now.", autostart.on(role))
                    text = unit.read_text(encoding="utf-8")
                    self.assertIn("ExecStart=/usr/bin/env /opt/py/bin/python3 -P -m jobos "
                                  f"{role} run\n", text)
                    self.assertNotIn("PATH", text)


class WithTheRunKey(Account):
    """Windows: the value names no directory. A role that starts at a login has the account's
    `PATH`, and one that `on` starts has the shell's."""

    SYSTEM = "win32"
    TOOLS = ()

    def setUp(self):
        super().setUp()
        self.registry, self.started = stand_ins.Registry(), []
        scripts = self.tmp / "Program Files" / "Python"
        for name in ("python.exe", "pythonw.exe"):
            files.write_atomic(scripts / name, "a stand-in for the program")
        self.python, self.pythonw = str(scripts / "python.exe"), str(scripts / "pythonw.exe")
        for name, value in (("_winreg", lambda: self.registry), ("_detached", self.started.append),
                            ("POLL_SECONDS", 0.01)):
            self.enterContext(mock.patch.object(autostart, name, value))

    def value(self, role):
        return self.registry.keys.get(stand_ins.RUN, {}).get(f"JobOS {role}")

    def test_a_role_that_the_value_started_is_not_ended_for_one_without_ffmpeg(self):
        old = "C:\\old\\pythonw.exe -m jobos client run"
        self.registry.keys[stand_ins.RUN] = {"JobOS client": old}
        self.recorder_runs()
        self.without_a_terminal("client")
        with mock.patch.object(windows, "request_stop", return_value=False) as asked:
            self.refused("client")
        asked.assert_not_called()
        self.assertEqual((self.value("client"), self.started), (old, []))

    def test_without_a_value_none_is_installed(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.refused(role)
        self.assertEqual((self.registry.keys, self.started), ({}, []))

    def test_a_setting_that_names_an_ffmpeg_by_its_path_is_enough(self):
        named = str(self.program_in(self.tmp / "elsewhere"))
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.set(role, ffmpeg=named)
                autostart.on(role)
                self.assertEqual(self.started.pop(),
                                 [self.pythonw, "-P", "-m", "jobos", role, "run"])

    def test_a_setting_that_names_a_path_where_nothing_is_is_left_to_the_role(self):
        self.set("client", ffmpeg=str(self.tmp / "nowhere" / "ffmpeg.exe"))
        self.refused("client")
        self.program_in(self.bin)
        autostart.on("client")
        self.assertEqual(len(self.started), 1, "this shell finds an ffmpeg")

    def test_an_ffmpeg_that_winget_has_linked_is_found_as_the_role_finds_it(self):
        files.write_atomic(Path(os.environ["LOCALAPPDATA"], "Microsoft", "WinGet", "Links",
                                "ffmpeg.exe"), "")
        autostart.on("client")
        self.assertEqual(len(self.started), 1)
        self.set("server", ffmpeg=str(self.tmp / "nowhere" / "ffmpeg.exe"))
        autostart.on("server")
        self.assertEqual(len(self.started), 2, "the wrong setting is left to the role")

    def test_what_is_not_started_now_takes_nothing_from_this_shell(self):
        with self.subTest("a role that a person started"):
            self.recorder_runs()
            self.assertIn("started by hand, and was left alone", autostart.on("client"))
            self.assertIsNotNone(self.value("client"))
        with self.subTest("a role whose settings are refused"):
            self.set("server", listen=8760)
            with self.assertRaises(autostart.NotRunning) as kept:
                autostart.on("server")
            self.assertIs(kept.exception.started, False)
            self.assertIsNotNone(self.value("server"))
        self.assertEqual(self.started, [])


if __name__ == "__main__":
    unittest.main()
