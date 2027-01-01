import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import cli
from tests.test_about import not_installed

VERSION = rf"jobos {re.escape(jobos.__version__)}( \([0-9a-f]{{7}}\))?"
"""What `jobos --version` prints: the version of the package and, where the JobOS that runs
these tests was installed from a Git repository, the commit that was installed."""


class CommandLine(unittest.TestCase):
    def test_version_is_printed(self):
        out = io.StringIO()
        with not_installed(), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit) as stop:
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

    def test_ctrl_c_ends_a_command_with_a_sentence(self):
        """One that says nothing of it itself, such as `jobos hermes install` at a question of its
        own. It ended in a traceback."""
        parser = argparse.ArgumentParser()
        parser.set_defaults(run=mock.Mock(side_effect=KeyboardInterrupt))
        err = io.StringIO()
        with mock.patch.object(cli, "build_parser", return_value=parser), \
                contextlib.redirect_stderr(err):
            code = cli.main([])
        self.assertEqual((code, err.getvalue()),
                         (130, "\njobos: ended by Ctrl-C, before it was done.\n"))

    def test_module_runs_as_a_program(self):
        done = subprocess.run(
            [sys.executable, "-m", "jobos", "--version"], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0)
        self.assertRegex(done.stdout, rf"^{VERSION}\n$")


ACCENT, FACE = "\u00e9", "\U0001f600"
"""Two characters that ASCII lacks: a letter with an accent, which the older encodings of
one byte have, and an emoji, which none of them has."""

ESCAPED = "\\xe9", "\\U0001f600"
"""The two as a stream writes them that escapes what its encoding lacks."""


class Output(unittest.TestCase):
    """What a command prints where the encoding of its output lacks a character. A note, a
    transcript and the name of a computer hold what other people wrote, and an output is in
    an older encoding where the person's locale or `PYTHONIOENCODING` names one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        # The encoding of these tests' streams is named, as by a person who wants it: on
        # Windows a command writes UTF-8 to an output that is no console otherwise.
        named = mock.patch.dict(os.environ, {"PYTHONIOENCODING": "ascii"})
        named.start()
        self.addCleanup(named.stop)

    def jobos(self, encoding, *words):
        """`jobos` with these words in a process of its own, whose output is in `encoding`
        and whose files are this test's: its exit status, and the lines that it wrote to
        the standard output and to the standard error."""
        package = str(Path(jobos.__file__).resolve().parent.parent)
        known = os.environ.get("PYTHONPATH")
        env = dict(os.environ, JOBOS_HOME=str(self.home), PYTHONIOENCODING=encoding,
                   PYTHONPATH=os.pathsep.join([package, known] if known else [package]))
        done = subprocess.run([sys.executable, "-B", "-m", "jobos", *words], env=env,
                              cwd=self.tmp, capture_output=True, timeout=120)
        return (done.returncode, done.stdout.decode(encoding).splitlines(),
                done.stderr.decode(encoding).splitlines())

    def streams(self, **how):
        """Two streams as Python makes them for a file or a pipe in an older encoding:
        each fails on a character that ASCII lacks, and can be told not to."""
        made = [io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict", **how)
                for _ in range(2)]
        for stream in made:
            self.addCleanup(stream.close)
        return made

    def wrote(self, stream):
        stream.flush()
        return stream.buffer.getvalue()

    def text(self):
        """A file with a text of two lines that holds the two characters, and the lines."""
        lines = [f"Acme Ltd repairs caf{ACCENT} machines {FACE}.", "Its week ends early."]
        source = self.tmp / "brief.txt"
        source.write_text("\n".join(lines), encoding="utf-8")
        return source, lines

    def test_a_text_with_such_characters_is_printed_with_them_as_escapes(self):
        source, _ = self.text()
        self.assertEqual(self.jobos("ascii", "server", "job", "add", "acme")[0], 0)
        code, out, err = self.jobos("ascii", "server", "brief", "acme", str(source))
        self.assertEqual((code, err), (0, []), out)
        code, out, err = self.jobos("ascii", "server", "brief", "acme")
        self.assertEqual((code, err), (0, []), out)
        self.assertEqual(out, ["Acme Ltd repairs caf%s machines %s." % ESCAPED,
                               "Its week ends early."])

    def test_in_utf_8_the_same_text_is_printed_as_it_is(self):
        source, lines = self.text()
        self.assertEqual(self.jobos("utf-8", "server", "job", "add", "acme")[0], 0)
        self.assertEqual(self.jobos("utf-8", "server", "brief", "acme", str(source))[0], 0)
        code, out, err = self.jobos("utf-8", "server", "brief", "acme")
        self.assertEqual((code, err), (0, []), out)
        self.assertEqual(out, lines)

    def test_an_error_that_names_such_a_character_is_one_line_and_status_1(self):
        self.assertEqual(self.jobos("ascii", "server", "job", "add", "acme")[0], 0)
        code, out, err = self.jobos("ascii", "server", "brief", f"caf{ACCENT}{FACE}")
        self.assertEqual((code, out), (1, []), err)
        self.assertEqual(len(err), 1, err)
        self.assertTrue(err[0].startswith("jobos: "), err)
        self.assertIn("caf%s%s" % ESCAPED, err[0])

    def test_both_streams_are_told_to_escape_and_nothing_else_about_them_changes(self):
        source, lines = self.text()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["server", "job", "add", "acme"]), 0)
            self.assertEqual(cli.main(["server", "brief", "acme", str(source)]), 0)
        for newline, end in (("\r\n", b"\r\n"), ("\n", b"\n")):
            with self.subTest(newline=newline):
                out, err = self.streams(newline=newline, line_buffering=True)
                with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli.main(["server", "brief", "acme"])
                self.assertEqual((code, self.wrote(err)), (0, b""))
                self.assertEqual(self.wrote(out), b"".join(
                    line.encode("ascii", "backslashreplace") + end for line in lines))
                self.assertIn(("caf%s machines %s" % ESCAPED).encode("ascii"), self.wrote(out))
                for stream in (out, err):
                    self.assertEqual((stream.errors, stream.encoding, stream.line_buffering),
                                     ("backslashreplace", "ascii", True))

    def test_an_error_goes_to_such_a_stream_as_one_line_with_escapes(self):
        self.assertEqual(self.jobos("ascii", "server", "job", "add", "acme")[0], 0)
        out, err = self.streams()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "brief", f"caf{ACCENT}{FACE}"])
        said = self.wrote(err).decode("ascii")
        self.assertEqual((code, self.wrote(out)), (1, b""), said)
        self.assertTrue(said.startswith("jobos: ") and said.endswith("\n"), said)
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertIn("caf%s%s" % ESCAPED, said)

    def test_the_streams_are_told_before_the_words_of_the_command_are_read(self):
        """A word that is no command is named in what the reading of the words says."""
        out, err = self.streams()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stop:
            cli.main([f"caf{ACCENT}"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("caf%s" % ESCAPED[0], self.wrote(err).decode("ascii"))

    def test_streams_that_cannot_be_told_are_left_as_they_are(self):
        """A stream that a test or another program put in the place of Python's own need
        not know the word, and a process that Windows starts without a console has no
        streams at all."""
        shown = [f"{name:7} {self.home / name}" for name in ("config", "data", "state")]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["paths"])
        self.assertEqual((code, out.getvalue().splitlines(), err.getvalue()), (0, shown, ""))
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}), \
                mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            code = cli.main(["paths"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
