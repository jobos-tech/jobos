"""Finding the programs that JobOS starts, on a computer made of two temporary directories."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import programs

EXE = ".exe" if os.name == "nt" else ""
"""What this system wants the name of a program's file to end with."""


class Find(unittest.TestCase):
    """A `PATH` of one directory, and the directory where winget would put its links."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "bin"
        self.links = self.root / "Local" / "Microsoft" / "WinGet" / "Links"
        for made in (self.bin, self.links):
            made.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.bin), "LOCALAPPDATA": str(self.root / "Local")}))

    def program(self, directory, name):
        path = directory / name
        path.write_bytes(b"")
        path.chmod(0o755)
        return path

    def assertFound(self, found, program):
        self.assertTrue(found and os.path.samefile(found, program), found)

    def test_a_name_is_looked_up_on_the_path(self):
        here = self.program(self.bin, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg"), here)

    def test_a_path_is_taken_as_it_is_or_not_at_all(self):
        elsewhere = self.program(self.root, "ffmpeg" + EXE)
        self.assertFound(programs.find(str(elsewhere)), elsewhere)
        self.assertIsNone(programs.find(str(self.root / "missing" / "ffmpeg.exe")))
        # A path is not looked for among the links, as a whole or by its last part: the
        # settings named one file.
        self.program(self.links, "ffmpeg.exe")
        (self.links / "tools").mkdir()
        self.program(self.links / "tools", "ffmpeg.exe")
        for path in (str(self.root / "missing" / "ffmpeg.exe"),
                     os.path.join("tools", "ffmpeg.exe")):
            self.assertIsNone(programs.find(path, "win32"), path)

    def test_on_windows_a_name_is_also_looked_for_where_winget_links_it(self):
        link = self.program(self.links, "ffmpeg.exe")
        for name in ("ffmpeg", "ffmpeg.exe"):
            self.assertEqual(programs.find(name, "win32"), str(link))
        self.assertIsNone(programs.find("ffprobe", "win32"), "only what is linked there")
        with mock.patch.object(programs, "sys", mock.Mock(platform="win32")):
            self.assertEqual(programs.find("ffmpeg"), str(link), "this system is the default")

    def test_the_path_comes_before_the_links(self):
        self.program(self.links, "ffmpeg.exe")
        here = self.program(self.bin, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg", "win32"), here)

    def test_what_is_nowhere_is_not_found(self):
        self.assertIsNone(programs.find("ffmpeg"))
        self.assertIsNone(programs.find("ffmpeg", "win32"))
        # A directory of that name is no program, and neither is a link that leads nowhere.
        (self.links / "ffmpeg.exe").mkdir()
        self.assertIsNone(programs.find("ffmpeg", "win32"))
        with mock.patch.dict(os.environ):
            del os.environ["LOCALAPPDATA"]
            self.assertIsNone(programs.find("ffmpeg", "win32"))

    def test_no_other_system_looks_among_the_links(self):
        for name in ("ffmpeg", "ffmpeg.exe"):
            self.program(self.links, name)
        for system in ("linux", "darwin"):
            self.assertIsNone(programs.find("ffmpeg", system))
        with mock.patch.object(programs, "sys", mock.Mock(platform="linux")):
            self.assertIsNone(programs.find("ffmpeg"), "this system is the default")


class Probe(unittest.TestCase):
    """Which `ffprobe` goes with an `ffmpeg`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = directory.name

    def test_the_probe_beside_the_encoder_is_preferred(self):
        with mock.patch.object(programs, "find", lambda name: None):
            self.assertEqual(programs.ffprobe_for("ffmpeg"), "ffprobe")   # neither is found
            for suffix in ("", ".exe"):
                ffmpeg = os.path.join(self.tmp, "ffmpeg" + suffix)
                self.assertEqual(programs.ffprobe_for(ffmpeg), "ffprobe")    # none beside it
                beside = os.path.join(self.tmp, "ffprobe" + suffix)
                Path(beside).touch()
                self.assertEqual(programs.ffprobe_for(ffmpeg), beside)
                os.remove(beside)

    def test_a_name_is_looked_up_before_the_probe_is_looked_for_beside_it(self):
        """The probe is the one beside the ffmpeg that was found, and else the one that is
        found by its own name."""
        links = os.path.join(self.tmp, "links")
        os.mkdir(links)
        found = {"ffmpeg": os.path.join(links, "ffmpeg.exe"), "ffprobe": "/elsewhere/ffprobe"}
        with mock.patch.object(programs, "find", found.get):
            self.assertEqual(programs.ffprobe_for("ffmpeg"), "/elsewhere/ffprobe")
            Path(links, "ffprobe.exe").touch()
            self.assertEqual(programs.ffprobe_for("ffmpeg"), os.path.join(links, "ffprobe.exe"))


if __name__ == "__main__":
    unittest.main()


class Quiet(unittest.TestCase):
    """What a start of a program is given so that no console window opens for it."""

    def test_on_windows_a_program_is_started_without_a_window(self):
        self.assertEqual(programs.quiet("win32"), {"creationflags": 0x08000000})

    def test_no_other_system_is_given_anything(self):
        for platform in ("linux", "darwin"):
            self.assertEqual(programs.quiet(platform), {})

    def test_this_system_is_meant_unless_another_is_named(self):
        self.assertEqual(programs.quiet(), programs.quiet(sys.platform))

    def test_a_program_starts_with_what_this_system_is_given(self):
        done = subprocess.run([sys.executable, "-c", ""], **programs.quiet())
        self.assertEqual(done.returncode, 0)
