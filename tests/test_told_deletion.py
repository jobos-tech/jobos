"""What the questions before a deletion name, of `jobos server delete` and of `jobos client delete`:
everything that goes, and nothing of which there is none."""

import os
import unittest
from unittest import mock

from jobos.client import cli as client_cli
from jobos.client import deletions, front_log, pairing, run
from jobos.server import deletion
from tests import test_delete_beforehand as beforehand
from tests.care_records_case import P, T0
from tests.forgetting_case import Case as Replies
from tests.front_case import NOTES, SHEET, Log
from tests.promises_case import Case as Promises
from tests.statements_case import CREW, PILOT
from tests.test_care_records_commands import CommandCase, Keyboard, at

LOG = "The log of the windows of that time is deleted."
LOG_HERE = "What this computer still has of the log of the windows of that time is deleted."
PLAN = {**CREW, "text": "Send Ada the plan of the yards."}
KNOWN = pairing.Pairing("http://127.0.0.1:1", "c_0123456789ab", "", {"slug": "acme"})
COUNTS = ("meetings", "notes", "statements", "downloads", "work", "replies", "windows",
          "promises", "tasks")


class Told(Promises, Replies, Log):
    """The time of a meeting, a promise that was made in it, and a log of its windows."""

    def meets(self) -> None:
        self.meeting = self.met()
        self.first, self.last = self.meeting["start"], self.meeting["end"]

    def log_of_it(self) -> None:
        since = int(self.first - self.began)
        self.noted((since, NOTES), (since + 90, SHEET), end=since + 5 * P)

    def noted_of_it(self) -> int:
        """How many windows and times without a touch the records have."""
        return sum(self.store._one(f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in (
            "front", "touches WHERE nobody = 1"))


class AtTheServer(CommandCase, Told):
    """`jobos server delete` of the time of the meeting."""

    def setUp(self):
        super().setUp()
        self.meets()

    def shown(self, *words) -> str:
        """What the command shows before the person types `n`."""
        status, out, err = self.deletes(*self.stretch(self.first, self.last), *words,
                                        keyboard=Keyboard("n"))
        self.assertEqual((status, err), (1, ""))
        self.assertTrue(out.endswith("Nothing was deleted.\n"), out)
        return out

    def test_the_promises_leave_the_list_and_it_says_which(self):
        first = self.promise()
        self.assertIn(f"\n1 promise leaves the list of tasks with its statement: {first}.\n",
                      self.shown())
        second = self.promise(PLAN)
        self.assertIn("\n2 promises leave the list of tasks with their statements: "
                      f"{first} and {second}.\n", self.shown())
        self.assertEqual(sorted(self.open()), [first, second])
        self.assertEqual(self.deletes(*self.stretch(self.first, self.last), "--yes")[0], 0)
        self.assertEqual(self.open(), [])

    def test_a_promise_that_is_closed_is_on_no_list_that_it_could_leave(self):
        self.tasks.close("acme", self.promise(), "done")
        self.assertNotIn("the list of tasks", self.shown())

    def test_what_was_said_of_a_promise_goes_with_it_and_no_task_is_said_to_stay(self):
        line, task = self.promise(), self.task()
        self.says(line, to_do="Ask Ben for the list")
        out = self.shown()
        self.assertIn(f"\n1 promise leaves the list of tasks with its statement: {line}.\n", out)
        self.assertNotIn("task stays", out)
        self.rests(task, 0, {"kind": "statement", "statement": self.noted["id"], "quote": "x"})
        self.assertIn("\nWhat was said of 1 task goes, because it rests on this time. The task "
                      f"stays: {task}.\n", self.shown())

    def test_where_the_statements_are_kept_the_promises_are_too(self):
        line = self.promise()
        self.assertNotIn("the list of tasks", self.shown("--keep-notes"))
        self.assertEqual(self.open(), [line])

    def test_the_log_of_the_windows_is_named_where_there_is_one(self):
        self.assertNotIn("log of the windows", self.shown())
        self.log_of_it()
        self.assertEqual(self.shown().count(f"\n{LOG}\n"), 1)
        # Also where no recording is there, as after the pictures went for their age.
        self.last = self.first
        self.first = int(self.first) + 40 * P
        self.last = self.first + P
        self.assertNotIn("log of the windows", self.shown())
        self.noted((self.first - self.began, NOTES), end=self.first - self.began + 60)
        out = self.shown()
        self.assertIn("The server has no recording for acme from ", out)
        self.assertEqual(out.count(f"\n{LOG}\n"), 1)

    def test_a_time_in_which_nobody_touched_it_is_of_the_log_too(self):
        since = int(self.first - self.began)
        self.take(self.log(start=since, end=since + P, untouched=[]))
        self.assertNotIn("log of the windows", self.shown(), "there was none")
        self.take(self.log(start=since + P, end=since + 2 * P,
                           untouched=[(since + P + 30, since + P + 200)]))
        self.assertIn(f"\n{LOG}\n", self.shown())

    def test_the_log_of_an_application_is_named_once(self):
        self.log_of_it()
        line = self.promise()
        status, out, _ = self.deletes("--app", NOTES[1], keyboard=Keyboard("n"))
        self.assertEqual((status, out.count(LOG)), (1, 1), out)
        self.assertIn(f"with its statement: {line}.\n", self.deletes(
            "--app", SHEET[1], keyboard=Keyboard("n"))[1])

    def test_a_server_that_runs_an_older_jobos_names_neither(self):
        """After an update the command can be newer than the server that still runs."""
        self.log_of_it()
        self.promise()
        shown = deletion._Plan.shown

        def older(plan):
            return {key: found for key, found in shown(plan).items()
                    if key not in ("windows", "promises")}

        with mock.patch.object(deletion._Plan, "shown", older):
            out = self.shown()
        self.assertIn("These statements from the meetings are deleted:", out)
        self.assertNotIn("the list of tasks", out)


class OfAnApplication(CommandCase, Told):
    """`jobos server delete --app` of one that was in front three times on one day, each time in
    recordings of its own."""

    def setUp(self):
        super().setUp()
        for number in range(8):
            self.deliver(self.client, T0 + number * P, T0 + (number + 1) * P - 1)
        self.noted((0, SHEET), (400, NOTES), (500, SHEET), (1000, NOTES), (1010, SHEET),
                   (2000, NOTES), (2010, SHEET), end=8 * P)
        self.saturday = self.written("day", "Saturday", day=at(T0, "%Y-%m-%d"))["id"]

    def of_replies(self, *words) -> list[str]:
        """What the question says of the replies and of what was said of a task."""
        status, out, err = self.deletes("--app", NOTES[1], *words, keyboard=Keyboard("n"))
        self.assertEqual((status, err), (1, ""))
        return [line for line in out.splitlines() if "rests on this time" in line
                or "rest on this time" in line]

    def on_the_day(self) -> dict:
        return {"kind": "note", "note": self.saturday, "quote": "What was said."}

    def seen(self, second: int) -> dict:
        """What stood on the screen so many seconds after `T0`."""
        return {"kind": "screen", "client": self.client.id, "at": T0 + second,
                "until": T0 + second, "quote": "x"}

    def test_what_rests_on_the_record_of_a_day_alone_is_named_where_that_goes(self):
        """The record is in the plan of each of the three stretches, and goes with the first."""
        task, other = self.task(1), self.task(2)
        self.reply(task, self.on_the_day())
        self.rests(other, 0, self.on_the_day())
        self.assertEqual(self.of_replies(), [])
        said = [f"1 reply loses its words, because it rests on this time. Its task stays: {task}.",
                "What was said of 1 task goes, because it rests on this time. The task stays: "
                f"{other}."]
        self.assertEqual(self.of_replies("--day-notes"), said)
        status, out, _ = self.deletes("--app", NOTES[1], "--day-notes", "--yes")
        self.assertEqual(status, 0)
        self.assertIn("; 1 record is deleted; 1 reply loses its words; what was said of 1 task "
                      "goes.\n", out)
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_a_reply_that_rests_on_several_of_the_stretches_counts_once(self):
        """The second reply to a message goes with the first one, and by itself as well."""
        task = self.task()
        self.reply(task, self.seen(450), self.seen(2005))
        self.assertEqual(self.of_replies(), [
            f"1 reply loses its words, because it rests on this time. Its task stays: {task}."])
        self.reply(task, self.seen(1005), self.on_the_day())
        for words in ([], ["--day-notes"]):
            self.assertEqual(self.of_replies(*words), [
                "2 replies lose their words, because they rest on this time. Their task stays: "
                f"{task}."])

    def test_a_server_of_an_older_jobos_does_not_say_which_replies_it_has_counted(self):
        self.reply(self.task(), self.seen(450))
        shown = deletion._Plan.shown

        def older(plan):
            found = shown(plan)
            return {**found, "replies": {key: what for key, what in found["replies"].items()
                                         if key != "each"}}

        with mock.patch.object(deletion._Plan, "shown", older):
            [said] = self.of_replies()
        self.assertTrue(said.startswith("1 reply loses its words, "), said)


class AtTheComputer(beforehand.Case, Told):
    """`jobos client delete` with a server that says beforehand what goes."""

    def meets(self) -> None:
        self.meeting = self.met(T0 + 20 * P)
        self.first, self.last = self.meeting["start"], self.meeting["end"]

    def question(self) -> str:
        return " ".join(self.asked(first=int(self.first), last=int(self.last))[1].split())

    def would(self) -> dict:
        answer = self.api().would_delete(int(self.first), int(self.last))
        return {key: answer[key] for key in COUNTS[-3:]}

    def test_of_recordings_alone_nothing_else_is_named(self):
        _, out = self.asked()
        self.assertIn("and on its server (Acme Ltd) 4 recordings (400 bytes) of that time and the "
                      "words read from them. It cannot be undone. Go on? [y/N] ", out)

    def test_everything_that_goes_is_named(self):
        self.meets()
        self.log_of_it()
        lines = [self.promise(), self.promise(PLAN)]
        self.written("meeting", "The plan", meeting=self.meeting["id"],
                     input=self.meeting["sound"])
        task, other = self.task(1), self.task(2)
        rests = {"kind": "statement", "statement": self.noted["id"], "quote": "x"}
        self.reply(task, rests)
        self.rests(other, 0, rests)
        said = self.question()
        self.assertIn(" of that time, the words read from them, the transcripts of the meetings in "
                      "it, and the records and the statements about those meetings. Where enough "
                      "of a meeting is left, it has a new transcript with the words of the "
                      "recordings that are left. 2 promises leave the list of tasks with their "
                      "statements. A reply to a colleague that names something of that time as "
                      "what it rests on loses its words there. What was said of a task goes where "
                      "it names something of that time as what it rests on. "
                      f"{LOG} ", said)
        self.assertEqual(self.would(), {"windows": self.noted_of_it(), "promises": 2, "tasks": 1})
        self.assertEqual(sorted(self.open()), [*lines, task, other])
        self.api().delete("0" * 32, int(self.first), int(self.last))
        self.assertEqual((self.noted_of_it(), sorted(self.open())), (0, [task, other]))

    def test_it_is_told_numbers_alone(self):
        self.meets()
        self.log_of_it()
        self.promise()
        answer = self.api().would_delete(int(self.first), int(self.last))
        self.assertTrue(all(type(answer[key]) is int for key in COUNTS), answer)

    def test_the_count_of_the_log_is_what_then_goes(self):
        """Of a stretch that cuts windows the ends stay, and they are counted all the same."""
        self.noted((0, NOTES), (90, SHEET), (P + 30, NOTES), end=12 * P)
        for first, last in ((T0 + P, T0 + 2 * P), (T0 + 3 * P + 40, T0 + 3 * P + 50)):
            self.first, self.last = first, last
            before = {row["start"]: row["until"] for row in self.store._all("SELECT * FROM front")}
            said = self.would()["windows"]
            self.api().delete(f"{first:032x}", first, last)
            left = {row["start"]: row["until"] for row in self.store._all("SELECT * FROM front")}
            touched = [start for start, until in before.items() if left.get(start) != until]
            self.assertGreater(said, 0)
            self.assertEqual(said, len(touched))


class TheWords(unittest.TestCase):
    """The question of the recorded computer, by what its server has answered."""

    def said(self, log=False, known=KNOWN, asked=None, **counts) -> str:
        answer = {"recordings": 2, "bytes": 2000, "removed": {"from": T0, "to": T0 + P - 1},
                  **dict.fromkeys(COUNTS, 0), **counts}
        return client_cli._what_goes([], T0, T0 + P, known, T0 + 2 * P, log=log,
                                     asked=asked or deletions.Beforehand(answer))

    def test_each_kind_is_named_by_itself(self):
        begins = "2 recordings (2.0 KB) of that time"
        read = "the words read from them"
        for counts, words in (
                ({}, f"{begins} and {read}. It cannot"),
                ({"downloads": 1}, f"{begins}, {read}, and the downloads made from them. It "),
                ({"meetings": 1}, f"{begins}, {read}, and the transcripts of the meetings in it. "
                                  "Where enough of a meeting is left, "),
                ({"notes": 1}, f"{begins}, {read}, and the records about meetings in it. It "),
                ({"statements": 1}, f"{begins}, {read}, and the statements about meetings in it. "),
                ({"meetings": 1, "statements": 2}, "the transcripts of the meetings in it, and the "
                                                   "statements about those meetings. "),
                ({"work": 1}, f"{begins}, {read}, and the hours of that time in the pieces of "
                              "work. It "),
                ({"promises": 1}, f"{read}. 1 promise leaves the list of tasks with its statement. "
                                  "It "),
                ({"replies": 3}, f"{read}. A reply to a colleague that names something of that "
                                 "time as what it rests on loses its words there. It "),
                ({"tasks": 1}, f"{read}. What was said of a task goes where it names something of "
                               "that time as what it rests on. It "),
                ({"windows": 1}, f"{read}. {LOG} It ")):
            with self.subTest(counts):
                self.assertIn(words, self.said(**counts))

    def test_what_nobody_has_counted_is_named(self):
        """By the server of an older JobOS, or by one that does not answer."""
        everything = ("the words read from them, the downloads made from them, the transcripts of "
                      "the meetings in it, the records and the statements about those meetings, "
                      "and the hours of that time in the pieces of work. ")
        rest = ("A promise leaves the list of tasks with its statement. ", LOG,
                "loses its words there. ", "What was said of a task goes ")
        for asked in (deletions.Beforehand(), deletions.Beforehand(
                {"recordings": 2, "bytes": 2000, "removed": {"from": T0, "to": T0 + P - 1}})):
            said = self.said(asked=asked)
            for words in (everything, *rest):
                self.assertIn(words, said)

    def test_a_server_without_a_recording_can_have_the_log(self):
        for windows, there in ((4, True), (0, False)):
            said = self.said(recordings=0, removed=None, windows=windows)
            self.assertIn("has no recording of that time, and takes none later.", said)
            self.assertEqual(LOG in said, there)

    def test_the_log_that_is_still_here(self):
        self.assertIn(LOG_HERE, self.said(log=True))
        said = self.said(log=True, windows=3)
        self.assertIn(LOG, said)
        self.assertNotIn(LOG_HERE, said)
        for more in ({"known": None, "asked": deletions.Beforehand()},
                     {"asked": deletions.Beforehand(refusal=" and says: no.")}):
            self.assertIn(LOG_HERE, self.said(log=True, **more))
            self.assertNotIn("log of the windows", self.said(**more))


class TheLogOfThisComputer(beforehand.Case):
    def test_what_the_server_has_not_taken_yet_is_named(self):
        there = run.windows_dir(self.dirs)
        there.mkdir(parents=True, exist_ok=True)
        file = there / front_log.file_name(beforehand.FIRST + 10)
        self.assertNotIn("log of the windows", self.asked()[1])
        file.write_text("{}\n", "utf-8")
        os.utime(file, (beforehand.FIRST + 60,) * 2)
        _, out = self.asked()
        self.assertIn(LOG_HERE, out)
        self.assertEqual(self.asked(types="y")[0], 0)
        self.assertFalse(file.exists())


if __name__ == "__main__":
    unittest.main()
