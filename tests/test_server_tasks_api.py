"""The server's side of tasks: the records of tasks as a part of the server's records."""

import contextlib
import gc
import math
import sqlite3
import sys
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from unittest import mock

from jobos.server import notes as notes_module
from jobos.server import store as store_module
from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests.test_server_tasks import SINCE, Clock, delivery, own, read, said

TABLES = {"conversations", "messages", "tasks", "drafts", "readers", "reader_events",
          "reader_since"}
"""The tables of the records of tasks."""


def after(clock, seconds=60):
    """Move the clock on, and give the moment it then shows as a reader counts a message:
    in milliseconds after `SINCE`."""
    clock.now += seconds
    return math.floor(clock.now * 1000) - SINCE


class InTheRecords(unittest.TestCase):
    """The records of tasks as a part of the server's records (`jobos.server.store`)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()

    def open(self):
        store = Store(self.path, clock=self.clock)
        self.addCleanup(store.close)
        return store

    def with_a_task(self, store):
        """The job `acme` with one task, of a message that somebody else sent."""
        store.add_job("acme", "Acme Ltd")
        answer = store.tasks.file("acme", "c_1", delivery(read(said(5))))
        self.assertEqual(answer, {"ok": True, "filed": 1, "closed": 0})
        [task] = store.tasks.tasks("acme")
        return task

    def dump(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return list(raw.iterdump())

    def tables(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return {name for name, in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}

    def test_the_store_has_the_tasks_of_its_file_on_its_own_clock(self):
        store = self.open()
        self.assertIsInstance(store.tasks, Tasks)
        self.clock.now += 5
        task = self.with_a_task(store)
        self.assertEqual((task["state"], task["filed"]), ("new", self.clock.now))
        self.assertLessEqual(TABLES, self.tables())

    def test_the_tasks_of_the_store_know_a_draft_that_the_person_sent(self):
        """The store gives its tasks the function that says which draft a message of the
        person's own is. Without that function no message closes a task."""
        store = self.open()
        task = self.with_a_task(store)
        store.tasks.draft("acme", task["id"], "It is attached.")
        sent = own(after(self.clock), "It is attached.")
        self.assertEqual(store.tasks.file("acme", "c_1", delivery(read(sent))),
                         {"ok": True, "filed": 0, "closed": 1})
        [task] = store.tasks.tasks("acme")
        self.assertEqual((task["state"], task["why"]), ("closed", "sent"))

    def test_the_tasks_wait_while_the_stores_connection_is_in_use(self):
        store = self.open()
        store.add_job("acme")
        done = threading.Event()

        def file():
            store.tasks.file("acme", "c_1", delivery(read(said(5))))
            done.set()

        thread = threading.Thread(target=file)
        with store._lock:
            thread.start()
            self.assertFalse(done.wait(0.3), "a delivery went past the lock of the records")
        thread.join(30)
        self.assertTrue(done.is_set())

    def test_a_file_without_tasks_gets_the_tables_when_it_is_opened_and_keeps_what_it_held(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            raw.executescript(store_module._TABLES)
            notes_module.install(raw)
            raw.execute("INSERT INTO meta (key, value) VALUES ('schema', ?)",
                        (str(store_module.SCHEMA),))
            raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
            raw.commit()
        held = self.dump()
        self.assertFalse(TABLES & self.tables())
        store = self.open()
        self.assertLessEqual(TABLES, self.tables())
        self.assertEqual(store.job("acme")["name"], "Acme Ltd")
        self.assertEqual(store.tasks.tasks("acme"), [])
        self.assertEqual(store.tasks.file("acme", "c_1", delivery(read(said(5))))["filed"], 1)
        store.close()
        kept = self.dump()
        for line in held:
            self.assertIn(line, kept)
        self.assertIn(f"INSERT INTO \"meta\" VALUES('schema','{store_module.SCHEMA}');", kept,
                      "new tables are no new schema")

    def test_a_file_that_has_the_tables_is_opened_again_unchanged(self):
        store = self.open()
        task = self.with_a_task(store)
        draft = store.tasks.draft("acme", task["id"], "It is attached.")
        store.close()
        before = self.dump()
        again = self.open()
        [found] = again.tasks.tasks("acme")
        self.assertEqual((found["id"], found["state"], found["draft"]),
                         (task["id"], "ready", "It is attached."))
        self.assertEqual(again.tasks.task("acme", task["id"])["drafts"], [draft])
        again.close()
        self.assertEqual(self.dump(), before)

    def test_the_store_closes_cleanly_with_the_tasks_in_it(self):
        """The tasks work on the store's one connection and open nothing of their own, so
        closing the store leaves nothing open behind them."""
        raised = []
        with mock.patch.object(sys, "unraisablehook", raised.append), \
                warnings.catch_warnings():
            warnings.simplefilter("error", ResourceWarning)
            store = Store(self.path, clock=self.clock)
            try:
                self.with_a_task(store)
                kept = store.tasks
            finally:
                store.close()
            del store
            gc.collect()
            with self.assertRaises(sqlite3.ProgrammingError):
                kept.tasks("acme")
            del kept
            gc.collect()
        self.assertEqual([str(unraisable.exc_value) for unraisable in raised], [])


if __name__ == "__main__":
    unittest.main()
