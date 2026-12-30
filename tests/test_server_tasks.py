import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.reader import plan as reader_plan
from jobos.server import changes as changes_module
from jobos.server import forgetting
from jobos.server import notes as notes_module
from jobos.server import statements as statements_module
from jobos.server import tasks as tasks_module
from jobos.server.tasks import Tasks, TasksError

SINCE = 1_798_000_000_000  # when the reader was switched on, in milliseconds since 1970
CHAT = "19:abc@thread.v2"
OTHER_CHAT = "19:def@thread.v2"
LISTED = {"id": CHAT, "title": "Ben Sample", "section": "chats", "index": 0, "unread": False}
UNSOURCED = {"round": 1, "label": "", "writer": "", "loose": [], "back": None, "wrong": False,
             "gone": None, "read": "", "rests_on": []}
"""What one task says of its first draft beside what `Tasks.draft` answers of it."""


class Clock:
    """The server's clock, set by the test. With a `step`, every question moves it."""

    def __init__(self, now=1_798_120_005.0, step=0.0):
        self.now, self.step = now, step

    def __call__(self):
        self.now += self.step
        return self.now


class Failing:
    """A connection whose disk fails at every statement that holds one of `texts`, or with
    `once` at the first such statement only. With `ends` the failure ends the transaction as
    well, as a full disk does. `statements` are all that were sent to it."""

    def __init__(self, connection, *texts, once=False, ends=False):
        self.connection, self.texts, self.once, self.ends = connection, list(texts), once, ends
        self.statements = []

    @property
    def in_transaction(self):
        return self.connection.in_transaction

    def execute(self, statement, values=()):
        self.statements.append(statement)
        for text in self.texts:
            if text in statement:
                if self.once:
                    self.texts.remove(text)
                if self.ends:
                    self.connection.execute("ROLLBACK")
                raise sqlite3.OperationalError(f"disk I/O error at {text}")
        return self.connection.execute(statement, values)


class Answers:
    """A stand-in for the function that says which draft a message of the person's own is.
    It keeps what it was asked and answers what the test tells it to: a value, or a function
    of the same three arguments."""

    def __init__(self):
        self.asked, self.answer = [], None

    def __call__(self, message, drafts, others):
        self.asked.append((message, drafts, others))
        return self.answer(message, drafts, others) if callable(self.answer) else self.answer


def said(number, text="Please send the report.", author="Ben Sample", **more):
    """A message as a reader delivers it, sent `number` milliseconds after the switch."""
    stamp = SINCE + number
    return {"id": str(stamp), "author": author, "sent": stamp, "text": text, "quote": "",
            "files": [], "images": 0, "context": False, **more}


def own(number, text="It is attached.", **more):
    """A message of the person's own."""
    return said(number, text, author="User Name", **more)


def read(*messages, chat=CHAT, **more):
    """What was read of a chat of two people, in which every message is for the person."""
    return {"id": chat, "ok": True, "title": "Ben Sample", "kind": "two", "complete": True,
            "mark": "", "messages": list(messages), **more}


def delivery(*reads, names=("User Name",), **more):
    return {"source": "teams", "since": SINCE, "self": list(names),
            "ok": True, "error": "", "detail": "", "seconds": 9.25,
            "frames": {"asked": 14, "late": 0, "worst": 0.4, "redraws": 0, "redraw": "x11"},
            "list": [], "reads": list(reads), **more}


def listed(chat=CHAT, index=0, **more):
    """A row of the list of conversations as a reader delivers it."""
    return {**LISTED, "id": chat, "index": index, **more}


def with_message(**changes):
    return delivery(read({**said(5), **changes}))


def with_read(**changes):
    return delivery({**read(said(5)), **changes})


def with_listed(**changes):
    return delivery(**{"list": [{**LISTED, **changes}]})


class TasksCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()
        self.connection = self.open()
        tasks_module.install(self.connection)
        # Closing a task on request leaves a line in the record of changes, which is of a job that
        # the records have.
        self.connection.execute("CREATE TABLE jobs (slug TEXT PRIMARY KEY)")
        self.connection.execute("INSERT INTO jobs VALUES ('acme'), ('globex')")
        changes_module.install(self.connection)
        # What is told of one task has what its drafts rest on, of a note its title, and of a
        # statement the computer of its meeting.
        self.connection.execute(forgetting.TABLES)
        self.connection.executescript(statements_module.TABLES)
        notes_module.install(self.connection)
        self.tasks = Tasks(self.connection, threading.RLock(), clock=self.clock)

    def open(self, timeout=30):
        """A connection as the server's store opens its own."""
        connection = sqlite3.connect(self.path, timeout=timeout, check_same_thread=False,
                                     isolation_level=None)
        self.addCleanup(connection.close)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA foreign_keys = ON")
        # Nothing here has to outlast a power cut, and waiting for the disk is most of the time.
        connection.execute("PRAGMA synchronous = OFF")
        return connection

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(TasksError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return str(caught.exception)

    def deliver(self, *reads, job="acme", client="c_1", **more):
        return self.tasks.file(job, client, delivery(*reads, **more))

    def tables(self):
        """The tables of the tasks, without those that stand beside them here."""
        rows = self.connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                       "AND name NOT LIKE 'sqlite_%' "
                                       "AND name NOT LIKE 'statement%' "
                                       "AND name NOT IN ('jobs', 'changes', 'notes', "
                                       "'draft_sources') ORDER BY name")
        return [row["name"] for row in rows]

    def count(self, table, job="acme"):
        query = f"SELECT COUNT(*) FROM {table} WHERE job = ?"
        return self.connection.execute(query, (job,)).fetchone()[0]

    def kept(self, job="acme"):
        """How many rows each table holds for the job."""
        return {table: self.count(table, job) for table in self.tables()}

    def whole(self, chat=CHAT, job="acme"):
        """The newest task of a conversation, as `task` gives it."""
        [newest, *_] = [task for task in self.tasks.tasks(job) if task["conversation"] == chat]
        return self.tasks.task(job, newest["id"])

    def filed(self, number=5, chat=CHAT, job="acme", **more):
        """The id of a task that waits: a message of somebody else was read."""
        self.deliver(read(said(number, **more), chat=chat), job=job)
        [task] = [task for task in self.tasks.tasks(job)
                  if (task["conversation"], task["message"]) == (chat, str(SINCE + number))]
        return task["id"]

    def brought(self, state, number=5, chat=CHAT, job="acme"):
        """The id of a task that was filed and then brought to `state`."""
        task = self.filed(number, chat, job)
        if state in ("working", "ready"):
            self.tasks.card(job, task, f"card-{task}", "working")
        if state == "ready":
            self.tasks.draft(job, task, "It is attached.")
        if state == "closed":
            self.tasks.close(job, task, "dismissed")
        return task


class Installing(TasksCase):
    def test_the_tables_can_be_made_again_and_keep_what_they_hold(self):
        self.deliver(read(said(5)))
        before = self.kept()
        tasks_module.install(self.connection)
        self.assertEqual(self.kept(), before)
        self.assertEqual(before["tasks"], 1)

    def test_every_table_carries_the_job(self):
        self.assertIn("messages", self.tables())
        for table in self.tables():
            with self.subTest(table=table):
                columns = self.connection.execute(f"PRAGMA table_info({table})").fetchall()
                self.assertIn(("job", "TEXT", 1),
                              [(c["name"], c["type"], c["notnull"]) for c in columns])


class Messages(TasksCase):
    def test_a_new_message_from_somebody_else_becomes_one_task(self):
        self.assertEqual(self.deliver(read(said(5))), {"ok": True, "filed": 1, "closed": 0})
        [task] = self.tasks.tasks("acme")
        self.assertEqual(
            (task["state"], task["why"], task["version"], task["author"], task["title"],
             task["text"], task["filed"], task["card"]),
            ("new", None, 1, "Ben Sample", "Ben Sample", "Please send the report.",
             self.clock.now, None))
        self.assertEqual((task["source"], task["conversation"], task["message"]),
                         ("teams", CHAT, str(SINCE + 5)))

    def test_only_an_id_of_thirteen_digits_is_a_message(self):
        sending = SINCE * 1_000_000 + 6  # 19 digits, as a message shows while it is sent
        rows = [said(5),
                {**said(6), "id": str(sending), "sent": sending},
                {**said(7), "id": str(SINCE + 7)[1:]},
                {**said(8), "id": "0" + str(SINCE + 8)[1:]},
                {**said(9), "id": str(SINCE + 9) + "\n"},
                {**said(10), "id": "17980000000x1"},
                {**said(11), "id": ""}]
        self.assertEqual(self.deliver(read(*rows))["filed"], 1)
        stored = self.connection.execute("SELECT id FROM messages").fetchall()
        self.assertEqual([row["id"] for row in stored], [str(SINCE + 5)])
        self.assertEqual(self.count("tasks"), 1)

    def test_a_message_read_again_is_stored_once_and_files_nothing_twice(self):
        self.deliver(read(said(5)))
        self.assertEqual(self.deliver(read(said(5)))["filed"], 0)
        self.assertEqual(self.deliver(read(said(5), said(5)))["filed"], 0)
        self.assertEqual(self.deliver(read(said(5)), client="c_2")["filed"], 0)
        self.assertEqual((self.count("messages"), self.count("tasks")), (1, 1))

    def test_the_same_id_in_another_conversation_is_another_message(self):
        self.assertEqual(self.deliver(read(said(5)), read(said(5), chat=OTHER_CHAT))["filed"], 2)
        self.assertEqual((self.count("messages"), self.count("tasks")), (2, 2))
        self.assertEqual([task["conversation"] for task in self.tasks.tasks("acme")],
                         [OTHER_CHAT, CHAT], "of two filed alike, the one made later is first")

    def test_a_change_of_the_words_the_quote_or_the_file_names_is_an_edit(self):
        changes = {"text": "Please send the report today.", "quote": "The report is late",
                   "files": ["report.pdf"]}
        for field, value in changes.items():
            with self.subTest(field=field):
                chat = f"19:{field}@thread.v2"
                self.deliver(read(said(5), chat=chat))
                self.assertEqual(self.deliver(read({**said(5), field: value}, chat=chat)),
                                 {"ok": True, "filed": 0, "closed": 0})
                asked = self.whole(chat)["asked"]
                self.assertEqual((asked[field], asked["edited"]), (value, True))

    def test_a_read_that_gives_the_same_words_is_no_edit(self):
        self.deliver(read(said(5, quote="Earlier", files=["a.pdf"])))
        self.deliver(read(said(5, quote="Earlier", files=["a.pdf"], images=3, author="B. S.")))
        asked = self.whole()["asked"]
        self.assertEqual((asked["edited"], asked["images"], asked["author"]),
                         (False, 0, "Ben Sample"))

    def test_a_read_without_words_leaves_a_stored_message_as_it_is(self):
        self.deliver(read(said(5, files=["a.pdf"])))
        self.deliver(read(said(5, text="", files=[])))
        asked = self.whole()["asked"]
        self.assertEqual((asked["text"], asked["files"], asked["edited"]),
                         ("Please send the report.", ["a.pdf"], False))

    def test_a_message_sent_before_the_reader_was_switched_on_is_context(self):
        rows = [said(-5, text="older"), said(0, text="at the switch"), said(1, text="after")]
        self.assertEqual(self.deliver(read(*rows))["filed"], 1)
        whole = self.whole()
        self.assertEqual(whole["text"], "after")
        self.assertEqual([(m["text"], m["context"]) for m in whole["earlier"]],
                         [("older", True), ("at the switch", True)])

    def test_a_row_given_as_context_is_no_work_whenever_it_was_sent(self):
        self.assertEqual(self.deliver(read(said(5, context=True), said(6)))["filed"], 1)
        whole = self.whole()
        self.assertEqual(whole["message"], str(SINCE + 6))
        self.assertEqual([m["context"] for m in whole["earlier"]], [True])
        self.assertEqual(self.deliver(read(said(5)))["filed"], 0, "read again, it is the same")

    def test_a_delivery_that_does_not_say_from_when_messages_are_work_is_refused_whole(self):
        for since in (None, 0, -1, True, float(SINCE), str(SINCE), 10 ** 13):
            with self.subTest(since=since):
                body = delivery(read(said(5)), since=since)
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                self.assertTrue(why.startswith("since "), why)
        body = delivery(read(said(5)))
        del body["since"]
        self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
        self.assertEqual(set(self.kept().values()), {0})

    def test_the_persons_own_message_files_nothing(self):
        names = ["User Name", "user  name", " USER NAME ", "User\u00a0Name", "U. Name"]
        rows = [said(5 + number, author=name) for number, name in enumerate(names)]
        result = self.deliver(read(*rows, said(20)), names=["User Name", "u. name"])
        self.assertEqual(result["filed"], 1)
        whole = self.whole()
        self.assertEqual(whole["author"], "Ben Sample")
        self.assertEqual([m["own"] for m in whole["earlier"]], [True] * 5)
        self.assertFalse(whole["asked"]["own"])

    def test_a_name_that_only_resembles_the_persons_is_somebody_else(self):
        rows = [said(5, author="User Name Jr"), said(6, author="User"), said(7, author="Name")]
        self.assertEqual(self.deliver(read(*rows), names=["User Name", " "])["filed"], 3)

    def test_a_message_of_teams_was_sent_at_the_moment_that_is_its_id(self):
        for sent in (SINCE + 6, SINCE + 4, SINCE, 0):
            with self.subTest(sent=sent):
                body = delivery(read(said(7), {**said(5), "sent": sent}))
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                self.assertTrue(why.startswith("reads[0].messages[1].sent "), why)
        self.assertEqual(set(self.kept().values()), {0})
        sending = SINCE * 1_000_000 + 6  # the id of a message that is still being sent
        body = delivery(read({**said(6), "id": str(sending)}))
        self.assertEqual(self.tasks.file("acme", "c_1", body)["filed"], 0,
                         "a row that is no message is passed over before that")
        self.assertEqual(self.count("messages"), 0)
        with mock.patch.object(tasks_module, "SOURCES", ("teams", "mail")):
            body = delivery(read({**said(5), "sent": SINCE + 99}), source="mail")
            self.assertEqual(self.tasks.file("acme", "c_1", body)["filed"], 1,
                             "the id of another application's message need not be a time")

    def test_a_delivery_that_names_nobody_as_the_person_is_refused(self):
        for names in (None, [], [""], [" "], "User Name", [7]):
            with self.subTest(names=names):
                body = delivery(read(said(5)), **{"self": names})
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                self.assertTrue(why.startswith("self"), why)
        self.assertEqual(self.count("messages"), 0)


