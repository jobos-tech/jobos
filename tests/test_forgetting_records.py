"""The table of what the replies rest on (`jobos.server.forgetting`): which row it takes, how the
records of an earlier JobOS get it, and what a server can do that was started before there was
one."""

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import deletion
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests.forgetting_case import P, T0, Case, heard, shown
from tests.test_care_records_commands import CommandCase
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

STEP = 14
"""The step of the records' form with which the table came."""


class WhatItTakes(Case):
    def setUp(self):
        super().setUp()
        self.asked = self.task()

    def test_each_kind_is_taken_with_the_place_by_which_a_deletion_finds_it(self):
        meeting = self.met()
        for round, source in enumerate((
                heard(meeting, 700), shown(self.client, T0 + 5),
                {"kind": "note", "note": "n_1", "quote": "x"},
                {"kind": "statement", "statement": "s_1", "quote": "x"},
                {"kind": "chat", "message": "1798000000001", "quote": "x"})):
            self.rests(self.asked, round, source)
        self.assertEqual([row["kind"] for row in self.rows("draft_sources")],
                         ["meeting", "screen", "note", "statement", "chat"])

    def test_a_row_that_no_deletion_could_find_is_refused(self):
        """Without its place it would keep the words of what is deleted, and nobody would know."""
        meeting = self.met()
        for source in ({**heard(meeting, 700), "client": None}, {**heard(meeting, 700), "at": None},
                       {**heard(meeting, 700), "until": None},
                       {**shown(self.client, T0 + 5), "client": None},
                       {**shown(self.client, T0 + 5), "at": None},
                       {"kind": "note", "statement": "s_1", "quote": "x"},
                       {"kind": "statement", "note": "n_1", "quote": "x"},
                       {"kind": "recording", "client": self.client.id, "at": 1.0, "until": 2.0,
                        "note": "n_1", "statement": "s_1", "message": "1", "quote": "x"}):
            with self.subTest(source=source), \
                    self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK constraint failed"):
                self.rests(self.asked, 1, source)
        self.assertEqual(self.rows("draft_sources"), [])

    def test_a_row_of_a_task_or_a_computer_that_there_is_not_is_refused(self):
        for task, source in ((self.asked + 1, shown(self.client, T0)),
                             (self.asked, {**shown(self.client, T0), "client": "c_none"})):
            with self.subTest(task=task), self.store.transaction() as db, \
                    self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                db.execute("INSERT INTO draft_sources (task, round, number, job, kind, client, at, "
                           "quote) VALUES (?, 1, 1, 'acme', 'screen', ?, 1.0, 'x')",
                           (task, source["client"]))


class TheRecordsForm(unittest.TestCase):
    """The table is new, and the number of the records' form with it: an older JobOS would leave
    the replies that repeat the words of a time that it deletes."""

    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def of_form(self, number: int) -> Path:
        """A file as a JobOS whose records had this number left it."""
        path = self.path / f"form-{number}.db"
        with contextlib.closing(sqlite3.connect(path)) as raw, raw:
            raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
            for step in range(3, number + 1):
                for statement in store_module._STEPS[step]:
                    raw.execute(statement)
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def layout(self, path: Path) -> list:
        """The table as it was made, what it refers to, and the triggers at the deletions."""
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return [raw.execute("SELECT sql FROM sqlite_master WHERE name = 'draft_sources'")
                    .fetchall(),
                    sorted(row[2:5] for row in raw.execute(
                        "PRAGMA foreign_key_list(draft_sources)")),
                    sorted(name for name, in raw.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                        "AND tbl_name = 'deletions'"))]

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        self.assertEqual(wanted[1:], [
            [("clients", "client", "id"), ("tasks", "task", "id")],
            ["deletions_name_replies", "deletions_name_statements", "deletions_name_work",
             "deletions_take_bot_words"]])
        self.assertEqual(len(wanted[0]), 1)
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_jobos_from_before_the_table_refuses_the_file(self):
        self.assertIn(STEP, store_module._STEPS)
        path = self.path / "new.db"
        Store(path).close()
        with mock.patch.object(store_module, "SCHEMA", STEP - 1), \
                self.assertRaises(StoreError) as refused:
            Store(path)
        self.assertEqual(refused.exception.code, "schema")


class Older(deletion.Deletions):
    """What deletes in a server from before replies said what they rest on: an answer of it says
    nothing of them. Of what it writes down, this has the first statement as it was then, word for
    word."""

    def by_owner(self, job, body):
        answer = super().by_owner(job, body)
        del answer["replies"]
        return answer

    def _write_down(self, db, plan, job, first, last, clients, keep_notes, asked_by, request):
        now, counted = self.clock(), plan.counted()
        days = [note["id"] for note in plan.day_notes if note["goes"]]
        db.execute(
            "INSERT INTO deletions (job, clients, first, last, keep_notes, day_notes, asked_by, "
            "request, asked_at, state, removed, recordings, bytes, meetings, notes, statements, "
            "downloads, work) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?, ?, ?, ?, ?, ?, ?)",
            (job, json.dumps(clients) if clients is not None else None, first, last, keep_notes,
             json.dumps(days), asked_by.id if asked_by else None, request, now,
             json.dumps(plan.removed), counted["recordings"], counted["bytes"],
             counted["meetings"], counted["notes"], counted["statements"],
             counted["downloads"], counted["work"]))
        raise AssertionError("the entry was taken, and the rest would follow")


class ByAnOlderServer(CommandCase, Case):
    """A server runs that was started before there was the table, with the code that it loaded, and
    a newer JobOS has brought the records to their new form since."""

    def setUp(self):
        super().setUp()
        self.service.deletions = Older(self.store, self.archive, self.watch, self.state,
                                       clock=self.clock)

    def test_an_older_server_cannot_delete_without_the_replies(self):
        name = self.deliver(self.client, T0, T0 + P - 1)
        self.rests(self.task(), 1, shown(self.client, T0 + 5))
        before = list(self.store._connection.iterdump())
        for ask in (lambda: self.service.deletions.by_client(self.client, {
                        "id": "0" * 32, "from": T0, "to": T0 + 10}),
                    lambda: self.service.deletions.by_owner("acme", {
                        "from": T0, "to": T0 + 10, "within": {"from": 0, "to": T0 + P}})):
            with self.assertRaises(sqlite3.IntegrityError) as refused:
                ask()
            self.assertEqual(str(refused.exception),
                             "this deletion does not say what it did with the replies")
        self.assertEqual(list(self.store._connection.iterdump()), before)
        self.assertEqual(self.file(self.client, name).stat().st_size, 100)

    def test_the_command_says_that_the_server_is_an_older_one(self):
        self.deliver(self.client, T0, T0 + P - 1)
        status, out, err = self.deletes("--from", str(T0), "--yes")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("the server that runs was started from an older JobOS", err)


class WhatADeletionSays(Case):
    def test_the_answer_has_the_number_and_one_from_before_says_nothing(self):
        self.assertEqual(self.plan(T0, T0 + 10)["replies"], 0)
        self.assertEqual(self.delete(T0, T0 + 10)["replies"], 0)
        self.assertEqual(self.asks(self.client, T0, T0 + 10)["replies"], 0)
        with self.store.transaction() as db:
            db.execute("UPDATE deletions SET replies = NULL WHERE number = 1")
        self.assertEqual([made["replies"] for made in deletion.listed(self.store, "acme")],
                         [0, None])


if __name__ == "__main__":
    unittest.main()
