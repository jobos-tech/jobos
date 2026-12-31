"""The programs that the server starts, as its source has them.

A server that was started at login has no console window. On Windows a console program that
such a process starts opens a window of its own on the screen, for as long as it runs,
unless the start asks for none (`programs.quiet`). No test that runs a program shows the
difference on another system, so the starts are read in the source.
"""

import ast
import unittest
from pathlib import Path

import jobos.server

STARTS = {"run", "Popen", "call", "check_call", "check_output"}
"""The functions of `subprocess` that start a program."""

OWN = {("transcribe.py", "Popen"), ("text_pass.py", "Popen"), ("live.py", "Popen"),
       ("variables_cli.py", "Popen")}
"""Starts that set their flags themselves: the child that makes a transcript, whose flags
`tests.test_server_transcribe` holds, the one that reads the pictures of a recording, whose flags
`tests.test_text_child` holds, and the one that hears a call, whose flags `tests.test_live` holds.
And the program that a person starts with `jobos server env run`, which has the console of the
command."""


def sources():
    return sorted(Path(jobos.server.__file__).parent.rglob("*.py"))


def starts(tree):
    """`(function, node)` for every start of a program in a module."""
    for node in ast.walk(tree):
        called = node.func if isinstance(node, ast.Call) else None
        if (isinstance(called, ast.Attribute) and called.attr in STARTS
                and isinstance(called.value, ast.Name) and called.value.id == "subprocess"):
            yield called.attr, node


def quiet(node):
    """Whether a start is given `**programs.quiet()`."""
    for keyword in node.keywords:
        value = keyword.value
        if (keyword.arg is None and isinstance(value, ast.Call) and not value.args
                and isinstance(value.func, ast.Attribute) and value.func.attr == "quiet"
                and isinstance(value.func.value, ast.Name)
                and value.func.value.id == "programs"):
            return True
    return False


class Starts(unittest.TestCase):

    def test_no_program_that_the_server_starts_opens_a_window(self):
        found, loud = 0, []
        for path in sources():
            for name, node in starts(ast.parse(path.read_text(encoding="utf-8"))):
                found += 1
                if (path.name, name) not in OWN and not quiet(node):
                    loud.append(f"{path.name}:{node.lineno} subprocess.{name}")
        self.assertEqual(loud, [])
        self.assertTrue(found)

    def test_a_start_is_written_so_that_it_is_found_here(self):
        """A function taken out of `subprocess` by its bare name would be started unseen."""
        bare = []
        for path in sources():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                    bare.append(path.name)
        self.assertEqual(bare, [])
