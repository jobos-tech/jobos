"""Which ffmpeg counts for a role that starts at login. On Linux it is one on the `PATH` of the
systemd user manager, which need not be that of the shell. On no system is it one that a Hermes
agent has brought for itself, though the shell of the agent finds it.

The three ways of starting a program at login are the stand-ins of `tests/test_autostart.py`, and
the account is that of `tests/test_repairs8_setup_ffmpeg.py`. What is called ffmpeg is an empty
file that may be run, and nothing runs it.
"""

import itertools
import os
import plistlib
import re
import shutil
import unittest
from unittest import mock

from jobos import autostart
from jobos.client import cli as client_cli
from jobos.client.recorder import needs
from tests import test_autostart as stand_ins
from tests import test_repairs8_setup_ffmpeg as accounts
from tests.documents import flat

APT = "Debian and Ubuntu: sudo apt install ffmpeg"
BREW = "with Homebrew: brew install ffmpeg"
WINGET = "winget install Gyan.FFmpeg --source winget, then open a new terminal"
CHECK = "`jobos client check` says how"
"""Where the package manager has to come first: no command of it helps there."""

LATER = ("The recorder starts once that is corrected, at the next login or with `jobos client "
         "autostart on` again.")
INSTALLED = (f"The systemd user unit {stand_ins.CLIENT} is installed: the recorder starts when you "
             "log in.")


class OfHermes:
    """An ffmpeg that a Hermes agent has brought, for an account of each of the three systems."""

    def put(self, directory, name="ffmpeg"):
        """The path of a program put there, as a sentence names it: Windows gives the ending of a
        program that it has found in letters of its own."""
        self.program_in(directory, name)
        return shutil.which(name, path=str(directory))

    def brought(self):
        """That program, with its directory first on the `PATH` of the shell."""
        there = self.home / ".hermes" / "tools" / "ffmpeg-9.0.1-linux-x64" / "bin"
        hers = self.put(there)
        os.environ["PATH"] = os.pathsep.join((str(there), str(self.bin)))
        return hers

    def is_refused(self, role, how):
        """Hold that `on` changes nothing and names what installs the computer's own ffmpeg."""
        hers = self.brought()
        self.assertEqual(self.run_command(role, "autostart", "on"), (
            1, "", f"jobos: Nothing was changed: this terminal finds {hers}, which belongs to a "
                   "Hermes agent and not to this computer. Install the computer's own "
                   f"({how}), then run `jobos {role} autostart on` again.\n"))