class Since(TasksCase):
    """From which moment on a message is work is kept for the job and the application: the
    newest moment that any delivery of them carried."""

    def since(self, job="acme"):
        return self.tasks.plan(job, "teams")["since"]

    def test_no_moment_is_known_before_the_first_delivery(self):
        self.assertEqual(self.since(), 0)
        self.deliver()
        self.assertEqual(self.since(), SINCE)
        self.assertIs(type(self.since()), int)

    def test_of_two_computers_the_one_switched_on_later_says_what_is_work(self):
        """One computer was switched on at SINCE and the other 100 milliseconds later. A
        message sent between the two moments is work for neither, in whichever order the
        two deliver."""
        early = {"client": "c_1", "since": SINCE}
        late = {"client": "c_2", "since": SINCE + 100}
        with self.subTest(first="the computer that was switched on earlier"):
            self.assertEqual(self.deliver(read(said(40)), job="acme", **early)["filed"], 1)
            self.assertEqual(self.since("acme"), SINCE)
            self.assertEqual(self.deliver(read(said(50)), job="acme", **late)["filed"], 0,
                             "a newer moment moves the kept one, and its delivery goes by it")
            self.assertEqual(self.since("acme"), SINCE + 100)
            self.assertEqual(self.deliver(read(said(60)), job="acme", **early)["filed"], 0,
                             "an older moment changes nothing, and its delivery goes by "
                             "the kept one")
            self.assertEqual(self.since("acme"), SINCE + 100)
        with self.subTest(first="the computer that was switched on later"):
            self.assertEqual(self.deliver(job="globex", **late)["filed"], 0)
            self.assertEqual(self.deliver(read(said(50)), job="globex", **early)["filed"], 0)
            self.assertEqual(self.since("globex"), SINCE + 100)
            self.assertEqual(self.deliver(read(said(60)), job="globex", **late)["filed"], 0)
        for job in ("acme", "globex"):
            with self.subTest(job=job):
                rows = [said(100, "at the kept moment"), said(101, "after it")]
                self.assertEqual(self.deliver(read(*rows), job=job, **early)["filed"], 1)
                whole = self.whole(job=job)
                self.assertEqual(whole["text"], "after it")
                self.assertEqual([(m["id"], m["context"]) for m in whole["earlier"]][-3:],
                                 [(str(SINCE + 50), True), (str(SINCE + 60), True),
                                  (str(SINCE + 100), True)])

    def test_a_pass_that_failed_moves_the_moment_as_well(self):
        self.deliver(client="c_2", since=SINCE + 100, ok=False, error="not_connected")
        self.assertEqual(self.since(), SINCE + 100)
        self.assertEqual(self.deliver(read(said(50), said(101)))["filed"], 1)
        stored = self.connection.execute("SELECT context FROM messages ORDER BY id").fetchall()
        self.assertEqual([row["context"] for row in stored], [1, 0])

    def test_the_moment_is_kept_for_each_job(self):
        self.deliver(job="acme", since=SINCE + 100)
        self.assertEqual(self.deliver(read(said(50)), job="globex")["filed"], 1)
        self.assertEqual((self.since("acme"), self.since("globex"), self.since("initech")),
                         (SINCE + 100, SINCE, 0))

    def test_the_moment_is_kept_for_each_application(self):
        with mock.patch.object(tasks_module, "SOURCES", ("teams", "mail")):
            self.deliver(source="mail", since=SINCE + 100)
            self.assertEqual(self.deliver(read(said(50)))["filed"], 1)
            self.assertEqual((self.since(), self.tasks.plan("acme", "mail")["since"]),
                             (SINCE, SINCE + 100))


class Whole(TasksCase):
    """A page that is still drawing gives a row before its author's name or its content is
    there. Nothing comes of a message until a read gives both."""

    def setUp(self):
        super().setUp()
        self.answers = Answers()
        self.tasks = Tasks(self.connection, threading.RLock(), self.clock, self.answers)

    def stored(self, number=5):
        row = self.connection.execute("SELECT * FROM messages WHERE id = ?",
                                      (str(SINCE + number),)).fetchone()
        return dict(row)

    def test_a_row_read_without_an_author_is_no_task_until_a_read_gives_one(self):
        for author in ("", "  ", "\u00a0"):
            with self.subTest(author=author):
                self.assertEqual(self.deliver(read(said(5, author=author)))["filed"], 0)
        self.assertEqual((self.tasks.tasks("acme"), self.count("messages"), self.answers.asked),
                         ([], 1, []))
        self.clock.now += 60
        self.assertEqual(self.deliver(read(said(5))), {"ok": True, "filed": 1, "closed": 0})
        whole = self.whole()
        self.assertEqual((whole["author"], whole["version"], whole["filed"]),
                         ("Ben Sample", 1, self.clock.now))
        asked = whole["asked"]
        self.assertEqual((asked["author"], asked["own"], asked["edited"]),
                         ("Ben Sample", False, False))
        self.assertEqual(self.deliver(read(said(5)))["filed"], 0, "read again, it is the same")
        self.assertEqual(self.count("tasks"), 1)

    def test_the_persons_own_row_read_without_an_author_is_nobody_elses_task(self):
        """The person sent the draft that awaited, and the row was read before the page had
        drawn whose it is."""
        task = self.filed()
        draft = self.tasks.draft("acme", task, "It is attached.")["id"]
        self.answers.answer = {"draft": draft, "share": 1.0, "how": "same"}
        nameless = said(50, "It is attached.", author="")
        self.assertEqual(self.deliver(read(nameless)), {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual((self.answers.asked, self.count("tasks")), ([], 1))
        self.assertEqual(self.tasks.task("acme", task)["state"], "ready")
        self.assertEqual(self.deliver(read(own(50))), {"ok": True, "filed": 0, "closed": 1})
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["why"]), ("closed", "sent"))
        self.assertEqual([(m["id"], m["author"], m["own"]) for m in whole["later"]],
                         [(str(SINCE + 50), "User Name", True)])
        self.deliver(read(own(50)))
        self.assertEqual([message["id"] for message, _, _ in self.answers.asked],
                         [str(SINCE + 50)], "it is put to the function once")

    def test_a_row_read_without_content_is_no_task_until_a_read_gives_some(self):
        content = {"text": "Here is the chart.", "quote": "The chart, please",
                   "files": ["chart.png"], "images": 1}
        for field, value in content.items():
            with self.subTest(field=field):
                chat = f"19:{field}@thread.v2"
                empty = said(5, text=" \n")
                self.assertEqual(self.deliver(read(empty, chat=chat))["filed"], 0)
                self.assertEqual([task for task in self.tasks.tasks("acme")
                                  if task["conversation"] == chat], [])
                self.assertEqual(self.deliver(read({**empty, field: value}, chat=chat))["filed"],
                                 1)
                asked = self.whole(chat)["asked"]
                self.assertEqual((asked[field], asked["edited"]), (value, False),
                                 "its author changed nothing")
                self.assertEqual(self.deliver(read({**empty, field: value}, chat=chat))["filed"],
                                 0)
        self.assertEqual(self.count("tasks"), 4)

    def test_a_row_that_waits_for_its_content_is_in_no_answer_of_the_records(self):
        self.deliver(read(said(5, "first"), said(6, ""), said(7, "third")))
        later, earlier = self.tasks.tasks("acme")
        self.assertEqual((earlier["message"], later["message"]),
                         (str(SINCE + 5), str(SINCE + 7)))
        self.assertEqual([m["text"] for m in self.tasks.task("acme", earlier["id"])["later"]],
                         ["third"])
        self.assertEqual([m["text"] for m in self.tasks.task("acme", later["id"])["earlier"]],
                         ["first"])
        self.deliver(read(own(50)))
        [(_, _, others)] = self.answers.asked
        self.assertEqual([other["text"] for other in others], ["first", "third"])
        self.assertEqual(self.deliver(read(said(6, "second")))["filed"], 1)
        self.assertEqual([m["text"] for m in self.tasks.task("acme", earlier["id"])["later"]],
                         ["second", "third", "It is attached."])
        self.assertEqual([m["text"] for m in self.tasks.task("acme", later["id"])["earlier"]],
                         ["first", "second"])
        self.deliver(read(own(51)))
        self.assertEqual([other["text"] for other in self.answers.asked[-1][2]],
                         ["first", "second", "third", "It is attached."])

    def test_a_row_that_waits_is_stored_and_so_is_how_far_its_conversation_is_known(self):
        self.deliver(read(said(5), said(6, "")))
        self.assertEqual(self.tasks.plan("acme", "teams")["known"][CHAT]["last"], str(SINCE + 6))

    def test_a_later_read_that_is_not_whole_changes_nothing(self):
        self.deliver(read(said(5, "half a line", author="")))
        before = self.stored()
        for row in (said(5, "another half", author=" "), said(5, ""), said(5, "", author="")):
            with self.subTest(stored="not whole", row=row):
                self.assertEqual(self.deliver(read(row))["filed"], 0)
                self.assertEqual(self.stored(), before)
        self.deliver(read(said(6, files=["a.pdf"])))
        before = (self.stored(6), self.tasks.tasks("acme"))
        for row in (said(6, "Changed.", author=""), said(6, " ")):
            with self.subTest(stored="whole", row=row):
                self.assertEqual(self.deliver(read(row))["filed"], 0)
                self.assertEqual((self.stored(6), self.tasks.tasks("acme")), before)
        self.assertEqual(before[0]["text"], "Please send the report.")

    def test_the_read_that_gives_a_row_whole_is_its_first(self):
        """The stored row takes everything from that read, and what comes of it is what
        comes of a message that is read whole at once."""
        self.deliver(read(said(5, "", author="B.")))
        row = said(5, "Here it is.", quote="Please send", files=["a.pdf"], images=2)
        self.assertEqual(self.deliver(read(row))["filed"], 1)
        self.assertEqual(self.whole()["asked"], {
            "id": str(SINCE + 5), "author": "Ben Sample", "own": False, "sent": SINCE + 5,
            "text": "Here it is.", "quote": "Please send", "files": ["a.pdf"], "images": 2,
            "edited": False, "context": False})
        with self.subTest("the reader gives the whole row as context"):
            self.deliver(read(said(6, "")))
            self.assertEqual(self.deliver(read(said(6, "Earlier.", context=True)))["filed"], 0)
            self.assertEqual((self.stored(6)["context"], self.stored(6)["text"]),
                             (1, "Earlier."))
        with self.subTest("the row was given as context before it was whole"):
            self.deliver(read(said(107, "", context=True)))
            self.assertEqual(self.deliver(read(said(107, "Now with words.")))["filed"], 1)
            self.assertEqual(self.stored(107)["context"], 0)
        with self.subTest("the moment the job goes by has moved past the row meanwhile"):
            self.deliver(read(said(8, "")))
            self.assertEqual(self.deliver(read(said(8, "Earlier.")), since=SINCE + 100)["filed"],
                             0)
            self.assertEqual(self.stored(8)["context"], 1)
        self.assertEqual(self.count("tasks"), 2)

    def test_a_picture_alone_is_content_and_words_that_come_after_it_are_an_edit(self):
        self.assertEqual(self.deliver(read(said(5, "", images=1)))["filed"], 1)
        self.assertEqual(self.deliver(read(said(5, "The chart.", images=1)))["filed"], 0)
        asked = self.whole()["asked"]
        self.assertEqual((asked["text"], asked["edited"]), ("The chart.", True))
        self.assertEqual(self.count("tasks"), 1)


