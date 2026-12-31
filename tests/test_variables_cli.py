"""`jobos server env`, run as a person runs it, on a server's records in a temporary place: what
each command prints, what it writes into the records and what it refuses. The rules are those of
`jobos.server.variables`, which `tests.test_variables` holds."""

import contextlib
import errno
import getpass
import io
import json
import logging
import os
import select
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
import warnings
from pathlib import Path
from unittest import mock

from jobos import cli, files, paths
from jobos.server import changes, run, variables, variables_cli
from jobos.server.store import Store
from tests.test_server_tasks import Failing
from tests.test_variables import SCRIPTS, VALUE
from tests.test_variables_file import NAMES, without_quotes

ROOT = Path(__file__).resolve().parents[1]

MARK = "\ufeff"
"""The byte order mark that editors and shells on Windows put in front of a text in UTF-8."""

ASKS = "Value of {} (it is not shown while you type): "
JOBS = 'Your jobs are acme ("Acme Ltd") and globex.'
NOWHERE = f"there is no job called nowhere. {JOBS}"
REPLACES = ("dev/DB_HOST has a value already. Put the new one in its place? The old one is gone "
            "then. [y/N] ")
REMOVES = ("Remove dev/DB_HOST? The tools that read it no longer get it, and it cannot be brought "
           "back. [y/N] ")
NARROWED = ("Other accounts of this computer could read the directory of the records. It is closed "
            "to them now, because values lie in it.")
UNSETTLED = ("A value that was replaced or removed can still be read in the files of the records, "
             "because another program had them open. JobOS tries again at the next change of a "
             "value, at the next deletion and when the server next starts.")

TOOL = """\
import json, os, sys
names = {os.fsencode(name).decode("utf-8"): os.fsencode(value).decode("utf-8", "replace")
         for name, value in os.environ.items()}
with open(sys.argv[1], "w", encoding="utf-8") as out:
    json.dump({"names": names, "given": sys.argv[1:], "process": os.getpid(),
               "place": os.path.basename(os.path.dirname(os.path.abspath(__file__)))}, out)
sys.exit(int(sys.argv[2]))
"""
"""A program that writes its environment and what it was given into the file that its first word
names, and ends with the status that is its second."""

WAITS = """\
import signal, sys, time
signal.signal(signal.SIGINT, signal.SIG_DFL if len(sys.argv) < 2 else lambda *_: sys.exit(9))
print("here", flush=True)
time.sleep(100)
"""
"""A program that waits until it is stopped. With a word it has its own way with Ctrl-C."""


class Keyboard(io.TextIOWrapper):
    """A standard input at which somebody types."""

    def isatty(self):
        return True


