"""What stands in the place of `jobos.exe` where Windows runs only programs that it trusts."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from jobos import app_control, autostart
from tests.test_about import receipt
from tests.test_autostart import Registry

ON, EVALUATION, OFF = 1, 2, 0

SAID = ["two words", "caf\u00e9", "\u65e5\u672c", "5%", "it's", "--job=acme"]
"""Words that each of the shells hands on as they were typed."""


class Policy(Registry):
    """The registry's stand-in, with the state of Smart App Control in it: None where this Windows
    has none."""

    def __init__(self, state):
        super().__init__()
        self.state = state

    @contextlib.contextmanager
    def OpenKey(self, root, path, reserved=0, access=Registry.KEY_READ):
        if root != self.HKEY_LOCAL_MACHINE:
            with super().OpenKey(root, path, reserved, access) as key:
                yield key
            return
        if self.refuses:
            raise PermissionError(13, "Access is denied")
        if path != r"SYSTEM\CurrentControlSet\Control\CI\Policy":
            raise self.missing()
        yield "policy", access

    def QueryValueEx(self, key, name):
        if key[0] != "policy":
            return super().QueryValueEx(key, name)
        if name != "VerifiedAndReputablePolicyState" or self.state is None:
            raise self.missing()
        return self.state, self.REG_DWORD


class Case(unittest.TestCase):
    """An account on whose Windows uv has installed JobOS, in the directories that are usual. It has
    Smart App Control in the state `registry.state`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.system, self.registry = "win32", Policy(ON)
        for change in (mock.patch.object(autostart, "_system", lambda: self.system),
                       mock.patch.object(autostart, "_winreg", lambda: self.registry)):
            self.enterContext(change)
        self.live_in("account")

    def live_in(self, name, tools=None):
        """The account has this name, and uv keeps its tools in `tools` or where it is usual."""
        self.home = self.tmp / name
        roaming = self.home / "AppData" / "Roaming"
        self.bin = self.home / ".local" / "bin"
        self.tool = (tools or roaming / "uv" / "tools") / "jobos"
        for directory in (self.bin, self.tool / "Scripts"):
            directory.mkdir(parents=True)
        command = (self.bin / "jobos.exe").as_posix()
        (self.tool / "uv-receipt.toml").write_text(receipt(
            entrypoints=f'{{ name = "jobos", install-path = "{command}", from = "jobos" }}'),
            encoding="utf-8")
        self.uv_installs()
        account = {"APPDATA": str(roaming), "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
                   "USERPROFILE": str(self.home)}
        for change in (mock.patch.dict(os.environ, account),
                       mock.patch.object(sys, "prefix", str(self.tool))):
            self.enterContext(change)

    def uv_installs(self):
        (self.bin / "jobos.exe").write_bytes(b"what uv has written")

    def there(self):
        return sorted(one.name for one in self.bin.iterdir())


class State(Case):
    def test_it_is_on_or_in_evaluation_or_nothing_that_matters(self):
        for self.registry.state, state in ((1, ON), (2, EVALUATION), (0, 0), (None, 0), (3, 0)):
            self.assertEqual(app_control.state(), state)

    def test_a_registry_that_does_not_answer_counts_as_a_windows_without_it(self):
        self.registry.refuses = True
        self.assertEqual(app_control.state(), 0)

    def test_no_other_system_is_asked(self):
        with mock.patch.object(autostart, "_winreg", side_effect=ImportError):
            for self.system in ("linux", "darwin"):
                self.assertEqual(app_control.state(), 0)


class Written(Case):
    def test_a_program_that_uv_has_written_anew_is_told_from_the_one_before(self):
        before = app_control.written()
        self.assertEqual(app_control.written(), before)
        os.utime(self.bin / "jobos.exe", (1_700_000_000, 1_700_000_000))
        self.assertEqual(app_control.written(), 1_700_000_000 * 10 ** 9)
        self.assertNotEqual(app_control.written(), before)

    def test_there_is_none_behind_an_exchange_and_without_a_receipt_of_uvs(self):
        app_control.renewed()
        self.assertIsNone(app_control.written())
        self.uv_installs()
        (self.tool / "uv-receipt.toml").unlink()
        self.assertIsNone(app_control.written())


