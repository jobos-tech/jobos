"""The files of the records once something in them was replaced or removed: the main one, and the
log that SQLite writes beside it. What went is in neither once the log was emptied, and a log that
could not be emptied is noted until it was (`jobos.server.store.Store.settle`)."""

import contextlib
import sqlite3
import threading
import time
import unittest
from unittest import mock

from jobos.server import run, variables
from jobos.server.store import Store
from tests import test_server_run, test_variables
from tests.test_server_tasks import Clock, Failing


class Then:
    """A connection that has something else happen right after the first statement that begins with
    these words."""

    def __init__(self, connection, words, happens):
        self.connection, self.words, self.happens = connection, words, happens

    def execute(self, statement, values=()):
        done = self.connection.execute(statement, values)
        if statement.startswith(self.words):
            happens, self.happens = self.happens, lambda: None
            happens()
        return done


def holding(records, text):
    """The names of the files of the records that hold this text."""
    return sorted(path.name for path in records.parent.glob(records.name + "*")
                  if text.encode() in path.read_bytes())


class SettleCase(test_variables.VariablesCase):
    def in_files(self, text):
        return holding(self.path, text)

    def reader(self):
        """Another program that has begun to read the records and goes on for as long as it likes.
        Here it is waited for no longer than a moment."""
        reader = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM jobs").fetchall()
        self.store._connection.execute("PRAGMA busy_timeout = 10")
        patched = mock.patch.object(variables, "SETTLE_SECONDS", 0.01)
        patched.start()
        self.addCleanup(patched.stop)
        return reader


class WhatWent(SettleCase):
    def test_a_replaced_and_a_removed_value_is_in_no_file_of_the_records_once_the_log_is_empty(
            self):
        first, second, third = "the-first-value", "the-second-value" * 700, "the-third-value"
        self.set("DB_HOST", first)
        self.assertEqual(self.in_files(first), ["server.db-wal"], "so the search finds a value")
        self.assertTrue(self.store.settle())
        self.assertEqual(self.in_files(first), ["server.db"])
        self.set("DB_HOST", second, revision=1)
        self.assertEqual((self.in_files(first), self.in_files("the-second-value")),
                         ([], ["server.db"]))
        self.variables.take("acme", "dev", [{"line": 1, "name": "DB_HOST", "value": third}],
                            "command", {"DB_HOST": 2})
        self.assertEqual((self.in_files("the-second-value"), self.in_files(third)),
                         ([], ["server.db"]))
        self.variables.remove("acme", "dev", "DB_HOST", "page", 3)
        self.assertEqual(self.in_files(third), [])
        self.assertFalse(self.store.unsettled())

    ADDED = {"A": 800, "B": 800, "C": 800, "D": 800, "E": 400, "F": 800, "G": 800, "I": 800}
    """The names of variables and the sizes of their values."""

    def test_no_copy_stays_that_sqlite_left_in_the_unused_part_of_a_page(self):
        """The six new descriptions have SQLite move rows from page to page. A copy of the value of
        `E` is then left between the pointers and the rows of a page, where the end of its own row
        overwrites nothing."""
        ways = {
            "set": lambda store: store.variables.set("acme", "dev", "E", "page", 5, value="two"),
            "remove": lambda store: store.variables.remove("acme", "dev", "E", "page", 5),
            "take": lambda store: store.variables.take(
                "acme", "dev", [{"line": 1, "name": "E", "value": "two"}], "command", {"E": 5})}
        for way, goes in ways.items():
            path = self.path.parent / way / "server.db"
            store = Store(path, clock=Clock())
            self.addCleanup(store.close)
            store._connection.execute("PRAGMA synchronous = OFF")   # which only makes it quicker
            store.add_job("acme")
            for name, size in self.ADDED.items():
                store.variables.set("acme", "dev", name, "page", 0,
                                    value=f"<{name}>".ljust(size, "x"))
            for name in "IFBDGA":
                store.variables.set("acme", "dev", name, "page",
                                    store.variables.value("acme", "dev", name)[1],
                                    description="moved")
            goes(store)
            with self.subTest(way=way):
                self.assertEqual(holding(path, "<E>"), [])
                self.assertEqual(holding(path, "<A>"), ["server.db"])
                self.assertEqual({name: len(value) for name, value in
                                  store.variables.asked("acme", "dev").items() if name != "E"},
                                 {name: size for name, size in self.ADDED.items() if name != "E"})

    def test_a_change_leaves_every_other_variable_as_it_was(self):
        """Also those of another job, with their descriptions, moments and revisions."""
        self.set("QUERY", test_variables.VALUE, "default", description="what the report asks")
        self.set("DB_HOST", "one", job="globex")
        self.set("DB_HOST", "one", description="a host")
        self.store.clock.now += 60
        before = self.rows()[0]
        self.set("DB_HOST", "two", revision=3)
        now = self.rows()[0]
        self.assertEqual([row for row in before if row[:3] != ("acme", "dev", "DB_HOST")],
                         [row for row in now if row[:3] != ("acme", "dev", "DB_HOST")])
        self.assertEqual([row[3:] for row in now if row[:3] == ("acme", "dev", "DB_HOST")],
                         [("two", "a host", self.store.clock.now, 4)])