class CommandCase(unittest.TestCase):
    """The directories of a server in a temporary place, with the jobs `acme` and `globex`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")}))
        self.path = run.store_path(paths.prepare(paths.dirs()))
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        self.kept = self.store.variables

    def run_command(self, *words, out=None, stdin=b"", typed=None, hidden=None):
        """Run `jobos server env ...`. Returns the status, what it printed, and what it said on
        stderr. `out` is a standard output of another kind than one that takes UTF-8.

        The standard input holds the bytes `stdin`. With `typed` it is a terminal at which these
        lines are typed, and `hidden` is what is typed there where a value is asked for: a text, or
        the error that ends the question. The questions for a value are in `self.asked` then."""
        out = out or io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n")
        err = io.StringIO()
        given = stdin if stdin is None else io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
        if typed is not None:
            given = Keyboard(io.BytesIO(typed.encode("utf-8")), encoding="utf-8")
        self.asked = []

        def question(prompt):
            self.asked.append(prompt)
            self.assertIsNotNone(hidden, "no value is asked for")
            if callable(hidden):
                return hidden()
            if isinstance(hidden, str):
                return hidden
            raise hidden

        # A program that took the place of this one would end the tests without a word.
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", given), \
                mock.patch.object(getpass, "getpass", question), \
                mock.patch.object(os, "execvpe", self.become), \
                mock.patch.object(subprocess, "Popen", self.popen):
            try:
                code = cli.main(["server", "env", *words])
            except SystemExit as stop:      # argparse ends so, for wrong usage and for help
                code = stop.code
            out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

    def become(self, program, given, environment):
        """What happens in the place of `os.execvpe` where a command runs within the tests."""
        self.fail(f"{program} would be started")

    def popen(self, words, env):
        """And in the place of `subprocess.Popen`."""
        self.fail(f"{words[0]} would be started")

    def tool(self, name="tool", place="first", text=TOOL):
        """Write a program under this name into a directory of its own or that one. The system
        starts it by its first line, and Windows by the ending of its name."""
        where = self.tmp / place
        where.mkdir(exist_ok=True)
        (where / f"{name}.py").write_text(text, encoding="utf-8")
        if files.WINDOWS:
            path = where / f"{name}.cmd"
            starts = f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n'
        else:
            path = where / name
            starts = f'#!/bin/sh\nexec "{sys.executable}" "{path}.py" "$@"\n'
        path.write_bytes(starts.encode("utf-8"))
        path.chmod(0o755)
        return path

    def windows(self, there):
        """Have the commands take this system for Windows, or not. The records go by the real one:
        there are no modes of files on Windows, whatever a test says."""
        return mock.patch.object(variables_cli, "files", mock.Mock(WINDOWS=there))

    def restore_signals(self):
        """Put back at the end what a command that runs within the tests makes of the signals."""
        for name in ("SIGPIPE", "SIGXFSZ"):
            if hasattr(signal, name):
                number = getattr(signal, name)
                self.addCleanup(signal.signal, number, signal.getsignal(number))

    def printed(self, *words, **more):
        """What a command prints that ends well and says nothing on stderr."""
        code, out, err = self.run_command(*words, **more)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def refused(self, *words, **more):
        """The sentence with which a command fails that prints nothing and changes nothing."""
        before = self.rows()
        code, out, err = self.run_command(*words, **more)
        self.assertEqual((code, out, err[:7], err[-1:]), (1, "", "jobos: ", "\n"), err)
        self.assertEqual(self.rows(), before, "what is refused changes nothing")
        return err.removeprefix("jobos: ").removesuffix("\n")

    def rows(self):
        """What the two tables hold, as another program finds it in the file."""
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return [raw.execute(f"SELECT * FROM {table}").fetchall()
                    for table in ("variables ORDER BY job, environment, name",
                                  "changes ORDER BY number")]

    def keep(self, name, value, environment="dev", job="acme", description=""):
        """Put a variable into the records without a command."""
        with contextlib.suppress(variables.Refused):
            self.kept.remove(job, environment, name, "page",
                             self.kept.value(job, environment, name)[1])
        self.kept.set(job, environment, name, "page", 0, value=value, description=description)

    def held(self, name="DB_HOST", environment="dev"):
        """The value and the description that the records have, None where there is none."""
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return raw.execute("SELECT value, description FROM variables WHERE job = 'acme' AND "
                               "environment = ? AND name = ?", (environment, name)).fetchone()

    def file(self, content, name="given"):
        """A file with this content, a text as UTF-8 and byte for byte on every system."""
        path = self.tmp / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return str(path)

    def program(self, *words, **more):
        """Run a `jobos server env` command as a program of its own."""
        return subprocess.run([sys.executable, "-B", "-m", "jobos", "server", "env", *words],
                              cwd=ROOT, stderr=subprocess.PIPE, timeout=120, **more)

    @contextlib.contextmanager
    def read_meanwhile(self):
        """Have another program read the records for as long as the block runs, so that their log
        cannot be emptied, and the records not wait long for it."""
        with contextlib.closing(sqlite3.connect(self.path, isolation_level=None)) as reader, \
                mock.patch.object(variables, "SETTLE_SECONDS", 0.01):
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM jobs").fetchall()
            yield


class List(CommandCase):
    def test_each_environment_stands_with_its_own_variables_and_default_is_always_there(self):
        self.assertEqual(self.printed("list", "acme"), (
            "Default, no variables\n"
            "Add one with: jobos server env set acme NAME\n"))
        self.keep("DB_HOST", "192.0.2.7", description="the test database")
        self.assertEqual(self.printed("list", "acme"), (
            "Default, no variables\n"
            "dev, 1 variable\n"
            "  DB_HOST  the test database\n"))
        self.keep("QUERY", "", "default", description="what it asks")
        self.keep("API_URL", "http://192.0.2.7", "default")
        self.keep("DB_HOST", "192.0.2.8", "prod")
        self.keep("API_URL", "http://192.0.2.9", job="globex")
        self.assertEqual(self.printed("list", "acme"), (
            "Default, 2 variables\n"
            "  API_URL\n"
            "  QUERY (empty)  what it asks\n"
            "dev, 1 variable\n"
            "  DB_HOST        the test database\n"
            "prod, 1 variable\n"
            "  DB_HOST\n"))

    def test_list_with_an_environment_says_what_run_hands_over_and_where_each_comes_from(self):
        self.keep("LOG_LEVEL", "info", "default", description="how much is told")
        self.keep("API_URL", "http://192.0.2.7", "default")
        self.keep("LOG_LEVEL", "")
        self.keep("DB_HOST", "192.0.2.7", description="the test database")
        self.assertEqual(self.printed("list", "acme", "dev"), (
            "A tool that asks for dev gets 3 variables\n"
            "  API_URL            Default\n"
            "  DB_HOST            dev      the test database\n"
            "  LOG_LEVEL (empty)  dev\n"))
        self.assertEqual(self.printed("list", "acme", "default"), (
            "A tool that asks for no environment gets 2 variables\n"
            "  API_URL    Default\n"
            "  LOG_LEVEL  Default  how much is told\n"))
        self.assertEqual(self.printed("list", "globex", "default"),
                         "A tool that asks for no environment gets no variables\n")
        self.keep("API_URL", "http://192.0.2.8", "stage-of-the-north", description="its address")
        self.assertEqual(self.printed("list", "acme", "stage-of-the-north"), (
            "A tool that asks for stage-of-the-north gets 2 variables\n"
            "  API_URL    stage-of-the-north  its address\n"
            "  LOG_LEVEL  Default             how much is told\n"))

    def test_with_json_it_prints_what_the_request_answers(self):
        self.keep("QUERY", VALUE, "default", description=SCRIPTS)
        self.keep("DB_HOST", "192.0.2.7")
        self.assertEqual(json.loads(self.printed("list", "acme", "--json")), {
            "environments": self.kept.listed("acme"), "unsettled": False})
        self.assertEqual(json.loads(self.printed("list", "acme", "dev", "--json")), {
            "environment": "dev", "variables": self.kept.listed_for("acme", "dev"),
            "unsettled": False})

    def test_a_log_that_could_not_be_emptied_is_told_in_the_last_line(self):
        self.keep("DB_HOST", "one")
        with self.read_meanwhile():
            self.kept.set("acme", "dev", "DB_HOST", "page", 1, value="two")
            for words in ((), ("dev",)):
                self.assertEqual(self.printed("list", "acme", *words).splitlines()[-2:],
                                 ["  DB_HOST" if not words else "  DB_HOST  dev", UNSETTLED])
                self.assertIs(json.loads(self.printed("list", "acme", *words, "--json"))[
                    "unsettled"], True)
        self.store.settle()
        self.assertNotIn(UNSETTLED, self.printed("list", "acme"))

    def test_what_is_not_there_is_refused_with_its_sentence(self):
        self.keep("DB_HOST", "192.0.2.7")
        self.assertEqual(self.refused("list", "acme", "prdo"),
                         "acme has no environment prdo; it has default and dev")
        self.assertEqual(self.refused("list", "acme", ""),
                         'acme has no environment ""; it has default and dev')
        self.assertEqual(self.refused("list", "nowhere"), NOWHERE)


class Set(CommandCase):
    def test_a_value_that_is_typed_is_asked_for_and_never_printed(self):
        """`tests.test_variables_cli.AtATerminal` holds that the terminal does not show it."""
        for value in ("the-value-1", " a b'c\"d ", SCRIPTS, ""):
            code, out, err = self.run_command("set", "acme", "DB_HOST", "--env", "dev",
                                              "--replace", typed="", hidden=value)
            self.assertEqual((code, err, self.asked), (0, "", [ASKS.format("DB_HOST")]))
            self.assertEqual(self.held(), (value, ""))
            self.assertNotIn(value or "the-value", out)
        self.assertEqual(out, "Changed dev/DB_HOST, which is empty.\n")

    def test_the_default_is_there_when_it_is_empty_and_set_makes_another_one_and_says_so(self):
        """`test_each_environment_stands_with_its_own_variables_and_default_is_always_there` has
        the list."""
        path = self.file("one")
        self.assertEqual(self.printed("set", "acme", "DB_HOST", "--file", path),
                         "Added default/DB_HOST.\n")
        self.assertEqual(self.printed("set", "acme", "DB_HOST", "--env", "prdo", "--file", path),
                         "Added prdo/DB_HOST.\nThe environment prdo is new.\n")
        self.assertEqual(self.printed("set", "acme", "DB_NAME", "--env", "prdo", "--file", path),
                         "Added prdo/DB_NAME.\n")
        self.assertEqual(self.printed("set", "acme", "DB_NAME", "--env", "prdo", "--file", path),
                         "prdo/DB_NAME was like this already, so nothing was changed.\n")
        self.assertEqual([(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("acme")], [
            ("command", "variable_added", "prdo/DB_NAME"),
            ("command", "variable_added", "prdo/DB_HOST"),
            ("command", "variable_added", "default/DB_HOST")])

    def test_another_value_is_put_in_place_after_a_question_that_was_answered_with_yes(self):
        self.keep("DB_HOST", "one", description="a host")
        words = ("set", "acme", "DB_HOST", "--env", "dev")
        for answer in ("\n", "n\n", "no\n", "yo\n", ""):       # the last one is Ctrl-D
            before = self.rows()
            self.assertEqual(self.run_command(*words, typed=answer, hidden="two"),
                             (1, f"\n{REPLACES}" + "\n" * (not answer) + "Nothing was changed.\n",
                              ""))
            self.assertEqual(self.rows(), before)
        for answer, value in (("y\n", "two"), (" YES \n", "three")):
            self.assertEqual(self.printed(*words, typed=answer, hidden=value),
                             f"\n{REPLACES}Changed dev/DB_HOST.\n")
            self.assertEqual(self.held(), (value, "a host"))
        self.assertEqual(self.printed(*words, "--file", self.file("four"), typed="y\n"),
                         f"\n{REPLACES}Changed dev/DB_HOST.\n")
        self.assertEqual(self.printed(*words, "--replace", typed="", hidden="five"),
                         "Changed dev/DB_HOST.\n")
        self.assertEqual(self.printed(*words, typed="", hidden="five"),
                         "dev/DB_HOST was like this already, so nothing was changed.\n")

    def test_who_ends_the_question_changes_nothing(self):
        self.keep("DB_HOST", "one")
        before = self.rows()
        for name in ("DB_HOST", "DB_NAME"):
            for ends in (KeyboardInterrupt(), EOFError()):
                self.assertEqual(self.run_command("set", "acme", name, "--env", "dev", typed="",
                                                  hidden=ends), (1, "\nNothing was changed.\n", ""))
        self.assertEqual(self.rows(), before)

    def test_a_value_that_was_replaced_while_the_question_was_asked_is_left_as_it_is(self):
        self.keep("DB_HOST", "one")
        says = "dev/DB_HOST has another value by now than the one that you were shown"

        def slowly():
            self.kept.set("acme", "dev", "DB_HOST", "page", self.kept.value(
                "acme", "dev", "DB_HOST")[1], value="from the page")
            return "two"
        for answer in ("y\n", None):
            self.keep("DB_HOST", "one")
            words = ("--replace",) if answer is None else ()
            code, out, err = self.run_command("set", "acme", "DB_HOST", "--env", "dev", *words,
                                              typed=answer or "", hidden=slowly)
            self.assertEqual((code, err), (1, f"jobos: {says}\n"), out)
            self.assertEqual(self.held(), ("from the page", ""))

    def test_where_nobody_can_be_asked_a_value_comes_from_a_file_alone(self):
        says = ("nobody is there to be asked for the value: `--file FILE` reads it from a file, "
                "and `--file -` from the standard input")
        for stdin in (b"the-value\n", b"", None):
            self.assertEqual(self.refused("set", "acme", "DB_HOST", "--env", "dev", stdin=stdin),
                             says)
        self.assertEqual(self.printed("set", "acme", "DB_HOST", "--env", "dev", "--file", "-",
                                      stdin=b"one\n"),
                         "Added dev/DB_HOST.\nThe environment dev is new.\n")
        says = ("dev/DB_HOST has a value already, and nobody is there to be asked. `--replace` "
                "puts the new one in its place, and the old one is gone then")
        words = ("set", "acme", "DB_HOST", "--env", "dev", "--file")
        self.assertEqual(self.refused(*words, self.file("two")), says)
        self.assertEqual(self.refused(*words, "-", stdin=b"two"), says)
        # The value stands where an answer would be typed, also at a terminal.
        code, out, err = self.run_command(*words, "-", typed="two\n")
        self.assertEqual((code, out, err.splitlines()[-1]), (1, "", f"jobos: {says}"))
        self.assertEqual(self.held(), ("one", ""))
        self.assertEqual(self.printed(*words, "-", "--replace", stdin=b"two"),
                         "Changed dev/DB_HOST.\n")
        self.assertEqual(self.printed(*words, "-", stdin=b"two\n"),
                         "dev/DB_HOST was like this already, so nothing was changed.\n")

    def test_a_value_that_is_typed_into_the_standard_input_can_be_seen_and_that_is_said(self):
        for windows, ends in ((False, "Ctrl-D"), (True, "Ctrl-Z and Enter")):
            with self.windows(windows):
                code, _, err = self.run_command("set", "acme", "DB_HOST", "--file", "-",
                                                "--replace", typed="one\ntwo\n")
            self.assertEqual((code, err), (0, (
                "What you type or paste here can be seen, and is in the recording if this computer "
                f"is recorded. End it with {ends} on a line of its own.\n")))
        self.assertEqual(self.held(environment="default"), ("one\ntwo", ""))

    def test_a_description_alone_leaves_the_value_and_asks_nothing(self):
        self.keep("DB_HOST", "one")
        words = ("set", "acme", "DB_HOST", "--env", "dev", "--description")
        self.assertEqual(self.printed(*words, "a host"), "Changed dev/DB_HOST.\n")
        self.assertEqual(self.held(), ("one", "a host"))
        self.assertEqual(self.printed(*words, "a host", typed=""),
                         "dev/DB_HOST was like this already, so nothing was changed.\n")
        self.assertEqual(self.printed(*words, "", typed=""), "Changed dev/DB_HOST.\n")
        self.assertEqual(self.printed(*words, "the host", "--file", self.file("one")),
                         "Changed dev/DB_HOST.\n")
        self.assertEqual(self.held(), ("one", "the host"))
        self.assertEqual(self.refused(*words, "one\ntwo"),
                         "a description is one line of 500 characters at the most")
        # One that is not there needs a value besides.
        self.assertEqual(self.printed("set", "acme", "DB_NAME", "--env", "dev", "--description",
                                      "its name", typed="", hidden="two"), "Added dev/DB_NAME.\n")
        self.assertEqual(self.held("DB_NAME"), ("two", "its name"))
        self.assertIn("nobody is there to be asked for the value", self.refused(
            "set", "acme", "DB_USER", "--description", "its user"))

    def test_a_file_loses_a_mark_in_front_and_one_line_break_at_the_end(self):
        for content, value in (
                ("one", "one"), ("one\n", "one"), ("one\r\n", "one"), ("one\n\n", "one\n"),
                ("one\r\n\r\n", "one\r\n"), ("one\r", "one\r"), ("one\n\r", "one\n\r"),
                (" one ", " one "), (MARK + "one\n", "one"), (MARK * 2 + "one", MARK + "one"),
                ("", ""), ("\n", ""), (MARK, ""), ("one\ntwo\n  three\n", "one\ntwo\n  three"),
                (VALUE + "\n", VALUE), (VALUE + "\r\n", VALUE),
                (MARK + "x" * 12_288 + "\r\n", "x" * 12_288)):
            for words, more in (((self.file(content),), {}),
                                (("-",), {"stdin": content.encode("utf-8")})):
                with self.subTest(content=ascii(content[:20]), words=words):
                    self.keep("DB_HOST", "another")
                    self.printed("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file",
                                 *words, **more)
                    self.assertEqual(self.held()[0], value)

    def test_a_file_that_holds_no_value_is_refused_and_nothing_of_it_is_shown(self):
        told = "the-value-that-nobody-is-to-see"
        for content, says in (
                (f"{told}\u00e9".encode("latin-1"), "{} is not UTF-8 text"),
                (f"{told}\ud83d".encode("utf-8", "surrogatepass"), "{} is not UTF-8 text"),
                (told.encode("utf-16"), "{} is not UTF-8 text"),
                (told.ljust(12_294, "x"), "{} is too large: a value has 12,288 bytes at the most"),
                (told.ljust(12_293, "x"),
                 "the value of DB_HOST has 12,293 bytes, and 12,288 are the most"),
                (told + "\0", "the value of DB_HOST holds a NUL character, which no environment "
                              "can hold")):
            path = self.file(content)
            data = Path(path).read_bytes()
            for words, more, named in (((path,), {}, path),
                                       (("-",), {"stdin": data}, "the standard input")):
                self.assertEqual(self.refused("set", "acme", "DB_HOST", "--file", *words, **more),
                                 says.format(named))
        missing = str(self.tmp / "missing")
        self.assertEqual(self.refused("set", "acme", "DB_HOST", "--file", missing),
                         f"{missing} cannot be read: {os.strerror(errno.ENOENT)}")
        self.assertEqual(self.refused("set", "acme", "DB_HOST", "--file", "-", stdin=None),
                         "the standard input cannot be read: there is none")
        self.assertRegex(self.refused("set", "acme", "DB_HOST", "--file", str(self.tmp)),
                         "cannot be read: ")

    def test_a_file_that_is_too_large_is_not_read_to_its_end(self):
        class Endless(io.RawIOBase):
            read_so_far = 0

            def readable(self):
                return True

            def readinto(self, room):
                self.read_so_far += len(room)
                if self.read_so_far > 5_000_000:
                    raise AssertionError("it is read on and on")
                room[:] = b"x" * len(room)
                return len(room)
        endless = Endless()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BufferedReader(endless))), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["server", "env", "set", "acme", "DB_HOST", "--file", "-"])
        self.assertEqual((code, err.getvalue()), (1, "jobos: the standard input is too large: a "
                                                     "value has 12,288 bytes at the most\n"))
        self.assertLess(endless.read_so_far, 1_000_000)

    def test_set_takes_no_value_as_an_argument(self):
        """And it does not repeat one that was given to it."""
        for words in (("DB_HOST=hidden-in-this",), ("DB_HOST", "hidden-in-this"),
                      ("DB_HOST", "--replace=hidden-in-this"), ("DB_HOST", "-x-hidden-in-this"),
                      ("DB_HOST", "--", "hidden-in-this"), ("DB_HOST", "--value", "hidden-in-this"),
                      ("DB_HOST", "--env", "dev", "hidden-in-this", "--replace")):
            with self.subTest(words=words):
                before = self.rows()
                code, out, err = self.run_command("set", "acme", *words, typed="")
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("idden", err)
                self.assertEqual(err[err.index("jobos server env set: error: "):], (
                    "jobos server env set: error: this takes a job, the name of a variable and the "
                    "options above, and no value: the list of running programs and the history of "
                    "a shell would keep it. Leave the value out to be asked for it, or name a file "
                    "that holds it with --file\n"))
                self.assertEqual(self.rows(), before)
        # This one is taken for `-h`.
        code, out, err = self.run_command("set", "acme", "DB_HOST", "-hidden-in-this", typed="")
        self.assertNotIn("idden", out + err)
        self.assertEqual(self.rows(), before)

    def test_what_breaks_a_rule_is_refused_before_the_value_is_asked_for(self):
        for words, says in ((("3DB",), "3DB is no name for a variable: "),
                            (("DB_HOST", "--env", "Dev"), "Dev is no name for an environment: "),
                            (("DB_HOST", "--description", "x" * 501),
                             "a description is one line of 500 characters at the most")):
            said = self.refused("set", "acme", *words, typed="")
            self.assertEqual((said[:len(says)], self.asked), (says, []))
        self.assertEqual(self.refused("set", "nowhere", "DB_HOST", typed=""),
                         NOWHERE)
        self.keep("DB_HOST", "one")
        self.assertEqual(self.refused("set", "acme", "db_host", typed="", hidden="two"),
                         "db_host differs from DB_HOST in dev by its capitals alone, and Windows "
                         "takes the two for one")

    def test_a_value_of_more_than_512_bytes_cannot_be_typed(self):
        """A terminal hands over 4,095 bytes of a longer line on Linux and 1,023 on macOS, and
        fewer where something was deleted from it. None of these looks other than a whole value."""
        words = ("set", "acme", "DB_HOST", "--replace")
        for system in ("linux", "darwin"):
            with self.subTest(system=system), self.windows(False), mock.patch.object(
                    variables_cli, "sys", mock.Mock(wraps=sys, platform=system)):
                for whole in ("x" * 512, "\u4e2d" * 170 + "xx"):
                    self.printed(*words, typed="", hidden=whole)
                    self.assertEqual(self.held(environment="default")[0], whole)
                for value in ("x" * 513, "\u4e2d" * 171, "x" * 1_022, "x" * 1_023, "x" * 4_094,
                              "x" * 4_095, "x" * 5_000):
                    self.assertEqual(self.refused(*words, typed="", hidden=value), (
                        "a value of more than 512 bytes cannot be typed or pasted here, because a "
                        "terminal can cut a long line without a word: put it into a file and name "
                        "that with --file"))
                    self.assertEqual(self.held(environment="default")[0], whole)
        with self.windows(True):
            self.printed(*words, typed="", hidden="x" * 12_288)
        self.assertEqual(self.held(environment="default")[0], "x" * 12_288)
        # A line that is cut within a character of several bytes is no text any more, and neither
        # is one that a terminal wrote in another encoding.
        broken = UnicodeDecodeError("utf-8", b"the-value\xe4", 9, 10, "unexpected end of data")
        self.assertEqual(self.refused("set", "acme", "DB_HOST", typed="", hidden=broken),
                         "what was typed did not arrive as text: put the value into a file and "
                         "name that with --file")

    def test_a_character_that_windows_hands_over_in_two_halves_is_one(self):
        self.printed("set", "acme", "DB_HOST", typed="", hidden="a\ud83d\udd11b")
        self.assertEqual(self.held(environment="default")[0], "a\U0001f511b")
        self.assertEqual(self.refused("set", "acme", "DB_NAME", typed="", hidden="a\ud83d"),
                         "the value of DB_NAME holds half of a surrogate pair, which is no text")

    def test_a_terminal_that_would_show_the_value_is_not_asked_for_it(self):
        def shows():
            warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning,
                          stacklevel=2)
            self.fail("the value would be read, and shown")
        self.assertEqual(self.refused("set", "acme", "DB_HOST", typed="", hidden=shows),
                         "this terminal would show the value while you type it: put it into a file "
                         "and name that with --file")


class Unset(CommandCase):
    def test_it_asks_and_then_removes_for_good(self):
        self.keep("DB_HOST", "one")
        self.keep("DB_HOST", "two", "default")
        words = ("unset", "acme", "DB_HOST", "--env", "dev")
        for answer in ("\n", "n\n", ""):
            before = self.rows()
            self.assertEqual(self.run_command(*words, typed=answer), (
                1, f"\n{REMOVES}" + "\n" * (not answer) + "Nothing was removed.\n", ""))
            self.assertEqual(self.rows(), before)
        with mock.patch.object(Keyboard, "readline", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_command(*words, typed="y\n"),
                             (1, f"\n{REMOVES}\nNothing was removed.\n", ""))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.printed(*words, typed="y\n"), f"\n{REMOVES}Removed dev/DB_HOST.\n")
        self.assertEqual((self.held(), self.held(environment="default")), (None, ("two", "")))
        self.assertEqual(self.printed("unset", "acme", "DB_HOST", "--yes"),
                         "Removed default/DB_HOST.\n")
        self.assertEqual(self.store.changes.listed("acme")[0]["way"], "command")

    def test_where_nobody_can_be_asked_it_needs_yes(self):
        self.keep("DB_HOST", "one")
        for stdin in (b"y\n", None):
            self.assertEqual(
                self.refused("unset", "acme", "DB_HOST", "--env", "dev", stdin=stdin),
                "this removes dev/DB_HOST for good, and nobody is there to be asked. `--yes` "
                "removes it without the question")

    def test_what_is_not_there_is_refused_and_is_not_looked_for_in_default(self):
        self.keep("DB_HOST", "one", "default")
        self.keep("DB_NAME", "two")
        for words, says in (
                (("DB_HOST", "--env", "dev"), "acme has no variable DB_HOST in dev"),
                (("DB_HOST", "--env", "prdo"),
                 "acme has no environment prdo; it has default and dev"),
                (("DB_NAME",), "acme has no variable DB_NAME in default")):
            self.assertEqual(self.refused("unset", "acme", *words, "--yes"), says)
        self.assertEqual(self.refused("unset", "nowhere", "DB_HOST", "--yes"),
                         NOWHERE)

    def test_a_variable_that_was_changed_while_the_question_was_asked_stays(self):
        self.keep("DB_HOST", "one")

        class Slow(Keyboard):
            def readline(slow, *size):
                self.kept.set("acme", "dev", "DB_HOST", "page", self.kept.value(
                    "acme", "dev", "DB_HOST")[1], value="from the page")
                return "y\n"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", Slow(io.BytesIO())):
            code = cli.main(["server", "env", "unset", "acme", "DB_HOST", "--env", "dev"])
        self.assertEqual((code, err.getvalue()), (1, "jobos: dev/DB_HOST has another value by now "
                                                     "than the one that you were shown\n"))
        self.assertEqual(self.held(), ("from the page", ""))


class NotTaken(CommandCase):
    """What a command does not take can be a value that somebody typed in the wrong place."""

    TAKES = "this takes what stands above, no more and no less, and no value of a variable"
    GROUP = ("ACTION is one of list, get, set, unset, import, dotenv, run: `jobos server env "
             "--help` says what each does")
    WHOLE = {"list": ("acme", "dev"), "get": ("acme", "DB_HOST"), "unset": ("acme", "DB_HOST"),
             "import": ("acme", "given"), "dotenv": ("acme",)}

    def not_taken(self, says, *words):
        """See that these words are refused with a usage and this sentence, and not repeated."""
        with self.subTest(words=words):
            before = self.rows()
            code, out, err = self.run_command(*words, typed="")
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("idden", err)
            self.assertTrue(err.startswith("usage: jobos server env"), err)
            self.assertTrue(err.endswith(f": error: {says}\n"), err)
            self.assertEqual(self.rows(), before)

    def test_no_command_repeats_what_it_does_not_take(self):
        for name, whole in self.WHOLE.items():
            for more in (("hidden-in-this",), ("--value", "hidden-in-this"),
                         ("--value=hidden-in-this",), ("--", "hidden-in-this")):
                self.not_taken(self.TAKES, name, *whole, *more)
            self.not_taken(self.TAKES, name)
        for name, option in (("list", "--json"), ("unset", "--yes"), ("import", "--replace"),
                             ("import", "--dry-run")):
            self.not_taken(self.TAKES, name, *self.WHOLE[name], f"{option}=hidden-in-this")

    def test_a_value_behind_a_name_is_not_repeated_wherever_a_name_can_stand(self):
        """`env NAME=value PROGRAM` and `docker run --env NAME=value` are what people know."""
        given = "DB_HOST=hidden-in-this"
        for words in (("list", given), ("list", "acme", given), ("get", given, "DB_HOST"),
                      ("get", "acme", given), ("get", "acme", "DB_HOST", "--env", given),
                      ("unset", given, "DB_HOST"), ("unset", "acme", given),
                      ("unset", "acme", "DB_HOST", "--env", given), ("import", given, "given"),
                      ("import", "acme", "given", "--env", given), ("dotenv", given),
                      ("dotenv", "acme", "--env", given)):
            self.not_taken(self.TAKES, *words)
        for words in (("set", given, "DB_HOST"), ("set", "acme", "DB_HOST", "--env", given),
                      ("run", given, "--", "tool"), ("run", "acme", given, "--", "tool"),
                      ("run", "acme", "--env", given, "--", "tool")):
            code, out, err = self.run_command(*words, typed="")
            self.assertEqual((code, out), (2, ""))
            self.assertIn(f"jobos server env {words[0]}: error: this takes a job", err)
            self.assertNotIn("idden", err)

    def test_who_forgets_the_job_is_told_so_before_any_other_word_is_looked_at(self):
        for name in ("get", "set", "unset", "import"):
            self.assertEqual(self.refused(name, "DB_HOST", "hidden-in-this", typed=""),
                             f"there is no job called DB_HOST. {JOBS}")
            self.assertEqual(self.asked, [])

    def test_what_stands_in_the_place_of_the_action_is_not_repeated(self):
        for words in ((), ("DB_HOST=hidden-in-this",), ("--value=hidden-in-this", "list", "acme"),
                      ("--value", "hidden-in-this")):
            self.not_taken(self.GROUP, *words)


class Import(CommandCase):
    def test_it_says_what_it_added_changed_and_left_as_it_is(self):
        self.keep("DB_HOST", "one", description="a host")
        self.keep("LOG_LEVEL", "info")
        path = self.file("QUERY=a b\nDB_HOST=two\nDB_NAME=\nLOG_LEVEL=info\n")
        self.assertEqual(self.printed("import", "acme", path, "--env", "dev", "--replace"), (
            "Added to dev: QUERY, DB_NAME.\n"
            "Changed in dev: DB_HOST.\n"
            "Left as it is in dev: LOG_LEVEL.\n"))
        self.assertEqual(self.kept.asked("acme", "dev"),
                         {"DB_HOST": "two", "DB_NAME": "", "LOG_LEVEL": "info", "QUERY": "a b"})
        self.assertEqual(self.held(), ("two", "a host"))
        self.assertEqual(self.printed("import", "acme", path, "--env", "dev"),
                         "Left as they are in dev: QUERY, DB_HOST, DB_NAME, LOG_LEVEL.\n")
        self.assertEqual({line["way"] for line in self.store.changes.listed("acme", 3)},
                         {"command"})

    def test_an_import_replaces_in_its_own_environment_alone(self):
        for environment in ("default", "dev", "prod"):
            self.keep("DB_HOST", f"of {environment}", environment)
        self.keep("LOG_LEVEL", "info", "prod")
        path = self.file("DB_HOST=two\nLOG_LEVEL=debug\n")
        self.assertEqual(self.printed("import", "acme", path, "--env", "dev", "--replace"),
                         "Added to dev: LOG_LEVEL.\nChanged in dev: DB_HOST.\n")
        self.assertEqual([self.held(environment=one)[0] for one in ("default", "dev", "prod")],
                         ["of default", "two", "of prod"])
        self.assertEqual(self.held("LOG_LEVEL", "prod")[0], "info")

    def test_an_import_makes_an_environment_that_is_not_there_and_says_so(self):
        path = self.file("DB_HOST=one\n")
        self.assertEqual(self.printed("import", "acme", path, "--env", "prdo", "--dry-run"),
                         "Would be added to prdo: DB_HOST.\nThe environment prdo would be new.\n")
        self.assertEqual(self.printed("import", "acme", path, "--env", "prdo"),
                         "Added to prdo: DB_HOST.\nThe environment prdo is new.\n")
        self.assertEqual(self.printed("import", "acme", path), "Added to default: DB_HOST.\n")
        for name, text in (("empty", ""), ("comments", "# one\n\n#two=three\n")):
            path = self.file(text, name)
            for more in ((), ("--dry-run",)):
                self.assertEqual(self.printed("import", "acme", path, "--env", "stage", *more),
                                 f"No variable stands in {path}, so nothing was imported.\n")

    def test_an_import_with_one_bad_line_writes_nothing_and_names_the_line_and_not_its_text(self):
        self.keep("DB_HOST", "one")
        for line, says in (
                ("the-value", "line 3 is not NAME=value"),
                ("export QUERY=the-value", f"line 3 is not NAME=value: {NAMES}"),
                ("QUERY=the-value\0", "line 3: the value of QUERY holds a NUL character, which no "
                                      "environment can hold"),
                ("db_host=the-value", "line 3: db_host differs from DB_HOST in dev by its capitals "
                                      "alone, and Windows takes the two for one")):
            path = self.file(f"DB_NAME=two\n\n{line}\n")
            for words, more in (((path,), {}),
                                (("-",), {"stdin": Path(path).read_bytes()}),
                                ((path, "--replace"), {}), ((path, "--dry-run"), {})):
                self.assertEqual(self.refused("import", "acme", *words, "--env", "dev", **more),
                                 says)

    def test_an_import_that_would_replace_stops_without_replace_and_a_dry_run_writes_nothing(self):
        self.keep("DB_HOST", "one")
        self.keep("LOG_LEVEL", "info")
        words = ("import", "acme", self.file("DB_NAME=x\nDB_HOST=two\nLOG_LEVEL=info\n"), "--env",
                 "dev")
        before = self.rows()
        self.assertEqual(self.refused(*words), (
            "line 2: dev/DB_HOST has another value already, so nothing was imported. `--replace` "
            "puts the values of the file in the place of those that are there"))
        # At a terminal it asks nothing either.
        self.assertEqual(self.run_command(*words, typed="y\n")[0], 1)
        for more, takes in (((), ", which takes `--replace`"), (("--replace",), "")):
            self.assertEqual(self.printed(*words, "--dry-run", *more), (
                "Would be added to dev: DB_NAME.\n"
                f"Would be changed in dev{takes}: DB_HOST.\n"
                "Would be left as it is in dev: LOG_LEVEL.\n"))
        self.assertEqual(self.rows(), before)

    def test_a_value_that_was_changed_since_the_command_looked_stays(self):
        self.keep("DB_HOST", "one")
        real = variables.Variables.take

        def late(kept, *given, **more):
            self.keep("DB_HOST", "from the page")
            return real(kept, *given, **more)
        with mock.patch.object(variables.Variables, "take", late):
            code, out, err = self.run_command("import", "acme", self.file("DB_HOST=two"), "--env",
                                              "dev", "--replace")
        self.assertEqual((code, out, err), (1, "", (
            "jobos: line 1: dev/DB_HOST has another value by now than the one that you were "
            "shown\n")))
        self.assertEqual(self.held(), ("from the page", ""))

    def test_a_comment_of_a_file_is_in_no_description(self):
        self.printed("import", "acme", self.file("# the-old-value\nDB_HOST=one # the-other\n"))
        self.assertEqual(self.held(environment="default"), ("one # the-other", ""))
        self.assertNotIn("the-o", self.printed("list", "acme", "--json"))

    def test_quotes_are_part_of_a_value_and_that_is_said(self):
        for text, says in (
                ("A='one'\n", "1 value stands in quotes, and the quotes are part of it: A"),
                ("A='one'\nB=\"two\"\nC='three\nD='\n",
                 "2 values stand in quotes, and the quotes are part of them: A, B")):
            for more in (("--dry-run",), ()):
                self.assertEqual(self.printed("import", "acme", self.file(text),
                                              *more).splitlines()[-1], says)
        self.assertEqual(self.kept.asked("acme"),
                         {"A": "'one'", "B": '"two"', "C": "'three", "D": "'"})

    def test_the_file_is_utf_8_with_or_without_a_mark_and_has_4_MiB_at_the_most(self):
        for number, text in enumerate((f"{MARK}QUERY={SCRIPTS}\r\n", f"QUERY={SCRIPTS}\n")):
            for name, words, more in (("file", (self.file(text),), {}),
                                      ("pipe", ("-",), {"stdin": text.encode("utf-8")})):
                environment = f"{name}-{number}"
                self.printed("import", "acme", *words, "--env", environment, **more)
                self.assertEqual(self.held("QUERY", environment), (SCRIPTS, ""))
        most = 4 * 1024 * 1024
        for words, more, named in (
                ((self.file("QUERY=the-value-\u00e9".encode("latin-1")),), {}, "{0}"),
                (("-",), {"stdin": b"QUERY=the-value-\xe9"}, "the standard input")):
            self.assertEqual(self.refused("import", "acme", *words, **more),
                             f"{named.format(*words)} is not UTF-8 text")
        large = "# " + "x" * (most - 7)
        path = self.file(f"{large}\nA=1\n")
        self.assertEqual(os.stat(path).st_size, most)
        self.assertEqual(self.printed("import", "acme", path), "Added to default: A.\n")
        path = self.file(f"{large}\nA=12\n")
        self.assertEqual(os.stat(path).st_size, most + 1)
        self.assertEqual(self.refused("import", "acme", path),
                         f"{path} is too large: a file to import has 4 MiB at the most")


class Dotenv(CommandCase):
    GIVEN = {"DB_NAME": "a b", "EMPTY": "", "GREETING": "it's $5 `now` \\ \"x\"",
             "PLAIN": "http://192.0.2.7:80/a,b", "QUERY": SCRIPTS}

    def test_it_writes_what_a_tool_gets_and_says_which_values_have_quotes_and_why(self):
        self.keep("DB_NAME", "of default", "default")
        self.keep("PLAIN", self.GIVEN["PLAIN"], "default")
        for name in ("DB_NAME", "EMPTY", "GREETING", "QUERY"):
            self.keep(name, self.GIVEN[name], description="the-description")
        code, out, err = self.run_command("dotenv", "acme", "--env", "dev")
        self.assertEqual((code, out), (0, (
            "DB_NAME='a b'\n"
            "EMPTY=\n"
            'GREETING="it\'s \\$5 \\`now\\` \\\\ \\"x\\""\n'
            "PLAIN=http://192.0.2.7:80/a,b\n"
            f"QUERY='{SCRIPTS}'\n")))
        self.assertEqual(without_quotes(out), self.GIVEN)
        self.assertEqual(err, (
            "3 values stand in quotes, because they hold a blank or a sign that many readers take "
            "for something else: DB_NAME, GREETING, QUERY. `docker run --env-file` and `jobos "
            "server env import` take such quotes for a part of the value.\n"))
        self.assertEqual(self.run_command("dotenv", "acme"), (
            0, "DB_NAME='of default'\nPLAIN=http://192.0.2.7:80/a,b\n",
            "1 value stands in quotes, because it holds a blank or a sign that many readers take "
            "for something else: DB_NAME. `docker run --env-file` and `jobos server env import` "
            "take such quotes for a part of the value.\n"))
        self.assertEqual(self.printed("dotenv", "globex"), "")

    def test_it_writes_the_same_bytes_whatever_the_output_is(self):
        self.keep("QUERY", SCRIPTS)
        self.keep("PLAIN", "one")
        given = f"PLAIN=one\nQUERY='{SCRIPTS}'\n"
        for encoding, newline in (("cp1252", "\r\n"), ("ascii", "\r\n"), ("utf-8", "\n")):
            out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline=newline)
            self.assertEqual(self.run_command("dotenv", "acme", "--env", "dev", out=out)[:2],
                             (0, given))
        for more in ({}, {"PYTHONIOENCODING": "ascii"}):
            words, env = ("dotenv", "acme", "--env", "dev"), {**os.environ, **more}
            self.assertEqual(self.program(*words, stdout=subprocess.PIPE, env=env).stdout,
                             given.encode("utf-8"))
            with open(self.tmp / "written", "wb") as out:
                self.program(*words, stdout=out, env=env)
            self.assertEqual((self.tmp / "written").read_bytes(), given.encode("utf-8"))

    def test_dotenv_refuses_a_value_of_several_lines_by_its_name(self):
        self.keep("DB_HOST", "one")
        for value in ("the-first\nthe-second", "the-first\r"):
            self.keep("TLS_KEY", value)
            self.assertEqual(self.refused("dotenv", "acme", "--env", "dev"),
                             "TLS_KEY has several lines, which such a file cannot hold for every "
                             "reader: use `get` or `run`")
        self.assertEqual(self.refused("dotenv", "acme", "--env", "prdo"),
                         "acme has no environment prdo; it has default and dev")
        self.assertEqual(self.refused("dotenv", "nowhere"), NOWHERE)


class Run(CommandCase):
    """`run` as a program of its own, with programs that the test wrote. They are looked for in the
    directories that the test hands over, and nowhere else."""

    def setUp(self):
        super().setUp()
        self.bin, self.out = self.tmp / "first", self.tmp / "out"
        self.tool()

    def run_it(self, *words, path=None, **caller):
        """Run `jobos server env run acme ...` with this `PATH` and these variables of the caller.
        Returns the status and what stands on its two outputs."""
        self.out.unlink(missing_ok=True)
        env = {**os.environ, "PATH": str(path or self.bin), **caller}
        done = self.program("run", "acme", *words, env=env, stdout=subprocess.PIPE)
        return done.returncode, done.stdout, done.stderr.replace(b"\r\n", b"\n").decode("utf-8")

    def told(self):
        """What the program wrote. Windows has every name in capitals."""
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_run_gives_the_programs_status_and_its_options_and_wins_over_the_callers_environment(
            self):
        self.keep("DB_HOST", "192.0.2.7")
        self.keep("LOG_LEVEL", "info", "default")
        self.keep("API_URL", "http://192.0.2.7", "default")
        self.keep("API_URL", "")
        given = [str(self.out), "7", "--env", "prod", "-h", "--", "--help", "a b"]
        self.assertEqual(self.run_it("--env", "dev", "--", "tool", *given, DB_HOST="left over",
                                     API_URL="left over", KEPT="the caller's"), (7, b"", ""))
        told = self.told()
        self.assertEqual(told["given"], given)
        for name, value in (("DB_HOST", "192.0.2.7"), ("LOG_LEVEL", "info"), ("API_URL", ""),
                            ("KEPT", "the caller's")):
            self.assertEqual(told["names"].get(name), value, name)
        self.assertEqual(self.run_it("--", "tool", str(self.out), "0", DB_HOST="the caller's"),
                         (0, b"", ""))
        self.assertEqual(self.told()["names"]["DB_HOST"], "the caller's")

    def test_a_value_comes_to_the_program_byte_for_byte(self):
        """Also where the caller's system writes text in an encoding that lacks its characters."""
        self.keep("QUERY", VALUE)
        for more in ({}, {} if files.WINDOWS else {"LC_ALL": "C", "PYTHONUTF8": "0",
                                                   "PYTHONCOERCECLOCALE": "0"}):
            self.assertEqual(self.run_it("--env", "dev", "--", "tool", str(self.out), "0", **more),
                             (0, b"", ""))
            self.assertEqual(self.told()["names"]["QUERY"], VALUE)

    def test_run_finds_the_program_on_the_path_that_it_hands_over(self):
        self.tool(place="second")
        self.tool("other")
        words = ("tool", str(self.out), "0")
        self.assertEqual(self.run_it("--env", "default", "--", *words), (0, b"", ""))
        self.assertEqual(self.told()["place"], "first")
        # On Windows the name of this variable has other capitals in most places.
        self.keep("Path" if files.WINDOWS else "PATH", str(self.tmp / "second"))
        self.assertEqual(self.run_it("--env", "dev", "--", *words), (0, b"", ""))
        self.assertEqual(self.told()["place"], "second")
        self.assertEqual(self.run_it("--env", "dev", "--", "other", str(self.out), "0"),
                         (127, b"", "jobos: no program is called other\n"))
        self.assertFalse(self.out.exists())

    def test_a_program_is_also_named_by_its_path(self):
        path = str(self.tool("named", "elsewhere"))
        for named in (path, path.removesuffix(".cmd")):
            self.assertEqual(self.run_it("--", named, str(self.out), "3"), (3, b"", ""))
        missing = str(self.tmp / "elsewhere" / "missing")
        self.assertEqual(self.run_it("--", missing),
                         (127, b"", f"jobos: no program is called {missing}\n"))

    def test_run_ends_with_127_and_126_and_one_sentence_without_a_path(self):
        self.keep("Path" if files.WINDOWS else "PATH", str(self.tmp / "the-value"))
        there = self.tmp / "the-value"
        there.mkdir()
        (there / ("plain.exe" if files.WINDOWS else "plain")).write_text("no program")
        self.assertEqual(self.run_it("--env", "dev", "--", "missing"),
                         (127, b"", "jobos: no program is called missing\n"))
        code, out, err = self.run_it("--env", "dev", "--", "plain")
        self.assertEqual((code, out), (126, b""))
        self.assertRegex(err, r"^jobos: plain could not be started: \S.*\n$")
        self.assertNotIn("the-value", err)

    @unittest.skipUnless(files.WINDOWS, "a name has no case and a program an ending there alone")
    def test_windows_takes_a_name_in_other_capitals_for_the_same_and_the_endings_of_the_job(self):
        self.keep("Db_Host", "of the job")
        words = ("--env", "dev", "--", "tool", str(self.out))
        self.assertEqual(self.run_it(*words, "0", DB_HOST="left over"), (0, b"", ""))
        self.assertEqual(self.told()["names"]["DB_HOST"], "of the job")
        self.keep("PathExt", ".EXE")
        self.assertEqual(self.run_it(*words, "0"),
                         (127, b"", "jobos: no program is called tool\n"))
        self.keep("PathExt", ".EXE;.CMD")
        self.assertEqual(self.run_it(*words, "4"), (4, b"", ""))

    @unittest.skipIf(files.WINDOWS, "a script is started by its first line and its mode elsewhere")
    def test_what_the_system_says_of_a_program_that_is_there_and_does_not_start(self):
        orphan = self.bin / "orphan"
        orphan.write_text("#!/nowhere/at/all\n")
        orphan.chmod(0o755)
        self.assertEqual(self.run_it("--", "orphan"), (126, b"", (
            f"jobos: orphan could not be started: {os.strerror(errno.ENOENT)}\n")))
        (self.bin / "plain").write_text("#!/bin/sh\n")
        for named in ("plain", os.path.relpath(self.bin / "plain", ROOT)):
            self.assertEqual(self.run_it("--", named), (126, b"", (
                f"jobos: {named} could not be started: {os.strerror(errno.EACCES)}\n")))
        closed = self.tmp / "closed"
        closed.mkdir()
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.assertEqual(self.run_it("--", "missing", path=f"{closed}{os.pathsep}{self.bin}"),
                         (127, b"", "jobos: no program is called missing\n"),
                         "a directory that nobody may look into has no program of that name")

    @unittest.skipIf(files.WINDOWS, "there no process becomes another one")
    def test_the_command_becomes_the_program_so_signals_and_the_status_are_its_own(self):
        started = subprocess.Popen(
            [sys.executable, "-B", "-m", "jobos", "server", "env", "run", "acme", "--", "tool",
             str(self.out), "5"], cwd=ROOT, env={**os.environ, "PATH": str(self.bin)})
        self.assertEqual(started.wait(120), 5)
        self.assertEqual(self.told()["process"], started.pid)
        (self.bin / "ends").write_text(f'#!/bin/sh\nkill -PIPE $$\necho alive > "{self.out}"\n')
        (self.bin / "ends").chmod(0o755)
        self.assertEqual(self.run_it("--", "ends"), (-signal.SIGPIPE, b"", ""))

    def test_what_is_not_there_starts_no_program(self):
        self.keep("DB_HOST", "one")
        for words, says in ((("--env", "prdo"), "acme has no environment prdo; it has default and "
                                                "dev"),
                            (("--env", "Dev"), "acme has no environment Dev; it has default and "
                                               "dev")):
            self.assertEqual(self.run_it(*words, "--", "tool", str(self.out), "0"),
                             (1, b"", f"jobos: {says}\n"))
        self.assertFalse(self.out.exists())
        self.assertEqual(self.refused("run", "nowhere", "--", "tool"),
                         NOWHERE)

    def test_what_stands_in_front_of_the_two_hyphens_is_the_commands_and_is_not_repeated(self):
        for words in (("acme",), ("acme", "--"), ("acme", "--", ""), ("--", "tool"),
                      ("acme", "tool", "-x"), ("acme", "hidden=in-this", "--", "tool"),
                      ("acme", "--env", "--", "tool")):
            with self.subTest(words=words):
                code, out, err = self.run_command("run", *words)
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("in-this", err)
                self.assertEqual(err, (
                    "usage: jobos server env run [-h] [--env ENVIRONMENT] job\n"
                    "                            -- PROGRAM [ARGUMENT ...]\n"
                    "jobos server env run: error: this takes a job and the options above, then "
                    "`--`, and behind it the program to start with everything that it is given. A "
                    "variable is set with `jobos server env set`\n"))

    @unittest.skipIf(files.WINDOWS, "there no process becomes another one")
    def test_the_records_are_closed_and_the_signals_heeded_when_the_program_starts(self):
        """Python ignores two signals, and a program takes over what is ignored. The records are
        opened twice: for the job that is meant, and for its variables."""
        self.restore_signals()
        events, close = [], Store.close

        def closed(store):
            events.append("closed")
            close(store)

        def started(*_):
            events.extend(map(signal.getsignal, (signal.SIGPIPE, signal.SIGXFSZ)))
            sys.exit(0)
        with mock.patch.object(Store, "close", closed), \
                mock.patch.object(self, "become", started):
            self.run_command("run", "acme", "--", "tool")
        self.assertEqual(events, ["closed", "closed", signal.SIG_DFL, signal.SIG_DFL])