class Renewed(Case):
    def test_two_files_that_call_the_tools_python_stand_in_the_place_of_the_program(self):
        app_control.renewed()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd"])
        python = os.path.join("uv", "tools", "jobos", "Scripts", "python.exe")
        self.assertEqual((self.bin / "jobos.cmd").read_bytes().decode("ascii"),
                         f'@goto #_# 2>nul || "%APPDATA%{os.sep}{python}" -P -m jobos %*\r\n')
        self.assertEqual((self.bin / "jobos").read_bytes(),
                         b'#!/bin/sh\nexec "$APPDATA"/uv/tools/jobos/Scripts/python.exe '
                         b'-P -m jobos "$@"\n')

    def test_in_the_evaluation_the_program_runs_once_and_stays(self):
        """Windows refuses nothing then, and keeps to what it decides about a program that runs."""
        self.registry.state = EVALUATION
        for end in (None, OSError(5, "no"), subprocess.TimeoutExpired("jobos.exe", 60)):
            with mock.patch.object(app_control.subprocess, "run", side_effect=[end]) as run:
                app_control.renewed()
            self.assertEqual([call.args[0] for call in run.mock_calls],
                             [[str(self.bin / "jobos.exe"), "--version"]])
            self.assertEqual(self.there(), ["jobos.exe"])

    def test_what_uv_writes_beside_them_later_goes_again(self):
        app_control.renewed()
        self.uv_installs()
        app_control.renewed()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd"])

    def test_where_it_is_off_or_not_there_nothing_is_done(self):
        with mock.patch.object(app_control.subprocess, "run", side_effect=AssertionError):
            for self.registry.state in (OFF, None):
                app_control.renewed()
                self.assertEqual(self.there(), ["jobos.exe"])

    def test_a_jobos_that_is_no_tool_of_uvs_changes_nothing(self):
        (self.tool / "uv-receipt.toml").unlink()
        app_control.renewed()
        self.assertEqual(self.there(), ["jobos.exe"])

    def test_files_that_cannot_be_written_leave_the_program_where_it_is(self):
        with mock.patch.object(app_control.files, "write_atomic", side_effect=OSError(28, "full")):
            self.assertRaises(OSError, app_control.renewed)
        self.assertEqual(self.there(), ["jobos.exe"])


class AWeekOld(Case):
    """What uv is told of the age of the packages that it takes for JobOS. By uv 0.8 and 0.14: an
    upgrade holds to the limit in the receipt until it is given another one, and no limit takes a
    package back that is there already, unless all are chosen anew."""

    BEFORE, OTHERS = "2026-12-20T00:00:07Z", "2026-11-30T00:00:00Z"
    """Limits in a receipt: one that JobOS has given, and one that a person has."""

    def limit(self):
        """The one that is given now: midnight seven days back, and seven seconds."""
        return f"{datetime.now(timezone.utc) - timedelta(days=7):%Y-%m-%d}T00:00:07Z"

    def held(self, limit):
        """uv's receipt has this limit; None for none."""
        text = receipt() + (f'\n[tool.options]\nexclude-newer = "{limit}"\n' if limit else "")
        (self.tool / "uv-receipt.toml").write_text(text, encoding="utf-8")

    def told(self, state, held):
        self.registry.state = state
        self.held(held)
        return app_control.of_age(), app_control.of_age_beside_jobos()

    def test_where_windows_judges_programs_nothing_younger_is_taken(self):
        for state in (ON, EVALUATION):
            with self.subTest(state):
                limit = ["--exclude-newer", self.limit()]
                self.assertEqual(self.told(state, self.BEFORE), (limit, limit))

    def test_what_was_chosen_without_that_limit_is_chosen_anew(self):
        """Also behind the limit of a person, behind the one that lifts that of JobOS, and behind
        one that JobOS gave while the clock of the computer was ahead."""
        ahead = f"{datetime.now(timezone.utc) + timedelta(days=3):%Y-%m-%d}T00:00:07Z"
        for held in (None, self.OTHERS, app_control.NO_LIMIT, ahead):
            with self.subTest(held):
                limit = ["--exclude-newer", self.limit()]
                self.assertEqual(self.told(ON, held), (limit, [*limit, "--reinstall"]))

    def test_where_it_is_off_the_limit_of_jobos_is_lifted_and_no_other(self):
        for state in (OFF, None):
            for held in (self.BEFORE, None, self.OTHERS, app_control.NO_LIMIT):
                lifts = ["--exclude-newer", app_control.NO_LIMIT] if held == self.BEFORE else []
                with self.subTest(state=state, held=held):
                    self.assertEqual(self.told(state, held), ([], lifts))

    def test_a_receipt_that_cannot_be_read_names_no_limit(self):
        for text in ("no receipt", "[tool]\noptions = 7\n",
                     "[tool.options]\nexclude-newer = false\n"):
            with self.subTest(text):
                (self.tool / "uv-receipt.toml").write_text(text, encoding="utf-8")
                self.registry.state = ON
                self.assertEqual(app_control.of_age_beside_jobos()[2:], ["--reinstall"])
                self.registry.state = OFF
                self.assertEqual(app_control.of_age_beside_jobos(), [])
        (self.tool / "uv-receipt.toml").unlink()
        self.assertEqual(app_control.of_age_beside_jobos(), [])