class ALogThatIsKept(SettleCase):
    def test_a_reader_that_keeps_the_log_from_being_emptied_is_noted_and_the_next_settle_empties_it(
            self):
        self.set("DB_HOST", "the-first-value")
        self.assertEqual((self.store.settle(), self.store.unsettled()), (True, False))
        reader = self.reader()
        self.assertEqual(self.set("DB_HOST", "two", revision=1), "changed", "the change is made")
        self.assertEqual(self.variables.value("acme", "dev", "DB_HOST"), ("two", 2))
        self.assertTrue(self.store.unsettled())
        self.assertTrue(self.opened().unsettled(), "and another process finds the note")
        self.assertTrue(self.in_files("the-first-value"))
        self.assertIs(self.store.settle(), False)
        self.assertTrue(self.store.unsettled())
        reader.execute("COMMIT")
        self.assertIs(self.store.settle(), True)
        self.assertFalse(self.store.unsettled())
        self.assertEqual(self.in_files("the-first-value"), [])

    def test_a_removal_and_an_import_are_noted_too_and_what_adds_a_variable_empties_nothing(self):
        for number, change in enumerate((
                lambda: self.variables.remove("acme", "dev", "DB_HOST", "page",
                                              self.revision("DB_HOST")),
                lambda: self.variables.take("acme", "dev", [
                    {"line": 1, "name": "DB_HOST", "value": "two"}], "command",
                    {"DB_HOST": self.revision("DB_HOST")}))):
            self.set("DB_HOST", f"the-value-{number}")
            reader = self.reader()
            self.set(f"OTHER_{number}", "x")
            self.assertEqual(self.set("DB_HOST", revision=self.revision("DB_HOST"),
                                      description="a host"), "changed")
            self.assertFalse(self.store.unsettled(), "no value went")
            change()
            self.assertTrue(self.store.unsettled())
            reader.execute("COMMIT")
            self.assertTrue(self.store.settle())
            self.assertEqual(self.in_files(f"the-value-{number}"), [])

    def settled(self, *failing, store=None):
        """What `settle` answers where the disk fails at every statement that holds one of these."""
        store = store or self.store
        with mock.patch.object(store, "_connection", Failing(store._connection, *failing)):
            return store.settle()

    def test_a_disk_that_fails_is_noted_and_raises_nothing(self):
        self.assertIs(self.settled("wal_checkpoint", "INTO meta"), False)
        self.assertFalse(self.store.unsettled(), "where the note cannot be written either")
        self.assertIs(self.settled("wal_checkpoint"), False)
        self.assertTrue(self.store.unsettled())
        self.assertIs(self.settled("DELETE FROM meta"), True)
        self.assertTrue(self.store.unsettled(), "where it cannot be taken away")
        self.assertIs(self.settled("PRAGMA", "meta"), False)
        self.assertTrue(self.store.settle())
        self.assertFalse(self.store.unsettled())

    def test_a_note_of_another_process_stays_that_was_written_after_the_log_was_emptied(self):
        """It is of something that went into the log since."""
        other = self.opened()
        self.settled("wal_checkpoint")
        later = Then(self.store._connection, "PRAGMA wal_checkpoint",
                     lambda: self.settled("wal_checkpoint", store=other))
        with mock.patch.object(self.store, "_connection", later):
            self.assertTrue(self.store.settle())
        self.assertTrue(self.store.unsettled())
        self.assertTrue(self.store.settle())
        self.assertFalse(self.store.unsettled())

    def test_a_change_waits_a_short_time_for_a_reader_and_later_statements_as_before(self):
        """The server answers nobody while it waits."""
        self.assertLess(variables.SETTLE_SECONDS, 5)
        reader = self.reader()
        self.set("DB_HOST", "one")
        for usual, seconds, emptied in ((60_000, 0.01, False), (10, 60, True)):
            self.store._connection.execute(f"PRAGMA busy_timeout = {usual}")
            ends = threading.Timer(0.3, reader.execute, ["COMMIT"])
            if emptied:
                ends.start()
                self.addCleanup(ends.join)
            with mock.patch.object(variables, "SETTLE_SECONDS", seconds):
                begun = time.monotonic()
                self.set("DB_HOST", f"two {seconds}", revision=self.revision("DB_HOST"))
            self.assertLess(time.monotonic() - begun, 30)
            self.assertEqual(self.store.unsettled(), not emptied)
            [waits] = self.store._connection.execute("PRAGMA busy_timeout").fetchone()
            self.assertEqual(waits, usual)

    def test_records_without_a_log_have_nothing_to_empty(self):
        """As on a disk of the network, on which SQLite keeps none."""
        [mode] = self.store._connection.execute("PRAGMA journal_mode = DELETE").fetchone()
        self.assertEqual(mode, "delete")
        self.assertIs(self.store.settle(), True)
        self.assertFalse(self.store.unsettled())


