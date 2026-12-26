"""The programs of Windows itself that JobOS starts, as its source has them.

Windows looks for a program that is named without a path beside the program that starts it and
in the current directory before it looks among its own. A file of that name which lay there
would be started in its place, so such a program is named by `programs.of_windows`. No test
that runs one shows the difference on another system, so the commands are read in the source.
"""

import ast
import unittest
from pathlib import Path

import jobos

OF_WINDOWS = {"cmd", "icacls", "netsh", "reg", "rundll32", "sc", "schtasks", "taskkill",
              "tasklist", "whoami", "wmic"}
"""Programs that come with Windows and that a program could have a use for."""


def bare(source):
    """`(program, line)` for each command in `source` that names one of `OF_WINDOWS` without a
    path. A command is written as a list or a tuple that begins with its program."""
    for node in ast.walk(ast.parse(source)):
        first = node.elts[0] if isinstance(node, (ast.List, ast.Tuple)) and node.elts else None
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            program = first.value.lower().removesuffix(".exe")
            if program in OF_WINDOWS:
                yield program, first.lineno


class Commands(unittest.TestCase):
    def test_no_module_names_a_program_of_windows_without_its_path(self):
        package = Path(jobos.__file__).parent
        found = [f"{path.relative_to(package)}:{line} {program}"
                 for path in sorted(package.rglob("*.py"))
                 for program, line in bare(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_such_a_name_is_found_however_the_command_is_written(self):
        for source in ('subprocess.run(["taskkill", "/PID", number])',
                       'TASKLIST = ("tasklist",)',
                       'subprocess.run(["TaskList.exe", *options], **quiet())'):
            with self.subTest(source):
                self.assertEqual(len(list(bare(source))), 1)
        for source in ('subprocess.run([programs.of_windows("tasklist"), "/NH"])',
                       'subprocess.run(["loginctl", "tasklist"])', 'words = ()',
                       'pair = (1, "taskkill")'):
            with self.subTest(source):
                self.assertEqual(list(bare(source)), [])


if __name__ == "__main__":
    unittest.main()
