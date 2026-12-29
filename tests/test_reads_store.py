"""What agents have read, in the server's records (`jobos.server.reads`): how a line gets there, how
the lines are told, and when they go."""

import contextlib
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import reads
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

STEP = 12
"""The step of the records' form with which the table came."""

DAY = 86400
MONDAY = 1773014400         # 2026-03-09 00:00:00 UTC
TUESDAY, WEDNESDAY, THURSDAY = (MONDAY + number * DAY for number in (1, 2, 3))
TEN = TUESDAY + 10 * 3600


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.path = Path(tmp.name)
        self.now = float(WEDNESDAY + 9 * 3600)
        self.store = Store(self.path / "server.db", clock=lambda: self.now)
        self.addCleanup(lambda: self.store.close())
        for slug in ("acme", "globex"):
            self.store.add_job(slug)
        self.reads = self.store.reads

    def left(self, what, first=None, last=None, agent="Claude Code", job="acme", client=None,
             after=60):
        """Have a line written a minute after the one before."""
        self.now += after
        self.reads.leave(job, agent, what, first, last, client)
        self.reads.write()

    def days(self, job="acme", edges=(MONDAY, TUESDAY, WEDNESDAY, THURSDAY), of=None):
        return self.reads.asked(job, list(edges), of)["days"]

    def lines(self, **asked):
        return [line for day in self.days(**asked) for line in day["lines"]]

    def rows(self):
        return self.store._connection.execute(
            "SELECT job, agent, what, first, last, client FROM reads ORDER BY number").fetchall()


