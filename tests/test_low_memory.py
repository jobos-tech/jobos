"""What the server's passes do on a Linux computer whose memory runs short."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import words
from jobos.server import memory, text_pass, transcribe

LINUX = sys.platform.startswith("linux")


class EndsFirst(unittest.TestCase):
    """The number by which Linux chooses what it ends, in a file of the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.own = Path(tmp.name) / "oom_score_adj"
        patch = mock.patch.object(memory, "OWN", self.own)
        patch.start()
        self.addCleanup(patch.stop)

    def of(self, before: str) -> str:
        self.own.write_text(before)
        memory.end_first()
        return self.own.read_text()

    def test_a_process_with_a_lower_number_gets_that_of_the_first(self):
        for before in ("200\n", "0\n", "-500\n", "799\n"):
            with self.subTest(before=before):
                self.assertEqual(self.of(before), "800")

    def test_a_higher_number_stays(self):
        for before in ("801\n", "1000\n"):
            with self.subTest(before=before):
                self.assertEqual(self.of(before), before)

    def test_a_process_goes_on_where_the_system_does_not_take_it(self):
        self.assertFalse(self.own.exists())
        memory.end_first()
        self.assertFalse(self.own.exists(), "no other system has such a file, and gets none")
        self.assertEqual(self.of("not a number"), "not a number")
        self.own.write_text("200\n")
        with mock.patch.object(Path, "write_text", side_effect=PermissionError("not permitted")):
            memory.end_first()

    @unittest.skipUnless(LINUX, "only Linux ends a process by such a number")
    def test_linux_takes_it_and_gives_it_to_what_the_process_starts(self):
        mine = int(Path("/proc/self/oom_score_adj").read_text())
        look = "import pathlib; print(pathlib.Path('/proc/self/oom_score_adj').read_text())"
        done = subprocess.run(
            [sys.executable, "-B", "-c", "import subprocess, sys\n"
             "from jobos.server import memory\nmemory.end_first()\n"
             f"subprocess.run([sys.executable, '-c', {look!r}])"],
            cwd=Path(memory.__file__).parents[2], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stderr, int(done.stdout)), ("", max(mine, memory.ENDED_FIRST)))


class WhoEndsFirst(unittest.TestCase):
    """Every process that loads a recognizer asks for it, before it loads anything."""

    def setUp(self):
        self.done: list[str] = []
        patch = mock.patch.object(memory, "end_first", lambda: self.done.append("ends first"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_two_processes_of_the_server(self):
        for module in (text_pass, transcribe):
            with self.subTest(module=module.__name__), \
                    mock.patch.object(module.os, "setpriority", create=True), \
                    mock.patch.object(module.os, "PRIO_PROCESS", 0, create=True), \
                    mock.patch.object(transcribe, "_end_with_server"), \
                    mock.patch.object(module, "main", lambda: self.done.append("works") or 7):
                self.done.clear()
                self.assertEqual(module._as_child(), 7)
                self.assertEqual(self.done, ["ends first", "works"])

    def test_the_process_in_which_a_recognizer_is_tried(self):
        answers = io.StringIO()
        with mock.patch.object(os, "fdopen", return_value=answers), \
                mock.patch.object(os, "dup"), mock.patch.object(os, "dup2"), \
                mock.patch.object(sys, "stdin", io.StringIO("{}")), \
                mock.patch.object(words, "_try_calls",
                                  lambda *_: self.done.append("tries") or None):
            self.assertEqual(words._child("calls"), 0)
        self.assertEqual(self.done, ["ends first", "tries"])
        self.assertEqual(json.loads(answers.getvalue()), {"failed": None})


if __name__ == "__main__":
    unittest.main()
