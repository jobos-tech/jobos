"""A command that begins while a window has uv replace JobOS, on Windows: it does nothing, and says
so before it has loaded what would keep it in uv's way."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths, programs, update_window

ROOT = Path(__file__).resolve().parents[1]

SAID = ("jobos: JobOS is being updated in the window that has opened, so this command has done "
        "nothing: run it again once that window asks for Enter.\n")

IN_USE, DENIED = 32, 5
"""What Windows answers where a program has the file open, and where a right is missing."""


def refusal(number):
    error = PermissionError(13, "The file cannot be removed")
    error.winerror = number
    return error


class Meets(unittest.TestCase):
    """`jobos paths --json`, as a person types it. `mark` is the file that the window holds."""

    @classmethod
    def setUpClass(cls):
        cli.build_parser()      # what it loads is this system's, whichever one a test names

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.mark = update_window.mark(paths.dirs())

    def types(self, refused=None, system="win32"):
        """Its status and its two outputs, on this system. With `refused` the mark cannot be
        removed, and Windows gives this number for it."""
        out, err = io.StringIO(), io.StringIO()
        unlink = mock.Mock(side_effect=refusal(refused)) if refused else os.unlink
        with mock.patch.object(sys, "platform", system), \
                mock.patch.object(sys, "argv", ["jobos", "paths", "--json"]), \
                mock.patch.object(update_window, "os", mock.Mock(unlink=unlink)), \
                mock.patch.object(programs, "close_files"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main()
        return code, out.getvalue(), err.getvalue()

    def assertGoesOn(self, answer):
        code, out, err = answer
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["state"], str(self.mark.parent))

    def test_while_the_window_holds_its_mark_it_does_nothing_and_says_so(self):
        with mock.patch.object(cli, "build_parser") as parser:
            self.assertEqual(self.types(refused=IN_USE), (1, "", SAID))
        parser.assert_not_called()

    def test_a_mark_that_nobody_holds_was_left_over_and_is_gone_then(self):
        """From a window that was closed, or from a computer that was switched off."""
        self.mark.parent.mkdir(parents=True)
        self.mark.write_text("4713", encoding="utf-8")
        self.assertGoesOn(self.types())
        self.assertFalse(self.mark.exists())

    def test_without_a_window_it_goes_on(self):
        self.assertGoesOn(self.types())

    def test_a_mark_that_cannot_be_removed_for_another_reason_holds_nobody_back(self):
        """A recorder that does not start at login records nothing until the next one."""
        self.assertGoesOn(self.types(refused=DENIED))

    def test_no_other_system_has_such_a_window(self):
        for system in ("linux", "darwin"):
            with self.subTest(system), mock.patch.object(paths, "dirs") as dirs, \
                    mock.patch.object(cli, "_run", return_value=0):
                self.assertEqual(self.types(refused=IN_USE, system=system), (0, "", ""))
                dirs.assert_not_called()

    def test_what_calls_the_command_from_within_jobos_has_looked_already(self):
        with mock.patch.object(update_window, "at_work", return_value=True), \
                mock.patch.object(sys, "platform", "win32"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["paths"]), 0)

    def test_it_is_over_before_the_commands_are_loaded(self):
        """They take ten times as long as the look and all that comes before it, and for as long
        as the command runs uv can replace neither it nor its Python."""
        code = ("import sys\n"
                "from unittest import mock\n"
                "from jobos import cli, update_window\n"
                "sys.platform = 'win32'\n"
                "with mock.patch.object(update_window, 'at_work', return_value=True):\n"
                "    status = cli.main()\n"
                "print(status, *sorted(name for name in sys.modules if name[:6] == 'jobos.'))\n")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                              text=True, timeout=120)
        self.assertEqual((done.stdout.split(), done.stderr.replace("\r", "")), (
            ["1", "jobos.about", "jobos.cli", "jobos.paths", "jobos.programs", "jobos.rows",
             "jobos.update_window"], SAID))

    @unittest.skipUnless(sys.platform == "win32", "only Windows keeps a file that is open")
    def test_a_file_that_a_program_has_open_tells_it(self):
        def typed():
            done = subprocess.run([sys.executable, "-m", "jobos", "paths", "--json"], cwd=ROOT,
                                  capture_output=True, text=True, timeout=120)
            return done.returncode, done.stdout, done.stderr.replace("\r", "")

        self.mark.parent.mkdir(parents=True)
        with open(self.mark, "w", encoding="utf-8"):
            self.assertEqual(typed(), (1, "", SAID))
        self.assertGoesOn(typed())
        self.assertFalse(self.mark.exists())


if __name__ == "__main__":
    unittest.main()
