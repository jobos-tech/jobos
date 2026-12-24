import os
import subprocess
import sys
import tempfile
import unittest

from jobos.client import recorder


class Helper(unittest.TestCase):
    def test_command_runs_the_named_capture_module(self):
        command = recorder.helper("linux", "feed", 30)
        self.assertEqual(command[:4], [sys.executable, "-B", "-m", "jobos.client.recorder.linux"])
        self.assertEqual(command[4:], ["feed", "30"])

    def test_another_interpreter_can_be_named(self):
        self.assertEqual(recorder.helper("macos", python="/opt/py/bin/python3")[0],
                         "/opt/py/bin/python3")

    def test_a_child_started_elsewhere_finds_the_package(self):
        clean = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env = recorder.helper_environment(clean)
        program = "import jobos.client.recorder as r; print(r.__name__)"
        with tempfile.TemporaryDirectory() as elsewhere:
            done = subprocess.run([sys.executable, "-B", "-c", program],
                                  cwd=elsewhere, env=env, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), "jobos.client.recorder", done.stderr)

    def test_the_import_path_is_added_once_and_keeps_what_was_there(self):
        env = recorder.helper_environment({"PYTHONPATH": "/somewhere/else"})
        first = env["PYTHONPATH"]
        self.assertTrue(first.endswith(os.pathsep + "/somewhere/else"))
        self.assertEqual(recorder.helper_environment(env)["PYTHONPATH"], first)


if __name__ == "__main__":
    unittest.main()
