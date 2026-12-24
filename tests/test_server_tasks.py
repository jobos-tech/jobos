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
