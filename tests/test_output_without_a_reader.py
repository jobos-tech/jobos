"""What a command does whose output nobody reads any more, as after `jobos paths | head -n 1`.

The output is a real pipe here, and the end from which it is read is closed: before the command
starts, or after one line. The commands run in processes of their own, because a part of what is
tested is what Python itself says and answers when it ends.
"""

import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import cli

CUT_OFF = ("jobos: the program that read this output has ended, and this command with it, before "
           "it was done.\n")

STAND_IN = """\
import os, subprocess, sys
from jobos import cli
def paths(args):
{body}
cli._paths = paths
sys.exit(cli.main(["paths"]))
"""
"""A command of the test's own, in the place of `jobos paths`."""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        package = str(Path(jobos.__file__).resolve().parent.parent)
        known = os.environ.get("PYTHONPATH")
        self.env = dict(os.environ, JOBOS_HOME=str(self.tmp / "home"),
                        PYTHONPATH=os.pathsep.join(filter(None, [package, known])))
        self.env.pop("PYTHONUNBUFFERED", None)

    def python(self, *words, out=None, err=subprocess.PIPE):
        """A Python with these words. Its standard output is `out`, or a pipe that nobody reads.
        Returns its status and what it wrote to its standard error."""
        reader, writer = os.pipe()
        os.close(reader)
        try:
            done = subprocess.run(
                [sys.executable, "-B", *words], cwd=self.tmp, env=self.env, timeout=120,
                stdin=subprocess.DEVNULL, stdout=writer if out is None else out,
                stderr=writer if err is None else err)
        finally:
            os.close(writer)
        return done.returncode, (done.stderr or b"").decode().replace("\r\n", "\n")

    def jobos(self, *words, **where):
        return self.python("-m", "jobos", *words, **where)

    def command(self, *lines, **where):
        """`jobos` with a command that does these lines."""
        body = "".join(f"    {line}\n" for line in lines)
        return self.python("-c", STAND_IN.format(body=body), **where)


