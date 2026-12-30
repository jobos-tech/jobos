"""`jobos setup` and `jobos client check` on a Windows that has no `winget`, as a new Windows 10 has
none: its App Installer is older than the part that is called so.

The computer is made of answers, as in `tests/test_recorder_needs.py`, and what would run the line
is a stand-in. Where a PowerShell is there, it runs the line with commands of the test's own.
"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, hermes, programs, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import needs
from tests import test_install_scripts as scripts
from tests import test_recorder_needs as computers
from tests import test_setup as first_runs

FFMPEG = "winget install Gyan.FFmpeg --source winget"
SCRIPT = ("Install-PackageProvider -Name NuGet -Force -Scope CurrentUser -ErrorAction Stop; "
          "Install-Module -Name Microsoft.WinGet.Client -Force -Repository PSGallery "
          "-Scope CurrentUser -ErrorAction Stop; Repair-WinGetPackageManager -ErrorAction Stop; "
          + FFMPEG)
LINE = f'powershell -NoProfile -ExecutionPolicy Bypass -Command "{SCRIPT}"'
ABOVE = ("This Windows has no `winget` yet, which comes with App Installer from Microsoft. This "
         "line brings it and then ffmpeg. It needs no administrator and asks nothing. It takes a "
         "few minutes, and for about one of them nothing moves in the window:")
NOW, AGAIN = "Run it now, in this terminal?", "Run it again, in this terminal?"
MISSING = ("missing  ffmpeg: it makes the recordings. Where it lies elsewhere, name its place as "
           "\"ffmpeg\" in the recorder's settings")
FAILED = ("`winget` was not installed, as happens where the PowerShell Gallery cannot be "
          "reached: App Installer in the Microsoft Store brings it too, or install ffmpeg from "
          "elsewhere and name its place as \"ffmpeg\" in the recorder's settings.")
ALL_THERE = "This computer has what the recorder needs."


class Windows(computers.Computer):
    """A new Windows 10. `ran` are the commands that the setup has run in the terminal, `brings` is
    what a run brings, and `ends` is its status."""

    def setUp(self):
        super().setUp()
        self.programs = {"powershell"}
        self.ran, self.brings, self.ends = [], {"winget", "ffmpeg"}, 0
        self.enterContext(mock.patch.object(hermes, "in_terminal", self.run_line))
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "win32"))

    def run_line(self, command):
        """The program is started by its path. What is held here are the words."""
        self.ran.append([Path(command[0]).name, *command[1:]])
        self.programs |= self.brings
        return self.ends

    def step(self, *answers, **more):
        """What the setup's step for the needs prints for a person who gives these answers."""
        self.person, out = first_runs.Person(answers), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertTrue(setup.Setup(self.person, None, system="win32", **more).check())
        self.assertEqual(self.person.answers, [])
        return out.getvalue()


class TheWayThere(Windows):
    def test_enter_brings_winget_and_ffmpeg(self):
        said = self.step(None)
        self.assertEqual(self.ran, [["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                     "-Command", SCRIPT]])
        self.assertEqual(self.person.questions, [NOW])
        self.assertEqual(said, "\n".join((
            MISSING, "1 of 1 missing. The recorder does not start without ffmpeg.",
            ABOVE, "", f"    {LINE}", NOW, "  1  Yes.",
            "  2  I have installed it: check again.", "  3  Go on without it.", ALL_THERE, "")))

    def test_what_stands_on_the_screen_is_what_runs(self):
        self.step(None)
        self.assertEqual(subprocess.list2cmdline(self.ran[0]), LINE)

    def test_the_program_is_the_one_that_the_terminal_finds(self):
        """Windows looks in the directory of the command first, for a program without a path."""
        found = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        with mock.patch.object(needs.programs, "find", lambda name, *more: (
                found if name == "powershell" else None)):
            self.assertEqual(needs.command(LINE, "win32")[0], found)
            self.assertEqual(needs.command(FFMPEG, "win32"), FFMPEG.split())

    def test_the_check_and_a_setup_that_asks_nobody_name_the_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "check"]), 1)
        for said in (out.getvalue(), self.step(yes=True)):
            self.assertTrue(said.endswith(f"\n{ABOVE}\n\n    {LINE}\n"), said)
        self.assertEqual(self.ran, [])

    def test_with_winget_all_is_as_before(self):
        self.programs.add("winget")
        self.assertIn(f"\nThis line installs what is missing:\n\n    {FFMPEG}\n", self.step(None))
        self.assertEqual(self.ran, [FFMPEG.split()])


