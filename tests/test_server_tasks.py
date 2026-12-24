import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from jobos.server import tasks as tasks_module
from jobos.server.tasks import Tasks, TasksError

SINCE = 1_798_000_000_000  # when the reader was switched on, in milliseconds since 1970
ENDED = 1_798_120_000.0    # when a pass ended, by the client's clock
CHAT = "19:abc@thread.v2"
OTHER_CHAT = "19:def@thread.v2"
LISTED = {"id": CHAT, "title": "Ben Sample", "section": "chats", "index": 0, "unread": False}


class Clock:
    """The server's clock, set by the test. With a `step`, every question moves it."""

    def __init__(self, now=1_798_120_005.0, step=0.0):
        self.now, self.step = now, step

    def __call__(self):
        self.now += self.step
        return self.now


class Failing:
    """A connection whose disk fails at the first statement that holds `text`."""

    def __init__(self, connection, text):
        self.connection, self.text = connection, text

    def execute(self, statement, values=()):
        if self.text in statement:
            raise sqlite3.OperationalError("disk I/O error")
        return self.connection.execute(statement, values)


def said(number, text="Please send the report.", author="Ben Sample", **more):
    """A message as a reader delivers it, sent `number` milliseconds after the switch."""
    stamp = SINCE + number
    return {"id": str(stamp), "author": author, "sent": stamp, "text": text, "quote": "",
            "files": [], "images": 0, "context": False, **more}


def read(*messages, chat=CHAT, **more):
    return {"id": chat, "ok": True, "title": "Ben Sample", "complete": True, "mark": "",
            "messages": list(messages), **more}


def delivery(*reads, names=("User Name",), **more):
    return {"source": "teams", "ended": ENDED, "since": SINCE, "self": list(names),
            "ok": True, "error": "", "detail": "", "seconds": 9.2,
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
        rows = self.connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                       "AND name NOT LIKE 'sqlite_%' ORDER BY name")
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

    def test_a_message_stored_without_words_takes_them_and_is_not_edited(self):
        self.deliver(read(said(5, text=" ", images=1)))
        self.deliver(read(said(5, text="Here is the chart.", files=["chart.png"], images=2)))
        asked = self.whole()["asked"]
        self.assertEqual((asked["text"], asked["files"], asked["images"], asked["edited"]),
                         ("Here is the chart.", ["chart.png"], 2, False))
        self.deliver(read(said(5, text="Here is the new chart.", files=["chart.png"])))
        self.assertTrue(self.whole()["asked"]["edited"], "an edit of it is seen from then on")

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
        rows = [said(5, author="User Name Jr"), said(6, author="User"), said(7, author="")]
        self.assertEqual(self.deliver(read(*rows), names=["User Name", " "])["filed"], 3)

    def test_a_delivery_that_names_nobody_as_the_person_is_refused(self):
        for names in (None, [], [""], [" "], "User Name", [7]):
            with self.subTest(names=names):
                body = delivery(read(said(5)), **{"self": names})
                why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
                self.assertTrue(why.startswith("self"), why)
        self.assertEqual(self.count("messages"), 0)


