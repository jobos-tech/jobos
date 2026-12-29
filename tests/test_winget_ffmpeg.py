"""An ffmpeg that winget has installed and that no `PATH` leads to, and which part of JobOS finds
it: all of them, and the same one."""

import ast
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import autostart, programs
from jobos.client import run as client_run
from jobos.client.recorder import needs, supervisor
from jobos.server import meetings, passes, text_engines, timeline, transcribe
from tests.account_names import NAMES

EXE = ".exe" if os.name == "nt" else ""
"""What this system wants the name of a program's file to end with."""


class Computer(unittest.TestCase):
    """A Windows computer on which winget has installed ffmpeg and nothing leads to it.

    winget makes no links where the account may not make any, and puts the folder of the package
    on the `PATH` instead. Where the name of the account has a letter outside ASCII, it writes that
    path wrongly, and no terminal and no program finds by it what is installed."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.live_in("home")

    def live_in(self, name):
        """Give the computer to an account called `name`, whose `PATH` has the folder of the
        package as winget has written it, in two letters for each that is not ASCII."""
        local = self.root / name / "AppData" / "Local"
        self.packages = local / "Microsoft" / "WinGet" / "Packages"
        self.links = local / "Microsoft" / "WinGet" / "Links"
        self.package = self.packages / "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"
        written = str(self.package / "ffmpeg-9.1-full_build" / "bin")
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": written.encode("utf-8").decode("latin-1"), "LOCALAPPDATA": str(local)}))

    def installed(self, folder="ffmpeg-9.1-full_build", package=None,
                  names=("ffmpeg.exe", "ffprobe.exe")):
        """The directory of the programs in `folder` of the package, with these in it."""
        directory = (package or self.package) / folder / "bin"
        directory.mkdir(parents=True)
        for name in names:
            (directory / name).write_bytes(b"")
            (directory / name).chmod(0o755)
        return directory


class Find(Computer):

    def test_both_programs_are_found_in_the_home_of_a_person_with_any_name(self):
        for name in NAMES:
            with self.subTest(name):
                self.live_in(name)
                self.assertIsNone(programs.find("ffmpeg", "win32"), "nothing is installed yet")
                there = self.installed()
                if not name.isascii():
                    self.assertFalse(Path(os.environ["PATH"]).exists(), "what winget has written")
                else:
                    os.environ["PATH"] = str(self.root / "elsewhere")
                for program in ("ffmpeg", "ffprobe"):
                    for named in (program, program + ".exe"):
                        self.assertEqual(programs.find(named, "win32"),
                                         str(there / f"{program}.exe"))
                with mock.patch.object(programs, "sys", mock.Mock(platform="win32")):
                    self.assertEqual(programs.find("ffmpeg"), str(there / "ffmpeg.exe"))
                    self.assertEqual(programs.ffprobe_for("ffmpeg"), str(there / "ffprobe.exe"))

    def test_the_newest_folder_that_has_the_program_is_taken(self):
        """An upgrade can leave the folder of the version before it. The numbers of a version
        are compared as numbers, and a folder without the program does not count."""
        os.environ["PATH"] = str(self.root / "elsewhere")
        self.installed("ffmpeg-9.1-full_build")
        self.installed("ffmpeg-9.1.2-full_build")
        newest = self.installed("ffmpeg-10.0-full_build")
        self.installed("ffmpeg-9.2-full_build")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(newest / "ffmpeg.exe"))
        without = self.installed("ffmpeg-10.1-full_build", names=("ffprobe.exe",))
        (without / "ffmpeg.exe").mkdir()                # a directory of that name is no program
        self.assertEqual(programs.find("ffmpeg", "win32"), str(newest / "ffmpeg.exe"))
        self.assertEqual(programs.find("ffprobe", "win32"), str(without / "ffprobe.exe"))
        # The package of another source, whose name has a number of its own.
        self.installed("ffmpeg-9.9-full_build", package=self.packages / "Gyan.FFmpeg_Source.99")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(newest / "ffmpeg.exe"))

    def test_the_path_and_the_links_come_before_the_package(self):
        os.environ["PATH"] = str(self.root / "elsewhere")
        self.installed()
        self.links.mkdir(parents=True)
        link = self.links / "ffmpeg.exe"
        link.write_bytes(b"")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(link))
        (self.root / "elsewhere").mkdir()
        here = self.root / "elsewhere" / ("ffmpeg" + EXE)
        here.write_bytes(b"")
        here.chmod(0o755)
        self.assertTrue(os.path.samefile(programs.find("ffmpeg", "win32"), here))

    def test_nothing_else_is_taken_for_it(self):
        os.environ["PATH"] = str(self.root / "elsewhere")
        self.installed(package=self.packages / "Somebody.Else_Microsoft.Winget.Source_8wekyb3d8")
        self.assertIsNone(programs.find("ffmpeg", "win32"), "the program of another package")
        self.installed()
        for path in (os.path.join("..", "bin", "ffmpeg.exe"),       # from the current directory
                     str(self.root / "missing" / "ffmpeg.exe")):
            self.assertIsNone(programs.find(path, "win32"), "a path is taken as it is")
        self.assertIsNone(programs.find("ffm*", "win32"), "a name is no pattern")
        self.assertIsNone(programs.find("tesseract", "win32"))
        for system in ("linux", "darwin"):
            self.assertIsNone(programs.find("ffmpeg", system), "no other system looks there")


class EveryPart(Computer):
    """The check, the setup, the recorder, the client and the server start one and the same. A
    part that looked for it by itself would ask a person for what is there."""

    def setUp(self):
        super().setUp()
        self.live_in(NAMES[0])
        there = self.installed()
        self.ffmpeg, self.ffprobe = str(there / "ffmpeg.exe"), str(there / "ffprobe.exe")
        # The functions that decide by the system are asked as Windows would have them.
        self.enterContext(mock.patch.object(programs, "sys", mock.Mock(platform="win32")))

    def started(self, module, call):
        """The program that `call` has `module` start."""
        done = subprocess.CompletedProcess([], 1, b"", b"")
        with mock.patch.object(module.subprocess, "run", return_value=done) as run:
            call()
        return run.call_args.args[0][0]

    def test_the_check_and_the_setup_ask_for_nothing(self):
        shown = subprocess.CompletedProcess([], 0, " V..... libx264 \n A..... libopus \n"
                                            " ... ddagrab \n D  gdigrab \n", "")
        settings = {"ffmpeg": "ffmpeg", "capture": "auto"}
        with mock.patch.object(needs.subprocess, "run", return_value=shown) as asked:
            found = needs.check(settings, "win32")
        self.assertEqual((found[0].what, found[0].detail), ("ffmpeg", self.ffmpeg))
        self.assertEqual({call.args[0][0] for call in asked.call_args_list}, {self.ffmpeg})
        self.assertEqual(needs.verdict(settings, found),
                         ("This computer has what the recorder needs.", False))
        self.assertFalse([need.line() for need in found if "winget" in need.line()])

    def test_the_recorder_starts_with_it(self):
        self.assertIsNone(supervisor.cannot_start({"ffmpeg": "ffmpeg", "capture": "auto"}))
        self.assertEqual(self.started(supervisor, lambda: supervisor.track_bytes(
            "a.mkv", programs.ffprobe_for("ffmpeg"))), self.ffprobe)

    def test_the_entries_for_the_login_do_not_ask_for_one(self):
        with mock.patch.object(autostart, "_system", lambda: "win32"), \
                mock.patch.object(autostart, "_ffmpeg", lambda role: "ffmpeg"):
            for role in autostart.ROLES:
                self.assertFalse(autostart._lacks_ffmpeg(role, autostart._RunKey(role), True))

    def test_the_client_measures_with_the_probe_beside_it(self):
        with mock.patch.object(supervisor, "load_config", lambda path: {"ffmpeg": "ffmpeg"}):
            self.assertEqual(client_run._ffprobe(), self.ffprobe)

    def test_the_server_reads_and_cuts_with_it(self):
        self.assertEqual(transcribe.tools({}), (self.ffmpeg, self.ffprobe))
        self.assertEqual(meetings.probe_for({}), self.ffprobe)
        context = passes.Context.__new__(passes.Context)
        context._ffmpeg = "ffmpeg"
        self.assertEqual(context.ffmpeg, self.ffmpeg)
        self.assertEqual(self.started(timeline, lambda: timeline.cut_frame(
            Path("v.mkv"), 0.0, None, "ffmpeg")), self.ffmpeg)
        tesseract = text_engines.Tesseract({})
        with mock.patch.object(text_engines.engines, "run", return_value=(
                subprocess.CompletedProcess([], 0, "", ""))) as run:
            tesseract._run("ffmpeg", tesseract._ffmpeg, "-version")
        self.assertEqual(run.call_args.args[0][0], self.ffmpeg)

    def test_no_part_looks_on_the_path_by_itself(self):
        """`shutil.which` does not know the places of winget. Read in the source, because a look
        that one part makes for itself shows in no other. The agent of launchd is not found by
        this, and need not be: it asks for a directory, on macOS, which has no winget."""
        alone = []
        for path in sorted(Path(jobos.__file__).parent.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "which" and node.args
                        and re.search("ffmpeg|ffprobe", ast.unparse(node.args[0]))):
                    alone.append(f"{path.name}:{node.lineno}")
        self.assertEqual(alone, [])


if __name__ == "__main__":
    unittest.main()
