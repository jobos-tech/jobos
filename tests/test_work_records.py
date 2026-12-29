"""The tables of the names of a day's work in the server's records (`jobos.server.work`): how the
time and the pieces are read, and how a file of an earlier form gets the tables."""

import contextlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import store as store_module
from jobos.server.refused import Refused
from jobos.server.store import Store, StoreError
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1
from tests.work_records_case import Case, at


class Rows(Case):
    def rows(self, first: float, last: float, job: str = "acme") -> list[dict]:
        with self.store.transaction() as db:
            return self.store.work.rows(db, job, at(first), at(last))

    def test_the_rows_that_hold_a_minute_of_a_stretch_come_whole_and_the_oldest_first(self):
        count = self.piece("Count of the north shelves", "30 90")
        rules = self.piece("Booking rules for returns", "100 110", "0 20")
        self.assertEqual([(row["start"], row["until"], row["work"]) for row in self.rows(10, 101)],
                         [(at(0), at(20), rules), (at(30), at(90), count),
                          (at(100), at(110), rules)])

    def test_a_row_that_only_touches_the_stretch_is_none_of_them(self):
        self.piece("Booking rules for returns", "0 20", "30 40")
        self.assertEqual(self.rows(20, 30), [])
        self.assertEqual([row["start"] for row in self.rows(19, 30)], [at(0)])
        self.assertEqual([row["start"] for row in self.rows(20, 31)], [at(30)])

    def test_a_row_has_its_time_its_computer_and_who_wrote_it(self):
        tower = self.computer("tower")
        number = self.piece("Booking rules for returns", "0 20 tower", writer="chat")
        self.timed(None, "20 25", writer="person", was=number)
        self.assertEqual(self.rows(0, 60), [
            {"start": at(0), "until": at(20), "client": tower.id, "work": number,
             "writer": "chat", "was": None, "counts_to": number},
            {"start": at(20), "until": at(25), "client": self.client.id, "work": None,
             "writer": "person", "was": number, "counts_to": None}])

    def test_joined_time_counts_to_the_last_piece_in_the_row_and_keeps_its_own(self):
        count = self.piece("Count of the north shelves", "0 10")
        photographs = self.piece("Photographs of the shelves", "10 20")
        labels = self.piece("Labels of the shelves", "20 30")
        self.join(labels, photographs)
        self.join(photographs, count)
        self.assertEqual([(row["work"], row["counts_to"]) for row in self.rows(0, 30)],
                         [(count, count), (photographs, count), (labels, count)])

    def test_another_job_has_rows_of_its_own_at_the_same_time(self):
        self.store.add_job("globex")
        ours = self.piece("Booking rules for returns", "0 20")
        theirs = self.piece("Training for the new handsets", "0 20", job="globex")
        self.assertEqual([[row["work"] for row in self.rows(0, 20, job)]
                          for job in ("acme", "globex")], [[ours], [theirs]])


class One(Case):
    def one(self, number: int, job: str = "acme") -> dict:
        with self.store.transaction() as db:
            return self.store.work.one(db, job, number)

    def test_a_piece_is_given_as_its_row(self):
        number = self.piece("Rules for returns", "0 20", writer="person", was="Booking rules")
        self.assertEqual(self.one(number), {
            "id": number, "job": "acme", "title": "Rules for returns", "was": "Booking rules",
            "writer": "person", "rests": f'[["{self.client.id}", {at(0)}, {at(20)}]]',
            "part_of": None, "joined": None, "counts": 1, "counted": None, "made": self.now,
            "changed": self.now})

    def test_a_number_of_no_piece_of_this_job_is_refused(self):
        """Also that of a piece of another job, and one that is larger than any that the records
        can hold."""
        self.store.add_job("globex")
        theirs = self.piece("Training for the new handsets", "0 20", job="globex")
        for number in (theirs, theirs + 1, 0, -1, 2 ** 63, 10 ** 30):
            with self.subTest(number=number), self.assertRaises(Refused) as refused:
                self.one(number)
            self.assertEqual(
                (refused.exception.status, refused.exception.code, str(refused.exception)),
                (404, "no_piece", f"This job has no piece of work {number}. Its pieces are listed "
                                  "under `pieces`."))
        self.assertEqual(self.one(theirs, "globex")["title"], "Training for the new handsets")

    def test_the_number_of_a_piece_that_is_gone_is_given_to_no_other(self):
        """A person and an agent say the number, also a day later."""
        gone = self.piece("Mail and small requests", "0 5")
        with self.store.transaction() as db:
            db.execute("DELETE FROM work")
        self.assertGreater(self.piece("Booking rules for returns", "10 20"), gone)


class TheRecordsForm(unittest.TestCase):
    """The tables are new, and the number of the records' form with them: an older JobOS would leave
    the names of a time that it deletes."""

    TABLES = ("work", "work_times", "work_sentences")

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

    def layout(self, path: Path) -> list[list]:
        """The columns of each table, and what they refer to. Of the deletions also the triggers."""
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return [*([raw.execute(f"PRAGMA {about}({table})").fetchall()
                       for about in ("table_info", "foreign_key_list")] for table in self.TABLES),
                    [raw.execute("PRAGMA table_info(deletions)").fetchall(),
                     raw.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' "
                                 "AND tbl_name = 'deletions'").fetchall()]]

    def test_a_file_of_each_earlier_form_gets_the_tables_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        *tables, (deletions, triggers) = wanted
        self.assertEqual([len(columns) for columns, _ in tables], [12, 8, 6])
        self.assertEqual([sorted(one[2] for one in refers) for _, refers in tables],
                         [["jobs"], ["clients", "jobs"], []])
        self.assertIn(("work", "INTEGER"), [column[1:3] for column in deletions])
        self.assertIn("deletions_name_work", [name for name, _ in triggers])
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_jobos_that_knows_no_names_refuses_the_file(self):
        path = self.path / "new.db"
        Store(path).close()
        [named] = [number for number, step in store_module._STEPS.items()
                   if "ALTER TABLE deletions ADD COLUMN work INTEGER" in step]
        with mock.patch.object(store_module, "SCHEMA", named - 1), \
                self.assertRaises(StoreError) as refused:
            Store(path)
        self.assertEqual(refused.exception.code, "schema")


if __name__ == "__main__":
    unittest.main()
