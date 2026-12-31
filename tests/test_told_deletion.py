"""What the questions before a deletion name, of `jobos server delete` and of `jobos client delete`:
everything that goes, and nothing of which there is none. What is said after it names the same."""

import os
import re
import unittest
from unittest import mock

from jobos import ring
from jobos.client import cli as client_cli
from jobos.client import deletions, describe, front_log, pairing, run
from jobos.server import deletion, meetings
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
COUNTS = ("so_far", "meetings", "notes", "statements", "downloads", "work", "replies", "windows",
          "promises", "tasks", "with_words")
READ = "the words read from them"
HEARD = "the words heard in them of a meeting that may still be going on"


class Told(Promises, Replies, Log):
    """The time of a meeting, a promise that was made in it, and a log of its windows."""

    def meets(self) -> None:
        self.meeting = self.met()
        self.first, self.last = self.meeting["start"], self.meeting["end"]

    def log_of_it(self) -> None:
        since = int(self.first - self.began)
        self.noted((since, NOTES), (since + 90, SHEET), end=since + 5 * P)

    def was_read(self, name: str, *shows: str) -> None:
        """Have a picture of this recording read, on which these lines stood."""
        self.assertTrue(self.store.screen_text.write(
            self.store.segment(self.client.id, name), "example 1.0", size=[1920, 1080],
            chosen=[[0, 0, 300_000, 1]],
            read=[[0, [{"text": text, "left": 1, "top": 40 * row, "width": 90, "height": 20}
                       for row, text in enumerate(shows)]]]))

    def goes_on(self, client=None) -> list[dict]:
        """A call that may still be going on: the next recording would belong to it. The last two
        of its recordings are what is deleted. All of them, of which nothing was heard yet."""
        start = T0 + 40 * P
        self.day(client or self.client, start, "qqqLLLL")
        self.now = start + 7 * P + 5
        [identifier] = self.watch.once()["added"]
        meeting = self.store.meeting("acme", identifier)
        self.assertTrue(meeting["open"])
        self.first, self.last = start + 5 * P, start + 7 * P
        return self.recordings(meeting)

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

    def after(self, *words) -> str:
        """What the command says once it has deleted."""
        status, out, err = self.deletes(*self.stretch(self.first, self.last), *words, "--yes")
        self.assertEqual((status, err), (0, ""))
        return out.rpartition("It cannot be undone.\n")[2]

    def test_afterward_it_names_the_promises_and_the_log_as_well(self):
        self.log_of_it()
        first, second = self.promise(), self.promise(PLAN)
        said = self.after()
        self.assertRegex(said, r"\ADeleted: \d+ recordings \(.* MB\), from [^;]*; the log of the "
                               r"windows of that time is deleted; 1 meeting loses ")
        self.assertIn("; 2 statements are deleted; 2 promises leave the list of tasks with their "
                      f"statements: {first} and {second}.\n", said)

    def test_the_words_of_a_meeting_that_may_still_be_going_on_are_named_too(self):
        """Its words so far go with the recordings that they were heard in."""
        *_, before, one, other = self.goes_on()
        words = ("\nThe words that were heard in these recordings of a meeting that may still be "
                 "going on are deleted.\n")
        self.hear(before, [(1, 2, "me", "Good morning.")])
        self.hear(one, [])
        self.assertNotIn("still be going on", self.shown(), "none was heard in what goes")
        self.hear(other, [(1, 2, "me", "See you on Monday.")])
        self.assertIn(words, self.shown())
        self.assertIn(words, self.shown("--keep-notes"))
        self.assertIn("; a meeting that may still be going on loses the words of that time.\n",
                      self.after())
        self.assertNotIn("still be going on", self.after(), "once they are gone")

    def test_those_of_two_computers_are_counted(self):
        for client in (self.client, self.paired("desktop")):
            self.hear(self.goes_on(client)[-1], [(1, 2, "me", "See you on Monday.")])
        self.assertIn(" of 2 meetings that may still be going on are deleted.\n", self.shown())
        self.assertIn("; 2 meetings that may still be going on lose the words of that time.\n",
                      self.after())

    def test_once_it_is_over_it_is_a_meeting_as_any_other(self):
        for file in self.goes_on():
            self.hear(file, [(1, 2, "me", "See you on Monday.")])
        self.now += 3600
        self.watch.once()
        said = self.shown()
        self.assertIn("\nThe transcripts of these meetings are deleted:\n", said)
        self.assertNotIn("still be going on", said)

    def test_of_an_application_it_is_named_once_for_all_its_times(self):
        """Of which the server is asked for each, and names the same meeting for each."""
        *_, one, _, _, other = self.goes_on()
        self.hear(one, [(1, 2, "me", "Good morning.")])
        self.hear(other, [(1, 2, "me", "See you on Monday.")])
        first, second = (file["start"] - T0 + 20 for file in (one, other))
        self.noted((first, NOTES), (first + 10, SHEET), (second, NOTES), (second + 10, SHEET),
                   end=second + 60)
        words = ("The words that were heard in these recordings of a meeting that may still be "
                 "going on are deleted.")
        status, out, _ = self.deletes("--app", NOTES[1], keyboard=Keyboard("n"))
        self.assertEqual((status, out.count(words)), (1, 1), out)

    def test_afterward_it_names_nothing_of_which_there_was_none(self):
        said = self.after()
        self.assertNotIn("the list of tasks", said)
        self.assertNotIn("log of the windows", said)

    def test_afterward_it_names_the_log_of_a_time_without_a_recording(self):
        self.first = int(self.first) + 40 * P
        self.last = self.first + P
        nothing = "the server had no recording of that time, and turns away what comes of it later."
        self.noted((self.first - self.began, NOTES), end=self.first - self.began + 60)
        self.assertEqual(self.after(),
                         f"Deleted: the log of the windows of that time; {nothing}\n")
        self.assertEqual(self.after(), f"Deleted: {nothing}\n", "once it is gone")

    def test_afterward_the_log_of_an_application_is_named_once(self):
        self.log_of_it()
        line = self.promise()
        status, out, _ = self.deletes("--app", SHEET[1], "--yes")
        self.assertEqual(status, 0)
        said = out.rpartition("It cannot be undone.\n")[2]
        self.assertEqual(said.count("; the log of the windows of that time is deleted; "), 1, said)
        self.assertIn(f"; 1 promise leaves the list of tasks with its statement: {line}.\n", said)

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
                    if key not in ("windows", "promises", "with_words")}

        with mock.patch.object(deletion._Plan, "shown", older):
            out = self.shown()
            said = self.after()
        self.assertIn("These statements from the meetings are deleted:", out)
        self.assertNotIn("the list of tasks", out + said)
        self.assertNotIn("log of the windows", said)
        self.assertIn(f" and {READ}.\n", out, "what it does not count can be there")


