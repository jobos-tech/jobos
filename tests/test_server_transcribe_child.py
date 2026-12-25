"""The process that the server starts for one transcript: how it learns that the server is
gone, which on Windows it has to do without reading its standard input."""

import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import transcribe

ROOT = Path(__file__).resolve().parent.parent

HANDLE = 632
"""What the stand-in for `msvcrt.get_osfhandle` gives for the standard input."""

OPEN = (0, 0)
"""What `PeekNamedPipe` answers for a pipe whose other end is open and that holds nothing."""


def ended():
    """What Python raises on Windows for a pipe whose other end is closed (error 109)."""
    return BrokenPipeError(32, "The pipe has been ended", None, 109)


def closing():
    """The second error of Windows that Python raises as a broken pipe (error 232)."""
    return BrokenPipeError(32, "The pipe is being closed", None, 232)


def no_pipe():
    """What Windows answers for a console, for NUL and for a file (error 1)."""
    return OSError(22, "Incorrect function", None, 1)


def no_input():
    """What Windows answers in a process that has no standard input (error 6)."""
    return OSError(9, "The handle is invalid", None, 6)


class Watching(unittest.TestCase):
    """How the child watches for the end of the server, seen from any system. Stand-ins
    take the place of the two calls that only Windows has, of the read, of the wait between
    two questions and of the end of the process, and each notes that it was called."""

    def watch(self, answers=(), handle=HANDLE, windows=True, reads=(b"",)):
        """Run the watching to its end and return what it called, in order.

        `answers` are what `PeekNamedPipe` gives, one for each time it is asked, and
        `reads` what `os.read` gives: a value, or an error that is raised. `handle` is what
        `msvcrt.get_osfhandle` gives, or the error it raises. A call that the test did not
        foresee fails the test, so a watching that never ends cannot hold up the suite.
        """
        events = []

        def given(name, left, *arguments):
            events.append((name, *arguments))
            if not left:
                raise AssertionError(f"{name} was called more often than foreseen")
            answer = left.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        answers, handles, reads = list(answers), [handle], list(reads)
        winapi, msvcrt = types.ModuleType("_winapi"), types.ModuleType("msvcrt")
        winapi.PeekNamedPipe = lambda *asked: given("ask", answers, *asked)
        msvcrt.get_osfhandle = lambda *asked: given("handle", handles, *asked)
        with mock.patch.dict(sys.modules, {"_winapi": winapi, "msvcrt": msvcrt}), \
                mock.patch.object(transcribe, "WINDOWS", windows), \
                mock.patch.object(transcribe.os, "read",
                                  side_effect=lambda *asked: given("read", reads, *asked)), \
                mock.patch.object(transcribe.time, "sleep",
                                  side_effect=lambda *asked: events.append(("wait", *asked))), \
                mock.patch.object(transcribe.engines, "stop_children",
                                  side_effect=lambda: events.append(("stop",))), \
                mock.patch.object(transcribe.os, "killpg", create=True), \
                mock.patch.object(transcribe.os, "_exit",
                                  side_effect=lambda *asked: events.append(("exit", *asked))):
            transcribe._end_with_server()
        return events

    def test_on_windows_the_pipe_is_asked_about_and_never_read(self):
        """A read that waits on the standard input would hold up the import of a
        recognizer, so the child asks for nothing but how much the pipe holds."""
        events = self.watch([OPEN, OPEN, ended()])
        self.assertEqual([event for event in events if event[0] == "read"], [])
        self.assertEqual(events[0], ("handle", 0), "the handle of the standard input")
        self.assertEqual([event for event in events if event[0] == "ask"],
                         [("ask", HANDLE, 0)] * 3, "of that handle, and no byte of it")

    def test_it_asks_again_after_a_second_and_not_at_once(self):
        events = self.watch([OPEN, OPEN, OPEN, ended()])
        self.assertEqual(events[:7], [("handle", 0), ("ask", HANDLE, 0), ("wait", 1),
                                      ("ask", HANDLE, 0), ("wait", 1), ("ask", HANDLE, 0),
                                      ("wait", 1)])
        self.assertEqual(transcribe.WATCH_SECONDS, 1)

    def test_the_process_ends_when_the_other_end_of_the_pipe_is_gone(self):
        """It ends as it ends on every system: first the programs it waits for, then
        itself, with a status that says that no transcript was made."""
        for name, error in ((ended.__doc__, ended()), (closing.__doc__, closing())):
            with self.subTest(name):
                self.assertEqual(self.watch([OPEN, error])[-3:],
                                 [("ask", HANDLE, 0), ("stop",), ("exit", 1)])
        # The server can be gone before the child has asked for the first time.
        self.assertEqual(self.watch([ended()]),
                         [("handle", 0), ("ask", HANDLE, 0), ("stop",), ("exit", 1)])

    def test_nothing_is_watched_or_ended_where_the_standard_input_is_no_pipe(self):
        """A person who starts the module in a console has no server to end with. The
        question is then refused at once, and the process goes on to its transcript."""
        for name, error in ((no_pipe.__doc__, no_pipe()), (no_input.__doc__, no_input())):
            with self.subTest(name):
                self.assertEqual(self.watch([error]), [("handle", 0), ("ask", HANDLE, 0)])
        # A process whose descriptor 0 is closed has no handle to ask about.
        self.assertEqual(self.watch(handle=OSError(9, "Bad file descriptor")), [("handle", 0)])

    def test_on_the_other_systems_the_standard_input_is_read_to_its_end(self):
        events = self.watch(windows=False, reads=[b""])
        self.assertEqual(events, [("read", 0, 4096), ("stop",), ("exit", 1)])
        # A read that fails says the same as one that ends: nobody holds the other end.
        events = self.watch(windows=False, reads=[OSError(5, "Input/output error")])
        self.assertEqual(events, [("read", 0, 4096), ("stop",), ("exit", 1)])