class RunOnWindows(CommandCase):
    """The way of `run` on Windows, held on every system: there no process can become another one,
    a program is looked for by the endings of its name, and names of variables have no case."""

    def setUp(self):
        super().setUp()
        self.started, self.ends = [], [0]
        self.enterContext(self.windows(True))
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.tmp), "PATHEXT": os.pathsep.join((".COM", ".EXE", ".CMD"))}))

    def popen(self, words, env):
        self.started.append((words, env))
        waits = iter(self.ends)

        def wait():
            ended = next(waits)
            if isinstance(ended, BaseException):
                raise ended
            return ended
        return mock.Mock(wait=wait)

    def file_at(self, *name):
        path = self.tmp.joinpath(*name)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"")
        return str(path)

    def run_it(self, *words):
        return self.run_command("run", "acme", *words)

    def found(self, name):
        """The file that is started under this name, None where none is."""
        self.started.clear()
        code, out, err = self.run_it("--env", "dev", "--", name, "-x", "a b")
        if not self.started:
            self.assertEqual((code, out, err), (127, "", f"jobos: no program is called {name}\n"))
            return None
        self.assertEqual((code, out, err), (0, "", ""))
        [(words, _)] = self.started
        self.assertEqual(words[1:], ["-x", "a b"])
        self.assertIsNotNone(words[0], "what is not found is not started")
        return words[0]

    def test_a_name_is_looked_for_with_the_endings_of_a_program(self):
        self.keep("DB_HOST", "one")
        exe, cmd = self.file_at("both.EXE"), self.file_at("both.CMD")
        small = self.file_at("small.cmd")
        for longer in ("both.CMD.EXE", "small.cmd.EXE"):
            self.file_at(longer)
        self.assertEqual([self.found(name) for name in ("both", "both.CMD", "small.cmd")],
                         [exe, cmd, small])
        self.assertEqual(self.found("python3.11"), None)
        dotted, bare = self.file_at("python3.11.EXE"), self.file_at("bare")
        script = self.file_at("script.py")
        (self.tmp / "folder.EXE").mkdir()
        self.assertEqual(self.found("python3.11"), dotted)
        self.assertEqual(self.found("script.py"), script, "which Windows says something of")
        self.assertEqual(self.found("bare"), None, "a file without an ending is no program")
        self.assertEqual(self.found("folder"), None)
        self.assertEqual((self.found(bare), self.found(exe.removesuffix(".EXE"))), (None, exe))
        for place in (("own",), ("own", "deep")):
            self.file_at(*place, "tool.EXE")
        with contextlib.chdir(self.tmp / "own"):
            for named in ("deep/tool", "./deep/tool.EXE", os.path.join("deep", "tool")):
                self.assertEqual(self.found(named), os.path.abspath(
                    os.path.join("deep", "tool.EXE")), "a path is not looked for on the PATH")

    def test_the_path_and_the_endings_are_those_that_the_program_will_have(self):
        self.keep("Path", os.pathsep.join(("", str(self.tmp / "own"), str(self.tmp / "later"))))
        self.keep("PathExt", os.pathsep.join((".RUN", ".exe", "")))
        self.file_at("tool.EXE")
        later, own = self.file_at("later", "tool.exe"), self.file_at("own", "tool.RUN")
        self.assertEqual(self.found("tool"), own)
        os.unlink(own)
        self.assertEqual(self.found("tool"), later)
        self.file_at("caller", "here.exe")
        with contextlib.chdir(self.tmp / "caller"):
            self.assertIsNone(self.found("here"), "an empty entry is no directory")
        self.assertEqual(self.found("missing"), None)
        with mock.patch.dict(os.environ):
            del os.environ["PATHEXT"]
            self.kept.remove("acme", "dev", "PathExt", "page",
                             self.kept.value("acme", "dev", "PathExt")[1])
            usual = self.file_at("own", "usual.CMD")
            self.assertEqual(self.found("usual"), usual, "the usual endings where none are named")

    def test_the_jobs_variable_takes_the_place_of_every_one_with_the_same_letters(self):
        self.file_at("tool.EXE")
        self.keep("Db_Host", "of the job")
        with mock.patch.dict(os.environ, {"DB_HOST": "left over", "KEPT": "one"}):
            self.assertEqual(self.run_it("--env", "dev", "--", "tool"), (0, "", ""))
        [(_, environment)] = self.started
        self.assertEqual({name: value for name, value in environment.items()
                          if name.upper() in ("DB_HOST", "KEPT")},
                         {"Db_Host": "of the job", "KEPT": "one"})

    def test_ctrl_c_is_passed_over_and_the_status_is_the_programs(self):
        self.file_at("tool.EXE")
        for ends, code in (([5], 5), ([KeyboardInterrupt(), KeyboardInterrupt(), 0], 0),
                           ([KeyboardInterrupt(), 0xC000013A], 0xC000013A - 2 ** 32),
                           ([2 ** 31 - 1], 2 ** 31 - 1), ([2 ** 31], -2 ** 31), ([-1], -1)):
            self.ends = ends
            self.assertEqual(self.run_it("--", "tool"), (code, "", ""))

    def test_what_windows_says_of_a_file_that_is_no_program(self):
        path = self.file_at("the-value", "tool.EXE")
        self.keep("PATH", str(self.tmp / "the-value"))
        error = OSError(errno.ENOEXEC, "%1 is not a valid Win32 application", path)
        with mock.patch.object(self, "popen", side_effect=error):
            self.assertEqual(self.run_it("--env", "dev", "--", "tool"), (126, "", (
                "jobos: tool could not be started: %1 is not a valid Win32 application\n")))