class AStart(test_server_run.Case):
    def test_a_server_that_starts_empties_a_log_that_was_noted_and_takes_the_note_away(self):
        """The records stay open here, as in a program that reads nothing now: SQLite empties the
        log by itself when the last one closes them."""
        records = run.store_path(self.dirs)
        store = Store(records, clock=Clock())
        self.addCleanup(store.close)
        store.add_job("acme")
        store.variables.set("acme", "dev", "DB_HOST", "page", 0, value="the-first-value")
        with contextlib.closing(sqlite3.connect(records, isolation_level=None)) as reader, \
                mock.patch.object(variables, "SETTLE_SECONDS", 0.01):
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM jobs").fetchall()
            store.variables.set("acme", "dev", "DB_HOST", "page", 1, value="two")
        self.assertTrue(store.unsettled())
        self.assertTrue(holding(records, "the-first-value"))
        self.assertEqual(self.started(), 0)
        self.assertFalse(store.unsettled())
        self.assertEqual(holding(records, "the-first-value"), [])

    def test_a_server_that_starts_empties_the_log_of_one_that_was_ended_before_it_could(self):
        """No note says so then."""
        records = run.store_path(self.dirs)
        store = Store(records, clock=Clock())
        self.addCleanup(store.close)
        store.add_job("acme")
        store.variables.set("acme", "dev", "DB_HOST", "page", 0, value="the-first-value")
        with mock.patch.object(store, "settle"):
            store.variables.set("acme", "dev", "DB_HOST", "page", 1, value="two")
        self.assertFalse(store.unsettled())
        self.assertTrue(holding(records, "the-first-value"))
        self.assertEqual(self.started(), 0)
        self.assertEqual(holding(records, "the-first-value"), [])


if __name__ == "__main__":
    unittest.main()