class Delivery(TasksCase):
    def test_a_body_that_fails_a_check_is_refused_whole_and_the_refusal_names_the_field(self):
        message = "reads[0].messages[0]"
        cases = [
            ("the delivery", []),
            ("the delivery", "teams"),
            ("source", delivery(source="mail")),
            ("source", delivery(source=None)),
            ("source", delivery(source=["teams"])),
            ("ok", delivery(ok=1)),
            ("ok", delivery(ok=None)),
            ("error", delivery(error=None)),
            ("detail", delivery(detail=7)),
            ("seconds", delivery(seconds="9")),
            ("seconds", delivery(seconds=None)),
            ("seconds", delivery(seconds=True)),
            ("seconds", delivery(seconds=-1)),
            ("seconds", delivery(seconds=-0.001)),
            ("seconds", delivery(seconds=3600)),
            ("seconds", delivery(seconds=3600.0)),
            ("seconds", delivery(seconds=float("nan"))),
            ("seconds", delivery(seconds=float("inf"))),
            ("seconds", delivery(seconds=10 ** 400)),
            ("frames", delivery(frames=[])),
            ("frames.asked", delivery(frames={"asked": 1.5})),
            ("frames.late", delivery(frames={"late": -1})),
            ("frames.redraws", delivery(frames={"redraws": True})),
            ("frames.worst", delivery(frames={"worst": "0.4"})),
            ("frames.redraw", delivery(frames={"redraw": 11})),
            ("list", delivery(list={})),
            ("list[0]", delivery(list=["19:abc"])),
            ("list[0].id", with_listed(id="")),
            ("list[0].id", with_listed(id=5)),
            ("list[0].title", with_listed(title=None)),
            ("list[0].section", with_listed(section=1)),
            ("list[0].index", with_listed(index=-1)),
            ("list[0].index", with_listed(index="0")),
            ("list[0].unread", with_listed(unread=0)),
            ("reads", delivery(reads={})),
            ("reads[0]", delivery(reads=[None])),
            ("reads[0].id", with_read(id="")),
            ("reads[0].id", with_read(id=None)),
            ("reads[0].ok", with_read(ok="yes")),
            ("reads[0].ok", with_read(ok=None)),
            ("reads[0].skipped", with_read(skipped=1)),
            ("reads[0].title", with_read(title=None)),
            ("reads[0].complete", with_read(complete="no")),
            ("reads[0].mark", with_read(mark=None)),
            ("reads[0].mark", with_read(mark="kept")),
            ("reads[0].mark", with_read(mark="Lost")),
            ("reads[0].mark", with_read(mark=" lost")),
            ("reads[0].mark", delivery({"id": CHAT, "ok": False, "error": "not_open",
                                        "mark": "gone"})),
            ("reads[0].messages", with_read(messages="none")),
            (message, with_read(messages=[[]])),
            (message + ".id", with_message(id=SINCE + 5)),
            (message + ".id", with_message(id=None)),
            (message + ".author", with_message(author=None)),
            (message + ".sent", with_message(sent=str(SINCE + 5))),
            (message + ".sent", with_message(sent=-1)),
            (message + ".sent", with_message(sent=10 ** 13)),
            (message + ".sent", with_message(sent=True)),
            (message + ".text", with_message(text=None)),
            (message + ".quote", with_message(quote=5)),
            (message + ".files", with_message(files="a.pdf")),
            (message + ".files[0]", with_message(files=[5])),
            (message + ".images", with_message(images=-1)),
            (message + ".images", with_message(images=2 ** 31)),
            (message + ".context", with_message(context="no")),
        ]
        for field, body in cases:
            with self.subTest(field=field, body=body):
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                self.assertTrue(why.startswith(field + " "), why)
        self.assertEqual(set(self.kept().values()), {0})

    def test_a_delivery_is_refused_whole_for_a_fault_in_its_last_row(self):
        body = delivery(read(said(5)), read(said(6), {**said(7), "text": None}, chat=OTHER_CHAT),
                        **{"list": [LISTED]})
        self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
        self.assertEqual(set(self.kept().values()), {0})

    def test_a_refusal_never_repeats_what_the_delivery_holds(self):
        word = "tangerine"
        bodies = [with_message(text=word * 700), with_message(quote=word * 70),
                  with_message(files=[word] * 11), with_message(files=[word, 5]),
                  with_message(author=[word]), with_message(sent=word),
                  with_message(images=word), with_message(context=word),
                  with_read(title=[word]), with_read(mark={word: word}), with_read(ok=word),
                  with_read(mark=word), with_message(sent=SINCE + 6),
                  with_listed(title=[word]), with_listed(index=word),
                  delivery(source=word), delivery(since=word), delivery(seconds=word),
                  delivery(error=[word]), delivery(detail=[word]), delivery(frames=word),
                  delivery(**{"self": [word, 5]}), delivery(**{"self": word})]
        for body in bodies:
            why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
            self.assertNotIn(word, why)

    def test_what_a_delivery_may_hold(self):
        def chats(count):
            return [{**LISTED, "id": f"19:{number}@thread.v2"} for number in range(count)]

        limits = [
            ("reads[0].messages[0].text", 6000, lambda n: with_message(text="x" * n)),
            ("reads[0].messages[0].quote", 600, lambda n: with_message(quote="x" * n)),
            ("reads[0].messages[0].files", 10, lambda n: with_message(files=["a.pdf"] * n)),
            ("list", 200, lambda n: delivery(**{"list": chats(n)})),
            ("reads", 50, lambda n: delivery(*[read(chat=row["id"]) for row in chats(n)])),
            ("reads[0].messages", 500,
             lambda n: delivery(read(*[said(number) for number in range(1, n + 1)]))),
        ]
        for field, most, body in limits:
            with self.subTest(field=field):
                self.assertTrue(self.tasks.file("acme", "c_1", body(most))["ok"])
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body(most + 1))
                self.assertTrue(why.startswith(field + " "), why)
        self.assertEqual(self.count("messages"), 500)

    def test_a_delivery_may_leave_out_what_has_a_plain_meaning_when_absent(self):
        bare = {"id": str(SINCE + 5), "author": "Ben Sample", "sent": SINCE + 5,
                "text": "Please send the report."}
        body = {"source": "teams", "since": SINCE, "self": ["User Name"], "seconds": 9.25,
                "ok": True, "list": [{"id": CHAT}],
                "reads": [{"id": CHAT, "ok": True, "messages": [bare], "more": "ignored"},
                          {"id": OTHER_CHAT, "skipped": True},
                          {"id": "19:ghi@thread.v2", "ok": False, "error": "not_open"}]}
        self.assertEqual(self.tasks.file("acme", "c_1", body),
                         {"ok": True, "filed": 1, "closed": 0})
        asked = self.whole()["asked"]
        self.assertEqual((asked["quote"], asked["files"], asked["images"], asked["context"]),
                         ("", [], 0, False))

    def test_a_delivery_says_how_long_its_pass_took(self):
        for seconds in (0, 0.0, 30, 3599.999):
            with self.subTest(seconds=seconds):
                self.assertTrue(self.tasks.file("acme", "c_1", delivery(seconds=seconds))["ok"])
                [health] = self.tasks.reader("acme")
                self.assertEqual(health["seconds"], seconds)
        body = delivery(read(said(5)))
        del body["seconds"]
        why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
        self.assertTrue(why.startswith("seconds "), why)
        self.assertEqual(self.count("messages"), 0)

    def test_a_delivery_that_says_when_its_pass_ended_is_filed_as_if_it_did_not(self):
        """The server's own clock says when a conversation was read. What a body says of the
        clock of the computer that read is not looked at."""
        for ended in (1_798_120_000.0, "yesterday", None):
            with self.subTest(ended=ended):
                chat = f"19:{ended}@thread.v2"
                self.deliver(read(said(5), chat=chat), seconds=30, ended=ended)
                self.assertEqual(self.tasks.plan("acme", "teams")["known"][chat]["age"], 30.0)

    def test_a_pass_that_failed_files_nothing_of_what_it_carries(self):
        result = self.deliver(read(said(5)), ok=False, error="not_connected",
                              detail="Chrome is closed or the extension is not connected.")
        self.assertEqual(result, {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual((self.count("messages"), self.count("tasks")), (0, 0))

    def test_a_read_that_failed_or_was_skipped_files_nothing(self):
        result = self.deliver({**read(said(5)), "ok": False, "error": "not_open"},
                              {**read(said(6), chat=OTHER_CHAT), "skipped": True})
        self.assertEqual(result["filed"], 0)
        self.assertEqual((self.count("messages"), self.count("tasks")), (0, 0))

    def test_a_delivery_that_fails_while_it_is_filed_leaves_nothing(self):
        self.deliver(read(said(5)))
        before = self.kept()
        broken = Tasks(Failing(self.connection, "INTO tasks"), threading.RLock(), self.clock)
        body = delivery(read(said(6, author="User Name"), said(7)), read(said(8), chat=OTHER_CHAT))
        with self.assertRaises(sqlite3.OperationalError):
            broken.file("acme", "c_1", body)
        self.assertEqual(self.kept(), before)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.tasks.file("acme", "c_1", body)["filed"], 2)

    def test_one_delivery_has_one_filing_time(self):
        self.clock.step = 1.0
        self.deliver(read(said(5), said(6)), read(said(7), chat=OTHER_CHAT))
        filed = {task["filed"] for task in self.tasks.tasks("acme")}
        self.assertEqual(len(filed), 1)
        self.deliver(read(said(8)))
        self.assertEqual(len({task["filed"] for task in self.tasks.tasks("acme")}), 2)

    def test_half_a_character_pair_does_not_fail_a_delivery(self):
        """A text that was cut in the page can end in the first half of a pair, which no
        file can hold."""
        half = "Thank you \ud83d"
        row = said(5, text=half, quote=half, files=[half], author=half)
        listed = {**LISTED, "title": half}
        self.assertEqual(self.deliver(read(row, title=half), **{"list": [listed]})["filed"], 1)
        whole = self.whole()
        self.assertEqual((whole["asked"]["text"], whole["asked"]["quote"], whole["asked"]["files"],
                          whole["author"], whole["title"]),
                         ("Thank you \ufffd", "Thank you \ufffd", ["Thank you \ufffd"],
                          "Thank you \ufffd", "Thank you \ufffd"))
        self.assertEqual(self.deliver(read(row))["filed"], 0)
        self.assertFalse(self.whole()["asked"]["edited"], "read again, it is the same message")

    def test_a_delivery_in_progress_keeps_a_second_writer_out(self):
        other = Tasks(self.open(timeout=0.05), threading.RLock())
        tried = []

        def clock():
            # The first delivery asks for its filing time inside its transaction.
            try:
                other.file("acme", "c_2", delivery(read(said(5))))
                tried.append("filed")
            except sqlite3.OperationalError:
                tried.append("kept out")
            return 1_798_120_005.0

        self.tasks.clock = clock
        self.assertEqual(self.deliver(read(said(5)))["filed"], 1)
        self.assertEqual(tried, ["kept out"])
        self.assertEqual(other.file("acme", "c_2", delivery(read(said(5))))["filed"], 0)
        self.assertEqual(self.count("tasks"), 1)

    def test_two_threads_on_one_connection_file_one_after_the_other(self):
        started, done, waited = threading.Event(), threading.Event(), []

        def second():
            started.set()
            self.tasks.file("acme", "c_2", delivery(read(said(6))))
            done.set()

        thread = threading.Thread(target=second)
        self.addCleanup(thread.join, 10)

        def clock():
            # Asked by the first delivery inside its transaction, and later by the second.
            if not thread.is_alive() and not done.is_set():
                thread.start()
                started.wait(10)
                waited.append(done.wait(0.2))
            return 1_798_120_005.0

        self.tasks.clock = clock
        self.assertEqual(self.deliver(read(said(5)))["filed"], 1)
        self.assertTrue(done.wait(10), "the second delivery was filed once the first had ended")
        self.assertEqual(waited, [False], "and not before")
        self.assertEqual(self.count("tasks"), 2)


class Transactions(TasksCase):
    """Every change is one transaction on a connection that is the whole server's."""

    def test_a_commit_that_fails_leaves_no_transaction_open(self):
        writes = {
            "file": lambda tasks, task: tasks.file("acme", "c_1", delivery(read(said(90)))),
            "draft": lambda tasks, task: tasks.draft("acme", task, "It is attached."),
            "card": lambda tasks, task: tasks.card("acme", task, "card-1", "blocked", "Asked."),
            "close": lambda tasks, task: tasks.close("acme", task, "dismissed", "Not for me."),
        }
        for number, (kind, write) in enumerate(writes.items()):
            with self.subTest(kind=kind):
                task = self.filed(5 + number)
                before = (self.kept(), self.tasks.task("acme", task))
                broken = Tasks(Failing(self.connection, "COMMIT", once=True), threading.RLock(),
                               self.clock)
                with self.assertRaises(sqlite3.OperationalError):
                    write(broken, task)
                self.assertFalse(self.connection.in_transaction)
                self.assertEqual((self.kept(), self.tasks.task("acme", task)), before,
                                 "nothing of the write is kept")
                # The next write, of another kind, finds the connection free.
                if kind == "file":
                    self.assertEqual(broken.draft("acme", task, "It is attached.")["task"], task)
                else:
                    body = delivery(read(said(50 + number)))
                    self.assertEqual(broken.file("acme", "c_1", body)["filed"], 1)

    def test_a_failure_that_ended_the_transaction_is_not_rolled_back_once_more(self):
        failing = Failing(self.connection, "INTO tasks", ends=True)
        broken = Tasks(failing, threading.RLock(), self.clock)
        with self.assertRaises(sqlite3.OperationalError) as caught:
            broken.file("acme", "c_1", delivery(read(said(5))))
        self.assertIn("INTO tasks", str(caught.exception))
        self.assertNotIn("ROLLBACK", failing.statements)
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(set(self.kept().values()), {0})

    def test_the_first_error_is_the_one_raised_when_the_rollback_fails_as_well(self):
        broken = Tasks(Failing(self.connection, "COMMIT", "ROLLBACK"), threading.RLock(),
                       self.clock)
        with self.assertRaises(sqlite3.OperationalError) as caught:
            broken.file("acme", "c_1", delivery(read(said(5))))
        self.assertIn("COMMIT", str(caught.exception))
        self.connection.execute("ROLLBACK")


class Versions(TasksCase):
    def test_a_version_of_a_message_exists_once(self):
        self.deliver(read(said(5)))
        row = dict(self.connection.execute("SELECT * FROM tasks").fetchone())
        del row["id"]
        insert = f"INSERT INTO tasks ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})"
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(insert, list(row.values()))
        others = ({"job": "globex"}, {"source": "mail"}, {"conversation": OTHER_CHAT},
                  {"message": str(SINCE + 6)}, {"version": 2})
        for other in others:
            self.connection.execute(insert, list({**row, **other}.values()))
        self.assertEqual(self.count("tasks") + self.count("tasks", "globex"), 6)

    def test_filing_a_version_again_changes_nothing(self):
        """A message whose row is gone reads as new. Its task is there, and stays as it is."""
        self.deliver(read(said(5)))
        before = self.tasks.tasks("acme")
        self.connection.execute("DELETE FROM messages")
        self.clock.now += 60
        self.assertEqual(self.deliver(read(said(5)))["filed"], 0)
        self.assertEqual(self.tasks.tasks("acme"), before)
        self.assertEqual(len(before), 1)


class Cards(TasksCase):
    def test_a_card_that_works_takes_a_task_that_waits(self):
        task = self.filed()
        got = self.tasks.card("acme", task, "card-1", "working")
        self.assertEqual((got["id"], got["state"], got["why"], got["card"]),
                         (task, "working", None, "card-1"))
        self.assertEqual(self.tasks.tasks("acme", "working"), [got])
        self.assertEqual(self.tasks.card("acme", task, " card-1 ", "working"), got)

    def test_a_card_that_works_again_does_not_take_back_a_task_whose_draft_awaits(self):
        task = self.brought("ready")
        self.assertEqual(self.tasks.card("acme", task, f"card-{task}", "working")["state"], "ready")

    def test_a_card_that_is_blocked_keeps_the_state_and_stores_the_note(self):
        task = self.filed()
        got = self.tasks.card("acme", task, "card-1", "blocked", "The sign-in was refused.")
        self.assertEqual((got["state"], got["note"], got["card"]),
                         ("new", "The sign-in was refused.", "card-1"))
        self.tasks.card("acme", task, "card-1", "working")
        got = self.tasks.card("acme", task, "card-1", "blocked", "No answer in time.")
        self.assertEqual((got["state"], got["note"]), ("working", "No answer in time."))
        self.tasks.draft("acme", task, "It is attached.")
        got = self.tasks.card("acme", task, "card-1", "blocked", "Blocked after the draft.")
        self.assertEqual((got["state"], got["why"], got["note"]),
                         ("ready", None, "Blocked after the draft."))

    def test_a_report_without_a_note_leaves_the_note(self):
        task = self.filed()
        self.tasks.card("acme", task, "card-1", "blocked", "The sign-in was refused.")
        self.assertEqual(self.tasks.card("acme", task, "card-1", "working")["note"],
                         "The sign-in was refused.")

    def test_a_card_that_ended_without_a_draft_closes_its_task_as_no_reply(self):
        for number, before in enumerate(("new", "working")):
            with self.subTest(before=before):
                task = self.brought(before, 5 + number)
                self.clock.now += 60
                got = self.tasks.card("acme", task, f"card-{task}", "ended", "Only a greeting.")
                self.assertEqual((got["state"], got["why"], got["note"], got["closed"]),
                                 ("closed", "no_reply", "Only a greeting.", self.clock.now))

    def test_a_card_that_ended_leaves_a_task_whose_draft_awaits_the_person(self):
        task = self.brought("ready")
        got = self.tasks.card("acme", task, f"card-{task}", "ended", "Drafted.")
        self.assertEqual((got["state"], got["why"], got["closed"], got["note"]),
                         ("ready", None, None, "Drafted."))
        self.assertEqual([draft["state"] for draft in self.tasks.task("acme", task)["drafts"]],
                         ["ready"])

    def test_a_report_about_a_closed_task_changes_nothing_but_the_note(self):
        task = self.filed()
        closed = self.tasks.close("acme", task, "dismissed", "Not for me.")
        self.clock.now += 60
        for state in ("queued", "working", "blocked", "ended"):
            with self.subTest(state=state):
                got = self.tasks.card("acme", task, "card-1", state, f"Said when {state}.")
                self.assertEqual(got, {**closed, "note": f"Said when {state}."})
        self.assertEqual(self.tasks.card("acme", task, "card-1", "ended")["note"],
                         "Said when ended.")

    def test_a_card_that_is_queued_is_kept_and_takes_nothing(self):
        """The card exists and nobody has taken it, so the task still waits."""
        task = self.filed()
        got = self.tasks.card("acme", task, "card-1", "queued")
        self.assertEqual((got["state"], got["why"], got["card"], got["note"]),
                         ("new", None, "card-1", ""))
        self.assertEqual(self.tasks.tasks("acme", "new"), [got])
        self.assertEqual(self.deliver(read(said(5, "Please send the budget.")))["filed"], 0)
        [only] = self.tasks.tasks("acme")
        self.assertEqual((only["id"], only["version"], only["state"], only["card"], only["text"]),
                         (task, 1, "new", "card-1", "Please send the budget."),
                         "an edit still replaces the words of the task")
        self.refused("not_allowed", self.tasks.card, "acme", task, "card-2", "queued")
        self.assertEqual(self.tasks.card("acme", task, "card-1", "working")["state"], "working")
        got = self.tasks.card("acme", task, "card-1", "queued", "Back in the queue.")
        self.assertEqual((got["state"], got["note"]), ("working", "Back in the queue."),
                         "a task that was taken is not given back")

    def test_what_each_of_the_four_reports_makes_of_a_task_that_waits(self):
        becomes = {"queued": ("new", None), "working": ("working", None),
                   "blocked": ("new", None), "ended": ("closed", "no_reply")}
        self.assertEqual(tuple(becomes), tasks_module.CARD_STATES)
        for number, (state, (after, why)) in enumerate(becomes.items()):
            with self.subTest(state=state):
                task = self.filed(5 + number)
                got = self.tasks.card("acme", task, f"card-{number}", state)
                self.assertEqual((got["state"], got["why"], got["card"]),
                                 (after, why, f"card-{number}"))

    def test_a_task_has_one_card(self):
        task = self.filed()
        self.tasks.card("acme", task, "card-1", "working")
        self.refused("not_allowed", self.tasks.card, "acme", task, "card-2", "blocked", "Another.")
        self.refused("not_allowed", self.tasks.card, "acme", task, "card-2", "ended")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["card"], whole["note"]), ("working", "card-1", ""))
        self.tasks.close("acme", task, "dismissed")
        self.refused("not_allowed", self.tasks.card, "acme", task, "card-2", "blocked", "Another.")
        self.assertEqual(self.tasks.task("acme", task)["note"], "")

    def test_a_card_may_be_named_by_a_number(self):
        task = self.filed()
        self.assertEqual(self.tasks.card("acme", task, 17, "working")["card"], "17")
        self.assertEqual(self.tasks.card("acme", task, "17", "blocked")["card"], "17")

    def test_a_report_that_cannot_be_read_is_refused(self):
        task = self.filed()
        reports = (("card-1", "done", ""), ("card-1", None, ""), ("card-1", ["working"], ""),
                   ("", "working", ""), (" ", "working", ""), (None, "working", ""),
                   (True, "working", ""), (1.5, "working", ""), ("card-1", "working", None))
        for card, state, note in reports:
            with self.subTest(card=card, state=state, note=note):
                self.refused("bad_request", self.tasks.card, "acme", task, card, state, note)
        self.refused("not_found", self.tasks.card, "acme", 999, "card-1", "working")
        self.refused("not_found", self.tasks.card, "globex", task, "card-1", "working")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["card"]), ("new", None))