class Place(Case):
    """cmd reads its files in the code page of the console, which knows few letters."""

    def texts(self):
        app_control.renewed()
        return [(self.bin / name).read_bytes().decode("ascii") for name in ("jobos.cmd", "jobos")]

    def test_a_person_with_any_name_has_no_letter_of_it_in_the_files(self):
        expected = self.texts()
        for name in ("Zo\u00eb", "\u65e5\u672c", "R&D 100%"):
            with self.subTest(name):
                self.live_in(name)
                self.assertEqual(self.texts(), expected)

    def test_a_tool_elsewhere_in_the_home_is_named_from_the_home(self):
        self.live_in("Jos\u00e9", tools=self.tmp / "Jos\u00e9" / "my tools")
        batch, script = self.texts()
        python = os.path.join("my tools", "jobos", "Scripts", "python.exe")
        self.assertIn(f'"%USERPROFILE%{os.sep}{python}" -P', batch)
        self.assertIn("exec \"$USERPROFILE\"'/my tools/jobos/Scripts/python.exe' -P", script)

    def test_a_directory_whose_name_begins_as_that_of_a_variable_is_another_one(self):
        self.live_in("user", tools=self.tmp / "user2" / "tools")
        self.assertNotIn("USERPROFILE", "".join(self.texts()))

    def test_a_tool_outside_of_the_home_is_named_by_its_whole_path(self):
        self.live_in("user", tools=self.tmp / "100% tools")
        python = str(self.tool / "Scripts" / "python.exe")
        batch, script = self.texts()
        self.assertIn('|| "' + python.replace("%", "%%") + '" -P', batch)
        self.assertIn(f"exec '{Path(python).as_posix()}' -P", script)

    def test_a_tool_whose_path_cmd_may_not_read_keeps_its_program(self):
        self.live_in("user", tools=self.tmp / "\u00e9")
        app_control.renewed()
        self.assertEqual(self.there(), ["jobos.exe"])


class Standing(Case):
    def test_the_files_that_uv_does_not_remove_are_named_as_long_as_they_are_there(self):
        self.assertEqual(app_control.standing(), [])
        app_control.renewed()
        self.registry.state = OFF       # as where the person has switched it off since
        self.assertEqual(app_control.standing(), [self.bin / "jobos.cmd", self.bin / "jobos"])
        (self.bin / "jobos").unlink()
        self.assertEqual(app_control.standing(), [self.bin / "jobos.cmd"])

    def test_on_another_system_the_command_is_uvs(self):
        (self.bin / "jobos").touch()
        for self.system in ("linux", "darwin"):
            self.assertEqual(app_control.standing(), [])


class Typed(Case):
    """The files as a shell runs them. A package of the test's own stands for JobOS. It writes the
    words that it gets into a file and ends with the status that it is told."""

    def setUp(self):
        super().setUp()
        self.live_in("Zo\u00eb Doe")
        self.got = self.tmp / "got.json"
        package = self.tmp / "packages" / "jobos"
        package.mkdir(parents=True)
        (package / "__main__.py").write_text(
            "import json, os, pathlib, sys\n"
            "pathlib.Path(os.environ['GOT']).write_text(json.dumps(sys.argv[1:]))\n"
            "print('answered')\nsys.exit(int(os.environ['STATUS']))\n", encoding="utf-8")
        app_control.renewed()
        self.env = {**os.environ, "PYTHONPATH": str(package.parent), "GOT": str(self.got)}

    def typed(self, command, status):
        """What the package gets by this command: a list, or the line itself for cmd. From a list
        Python makes a line with a backslash before each quotation mark in a word, and cmd does not
        know it there."""
        self.got.unlink(missing_ok=True)
        done = subprocess.run(command, env={**self.env, "STATUS": str(status)}, cwd=self.tmp,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr),
                         (status, b"answered", b""))
        return json.loads(self.got.read_text())

    @unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "Windows has no sh of its own")
    def test_sh_hands_on_every_word_and_the_status(self):
        python = self.tool / "Scripts" / "python.exe"
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        python.chmod(0o755)
        words = [*SAID, "a&b", "%PATH%", 'one "q" two', ""]
        for status in (0, 7):
            got = self.typed(["sh", str(self.bin / "jobos"), *words], status)
            self.assertEqual(got, words)

    @unittest.skipUnless(os.name == "nt", "only Windows has cmd")
    def test_cmd_and_powershell_hand_on_every_word_and_the_status(self):
        venv.create(self.tool, with_pip=False, symlinks=False)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        quoted = ", ".join("'" + word.replace("'", "''") + "'" for word in SAID)
        for status in (0, 7):
            with self.subTest(status):
                line = "jobos " + " ".join(f'"{word}"' for word in SAID)
                self.assertEqual(self.typed(f'cmd /d /s /c "{line}"', status), SAID)
                self.assertEqual(self.typed([
                    "powershell", "-NoProfile", "-Command",
                    f"$words = {quoted}; jobos @words; exit $LASTEXITCODE"], status), SAID)


if __name__ == "__main__":
    unittest.main()
