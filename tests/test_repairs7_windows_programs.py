"""How a program of Windows itself is named when JobOS starts it."""

import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import programs
from jobos.server import transcribe


class AWindowsDirectory(unittest.TestCase):
    """The directory of a Windows in a temporary place, named as Windows names its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Windows"
        self.own = self.root / "System32"
        self.own.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {"SystemRoot": str(self.root)}))


class Named(AWindowsDirectory):
    def test_a_program_is_named_by_its_path_in_the_systems_own_directory(self):
        taskkill = self.own / "taskkill.exe"
        taskkill.write_bytes(b"")
        self.assertEqual(programs.of_windows("taskkill"), str(taskkill))
        self.assertEqual(programs.of_windows("tasklist"), "tasklist", "it is not there")

    def test_a_file_of_that_name_anywhere_else_is_not_named(self):
        """Neither in the current directory nor on the `PATH`, nor in the Windows directory
        beside the one of the system's programs."""
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        for directory in (elsewhere, self.root):
            (directory / "taskkill.exe").write_bytes(b"")
            (directory / "taskkill.exe").chmod(0o755)
        with contextlib.chdir(elsewhere), \
                mock.patch.dict(os.environ, {"PATH": str(elsewhere)}):
            self.assertEqual(programs.of_windows("taskkill"), "taskkill")
            (self.own / "taskkill.exe").write_bytes(b"")
            self.assertEqual(programs.of_windows("taskkill"), str(self.own / "taskkill.exe"))

    def test_the_name_stands_where_the_directory_is_not_known_or_lacks_the_program(self):
        self.assertEqual(programs.of_windows("taskkill"), "taskkill")
        (self.own / "taskkill.exe").mkdir()         # a directory of that name is no program
        self.assertEqual(programs.of_windows("taskkill"), "taskkill")
        (self.own / "taskkill.exe").rmdir()
        (self.own / "taskkill.exe").write_bytes(b"")
        # Not from below the current directory either, where that has a `System32`.
        with mock.patch.dict(os.environ, {"SystemRoot": ""}), contextlib.chdir(self.root):
            self.assertEqual(programs.of_windows("taskkill"), "taskkill")
            del os.environ["SystemRoot"]
            self.assertEqual(programs.of_windows("taskkill"), "taskkill")


class Stops(AWindowsDirectory):
    def test_the_program_that_ends_a_transcripts_processes_is_the_systems_own(self):
        (self.own / "taskkill.exe").write_bytes(b"")
        maker = transcribe.Maker(None, None, self.root)
        maker.child = mock.Mock(pid=4242)
        maker.child.poll.return_value = None
        with mock.patch.object(transcribe, "WINDOWS", True), \
                mock.patch.object(transcribe.subprocess, "run") as ran:
            maker._stop()
        self.assertEqual(ran.call_args.args[0], [
            str(self.own / "taskkill.exe"), "/PID", "4242", "/T", "/F"])


@unittest.skipUnless(sys.platform == "win32", "looks into the directory of a real Windows")
class OnWindows(unittest.TestCase):
    def test_the_path_that_it_gives_is_there(self):
        path = programs.of_windows("taskkill")
        self.assertTrue(os.path.isabs(path), path)
        self.assertTrue(os.path.isfile(path), path)


if __name__ == "__main__":
    unittest.main()