class Drafts(TasksCase):
    def test_a_draft_makes_its_task_ready_at_once(self):
        for number, before in enumerate(("new", "working")):
            with self.subTest(before=before):
                task = self.brought(before, 5 + number)
                self.clock.now += 30
                got = self.tasks.draft("acme", task, "It is attached.")
                self.assertEqual(got, {"id": got["id"], "task": task, "conversation": CHAT,
                                       "state": "ready", "text": "It is attached.",
                                       "created": self.clock.now, "replaced": None,
                                       "sent": None})
                whole = self.tasks.task("acme", task)
                self.assertEqual((whole["state"], whole["why"], whole["drafts"]),
                                 ("ready", None, [{**got, **UNSOURCED}]))

    def test_a_newer_draft_supersedes_the_one_that_awaited_the_person(self):
        task = self.filed()
        made = self.clock.now
        first = self.tasks.draft("acme", task, "It is attached.")
        self.clock.now += 30
        second = self.tasks.draft("acme", task, "It is attached, with the chart.")
        self.clock.now += 30
        third = self.tasks.draft("acme", task, "It is attached, with both charts.")
        drafts = self.tasks.task("acme", task)["drafts"]
        self.assertEqual([(d["id"], d["state"], d["created"], d["replaced"]) for d in drafts],
                         [(first["id"], "superseded", made, made + 30),
                          (second["id"], "superseded", made + 30, made + 60),
                          (third["id"], "ready", made + 60, None)])
        self.assertEqual(self.tasks.task("acme", task)["state"], "ready")

    def test_a_draft_supersedes_no_draft_of_another_task(self):
        one, two = self.filed(5), self.filed(6, chat=OTHER_CHAT)
        self.tasks.draft("acme", one, "The first answer.")
        self.assertEqual(self.tasks.draft("acme", two, "The second answer.")["conversation"],
                         OTHER_CHAT)
        for task in (one, two):
            self.assertEqual([d["state"] for d in self.tasks.task("acme", task)["drafts"]],
                             ["ready"])

    def test_a_draft_without_words_or_with_too_many_is_refused(self):
        task = self.filed()
        for text in ("", "  \n\t ", "x" * 6001, None, 5, ["It is attached."]):
            with self.subTest(text=text):
                why = self.refused("bad_request", self.tasks.draft, "acme", task, text)
                self.assertTrue(why.startswith("text "), why)
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["drafts"]), ("new", []))
        self.assertEqual(self.tasks.draft("acme", task, "x" * 6000)["state"], "ready")

    def test_the_words_of_a_draft_are_kept_as_they_were_given(self):
        task = self.filed()
        self.assertEqual(self.tasks.draft("acme", task, " It is attached.\n")["text"],
                         " It is attached.\n")
        self.assertEqual(self.tasks.draft("acme", task, "Thank you \ud83d")["text"],
                         "Thank you \ufffd", "but for half a character pair")

    def test_a_closed_task_takes_no_draft(self):
        task = self.brought("closed")
        self.refused("not_allowed", self.tasks.draft, "acme", task, "It is attached.")
        self.assertEqual(self.tasks.task("acme", task)["drafts"], [])
        self.refused("not_found", self.tasks.draft, "acme", 999, "It is attached.")
        self.refused("not_found", self.tasks.draft, "globex", task, "It is attached.")


class Closing(TasksCase):
    def test_the_person_dismisses_a_task_from_any_open_state(self):
        for number, before in enumerate(("new", "working", "ready")):
            with self.subTest(before=before):
                task = self.brought(before, 5 + number)
                self.clock.now += 60
                got = self.tasks.close("acme", task, "dismissed", "Answered by telephone.")
                self.assertEqual((got["id"], got["state"], got["why"], got["note"], got["closed"]),
                                 (task, "closed", "dismissed", "Answered by telephone.",
                                  self.clock.now))
        self.assertEqual(self.tasks.tasks("acme", "open"), [])

    def test_a_task_without_a_draft_is_closed_as_no_reply(self):
        for number, before in enumerate(("new", "working")):
            with self.subTest(before=before):
                task = self.brought(before, 5 + number)
                got = self.tasks.close("acme", task, "no_reply")
                self.assertEqual((got["state"], got["why"], got["note"]),
                                 ("closed", "no_reply", ""))

    def test_a_task_whose_draft_awaits_the_person_is_not_closed_as_no_reply(self):
        task = self.brought("ready")
        self.refused("not_allowed", self.tasks.close, "acme", task, "no_reply", "Nothing to send.")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["note"], [d["state"] for d in whole["drafts"]]),
                         ("ready", "", ["ready"]))

    def test_closing_a_closed_task_answers_what_it_is_and_changes_nothing(self):
        task = self.filed()
        first = self.tasks.close("acme", task, "dismissed", "Not for me.")
        self.clock.now += 60
        self.assertEqual(self.tasks.close("acme", task, "no_reply", "Nothing to send."), first)
        self.assertEqual(self.tasks.close("acme", task, "dismissed"), first)
        self.assertEqual(self.tasks.tasks("acme"), [first])

    def test_a_draft_stops_awaiting_the_person_when_its_task_is_dismissed(self):
        task = self.brought("ready")
        self.clock.now += 60
        self.tasks.close("acme", task, "dismissed")
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual((draft["state"], draft["replaced"]), ("superseded", self.clock.now))

    def test_closing_without_a_note_leaves_the_note(self):
        task = self.filed()
        self.tasks.card("acme", task, "card-1", "blocked", "The sign-in was refused.")
        self.assertEqual(self.tasks.close("acme", task, "no_reply")["note"],
                         "The sign-in was refused.")

    def test_a_change_that_fails_halfway_leaves_the_task_as_it_was(self):
        """Each change is several statements, and a task must never keep half of one: a task
        that is ready without a draft that awaits the person, or a card on a task that the
        report did not close."""
        changes = [
            ("INTO drafts", lambda tasks, task: tasks.draft("acme", task, "A second answer.")),
            ("UPDATE tasks SET state", lambda tasks, task: tasks.close("acme", task, "dismissed",
                                                                     "Not for me.")),
            ("SET card", lambda tasks, task: tasks.card("acme", task, f"card-{task}", "blocked",
                                                        "No answer in time.")),
        ]
        for number, (statement, change) in enumerate(changes):
            with self.subTest(statement=statement):
                task = self.brought("ready", 5 + number)
                before = self.tasks.task("acme", task)
                broken = Tasks(Failing(self.connection, statement), threading.RLock(), self.clock)
                with self.assertRaises(sqlite3.OperationalError):
                    change(broken, task)
                self.assertFalse(self.connection.in_transaction)
                self.assertEqual(self.tasks.task("acme", task), before)
                self.assertEqual([draft["state"] for draft in before["drafts"]], ["ready"])

    def test_a_closing_that_cannot_be_read_is_refused(self):
        task = self.filed()
        for why in ("sent", "answered", "gone", "", None, ["dismissed"]):
            with self.subTest(why=why):
                self.refused("bad_request", self.tasks.close, "acme", task, why)
        self.refused("bad_request", self.tasks.close, "acme", task, "dismissed", None)
        self.refused("not_found", self.tasks.close, "acme", 999, "dismissed")
        self.refused("not_found", self.tasks.close, "globex", task, "dismissed")
        self.assertEqual(self.tasks.task("acme", task)["state"], "new")

    def test_tasks_are_listed_by_state(self):
        ids = {state: self.brought(state, 5 + number, chat=f"19:{state}@thread.v2")
               for number, state in enumerate(("new", "working", "ready", "closed"))}
        for state, task in ids.items():
            with self.subTest(state=state):
                self.assertEqual([t["id"] for t in self.tasks.tasks("acme", state)], [task])
        self.assertEqual([t["id"] for t in self.tasks.tasks("acme", "open")],
                         [ids["ready"], ids["working"], ids["new"]])
        self.assertEqual(len(self.tasks.tasks("acme")), 4)


