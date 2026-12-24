"""`jobos server` on records that SQLite refuses or fails on."""

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import cli as server_cli
from jobos.server import run
from jobos.server.store import Store


class CommandCase(unittest.TestCase):
    """The commands of `jobos server`, run in this process on records in a temporary
    place."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.out = Path(tmp.name) / "out"
        self.out.mkdir()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.records = run.store_path(paths.prepare(paths.dirs()))

    def run_command(self, *words):
        """The exit status of `jobos` with these words, what it printed and what it
        complained of. A command that ends with an exception fails the test."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.out), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(words))
            except Exception as error:
                self.fail(f"jobos {' '.join(words)} ended with {error!r}")
        return code, out.getvalue(), err.getvalue()


class RecordsThatFail(CommandCase):
    def test_records_that_are_no_database_end_a_command_with_one_line(self):
        written = bytes(range(100))
        self.records.write_bytes(written)
        raw = sqlite3.connect(self.records)
        try:
            with self.assertRaises(sqlite3.DatabaseError) as plain:
                raw.execute("PRAGMA journal_mode = WAL")
        finally:
            raw.close()
        for words in (("server", "job", "list"), ("server", "job", "add", "acme"),
                      ("server", "timeline", "acme"), ("server", "meetings", "acme")):
            with self.subTest(words=words):
                code, out, err = self.run_command(*words)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"jobos: the server's records in {self.records} "
                                      f"cannot be used: {plain.exception}\n")
                self.assertNotIn("Traceback", err)
        self.assertEqual(self.records.read_bytes(), written)

    def test_a_failure_of_sqlite_in_the_middle_of_a_command_is_the_same_one_line(self):
        self.assertEqual(self.run_command("server", "job", "add", "acme")[0], 0)
        full = sqlite3.OperationalError("database or disk is full")
        closed = []

        class Records(Store):
            def jobs(self):
                raise full

            def add_job(self, slug, name=None):
                raise full

            def close(self):
                closed.append(self)
                super().close()

        with mock.patch.object(server_cli, "Store", Records):
            for words in (("server", "job", "list"), ("server", "job", "add", "globex")):
                with self.subTest(words=words):
                    code, out, err = self.run_command(*words)
                    self.assertEqual((code, out), (1, ""))
                    self.assertEqual(err, f"jobos: the server's records in {self.records} "
                                          "cannot be used: database or disk is full\n")
        self.assertEqual(len(closed), 2, "each command closed the records it had opened")


if __name__ == "__main__":
    unittest.main()
