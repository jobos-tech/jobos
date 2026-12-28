"""`jobos server env`, run as a person runs it, on a server's records in a temporary place: what
each command prints, what it writes into the records and what it refuses. The rules are those of
`jobos.server.variables`, which `tests.test_variables` holds."""

import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run, variables
from jobos.server.store import Store
from tests.test_variables import SCRIPTS, VALUE

ROOT = Path(__file__).resolve().parents[1]

UNSETTLED = ("A value that was replaced or removed can still be read in the files of the records, "
             "because another program had them open. JobOS tries again at the next change of a "
             "value, at the next deletion and when the server next starts.")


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

    def run_command(self, *words, out=None):
        """Run `jobos server env ...`. Returns the status, what it printed, and what it said on
        stderr. `out` is a standard output of another kind than one that takes UTF-8."""
        out = out or io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(["server", "env", *words])
            except SystemExit as stop:      # argparse ends so, for wrong usage and for help
                code = stop.code
            out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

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
        self.assertEqual(self.printed("list", "acme"), "Default, no variables\n")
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