class Edits(TasksCase):
    def edit(self, chat=CHAT, text="Please send the report today.", **more):
        return self.deliver(read(said(5, text=text), chat=chat), **more)["filed"]

    def versions(self, chat=CHAT):
        return [(task["version"], task["state"]) for task in self.tasks.tasks("acme")
                if task["conversation"] == chat]

    def test_an_edit_of_a_task_nobody_has_taken_only_changes_its_words(self):
        task = self.filed()
        self.assertEqual(self.edit(), 0)
        [only] = self.tasks.tasks("acme")
        self.assertEqual((only["id"], only["version"], only["state"], only["text"]),
                         (task, 1, "new", "Please send the report today."))

    def test_an_edit_of_a_task_that_was_taken_is_a_new_task(self):
        for before in ("working", "ready", "closed"):
            with self.subTest(before=before):
                chat = f"19:{before}@thread.v2"
                task = self.brought(before, chat=chat)
                old = self.tasks.task("acme", task)
                self.clock.now += 60
                self.assertEqual(self.edit(chat), 1)
                newer, older = [t for t in self.tasks.tasks("acme") if t["conversation"] == chat]
                self.assertEqual(
                    (newer["version"], newer["state"], newer["card"], newer["filed"]),
                    (2, "new", None, self.clock.now))
                self.assertEqual((older["id"], newer["message"]), (task, older["message"]))
                self.assertEqual(self.tasks.task("acme", newer["id"])["drafts"], [])
                now = self.tasks.task("acme", task)
                replaced = {} if before == "closed" else {
                    "state": "closed", "who": "nobody", "why": "replaced",
                    "closed": self.clock.now, "draft": None,
                    "drafts": [{**draft, "state": "superseded", "replaced": self.clock.now}
                               for draft in old["drafts"]]}
                self.assertEqual(now, {**old, "asked": {**old["asked"], "edited": True},
                                       **replaced},
                                 "but for the mark that its message was edited since")
                self.assertEqual((old["text"], newer["text"]),
                                 ("Please send the report.", "Please send the report today."))

    def test_each_edit_of_a_version_that_was_taken_files_the_next(self):
        self.brought("working")
        self.assertEqual(self.edit(), 1)
        self.assertEqual(self.edit(text="Please send the report by noon."), 0)
        self.assertEqual(self.versions(), [(2, "new"), (1, "closed")])
        self.tasks.card("acme", self.whole()["id"], "card-2", "working")
        self.assertEqual(self.edit(text="Please send the report by ten."), 1)
        self.assertEqual(self.versions(), [(3, "new"), (2, "closed"), (1, "closed")])
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")],
                         ["Please send the report by ten.", "Please send the report by noon.",
                          "Please send the report."])

    def test_an_edit_of_a_message_that_never_was_a_task_files_nothing(self):
        """What was read as context first is no task, also when a later read gives it with
        other words and no longer as context."""
        self.deliver(read(said(5, context=True), said(6, author="User Name")))
        changed = [said(5, text="Changed since."),
                   said(6, text="Changed since.", author="User Name")]
        self.assertEqual(self.deliver(read(*changed)), {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual(self.tasks.tasks("acme"), [])
        stored = self.connection.execute("SELECT text, edited FROM messages").fetchall()
        self.assertEqual([tuple(row) for row in stored], [("Changed since.", 1)] * 2)

    def test_an_edit_that_reads_as_context_files_nothing(self):
        """A reader that was switched off and on again gives what came before as context."""
        self.brought("working")
        self.assertEqual(self.edit(since=SINCE + 100), 0)
        self.assertEqual(self.versions(), [(1, "working")])
        self.assertEqual(self.whole()["text"], "Please send the report.",
                         "the task that was taken keeps the words it was taken with")
        [stored] = self.connection.execute("SELECT text, edited FROM messages").fetchall()
        self.assertEqual(tuple(stored), ("Please send the report today.", 1))

    def test_an_edit_that_reads_as_context_still_changes_the_words_of_a_task_that_waits(self):
        task = self.filed()
        self.assertEqual(self.edit(since=SINCE + 100), 0)
        [only] = self.tasks.tasks("acme")
        self.assertEqual((only["id"], only["version"], only["state"], only["text"]),
                         (task, 1, "new", "Please send the report today."))


class Words(TasksCase):
    """A task holds the words of its own version of a message."""

    FIRST = {"author": "Ben Sample", "text": "Please send the report.", "quote": "The report",
             "files": ["plan.pdf"], "images": 1}
    SECOND = {"author": "B. Sample", "text": "Please send the budget.", "quote": "The budget",
              "files": ["budget.pdf", "notes.txt"], "images": 3}

    def setUp(self):
        super().setUp()
        self.answers = Answers()
        self.tasks = Tasks(self.connection, threading.RLock(), self.clock, self.answers)

    def words(self, asked):
        return {key: asked[key] for key in self.FIRST}

    def test_a_task_is_filed_with_the_words_of_its_message(self):
        self.deliver(read({**said(5), **self.FIRST}))
        [task] = self.tasks.tasks("acme")
        self.assertEqual((task["author"], task["text"]), ("Ben Sample", "Please send the report."))
        self.assertEqual(self.words(self.whole()["asked"]), self.FIRST)

    def test_a_task_that_was_taken_keeps_its_words_when_its_message_is_edited(self):
        self.deliver(read({**said(5), **self.FIRST}))
        task = self.whole()["id"]
        self.tasks.card("acme", task, "card-1", "working")
        draft = self.tasks.draft("acme", task, "It is attached.")["id"]
        before = self.tasks.task("acme", task)
        self.assertEqual(self.deliver(read({**said(5), **self.SECOND}))["filed"], 1)
        with self.subTest("the task of the first version"):
            after = self.tasks.task("acme", task)
            self.assertEqual((after["state"], after["why"]), ("closed", "replaced"))
            self.assertEqual(after["asked"], {**before["asked"], "edited": True})
            self.assertEqual(self.words(before["asked"]), self.FIRST)
        newer, older = self.tasks.tasks("acme")
        with self.subTest("the list"):
            self.assertEqual((older["id"], older["version"], older["author"], older["text"]),
                             (task, 1, "Ben Sample", "Please send the report."))
            self.assertEqual((newer["version"], newer["state"], newer["author"], newer["text"]),
                             (2, "new", "B. Sample", "Please send the budget."))
        with self.subTest("the task of the next version"):
            asked = self.tasks.task("acme", newer["id"])["asked"]
            self.assertEqual(self.words(asked), self.SECOND)
            self.assertEqual((asked["id"], asked["sent"], asked["own"], asked["edited"]),
                             (str(SINCE + 5), SINCE + 5, False, True))
        with self.subTest("the drafts that are offered for a message of the person's own"):
            second = self.tasks.draft("acme", newer["id"], "The budget is attached.")["id"]
            self.deliver(read(own(50)))
            [(_, drafts, _)] = self.answers.asked
            asked = {"conversation": CHAT, "title": "Ben Sample", "id": str(SINCE + 5)}
            self.assertEqual([(offered["id"], offered["asked"]) for offered in drafts], [
                (draft, {**asked, "author": "Ben Sample", "text": "Please send the report."}),
                (second, {**asked, "author": "B. Sample", "text": "Please send the budget."})])

    def test_an_edit_replaces_the_words_of_a_task_that_nobody_has_taken(self):
        self.deliver(read({**said(5), **self.FIRST}))
        task = self.whole()["id"]
        self.filed(6)
        self.assertEqual(self.deliver(read({**said(5), **self.SECOND}))["filed"], 0)
        [other, only] = self.tasks.tasks("acme")
        self.assertEqual((only["id"], only["version"], only["state"], only["author"],
                          only["text"]), (task, 1, "new", "B. Sample", "Please send the budget."))
        asked = self.tasks.task("acme", task)["asked"]
        self.assertEqual((self.words(asked), asked["edited"]), (self.SECOND, True))
        self.assertEqual((other["author"], other["text"]),
                         ("Ben Sample", "Please send the report."), "no other task takes them")

    def test_every_version_keeps_the_words_it_was_filed_with(self):
        self.deliver(read(said(5, "the first words")))
        for number, words in enumerate(("the second words", "the third words"), 2):
            self.tasks.card("acme", self.whole()["id"], f"card-{number}", "working")
            self.assertEqual(self.deliver(read(said(5, words)))["filed"], 1)
        self.assertEqual([(task["version"], task["text"]) for task in self.tasks.tasks("acme")],
                         [(3, "the third words"), (2, "the second words"), (1, "the first words")])
        self.assertEqual([self.tasks.task("acme", task["id"])["asked"]["text"]
                          for task in self.tasks.tasks("acme")],
                         ["the third words", "the second words", "the first words"])


class Plan(TasksCase):
    def plan(self, job="acme"):
        return self.tasks.plan(job, "teams")

    def known(self, chat=CHAT, job="acme"):
        return self.plan(job)["known"][chat]

    def shown(self, chat=CHAT, job="acme"):
        """What a plan tells of how the list showed a conversation."""
        known = self.known(chat, job)
        return known["index"], known["section"], known["unread"]

    def test_the_plan_tells_what_the_list_said_of_each_conversation(self):
        self.assertEqual(self.plan(), {"since": 0, "known": {}, "force": [],
                                       "limits": {"reads": 5, "rotation": 3, "seconds": 40}})
        rows = [listed(), listed(OTHER_CHAT, 1, section="pinned", unread=True)]
        self.deliver(**{"list": rows})
        self.assertEqual(self.plan()["known"], {
            CHAT: {"index": 0, "section": "chats", "unread": False, "age": None, "last": ""},
            OTHER_CHAT: {"index": 1, "section": "pinned", "unread": True, "age": None, "last": ""}})
        self.assertIs(self.known()["unread"], False)
        self.assertIs(self.known(OTHER_CHAT)["unread"], True)

    def test_a_list_changes_only_the_title_of_a_conversation_that_is_stored(self):
        self.deliver(**{"list": [listed(), listed(OTHER_CHAT, 1)]})
        newer = [listed(OTHER_CHAT, 0, section="pinned", unread=True, title="Ada Example"),
                 listed(CHAT, 4, title="")]
        self.deliver(**{"list": newer})
        self.assertEqual((self.shown(), self.shown(OTHER_CHAT)),
                         ((0, "chats", False), (1, "chats", False)),
                         "what the list showed when each was first seen")
        titles = self.connection.execute("SELECT id, title FROM conversations ORDER BY id")
        self.assertEqual([tuple(row) for row in titles],
                         [(CHAT, "Ben Sample"), (OTHER_CHAT, "Ada Example")])

    def test_a_change_in_the_list_stays_a_change_until_the_conversation_is_read(self):
        """A list moves a conversation and shows it unread, and the pass has no read left
        for it. The plan goes on telling what the list showed at its last read, so the next
        pass finds the same change."""
        first = [listed(CHAT, 0), listed(OTHER_CHAT, 1)]
        self.deliver(read(said(5)), read(said(6), chat=OTHER_CHAT), **{"list": first})
        moved = [listed(OTHER_CHAT, 0, section="pinned", unread=True), listed(CHAT, 1)]
        for number in (7, 8):
            self.deliver(read(said(number)), **{"list": moved})
            self.assertEqual(self.shown(OTHER_CHAT), (1, "chats", False))
            self.assertEqual(self.shown(), (1, "chats", False),
                             "the one that was read is where the list shows it")
        self.deliver(read(chat=OTHER_CHAT), **{"list": moved})
        self.assertEqual(self.shown(OTHER_CHAT), (0, "pinned", True))

    def test_a_read_that_was_skipped_leaves_what_the_list_showed(self):
        self.deliver(read(said(5)), **{"list": [listed(CHAT, 0)]})
        moved = [listed(CHAT, 3, section="pinned", unread=True)]
        self.deliver({**read(said(7)), "skipped": True}, **{"list": moved})
        self.assertEqual(self.shown(), (0, "chats", False))
        self.assertEqual(self.deliver(read(said(8)), **{"list": moved})["filed"], 1)
        self.assertEqual(self.shown(), (3, "pinned", True))

    def test_a_read_that_failed_takes_what_the_list_showed(self):
        """The change has had its read. Left as it was, it would be a change again at
        every pass for as long as the conversation cannot be read."""
        self.deliver(read(said(5)), **{"list": [listed(CHAT, 0)]})
        moved = [listed(CHAT, 3, section="pinned", unread=True)]
        self.deliver({**read(said(6)), "ok": False, "error": "not_open"}, **{"list": moved})
        self.assertEqual(self.shown(), (3, "pinned", True))
        self.assertEqual(self.deliver(read(said(6)), **{"list": moved})["filed"], 1,
                         "nothing of the read that failed was filed")

    def test_a_read_of_a_conversation_that_the_list_does_not_show_leaves_what_was_shown(self):
        self.deliver(read(said(5)), **{"list": [listed(CHAT, 2, section="pinned", unread=True)]})
        self.deliver(read(said(6)), **{"list": [listed(OTHER_CHAT, 0)]})
        self.assertEqual(self.shown(), (2, "pinned", True))
        self.deliver(read(said(7)))
        self.assertEqual(self.shown(), (2, "pinned", True), "nor does a delivery without a list")

    def test_a_conversation_that_a_read_stored_first_takes_its_place_at_its_next_read(self):
        self.deliver(read(said(5)))
        self.assertEqual(self.shown(), (None, "", False))
        now = [listed(CHAT, 2, unread=True)]
        self.deliver(**{"list": now})
        self.assertEqual(self.shown(), (None, "", False), "it is stored, so a list tells nothing")
        self.deliver(read(said(6)), **{"list": now})
        self.assertEqual(self.shown(), (2, "chats", True))

    def test_what_the_list_showed_is_kept_for_one_conversation_of_one_job(self):
        self.deliver(read(said(5)), job="globex")
        self.deliver(read(said(5)), read(said(6), chat=OTHER_CHAT), job="acme")
        self.deliver(read(said(7)), job="acme",
                     **{"list": [listed(CHAT, 3, section="pinned", unread=True)]})
        self.assertEqual((self.shown(job="acme"), self.shown(OTHER_CHAT, "acme"),
                          self.shown(job="globex")),
                         ((3, "pinned", True), (None, "", False), (None, "", False)))

    def test_a_row_of_the_list_may_leave_out_all_but_the_conversation(self):
        self.deliver(read(said(5)), **{"list": [listed(CHAT, 2, section="pinned", unread=True),
                                                {"id": OTHER_CHAT}]})
        self.assertEqual(self.shown(OTHER_CHAT), (None, "", False))
        self.deliver(read(said(6)), **{"list": [{"id": CHAT}]})
        self.assertEqual(self.shown(), (None, "", False), "a read takes what its list shows")

    def test_of_two_rows_for_one_conversation_the_first_is_what_the_list_shows(self):
        twice = [listed(CHAT, 1), listed(CHAT, 6, section="pinned", unread=True)]
        self.deliver(**{"list": twice})
        self.assertEqual(self.shown(), (1, "chats", False))
        self.deliver(read(said(5)), **{"list": list(reversed(twice))})
        self.assertEqual(self.shown(), (6, "pinned", True))

    def test_a_conversation_goes_by_the_title_of_the_list_when_its_read_gives_none(self):
        self.deliver(read(said(5), title=""), **{"list": [listed()]})
        self.assertEqual(self.whole()["title"], "Ben Sample")
        self.deliver(**{"list": [listed(title="")]})
        self.assertEqual(self.whole()["title"], "Ben Sample")
        self.deliver(**{"list": [listed(title="Ben S. Sample")]})
        self.assertEqual(self.whole()["title"], "Ben S. Sample")

    def test_a_conversation_was_read_when_the_pass_that_read_it_began(self):
        """A pass of 30 seconds began 30 seconds before its delivery was filed, by the
        server's clock, and a plan tells how long ago that is when it is asked for."""
        filed = self.clock.now
        self.deliver(read(said(5)), seconds=30)
        self.assertEqual(self.known()["age"], 30.0)
        self.clock.now = filed + 10
        self.assertEqual(self.known()["age"], 40.0)
        self.clock.now = filed + 100
        self.assertEqual(self.known()["age"], 130.0)
        self.assertIs(type(self.known()["age"]), float)
        self.deliver(read(chat=OTHER_CHAT), seconds=0)
        self.assertEqual((self.known()["age"], self.known(OTHER_CHAT)["age"]), (130.0, 0.0),
                         "each conversation by the pass that read it last")
        self.deliver(read(said(6)), seconds=20)
        self.assertEqual(self.known()["age"], 20.0, "of two reads the later one counts")
        self.assertEqual(sorted(self.known()), ["age", "index", "last", "section", "unread"])

    def test_the_age_of_a_read_is_never_below_zero(self):
        self.deliver(read(said(5)), seconds=30)
        self.clock.now -= 100
        self.assertEqual(self.known()["age"], 0.0, "the server's clock was set back")
        self.assertIs(type(self.known()["age"]), float)

    def test_a_good_read_tells_the_newest_stored_message_of_its_conversation(self):
        sending = SINCE * 1_000_000 + 9  # the id of a message that is still being sent
        rows = [said(5), said(8, context=True), said(6, author="User Name"),
                {**said(9), "id": str(sending), "sent": sending}]
        self.deliver(read(*rows))
        self.assertEqual(self.known(), {"index": None, "section": "", "unread": False,
                                        "age": 9.25, "last": str(SINCE + 8)})
        self.deliver(read(said(3, context=True)))
        self.assertEqual(self.known()["last"], str(SINCE + 8), "an older message is not the newest")
        self.deliver(read(chat=OTHER_CHAT))
        self.assertEqual(self.known(OTHER_CHAT)["last"], "")

    def test_a_read_that_was_skipped_tells_nothing_of_its_conversation(self):
        self.deliver(read(said(5)), seconds=30, **{"list": [listed(index=4)]})
        before = self.known()
        self.clock.now += 60
        self.deliver({"id": CHAT, "skipped": True}, seconds=0,
                     **{"list": [listed(index=1, section="pinned", unread=True)]})
        self.assertEqual(self.known(), {**before, "index": 4, "age": 90.0},
                         "it was not opened, and was read a minute longer ago")

    def test_a_read_that_failed_was_the_turn_of_its_conversation_all_the_same(self):
        """A conversation that cannot be read would otherwise stay the one that the list
        shows as changed and the one read longest ago, and take a read of every pass."""
        self.deliver(read(said(5)), read(said(6), chat=OTHER_CHAT), seconds=30,
                     **{"list": [listed(index=4), listed(OTHER_CHAT, 5)]})
        before, kept = self.plan()["known"], self.kept()
        self.clock.now += 60
        # A failed read as a reader delivers it: nothing of the conversation is in it.
        self.deliver({"id": CHAT, "ok": False, "error": "not_open"}, seconds=20,
                     **{"list": [listed(index=1, section="pinned", unread=True),
                                 listed(OTHER_CHAT, 0, unread=True)]})
        self.assertEqual(self.plan()["known"], {
            # What the list showed of it and when its pass began, as after a good read.
            CHAT: {"index": 1, "section": "pinned", "unread": True, "age": 20.0,
                   "last": str(SINCE + 5)},
            OTHER_CHAT: {**before[OTHER_CHAT], "age": 90.0}})
        self.assertEqual(self.kept(), kept, "nothing of it was filed")
        self.assertEqual(self.whole()["title"], "Ben Sample")

    def test_a_read_that_failed_stores_no_conversation(self):
        self.deliver({"id": CHAT, "ok": False, "error": "absent"})
        self.assertEqual(self.plan()["known"], {},
                         "the list did not show it and nothing was read of it")
        # A conversation that the list shows is stored by the list, and has had its turn.
        self.deliver({"id": CHAT, "ok": False, "error": "unsure"}, seconds=10,
                     **{"list": [listed(index=2)]})
        self.assertEqual(self.known(), {"index": 2, "section": "chats", "unread": False,
                                        "age": 10.0, "last": ""})

    def test_a_waiting_conversation_that_cannot_be_read_does_not_stay_the_first(self):
        self.brought("working", 5)
        self.clock.now += 60
        self.brought("ready", 6, chat=OTHER_CHAT)
        self.assertEqual(self.plan()["force"], [CHAT, OTHER_CHAT])
        self.clock.now += 60
        self.deliver({"id": CHAT, "ok": False, "error": "unsure"})
        self.assertEqual(self.plan()["force"], [OTHER_CHAT, CHAT],
                         "its turn has been, so the other one comes first")

    def test_a_chat_that_cannot_be_read_takes_its_turn_and_no_more(self):
        """Two passes as a reader makes them: its own plan from what the server tells it,
        and a delivery of what came of each chat it opened."""
        chats = [f"19:{letter}@thread.v2" for letter in "abcdef"]
        rows = [listed(chat, index) for index, chat in enumerate(chats)]
        unreadable = chats[3]

        def opened():
            told = self.plan()
            picks = [pick["id"] for pick in
                     reader_plan.plan(rows, told["known"], told["force"], told["limits"])]
            self.deliver(*({"id": chat, "ok": False, "error": "unsure"} if chat == unreadable
                           else read(chat=chat) for chat in picks), **{"list": rows})
            self.clock.now += 60
            return picks

        self.assertIn(unreadable, opened())
        second = opened()
        self.assertNotIn(unreadable, second, "it had its turn in the pass before")
        self.assertIn(chats[5], second, "a chat that no pass has opened yet comes before it")

    def test_a_pass_that_failed_changes_nothing_that_is_known(self):
        self.deliver(read(said(5)), **{"list": [listed()]})
        before = self.plan()
        self.deliver(read(said(6)), ok=False, error="deadline", seconds=0,
                     **{"list": [listed(index=3, unread=True), listed(OTHER_CHAT, 0)]})
        self.assertEqual(self.plan(), before)

    def test_the_conversations_of_tasks_that_were_taken_are_to_be_read_at_every_pass(self):
        chats = {state: f"19:{state}@thread.v2" for state in tasks_module.STATES}
        for number, (state, chat) in enumerate(chats.items()):
            self.brought(state, 5 + number, chat=chat)
        self.assertEqual(self.plan()["force"], [chats["ready"], chats["working"]])
        self.brought("working", 15, chat=chats["working"])
        self.assertEqual(self.plan()["force"], [chats["ready"], chats["working"]],
                         "a conversation with two such tasks is named once")
        self.clock.now += 60
        self.deliver(read(chat=chats["ready"]))
        self.assertEqual(self.plan()["force"], [chats["working"], chats["ready"]],
                         "the one that was read longest ago comes first")
        self.connection.execute("UPDATE conversations SET read_at = NULL WHERE id = ?",
                                (chats["working"],))
        self.connection.execute("UPDATE conversations SET read_at = read_at - 900 WHERE id = ?",
                                (chats["ready"],))
        self.assertEqual(self.plan()["force"], [chats["working"], chats["ready"]],
                         "and one that was never read before all")
        self.assertEqual(self.known(chats["working"])["age"], None)
        for task in self.tasks.tasks("acme", "open"):
            self.tasks.close("acme", task["id"], "dismissed")
        self.assertEqual(self.plan()["force"], [])

    def test_the_plan_is_made_for_one_job(self):
        self.deliver(read(said(9)), job="acme", **{"list": [listed(index=2)]})
        self.brought("working", 6, job="globex")
        self.assertEqual((self.plan("acme")["force"], self.plan("globex")["force"]), ([], [CHAT]))
        self.assertEqual(self.known(job="acme"), {"index": 2, "section": "chats", "unread": False,
                                                  "age": 9.25, "last": str(SINCE + 9)})
        self.assertEqual(self.known(job="globex"), {"index": None, "section": "", "unread": False,
                                                    "age": 9.25, "last": str(SINCE + 6)})
        self.assertEqual(self.plan("initech")["known"], {})

    def test_the_plan_is_asked_for_an_application_the_reader_delivers_from(self):
        for source in ("mail", "", None, ["teams"]):
            with self.subTest(source=source):
                why = self.refused("bad_request", self.tasks.plan, "acme", source)
                self.assertTrue(why.startswith("source "), why)

    def test_what_a_caller_does_with_a_plan_changes_no_later_plan(self):
        plan = self.plan()
        plan["limits"]["reads"] = 99
        self.assertEqual(self.plan()["limits"], {"reads": 5, "rotation": 3, "seconds": 40})


class Health(TasksCase):
    SENTENCE = "Chrome is closed or the extension is not connected."

    def fails(self, error="not_connected", detail=SENTENCE, **more):
        return self.deliver(ok=False, error=error, detail=detail, **more)

    def health(self, client="c_1", job="acme"):
        [row] = [row for row in self.tasks.reader(job) if row["client"] == client]
        return row

    def counted(self, client="c_1", job="acme"):
        health = self.health(client, job)
        return health["failed"], health["busy"]

    def events(self, job="acme"):
        rows = self.connection.execute(
            "SELECT kind, client, source, conversation, error, detail, at FROM reader_events "
            "WHERE job = ? ORDER BY id", (job,))
        return [tuple(row) for row in rows]

    def test_a_good_delivery_is_the_last_and_the_last_good_one(self):
        self.assertEqual(self.tasks.reader("acme"), [])
        self.deliver(read(said(5)))
        self.assertEqual(self.tasks.reader("acme"), [{
            "client": "c_1", "source": "teams", "last": self.clock.now, "good": self.clock.now,
            "error": "", "detail": "", "failed": 0, "busy": 0, "seconds": 9.25,
            "frames": {"asked": 14, "late": 0, "worst": 0.4, "redraws": 0, "redraw": "x11"}}])

    def test_a_delivery_that_failed_is_counted_and_keeps_the_error_and_its_sentence(self):
        self.deliver()
        good = self.clock.now
        for count in (1, 2):
            self.clock.now += 60
            self.assertEqual(self.fails(), {"ok": True, "filed": 0, "closed": 0})
            health = self.health()
            self.assertEqual((health["last"], health["good"], health["failed"]),
                             (self.clock.now, good, count))
            self.assertEqual((health["error"], health["detail"]),
                             ("not_connected", self.SENTENCE))
        self.clock.now += 60
        self.deliver()
        health = self.health()
        self.assertEqual((health["last"], health["good"], health["failed"], health["error"],
                          health["detail"]), (self.clock.now, self.clock.now, 0, "", ""))

    def test_a_reader_that_never_read_has_no_last_good_delivery(self):
        self.fails()
        self.assertEqual((self.health()["good"], self.health()["failed"]), (None, 1))

    def test_a_delivery_that_found_the_browser_busy_is_counted_apart(self):
        self.deliver()
        good = self.clock.now
        self.fails()
        self.fails()
        self.clock.now += 60
        self.fails("busy", "The browser is busy.")
        health = self.health()
        self.assertEqual((health["failed"], health["busy"], health["error"], health["detail"]),
                         (2, 1, "busy", "The browser is busy."))
        self.assertEqual((health["last"], health["good"]), (self.clock.now, good))
        self.fails("busy")
        self.assertEqual(self.counted(), (2, 2))
        self.assertEqual(self.events(), [])
        self.fails()
        self.assertEqual(self.counted(), (3, 0), "busy passes between do not end a row of failures")
        self.assertEqual([event[0] for event in self.events()], ["failing"])
        self.fails("busy")
        self.assertEqual(self.counted(), (3, 1))
        self.deliver()
        self.assertEqual(self.counted(), (0, 0))

    def test_an_event_is_kept_when_the_third_delivery_in_a_row_fails_and_when_it_works_again(self):
        self.deliver()
        self.fails()
        self.fails()
        self.assertEqual(self.events(), [])
        self.clock.now += 60
        self.fails("signed_out", "The application asks for a sign-in.")
        failing = ("failing", "c_1", "teams", "", "signed_out",
                   "The application asks for a sign-in.", self.clock.now)
        self.assertEqual(self.events(), [failing])
        self.clock.now += 60
        self.deliver()
        working = ("working", "c_1", "teams", "", "", "", self.clock.now)
        self.assertEqual(self.events(), [failing, working])
        self.deliver()
        self.assertEqual(self.events(), [failing, working], "a second good delivery is no news")
        for _ in range(4):
            self.fails()
        self.assertEqual([event[0] for event in self.events()], ["failing", "working", "failing"],
                         "and neither is the fourth failure in a row")
        self.deliver()
        self.assertEqual([event[0] for event in self.events()],
                         ["failing", "working", "failing", "working"])

    def test_reading_that_works_again_after_fewer_failures_is_no_event(self):
        for _ in range(2):
            self.fails()
            self.fails()
            self.deliver()
        self.assertEqual(self.events(), [])
        self.assertEqual(self.counted(), (0, 0))

    def test_an_event_is_kept_when_a_read_could_not_give_back_an_unread_mark(self):
        elsewhere = "19:ghi@thread.v2"
        self.deliver(read(said(5), mark="restored"), read(said(6), chat=OTHER_CHAT, mark="lost"),
                     {"id": elsewhere, "ok": False, "error": "not_open", "mark": "lost"})
        at = self.clock.now
        self.assertEqual(self.events(), [("mark_lost", "c_1", "teams", OTHER_CHAT, "", "", at),
                                         ("mark_lost", "c_1", "teams", elsewhere, "", "", at)])
        self.assertEqual(self.count("tasks"), 2, "what such a read gave is filed all the same")

    def test_an_event_is_kept_when_a_read_could_not_reach_what_was_read_before(self):
        self.assertEqual(self.deliver(read(said(5), said(6), complete=False))["filed"], 2)
        incomplete = ("incomplete", "c_1", "teams", CHAT, "", "", self.clock.now)
        self.assertEqual(self.events(), [incomplete])
        self.deliver(read(said(7)),
                     {"id": OTHER_CHAT, "ok": False, "error": "not_open", "complete": False})
        self.assertEqual(self.events(), [incomplete], "a read that failed left no gap")

    def test_a_pass_that_failed_keeps_the_marks_its_reads_lost_and_nothing_else_of_them(self):
        """A read can take the person's unread mark and then fail, and so can its pass."""
        elsewhere = "19:ghi@thread.v2"
        self.fails(reads=[read(said(5), mark="lost", complete=False),
                          read(said(6), chat=OTHER_CHAT, mark="restored", complete=False),
                          {"id": elsewhere, "ok": False, "error": "not_open", "mark": "lost"},
                          {"id": "19:jkl@thread.v2", "skipped": True, "mark": "lost"}],
                   **{"list": [listed()]})
        at = self.clock.now
        self.assertEqual(self.events(), [("mark_lost", "c_1", "teams", CHAT, "", "", at),
                                         ("mark_lost", "c_1", "teams", elsewhere, "", "", at)])
        self.assertEqual((self.count("messages"), self.count("tasks"),
                          self.count("conversations")), (0, 0, 0))
        self.assertEqual(self.counted(), (1, 0))

    def test_a_pass_that_opened_nothing_because_the_person_was_looking_is_nobodys_fault(self):
        sentence = "The person is looking at the tab of the reader."
        self.deliver()
        good = self.clock.now
        for count in (1, 2, 3):
            self.clock.now += 60
            self.assertEqual(self.fails("shown", sentence), {"ok": True, "filed": 0, "closed": 0})
            self.assertEqual(self.counted(), (0, count))
        health = self.health()
        self.assertEqual((health["last"], health["good"], health["error"], health["detail"]),
                         (self.clock.now, good, "shown", sentence))
        self.assertEqual(self.events(), [], "three such passes in a row are no row of failures")
        self.fails()
        self.assertEqual(self.counted(), (1, 0), "the failure after them is the first")
        self.assertEqual(self.events(), [])

    def test_no_pass_that_is_nobodys_fault_ends_a_row_of_failures(self):
        self.fails()
        self.fails()
        for error in ("shown", "busy", "shown"):
            self.fails(error)
        self.assertEqual(self.counted(), (2, 3), "both kinds are counted together")
        self.fails()
        self.assertEqual(self.counted(), (3, 0))
        self.assertEqual([event[0] for event in self.events()], ["failing"])
        self.fails("shown")
        self.assertEqual(self.counted(), (3, 1))
        self.deliver()
        self.assertEqual(self.counted(), (0, 0))
        self.assertEqual([event[0] for event in self.events()], ["failing", "working"])

    def test_the_incidents_of_a_jobs_readers_are_answered_newest_first(self):
        self.assertEqual(self.tasks.events("acme"), [])
        first = self.clock.now
        self.deliver(read(said(5), mark="lost"), **{"list": [listed()]})
        self.clock.now += 60
        self.deliver(read(said(6), chat=OTHER_CHAT, title="Ada Example", complete=False),
                     client="c_2")
        self.clock.now += 60
        for _ in range(3):
            self.fails("signed_out", "The application asks for a sign-in.")
        elsewhere = "19:ghi@thread.v2"
        self.fails(reads=[{"id": elsewhere, "ok": False, "error": "not_open", "mark": "lost"}])
        event = {"source": "teams", "conversation": "", "title": "", "error": "", "detail": ""}
        self.assertEqual(self.tasks.events("acme"), [
            {**event, "id": 4, "at": first + 120, "client": "c_1", "kind": "mark_lost",
             "conversation": elsewhere},
            {**event, "id": 3, "at": first + 120, "client": "c_1", "kind": "failing",
             "error": "signed_out", "detail": "The application asks for a sign-in."},
            {**event, "id": 2, "at": first + 60, "client": "c_2", "kind": "incomplete",
             "conversation": OTHER_CHAT, "title": "Ada Example"},
            {**event, "id": 1, "at": first, "client": "c_1", "kind": "mark_lost",
             "conversation": CHAT, "title": "Ben Sample"}])

    def test_the_incidents_are_answered_for_one_job_with_its_own_titles(self):
        self.deliver(read(said(5), mark="lost", title="Ada Example"), job="globex")
        self.deliver(read(said(5), mark="lost"), job="acme")
        self.deliver(read(said(6), chat=OTHER_CHAT, mark="lost", title="Ada Example"), job="acme")
        self.assertEqual([(event["conversation"], event["title"])
                          for event in self.tasks.events("acme")],
                         [(OTHER_CHAT, "Ada Example"), (CHAT, "Ben Sample")])
        self.assertEqual([(event["conversation"], event["title"])
                          for event in self.tasks.events("globex")], [(CHAT, "Ada Example")])
        self.assertEqual(self.tasks.events("initech"), [])

    def test_the_newest_50_incidents_are_answered_unless_another_number_is_asked_for(self):
        chats = [f"19:{number}@thread.v2" for number in range(30)]
        for _ in range(2):
            self.deliver(*[read(chat=chat, mark="lost") for chat in chats])
        self.assertEqual([event["id"] for event in self.tasks.events("acme")],
                         list(range(60, 10, -1)))
        self.assertEqual([event["id"] for event in self.tasks.events("acme", 1)], [60])
        self.assertEqual(len(self.tasks.events("acme", 500)), 60)
        self.assertEqual(len(self.tasks.events("acme", limit=7)), 7)
        for limit in (0, 501, -1, "50", None, 2.5, True):
            with self.subTest(limit=limit):
                why = self.refused("bad_request", self.tasks.events, "acme", limit)
                self.assertTrue(why.startswith("limit "), why)

    def test_the_health_is_kept_for_each_computer_of_each_job(self):
        self.fails(client="c_2")
        self.fails(client="c_2")
        self.deliver(client="c_1")
        self.fails(client="c_2", job="globex")
        self.fails(client="c_2")
        self.assertEqual([(row["client"], row["failed"]) for row in self.tasks.reader("acme")],
                         [("c_1", 0), ("c_2", 3)])
        self.assertEqual([(row["client"], row["failed"]) for row in self.tasks.reader("globex")],
                         [("c_2", 1)])
        self.assertEqual([event[:2] for event in self.events()], [("failing", "c_2")])
        self.assertEqual(self.events("globex"), [])
        self.assertEqual(self.tasks.reader("initech"), [])

    def test_the_figures_of_the_tab_are_those_of_the_last_delivery(self):
        self.deliver()
        self.deliver(seconds=41.5, frames={"worst": 24.5, "late": 2, "asked": 3})
        self.assertEqual((self.health()["seconds"], self.health()["frames"]),
                         (41.5, {"asked": 3, "late": 2, "worst": 24.5}))


class Answering(TasksCase):
    def setUp(self):
        super().setUp()
        self.answers = Answers()
        self.tasks = Tasks(self.connection, threading.RLock(), self.clock, self.answers)

    def drafted(self, number=5, chat=CHAT, text="It is attached.", job="acme"):
        """The ids of a task and of the draft that awaits the person for it."""
        task = self.filed(number, chat, job)
        return task, self.tasks.draft(job, task, text)["id"]

    def name(self, draft, how="same", share=1.0):
        """From now on every message that is offered is said to be this draft."""
        self.answers.answer = {"draft": draft, "share": share, "how": how}

    def state(self, task, job="acme"):
        whole = self.tasks.task(job, task)
        return whole["state"], whole["why"], [draft["state"] for draft in whole["drafts"]]

    def test_a_new_message_of_the_persons_own_is_offered_with_every_draft_that_may_be_it(self):
        self.clock.now = 1_798_120_005.25
        made = 1_798_120_005_250
        _, first = self.drafted()
        theirs = said(6, "Is the chart final?", author="Ada Example")
        self.deliver(read(theirs, chat=OTHER_CHAT, title="Ada Example"))
        other = self.whole(OTHER_CHAT)["id"]
        second = self.tasks.draft("acme", other, "It is not final.")["id"]
        self.clock.now += 30
        third = self.tasks.draft("acme", other, "It is final.")["id"]
        dismissed, fourth = self.drafted(7, text="No.")
        self.clock.now += 30
        self.tasks.close("acme", dismissed, "dismissed")
        self.drafted(8, job="globex")
        rows = [own(50, quote="Please send"), said(40, "And soon.", context=True),
                said(60, "Thank you.", context=True)]
        self.assertEqual(self.deliver(read(*rows)), {"ok": True, "filed": 0, "closed": 0})
        asked = {"conversation": CHAT, "title": "Ben Sample", "author": "Ben Sample",
                 "id": str(SINCE + 5), "text": "Please send the report."}
        elsewhere = {"conversation": OTHER_CHAT, "title": "Ada Example", "author": "Ada Example",
                     "id": str(SINCE + 6), "text": "Is the chart final?"}
        self.assertEqual(self.answers.asked, [(
            {"conversation": CHAT, "title": "Ben Sample", "id": str(SINCE + 50),
             "sent": SINCE + 50, "text": "It is attached.", "quote": "Please send"},
            [{"id": first, "conversation": CHAT, "text": "It is attached.", "created": made,
              "state": "ready", "replaced": None, "asked": asked},
             {"id": second, "conversation": OTHER_CHAT, "text": "It is not final.",
              "created": made, "state": "superseded", "replaced": made + 30_000,
              "asked": elsewhere},
             {"id": third, "conversation": OTHER_CHAT, "text": "It is final.",
              "created": made + 30_000, "state": "ready", "replaced": None, "asked": elsewhere},
             {"id": fourth, "conversation": CHAT, "text": "No.", "created": made + 30_000,
              "state": "superseded", "replaced": made + 60_000,
              "asked": {**asked, "id": str(SINCE + 7)}}],
            [{"id": str(SINCE + 5), "text": "Please send the report."},
             {"id": str(SINCE + 7), "text": "Please send the report."},
             {"id": str(SINCE + 40), "text": "And soon."},
             {"id": str(SINCE + 60), "text": "Thank you."}])])
        [(_, drafts, _)] = self.answers.asked
        self.assertEqual({type(draft[key]) for draft in drafts[1::2] for key in
                          ("created", "replaced")}, {int}, "both are whole milliseconds")

    def test_a_message_that_is_a_draft_closes_the_task_of_that_draft_as_sent(self):
        for how in ("same", "respaced", "words"):
            with self.subTest(how=how):
                chat = f"19:{how}@thread.v2"
                task, draft = self.drafted(chat=chat)
                self.name(draft, how, 0.857)
                self.clock.now += 60
                self.assertEqual(self.deliver(read(own(50), chat=chat)),
                                 {"ok": True, "filed": 0, "closed": 1})
                _, drafts, _ = self.answers.asked[-1]
                self.assertEqual([offered["id"] for offered in drafts], [draft])
                whole = self.tasks.task("acme", task)
                self.assertEqual((whole["state"], whole["why"], whole["closed"], whole["draft"]),
                                 ("closed", "sent", self.clock.now, None))
                self.assertEqual(whole["drafts"], [{
                    "id": draft, "task": task, "conversation": chat, "state": "sent",
                    "text": "It is attached.", "created": self.clock.now - 60, "replaced": None,
                    "sent": {"conversation": chat, "message": str(SINCE + 50), "share": 0.857,
                             "how": how}, **UNSOURCED}])

    def test_an_answer_without_the_draft_closes_the_task_as_answered(self):
        task, _ = self.drafted()
        draft = self.tasks.draft("acme", task, "I will send it today.")["id"]
        self.assertNotEqual(draft, task, "a draft's number is not its task's")
        self.name(draft, "quoted", 0.0)
        mine = own(50, "I sent it this morning.", quote="Please send the report.")
        self.assertEqual(self.deliver(read(mine))["closed"], 1)
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["why"]), ("closed", "answered"))
        self.assertEqual([(draft["state"], draft["sent"]) for draft in whole["drafts"]],
                         [("superseded", None),
                          ("sent", {"conversation": CHAT, "message": str(SINCE + 50),
                                    "share": 0.0, "how": "quoted"})])

    def test_without_the_function_no_message_closes_a_task(self):
        without = Tasks(self.connection, threading.RLock(), self.clock)
        task, _ = self.drafted()
        self.assertEqual(without.file("acme", "c_1", delivery(read(own(50)))),
                         {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual(self.state(task), ("ready", None, ["ready"]))

    def test_only_a_new_message_of_the_persons_own_is_offered(self):
        task, draft = self.drafted()
        self.name(draft)
        theirs = said(6, "It is attached.")
        self.deliver(read(theirs, own(-5), own(7, context=True)))
        self.assertEqual(self.answers.asked, [], "somebody else's, and the person's own as context")
        self.assertEqual(self.state(task), ("ready", None, ["ready"]))
        self.answers.answer = None
        self.deliver(read(own(50)))
        self.deliver(read(own(50)), read(own(50, "It is attached, as you asked.")))
        self.assertEqual(len(self.answers.asked), 1, "read again and edited, it is new no more")

    def test_a_message_closes_at_most_one_task(self):
        """A message whose row is gone reads as new again. The draft it was is on record, so
        it is offered no second time."""
        one, first = self.drafted(5)
        two, second = self.drafted(6)
        self.name(first)
        self.assertEqual(self.deliver(read(own(50)))["closed"], 1)
        self.connection.execute("DELETE FROM messages WHERE id = ?", (str(SINCE + 50),))
        self.name(second)
        self.assertEqual(self.deliver(read(own(50)))["closed"], 0)
        self.assertEqual((self.state(one)[0], self.state(two)[0], len(self.answers.asked)),
                         ("closed", "ready", 1))
        elsewhere = read(own(50), chat=OTHER_CHAT, title="Ada Example")
        self.assertEqual(self.deliver(elsewhere)["closed"], 1,
                         "a message of that id in another conversation is another message")
        message, _, _ = self.answers.asked[-1]
        self.assertEqual((message["conversation"], message["title"]), (OTHER_CHAT, "Ada Example"))
        [sent] = self.tasks.task("acme", two)["drafts"]
        self.assertEqual((sent["conversation"], sent["sent"]["conversation"]), (CHAT, OTHER_CHAT))

    def test_a_draft_that_was_sent_is_offered_for_no_later_message(self):
        _, draft = self.drafted()
        self.name(draft)
        self.deliver(read(own(50)))
        self.answers.answer = None
        self.deliver(read(own(51, "Thank you.")))
        self.assertEqual([[draft["id"] for draft in drafts] for _, drafts, _ in self.answers.asked],
                         [[draft], []])

    def test_a_draft_that_was_replaced_after_it_was_sent_closes_its_task_all_the_same(self):
        task, first = self.drafted()
        self.clock.now += 30
        second = self.tasks.draft("acme", task, "It is attached, with the chart.")["id"]
        self.name(first)
        self.clock.now += 30
        self.assertEqual(self.deliver(read(own(50)))["closed"], 1)
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["why"]), ("closed", "sent"))
        self.assertEqual([(draft["id"], draft["state"], draft["replaced"], draft["sent"] is None)
                          for draft in whole["drafts"]],
                         [(first, "sent", self.clock.now - 30, False),
                          (second, "superseded", self.clock.now, True)])

    def test_a_draft_of_a_task_that_was_closed_meanwhile_is_marked_and_closes_nothing(self):
        task, draft = self.drafted()
        closed = self.tasks.close("acme", task, "dismissed", "Answered by telephone.")
        self.name(draft, "words", 0.8)
        self.clock.now += 60
        self.assertEqual(self.deliver(read(own(50)))["closed"], 0)
        whole = self.tasks.task("acme", task)
        self.assertEqual({key: whole[key] for key in closed}, closed)
        self.assertEqual([(draft["state"], draft["sent"]["how"]) for draft in whole["drafts"]],
                         [("sent", "words")])

    def test_an_answer_that_names_a_draft_that_was_not_offered_fails_the_delivery(self):
        task, _ = self.drafted()
        other, theirs = self.drafted(job="globex")
        before = self.kept()
        for named in (theirs, 999):
            with self.subTest(named=named):
                self.name(named)
                with self.assertRaises(ValueError):
                    self.deliver(read(own(50), said(51)))
                self.assertFalse(self.connection.in_transaction)
                self.assertEqual(self.kept(), before)
        self.assertEqual(self.state(task), ("ready", None, ["ready"]))
        self.assertEqual(self.state(other, "globex"), ("ready", None, ["ready"]))

    def test_the_messages_of_a_read_are_acted_on_in_the_order_they_were_sent(self):
        task, _ = self.drafted()
        self.answers.answer = lambda message, drafts, others: (
            {"draft": drafts[0]["id"], "share": 1.0, "how": "same"} if drafts else None)
        self.assertEqual(self.deliver(read(own(51), own(50), said(61), said(60))),
                         {"ok": True, "filed": 2, "closed": 1})
        [sent] = self.tasks.task("acme", task)["drafts"]
        self.assertEqual(sent["sent"]["message"], str(SINCE + 50))
        self.assertEqual([message["id"] for message, _, _ in self.answers.asked],
                         [str(SINCE + 50), str(SINCE + 51)])
        later, earlier = self.tasks.tasks("acme", "new")
        self.assertEqual((later["message"], earlier["message"]), (str(SINCE + 61), str(SINCE + 60)))
        self.assertLess(earlier["id"], later["id"])

    def test_the_newest_200_other_messages_of_the_conversation_are_offered(self):
        earlier = [said(number, f"earlier {number}", context=True) for number in range(1, 206)]
        self.deliver(read(*earlier), read(said(300, "elsewhere", context=True), chat=OTHER_CHAT))
        self.deliver(read(own(250)))
        [(_, _, others)] = self.answers.asked
        self.assertEqual([other["id"] for other in others],
                         [str(SINCE + number) for number in range(6, 206)])
        self.assertEqual(others[0], {"id": str(SINCE + 6), "text": "earlier 6"})

    def test_a_message_is_offered_nothing_of_another_job(self):
        self.deliver(read(said(5, "Acme's words"), said(7, "More of Acme's words")), job="acme")
        newer, older = self.tasks.tasks("acme")
        first = self.tasks.draft("acme", older["id"], "Acme's answer.")["id"]
        self.tasks.draft("acme", newer["id"], "Acme's other answer.")
        self.name(first)
        self.assertEqual(self.deliver(read(own(50)), job="acme")["closed"], 1)
        theirs = said(5, "Globex's words", author="Ada Example")
        self.deliver(read(theirs, title="Ada Example"), job="globex")
        task = self.whole(job="globex")["id"]
        second = self.tasks.draft("globex", task, "Globex's answer.")["id"]
        self.name(second)
        mine = read(own(50, "Globex's answer."), title="Ada Example")
        self.assertEqual(self.deliver(mine, job="globex"), {"ok": True, "filed": 0, "closed": 1},
                         "a message of that id in another job is another message")
        message, drafts, others = self.answers.asked[-1]
        self.assertEqual(message["title"], "Ada Example")
        self.assertEqual([(draft["id"], draft["asked"]) for draft in drafts], [(second, {
            "conversation": CHAT, "title": "Ada Example", "author": "Ada Example",
            "id": str(SINCE + 5), "text": "Globex's words"})])
        self.assertEqual(others, [{"id": str(SINCE + 5), "text": "Globex's words"}])
        self.assertEqual(self.state(task, "globex"), ("closed", "sent", ["sent"]))
        self.assertEqual(self.state(newer["id"]), ("ready", None, ["ready"]))

    def test_a_fault_in_the_function_leaves_nothing_of_the_delivery(self):
        self.drafted()
        before = self.kept()

        def faulty(message, drafts, others):
            raise RuntimeError("a fault")

        self.answers.answer = faulty
        with self.assertRaises(RuntimeError):
            self.deliver(read(said(51), own(50)))
        self.assertEqual(self.kept(), before)
        self.assertFalse(self.connection.in_transaction)


