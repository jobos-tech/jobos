"""`jobos server env`, run as a person runs it, on a server's records in a temporary place: what
each command prints, what it writes into the records and what it refuses. The rules are those of
`jobos.server.variables`, which `tests.test_variables` holds."""

import contextlib
import errno
import getpass
import io
import json
import os
import select
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

from jobos import cli, files, paths
from jobos.server import run, variables, variables_cli
from jobos.server.store import Store
from tests.test_variables import SCRIPTS, VALUE
from tests.test_variables_file import NAMES, without_quotes

ROOT = Path(__file__).resolve().parents[1]

MARK = "\ufeff"
"""The byte order mark that editors and shells on Windows put in front of a text in UTF-8."""

ASKS = "Value of {} (it is not shown while you type): "
REPLACES = ("dev/DB_HOST has a value already. Put the new one in its place? The old one is gone "
            "then. [y/N] ")
REMOVES = ("Remove dev/DB_HOST? The tools that read it no longer get it, and it cannot be brought "
           "back. [y/N] ")
NARROWED = ("Other accounts of this computer could read the directory of the records. It is closed "
            "to them now, because values lie in it.")
UNSETTLED = ("A value that was replaced or removed can still be read in the files of the records, "
             "because another program had them open. JobOS tries again at the next change of a "
             "value, at the next deletion and when the server next starts.")


class Keyboard(io.TextIOWrapper):
    """A standard input at which somebody types."""

    def isatty(self):
        return True


class CommandCase(unittest.TestCase):
    """The directories of a server in a temporary place, with the jobs `acme` and `globex`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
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

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", given), \
                mock.patch.object(getpass, "getpass", question):
            try:
                code = cli.main(["server", "env", *words])
            except SystemExit as stop:      # argparse ends so, for wrong usage and for help
                code = stop.code
            out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

    def windows(self, there):
        """Have the commands take this system for Windows, or not. The records go by the real one:
        there are no modes of files on Windows, whatever a test says."""
        return mock.patch.object(variables_cli, "files", mock.Mock(WINDOWS=there))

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
        self.assertEqual(self.refused("list", "nowhere"), "there is no job called nowhere")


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
        for name in ("get", "unset", "set"):
            code, out, err = self.run_command(name, "acme", "DB_HOST=hidden-in-this", typed="")
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("idden", err)
            self.assertIn(f"jobos server env {name}: error: ", err)
        for words in (("hidden-in-this",), ("--replace=hidden-in-this",), ("-x-hidden-in-this",),
                      ("--", "hidden-in-this"), ("--value", "hidden-in-this"),
                      ("--env", "dev", "hidden-in-this", "--replace")):
            with self.subTest(words=words):
                before = self.rows()
                code, out, err = self.run_command("set", "acme", "DB_HOST", *words, typed="")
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

    def test_a_name_that_breaks_a_rule_is_refused_before_the_value_is_asked_for(self):
        for words, says in ((("3DB",), "3DB is no name for a variable: "),
                            (("DB_HOST", "--env", "Dev"), "Dev is no name for an environment: ")):
            said = self.refused("set", "acme", *words, typed="")
            self.assertEqual((said[:len(says)], self.asked), (says, []))
        self.assertEqual(self.refused("set", "nowhere", "DB_HOST", typed=""),
                         "there is no job called nowhere")
        self.keep("DB_HOST", "one")
        self.assertEqual(self.refused("set", "acme", "db_host", typed="", hidden="two"),
                         "db_host differs from DB_HOST in dev by its capitals alone, and Windows "
                         "takes the two for one")

    def test_a_value_that_a_terminal_may_have_cut_is_refused(self):
        """Linux hands over 4,095 bytes of a line and drops the rest of it without a word."""
        cut = ("the terminal may not have handed over the whole value, because it takes no more "
               "than 4,095 bytes of a line: put the value into a file and name that with --file")
        with self.windows(False):
            for value in ("x" * 4_095, "\u4e2d" * 1_365, "x" * 5_000):
                self.assertEqual(self.refused("set", "acme", "DB_HOST", typed="", hidden=value),
                                 cut)
            for value in ("x" * 4_094, "\u4e2d" * 1_364 + "x"):
                self.printed("set", "acme", "DB_HOST", "--replace", typed="", hidden=value)
                self.assertEqual(self.held(environment="default")[0], value)
        with self.windows(True):
            self.printed("set", "acme", "DB_HOST", "--replace", typed="", hidden="x" * 12_288)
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
                         "there is no job called nowhere")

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
        self.assertEqual(self.refused("dotenv", "nowhere"), "there is no job called nowhere")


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

    def open(self, *words):
        import pty
        ours, its = pty.openpty()
        self.addCleanup(os.close, ours)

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
        self.addCleanup(self.started.wait)
        self.addCleanup(self.started.kill)

    def until(self, text):
        """Read what the terminal shows until `text` stands there."""
        until = time.monotonic() + 120
        while text not in self.shown:
            self.assertLess(time.monotonic(), until, f"no {text!r}")
            if select.select([self.terminal], [], [], 0.1)[0]:
                try:
                    came = os.read(self.terminal, 65536)
                except OSError:         # what Linux says when the program has ended
                    came = b""
                self.assertTrue(came, f"it ended without {text!r}")
                self.shown += came.decode("utf-8", "replace").replace("\r\n", "\n")

    def types(self, text):
        data = text.encode("utf-8")
        while data:
            select.select([], [self.terminal], [])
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
        self.assertEqual(self.started.wait(120), 0)
        self.assertEqual(self.held(), (value, ""))
        for part in ("the-value", SCRIPTS[0], "#1"):
            self.assertNotIn(part, self.shown)

    def test_a_long_line_is_not_cut_without_a_word(self):
        self.open("set", "acme", "DB_HOST", "--env", "dev")
        self.until(ASKS.format("DB_HOST"))
        if sys.platform == "darwin":
            self.skipTest("a terminal of macOS takes no key any more, Enter neither, once a line "
                          "has 1,024 characters")
        self.types("x" * 5_000 + "\n")
        self.until("--file\n")
        self.assertEqual(self.started.wait(120), 1)
        self.assertIn("jobos: the terminal may not have handed over the whole value",
                      self.shown.replace("\n", " ").replace("  ", " "))
        self.assertNotIn("xxx", self.shown)
        self.assertIsNone(self.held())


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
                         "there is no job called nowhere")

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
