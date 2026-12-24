import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import jobos
from jobos import cli


class CommandLine(unittest.TestCase):
    def test_version_is_printed(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli.main(["--version"])
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"jobos {jobos.__version__}")

    def test_no_command_prints_help_and_fails(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([])
        self.assertEqual(code, 2)
        self.assertIn("usage: jobos", out.getvalue())

    def test_paths_follow_jobos_home(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": os.path.abspath("somewhere")}), \
                contextlib.redirect_stdout(out):
            code = cli.main(["paths", "--json"])
        self.assertEqual(code, 0)
        shown = json.loads(out.getvalue())
        self.assertEqual(sorted(shown), ["config", "data", "state"])
        self.assertEqual(shown["data"], os.path.join(os.path.abspath("somewhere"), "data"))

    def test_module_runs_as_a_program(self):
        done = subprocess.run(
            [sys.executable, "-m", "jobos", "--version"], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout.strip(), f"jobos {jobos.__version__}")


if __name__ == "__main__":
    unittest.main()