class Jobs(TasksCase):
    def test_two_jobs_with_the_same_ids_never_see_each_others_messages(self):
        self.deliver(read(said(5, text="Acme's words")), job="acme")
        theirs = said(5, text="Globex's words", author="Ada Example")
        self.assertEqual(self.deliver(read(theirs, title="Ada Example"), job="globex")["filed"], 1)
        [acme], [globex] = self.tasks.tasks("acme"), self.tasks.tasks("globex")
        self.assertEqual((acme["text"], acme["author"], acme["title"]),
                         ("Acme's words", "Ben Sample", "Ben Sample"))
        self.assertEqual((globex["text"], globex["author"], globex["title"]),
                         ("Globex's words", "Ada Example", "Ada Example"))
        self.assertEqual(self.tasks.task("acme", acme["id"])["asked"]["text"], "Acme's words")
        self.refused("not_found", self.tasks.task, "globex", acme["id"])
        self.refused("not_found", self.tasks.task, "acme", globex["id"])
        self.assertEqual(self.tasks.tasks("initech"), [])

    def test_an_edit_in_one_job_is_none_in_the_other(self):
        self.deliver(read(said(5)), job="acme")
        self.deliver(read(said(5)), job="globex")
        self.deliver(read(said(5, text="Please send it today."), said(6, text="And the chart.")),
                     job="acme")
        whole = self.whole(job="globex")
        self.assertEqual((whole["asked"]["text"], whole["asked"]["edited"], whole["later"]),
                         ("Please send the report.", False, []))
        self.assertEqual(self.whole(job="acme")["earlier"][0]["text"], "Please send it today.")

    def test_the_versions_of_a_message_are_counted_for_one_job(self):
        """Both jobs hold the same message. Acme's task was taken in two versions, and
        Globex's waits in its first."""
        self.brought("working", job="acme")
        self.deliver(read(said(5, text="Please send the report today.")), job="acme")
        self.tasks.card("acme", self.whole(job="acme")["id"], "card-2", "working")
        waiting = self.filed(job="globex")
        self.assertEqual(self.deliver(read(said(5, text="This was changed.")),
                                      job="globex")["filed"], 0)
        self.assertEqual([(task["id"], task["version"]) for task in self.tasks.tasks("globex")],
                         [(waiting, 1)])
        self.tasks.card("globex", waiting, "card-9", "working")
        self.assertEqual(self.deliver(read(said(5, text="This was changed again.")),
                                      job="globex")["filed"], 1)
        self.assertEqual([task["version"] for task in self.tasks.tasks("globex")], [2, 1])
        self.assertEqual([task["version"] for task in self.tasks.tasks("acme")], [2, 1])


