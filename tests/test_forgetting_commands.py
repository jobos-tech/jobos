"""What the commands say of the replies that lose their words with a deletion: on the server's
computer before and after it, on a recorded one, and where a note or a statement is removed by
itself."""

import json
import unittest
from unittest import mock

from jobos import ring
from jobos.client import cli as client_cli
from tests.forgetting_case import P, T0, Case, heard
from tests.statements_case import PILOT
from tests.test_care_client_command import Deletes
from tests.test_care_records_commands import CommandCase, counted

ALL = ("`jobos server drafts acme --forget all` takes the words of all replies and what was said "
       "of all tasks.")


class AtTheServer(CommandCase, Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.lost, self.kept = heard(self.meeting, 701), heard(self.meeting, 970)
        self.words = self.stretch(self.meeting["start"] + 700, self.meeting["start"] + 701)

    def said(self, *words) -> list[str]:
        """What `jobos server delete` prints of the third recording of the meeting."""
        status, out, err = self.deletes(*self.words, *words, "--yes")
        self.assertEqual((status, err), (0, ""))
        return counted(out).splitlines()

    def of_replies(self, lines: list[str]) -> list[str]:
        return [line for line in lines if "repl" in line or "What was said" in line]

    def test_the_plan_says_how_many_lose_their_words_and_which_tasks_stay(self):
        first, second = self.task(1), self.task(2)
        for task in (first, second):
            self.reply(task, self.lost)
        lines = self.said()
        self.assertEqual(self.of_replies(lines[:-1]), [
            "2 replies lose their words, because they rest on this time. Their tasks stay: "
            f"{first} and {second}."])
        self.assertTrue(lines[-1].endswith("; 2 replies lose their words."), lines[-1])

    def test_one_is_said_as_one_and_none_is_not_named(self):
        task = self.task()
        self.reply(task, self.lost)
        lines = self.said()
        self.assertEqual(self.of_replies(lines[:-1]), [
            f"1 reply loses its words, because it rests on this time. Its task stays: {task}."])
        self.assertTrue(lines[-1].endswith("; 1 reply loses its words."), lines[-1])
        self.words = self.stretch(self.meeting["start"] + 10, self.meeting["start"] + 11)
        self.assertEqual(self.of_replies(self.said()), [])

    def test_two_of_one_task_name_it_once(self):
        task = self.task()
        for _ in range(2):
            self.reply(task, self.lost)
        self.assertEqual(self.of_replies(self.said()[:-1]), [
            "2 replies lose their words, because they rest on this time. Their task stays: "
            f"{task}."])

    def test_what_was_said_of_a_task_without_a_reply_is_named_as_well(self):
        tasks = [self.task(1), self.task(2)]
        self.rests(tasks[0], 0, self.lost)
        lines = self.said()
        self.assertEqual(self.of_replies(lines[:-1]), [
            "What was said of 1 task goes, because it rests on this time. The task stays: "
            f"{tasks[0]}."])
        self.assertTrue(lines[-1].endswith("; what was said of 1 task goes."), lines[-1])
        for task in tasks:
            self.rests(task, 0, self.kept)
        self.words = self.stretch(self.meeting["start"] + 969, self.meeting["start"] + 970)
        lines = self.said()
        self.assertEqual(self.of_replies(lines[:-1]), [
            "What was said of 2 tasks goes, because it rests on this time. The tasks stay: "
            f"{tasks[0]} and {tasks[1]}."])
        self.assertTrue(lines[-1].endswith("; what was said of 2 tasks goes."), lines[-1])

    def test_it_says_how_many_name_nothing_and_stay(self):
        self.reply(self.task(1))
        self.assertEqual(self.of_replies(self.said()), [
            f"1 reply names nothing that it rests on, and stays. {ALL}"])
        self.reply(self.task(2))
        self.words = self.stretch(self.meeting["start"] + 10, self.meeting["start"] + 11)
        self.assertEqual(self.of_replies(self.said()), [
            f"2 replies name nothing that they rest on, and stay. {ALL}"])

    def test_what_was_said_of_tasks_and_names_nothing_stands_in_the_same_sentence(self):
        tasks = [self.task(number) for number in (1, 2, 3, 4)]
        for count, sentence in (
                (1, "What was said of 1 task names nothing that it rests on, and stays."),
                (2, "What was said of 2 tasks names nothing that it rests on, and stays.")):
            self.says(tasks[count - 1], "yours", to_do="Ask Ada")
            second = self.meeting["start"] + 300 * count
            self.words = self.stretch(second, second + 1)
            self.assertEqual(self.of_replies(self.said()), [f"{sentence} {ALL}"])
        self.reply(tasks[2])
        self.words = self.stretch(self.meeting["start"] + 969, self.meeting["start"] + 970)
        self.assertEqual(self.of_replies(self.said()), [
            "1 reply and what was said of 2 tasks name nothing that they rest on, and stay. "
            f"{ALL}"])

    def test_where_nothing_was_recorded_none_of_them_can_rest_on_it(self):
        self.reply(self.task())
        self.says(self.task(2), "yours", to_do="Ask Ada")
        self.words = self.stretch(T0 - 3 * P, T0 - 2 * P)
        self.assertEqual(self.of_replies(self.said()), [])

    def test_the_record_of_a_day_takes_a_reply_also_where_nothing_was_recorded(self):
        day = self.written("day", "Saturday", day="2026-03-14")["id"]
        task = self.task()
        self.reply(task, {"kind": "note", "note": day, "quote": "What was said."})
        self.words = self.stretch(T0 - 3 * P, T0 - 2 * P)
        self.assertEqual(self.of_replies(self.said()), [])
        lines = self.said("--day-notes")
        self.assertEqual(self.of_replies(lines[:-1]), [
            f"1 reply loses its words, because it rests on this time. Its task stays: {task}."])
        self.assertEqual(lines[-1], "Deleted: 1 record; 1 reply loses its words; the server had no "
                                    "recording of that time, and turns away what comes of it "
                                    "later.")
        self.assertEqual(self.listed()[0], "1 record, 1 reply; the server had no recording of that "
                                           "time")

    def listed(self) -> list[str]:
        """What `jobos server deletions` says that each of them took, the newest first."""
        status, out, _ = self.command("deletions", "acme")
        self.assertEqual(status, 0)
        return [line.strip() for line in out.splitlines()[1::2]]

    def test_the_list_of_the_deletions_counts_them_where_there_were_some(self):
        for number in (1, 2):
            self.reply(self.task(number), self.lost)
        self.reply(self.task(3), self.kept)
        self.said()
        self.words = self.stretch(self.meeting["start"] + 969, self.meeting["start"] + 970)
        self.said()
        self.assertEqual([line.split(", ")[-1] for line in self.listed()],
                         ["1 reply", "2 replies"])
        with self.store.transaction() as db:        # as one from before there was the number
            db.execute("UPDATE deletions SET replies = NULL WHERE number = 1")
        self.assertEqual([line.split(", ")[-1] for line in self.listed()],
                         ["1 reply", "1 meeting"])
        self.assertEqual([one["replies"] for one in json.loads(
            self.command("deletions", "acme", "--json")[1])], [1, None])

    def test_the_answer_has_the_numbers_of_the_tasks_and_no_word(self):
        tasks = [self.task(number) for number in (1, 2, 3)]
        self.reply(tasks[1], self.lost, text="On the 23rd.")
        self.rests(tasks[2], 0, self.lost)
        self.reply(tasks[0], text="Yes.")
        for number in (4, 5):
            self.says(self.task(number), "yours", to_do="Ask Ada for the 23rd")
        moment = int(self.meeting["start"]) + 700
        answer = self.plan(moment, moment + 1)
        self.assertEqual(answer["plan"]["replies"], {
            "each": [(tasks[1], 1)], "of": [tasks[1]], "tasks": [tasks[2]], "unnamed": 1,
            "unnamed_tasks": 2})
        self.assertNotIn("23rd", json.dumps(answer))


class RemovedByItself(CommandCase, Case):
    def test_the_removal_of_a_note_says_what_goes_with_it(self):
        notes = [self.written("fact", f"The {word}")["id"] for word in ("yards", "crew", "count")]
        tasks = [self.task(1), self.task(2)]
        self.reply(tasks[0], {"kind": "note", "note": notes[0], "quote": "x"})
        self.rests(tasks[1], 0, {"kind": "note", "note": notes[1], "quote": "x"})
        said = [self.command("note", "remove", "acme", note)[1].splitlines()[1:] for note in notes]
        self.assertEqual(said, [
            [f"1 reply loses its words, because it rests on this. Its task stays: {tasks[0]}."],
            [f"What was said of 1 task goes, because it rests on this. The task stays: "
             f"{tasks[1]}."], []])

    def test_the_removal_of_a_statement_does_too(self):
        [pilot] = self.stated(self.met(), PILOT)
        task = self.task()
        self.reply(task, {"kind": "statement", "statement": pilot["id"], "quote": "x"})
        self.prepared("Review", pilot["id"])
        status, out, _ = self.command("statement", "remove", "acme", pilot["id"])
        self.assertEqual((status, out.splitlines()[1:]), (0, [
            f"1 reply loses its words, because it rests on this. Its task stays: {task}.",
            "What was prepared for 1 meeting goes, because it quotes this: Review, 2026-12-28. It "
            "can be made again from what is left."]))

    def prepared(self, title: str, *rests_on: str) -> None:
        """What an agent drafted for a meeting, and quotes these notes and statements."""
        self.now += 1
        self.store.preparations.keep("acme", title, None, f"{title}, 2026-12-28", "Say this.",
                                     rests_on, 0)

    def test_what_was_prepared_for_a_meeting_is_named_with_the_note_that_it_quotes(self):
        first, second, third = (self.written("fact", f"The {word}")["id"]
                                for word in ("yards", "crew", "count"))
        self.reply(task := self.task(), {"kind": "note", "note": first, "quote": "x"})
        self.prepared("Stand-up", second, first)
        self.prepared("Review", first)
        self.prepared("Shelves", second)
        said = [self.command("note", "remove", "acme", note)[1].splitlines()[1:]
                for note in (third, first, second)]
        self.assertEqual(said, [
            [], [f"1 reply loses its words, because it rests on this. Its task stays: {task}.",
                 "What was prepared for 2 meetings goes, because it quotes this: Stand-up, "
                 "2026-12-28; Review, 2026-12-28. It can be made again from what is left."],
            ["What was prepared for 1 meeting goes, because it quotes this: Shelves, 2026-12-28. "
             "It can be made again from what is left."]])
        self.assertEqual(self.store.preparations.every("acme"), [])

    def test_the_help_says_it_before(self):
        for kind in ("note", "statement"):
            out = " ".join(self.command(kind, "--help")[1].split())
            with self.subTest(kind=kind):
                self.assertIn("the words of the replies that rest on it", out)
                self.assertIn("what was prepared for a meeting from it", out)


class AtARecordedComputer(Deletes):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))

    def test_it_says_how_many_lost_their_words_on_the_server(self):
        _, start = ring.parse_name(self.within[0])
        for count, said in ((2, "; 2 replies lose their words"), (1, "; 1 reply loses its words"),
                            (0, ""), (None, "")):
            self.server.counts.update(notes=0, replies=count)
            self.server.kept[self.within[0]] = start, start + 299
            with self.subTest(count=count):
                status, out, _err = self.delete("--last", "10m")
                self.assertEqual(status, 0)
                self.assertIn(f"; 1 meeting loses the words of that time{said}.\n", out)

    def test_an_older_server_says_nothing_of_them(self):
        answer = {"removed": {"from": T0, "to": T0 + P}, "recordings": 1, "bytes": 1}
        self.assertNotIn("repl", client_cli._what_went_there(answer, T0 + P))

    def test_the_question_says_that_they_go(self):
        self.delete("--last", "10m")
        self.assertIn("A reply to a colleague that names something of that time as what it rests "
                      "on loses its words there.", self.question)


if __name__ == "__main__":
    unittest.main()
