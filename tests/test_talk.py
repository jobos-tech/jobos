"""`jobos.talk.Program`: a program whose lines are read while it runs.

The programs are small ones of Python's own, started with `-I`. Python then heeds no variable
that would have it write each line at once, as it does for a program that a person installed.
"""

import os
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, talk

ON_A_TERMINAL = unittest.skipIf(files.WINDOWS, "Python has no pseudo-terminal on Windows")
WAIT = 30
"""How long a test waits for what is to come, in seconds. Nothing that passes takes as long."""


def alive(pid: int) -> bool:
    """Whether a process still runs. One that has ended and that nobody has asked for its status
    is still listed on Linux, as a zombie, and does not run."""
    if files.WINDOWS:
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                                text=True, errors="replace").stdout
        return str(pid) in listed.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        listed = subprocess.run(["/bin/ps", "-o", "state=", "-p", str(pid)],
                                capture_output=True, text=True).stdout.strip()
        return bool(listed) and not listed.startswith("Z")
    return state != "Z"


class Talk(unittest.TestCase):
    STARTS_ANOTHER = ("another = subprocess.Popen([sys.executable, '-I', '-c', "
                      "'import time; time.sleep(120)']{more})\n"
                      "print(os.getpid(), another.pid, flush=True)\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.go = self.tmp / "go"
        self.left = []          # processes that a program left running, for the test to end
        self.addCleanup(self.end_what_was_left)

    def end_what_was_left(self):
        for pid in self.left:
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    # One that the program has just ended can go between the look and the signal.
                    if alive(pid):
                        raise

    def program(self, code, terminal=False, typed=subprocess.DEVNULL, seconds=WAIT):
        """Start `code`, in which `waits()` is a wait for the file `go`."""
        waits = ("import os, subprocess, sys, time\n"
                 "def waits():\n"
                 f"    until = time.monotonic() + {seconds}\n"
                 f"    while not os.path.exists({str(self.go)!r}) and time.monotonic() < until:\n"
                 "        time.sleep(0.02)\n")
        program = talk.Program([sys.executable, "-I", "-c", waits + code], dict(os.environ),
                               terminal, typed)
        self.addCleanup(program.end)
        return program

    def lines(self, program, seconds=WAIT):
        """Every line until the program has ended."""
        found, until = [], time.monotonic() + seconds
        while time.monotonic() < until:
            ended = program.status() is not None
            line = program.line(0.5)
            if line is not None:
                found.append(line)
            elif ended:
                return found
        self.fail(f"the program has not ended, and said {found}")

    def another(self, code, more="", **options):
        """A program that starts another one. Returns it with the numbers of both."""
        program = self.program(self.STARTS_ANOTHER.replace("{more}", more) + code, **options)
        numbers = [int(word) for word in program.line(WAIT).split()]
        self.left.append(numbers[1])
        return program, *numbers

    def ended(self, program):
        until = time.monotonic() + WAIT
        while program.status() is None:
            self.assertLess(time.monotonic(), until, "the program has not ended")
            time.sleep(0.02)
        return program.status()


class Lines(Talk):
    @ON_A_TERMINAL
    def test_a_line_is_there_while_the_program_still_waits(self):
        """The program does not flush what it prints, as few programs do."""
        program = self.program("print('the code is ABCD'); waits(); print('done')",
                               terminal=True)
        self.assertEqual(program.line(WAIT), "the code is ABCD")
        self.assertIsNone(program.status(), "the line came only when the program had ended")
        self.go.touch()
        self.assertEqual(program.line(WAIT), "done")
        self.assertEqual(self.ended(program), 0)

    def test_through_a_pipe_the_same_line_comes_only_at_the_end(self):
        """This is why a program that shows a code is given a pseudo-terminal."""
        program = self.program("print('the code is ABCD'); waits(); print('done')")
        self.assertIsNone(program.line(1))
        self.assertIsNone(program.status())
        self.go.touch()
        self.assertEqual(self.lines(program), ["the code is ABCD", "done"])

    def test_the_program_is_on_a_terminal_only_where_that_was_asked_for(self):
        code = "print(sys.stdout.isatty(), sys.stderr.isatty(), sys.stdin.isatty())"
        # To Windows the device from which nothing can be read is a terminal as well.
        self.assertEqual(self.lines(self.program(code)), [f"False False {files.WINDOWS}"])
        if not files.WINDOWS:
            self.assertEqual(self.lines(self.program(code, terminal=True)), ["True True False"])

    @ON_A_TERMINAL
    def test_the_terminal_is_so_wide_that_no_address_is_broken_in_two(self):
        code = "import shutil; print(shutil.get_terminal_size().columns)"
        with mock.patch.dict(os.environ, {"COLUMNS": "80", "LINES": "24"}):
            width, = self.lines(self.program(code, terminal=True))
            self.assertGreaterEqual(int(width), 1000)
            self.assertEqual(self.lines(self.program(code)), ["80"])

    def test_what_goes_to_the_standard_error_is_read_too(self):
        code = "print('one', flush=True); print('two', file=sys.stderr, flush=True); print('three')"
        self.assertEqual(self.lines(self.program(code)), ["one", "two", "three"])

    def test_an_empty_line_is_a_line_and_no_line_is_none(self):
        program = self.program("print('\\n  text', flush=True); waits()")
        self.assertEqual(program.line(WAIT), "")
        self.assertEqual(program.line(WAIT), "  text")
        began = time.monotonic()
        self.assertIsNone(program.line(0.3))
        self.assertGreaterEqual(time.monotonic() - began, 0.3)
        self.assertIsNone(program.status())

    def test_the_colors_and_the_links_are_taken_out_of_a_line(self):
        for written, read in (
                ("\x1b[94mhttps://example.com/device\x1b[0m", "https://example.com/device"),
                ("\x1b[1;38;5;12mABCD\x1b[m-12", "ABCD-12"),
                ("\x1b]8;;https://example.com/a\x1b\\here\x1b]8;;\x1b\\ it is", "here it is"),
                ("\x1b]0;a title\x07text", "text"),
                ("\x1b[2K\x1b[1Gtext\x1b(B", "text"),
                ("a\tb\x07\x00", "a\tb")):
            with self.subTest(written=written):
                program = self.program(f"print({written!r})")
                self.assertEqual(self.lines(program), [read])

    def test_a_line_that_was_written_over_is_given_as_it_ended(self):
        program = self.program("sys.stdout.write('10%\\r50%\\r100% done\\r\\nnext\\n')")
        self.assertEqual(self.lines(program), ["100% done", "next"])

    def test_every_letter_is_read_as_it_was_written(self):
        code = ("sys.stdout.buffer.write('Opening\\u2026 \\u00e9 \\u2190\\n'.encode())\n"
                "sys.stdout.buffer.write(b'broken \\xff end\\n')")
        self.assertEqual(self.lines(self.program(code)),
                         ["Opening\u2026 \u00e9 \u2190", "broken \ufffd end"])

    def test_a_last_line_without_an_end_is_given_when_the_program_has_ended(self):
        program = self.program("sys.stdout.write('a line\\nPaste the code > ');"
                               "sys.stdout.flush(); waits()")
        self.assertEqual(program.line(WAIT), "a line")
        self.assertIsNone(program.line(0.3), "a line that may still go on was given")
        self.go.touch()
        self.assertEqual(self.lines(program), ["Paste the code > "])

    def test_many_lines_come_whole_and_in_their_order(self):
        program = self.program("for n in range(20000): print(n, 'x' * 40)")
        self.assertEqual(self.lines(program), [f"{n} {'x' * 40}" for n in range(20000)])

    def test_the_last_text_of_a_program_that_has_ended_is_waited_for(self):
        """Something else holds the output open, so only the time says that nothing comes."""
        program, own, other = self.another("sys.stdout.write('the last'); sys.stdout.flush()")
        self.assertEqual(self.ended(program), 0)
        self.assertEqual(program.line(0), "the last")
        self.assertIsNone(program.line(0))

    @ON_A_TERMINAL
    def test_what_was_printed_right_before_the_end_is_read_after_it(self):
        """The thread that reads can come late on a busy computer. A Mac has thrown the text away by
        then where nothing has the program's end of the terminal open."""
        ended, look = threading.Event(), select.select

        def late(*asked):
            self.assertTrue(ended.wait(WAIT))
            return look(*asked)

        with mock.patch.object(select, "select", late):
            program = self.program("print('one'); print('two')", terminal=True)
            self.ended(program)
            # On a system that keeps the text the rest would hold without this.
            self.assertTrue(os.isatty(program._its))
            ended.set()
            self.assertEqual(self.lines(program), ["one", "two"])
            self.assertIsNone(program._its)

    def test_after_the_last_line_there_is_none_at_once(self):
        program = self.program("print('all')")
        self.assertEqual(self.lines(program), ["all"])
        began = time.monotonic()
        self.assertIsNone(program.line(WAIT))
        self.assertLess(time.monotonic() - began, WAIT / 2)


class Typed(Talk):
    ECHO = "text = sys.stdin.read(); print('got', repr(text)); print('no such code:', text)"

    def test_what_is_typed_reaches_the_program_as_one_line_and_ends_its_input(self):
        path = self.tmp / "got"
        program = self.program(f"open({str(path)!r}, 'w').write(sys.stdin.read())",
                               typed=subprocess.PIPE)
        program.type("a-code#of-the-page")
        self.assertEqual(self.ended(program), 0)
        self.assertEqual(path.read_text(), "a-code#of-the-page\n")

    def test_what_was_typed_is_in_no_line(self):
        program = self.program(self.ECHO, typed=subprocess.PIPE)
        program.type("a-code#of-the-page")
        self.assertEqual(self.lines(program), ["got '...\\n'", "no such code: ...", ""])

    def test_what_was_typed_is_in_no_line_that_is_read_after_the_end_either(self):
        program = self.program(self.ECHO + "; sys.stdout.flush(); time.sleep(120)",
                               typed=subprocess.PIPE)
        program.type("a-code#of-the-page")
        self.assertEqual(program.line(WAIT), "got '...\\n'")
        program.end()
        self.assertEqual(self.lines(program), ["no such code: ...", ""])

    def test_an_input_that_nobody_types_into_stays_open(self):
        program = self.program("sys.stdin.read(); print('the input has ended')",
                               typed=subprocess.PIPE)
        self.assertIsNone(program.line(1))
        self.assertIsNone(program.status())

    def test_an_input_can_be_a_file_of_the_caller(self):
        ours, its = os.pipe()
        self.addCleanup(os.close, its)
        program = self.program("print('got', sys.stdin.readline().strip())", typed=ours)
        os.close(ours)
        os.write(its, b"what the caller has\n")
        self.assertEqual(program.line(WAIT), "got what the caller has")

    def test_typing_into_a_program_that_has_ended_is_no_error(self):
        program = self.program("pass", typed=subprocess.PIPE)
        self.ended(program)
        program.type("late")
        program.end()
        program.type("later still")


class Ends(Talk):
    def is_gone(self, pid):
        until = time.monotonic() + WAIT
        while alive(pid):
            self.assertLess(time.monotonic(), until, f"process {pid} still runs")
            time.sleep(0.02)

    def test_the_status_is_none_while_the_program_runs(self):
        program = self.program("waits(); sys.exit(7)")
        self.assertIsNone(program.status())
        self.go.touch()
        self.assertEqual(self.ended(program), 7)

    def test_the_end_takes_along_all_that_the_program_started(self):
        for terminal in (False,) if files.WINDOWS else (False, True):
            with self.subTest(terminal=terminal):
                program, own, other = self.another("time.sleep(120)", terminal=terminal)
                self.assertTrue(alive(own) and alive(other))
                program.end()
                self.is_gone(own)
                self.is_gone(other)
                self.assertIsNotNone(program.status())

    def test_a_command_of_hermes_is_ended_alone_where_a_gateway_can_stand_under_it(self):
        """So it is on Windows. Elsewhere a gateway leads a group of its own, and what is in the
        group of the command ends with it."""
        for windows in (True,) if files.WINDOWS else (True, False):
            with self.subTest(windows=windows):
                child = subprocess.Popen(
                    [sys.executable, "-I", "-c", "import os, subprocess, sys, time\n"
                     + self.STARTS_ANOTHER.replace("{more}", "") + "time.sleep(120)\n"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                    **talk.own_group())
                with child.stdout:
                    _, another = map(int, child.stdout.readline().split())
                    self.left.append(another)
                    with mock.patch.object(talk, "WINDOWS", windows), \
                            mock.patch.object(talk.subprocess, "run") as program:
                        talk.end_command(child)
                program.assert_not_called()
                self.assertIsNotNone(child.returncode)
                if windows:
                    self.assertTrue(alive(another))
                else:
                    self.is_gone(another)

    def test_what_a_program_that_has_ended_left_running_is_left_alone(self):
        """A program that opens a page can have started the person's browser for it."""
        program, own, other = self.another("", more=", stdout=subprocess.DEVNULL, "
                                                    "stderr=subprocess.DEVNULL")
        self.assertEqual(self.ended(program), 0)
        program.end()
        time.sleep(0.5)         # a process that was killed is still listed for a moment
        self.assertTrue(alive(other), "the end took along what was meant to stay")

    def test_a_program_has_ended_also_where_what_it_left_holds_its_output(self):
        for windows in (files.WINDOWS, True):
            with self.subTest(windows=windows), mock.patch.object(talk, "WINDOWS", windows):
                program, own, other = self.another(
                    "sys.stdout.write('the last'); sys.stdout.flush()")
                began = time.monotonic()
                self.assertEqual(self.lines(program), ["the last"])
                self.assertLess(time.monotonic() - began, WAIT / 2)
                self.assertTrue(alive(other))
                os.kill(other, signal.SIGTERM)

    def test_lines_of_what_was_left_do_not_go_on_for_ever(self):
        code = ("subprocess.Popen([sys.executable, '-I', '-c', 'import time\\n"
                "for n in range(3000): print(n, flush=True); time.sleep(0.02)'])")
        for terminal in (False,) if files.WINDOWS else (False, True):
            with self.subTest(terminal=terminal):
                program = self.program(code, terminal=terminal)
                began = time.monotonic()
                self.lines(program)
                self.assertLess(time.monotonic() - began, WAIT / 2)
                program.end()       # which waits for the thread
                self.assertIsNone(program._its)

    def test_the_end_can_be_asked_for_twice(self):
        program = self.program("time.sleep(120)")
        program.end()
        status = program.status()
        program.end()
        self.assertEqual(program.status(), status)

    def test_no_thread_and_no_open_file_is_left(self):
        def open_files():
            return sorted(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").is_dir() else []

        for terminal in (False,) if files.WINDOWS else (False, True):
            for code in ("print('all')", "time.sleep(120)"):
                with self.subTest(terminal=terminal, code=code):
                    threads, before = threading.active_count(), open_files()
                    program = self.program(code, terminal=terminal, typed=subprocess.PIPE)
                    program.line(0.2)
                    program.end()
                    self.assertEqual(threading.active_count(), threads)
                    self.assertEqual(open_files(), before)

    @unittest.skipIf(files.WINDOWS, "there the thread waits for as long as the output is held")
    def test_the_thread_has_ended_where_what_was_left_holds_the_output(self):
        threads = threading.active_count()
        program, own, other = self.another("")
        self.ended(program)
        program.end()
        self.assertTrue(alive(other))
        self.assertEqual(threading.active_count(), threads)

    def test_a_command_that_is_not_there_raises_and_leaves_nothing_open(self):
        missing = [str(self.tmp / "no-such-program")]
        for terminal in (False,) if files.WINDOWS else (False, True):
            with self.subTest(terminal=terminal):
                before = os.listdir("/proc/self/fd") if Path("/proc/self/fd").is_dir() else []
                with self.assertRaises(FileNotFoundError):
                    talk.Program(missing, dict(os.environ), terminal, subprocess.PIPE)
                after = os.listdir("/proc/self/fd") if Path("/proc/self/fd").is_dir() else []
                self.assertEqual(len(after), len(before))

    def child(self, code):
        """A program without a group of its own, as one is that has the person's terminal."""
        child = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.left.append(child.pid)
        self.assertEqual(child.stdout.readline().strip(), b"there")
        return child

    @unittest.skipIf(files.WINDOWS, "a program there is ended and not asked to end")
    def test_a_program_that_has_the_terminal_is_asked_to_end_first(self):
        path = self.tmp / "tidied"
        child = self.child(f"import signal, sys, time\n"
                           f"signal.signal(signal.SIGTERM, lambda *_: "
                           f"(open({str(path)!r}, 'w').close(), sys.exit(0)))\n"
                           "print('there', flush=True); time.sleep(120)")
        talk.end_gently(child)
        self.assertEqual(child.poll(), 0)
        self.assertTrue(path.exists())

    def test_a_program_that_has_the_terminal_and_does_not_end_is_ended(self):
        child = self.child("import signal, time\n"
                           "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                           "print('there', flush=True); time.sleep(120)")
        with mock.patch.object(talk, "GRACE", 0.2):
            talk.end_gently(child)
        self.assertIsNotNone(child.poll())
        talk.end_gently(child)

    def test_a_with_block_ends_the_program(self):
        with self.program("time.sleep(120)") as program:
            self.assertIsNone(program.status())
        self.assertIsNotNone(program.status())


if __name__ == "__main__":
    unittest.main()