class Views(TasksCase):
    def test_tasks_are_listed_newest_first(self):
        self.deliver(read(said(5, text="This is the first.")))
        self.clock.now += 60
        self.deliver(read(said(7, text="This is the third."), said(6, text="This is the second.")))
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")],
                         ["This is the third.", "This is the second.", "This is the first."])
        self.assertEqual(len(self.tasks.tasks("acme", "new")), 3)
        self.assertEqual(len(self.tasks.tasks("acme", "open")), 3)
        self.assertEqual(self.tasks.tasks("acme", "closed"), [])
        for word in ("done", "", ["new"], 5):
            self.refused("bad_request", self.tasks.tasks, "acme", word)

    def test_the_list_gives_the_first_200_characters_and_the_task_its_message_whole(self):
        long = "".join(str(number % 10) for number in range(300))
        self.deliver(read(said(5, text=long, quote="Earlier", files=["a.pdf"], images=2)))
        [task] = self.tasks.tasks("acme")
        self.assertEqual(task["text"], long[:200])
        whole = self.tasks.task("acme", task["id"])
        self.assertEqual(whole["asked"], {
            "id": str(SINCE + 5), "author": "Ben Sample", "own": False, "sent": SINCE + 5,
            "text": long, "quote": "Earlier", "files": ["a.pdf"], "images": 2, "edited": False,
            "context": False})
        self.assertEqual({key: whole[key] for key in task}, task)
        self.assertEqual(self.tasks.task("acme", str(task["id"]))["id"], task["id"])

    def test_a_task_comes_with_up_to_25_earlier_messages_and_every_later_one_in_order(self):
        earlier = [said(number, text=f"earlier {number}", context=True) for number in range(1, 31)]
        later = [said(number, text=f"later {number}", author="User Name")
                 for number in range(41, 81)]
        rows = [*reversed(later), said(40, text="the question"), *reversed(earlier)]
        elsewhere = [said(35, context=True), said(45, author="User Name")]
        self.deliver(read(*rows), read(*elsewhere, chat=OTHER_CHAT))
        whole = self.whole()
        self.assertEqual(whole["asked"]["text"], "the question")
        self.assertEqual([m["text"] for m in whole["earlier"]],
                         [f"earlier {number}" for number in range(6, 31)])
        self.assertEqual([m["text"] for m in whole["later"]],
                         [f"later {number}" for number in range(41, 81)])

    def test_a_conversation_goes_by_the_newest_title_a_read_gave(self):
        self.deliver(read(said(5)))
        self.deliver(read(said(6), title=""))
        self.assertEqual({task["title"] for task in self.tasks.tasks("acme")}, {"Ben Sample"})
        self.deliver(read(said(7), title="Ben S. Sample"))
        self.assertEqual({task["title"] for task in self.tasks.tasks("acme")}, {"Ben S. Sample"})

    def test_the_list_gives_each_task_the_draft_that_awaits_the_person(self):
        def drafts():
            return {task["id"]: task["draft"] for task in self.tasks.tasks("acme")}

        one, two = self.filed(5), self.filed(6, chat=OTHER_CHAT)
        self.assertEqual(drafts(), {one: None, two: None})
        self.tasks.draft("acme", one, "It is attached.")
        self.assertEqual(drafts(), {one: "It is attached.", two: None})
        self.clock.now += 30
        self.tasks.draft("acme", one, "It is attached, with the chart.")
        self.assertEqual(drafts(), {one: "It is attached, with the chart.", two: None},
                         "of two drafts of a task, the one that awaits the person")
        self.assertEqual(self.tasks.task("acme", one)["draft"], "It is attached, with the chart.")
        self.tasks.draft("acme", two, "x" * 300)
        self.assertEqual(drafts()[two], "x" * 300, "a draft is given whole")
        self.tasks.close("acme", one, "dismissed")
        self.assertEqual(drafts()[one], None, "the draft of a closed task awaits nobody")

    def test_a_task_that_does_not_exist_is_not_found(self):
        self.deliver(read(said(5)))
        for identifier in (999, "999", "one", "", None, -1, True, 1.0, "1.0", 10 ** 30, "9" * 30):
            with self.subTest(identifier=identifier):
                self.refused("not_found", self.tasks.task, "acme", identifier)


if __name__ == "__main__":
    unittest.main()