class Help(CommandCase):
    WHO = ("These can read a value: every program that runs under your account, and so an agent "
           "that has a terminal or can read files; whoever holds the owner token of this server, "
           "which a pass of a package that you installed is given; a program that you start with "
           "`run`, and what that program starts itself; and an administrator of the computer. A "
           "copy of the records holds the values too: a backup, a snapshot of the disk. So does a "
           "recording of a screen on which a value was shown.")
    AGENT = ("What an agent reads goes to the provider of its model. JobOS gives the agent no tool "
             "that reads a value. That is a rule of its tools and no wall.")
    USE = ("To have a tool use a value without putting it into a command or into a request to a "
           "model, start it with `jobos server env run acme --env dev -- PROGRAM`. An agent can be "
           "told to use this line. It sees what the program prints: a program that prints its "
           "environment shows the values to the agent too. `run` isolates nothing.")

    def paragraphs(self, *words):
        return [" ".join(part.split()) for part in self.printed(*words, "--help").split("\n\n")]

    def test_the_help_says_who_can_read_a_value_and_that_run_isolates_nothing(self):
        self.assertEqual(self.paragraphs()[1:4], [self.WHO, self.AGENT, self.USE])
        self.assertEqual(self.paragraphs("run")[1], self.USE)

    def test_the_help_of_set_says_how_long_a_value_can_be_that_is_typed_and_why(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}):
            self.assertEqual(self.paragraphs("set")[1], (
                "On Linux and macOS a value of up to 512 bytes can be typed or pasted, and a "
                "longer one goes in with --file. A terminal there hands over only part of a long "
                "line without a word: 4,095 bytes on Linux and 1,023 on macOS. On macOS it takes "
                "no key any more, not even Enter, once a line has 1,024 bytes, until a character "
                "is deleted or the question is ended with Ctrl-C."))

    def test_no_line_of_the_help_is_wider_than_a_terminal(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}):
            for words in ((), *((name,) for name in ("list", "get", "set", "unset", "import",
                                                     "dotenv", "run"))):
                for line in self.printed(*words, "--help").splitlines():
                    self.assertLessEqual(len(line), 80, line)