ASKING = '''"""A process with a pipe as its standard input. One thread watches that pipe in the way
that the second argument names, and half a second later the main thread asks where the
standard input stands. It notes in the file of the first argument that it asks, and that it
was answered."""
import os
import sys
import threading
import time

from jobos.server import transcribe


def read():
    try:
        while os.read(0, 4096):
            pass
    except OSError:
        pass


watch = {"reads": read, "watches": transcribe._end_with_server}[sys.argv[2]]
threading.Thread(target=watch, daemon=True).start()
time.sleep(0.5)
with open(sys.argv[1], "w") as said:
    said.write("asking\\n")
    said.flush()
    os.lseek(0, 0, os.SEEK_CUR)
    said.write("answered\\n")
'''

WORKING = '''"""The program that the server starts for one transcript, with a wait in the place of
the transcript. It notes in the file of the first argument that it has begun."""
import sys
import time

from jobos.server import transcribe


def main():
    with open(sys.argv[1], "w") as said:
        said.write("working\\n")
    time.sleep(120)
    return 0


transcribe.main = main
sys.exit(transcribe._as_child())
'''


@unittest.skipUnless(sys.platform == "win32",
                     "only on Windows does a read that waits on a pipe hold up other calls "
                     "on that pipe, and only there is the pipe asked about instead")
class OnWindows(unittest.TestCase):
    """Real processes with a pipe as their standard input, as the server starts its child.
    Every wait has a deadline of its own, so a child that stands still fails its test."""

    DEADLINE = 30
    """Seconds within which a child has begun, or has ended once nothing holds it."""

    STILL = 3
    """Seconds that a child is watched for before it is said to stand still."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.note = Path(directory.name) / "note.txt"

    def start(self, code, *arguments):
        """Start `code` with this JobOS on its path and a pipe as its standard input."""
        environment = dict(os.environ)
        environment["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(ROOT), environment.get("PYTHONPATH")]))
        child = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.note), *arguments],
                                 stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, env=environment)
        self.addCleanup(self.end, child)
        return child

    def end(self, child):
        child.stdin.close()
        if child.poll() is None:
            child.kill()
        child.wait()

    def noted(self):
        try:
            return self.note.read_text(encoding="utf-8").split()
        except FileNotFoundError:
            return None

    def until_noted(self, child):
        """Wait until the child has written its note, which says that it is at its work."""
        deadline = time.monotonic() + self.DEADLINE
        while self.noted() in (None, []):
            self.assertIsNone(child.poll(), "the child ended before it began its work")
            self.assertLess(time.monotonic(), deadline, "the child did not begin")
            time.sleep(0.05)

    def test_a_read_that_waits_on_the_pipe_holds_up_a_question_about_it(self):
        """The fault that the child must not have, made with the standard library alone:
        while one thread waits in a read of the standard input, a question about the
        standard input waits too, until the other end is closed."""
        child = self.start(ASKING, "reads")
        self.until_noted(child)
        with self.assertRaises(subprocess.TimeoutExpired):
            child.wait(self.STILL)
        self.assertEqual(self.noted(), ["asking"])
        child.stdin.close()
        self.assertEqual(child.wait(self.DEADLINE), 0)
        self.assertEqual(self.noted(), ["asking", "answered"])

    def test_a_question_about_the_pipe_is_answered_while_the_child_watches(self):
        child = self.start(ASKING, "watches")
        self.assertEqual(child.wait(self.DEADLINE), 0)
        self.assertEqual(self.noted(), ["asking", "answered"])

    def test_the_child_ends_within_three_seconds_after_the_server_closed_its_end(self):
        child = self.start(WORKING)
        self.until_noted(child)
        closed = time.monotonic()
        child.stdin.close()
        status = child.wait(self.DEADLINE)
        self.assertLess(time.monotonic() - closed, 3)
        self.assertEqual(status, 1)


if __name__ == "__main__":
    unittest.main()
