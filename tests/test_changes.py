"""The record of what was changed of a job: a line for each change that the page can make, whichever
way it was made, and none for anything else. The page and a program ask a real listener here, and
the command opens the same records itself, as beside a server that runs."""

import contextlib
import functools
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.server import changes, run, tasks_cli
from jobos.server import store as store_module
from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests import care_records_case, test_page_changes
from tests import test_server_tasks_api as served
from tests.care_records_case import P, T0
from tests.test_server_tasks import CHAT, Clock, Failing, own, read
from tests.test_text_cli import clocks_that_change

DISMISSED = test_page_changes.DISMISSED


def chat(number):
    """The identifier of a conversation, another one for each number."""
    return f"19:{number}@thread.v2"


def made(store, name, job="acme", at=100.0, way="page", what="task_closed"):
    """Have a change of its own leave a line in the records. The number of the line."""
    with store.transaction() as db:
        return changes.made(db, at, way, what, job, name)


def many(store, count):
    """That many lines of `acme`, whose names are the numbers from 1 on."""
    with store.transaction() as db:
        for number in range(1, count + 1):
            changes.made(db, 100.0, "page", "task_closed", "acme", str(number))


def when(moment):
    """A moment as the command shows it, by this computer's clock."""
    return datetime.fromtimestamp(moment).strftime("%Y-%m-%d %H:%M:%S")