class Closing(Failing):
    """A connection whose disk fails, as `tests.test_server_tasks.Failing` has it, and that a
    command closes."""

    def close(self):
        self.connection.close()


class NoValueAnywhere(CommandCase):
    """A value goes through every command, also with each fault that a command can meet, and is
    looked for in all that is printed and logged and in the record of changes."""

    HELD = "the-value-that-is-looked-for"

    def setUp(self):
        super().setUp()
        self.restore_signals()
        self.become = lambda *_: sys.exit(0)
        self.popen = lambda *_, **__: mock.Mock(wait=lambda: 0)
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / ("tool.EXE" if files.WINDOWS else "tool")).write_bytes(b"")
        self.enterContext(mock.patch.dict(os.environ, {"PATH": str(self.tmp / "bin")}))
        self.given = self.file(f"{self.HELD}, from a file\n")
        self.lines = self.file(f"QUERY={self.HELD}\nDB_HOST={self.HELD}, imported\n", "lines")
        self.bad = [self.file(content, f"bad-{number}") for number, content in enumerate((
            f"{self.HELD}\u00e9".encode("latin-1"), self.HELD * 1000, f"{self.HELD}\0",
            f"QUERY={self.HELD}\n{self.HELD}\n", f"QUERY={self.HELD}\0\n",
            f"db_host={self.HELD}\n"))]

    def commands(self):
        """Every command, in the forms that take a value or could show one: its words, and what is
        given to it besides."""
        yield ("list", "acme"), {}
        yield ("list", "acme", "dev"), {}
        yield ("list", "acme", "--json"), {}
        yield ("list", "acme", "dev", "--json"), {}
        for more in ({"typed": "y\n"}, {"typed": "n\n"}, {"typed": ""}):
            yield ("set", "acme", "DB_HOST", "--env", "dev"), {"hidden": f"{self.HELD}, typed",
                                                                 **more}
        broken = UnicodeDecodeError("utf-8", f"{self.HELD}\u00e9".encode("latin-1"),
                                    len(self.HELD), len(self.HELD) + 1, "unexpected end of data")
        yield ("set", "acme", "DB_HOST", "--env", "dev"), {"typed": "", "hidden": broken}
        for words in (("set", "acme", "DB_HOST"), ("list", "acme", "dev"),
                      ("get", "acme", "DB_HOST"), ("unset", "acme", "DB_HOST"),
                      ("import", "acme", self.lines), ("dotenv", "acme"), ("run", "acme"), ()):
            yield (*words, self.HELD), {}
            yield (*words, f"--value={self.HELD}"), {}
        for name in ("get", "set", "unset"):
            yield (name, "acme", f"DB_HOST={self.HELD}"), {}
            yield (name, "DB_HOST", self.HELD), {}
        for words in (("get", "acme", "DB_HOST"), ("set", "acme", "DB_HOST"), ("list", "acme"),
                      ("unset", "acme", "DB_HOST"), ("import", "acme", self.lines),
                      ("dotenv", "acme"), ("run", "acme")):
            yield (*words, *(("--env",) if words[0] != "list" else ()), f"DB_HOST={self.HELD}",
                   *(("--", "tool") if words[0] == "run" else ())), {}
        yield ("set", "acme", "db_host", "--env", "dev", "--file", self.given), {}
        yield ("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--description", "a host",
               "--file", self.given), {}
        yield ("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file", "-"), {
            "typed": f"{self.HELD}\nsecond"}
        for words in (("import", "acme", self.lines, "--env", "dev"),
                      ("import", "acme", "-", "--env", "stage")):
            for more in ((), ("--dry-run",), ("--replace",)):
                yield (*words, *more), {"stdin": Path(self.lines).read_bytes()}
        for path in self.bad:
            yield ("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file", path), {}
            yield ("import", "acme", path, "--env", "dev", "--replace"), {}
        for name in ("get", "dotenv", "run"):
            for environment in ("dev", "default", "prdo"):
                yield ({"get": ("get", "acme", "DB_HOST"), "dotenv": ("dotenv", "acme"),
                        "run": ("run", "acme")}[name] + ("--env", environment)
                       + (("--", "tool") if name == "run" else ())), {}
        yield ("run", "acme", "--", "missing"), {}
        yield ("run", "acme", f"DB_HOST={self.HELD}", "--", "tool"), {}
        yield ("unset", "acme", "DB_HOST", "--env", "dev"), {"typed": "y\n"}
        yield ("unset", "acme", "QUERY", "--env", "stage", "--yes"), {}

    def faults(self):
        """What fails in the middle of a command: the disk at each kind of statement, the closing
        of the files, the start of a program, and the code itself."""
        yield contextlib.nullcontext()
        for text in ("BEGIN", "FROM variables", "INTO variables", "INTO changes", "COMMIT",
                     "wal_checkpoint", "meta"):
            def opened(path, text=text):
                store = Store(path)
                store._connection = Closing(store._connection, text)
                return store
            yield mock.patch.object(variables_cli, "Store", opened)
        yield mock.patch.object(changes, "made", side_effect=KeyError("a fault"))
        yield mock.patch.object(variables.Variables, "_renew", side_effect=ValueError("a fault"))
        refused = PermissionError(errno.EPERM, "Not permitted", str(self.path))
        yield mock.patch.object(variables.Variables, "_close_to_others", side_effect=refused)
        path = str(self.tmp / self.HELD / "tool")
        for error in (PermissionError(errno.EACCES, "Permission denied", path),
                      FileNotFoundError(errno.ENOENT, "No such file or directory", path)):
            yield mock.patch.multiple(self, become=mock.Mock(side_effect=error),
                                      popen=mock.Mock(side_effect=error))

    def test_the_list_the_record_of_changes_the_log_and_every_refusal_hold_no_value(self):
        logged, seen = io.StringIO(), {}
        root, handler = logging.getLogger(), logging.StreamHandler(logged)
        handler.setLevel(logging.DEBUG)
        root.addHandler(handler)
        self.addCleanup(root.removeHandler, handler)
        for fault in self.faults():
            self.keep("DB_HOST", f"{self.HELD}, the first")
            self.keep("QUERY", self.HELD, "stage")
            self.keep("PLAIN", self.HELD, "default")
            with fault:
                for words, more in self.commands():
                    try:
                        code, out, err = self.run_command(*words, **more)
                    except Exception:       # the code itself failed: Python prints this
                        code, out, err = "traceback", "", traceback.format_exc()
                    seen.setdefault(words[0], set()).add(code)
                    if words[0] not in ("get", "dotenv"):
                        self.assertNotIn(self.HELD, out, words)
                    self.assertNotIn(self.HELD, err, words)
        self.assertNotIn(self.HELD, logged.getvalue())
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            lines = raw.execute("SELECT * FROM changes").fetchall()
        self.assertGreater(len(lines), 20)
        self.assertNotIn(self.HELD, str(lines))
        for name in ("list", "set", "unset", "import", "get", "dotenv", "run"):
            self.assertLessEqual({0, 1}, seen[name], f"{name} did well and was refused")
        self.assertLessEqual({2, 126, 127}, seen["set"] | seen["run"])
        self.assertIn("traceback", seen["set"])

    def test_a_value_that_is_asked_for_is_found(self):
        """So the search above finds one where there is one."""
        self.keep("DB_HOST", self.HELD)
        self.assertIn(self.HELD, self.printed("get", "acme", "DB_HOST", "--env", "dev"))
        self.assertIn(self.HELD, self.printed("dotenv", "acme", "--env", "dev"))


