"""On Windows, what a command prints into a file or a pipe is UTF-8
(`jobos.cli._write_utf8_where_windows_would_not`).

Python before 3.15 writes a standard output that is no console in the code page of
Windows there, which lacks most characters. A brief or a transcript with one of them then
came out with an escape in the place of the character. The first tests hold the rule on
every system, with streams that stand in for a file, a pipe and a console and with the
name of the system given. The last ones run a real command on Windows and read what it
wrote into a file.
"""

import contextlib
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

ACCENT, FACE = "\u00e9", "\U0001f600"
"""A letter with an accent, which the older encodings of one byte have, and an emoji, which
none of them has."""

TEXT = f"Acme Ltd repairs caf{ACCENT} machines {FACE}."


class Console(io.BytesIO):
    """What a console is to Python: a stream that says that it is a terminal."""

    def isatty(self):
        return True


class Streams(unittest.TestCase):
    """The standard output and the standard error of a command, as streams that Python
    opened in an older encoding."""

    def setUp(self):
        # No encoding is named, whatever the environment of the test run names.
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("PYTHONIOENCODING", None)

    def streams(self, out=io.BytesIO, err=io.BytesIO, **how):
        """Two streams in ASCII over what `out` and `err` make, in the place of the
        standard output and the standard error until the test ends. They end a line as
        it is written, on every system, unless `how` says otherwise."""
        how = {"errors": "strict", "newline": "\n", **how}
        made = [io.TextIOWrapper(kind(), encoding="ascii", **how) for kind in (out, err)]
        for stream, put in zip(made, (contextlib.redirect_stdout, contextlib.redirect_stderr)):
            self.addCleanup(stream.close)
            there = put(stream)
            there.__enter__()
            self.addCleanup(there.__exit__, None, None, None)
        return made

    def wrote(self, stream):
        stream.flush()
        return stream.buffer.getvalue()

    def test_on_windows_a_stream_that_is_no_console_is_written_as_utf_8(self):
        for newline, end in (("\r\n", b"\r\n"), ("\n", b"\n")):
            with self.subTest(newline=newline):
                out, err = self.streams(newline=newline, line_buffering=True)
                cli._write_utf8_where_windows_would_not("win32")
                print(TEXT)
                print(TEXT, file=sys.stderr)
                for stream in (out, err):
                    self.assertEqual(self.wrote(stream), TEXT.encode("utf-8") + end)
                    self.assertEqual((stream.encoding, stream.errors, stream.line_buffering),
                                     ("utf-8", "strict", True))

    def test_a_console_is_left_as_python_opened_it(self):
        out, err = self.streams(Console, Console)
        cli._write_utf8_where_windows_would_not("win32")
        self.assertEqual((out.encoding, err.encoding), ("ascii", "ascii"))

    def test_each_of_the_two_streams_is_looked_at_by_itself(self):
        """As where the output goes into a file and the errors stay on the console."""
        out, err = self.streams(io.BytesIO, Console)
        cli._write_utf8_where_windows_would_not("win32")
        self.assertEqual((out.encoding, err.encoding), ("utf-8", "ascii"))
        out, err = self.streams(Console, io.BytesIO)
        cli._write_utf8_where_windows_would_not("win32")
        self.assertEqual((out.encoding, err.encoding), ("ascii", "utf-8"))

    def test_an_encoding_that_the_person_named_is_kept(self):
        """Python opened the streams in the encoding that `PYTHONIOENCODING` names."""
        for named in ("ascii", "ascii:replace", "utf-16", "utf-8:"):
            with self.subTest(named=named), \
                    mock.patch.dict(os.environ, {"PYTHONIOENCODING": named}):
                out, err = self.streams()
                cli._write_utf8_where_windows_would_not("win32")
                self.assertEqual((out.encoding, err.encoding), ("ascii", "ascii"))

    def test_a_variable_that_names_no_encoding_keeps_none(self):
        """It can name what is done about a character that the encoding lacks, and that
        alone. What it names for that is left as it is here."""
        for named in ("", ":replace"):
            with self.subTest(named=named), \
                    mock.patch.dict(os.environ, {"PYTHONIOENCODING": named}):
                out, err = self.streams(errors="replace")
                cli._write_utf8_where_windows_would_not("win32")
                self.assertEqual([(stream.encoding, stream.errors) for stream in (out, err)],
                                 [("utf-8", "replace")] * 2)

    def test_on_other_systems_nothing_is_changed(self):
        for system in ("linux", "darwin", "cygwin"):
            with self.subTest(system=system):
                out, err = self.streams()
                cli._write_utf8_where_windows_would_not(system)
                self.assertEqual((out.encoding, err.encoding), ("ascii", "ascii"))

    def test_without_a_name_the_system_is_the_one_that_runs(self):
        out, err = self.streams()
        cli._write_utf8_where_windows_would_not()
        here = "utf-8" if sys.platform == "win32" else "ascii"
        self.assertEqual((out.encoding, err.encoding), (here, here))

    def test_streams_that_cannot_be_told_are_left_as_they_are(self):
        """A stream that a test or another program put in the place of Python's own need
        not know the word, and a process that Windows starts without a console has no
        streams at all."""
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli._write_utf8_where_windows_would_not("win32")
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            cli._write_utf8_where_windows_would_not("win32")

    def test_a_character_that_utf_8_lacks_is_still_written_as_an_escape(self):
        """Half of a pair of surrogates is such a character: the name of a file can hold
        one. The two steps are those of a command, in its order."""
        out, err = self.streams()
        cli._write_utf8_where_windows_would_not("win32")
        cli._escape_what_the_output_lacks()
        print(f"{FACE}\udc80")
        self.assertEqual(self.wrote(out), FACE.encode("utf-8") + b"\\udc80\n")
        self.assertEqual((err.encoding, err.errors), ("utf-8", "backslashreplace"))

    def test_on_other_systems_an_older_encoding_still_gets_its_escapes(self):
        out, _ = self.streams()
        cli._write_utf8_where_windows_would_not("linux")
        cli._escape_what_the_output_lacks()
        print(TEXT)
        self.assertEqual(self.wrote(out), TEXT.encode("ascii", "backslashreplace") + b"\n")

    def test_a_command_prepares_its_streams_before_it_reads_its_words(self):
        """A word that is no command is named in what the reading of the words says, and
        that goes to the standard error too."""
        with mock.patch.object(cli, "_write_utf8_where_windows_would_not") as prepared, \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main([f"caf{ACCENT}"])
        prepared.assert_called_once_with()


