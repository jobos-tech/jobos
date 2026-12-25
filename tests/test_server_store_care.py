"""The server's records where they take care of what can go wrong: the rule for a job's short
name, asked without any records, and a change whose statement fails."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from jobos.server import store as store_module
from jobos.server.store import Store, StoreError

NO_SHORT_NAME = ("a job's short name is lower-case letters, digits and hyphens, at most 63, and "
                 "does not start with a hyphen")
DEVICE = ("a job cannot have the short name {name}: Windows keeps that name for a device, and a "
          "job's recordings are kept in a directory of that name")


class ShortNames(unittest.TestCase):
    """The rule for a job's short name, as it is asked before a job is added."""

    def test_a_short_name_that_no_job_can_have_gets_the_sentence_of_its_refusal(self):
        for slug in ("", "Acme", "-acme", "ac me", "a/b", "..", "a" * 64, "acme\n", "\nacme"):
            with self.subTest(slug=slug):
                self.assertEqual(store_module.bad_slug(slug), NO_SHORT_NAME)
        for slug in ("con", "prn", "aux", "nul", "com1", "com9", "lpt1", "lpt9"):
            with self.subTest(slug=slug):
                self.assertEqual(store_module.bad_slug(slug), DEVICE.format(name=slug))

    def test_nothing_is_said_of_a_short_name_that_a_job_can_have(self):
        for slug in ("console", "acme", "acme-ltd", "3d-shop", "com10", "lpt0", "a" * 63):
            with self.subTest(slug=slug):
                self.assertIsNone(store_module.bad_slug(slug))

    def test_a_job_is_refused_with_that_sentence_and_added_where_there_is_none(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "server.db")
        self.addCleanup(store.close)
        for slug, sentence in (("con", DEVICE.format(name="con")), ("acme\n", NO_SHORT_NAME)):
            with self.subTest(slug=slug):
                with self.assertRaises(StoreError) as caught:
                    store.add_job(slug, "Acme Ltd")
                self.assertEqual((caught.exception.code, str(caught.exception)),
                                 ("bad_slug", sentence))
        self.assertEqual(store.jobs(), [])
        self.assertEqual(store.add_job("console")["slug"], "console")


class Standing:
    """Stands around the connection of a `Store` and runs its statements, but for one that
    begins with words a test names in `instead`: such a statement is answered once by what
    is given for those words, which raises."""

    def __init__(self, connection):
        self.connection = connection
        self.instead = {}       # the first words of a statement: what answers it, once
        self.failed = []        # the statements that SQLite itself refused

    def execute(self, statement, *values):
        for words in list(self.instead):
            if statement.startswith(words):
                self.instead.pop(words)()
        try:
            return self.connection.execute(statement, *values)
        except sqlite3.Error:
            self.failed.append(statement)
            raise

    def close(self):
        self.connection.close()


class Statements(unittest.TestCase):
    """A change whose statement fails inside its transaction. What failed is the caller's to
    see, and every later call uses the same connection, so the transaction of the failed
    change must not stay open on it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "server.db")
        self.addCleanup(self.store.close)
        self.standing = self.store._connection = Standing(self.store._connection)

    def add(self, slug):
        """Add a job. Returns the error that reached the caller, if one did."""
        try:
            self.store.add_job(slug)
        except Exception as error:
            return error
        return None

    def test_a_statement_that_fails_is_rolled_back_and_the_next_change_goes_through(self):
        busy = sqlite3.OperationalError("database is locked")

        def insert():
            raise busy

        self.standing.instead["INSERT INTO jobs"] = insert
        self.assertIs(self.add("acme"), busy, "the error reaches the caller as it was")
        error = self.add("globex")
        self.assertIsNone(error, f"the next change failed: {error}")
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["globex"])
        self.assertEqual(self.standing.failed, [])

    def test_a_rollback_that_fails_as_well_does_not_hide_the_error_of_the_statement(self):
        """SQLite ends a transaction itself where it cannot go on, as on a full disk. The
        rollback that follows the failed statement is then refused, with words that say
        nothing of the cause."""
        full = sqlite3.OperationalError("database or disk is full")

        def insert():
            self.standing.connection.execute("ROLLBACK")
            raise full

        self.standing.instead["INSERT INTO jobs"] = insert
        self.assertIs(self.add("acme"), full, "the statement's error reaches the caller")
        self.assertEqual(self.standing.failed, ["ROLLBACK"],
                         "the failed statement was followed by a rollback, which SQLite refused")
        error = self.add("globex")
        self.assertIsNone(error, f"the next change failed: {error}")
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["globex"])


if __name__ == "__main__":
    unittest.main()