class News(CommandCase):
    """What a command tells once behind its own line."""

    def changes(self):
        """The commands that change a value, each with its own line."""
        yield ("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file",
               self.file("two")), "Changed dev/DB_HOST."
        yield ("unset", "acme", "DB_HOST", "--env", "dev", "--yes"), "Removed dev/DB_HOST."
        yield ("import", "acme", self.file("DB_HOST=two", "lines"), "--env", "dev",
               "--replace"), "Changed in dev: DB_HOST."

    @unittest.skipIf(files.WINDOWS, "Windows has no modes of files")
    def test_a_directory_that_was_open_to_others_is_told_once(self):
        os.chmod(self.path.parent, 0o755)
        words = ("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file", self.file("one"))
        self.assertEqual(self.printed(*words),
                         f"Added dev/DB_HOST.\nThe environment dev is new.\n{NARROWED}\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.path.parent).st_mode), 0o700)
        for value in ("two", "three"):
            self.file(value)
            self.assertEqual(self.printed(*words), "Changed dev/DB_HOST.\n")
        os.chmod(self.path.parent, 0o755)
        self.assertEqual(self.printed("import", "acme", self.file("DB_NAME='one'")), (
            "Added to default: DB_NAME.\n"
            "1 value stands in quotes, and the quotes are part of it: DB_NAME\n"
            f"{NARROWED}\n"))

    @unittest.skipIf(files.WINDOWS, "Windows has no modes of files")
    def test_where_the_files_cannot_be_closed_no_value_is_set_and_one_can_be_removed(self):
        self.keep("DB_HOST", "one")
        os.chmod(self.path.parent, 0o755)
        with mock.patch.object(os, "chmod"):
            self.assertEqual(
                self.refused("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file",
                             self.file("two")),
                f"{self.path.parent} cannot be used: other accounts of this computer can use it "
                "too, and the disk keeps no rights of files")
            self.assertEqual(self.printed("unset", "acme", "DB_HOST", "--env", "dev", "--yes"),
                             "Removed dev/DB_HOST.\n")

    def test_a_log_that_could_not_be_emptied_is_told_by_the_command_that_took_a_value_away(self):
        for words, own in self.changes():
            self.keep("DB_HOST", "one")
            with self.read_meanwhile():
                self.assertEqual(self.printed(*words), f"{own}\n{UNSETTLED}\n")
            self.assertEqual(self.printed("list", "acme").splitlines()[-1], UNSETTLED)
            self.assertTrue(self.store.settle())

    def test_nothing_else_is_told_where_there_is_no_news(self):
        for words, own in self.changes():
            self.keep("DB_HOST", "one")
            self.assertEqual(self.printed(*words), f"{own}\n")

    def test_a_command_that_changes_nothing_has_no_news(self):
        """The log can still hold what an earlier one took away, which `list` tells."""
        self.keep("DB_HOST", "one")
        with self.read_meanwhile():
            self.printed("set", "acme", "DB_HOST", "--env", "dev", "--replace", "--file",
                         self.file("two"))
            self.assertTrue(self.store.unsettled())
            for words, own in (
                    (("set", "acme", "DB_HOST", "--env", "dev", "--file", self.file("two")),
                     "dev/DB_HOST was like this already, so nothing was changed."),
                    (("import", "acme", self.file("DB_HOST=two", "same"), "--env", "dev"),
                     "Left as it is in dev: DB_HOST."),
                    (("import", "acme", self.file("DB_HOST=three", "other"), "--env", "dev",
                      "--dry-run", "--replace"), "Would be changed in dev: DB_HOST.")):
                self.assertEqual(self.printed(*words), f"{own}\n")


@unittest.skipIf(files.WINDOWS, "there no program is given a pseudo-terminal")
class AtATerminal(CommandCase):
    """The command with a person before it: its input and its output are a pseudo-terminal."""

    WAIT = 120      # seconds, for whatever a program is waited for here

    def open(self, *words):
        import pty
        ours, its = pty.openpty()

        def takes_the_terminal():
            import fcntl
            import termios
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        self.shown, self.terminal = "", ours
        self.started = subprocess.Popen(
            [sys.executable, "-B", "-m", "jobos", "server", "env", *words], cwd=ROOT, stdin=its,
            stdout=its, stderr=its, preexec_fn=takes_the_terminal)
        os.close(its)
        # They run from the last to the first. On macOS a program that began its session does not
        # finish ending, killed or not, while its terminal holds something that nobody has read:
        # so the terminal is closed before the program is waited for.
        self.addCleanup(self.started.wait, self.WAIT)
        self.addCleanup(os.close, ours)
        self.addCleanup(self.started.kill)

    def read(self):
        """Add what the terminal shows to `shown`. Returns the bytes that came: `b""` once the
        program has closed the terminal, `None` where nothing came within a tenth of a second."""
        if not select.select([self.terminal], [], [], 0.1)[0]:
            return None
        try:
            came = os.read(self.terminal, 65536)
        except OSError:         # what Linux says when the program has ended
            came = b""
        self.shown += came.decode("utf-8", "replace").replace("\r\n", "\n")
        return came

    def until(self, text):
        """Read what the terminal shows until `text` stands there."""
        until = time.monotonic() + self.WAIT
        while text not in self.shown:
            self.assertLess(time.monotonic(), until, f"no {text!r}")
            self.assertNotEqual(self.read(), b"", f"it ended without {text!r}")

    def ends(self):
        """Read on until the program has ended, as the window of a terminal does, and return its
        status."""
        until = time.monotonic() + self.WAIT
        while (came := self.read()) or (came is None and self.started.poll() is None):
            self.assertLess(time.monotonic(), until, "it does not end")
        return self.started.wait(max(0, until - time.monotonic()))

    def types(self, text):
        data = text.encode("utf-8")
        while data:
            self.assertTrue(select.select([], [self.terminal], [], self.WAIT)[1],
                            "it takes no key")
            data = data[os.write(self.terminal, data[:512]):]

    def test_a_value_that_is_typed_is_shown_nowhere(self):
        self.keep("DB_HOST", "one")
        value = f"the-value {SCRIPTS} #1"
        self.open("set", "acme", "DB_HOST", "--env", "dev")
        self.until(ASKS.format("DB_HOST"))
        self.types(value + "\n")
        self.until("[y/N] ")
        self.types("y\n")
        self.until("Changed dev/DB_HOST.\n")
        self.assertEqual(self.ends(), 0)
        self.assertEqual(self.held(), (value, ""))
        for part in ("the-value", SCRIPTS[0], "#1"):
            self.assertNotIn(part, self.shown)

    def test_a_long_line_is_not_cut_without_a_word(self):
        self.open("set", "acme", "DB_HOST", "--env", "dev")
        self.until(ASKS.format("DB_HOST"))
        self.types("x" * 5_000 + "\n")
        if sys.platform == "darwin":
            # There a line that is full takes no key, Enter neither, until a character is deleted.
            import termios
            self.types(termios.tcgetattr(self.terminal)[6][termios.VERASE].decode() + "\n")
        self.until("--file\n")
        self.assertEqual(self.ends(), 1)
        self.assertIn("jobos: a value of more than 512 bytes cannot be typed or pasted here",
                      self.shown.replace("\n", " ").replace("  ", " "))
        self.assertNotIn("xxx", self.shown)
        self.assertIsNone(self.held())

    def test_ctrl_c_is_for_the_program_that_run_started(self):
        self.tool("waits", text=WAITS)
        for words, status in ((("heeds",), 9), ((), -signal.SIGINT)):
            with mock.patch.dict(os.environ, {"PATH": str(self.tmp / "first")}):
                self.open("run", "acme", "--", "waits", *words)
            self.until("here\n")
            self.types("\x03")
            self.assertEqual(self.ends(), status)


class Get(CommandCase):
    def test_it_asks_default_too_and_what_neither_has_is_refused(self):
        self.keep("LOG_LEVEL", "info", "default")
        self.keep("LOG_LEVEL", "")
        self.keep("API_URL", "http://192.0.2.7", "default")
        self.keep("DB_HOST", "192.0.2.7")
        for words, value in ((("LOG_LEVEL",), "info"), (("LOG_LEVEL", "--env", "dev"), ""),
                             (("API_URL", "--env", "dev"), "http://192.0.2.7"),
                             (("DB_HOST", "--env", "dev"), "192.0.2.7")):
            self.assertEqual(self.printed("get", "acme", *words), value + "\n")
        for words, says in (
                (("DB_HOST",), "acme has no variable DB_HOST in default"),
                (("DB_NAME", "--env", "dev"), "acme has no variable DB_NAME in dev"),
                (("API_URL", "--env", "prdo"),
                 "acme has no environment prdo; it has default and dev")):
            self.assertEqual(self.refused("get", "acme", *words), says)
        self.assertEqual(self.refused("get", "nowhere", "API_URL"),
                         NOWHERE)

    def test_it_writes_the_value_and_one_line_feed_whatever_the_output_is(self):
        """As on Windows, where Python opens an output in an encoding that lacks most characters
        and ends a line with two."""
        self.keep("QUERY", VALUE)
        for encoding, newline in (("cp1252", "\r\n"), ("ascii", "\r\n"), ("utf-8", "\n")):
            with self.subTest(encoding=encoding):
                out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline=newline)
                self.assertEqual(self.printed("get", "acme", "QUERY", "--env", "dev", out=out),
                                 VALUE + "\n")

    def test_the_program_writes_it_byte_for_byte_into_a_pipe_and_into_a_file(self):
        self.keep("QUERY", VALUE)
        for more in ({}, {"PYTHONIOENCODING": "ascii"}):
            words = ("get", "acme", "QUERY", "--env", "dev")
            piped = self.program(*words, stdout=subprocess.PIPE, env={**os.environ, **more})
            with open(self.tmp / "value", "wb") as out:
                filed = self.program(*words, stdout=out, env={**os.environ, **more})
            self.assertEqual((piped.returncode, piped.stderr, filed.returncode, filed.stderr),
                             (0, b"", 0, b""))
            for written in (piped.stdout, (self.tmp / "value").read_bytes()):
                self.assertEqual(written, VALUE.encode("utf-8") + b"\n")


if __name__ == "__main__":
    unittest.main()