class Delivery(TasksCase):
    def test_a_body_that_fails_a_check_is_refused_whole_and_the_refusal_names_the_field(self):
        message = "reads[0].messages[0]"
        cases = [
            ("the delivery", []),
            ("the delivery", "teams"),
            ("source", delivery(source="mail")),
            ("source", delivery(source=None)),
            ("source", delivery(source=["teams"])),
            ("ended", delivery(ended=None)),
            ("ended", delivery(ended="now")),
            ("ended", delivery(ended=True)),
            ("ended", delivery(ended=0)),
            ("ended", delivery(ended=float("nan"))),
            ("ended", delivery(ended=float("inf"))),
            ("ended", delivery(ended=10 ** 400)),
            ("ok", delivery(ok=1)),
            ("ok", delivery(ok=None)),
            ("error", delivery(error=None)),
            ("detail", delivery(detail=7)),
            ("seconds", delivery(seconds="9")),
            ("seconds", delivery(seconds=-1)),
            ("seconds", delivery(seconds=None)),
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
                  with_listed(title=[word]), with_listed(index=word),
                  delivery(source=word), delivery(since=word), delivery(ended=word),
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
        body = {"source": "teams", "ended": ENDED, "since": SINCE, "self": ["User Name"],
                "ok": True, "list": [{"id": CHAT}],
                "reads": [{"id": CHAT, "ok": True, "messages": [bare], "more": "ignored"},
                          {"id": OTHER_CHAT, "skipped": True},
                          {"id": "19:ghi@thread.v2", "ok": False, "error": "not_open"}]}
        self.assertEqual(self.tasks.file("acme", "c_1", body),
                         {"ok": True, "filed": 1, "closed": 0})
        asked = self.whole()["asked"]
        self.assertEqual((asked["quote"], asked["files"], asked["images"], asked["context"]),
                         ("", [], 0, False))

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
        for state in ("working", "blocked", "ended"):
            with self.subTest(state=state):
                got = self.tasks.card("acme", task, "card-1", state, f"Said when {state}.")
                self.assertEqual(got, {**closed, "note": f"Said when {state}."})
        self.assertEqual(self.tasks.card("acme", task, "card-1", "ended")["note"],
                         "Said when ended.")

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
                                       "created": self.clock.now, "replaced": None})
                whole = self.tasks.task("acme", task)
                self.assertEqual((whole["state"], whole["why"], whole["drafts"]),
                                 ("ready", None, [got]))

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
            ("SET state = 'closed'", lambda tasks, task: tasks.close("acme", task, "dismissed",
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
        for why in ("sent", "answered", "done", "", None, ["dismissed"]):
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
                same = ("state", "why", "note", "card", "filed", "closed", "version", "drafts")
                now = self.tasks.task("acme", task)
                self.assertEqual({key: now[key] for key in same}, {key: old[key] for key in same})

    def test_each_edit_of_a_version_that_was_taken_files_the_next(self):
        self.brought("working")
        self.assertEqual(self.edit(), 1)
        self.assertEqual(self.edit(text="Please send the report by noon."), 0)
        self.assertEqual(self.versions(), [(2, "new"), (1, "working")])
        self.tasks.card("acme", self.whole()["id"], "card-2", "working")
        self.assertEqual(self.edit(text="Please send the report by ten."), 1)
        self.assertEqual(self.versions(), [(3, "new"), (2, "working"), (1, "working")])
        self.assertEqual(self.whole()["text"], "Please send the report by ten.")

    def test_a_message_that_got_its_words_is_a_new_task_once_its_task_was_taken(self):
        self.deliver(read(said(5, text="", images=1)))
        self.tasks.card("acme", self.whole()["id"], "card-1", "working")
        self.assertEqual(self.edit(text="Here is the chart."), 1)
        self.assertEqual(self.versions(), [(2, "new"), (1, "working")])
        self.assertFalse(self.whole()["asked"]["edited"], "its author changed nothing")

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

    def test_an_edit_that_reads_as_context_changes_the_words_and_files_nothing(self):
        """A reader that was switched off and on again gives what came before as context."""
        self.brought("working")
        self.assertEqual(self.edit(since=SINCE + 100), 0)
        self.assertEqual(self.versions(), [(1, "working")])
        self.assertEqual(self.whole()["text"], "Please send the report today.")


class Plan(TasksCase):
    def plan(self, job="acme"):
        return self.tasks.plan(job, "teams")

    def known(self, chat=CHAT, job="acme"):
        return self.plan(job)["known"][chat]

    def test_the_plan_tells_what_the_list_said_of_each_conversation(self):
        self.assertEqual(self.plan(), {"known": {}, "force": [],
                                       "limits": {"reads": 5, "rotation": 3, "seconds": 40}})
        rows = [listed(), listed(OTHER_CHAT, 1, section="pinned", unread=True)]
        self.deliver(**{"list": rows})
        self.assertEqual(self.plan()["known"], {
            CHAT: {"index": 0, "section": "chats", "unread": False, "read": 0.0, "last": ""},
            OTHER_CHAT: {"index": 1, "section": "pinned", "unread": True, "read": 0.0, "last": ""}})
        self.assertIs(type(self.known()["read"]), float)
        self.assertIs(self.known()["unread"], False)
        self.assertIs(self.known(OTHER_CHAT)["unread"], True)

    def test_a_newer_list_replaces_what_an_older_one_said(self):
        self.deliver(**{"list": [listed(), listed(OTHER_CHAT, 1)]})
        self.deliver(**{"list": [listed(OTHER_CHAT, 0, section="pinned", unread=True),
                                 listed(CHAT, 4)]})
        self.assertEqual((self.known()["index"], self.known(OTHER_CHAT)),
                         (4, {"index": 0, "section": "pinned", "unread": True, "read": 0.0,
                              "last": ""}))
        self.deliver(**{"list": [listed(OTHER_CHAT, 2)]})
        self.assertEqual(self.known(OTHER_CHAT),
                         {"index": 2, "section": "chats", "unread": False, "read": 0.0, "last": ""})
        self.assertEqual(self.known()["index"], 4,
                         "a conversation the list no longer shows keeps the place it had")
        self.deliver(**{"list": [{"id": CHAT}]})
        self.assertEqual(self.known(),
                         {"index": None, "section": "", "unread": False, "read": 0.0, "last": ""})

    def test_a_conversation_goes_by_the_title_of_the_list_when_its_read_gives_none(self):
        self.deliver(read(said(5), title=""), **{"list": [listed()]})
        self.assertEqual(self.whole()["title"], "Ben Sample")
        self.deliver(**{"list": [listed(title="")]})
        self.assertEqual(self.whole()["title"], "Ben Sample")
        self.deliver(**{"list": [listed(title="Ben S. Sample")]})
        self.assertEqual(self.whole()["title"], "Ben S. Sample")

    def test_a_good_read_tells_when_the_conversation_was_read_and_its_newest_message(self):
        sending = SINCE * 1_000_000 + 9  # the id of a message that is still being sent
        rows = [said(5), said(8, context=True), said(6, author="User Name"),
                {**said(9), "id": str(sending), "sent": sending}]
        self.deliver(read(*rows))
        self.assertEqual(self.known(), {"index": None, "section": "", "unread": False,
                                        "read": ENDED, "last": str(SINCE + 8)})
        self.deliver(read(said(3, context=True)), ended=ENDED + 60)
        self.assertEqual((self.known()["read"], self.known()["last"]),
                         (ENDED + 60, str(SINCE + 8)), "an older message is not the newest")
        self.deliver(read(chat=OTHER_CHAT), ended=ENDED + 120)
        self.assertEqual((self.known(OTHER_CHAT)["read"], self.known(OTHER_CHAT)["last"]),
                         (ENDED + 120, ""))
        self.assertEqual(self.known()["read"], ENDED + 60)

    def test_a_read_that_failed_or_was_skipped_tells_nothing_of_its_conversation(self):
        self.deliver(read(said(5)), read(said(6), chat=OTHER_CHAT))
        before = self.plan()["known"]
        self.deliver({**read(said(7)), "ok": False, "error": "not_open"},
                     {**read(said(8), chat=OTHER_CHAT), "skipped": True},
                     {"id": "19:ghi@thread.v2", "ok": False, "error": "not_open"},
                     ended=ENDED + 60)
        self.assertEqual(self.plan()["known"], before)
        self.assertEqual(sorted(before), [CHAT, OTHER_CHAT])

    def test_a_pass_that_failed_changes_nothing_that_is_known(self):
        self.deliver(read(said(5)), **{"list": [listed()]})
        before = self.plan()
        self.deliver(read(said(6)), ok=False, error="deadline", ended=ENDED + 60,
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
        self.deliver(read(chat=chats["ready"]), ended=ENDED + 60)
        self.assertEqual(self.plan()["force"], [chats["working"], chats["ready"]],
                         "the one that was read longest ago comes first")
        for task in self.tasks.tasks("acme", "open"):
            self.tasks.close("acme", task["id"], "dismissed")
        self.assertEqual(self.plan()["force"], [])

    def test_the_plan_is_made_for_one_job(self):
        self.deliver(read(said(9)), job="acme", **{"list": [listed(index=2)]})
        self.brought("working", 6, job="globex")
        self.assertEqual((self.plan("acme")["force"], self.plan("globex")["force"]), ([], [CHAT]))
        self.assertEqual(self.known(job="acme"), {"index": 2, "section": "chats", "unread": False,
                                                  "read": ENDED, "last": str(SINCE + 9)})
        self.assertEqual(self.known(job="globex"), {"index": None, "section": "", "unread": False,
                                                    "read": ENDED, "last": str(SINCE + 6)})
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
            "error": "", "detail": "", "failed": 0, "busy": 0, "seconds": 9.2,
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

    def test_a_pass_that_failed_keeps_no_event_of_its_reads(self):
        self.fails(reads=[read(said(5), mark="lost", complete=False)])
        self.assertEqual(self.events(), [])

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
        body = delivery(frames={"worst": 24.5, "late": 2, "asked": 3})
        del body["seconds"]
        self.tasks.file("acme", "c_1", body)
        self.assertEqual((self.health()["seconds"], self.health()["frames"]),
                         (None, {"asked": 3, "late": 2, "worst": 24.5}))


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
        self.assertEqual(self.deliver(read(said(5, text="Changed.")), job="globex")["filed"], 0)
        self.assertEqual([(task["id"], task["version"]) for task in self.tasks.tasks("globex")],
                         [(waiting, 1)])
        self.tasks.card("globex", waiting, "card-9", "working")
        self.assertEqual(self.deliver(read(said(5, text="Changed again.")), job="globex")["filed"],
                         1)
        self.assertEqual([task["version"] for task in self.tasks.tasks("globex")], [2, 1])
        self.assertEqual([task["version"] for task in self.tasks.tasks("acme")], [2, 1])


class Views(TasksCase):
    def test_tasks_are_listed_newest_first(self):
        self.deliver(read(said(5, text="first")))
        self.clock.now += 60
        self.deliver(read(said(7, text="third"), said(6, text="second")))
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")],
                         ["third", "second", "first"])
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

    def test_a_task_that_does_not_exist_is_not_found(self):
        self.deliver(read(said(5)))
        for identifier in (999, "999", "one", "", None, -1, True, 1.0, "1.0", 10 ** 30, "9" * 30):
            with self.subTest(identifier=identifier):
                self.refused("not_found", self.tasks.task, "acme", identifier)


if __name__ == "__main__":
    unittest.main()
