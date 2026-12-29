"""A stand-in that starts at once is to JobOS what a program is that was started."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import forked

SOURCE = '''
import json
import os
import sys
import time

does, words = sys.argv[1], sys.argv[2:]
if does == "tell":
    print(json.dumps([words, sys.stdin.read(), os.environ.get("NAMED"), os.environ.get("OTHER"),
                      os.getcwd(), __name__]))
    print("a complaint", file=sys.stderr)
    sys.exit(7)
if does == "session":
    print(os.getpid() == os.getsid(0))
if does == "how":
    print("unittest" in sys.modules, *words)
if does == "message":
    sys.exit("It broke.")
if does == "exception":
    raise OSError("There is no such thing.")
if does == "wait":
    print("ready", flush=True)
    time.sleep(20)
'''


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.source = self.tmp / "stand_in.py"
        self.source.write_text(SOURCE, encoding="utf-8")
        self.program = [sys.executable, "-I", "-S", str(self.source)]

    def alike(self, name, quick, do):
        """What `do` returns, which is the same with `quick` in the place of `subprocess`'s own."""
        started = do()
        with mock.patch.object(subprocess, name, quick):
            self.assertEqual(do(), started)
        return started


@unittest.skipUnless(hasattr(os, "fork"), "this system has no fork, so every program is started")
class Forked(Case):
    def setUp(self):
        super().setUp()
        self.popen = forked.popen("stand_in.py")

    def test_it_has_the_words_the_input_and_the_surroundings_that_it_is_given(self):
        def do():
            done = subprocess.run([*self.program, "tell", "a word"], input="typed", cwd=self.tmp,
                                  env={"NAMED": "here"}, capture_output=True, text=True,
                                  timeout=60)
            return done.returncode, json.loads(done.stdout), done.stderr
        with mock.patch.dict(os.environ, OTHER="not here"):
            self.assertEqual(self.alike("Popen", self.popen, do), (
                7, [["a word"], "typed", "here", None, str(self.tmp), "__main__"],
                "a complaint\n"))

    def test_it_has_a_session_of_its_own_where_it_is_given_one(self):
        def do():
            return subprocess.run([*self.program, "session"], start_new_session=True,
                                  capture_output=True, text=True, timeout=60).stdout
        self.assertEqual(self.alike("Popen", self.popen, do), "True\n")

    def test_a_message_and_an_exception_end_it_with_status_1(self):
        def do():
            done = subprocess.run([*self.program, does], capture_output=True, text=True,
                                  timeout=60)
            return done.returncode, done.stderr.splitlines()[-1]
        for does, last in (("message", "It broke."),
                           ("exception", "OSError: There is no such thing.")):
            with self.subTest(does):
                self.assertEqual(self.alike("Popen", self.popen, do), (1, last))

    def test_a_signal_ends_it(self):
        # Tests that a shell runs in the background ignore Ctrl+C, and so would the program.
        self.addCleanup(signal.signal, signal.SIGINT,
                        signal.signal(signal.SIGINT, signal.default_int_handler))

        def do():
            with subprocess.Popen([*self.program, "wait"], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as program:
                program.stdout.readline()
                program.send_signal(number)
            return program.returncode
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            with self.subTest(number):
                self.assertEqual(self.alike("Popen", self.popen, do), -number)

    def test_what_a_test_has_put_somewhere_is_not_there_for_the_program(self):
        def do():
            return subprocess.run([*self.program, "tell"], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=60).returncode
        with mock.patch.object(json, "dumps", side_effect=ValueError):
            self.assertEqual(self.alike("Popen", self.popen, do), 7)

    def test_a_script_that_only_starts_it_is_forked_too_and_another_program_is_started(self):
        script, other = self.tmp / "named", self.tmp / "other.py"
        words = " ".join(f"'{word}'" for word in [*self.program, "how"])
        script.write_text(f'#!/bin/sh\nexec {words} "$@"\n', encoding="utf-8")
        script.chmod(0o755)
        other.write_text(SOURCE, encoding="utf-8")
        with mock.patch.object(subprocess, "Popen", self.popen):
            for words, said in (([*self.program, "how", "now"], "True now\n"),
                                ([str(script), "now"], "True now\n"),
                                ([sys.executable, str(other), "how", "now"], "False now\n")):
                with self.subTest(words[0], said=said):
                    self.assertEqual(subprocess.run(words, capture_output=True, text=True,
                                                    timeout=60).stdout, said)


class WithinTheTest(Case):
    HOW = {"stdin": subprocess.DEVNULL, "capture_output": True, "encoding": "utf-8",
           "errors": "replace", "timeout": 60}

    def test_it_says_the_same_and_ends_as_a_started_one(self):
        def do():
            done = subprocess.run([*self.program, does, "a word"], **self.HOW)
            return done.returncode, done.stdout, done.stderr.splitlines()[-1]
        with mock.patch.dict(os.environ, NAMED="here"):
            for does, status in (("tell", 7), ("message", 1), ("exception", 1)):
                with self.subTest(does):
                    done = self.alike("run", forked.run("stand_in.py"), do)
                    self.assertEqual(done[0], status)

    def test_what_a_test_has_put_somewhere_is_there_again_afterward(self):
        run = forked.run("stand_in.py")
        with mock.patch.object(json, "dumps", side_effect=ValueError) as put:
            self.assertEqual(run([*self.program, "tell"], **self.HOW).returncode, 7)
            self.assertIs(json.dumps, put)
        self.assertEqual(run([*self.program, "how"], **self.HOW).stdout, "True\n")
