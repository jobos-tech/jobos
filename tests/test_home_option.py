"""`jobos --home DIR ...`: one run with all its files under a directory of its own."""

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

from jobos import cli


class HomeOption(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The option changes this process's environment, as it is meant to in a run of its
        # own. Here the environment is put back after each test.
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("JOBOS_HOME", None)

    def shown(self, *words):
        """The directories `jobos WORDS paths --json` prints."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([*words, "paths", "--json"])
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())

    def test_the_runs_files_are_under_the_named_directory(self):
        home = self.tmp / "second copy"
        shown = self.shown("--home", str(home))
        self.assertEqual(shown, {"config": str(home / "config"), "data": str(home / "data"),
                                 "state": str(home / "state")})

    def test_the_option_outranks_the_variable(self):
        os.environ["JOBOS_HOME"] = str(self.tmp / "from the variable")
        self.assertEqual(self.shown()["data"], str(self.tmp / "from the variable" / "data"),
                         "without the option the variable decides, as before")
        self.assertEqual(self.shown("--home", str(self.tmp / "named"))["data"],
                         str(self.tmp / "named" / "data"))

    def test_the_programs_this_run_starts_inherit_the_directory(self):
        self.shown("--home", str(self.tmp / "named"))
        self.assertEqual(os.environ["JOBOS_HOME"], str(self.tmp / "named"))

    def test_a_relative_directory_is_made_absolute_at_once(self):
        """A program started later from another directory must still find the same files."""
        with contextlib.chdir(self.tmp):
            self.shown("--home", "relative")
            wanted = str(Path("relative").absolute())
        self.assertTrue(os.path.isabs(wanted))
        self.assertEqual(os.environ["JOBOS_HOME"], wanted)

    def test_the_option_comes_before_the_command_when_run_as_a_module(self):
        home = self.tmp / "as a module"
        done = subprocess.run([sys.executable, "-m", "jobos", "--home", str(home), "paths",
                               "--json"], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads(done.stdout)["state"], str(home / "state"))


if __name__ == "__main__":
    unittest.main()
