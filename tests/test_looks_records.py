"""How the records of an earlier JobOS get the table of the looks (`jobos.server.looks`), and that
such a JobOS leaves the records alone that have it."""

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import drafts
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests import tasks_before
from tests.looks_case import HOUR, NOTHING, LooksCase
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

STEP = 15
"""The step of the records' form with which the table came."""


class TheRecordsForm(unittest.TestCase):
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
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return raw.execute("SELECT type, name, sql FROM sqlite_master WHERE tbl_name = 'looks' "
                               "AND sql IS NOT NULL ORDER BY name").fetchall()

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new = self.path / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        self.assertEqual([name for _, name, _ in wanted],
                         ["looks", "looks_by_job", "looks_that_go_on"])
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


class FromBeforeTheTable(LooksCase):
    def test_a_task_from_before_is_looked_at_as_soon_as_the_person_asks(self):
        """The records of the version before: a task is on the list, and there is no table."""
        task = self.asks(ago=HOUR)
        path = self.store.path
        self.store.close()
        with contextlib.closing(sqlite3.connect(path)) as raw, raw:
            raw.execute("DROP TABLE looks")
            raw.execute(tasks_before.SOUND)
            raw.execute("DELETE FROM meta WHERE key LIKE 'looks%'")
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(STEP - 1),))
        again = Store(path, clock=self.clock)
        self.addCleanup(again.close)
        self.assertEqual(again.tasks.task("acme", task)["state"], "new")
        self.assertEqual(again.looks.next("acme", True, self.clock.now), NOTHING)
        drafts.ask(again, "acme", task, None, self.clock.now, "page")
        look = again.looks.next("acme", True, self.clock.now)["look"]
        self.assertEqual(json.loads(again.looks.of("acme", look)["tasks"]), [task])


if __name__ == "__main__":
    unittest.main()