class TheWordsOfTheScreen(CommandCase, Told):
    """They are named where some were read, by `jobos server delete` before it and afterward."""

    def said(self, *words) -> tuple[str, str]:
        """What stands behind the number of the recordings, before the deletion and afterward."""
        status, out, err = self.deletes(*words, "--yes")
        self.assertEqual((status, err), (0, ""))
        [before] = re.findall(r"(?m)^(?:This deletes|Whole recordings) .* recordings? \(0\.0 MB\)"
                              r"(.*)\.$", out)
        [after] = re.findall(r"(?m)^Deleted: \d+ recordings? \(0\.0 MB\)(.*), (?:in|from) ", out)
        return before, after

    def pictures(self, *periods: int) -> list[str]:
        return [self.deliver(self.client, T0 + number * P, T0 + (number + 1) * P - 1)
                for number in periods]

    def test_where_no_picture_was_read_there_are_none(self):
        self.pictures(0, 1)
        self.assertEqual(self.said(*self.stretch(T0, T0 + 2 * P)), ("", ""))

    def test_where_only_the_sound_was_recorded_there_are_none(self):
        self.deliver(self.client, T0, T0 + P - 1, ring.AUDIO)
        self.assertEqual(self.said(*self.stretch(T0, T0 + P)), ("", ""))

    def test_on_a_screen_without_a_word_none_were_read(self):
        [name] = self.pictures(0)
        self.was_read(name)
        self.assertEqual(self.said(*self.stretch(T0, T0 + P)), ("", ""))

    def test_they_go_with_the_recordings_of_which_some_were_read(self):
        """Also where that is one of them alone, and of one recording."""
        first, _, third = self.pictures(0, 1, 2)
        for name in (first, third):
            self.was_read(name, "Pallets", "to count")
        self.assertEqual(self.said(*self.stretch(T0, T0 + 2 * P)), (f" and {READ}",) * 2)
        self.assertEqual(self.said(*self.stretch(T0 + 2 * P, T0 + 3 * P)),
                         (" and the words read from it",) * 2)
        self.assertEqual(self.store._one("SELECT COUNT(*) AS n FROM screen_text")["n"], 0)

    def test_the_words_of_a_recording_that_stays_are_not_named(self):
        _, other = self.pictures(0, 1)
        self.was_read(other, "Pallets")
        self.assertEqual(self.said(*self.stretch(T0, T0 + P)), ("", ""))

    def test_the_same_of_an_application(self):
        """In each of its stretches some can have been read, or none."""
        names = self.pictures(*range(12))
        for first in (0, 6 * P):
            self.noted((first, SHEET), (first + 400, NOTES), (first + 500, SHEET),
                       (first + 1000, NOTES), (first + 1010, SHEET), end=first + 6 * P)
        self.was_read(names[0], "Pallets")
        self.was_read(names[9], "Pallets")
        words = ("--app", NOTES[1])
        self.assertEqual(self.said(*words, *self.stretch(T0, T0 + 6 * P)), ("", ""))
        self.assertEqual(self.said(*words, *self.stretch(T0 + 6 * P, T0 + 12 * P)),
                         (f" and {READ}",) * 2)

    def test_of_an_application_an_older_server_does_not_count_them(self):
        self.pictures(*range(6))
        self.noted((0, SHEET), (400, NOTES), (500, SHEET), end=6 * P)
        shown = deletion._Plan.shown
        with mock.patch.object(deletion._Plan, "shown", lambda plan: {
                key: found for key, found in shown(plan).items() if key != "with_words"}):
            self.assertEqual(self.said("--app", NOTES[1]), (" and the words read from it",) * 2)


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
        return {key: answer[key] for key in COUNTS[-4:]}

    def test_of_recordings_alone_nothing_else_is_named(self):
        _, out = self.asked()
        self.assertIn("and on its server (Acme Ltd) 4 recordings (400 bytes) of that time. It "
                      "cannot be undone. Go on? [y/N] ", out)

    def test_the_words_of_the_screen_are_named_where_some_were_read(self):
        self.first, self.last = beforehand.FIRST, beforehand.LAST
        rows = [row["name"] for row in self.store.segments("acme", int(self.first), int(self.last))
                if row["track"] == ring.VIDEO]
        self.was_read(rows[0])
        self.assertEqual(self.would()["with_words"], 0, "no word stood there")
        self.was_read(rows[1], "Pallets")
        self.assertEqual(self.would()["with_words"], 1)
        self.assertIn(f" 4 recordings (400 bytes) of that time and {READ}. It cannot be undone. ",
                      self.question())

    def test_the_words_so_far_of_a_meeting_are_named_where_some_were_heard(self):
        """Whoever deletes the last minutes during a call, or right after it, has no transcript of
        it yet, and its words so far go all the same."""
        *_, before, one, other = self.goes_on()
        self.hear(before, [(1, 2, "me", "Good morning.")])
        self.hear(one, [])
        self.assertEqual(self.would_lose(), 0)
        self.assertIn(" 2 recordings (200 bytes) of that time. It cannot be undone. ",
                      self.question())
        self.hear(other, [(1, 2, "me", "See you on Monday.")])
        self.assertEqual(self.would_lose(), 1)
        self.assertIn(f" 2 recordings (200 bytes) of that time and {HEARD}. It cannot be undone. ",
                      self.question())
        self.assertRegex(self.after()[1], r"\ADeleted on the server: 2 recordings from [^;]*; "
                                          "a meeting that may still be going on loses the words "
                                          r"of that time\.\Z")
        self.assertEqual(self.would_lose(), 0)

    def would_lose(self) -> int:
        """How many meetings the server says lose words that are there so far."""
        return self.api().would_delete(int(self.first), int(self.last))["so_far"]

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
        self.assertIn(" of that time, the transcripts of the meetings in it, the record of the "
                      f"meeting of {self.when_it_was()}, and the statements about those meetings. "
                      "Where enough of a meeting is left, it has a new transcript with the words "
                      "of the recordings that are left. 2 promises leave the list of tasks with "
                      "their statements. A reply to a colleague that names something of that time "
                      "as what it rests on loses its words there. What was said of a task goes "
                      "where it names something of that time as what it rests on. "
                      f"{LOG} ", said)
        self.assertEqual(self.would(), {"windows": self.noted_of_it(), "promises": 2, "tasks": 1,
                                        "with_words": 0})
        self.assertEqual(sorted(self.open()), [*lines, task, other])
        self.api().delete("0" * 32, int(self.first), int(self.last))
        self.assertEqual((self.noted_of_it(), sorted(self.open())), (0, [task, other]))

    def when_it_was(self) -> str:
        """When the meeting was, as the command at the computer says it."""
        told = meetings.told(self.store, self.meeting)
        return " to ".join(at(moment, "%Y-%m-%d %H:%M") for moment in (
            told["began"], meetings.until(told["began"], told["ended"])))

    def after(self) -> list[str]:
        """What is said of the deletion at `y`: what went here, and what went on the server. The
        line before these names the time that was asked for, where anything went."""
        status, out = self.asked(first=int(self.first), last=int(self.last), types="y")
        self.assertEqual((status, self.error), (0, ""))
        said = out.partition("Go on? [y/N] ")[2].splitlines()
        return said[said[0].startswith("Deleted: everything from "):][:2]

    def test_afterward_everything_that_was_named_is_named_again(self):
        self.meets()
        self.log_of_it()
        self.promise(), self.promise(PLAN)
        self.written("meeting", "The plan", meeting=self.meeting["id"],
                     input=self.meeting["sound"])
        rests = {"kind": "statement", "statement": self.noted["id"], "quote": "x"}
        self.reply(self.task(1), rests)
        self.rests(self.task(2), 0, rests)
        met = self.when_it_was()
        here, there = self.after()
        self.assertEqual(here, "Nothing of that time was on this computer.")
        self.assertRegex(there, r"\ADeleted on the server: \d+ recordings and the log of the "
                                r"windows, from \S.* to [^;]*; 1 meeting loses the words of that "
                                rf"time; the record of the meeting of {met} is deleted; "
                                r"2 statements from meetings are deleted; "
                                r"2 promises leave the list of tasks; "
                                r"1 reply loses its words; what was said of 1 task goes\.\Z")

    def test_a_server_that_had_the_log_alone_is_not_said_to_have_had_nothing(self):
        self.first, self.last = T0 + 13 * P, T0 + 14 * P
        self.noted((13 * P, NOTES), end=14 * P)
        self.assertEqual(self.after()[1],
                         "Deleted on the server: the log of the windows of that time.")
        self.assertEqual(self.after()[1], "The server has nothing of that time.")

    def test_a_server_that_was_asked_before_is_not_said_to_have_had_nothing(self):
        """The recorder can have asked for the same deletion while the command was at work. Only its
        answer counted the log, so this one says what holds whoever has asked first."""
        self.first, self.last = T0 + 13 * P, T0 + 14 * P
        self.noted((13 * P, NOTES), end=14 * P)
        clears = deletions.delete

        def beside(dirs, entry):
            done = clears(dirs, entry)
            self.assertEqual(self.api().delete(entry.id, entry.first, entry.last)["windows"], 1)
            return done
        with mock.patch.object(deletions, "delete", beside):
            self.assertEqual(self.after()[1], "The server has nothing of that time.")
        self.assertEqual(len(self.store.deletions("acme")), 1, "both have asked for the same one")

    def test_the_server_counts_what_there_was_for_the_first_answer_alone(self):
        """Once they are gone nobody can count them any more."""
        self.meets()
        self.log_of_it()
        self.promise()
        would, sent = self.would(), ("0" * 32, int(self.first), int(self.last))
        first, again = self.api().delete(*sent), self.api().delete(*sent)
        self.assertEqual(would, {"windows": first["windows"], "promises": 1, "tasks": 0,
                                 "with_words": 0})
        self.assertEqual({*first} - {*again}, {"windows", "promises"})
        # One that comes at the same moment finds the entry of the other only as it begins.
        real, looks = deletion.Deletions._asked_before, []

        def late(service, *asked):
            looks.append(asked)
            return real(service, *asked) if len(looks) > 1 else None
        with mock.patch.object(deletion.Deletions, "_asked_before", late):
            self.assertEqual((self.api().delete(*sent), len(looks)), (again, 2))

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
        for counts, words in (
                ({}, f"{begins}. It cannot"),
                ({"with_words": 1}, f"{begins} and {READ}. It "),
                ({"so_far": 1}, f"{begins} and {HEARD}. It "),
                ({"with_words": 1, "so_far": 1}, f"{begins}, {READ}, and {HEARD}. It "),
                ({"downloads": 1}, f"{begins} and the downloads made from them. It "),
                ({"with_words": 2, "downloads": 1}, f"{begins}, {READ}, and the downloads made "
                                                    "from them. It "),
                ({"meetings": 1}, f"{begins} and the transcripts of the meetings in it. "
                                  "Where enough of a meeting is left, "),
                ({"notes": 1}, f"{begins} and the records about meetings in it. It "),
                ({"statements": 1}, f"{begins} and the statements about meetings in it. "),
                ({"meetings": 1, "statements": 2}, f"{begins}, the transcripts of the meetings in "
                                                   "it, and the statements about those meetings. "),
                ({"work": 1}, f"{begins} and the hours of that time in the pieces of work. It "),
                ({"promises": 1}, f"{begins}. 1 promise leaves the list of tasks with its "
                                  "statement. It "),
                ({"replies": 3}, f"{begins}. A reply to a colleague that names something of that "
                                 "time as what it rests on loses its words there. It "),
                ({"tasks": 1}, f"{begins}. What was said of a task goes where it names something "
                               "of that time as what it rests on. It "),
                ({"windows": 1}, f"{begins}. {LOG} It ")):
            with self.subTest(counts):
                self.assertIn(words, self.said(**counts))

    def test_each_kind_that_went_is_named_by_itself(self):
        begins, when = "Deleted on the server: 2 recordings", "from {} to {}".format(
            *(describe.moment(second, T0 + 2 * P) for second in (T0, T0 + P - 1)))
        log = "the log of the windows"
        for counts, words in (
                ({}, f"{begins} {when}."),
                ({"with_words": 1}, f"{begins} and {READ}, {when}."),
                ({"windows": 4}, f"{begins} and {log}, {when}."),
                ({"so_far": 1}, f"{begins} {when}; a meeting that may still be going on loses the "
                                "words of that time."),
                ({"with_words": 2, "windows": 1}, f"{begins}, {READ} and {log}, {when}."),
                ({"promises": 1}, f"{begins} {when}; 1 promise leaves the list of tasks."),
                ({"promises": 3}, f"{begins} {when}; 3 promises leave the list of tasks."),
                ({"tasks": 1}, f"{begins} {when}; what was said of 1 task goes."),
                ({"tasks": 2}, f"{begins} {when}; what was said of 2 tasks goes."),
                ({"recordings": 1, "with_words": 1}, "Deleted on the server: 1 recording and the "
                                                     f"words read from it, {when}."),
                ({"removed": None, "recordings": 0, "windows": 2},
                 f"Deleted on the server: {log} of that time."),
                ({"removed": None, "recordings": 0}, "The server has nothing of that time.")):
            with self.subTest(counts):
                answer = {"recordings": 2, "bytes": 2000, "unfinished": 0,
                          "removed": {"from": T0, "to": T0 + P - 1}, **dict.fromkeys(COUNTS, 0)}
                self.assertEqual(client_cli._what_went_there({**answer, **counts}, T0 + 2 * P),
                                 words)

    def test_what_an_older_server_does_not_count_is_not_said_to_have_gone(self):
        said = client_cli._what_went_there(
            {"recordings": 2, "bytes": 2000, "meetings": 0, "notes": 0, "unfinished": 0,
             "removed": {"from": T0, "to": T0 + P - 1}}, T0 + 2 * P)
        self.assertRegex(said, r"\ADeleted on the server: 2 recordings from [^;,]+\.\Z")

    def test_what_nobody_has_counted_is_named(self):
        """By the server of an older JobOS, or by one that does not answer."""
        everything = (f"the words read from them, {HEARD}, the downloads made from them, the "
                      "transcripts of the meetings in it, the records and the statements about "
                      "those meetings, and the hours of that time in the pieces of work. ")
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
        status, out = self.asked(types="y")
        self.assertEqual(status, 0)
        self.assertFalse(file.exists())
        self.assertIn("\nDeleted here: the log of the windows of that time.\n", out)
        self.assertNotIn("Nothing of that time", out)

    def test_it_stands_beside_the_recordings_that_went_here(self):
        there, root = run.windows_dir(self.dirs), pairing.ring_dir(self.dirs)
        for directory in (there, root):
            directory.mkdir(parents=True, exist_ok=True)
        name = ring.segment_name(ring.VIDEO, beforehand.FIRST)
        for file in (there / front_log.file_name(beforehand.FIRST + 10), root / name):
            file.write_text("{}\n", "utf-8")
            os.utime(file, (beforehand.FIRST + 60,) * 2)
        _, out = self.asked(types="y")
        self.assertRegex(out, r"\nDeleted here: 1 recording and the log of the windows, from \S.* "
                              r"to [^;]*\.\n")


if __name__ == "__main__":
    unittest.main()