class WithSystemd(OfHermes, accounts.Account):
    """Linux. The manager gives what it starts a `PATH` of its own, with one directory."""

    def setUp(self):
        super().setUp()
        self.of_a_login = self.tmp / "of a login"
        self.of_a_login.mkdir()
        # As systemd prints a value with a blank in it.
        self.told = "PATH=$'" + re.sub(r"([\\'])", r"\\\1", str(self.of_a_login)) + "'"
        os.environ["FAKE_PATH"] = self.told
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "linux"))

    def assertKept(self, detail):
        """Hold that `on` writes the unit, starts nothing and says why, and that `jobos client
        check` says the same."""
        self.assertEqual(self.run_command("client", "autostart", "on"), (
            1, f"{INSTALLED}\n",
            f"jobos: the recorder does not start without ffmpeg: {detail}.\n{LATER}\n"))
        kept = self.manager()
        self.assertEqual((kept["enabled"], kept["active"]), ([stand_ins.CLIENT], []))
        self.assertEqual([call for call in self.changes() if "restart" in call], [])
        self.assertEqual(self.run_command("client", "check")[1].splitlines()[0],
                         f"missing  ffmpeg: {detail}")

    def assertStarted(self):
        self.assertEqual(self.run_command("client", "autostart", "on"), (
            0, f"{INSTALLED}\nThe recorder was started now.\n", ""))
        self.assertEqual(self.manager()["active"], [stand_ins.CLIENT])
        self.assertTrue(self.run_command("client", "check")[1].startswith("ok       ffmpeg: "))

    def test_an_ffmpeg_that_the_shell_alone_finds_does_not_start_the_recorder(self):
        here = self.put(self.bin)
        self.assertKept(f"this terminal finds {here}, and a program that starts at login does not. "
                        f"Install the system's ({APT}), or name that path as \"ffmpeg\" in the "
                        "recorder's settings")

    def test_an_ffmpeg_that_a_hermes_agent_has_brought_does_not_either(self):
        """It is not said that its path can be named in the settings: the agent's next version has
        another one."""
        hers = self.brought()
        said = (f"this terminal finds {hers}, which belongs to a Hermes agent and not to this "
                f"computer. Install the computer's own ({APT})")
        self.assertKept(said)
        with self.subTest("nor where the login finds that one too"):
            os.environ["FAKE_PATH"] = f"PATH={os.path.dirname(hers)}"
            self.assertKept(said)
        with self.subTest("the one of the shell behind it is named"):
            here = self.put(self.bin)
            os.environ["FAKE_PATH"] = self.told
            self.assertIn(f"this terminal finds {here}, and a program that starts at login does "
                          "not. ", self.run_command("client", "autostart", "on")[2])

    def test_without_any_ffmpeg_the_line_that_installs_one_is_named(self):
        self.assertKept(f"install it ({APT}) or name its place as \"ffmpeg\" in the recorder's "
                        "settings")

    def test_the_one_of_a_login_is_enough(self):
        self.program_in(self.of_a_login)
        self.assertStarted()

    def test_once_it_is_installed_the_command_that_was_named_starts_the_recorder(self):
        self.assertEqual(self.run_command("client", "autostart", "on")[0], 1)
        self.program_in(self.of_a_login)
        self.assertStarted()

    def test_a_setting_that_names_an_ffmpeg_by_its_path_is_enough(self):
        self.set("client", ffmpeg=str(self.program_in(self.tmp / "elsewhere")))
        self.assertStarted()

    def test_a_setting_that_names_a_program_is_looked_up_by_that_name_for_a_login(self):
        here = self.put(self.bin, "ffmpeg-7")
        self.set("client", ffmpeg="ffmpeg-7")
        self.assertKept(f"this terminal finds {here}, and a program that starts at login does not. "
                        f"Install the system's ({APT}), or name that path as \"ffmpeg\" in the "
                        "recorder's settings")
        self.program_in(self.of_a_login, "ffmpeg-7")
        self.assertStarted()

    def test_a_recorder_that_a_person_started_is_left_alone_and_the_next_login_is_told(self):
        """It runs with the ffmpeg of that terminal, which the login does not find."""
        self.program_in(self.bin)
        self.recorder_runs()
        code, out, err = self.run_command("client", "autostart", "on")
        self.assertEqual((code, out), (1, f"{INSTALLED}\n"))
        self.assertIn("a program that starts at login does not", err)
        self.assertEqual(self.manager()["active"], [])

    def test_the_server_is_started_without_one(self):
        """It looks for ffmpeg whenever it needs it, and does the rest of its work without."""
        self.assertIn("The server was started now.", autostart.on("server"))
        self.assertEqual(self.manager()["active"], [stand_ins.SERVER])

    def test_a_manager_that_names_no_path_leaves_the_recorder_to_find_out(self):
        for told in ("", "PATH=$'\\x", "XPATH=/nowhere"):
            with self.subTest(told):
                os.environ["FAKE_PATH"] = told
                self.assertIsNone(autostart.login_path())
        self.assertIn("The recorder was started now.", autostart.on("client"))

    def test_without_a_manager_the_check_looks_where_the_shell_looks(self):
        os.environ["FAKE_NO_MANAGER"] = "yes"
        here = self.put(self.bin)
        for tools in (self.tools, set()):
            with self.subTest(tools=tools):
                self.tools = tools
                self.assertIsNone(autostart.login_path())
                self.assertEqual(self.run_command("client", "check")[1].splitlines()[0],
                                 f"ok       ffmpeg: {here}")