class WithoutAReader(Case):
    def test_a_short_output_is_no_failure(self):
        """It is held back until the command is done, whose work is all there."""
        self.assertEqual(self.jobos("paths"), (0, ""))

    def test_the_status_stays_what_it_was(self):
        for words, status in (((), 2), (("--version",), 0), (("--help",), 0),
                              (("server", "--help"), 0)):
            with self.subTest(words):
                self.assertEqual(self.jobos(*words), (status, ""))
        self.assertEqual(self.command("print('a line')", "return 3"), (3, ""))

    def test_a_command_that_prints_nothing_ends_as_ever(self):
        self.assertEqual(self.command("return 0"), (0, ""))
        self.assertEqual(self.command("return 3"), (3, ""))

    def test_a_long_output_ends_the_command_in_the_middle_which_says_so(self):
        """One in many parts and one in a single part, which leaves nothing held back."""
        for much in ("for _ in range(1000): print('x' * 1000)", "print('x' * 1_000_000)",
                     "sys.stdout.buffer.write(b'x' * 1_000_000)", "print('a line', flush=True)"):
            with self.subTest(much):
                self.assertEqual(self.command(much, "open('done', 'w').close()", "return 0"),
                                 (1, CUT_OFF))
                self.assertEqual(list(self.tmp.glob("done")), [], "it went on")

    def test_where_python_holds_nothing_back_the_first_line_ends_it(self):
        self.assertEqual(self.python("-u", "-m", "jobos", "paths"), (1, CUT_OFF))

    def test_a_reader_that_has_enough_after_a_line(self):
        """As `head -n 1`. The rest is more than a pipe holds on any system."""
        program = STAND_IN.format(body="    for _ in range(20_000): print('x' * 100)\n")
        with subprocess.Popen([sys.executable, "-B", "-c", program], cwd=self.tmp, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as running:
            self.assertEqual(running.stdout.readline().strip(), b"x" * 100)
            running.stdout.close()
            said = running.stderr.read().decode().replace("\r\n", "\n")
        self.assertEqual((running.returncode, said), (1, CUT_OFF))

    def test_an_error_that_goes_the_same_way_is_as_lost_as_the_output(self):
        """As after `2>&1 | head`: nobody can be told, and the status alone tells."""
        self.assertEqual(self.jobos("paths", err=None), (0, ""))
        self.assertEqual(self.jobos("server", "brief", "globex", err=None), (1, ""))
        self.assertEqual(self.command("print('x' * 1_000_000)", "return 0", err=None), (1, ""))


class WithAReader(Case):
    def test_the_output_is_as_it_was_after_a_command(self):
        """As for a program that runs several in one process."""
        printed = self.tmp / "printed.txt"
        program = ("import sys; from jobos import cli; cli.main(['paths']); cli.main(['paths']); "
                   "print('the end'); print('the end', file=sys.stderr)")
        with open(printed, "wb") as out:
            self.assertEqual(self.python("-c", program, out=out), (0, "the end\n"))
        lines = printed.read_text(encoding="utf-8").splitlines()
        self.assertEqual((lines[:3], len(lines), lines[-1]), (lines[3:6], 7, "the end"))


class AnotherFailure(Case):
    """What fails in another way, or is another pipe, ends a command as it did before."""

    OTHER = ("reader, writer = os.pipe()", "os.close(reader)", "print('a line')",
             "os.write(writer, b'x')")

    def test_a_pipe_of_the_commands_own_that_nobody_reads(self):
        for out in (subprocess.DEVNULL, None):
            with self.subTest(out=out):
                status, said = self.command(*self.OTHER, out=out)
                self.assertEqual(status, 1)
                self.assertTrue(said.startswith("Traceback "), said)
                self.assertIn("Error: [Errno ", said)
                self.assertNotIn(CUT_OFF, said)

    @unittest.skipUnless(os.path.exists("/dev/full"), "needs a device that is always full")
    def test_an_output_for_which_there_is_no_room(self):
        with open("/dev/full", "wb") as full:
            for much, status, begins in (("print('a line')", 120, "Exception ignored "),
                                         ("print('x' * 1_000_000)", 1, "Traceback ")):
                with self.subTest(much):
                    found, said = self.command(much, "return 0", out=full)
                    self.assertEqual((found, said.startswith(begins)), (status, True), said)
                    self.assertIn("No space left on device", said)
                    self.assertNotIn(CUT_OFF, said)


class Windows(unittest.TestCase):
    """Windows can say of a pipe without a reader that an argument is invalid."""

    class Pipe(io.FileIO):
        def write(self, data):
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))

    def output(self, **how):
        """A standard output or standard error with such an error, and its file's number."""
        reader, writer = os.pipe()
        os.close(reader)
        stream = io.TextIOWrapper(io.BufferedWriter(self.Pipe(writer, "w")), encoding="utf-8",
                                  **how)
        self.addCleanup(self.close, stream)
        return stream, writer

    def close(self, stream):
        with contextlib.suppress(OSError):
            stream.close()

    def main(self, text, err):
        out, number = self.output()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(cli, "_paths", lambda args: print(text) or 0):
            code = cli.main(["paths"])
        # It leads to where everything is taken, and its file is as it was.
        self.assertEqual(os.write(number, b"x"), 1)
        self.assertNotIn("write", vars(out.buffer.raw))
        return code

    def test_it_is_the_same_as_a_broken_pipe(self):
        for text, code, said in (("a line", 0, ""), ("x" * 1_000_000, 1, CUT_OFF)):
            with self.subTest(code=code):
                err = io.StringIO()
                self.assertEqual((self.main(text, err), err.getvalue()), (code, said))

    def test_nobody_reads_the_errors_either(self):
        err, number = self.output(line_buffering=True)
        self.assertEqual(self.main("x" * 1_000_000, err), 1)
        self.assertEqual(os.write(number, b"x"), 1)


if __name__ == "__main__":
    unittest.main()