class ChangesCase(test_page_changes.PageCase):
    """The job `acme` with a task and a browser that is signed in, and the commands of a person,
    which open the records of the server that listens here."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root / "home")}),
                      mock.patch.object(run, "store_path", return_value=self.store.path),
                      mock.patch.object(tasks_cli, "Store",
                                        functools.partial(Store, clock=self.clock))):
            patch.start()
            self.addCleanup(patch.stop)

    def run_command(self, *words):
        """Run `jobos server ...`. Its status, what it printed, and what it said on stderr."""
        printed, err = io.BytesIO(), io.StringIO()
        out = io.TextIOWrapper(printed, encoding="utf-8", newline="\n")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", *words])
            out.flush()
        return code, printed.getvalue().decode("utf-8"), err.getvalue()

    def printed(self, *words):
        """What a command prints that ends well and says nothing on stderr."""
        code, out, err = self.run_command(*words)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def lines(self):
        """The rows of the table as another program finds them in the file, the oldest first."""
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            return raw.execute("SELECT * FROM changes ORDER BY number").fetchall()

    def closed(self, task):
        """That a task was closed, and the moment."""
        found = self.one(task)
        self.assertEqual(found["state"], "closed")
        return found["closed"]


class WhatLeavesALine(ChangesCase):
    def test_a_key_that_may_change_closes_a_task_and_the_record_names_the_page(self):
        self.assertEqual(self.lines(), [])
        self.clock.step = 0.25      # so that no two questions for the time have one answer
        self.assertEqual(self.close()[0], 200)
        at = self.closed(self.task)
        self.assertEqual(self.lines(), [(1, at, "page", "acme", "task_closed", str(self.task))])

    def test_each_way_of_closing_a_task_leaves_the_same_line_but_for_its_way(self):
        by_command, by_program = (self.filed(number, chat=chat(number)) for number in (20, 21))
        self.assertEqual(self.close()[0], 200)
        self.assertIn("Dismissed this task", self.printed("dismiss", "acme", str(by_command)))
        self.assertEqual(self.close(task=by_program, token=served.OWNER)[0], 200)
        self.assertEqual(self.lines(), [
            (number, self.closed(task), way, "acme", "task_closed", str(task))
            for number, (way, task) in enumerate((
                ("page", self.task), ("command", by_command), ("program", by_program)), 1)])

    def test_a_task_that_a_program_closes_as_no_reply_leaves_the_same_line(self):
        self.assertEqual(self.close({"why": "no_reply"}, token=served.OWNER)[0], 200)
        self.assertEqual(self.lines(), [
            (1, self.clock.now, "program", "acme", "task_closed", str(self.task))])

    def test_closing_a_closed_task_leaves_no_line(self):
        self.close()
        [line] = self.lines()
        self.clock.now += 60
        for body, token in ((DISMISSED, self.key), (DISMISSED, served.OWNER),
                            ({"why": "no_reply"}, served.OWNER)):
            status, answer = self.close(body, token=token)
            self.assertEqual((status, answer["task"]["why"]), (200, "dismissed"))
        self.assertIn("is closed already", self.printed("dismiss", "acme", str(self.task)))
        self.assertEqual(self.lines(), [line])

    def test_a_task_that_the_records_close_by_themselves_leaves_no_line(self):
        """It was read that the draft was sent, or the card on which an agent worked has ended."""
        card = self.filed(20, chat=chat(20))
        self.tasks.draft("acme", self.task, "It is attached.")
        self.deliver(read(own(served.after(self.clock), "It is attached."), chat=CHAT))
        self.assertEqual(self.change(card, "card", {"card": "card-1", "state": "ended"})[0], 200)
        self.assertEqual({task["id"]: task["why"] for task in self.tasks.tasks("acme", "closed")},
                         {self.task: "sent", card: "no_reply"})
        self.assertEqual(self.lines(), [])

    def test_a_line_names_the_task_as_the_records_do(self):
        """And not as the address or the command does."""
        for number in range(20, 31):
            self.filed(number, chat=chat(number))
        self.assertEqual(self.close(task="012")[0], 200)
        self.printed("dismiss", "acme", "0011")
        self.assertEqual([name for *_, name in self.lines()], ["12", "11"])

    def test_a_change_that_is_refused_leaves_no_line(self):
        ready = self.filed(20, chat=chat(20))
        self.tasks.draft("acme", ready, "It is attached.")
        for body, task, token, refusal in (
                ({"why": "no_reply"}, ready, served.OWNER, (409, "not_allowed")),
                ({"why": "no_reply"}, ready, self.key, (403, "page_sends")),
                ({"why": "sent"}, ready, served.OWNER, (400, "bad_request")),
                (DISMISSED, 999, served.OWNER, (404, "not_found")),
                (DISMISSED, 999, self.key, (404, "not_found"))):
            status, answer = self.close(body, task, token=token)
            self.assertEqual((status, answer["error"]), refusal)
        self.assertEqual(self.lines(), [])

    def test_a_change_that_fails_leaves_no_line_and_a_line_that_fails_undoes_the_change(self):
        self.tasks.draft("acme", self.task, "It is attached.")
        before = self.one(self.task)
        for failing in ("SET note", "UPDATE tasks SET state", "INTO changes", "COMMIT"):
            with self.subTest(failing=failing):
                broken = Tasks(Failing(self.store._connection, failing, once=True),
                               self.store._lock, self.clock)
                with self.assertRaisesRegex(sqlite3.OperationalError, failing):
                    broken.close("acme", self.task, "dismissed", "Not for me.")
                self.assertEqual((self.one(self.task), self.lines()), (before, []))
        self.assertEqual(self.close()[0], 200, "the records are none the worse")
        self.assertEqual(len(self.lines()), 1)

    def test_the_record_of_changes_holds_no_text_of_a_request(self):
        """Each kind of change is made here with texts that the test knows."""
        by_command = self.filed(20, "The quarterly figures, please.", chat(20))
        by_program = self.filed(21, "The quarterly figures, please.", chat(21))
        self.tasks.draft("acme", by_program, "They are attached.")
        self.close(served.padded(DISMISSED, 200))
        self.printed("dismiss", "acme", str(by_command), "--note", "Ada has them already.")
        self.close({"why": "dismissed", "note": "Ada has them already."}, by_program,
                   token=served.OWNER)
        self.assertEqual([self.one(task)["note"] for task in (by_command, by_program)],
                         ["Ada has them already."] * 2)
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            columns = [name for _, name, *_ in raw.execute("PRAGMA table_info(changes)")]
        self.assertEqual(columns, ["number", "at", "way", "job", "what", "name"])
        lines = self.lines()
        self.assertEqual({text for line in lines for text in line if isinstance(text, str)},
                         {"page", "command", "program", "acme", "task_closed",
                          *map(str, (self.task, by_command, by_program))})
        self.assertEqual([[type(value) for value in line] for line in lines],
                         [[int, float, str, str, str, str]] * 3)

    def test_the_word_of_every_line_has_its_sentence(self):
        self.close()
        [line] = self.store.changes.listed()
        self.assertEqual(changes.WHAT[line["what"]].format(line["name"]),
                         f"closed the task {self.task}")


class TheCommand(ChangesCase):
    """`jobos server changes`."""

    def test_it_lists_what_was_changed_of_a_job_the_newest_first(self):
        by_command, by_program = (self.filed(number, chat=chat(number)) for number in (20, 21))
        start = self.clock.now
        self.close()
        made(self.store, "5", "globex", start)
        self.clock.now += 61
        self.printed("dismiss", "acme", str(by_command))
        self.clock.now += 3600
        self.close(task=by_program, token=served.OWNER)
        made(self.store, "3", at=start + 90061.75, way="server")
        self.assertEqual(self.printed("changes", "acme"), (
            f"{when(start + 90061)}  server   closed the task 3\n"
            f"{when(start + 3661)}  program  closed the task {by_program}\n"
            f"{when(start + 61)}  command  closed the task {by_command}\n"
            f"{when(start)}  page     closed the task {self.task}\n"))

    def test_without_a_job_it_lists_those_of_all_and_each_line_names_its_job(self):
        for name, job, way in (("1", "acme", "page"), ("2", "globex", "command")):
            made(self.store, name, job, self.clock.now, way)
        at = when(self.clock.now)
        self.assertEqual(self.printed("changes"), (
            f"{at}  globex  command  closed the task 2\n"
            f"{at}  acme    page     closed the task 1\n"))

    def test_where_nothing_was_changed_one_sentence_says_so(self):
        self.assertEqual(self.printed("changes"), "Nothing was changed yet.\n")
        made(self.store, "1", "globex")
        self.assertEqual(self.printed("changes", "acme"), "Nothing was changed for acme yet.\n")
        self.assertEqual(self.printed("changes", "acme", "--json"), "[]\n")

    @unittest.skipUnless(hasattr(time, "tzset"), "this system has no zone for one program alone")
    def test_the_times_are_those_of_this_computers_clock(self):
        for month in (3, 7):
            moment = datetime(2026, month, 14, 10, 41, 32, tzinfo=timezone.utc)
            made(self.store, str(month), at=moment.timestamp())
        with clocks_that_change():
            self.assertEqual(self.printed("changes", "acme"), (
                "2026-07-14 11:41:32  page     closed the task 7\n"
                "2026-03-14 10:41:32  page     closed the task 3\n"))

    def test_limit_is_a_whole_number_from_1_to_1000_and_50_where_it_is_not_given(self):
        many(self.store, 1001)
        for words, count in (((), 50), (("--limit", "1"), 1), (("--limit", "1000"), 1000)):
            for job in ((), ("acme",)):
                lines = self.printed("changes", *job, *words).splitlines()
                self.assertEqual((len(lines), lines[0].split()[-1]), (count, "1001"), words)
        for wrong in ("0", "1001", "-1"):
            self.assertEqual(self.run_command("changes", "acme", "--limit", wrong),
                             (1, "", "jobos: --limit is a whole number from 1 to 1000\n"))

    def test_a_job_that_is_not_there_is_said_in_one_line(self):
        code, out, err = self.run_command("changes", "nowhere")
        self.assertEqual((code, out, err), (1, "", 'jobos: there is no job called nowhere. Your '
                                                   'jobs are acme ("Acme Ltd") and globex.\n'))

    def test_with_json_it_prints_the_lines_as_the_records_give_them(self):
        self.close()
        made(self.store, "2", "globex")
        for words, lines in ((("acme",), self.store.changes.listed("acme")),
                             ((), self.store.changes.listed()),
                             (("--limit", "1"), self.store.changes.listed(limit=1))):
            self.assertTrue(lines)
            self.assertEqual(json.loads(self.printed("changes", *words, "--json")), lines)

    def test_a_word_that_this_command_does_not_know_is_printed_as_it_is(self):
        """A later JobOS can have written it, with a name that is no number."""
        made(self.store, "dev/EXAMPLE", way="telephone", what="example_added")
        made(self.store, "one\x1b[2J {} two\nthree", what="task_closed")
        self.assertEqual(self.printed("changes", "acme"), (
            f"{when(100)}  page     closed the task one\\x1b[2J {{}} two three\n"
            f"{when(100)}  telephone  example_added dev/EXAMPLE\n"))


class TheRequest(ChangesCase):
    """`GET /v1/owner/jobs/<job>/changes`."""

    ADDRESS = "/v1/owner/jobs/acme/changes"

    def test_it_gives_the_lines_of_the_job_the_newest_first_to_the_page_and_to_the_owner(self):
        self.close()
        made(self.store, "9", "globex")
        made(self.store, "12", at=1_773_484_892.0, way="command")
        for token in (self.key, self.looking(), served.OWNER):
            self.assertEqual(self.ask("GET", self.ADDRESS, token=token), (200, {"changes": [
                {"number": 3, "at": 1_773_484_892.0, "way": "command", "what": "task_closed",
                 "name": "12"},
                {"number": 1, "at": self.clock.now, "way": "page", "what": "task_closed",
                 "name": str(self.task)}]}))

    def test_a_job_without_a_change_has_no_lines_and_one_that_is_not_there_is_said(self):
        self.assertEqual(self.ask("GET", self.ADDRESS, token=self.key), (200, {"changes": []}))
        self.refused((404, "no_job"), "GET", "/v1/owner/jobs/nowhere/changes", token=self.key)

    def test_limit_is_a_whole_number_from_1_to_1000_and_50_where_it_is_missing(self):
        many(self.store, 1001)
        for query, count in (("", 50), ("?limits=1", 50), ("?limit=1", 1), ("?limit=1000", 1000),
                             ("?limit=2&limit=x", 2)):
            status, answer = self.ask("GET", self.ADDRESS + query, token=self.key)
            self.assertEqual((status, len(answer["changes"])), (200, count), query)
            self.assertEqual(answer["changes"][0]["name"], "1001")
        for wrong in ("0", "1001", "", "x", "-1", "1.0", "+1", "%201", "1%0A", "%D9%A1",
                      "9" * 5000):
            with self.subTest(limit=wrong[:9]):
                self.assertEqual(
                    self.refused((400, "bad_query"), "GET", f"{self.ADDRESS}?limit={wrong}",
                                 token=self.key),
                    "limit is a whole number from 1 to 1000")

    def test_it_is_read_and_nothing_else_and_only_by_who_may(self):
        self.close()
        lines = self.lines()
        for method in ("POST", "PUT"):
            self.refused((404, "not_found"), method, self.ADDRESS, {})
            self.refused((403, "page_reads"), method, self.ADDRESS, {}, token=self.key,
                         headers=self.own)
        self.refused((404, "not_found"), "GET", self.ADDRESS + "/1")
        self.refused((403, "page_reads"), "GET", self.ADDRESS + "/1", token=self.key)
        for token in (None, "wrong", self.laptop_token):
            self.refused((401, "unauthorized"), "GET", self.ADDRESS, token=token)
        self.assertEqual(self.lines(), lines)


class SentAgain(ChangesCase):
    """A person or a program that got no answer asks again, and two can ask at the same moment."""

    def closed_by(self, connection, task, token):
        """Send the request that closes a task, and wait until the records have it closed. Nobody
        reads the answer."""
        connection.request("POST", f"/v1/owner/jobs/acme/tasks/{task}/close",
                           json.dumps(DISMISSED), {"Authorization": "Bearer " + token, **self.own})
        deadline = time.monotonic() + 30
        while self.tasks.task("acme", task)["state"] != "closed":
            self.assertLess(time.monotonic(), deadline, "the task was not closed")
            time.sleep(0.01)

    def test_an_answer_that_was_lost_and_the_request_sent_again_changes_nothing_twice(self):
        for number, token in enumerate((self.key, served.OWNER), 1):
            with self.subTest(way=number):
                task = self.filed(20 + number, chat=chat(number))
                connection = http.client.HTTPConnection(*self.server.server_address[:2],
                                                        timeout=30)
                with contextlib.closing(connection):
                    self.closed_by(connection, task, token)
                before, lines = self.tasks.task("acme", task), self.lines()
                self.clock.now += 60
                status, answer = self.close(task=task, token=token)
                self.assertEqual((status, answer["task"]["closed"]), (200, before["closed"]))
                self.assertEqual((self.tasks.task("acme", task), self.lines()), (before, lines))
                self.assertEqual((len(lines), lines[-1][-1]), (number, str(task)))

    def test_two_requests_for_one_task_at_the_same_moment_leave_one_line(self):
        """Each that has read the task waits for the other to have read it too, for a second at the
        most. Two that read it before they may write would both find it open."""
        both, found, answers = threading.Barrier(2), Tasks._found, []

        def reading(tasks, *asked):
            row = found(tasks, *asked)
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(1)
            return row

        def ask(token):
            answers.append(self.close(token=token))

        with mock.patch.object(Tasks, "_found", reading):
            asking = [threading.Thread(target=ask, args=(token,))
                      for token in (self.key, served.OWNER)]
            for thread in asking:
                thread.start()
            for thread in asking:
                thread.join(30)
        self.assertEqual([status for status, _ in answers], [200, 200])
        self.assertEqual(answers[0], answers[1], "both are told what the task is")
        self.assertEqual(len(self.lines()), 1)

    def test_a_command_that_comes_second_leaves_no_second_line(self):
        """It works on the records beside the server, over a connection of its own. It has found the
        task open, and the page closes it before the command does."""
        closes = Tasks.close

        def second(tasks, *asked):
            if tasks is not self.tasks:
                self.assertEqual(self.close()[0], 200)
                self.clock.now += 60
            return closes(tasks, *asked)

        with mock.patch.object(Tasks, "close", second):
            self.printed("dismiss", "acme", str(self.task))
        self.assertEqual(self.lines(), [
            (1, self.clock.now - 60, "page", "acme", "task_closed", str(self.task))])
        self.assertEqual(self.closed(self.task), self.clock.now - 60)


class RecordsCase(unittest.TestCase):
    """The server's records in a temporary place, with the jobs `acme` and `globex`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.store = self.opened()
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")

    def opened(self):
        store = Store(self.path, clock=Clock())
        self.addCleanup(store.close)
        return store