class Written(Case):
    def test_a_line_has_when_who_and_which_time_and_nothing_else(self):
        self.left("words", TEN, TEN + 3600, client="c_1")
        read = [{"agent": "Claude Code", "reads": 1, "said": "the words on the screen once"}]
        self.assertEqual(self.reads.asked("acme", [WEDNESDAY, THURSDAY]), {
            "since": self.now, "agents": read, "days": [{
                "from": WEDNESDAY, "to": THURSDAY, "left_out": 0, "agents": read,
                "lines": [{"at": self.now, "agent": "Claude Code", "what": "words", "times": 1,
                           "said": "the words on the screen, {}", "form": "span",
                           "first": TEN, "last": TEN + 3600, "client": "c_1"}]}]})
        columns = [name for _, name, *_ in self.store._connection.execute(
            "PRAGMA table_info(reads)")]
        self.assertEqual(columns, ["number", "at", "job", "agent", "what", "first", "last",
                                   "client"])

    def test_who_leaves_a_line_waits_for_no_file(self):
        """Not even for one that another program holds: the line is written later."""
        with contextlib.closing(sqlite3.connect(self.path / "server.db",
                                                isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            before = time.monotonic()
            self.reads.leave("acme", "Hermes", "notes", None, None, None)
            self.assertLess(time.monotonic() - before, 1)
            self.assertEqual(self.rows(), [])
            other.execute("ROLLBACK")
        self.reads.write()
        self.assertEqual([tuple(row) for row in self.rows()],
                         [("acme", "Hermes", "notes", None, None, None)])

    def test_nobody_waits_for_a_line_that_cannot_be_written_yet(self):
        """The one that writes waits for the records without the lock that every request needs."""
        self.reads.leave("acme", "Hermes", "notes", None, None, None)
        with contextlib.closing(sqlite3.connect(self.path / "server.db", isolation_level=None,
                                                check_same_thread=False)) as other:
            other.execute("BEGIN IMMEDIATE")
            begun = threading.Event()
            connect = sqlite3.connect

            def connected(*args, **more):
                begun.set()
                return connect(*args, **more)

            with mock.patch.object(reads.sqlite3, "connect", connected):
                writer = threading.Thread(target=self.reads.write)
                writer.start()
                self.assertTrue(begun.wait(30))
                time.sleep(0.2)
                self.assertTrue(writer.is_alive(), "it waits for the other program")
                before = time.monotonic()
                self.assertEqual(self.store.job("acme")["slug"], "acme")
                self.assertLess(time.monotonic() - before, 1)
                other.execute("ROLLBACK")
                writer.join(30)
        self.assertFalse(writer.is_alive())
        self.assertEqual(len(self.rows()), 1)

    def test_lines_that_could_not_be_written_are_written_once_by_the_next_look(self):
        for agent in ("one", "two"):
            self.reads.leave("acme", agent, "notes", None, None, None)

        def failing(*args, **more):
            self.reads.leave("acme", "three", "notes", None, None, None)
            raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(reads.sqlite3, "connect", failing), \
                self.assertRaises(sqlite3.OperationalError):
            self.reads.write()
        self.reads.write()
        self.reads.write()
        self.assertEqual([row["agent"] for row in self.rows()], ["one", "two", "three"])

    def test_what_waits_has_a_bound(self):
        with mock.patch.object(reads, "WAITING", 2):
            for agent in ("one", "two", "three"):
                self.reads.leave("acme", agent, "notes", None, None, None)
            self.reads.write()
        self.assertEqual([row["agent"] for row in self.rows()], ["one", "two"])


class Told(Case):
    def said(self, **asked):
        return [(line["agent"], line["said"], line["times"]) for line in self.lines(**asked)]

    def test_days_and_lines_come_the_newest_first_and_a_day_without_a_line_is_left_out(self):
        self.now = float(MONDAY + 3600)
        self.left("notes")
        self.now = float(WEDNESDAY + 3600)
        self.left("statements")
        self.left("notes")
        self.left("notes", job="globex")
        self.assertEqual([(day["from"], [line["what"] for line in day["lines"]])
                          for day in self.days()],
                         [(WEDNESDAY, ["notes", "statements"]), (MONDAY, ["notes"])])
        self.assertEqual(self.reads.asked("acme", [TUESDAY, WEDNESDAY]),
                         {"since": MONDAY + 3660, "agents": [], "days": []})
        self.assertEqual(self.reads.asked("nobody", [TUESDAY, WEDNESDAY]),
                         {"since": None, "agents": [], "days": []})

    def test_a_moment_belongs_to_the_day_that_begins_with_it(self):
        self.now = float(TUESDAY)
        self.left("notes", after=0)
        for edges in ((MONDAY, TUESDAY, WEDNESDAY), (TUESDAY, WEDNESDAY)):
            self.assertEqual([day["from"] for day in self.days(edges=edges)], [TUESDAY])
        self.assertEqual(self.days(edges=(MONDAY, TUESDAY)), [])

    def test_equal_reads_one_after_the_other_are_one_line_with_a_count(self):
        for _ in range(3):
            self.left("words", TEN, TEN + 3600)
        self.left("words", TEN, TEN + 1800)
        self.left("words", TEN, TEN + 1800, agent="Hermes")
        self.left("words", TEN, TEN + 1800, agent="Hermes")
        self.left("words", TEN, TEN + 1800, agent="Hermes", client="c_1")
        self.left("search")
        self.left("words", TEN, TEN + 3600)
        self.assertEqual(self.said(), [
            ("Claude Code", "the words on the screen, {}", 1),
            ("Claude Code", "searched the words on the screen, {}", 1),
            ("Hermes", "the words on the screen, {}", 1),
            ("Hermes", "the words on the screen, {}, 2 times", 2),
            ("Claude Code", "the words on the screen, {}", 1),
            ("Claude Code", "the words on the screen, {}, 3 times", 3)])
        self.assertEqual(self.lines()[0]["at"], self.now, "the newest of a line is its time")

    def test_pictures_in_a_row_are_one_line_from_the_first_moment_to_the_last(self):
        for minute, client in ((17, "c_1"), (2, "c_1"), (40, "c_1")):
            self.left("picture", TEN + 60 * minute, TEN + 60 * minute, client=client)
        [line] = self.lines()
        self.assertEqual((line["said"], line["form"], line["first"], line["last"], line["client"],
                          line["times"]),
                         ("3 pictures, {}", "span", TEN + 120, TEN + 2400, "c_1", 3))
        self.left("picture", TEN, TEN, client="c_2")
        [line] = self.lines()
        self.assertEqual((line["said"], line["first"], line["client"]),
                         ("4 pictures, {}", TEN, None), "no one computer has them all")

    def test_pictures_of_one_moment_are_told_by_that_moment(self):
        self.left("picture", TEN, TEN)
        self.assertEqual([(line["said"], line["form"]) for line in self.lines()],
                         [("a picture at {}", "moment")])
        self.left("picture", TEN, TEN)
        self.assertEqual([(line["said"], line["form"]) for line in self.lines()],
                         [("a picture at {}, 2 times", "moment")])

    def test_notes_in_a_row_are_one_line_whatever_time_they_are_of(self):
        self.left("notes")
        self.left("notes", MONDAY, TUESDAY)
        self.left("notes", TUESDAY, WEDNESDAY)
        self.assertEqual([(line["said"], line["form"], line["first"], line["last"])
                          for line in self.lines()],
                         [("notes of the job, 3 times", None, None, None)])

    def test_a_meeting_that_became_longer_in_between_is_the_same_one(self):
        """It is told by its beginning alone, so two lines of it would say the same."""
        for minutes in (10, 15, 20):
            self.left("said", TEN, TEN + 60 * minutes, client="c_1")
        self.left("said", TEN + 7200, TEN + 9000, client="c_1")
        self.assertEqual([(line["said"], line["first"], line["last"], line["client"])
                          for line in self.lines()], [
            ("what was said in the meeting of {}", TEN + 7200, TEN + 9000, "c_1"),
            ("what was said in the meeting of {}, 3 times", TEN, TEN + 1200, "c_1")])

    def test_the_end_of_a_day_ends_a_line(self):
        self.now = float(WEDNESDAY - 90)
        for _ in range(3):
            self.left("notes")
        self.assertEqual([[line["times"] for line in day["lines"]] for day in self.days()],
                         [[2], [1]])

    def test_a_search_without_an_end_reaches_to_the_moment_at_which_it_was_made(self):
        self.left("search", TEN)
        self.left("search")
        self.assertEqual([(line["first"], line["last"]) for line in self.lines()],
                         [(None, self.now), (TEN, self.now - 60)])

    def test_the_head_of_a_day_sums_up_what_each_agent_read(self):
        """The one that read the most comes first, and the words come in one order for all."""
        self.left("notes", agent="An agent")
        for number in range(3):
            self.left("search")
            self.left("picture", TEN + number, TEN + number)
        self.left("words", TEN, TEN + 60)
        self.left("said", TEN, TEN + 60)
        self.left("said", TEN, TEN + 60)
        [day] = self.days()
        self.assertEqual(day["agents"], [
            {"agent": "Claude Code", "reads": 9,
             "said": "3 pictures, the words on the screen once, what was said in meetings 2 times "
                     "and 3 searches of the screens"},
            {"agent": "An agent", "reads": 1, "said": "notes of the job once"}])

    def test_a_number_over_a_thousand_has_a_comma(self):
        for number in range(1001):
            self.reads.leave("acme", "Codex", "notes", None, None, None)
        for number in range(1000):
            self.reads.leave("acme", "Hermes", "picture", TEN + number, TEN + number, None)
        self.reads.write()
        [day] = self.days()
        self.assertEqual([one["said"] for one in day["agents"]],
                         ["notes of the job 1,001 times", "1,000 pictures"])
        self.assertEqual([line["said"] for line in day["lines"]],
                         ["1,000 pictures, {}", "notes of the job, 1,001 times"])

    def test_the_head_of_the_answer_sums_up_all_of_its_days(self):
        self.now = float(TEN + 7200)
        self.left("words", TEN, TEN + 60)
        self.left("search")
        self.now = float(WEDNESDAY)
        self.left("words", TEN, TEN + 60, agent="Hermes")
        self.left("words", TEN, TEN + 60)
        everything, tuesday, of = (self.reads.asked("acme", [MONDAY, TUESDAY, WEDNESDAY, THURSDAY]),
                                   self.reads.asked("acme", [TUESDAY, WEDNESDAY]),
                                   self.reads.asked("acme", [MONDAY, THURSDAY], (TEN, TEN + 30)))
        self.assertEqual(everything["agents"], [
            {"agent": "Claude Code", "reads": 3,
             "said": "the words on the screen 2 times and 1 search of the screens"},
            {"agent": "Hermes", "reads": 1, "said": "the words on the screen once"}])
        self.assertEqual([one["reads"] for one in tuesday["agents"]], [2])
        self.assertEqual(of["agents"], everything["agents"])
        self.assertEqual(self.reads.asked("acme", [MONDAY, THURSDAY], (TEN - 60, TEN))["agents"],
                         [{"agent": "Claude Code", "reads": 1, "said": "1 search of the screens"}])

    def test_agents_that_read_as_often_stand_by_their_names(self):
        for agent in ("Claude Code", "Codex"):
            self.left("notes", agent=agent)
        self.assertEqual([one["agent"] for one in self.days()[0]["agents"]],
                         ["Claude Code", "Codex"])

    def test_an_answer_has_a_bound_and_says_of_each_day_how_many_lines_it_leaves_out(self):
        self.now = float(TUESDAY)
        for hour in range(3):
            self.left("words", TEN, TEN + 3600 * (hour + 1))
        self.now = float(WEDNESDAY)
        for hour in range(3):
            self.left("words", TEN, TEN + 3600 * (hour + 1))
        with mock.patch.object(reads, "MOST", 4):
            days = self.days()
        self.assertEqual([(len(day["lines"]), day["left_out"], day["agents"][0]["reads"])
                          for day in days], [(3, 0, 3), (1, 2, 3)])

    def test_a_word_that_a_later_jobos_wrote_is_told_as_it_is(self):
        self.left("melodies", TEN, TEN)
        [day] = self.days()
        self.assertEqual((day["lines"][0]["said"], day["lines"][0]["form"],
                          day["agents"][0]["said"]), ("melodies", None, "melodies once"))

    def test_every_word_has_its_sentences(self):
        for word, kind in reads.WHAT.items():
            with self.subTest(word=word):
                self.assertEqual(kind.said.count("{}"), 0 if kind.form is None else 1)
                self.assertIn(kind.form, (None, "moment", "start", "span", "days"))
                self.assertEqual((kind.once.count("{}"), kind.often.count("{}")), (0, 1))
        self.assertEqual({word for word, kind in reads.WHAT.items() if kind.row}, {"picture"})


class OfATime(Case):
    """What was read of a stretch of time, whenever that was."""

    def found(self, first, last):
        return [line["what"] for line in self.lines(of=(first, last))]

    def test_a_stretch_that_was_read_counts_where_the_two_share_a_moment(self):
        self.left("words", TEN, TEN + 3600)
        for first, last, met in ((TEN - 60, TEN, False), (TEN - 60, TEN + 1, True),
                                 (TEN + 3599, TEN + 7200, True), (TEN + 3600, TEN + 7200, False)):
            with self.subTest(first=first - TEN, last=last - TEN):
                self.assertEqual(self.found(first, last), ["words"] * met)

    def test_a_picture_counts_up_to_ten_seconds_before_the_stretch(self):
        """Where nothing was recorded at a moment, the picture is that of the recording after it."""
        self.left("picture", TEN, TEN)
        for first, last, met in ((TEN - 60, TEN, False), (TEN - 60, TEN + 1, True),
                                 (TEN + 10, TEN + 60, True), (TEN + 11, TEN + 60, False)):
            with self.subTest(first=first - TEN, last=last - TEN):
                self.assertEqual(self.found(first, last), ["picture"] * met)

    def test_a_search_without_ends_holds_every_time_up_to_itself(self):
        self.left("search")
        self.left("search_said", TEN)
        self.assertEqual(self.found(0, 60), ["search"])
        self.assertEqual(self.found(TEN, TEN + 60), ["search_said", "search"])
        self.assertEqual(self.found(self.now - 30, self.now + 60), ["search_said"])
        self.assertEqual(self.found(self.now, self.now + 60), [])

    def test_what_has_no_time_is_of_none(self):
        self.left("notes")
        self.left("statements")
        self.left("notes", TUESDAY, WEDNESDAY)
        self.assertEqual(self.found(TUESDAY, WEDNESDAY), ["notes"])
        self.assertEqual(self.lines(of=(TUESDAY, WEDNESDAY))[0]["times"], 1)

    def test_a_stretch_was_read_so_often_and_searched_so_often(self):
        self.assertEqual(self.reads.of("acme", TEN, TEN + 60),
                         {"reads": 0, "searches": 0, "agents": []})
        self.left("words", TEN, TEN + 3600)
        self.left("picture", TEN + 5, TEN + 5)
        self.left("said", TEN, TEN + 1800, agent="Hermes")
        self.left("notes", TUESDAY, WEDNESDAY)
        self.left("search", agent="Codex")
        self.left("search_said", MONDAY, WEDNESDAY)
        self.left("words", TEN, TEN + 3600, job="globex", agent="Other")
        # That there were recordings and meetings is a time and nothing that was in them.
        self.left("recorded", TUESDAY, WEDNESDAY)
        self.left("meetings", TUESDAY, WEDNESDAY)
        self.assertEqual(self.reads.of("acme", TEN, TEN + 60),
                         {"reads": 4, "searches": 2, "agents": ["Claude Code", "Hermes"]})


class Gone(Case):
    def test_a_line_goes_after_a_year(self):
        self.left("notes")
        self.left("statements")
        kept = self.now
        self.now = kept + reads.KEEP_DAYS * DAY
        self.reads.forget()
        self.assertEqual([row["what"] for row in self.rows()], ["statements"])
        self.now += 1
        self.reads.forget()
        self.assertEqual(self.rows(), [])
        self.assertGreaterEqual(reads.KEEP_DAYS, 365)

    def test_nothing_is_written_into_the_records_where_no_line_is_old(self):
        self.left("notes")
        with mock.patch.object(self.store, "transaction", side_effect=AssertionError):
            self.reads.forget()

    def test_the_list_of_one_job_is_cleared_with_what_waits_for_it(self):
        self.left("notes")
        self.left("notes", job="globex")
        self.reads.leave("acme", "Hermes", "notes", None, None, None)
        self.reads.leave("globex", "Hermes", "notes", None, None, None)
        self.assertEqual(self.reads.clear("acme", "page"), 2)
        self.reads.write()
        self.assertEqual([(row["job"], row["agent"]) for row in self.rows()],
                         [("globex", "Claude Code"), ("globex", "Hermes")])
        [line] = self.store.changes.listed("acme")
        self.assertEqual((line["way"], line["what"], line["name"], line["at"]),
                         ("page", "reads_cleared", "2", self.now))

    def test_a_list_without_a_line_is_cleared_and_nothing_was_changed(self):
        self.assertEqual(self.reads.clear("acme", "command"), 0)
        self.assertEqual(self.store.changes.listed(), [])


class InTheServer(Case):
    """The thread that writes the lines and has the old ones go."""

    def run_until(self, met):
        stop = threading.Event()
        thread = reads.start(self.reads, stop, soon=0.01)
        try:
            until = time.monotonic() + 30
            while not met() and time.monotonic() < until:
                time.sleep(0.01)
            self.assertTrue(met())
        finally:
            stop.set()
            thread.join(30)
        self.assertFalse(thread.is_alive())

    def test_it_writes_what_was_left_and_forgets_what_is_old(self):
        self.left("notes")
        self.now += reads.KEEP_DAYS * DAY + 60
        self.reads.leave("acme", "Hermes", "statements", None, None, None)
        self.run_until(lambda: [row["what"] for row in self.rows()] == ["statements"])

    def test_a_failure_is_said_once_and_the_next_look_tries_again(self):
        self.reads.leave("acme", "Hermes", "notes", None, None, None)
        tries, connect = [], sqlite3.connect

        def failing(*args, **more):
            tries.append(1)
            if len(tries) < 4:
                raise sqlite3.OperationalError("database is locked")
            return connect(*args, **more)

        with mock.patch.object(reads.sqlite3, "connect", failing), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.run_until(self.rows)
        self.assertEqual(len(logged.output), 1)
        self.assertIn("what agents have read could not be written down: database is locked",
                      logged.output[0])


class Form(Case):
    """The step of the records' form with which the table came."""

    def layout(self, path):
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return (raw.execute("PRAGMA table_info(reads)").fetchall(),
                    raw.execute("PRAGMA index_list(reads)").fetchall())

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        wanted = self.layout(self.path / "server.db")
        self.assertEqual((len(wanted[0]), len(wanted[1])), (8, 1))
        for number in range(1, store_module.SCHEMA):
            with self.subTest(form=number):
                path = self.path / f"form-{number}.db"
                with contextlib.closing(sqlite3.connect(path)) as raw:
                    raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
                    for step in range(3, number + 1):
                        for statement in store_module._STEPS[step]:
                            raw.execute(statement)
                    raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
                    raw.commit()
                Store(path).close()
                self.assertEqual(self.layout(path), wanted)

    def test_a_jobos_from_before_the_table_refuses_the_file(self):
        self.assertIn(STEP, store_module._STEPS)
        with mock.patch.object(store_module, "SCHEMA", STEP - 1), \
                self.assertRaises(StoreError) as refused:
            Store(self.path / "server.db")
        self.assertEqual(refused.exception.code, "schema")


if __name__ == "__main__":
    unittest.main()