@unittest.skipUnless(sys.platform == "win32",
                     "only on Windows does Python write a file or a pipe in a code page")
class OnWindows(unittest.TestCase):
    """A real command on Windows, started as a person's terminal starts it: no encoding
    is named, and Python is not told to write UTF-8 everywhere."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"

    def jobos(self, *words, out=subprocess.PIPE, err=subprocess.PIPE):
        """`jobos` with these words in a process of its own, with its standard output and
        its standard error where `out` and `err` say."""
        package = str(Path(jobos.__file__).resolve().parent.parent)
        known = os.environ.get("PYTHONPATH")
        env = dict(os.environ, JOBOS_HOME=str(self.home),
                   PYTHONPATH=os.pathsep.join([package, known] if known else [package]))
        for name in ("PYTHONIOENCODING", "PYTHONUTF8"):
            env.pop(name, None)
        return subprocess.run([sys.executable, "-B", "-m", "jobos", *words], env=env,
                              cwd=self.tmp, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                              timeout=120)

    def test_a_brief_with_an_emoji_goes_into_a_file_and_into_a_pipe_as_utf_8(self):
        lines = [TEXT, "Its week ends early."]
        source = self.tmp / "brief.txt"
        source.write_text("\n".join(lines), encoding="utf-8")
        self.assertEqual(self.jobos("server", "job", "add", "acme").returncode, 0)
        self.assertEqual(self.jobos("server", "brief", "acme", str(source)).returncode, 0)
        printed, complained = self.tmp / "printed.txt", self.tmp / "complained.txt"
        with open(printed, "wb") as out, open(complained, "wb") as err:
            done = self.jobos("server", "brief", "acme", out=out, err=err)
        self.assertEqual((done.returncode, complained.read_bytes()), (0, b""))
        self.assertIn(FACE.encode("utf-8"), printed.read_bytes())
        self.assertEqual(printed.read_bytes().decode("utf-8").splitlines(), lines)
        done = self.jobos("server", "brief", "acme")
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(done.stdout.decode("utf-8").splitlines(), lines)

    def test_an_error_that_names_such_a_character_goes_into_a_file_as_utf_8(self):
        self.assertEqual(self.jobos("server", "job", "add", "acme").returncode, 0)
        complained = self.tmp / "complained.txt"
        with open(complained, "wb") as err:
            done = self.jobos("server", "brief", f"caf{ACCENT}{FACE}", err=err)
        self.assertEqual((done.returncode, done.stdout), (1, b""))
        said = complained.read_bytes().decode("utf-8")
        self.assertTrue(said.startswith("jobos: "), said)
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertIn(f"caf{ACCENT}{FACE}", said)


if __name__ == "__main__":
    unittest.main()