class WhereItGoesWrong(Windows):
    QUESTION = "\n".join((AGAIN, "  1  Yes.", "  2  I have installed it: check again.",
                          "  3  Go on without it.", ""))

    def test_without_a_way_to_the_gallery_one_sentence_names_what_else_there_is(self):
        self.brings, self.ends = set(), 1
        said = self.step(None, "Yes", None)
        self.assertEqual(said.partition(f"{FAILED}\n")[2],
                         f"{self.QUESTION}{FAILED}\n{self.QUESTION}")
        self.assertEqual(self.person.questions, [NOW, AGAIN, AGAIN])

    def test_whoever_gets_app_installer_from_the_store_goes_on_as_on_every_other_windows(self):
        """Enter runs the line of winget then, which was never run before."""
        def from_the_store():
            self.programs.add("winget")
            self.brings, self.ends = {"ffmpeg"}, 0
            return "check again"

        self.brings, self.ends = set(), 1
        said = self.step(None, from_the_store, None)
        self.assertEqual(self.person.questions, [NOW, AGAIN, NOW])
        self.assertEqual(self.ran[1:], [FFMPEG.split()])
        self.assertTrue(said.endswith(f"{ALL_THERE}\n"))

    def test_where_winget_came_and_ffmpeg_did_not_its_own_line_is_what_enter_runs(self):
        self.brings, self.ends = {"winget"}, 1
        said = self.step(None, None, None)
        self.assertIn("\nThe line did not end well, and what it said last stands above.\n", said)
        self.assertNotIn(FAILED, said)
        self.assertEqual(self.ran[1:], [FFMPEG.split()])
        self.assertEqual(self.person.questions, [NOW, NOW, AGAIN],
                         "and once it has failed Enter goes on")


class WhereNoLineOfWingetHelps(Windows):
    """A command of `winget` is named to nobody who has none."""

    def test_an_ffmpeg_that_the_settings_name_and_that_is_not_there(self):
        self.cfg["ffmpeg"] = r"D:\tools\ffmpeg.exe"
        self.assertEqual(self.check("win32")["ffmpeg"].detail,
                         "install it or name its place as \"ffmpeg\" in the recorder's settings")
        self.programs.add("winget")
        self.assertIn(f"install it ({FFMPEG}, then open", self.check("win32")["ffmpeg"].detail)

    def test_an_ffmpeg_that_only_a_hermes_agent_has(self):
        """`jobos client autostart on` changes nothing then. The check has the line."""
        with mock.patch.object(programs, "of_hermes", lambda name: "/hers/ffmpeg"), \
                mock.patch.object(autostart, "_system", lambda: "win32"):
            said = autostart._lacks_ffmpeg("client", mock.Mock(spec=autostart._RunKey), True)
            self.assertIn("Install the computer's own (`jobos client check` says how), then run "
                          "`jobos client autostart on` again.", said)
            self.assertNotIn("winget", said)
            self.programs.add("winget")
            self.assertIn(FFMPEG, autostart._lacks_ffmpeg(
                "client", mock.Mock(spec=autostart._RunKey), True))


@unittest.skipUnless(scripts.POWERSHELL, "needs PowerShell")
class InPowerShell(unittest.TestCase):
    """The line as a PowerShell runs it, with commands of the test's own in place of Microsoft's.
    Each notes how it was called. One that fails says so as those do, by an error after which a
    PowerShell goes on with the next command."""

    COMMANDS = ("Install-PackageProvider", "Install-Module", "Repair-WinGetPackageManager")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.notes = Path(directory.name) / "called"

    def run_line(self, fails=""):
        """The status of the line, what was called, and what stood on the screen."""
        found = [needs.Need("ffmpeg", False, packages=("Gyan.FFmpeg",))]
        with mock.patch.object(needs.shutil, "which", lambda name, path=None: None), \
                mock.patch.object(programs, "find", lambda name, *more: None):
            script = needs.command(needs.one_line(found, "win32"), "win32")[-1]
        stand_ins = [
            f"function {name} {{ [CmdletBinding()] param([string]$Name, [switch]$Force, "
            "[string]$Scope, [string]$Repository) "
            f"Add-Content -LiteralPath '{self.notes}' '{name}'; "
            + (f"Write-Error '{name} failed'" if name == fails else "") + " }"
            for name in self.COMMANDS]
        stand_ins.append(f"function winget {{ Add-Content -LiteralPath '{self.notes}' "
                         "('winget ' + ($args -join ' ')) }")
        done = subprocess.run(
            [scripts.POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
             "; ".join([*stand_ins, script])], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
            env=dict(os.environ, NO_COLOR="1"))
        return done.returncode, self.notes.read_text(encoding="utf-8").splitlines(), done.stdout

    def test_each_command_runs_after_the_one_before(self):
        status, called, _ = self.run_line()
        self.assertEqual((status, called), (0, [*self.COMMANDS, FFMPEG]))

    def test_the_first_one_that_fails_ends_the_line(self):
        """Every further one would fail for that reason alone, in five red rows of its own."""
        for number, name in enumerate(self.COMMANDS):
            with self.subTest(name):
                self.notes.unlink(missing_ok=True)
                status, called, said = self.run_line(fails=name)
                self.assertEqual((status, called), (1, list(self.COMMANDS[:number + 1])))
                self.assertEqual(said.count("failed"), said.count(f"{name} failed"), said)


if __name__ == "__main__":
    unittest.main()