class Reading(RecordsCase):
    def names(self, *asked, **more):
        return [line["name"] for line in self.store.changes.listed(*asked, **more)]

    def test_the_newest_lines_are_given_first_those_of_one_job_or_of_all(self):
        """Newest is what was written last, also where the clock was set back in between."""
        self.assertEqual(self.store.changes.listed(), [])
        for name, job, at in (("1", "acme", 100.0), ("2", "globex", 300.0), ("3", "acme", 200.0)):
            made(self.store, name, job, at)
        self.assertEqual(self.names(), ["3", "2", "1"])
        self.assertEqual((self.names("acme"), self.names("globex")), (["3", "1"], ["2"]))
        self.assertEqual(self.names("nowhere"), [])
        self.assertEqual(self.store.changes.listed("globex"), [
            {"number": 2, "at": 300.0, "way": "page", "job": "globex", "what": "task_closed",
             "name": "2"}])

    def test_as_many_are_given_as_were_asked_for_and_fifty_where_nobody_said(self):
        for number in range(1, 61):
            made(self.store, str(number), "acme" if number % 2 else "globex")
        self.assertEqual(self.names(limit=2), ["60", "59"])
        self.assertEqual(self.names("acme", 2), ["59", "57"])
        self.assertEqual(self.names(), [str(number) for number in range(60, 10, -1)])
        self.assertEqual(len(self.names("acme", limit=1000)), 30)

    def test_a_question_waits_while_the_connection_of_the_records_is_in_use(self):
        done = threading.Event()

        def ask():
            self.store.changes.listed()
            done.set()

        thread = threading.Thread(target=ask)
        with self.store._lock:
            thread.start()
            self.assertFalse(done.wait(0.3), "a question went past the lock of the records")
        thread.join(30)
        self.assertTrue(done.is_set())