class OfHermesOnAMac(OfHermes, accounts.WithLaunchd):
    def test_no_agent_is_installed_with_the_directory_of_hermes_in_its_path(self):
        for role, (homebrew, how) in itertools.product(autostart.ROLES,
                                                       ((True, BREW), (False, CHECK))):
            with self.subTest(role=role, homebrew=homebrew), \
                    mock.patch.object(needs, "_has_manager", return_value=homebrew):
                self.is_refused(role, how)
                self.assertFalse(self.file(role).exists())
        self.assertEqual(self.changes(), [])

    def test_the_ffmpeg_of_the_mac_is_named_and_not_the_one_before_it(self):
        self.brought()
        self.program_in(self.bin)
        for role in autostart.ROLES:
            autostart.on(role)
            self.assertEqual(self.path_of(role), f"{self.bin}:{accounts.SYSTEMS_OWN}")

    def test_a_directory_of_hermes_that_an_agent_names_already_is_not_kept(self):
        """An earlier JobOS has written it, and the recorder does not take that ffmpeg any more."""
        self.program_in(self.brew)
        self.on_from_a_terminal("client")
        hers = os.path.dirname(self.brought())
        agent = plistlib.loads(self.file("client").read_bytes())
        agent["EnvironmentVariables"]["PATH"] = f"{hers}:{accounts.SYSTEMS_OWN}"
        self.file("client").write_bytes(plistlib.dumps(agent))
        os.environ["PATH"] = str(self.bin)
        self.refused("client")
        self.assertEqual(self.path_of("client"), f"{hers}:{accounts.SYSTEMS_OWN}")


class OfHermesOnWindows(OfHermes, accounts.WithTheRunKey):
    def test_no_value_is_written_and_nothing_is_started(self):
        for role, (winget, how) in itertools.product(autostart.ROLES,
                                                     ((True, WINGET), (False, CHECK))):
            with self.subTest(role=role, winget=winget), \
                    mock.patch.object(needs, "_has_manager", return_value=winget):
                self.is_refused(role, how)
        self.assertEqual((self.registry.keys, self.started), ({}, []))


class ByTheCheck(OfHermes, accounts.Account):
    def test_an_ffmpeg_of_hermes_is_missing_on_the_two_other_systems_too(self):
        """The line that is named last installs the computer's own. This Windows has winget."""
        self.enterContext(mock.patch.object(needs, "_refused_by_homebrew", lambda: ""))
        self.enterContext(mock.patch.object(needs, "_has_manager",
                                            lambda system: system == "win32"))
        hers = self.brought()
        for system, line in (("darwin", "brew install ffmpeg"),
                             ("win32", "winget install Gyan.FFmpeg --source winget")):
            with self.subTest(system):
                found = needs.check({"ffmpeg": "ffmpeg"}, system)
                self.assertEqual(found[0].line(), (
                    f"missing  ffmpeg: this terminal finds {hers}, which belongs to a Hermes agent "
                    "and not to this computer. Install the computer's own"))
                self.assertIn(line, needs.one_line(found, system))


class TheDocuments(unittest.TestCase):
    def test_they_say_where_the_command_and_the_entry_look(self):
        self.assertIn(
            "On Linux it looks for programs where a recorder finds them that starts at login, and "
            "your terminal can find more. An ffmpeg that a Hermes agent has brought for itself "
            "counts on no system: it is on the `PATH` of the agent's shell alone, and its path "
            "changes with its version. Where your terminal finds an ffmpeg that does not count, "
            "the line names it and says why.", flat("docs/install.md"))
        self.assertIn(
            "The recorder finds ffmpeg on the `PATH` that `systemctl --user show-environment` "
            "prints, and not on that of your terminal. Where there is none and the settings name "
            "none by its path, `jobos client autostart on` installs the entry, starts nothing and "
            "says what to install.", flat("docs/setup.md"))


if __name__ == "__main__":
    unittest.main()
