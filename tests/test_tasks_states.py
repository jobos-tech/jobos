"""Where a task stands and who has it: the states, the one place that writes them, what the list
answers of a task, and the step that brings the records of an earlier JobOS to them."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import store as store_module
from jobos.server import tasks as tasks_module
from jobos.server.store import Store
from tests import tasks_before
from tests import test_server_tasks as records
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1
from tests.test_server_tasks import CHAT, own, read, said
from tests.test_server_tasks_api import LISTED, UNSAID

OPEN = ("new", "working", "ready", "yours", "waiting")

class StatesCase(records.TasksCase):
    def filed(self, number=5, text="Please send the report.", **more):
        """The number of a task that waits."""
        self.deliver(read(said(number, text, **more)))
        return self.whole()["id"]

    def put(self, task, state, at=None, **columns):
        with self.tasks._write() as db:
            self.tasks.put(db, task, state, self.clock.now if at is None else at, **columns)
        return self.tasks.task("acme", task)

    def row(self, task):
        return dict(self.connection.execute("SELECT * FROM tasks WHERE id = ?",
                                            (task,)).fetchone())


class WhoHasIt(StatesCase):
    def test_each_state_says_who_has_the_task(self):
        self.assertEqual({state: tasks_module.who(state) for state in tasks_module.STATES},
                         {"new": "nobody", "working": "agent", "ready": "you", "yours": "you",
                          "waiting": "other", "aside": "nobody", "closed": "nobody"})

    def test_the_states_stand_in_the_order_in_which_a_task_goes_through_them(self):
        self.assertEqual(tasks_module.STATES, (*OPEN, "aside", "closed"))

    def test_a_task_that_is_open_is_neither_set_aside_nor_closed(self):
        held = {}
        for number, state in enumerate(tasks_module.STATES, 1):
            held[state] = self.filed(number)
            self.put(held[state], state, why="dismissed" if state == "closed" else None)
        listed = {task["id"]: task for task in self.tasks.tasks("acme", "open")}
        self.assertEqual(set(listed), {held[state] for state in OPEN})
        for state, task in held.items():
            with self.subTest(state=state):
                [one] = self.tasks.tasks("acme", state)
                self.assertEqual((one["id"], one["state"], one["who"]),
                                 (task, state, tasks_module.who(state)))
        self.assertEqual(len(self.tasks.tasks("acme")), len(held), "without a state it is all")


class Putting(StatesCase):
    """`put` is the one place that writes a state, and so the one that keeps what goes with it."""

    def test_a_draft_awaits_the_person_only_while_its_task_is_ready(self):
        for number, state in enumerate(tasks_module.STATES, 1):
            with self.subTest(state=state):
                task = self.filed(number)
                self.tasks.draft("acme", task, "It is attached.")
                self.clock.now += 10
                shown = self.put(task, state)
                [draft] = shown["drafts"]
                if state == "ready":
                    self.assertEqual((shown["draft"], draft["state"], draft["replaced"]),
                                     ("It is attached.", "ready", None))
                else:
                    self.assertEqual((shown["draft"], draft["state"], draft["replaced"]),
                                     (None, "superseded", self.clock.now))

    def test_a_task_that_is_aside_says_why_and_since_when(self):
        task = self.filed()
        self.put(task, "aside", at=1000.0, why="short")
        held = self.row(task)
        self.assertEqual((held["why"], held["aside_at"], held["closed_at"]),
                         ("short", 1000.0, None))

    def test_a_task_that_an_agent_has_says_since_when(self):
        first, second = self.filed(1), self.filed(2)
        self.put(second, "new", part_of=first)
        for state in tasks_module.STATES:
            with self.subTest(state=state):
                self.put(first, "working", at=1000.0)
                self.put(first, state, at=2000.0)
                self.assertEqual([self.row(task)["working_at"] for task in (first, second)],
                                 [2000.0 if state == "working" else None] * 2)

    def test_a_task_that_closes_after_it_was_aside_keeps_both(self):
        task = self.filed()
        self.put(task, "aside", at=1000.0, why="short")
        shown = self.put(task, "closed", at=2000.0)
        self.assertEqual((shown["state"], shown["why"], shown["closed"]),
                         ("closed", "short", 2000.0))
        self.assertEqual(self.row(task)["aside_at"], 1000.0)

    def test_a_task_that_is_on_the_list_again_no_longer_says_why_it_was_off_it(self):
        self.deliver(read(said(5), own(6, "Sure, later today.")))
        task = self.whole()["id"]
        for state in OPEN:
            for off in ("aside", "closed"):
                with self.subTest(state=state, off=off):
                    self.put(task, "aside", why="own_words", own_message=own(6)["id"])
                    self.put(task, off)
                    shown = self.put(task, state)
                    self.assertEqual((shown["why"], shown["closed"], shown["own"]),
                                     (None, None, None))
                    held = self.row(task)
                    self.assertEqual((held["aside_at"], held["own_message"]), (None, None))

    def test_a_closed_task_that_is_set_aside_is_not_closed(self):
        task = self.filed()
        self.put(task, "closed", why="dismissed")
        self.assertIsNone(self.put(task, "aside", why="short")["closed"])

    def test_what_is_said_of_a_task_changes_with_its_state(self):
        shown = self.put(self.filed(), "yours", what="whether the count includes the returns",
                         missing="the count itself", to_do="the report on the returns",
                         deadline="2027-01-08", whom="Ada Example")
        self.assertEqual({key: shown[key] for key in ("what", "missing", "to_do", "by", "whom")},
                         {"what": "whether the count includes the returns",
                          "missing": "the count itself", "to_do": "the report on the returns",
                          "by": "2027-01-08", "whom": "Ada Example"})
        shown = self.put(shown["id"], "working")
        self.assertEqual((shown["to_do"], shown["by"]),
                         ("the report on the returns", "2027-01-08"),
                         "what nobody named stays as it was")

    def test_a_part_goes_where_its_task_goes_and_keeps_what_is_said_of_it(self):
        first, second, other = self.filed(1), self.filed(2), self.filed(3)
        self.tasks.draft("acme", second, "It is attached.")
        self.put(second, "ready", part_of=first, what="the second question")
        self.put(first, "aside", at=1000.0, why="short", what="the first question")
        shown = self.tasks.task("acme", second)
        self.assertEqual((shown["state"], shown["why"], shown["what"], shown["draft"]),
                         ("aside", "short", "the second question", None))
        self.assertEqual(self.row(second)["aside_at"], 1000.0)
        self.assertEqual(self.tasks.task("acme", other)["state"], "new")

    def test_a_part_that_is_closed_by_itself_is_part_of_nothing_any_more(self):
        first, second = self.filed(1), self.filed(2)
        for state in tasks_module.STATES:
            with self.subTest(state=state):
                self.put(second, "yours", part_of=first)
                self.put(second, state)
                self.assertEqual(self.row(second)["part_of"], None if state == "closed" else first)
        self.put(second, "closed", part_of=first)
        self.assertEqual(self.row(second)["part_of"], first, "it was closed together with it")

    def test_a_task_does_not_go_where_its_part_goes(self):
        first, second = self.filed(1), self.filed(2)
        self.put(second, "new", part_of=first)
        self.put(second, "closed", why="dismissed")
        self.assertEqual(self.tasks.task("acme", first)["state"], "new")

    def test_a_state_and_a_column_that_there_are_not_are_faults_and_write_nothing(self):
        task = self.filed()
        before = self.row(task)
        for state, columns in (("done", {}), ("closed", {"because": "dismissed"}),
                               ("yours", {"text": "Other words."})):
            with self.subTest(state=state, columns=columns), self.assertRaises(ValueError):
                self.put(task, state, **columns)
        self.assertEqual(self.row(task), before)


class WhatIsAnswered(StatesCase):
    def test_a_new_task_has_every_key_with_nothing_in_it(self):
        self.deliver(read(said(5), kind=""))
        [task] = self.tasks.tasks("acme")
        self.assertEqual(set(task), LISTED)
        self.assertEqual({key: task[key] for key in UNSAID}, UNSAID)

    def test_the_message_that_set_it_aside_is_given_with_its_first_characters(self):
        words = "Sure, " + "later today. " * 30
        self.deliver(read(said(5), own(6, words)))
        shown = self.put(self.whole()["id"], "aside", why="own_words",
                         own_message=own(6)["id"])
        self.assertEqual(shown["own"], {"sent": own(6)["sent"], "text": words[:200]})
        self.assertGreater(len(words), 200)

    def test_a_message_of_another_conversation_or_job_with_that_id_is_not_it(self):
        for chat, job in ((records.OTHER_CHAT, "acme"), (CHAT, "globex")):
            self.deliver(read(own(6, "Elsewhere."), chat=chat), job=job)
        shown = self.put(self.filed(), "aside", why="own_words", own_message=own(6)["id"])
        self.assertIsNone(shown["own"])

    def test_the_task_that_an_edit_closed_is_named(self):
        first = self.filed(text="Please send the report.")
        self.put(first, "working")
        self.deliver(read(said(5, "Please send the report today.")))
        second = self.whole()["id"]
        self.assertNotEqual(first, second)
        self.assertIsNone(self.put(first, "closed", why="sent")["replaces"])
        self.assertIsNone(self.tasks.task("acme", second)["replaces"],
                          "it was closed for another reason")
        self.put(first, "closed", why="replaced")
        self.assertEqual(self.tasks.task("acme", second)["replaces"], first)

    def test_when_a_deletion_took_its_reply_is_given(self):
        self.assertEqual(self.put(self.filed(), "yours", lost_at=1234.5)["lost"], 1234.5)

    def test_what_is_known_of_its_conversation_is_given(self):
        task = self.filed()
        self.connection.execute("UPDATE conversations SET kind = 'group', follow = 'named', "
                                "link = 'https://chat.example.com/1'")
        shown = self.tasks.task("acme", task)
        self.assertEqual((shown["kind"], shown["follow"], shown["link"]),
                         ("group", "named", "https://chat.example.com/1"))


class ACardThatEnded(StatesCase):
    def test_it_closes_a_task_that_waits_or_that_the_agent_has_and_no_other(self):
        for number, state in enumerate(tasks_module.STATES[:-1], 1):
            with self.subTest(state=state):
                task = self.filed(number)
                before = self.put(task, state, why="short" if state == "aside" else None)
                after = self.tasks.card("acme", task, f"card-{task}", "ended")
                if state in ("new", "working"):
                    self.assertEqual((after["state"], after["why"]), ("closed", "no_reply"))
                else:
                    self.assertEqual((after["state"], after["why"]), (state, before["why"]))


class Rounds(StatesCase):
    def test_each_draft_of_a_task_is_a_round_of_its_own(self):
        first, second = self.filed(1), self.filed(2)
        for task in (first, second, first, first):
            self.tasks.draft("acme", task, "It is attached.")
        rows = self.connection.execute("SELECT task, round FROM drafts ORDER BY id").fetchall()
        self.assertEqual([tuple(row) for row in rows],
                         [(first, 1), (second, 1), (first, 2), (first, 3)])


class TheStep(unittest.TestCase):
    """The step that brings the records of an earlier JobOS to those with these states."""

    TABLES = ("conversations", "messages", "tasks", "drafts", "deletions")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.step = tasks_before.STEP

    def raw(self, path):
        raw = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(raw.close)
        return raw

    def of_form(self, number):
        """A file as a JobOS whose records had this number left it, without a task in it."""
        path = self.tmp / f"form-{number}.db"
        raw = self.raw(path)
        raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
        for step in range(3, number + 1):
            for statement in store_module._STEPS[step]:
                raw.execute(statement)
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def layout(self, path):
        """The tables of `TABLES` in a file: their columns, and what they refer to."""
        raw = self.raw(path)
        return {table: (raw.execute(f"PRAGMA table_info({table})").fetchall(),
                        sorted(raw.execute(f"PRAGMA foreign_key_list({table})").fetchall()))
                for table in self.TABLES}

    def with_tasks(self):
        """A file of the form before, in which one task waits, one has a draft that awaits the
        person after another one, and one is closed."""
        path = self.of_form(self.step - 1)
        raw = self.raw(path)
        raw.executescript(tasks_module.BEFORE)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        raw.execute("INSERT INTO conversations VALUES ('acme', 'teams', ?, 'Ben Sample', 'chats', "
                    "0, 0, 100.0, ?, 0)", (CHAT, said(3)["id"]))
        for number, state, why in ((1, "new", None), (2, "ready", None), (3, "closed", "sent")):
            raw.execute("INSERT INTO messages VALUES ('acme', 'teams', ?, ?, 'Ben Sample', 0, ?, "
                        "'Please send it.', '', '[]', 0, 'digest', 0, 0, 0)",
                        (CHAT, said(number)["id"], said(number)["sent"]))
            raw.execute("INSERT INTO tasks VALUES (?, 'acme', 'teams', ?, ?, 1, 'Ben Sample', "
                        "'Please send it.', '', '[]', 0, ?, ?, 'a note', NULL, 100.0, ?)",
                        (number, CHAT, said(number)["id"], state, why, 200.0 if why else None))
        for task, words, state in ((2, "First.", "superseded"), (3, "Sent.", "sent"),
                                   (2, "Second.", "ready")):
            raw.execute("INSERT INTO drafts (job, source, task, conversation, text, state, "
                        "created_at) VALUES ('acme', 'teams', ?, ?, ?, ?, 150.0)",
                        (task, CHAT, words, state))
        return path

    def test_a_file_of_each_earlier_form_gets_the_tables_of_a_new_one(self):
        new = self.tmp / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.of_form(number)
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_file_from_before_the_step_keeps_its_tasks_and_drafts(self):
        path = self.with_tasks()
        raw = self.raw(path)
        before = {table: raw.execute(f"SELECT * FROM {table}").fetchall()
                  for table in self.TABLES}
        raw.close()
        store = Store(path)
        self.addCleanup(store.close)
        raw = self.raw(path)
        for table, rows in before.items():
            found = raw.execute(f"SELECT * FROM {table}").fetchall()
            self.assertEqual([row[:len(old)] for row, old in zip(found, rows)], rows, table)
            self.assertEqual(len(found), len(rows), table)
        listed = {task["id"]: task for task in store.tasks.tasks("acme")}
        self.assertEqual({number: (task["state"], task["who"], task["why"], task["draft"])
                          for number, task in listed.items()},
                         {1: ("new", "nobody", None, None), 2: ("ready", "you", None, "Second."),
                          3: ("closed", "nobody", "sent", None)})
        self.assertEqual({key: listed[1][key] for key in UNSAID}, UNSAID)

    def test_each_draft_from_before_is_a_round_of_its_own(self):
        """Two drafts of one round are two replies of which the person sends one."""
        path = self.with_tasks()
        Store(path).close()
        self.assertEqual(self.raw(path).execute("SELECT text, round FROM drafts ORDER BY id")
                         .fetchall(), [("First.", 1), ("Sent.", 1), ("Second.", 2)])

    def test_a_deletion_from_before_says_nothing_of_replies(self):
        path = self.of_form(self.step - 1)
        raw = self.raw(path)
        raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
        raw.execute("INSERT INTO deletions (job, first, last, keep_notes, day_notes, asked_at, "
                    "state, removed, recordings, bytes, meetings, notes) VALUES "
                    "('acme', 1, 2, 0, '[]', 1.0, 'done', '{}', 0, 0, 0, 0)")
        store = Store(path)
        self.addCleanup(store.close)
        self.assertEqual([made["replies"] for made in store.deletions("acme")], [None])

    def test_a_jobos_that_does_not_know_the_states_refuses_the_records(self):
        """It would list a task that was set aside among those that wait."""
        path = self.tmp / "server.db"
        Store(path).close()
        with mock.patch.object(store_module, "SCHEMA", self.step - 1), \
                self.assertRaises(store_module.StoreError) as caught:
            Store(path)
        self.assertEqual(caught.exception.code, "schema")


if __name__ == "__main__":
    unittest.main()