class Writing(RecordsCase):
    def test_a_line_has_a_number_that_no_other_one_ever_has(self):
        self.assertEqual([made(self.store, name, job) for name, job in (
            ("1", "acme"), ("1", "globex"), ("2", "acme"))], [1, 2, 3])
        with self.store.transaction() as db:
            db.execute("DELETE FROM changes")
        self.assertEqual(made(self.store, "1"), 4, "also where the lines before it are gone")

    def test_a_line_goes_with_the_transaction_that_makes_the_change(self):
        with self.assertRaises(LookupError), self.store.transaction() as db:
            changes.made(db, 100.0, "page", "task_closed", "acme", "1")
            raise LookupError("the change failed after its line")
        self.assertEqual(self.store.changes.listed(), [])

    def test_a_line_is_of_a_job_that_the_records_have(self):
        with self.assertRaises(sqlite3.IntegrityError):
            made(self.store, "1", "nowhere")
        self.assertEqual(self.store.changes.listed(), [])


class OlderRecords(RecordsCase):
    def test_records_that_an_older_jobos_wrote_get_the_table_when_they_are_opened(self):
        """Without a step of their form: an older JobOS opens them afterward as before."""
        self.store.close()
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            raw.execute("DROP TABLE changes")
            raw.commit()
            held = list(raw.iterdump())
        self.assertFalse([line for line in held if line.startswith("CREATE TABLE changes ")])
        store = self.opened()
        self.assertEqual(store.changes.listed(), [])
        self.assertEqual(made(store, "1"), 1)
        self.assertEqual(store.job("acme")["name"], "Acme Ltd")
        store.close()
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            now = list(raw.iterdump())
        self.assertEqual([line for line in held if line not in now], [])
        self.assertIn(f"INSERT INTO \"meta\" VALUES('schema','{store_module.SCHEMA}');", held)

    def test_records_that_have_the_table_are_opened_again_with_what_it_holds(self):
        made(self.store, "1")
        before = self.store.changes.listed()
        self.store.close()
        self.assertEqual(self.opened().changes.listed(), before)


class ADeletion(care_records_case.Case):
    def test_a_deletion_of_a_stretch_keeps_what_was_changed_in_it(self):
        client = self.paired()
        self.deliver(client, T0, T0 + P - 1)
        made(self.store, "12", at=T0 + 15.0)
        before = self.store.changes.listed("acme")
        self.assertEqual(self.delete(T0, T0 + P)["unfinished"], 0)
        self.assertEqual(self.names(client), [], "the recording of that time is gone")
        self.assertEqual(self.store.changes.listed("acme"), before)


if __name__ == "__main__":
    unittest.main()
