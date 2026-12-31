"""`jobos server reads`: what a person is shown of what the agents of a job have read
(`jobos.server.reads_cli`).

The command opens the records of a home of its own, beside no server. The clocks that change are the
made-up ones of `tests.clock_case`.
"""

import contextlib
import io
import json
import unittest
from unittest import mock

from jobos import cli
from jobos.server import clock, reads, reads_api, reads_cli
from tests import test_usage_server_command as usage_command
from tests.documents import flat, read
from tests.test_usage_server_command import CASE, DAY, HOUR, TODAY

TUESDAY = TODAY - 4 * DAY       # 2026-03-10, and today is Saturday the 14th
FRIDAY = TODAY - DAY

FENCE = ("This is a record and no fence: an agent that can use a terminal can read the files of "
         "JobOS itself, and that leaves no line.\n")
UTC = "Times are acme's clock, UTC.\n"

SHOWN = (
    "What agents read of acme from 2026-03-08 to 2026-03-14\n"
    "Claude Code: 3 pictures, the words on the screen once and 1 search of the screens\n"
    "Hermes: the words on the screen once, what was said in a meeting once, the times of the "
    "meetings once and notes of the job 2 times\n"
    "\n"
    "2026-03-14, Sat\n"
    "Claude Code: 3 pictures, the words on the screen once and 1 search of the screens\n"
    "Hermes: what was said in a meeting once and notes of the job 2 times\n"
    "  10:05:40  Hermes: notes of the job, 2 times\n"
    "  10:05:10  Hermes: what was said in the meeting of 2026-03-13 14:00\n"
    "  09:14:30  Claude Code: searched the words on the screen, 2026-03-08 to 2026-03-14\n"
    "  09:13:20  Claude Code: 3 pictures, 2026-03-10 10:02 to 11:40\n"
    "  09:12:05  Claude Code: the words on the screen, 2026-03-10 09:00 to 12:30\n"
    "\n"
    "2026-03-13, Fri\n"
    "Hermes: the words on the screen once and the times of the meetings once\n"
    "  18:30:07  Hermes: the words on the screen, 2026-03-13\n"
    "  18:30:02  Hermes: the times of the meetings, 2026-03-13\n"
    "\n"
    f"{FENCE}"
    "The list begins on 2026-03-13: what was read before that is not in it.\n"
    "A line goes from it after a year.\n"
    f"{UTC}")
"""What the command prints of the lines of `Lines`, which the guide shows as well."""

OF_TUESDAY = (
    "What agents read of 2026-03-10 from acme\n"
    "\n"
    "Read on 2026-03-14, Sat\n"
    "Claude Code: 3 pictures, the words on the screen once and 1 search of the screens\n"
    "  09:14:30  Claude Code: searched the words on the screen, 2026-03-08 to 2026-03-14\n"
    "  09:13:20  Claude Code: 3 pictures, 10:02 to 11:40\n"
    "  09:12:05  Claude Code: the words on the screen, 09:00 to 12:30\n"
    "\n"
    f"{FENCE}"
    "The list begins on 2026-03-13: what was read before that is not in it.\n"
    "A line goes from it after a year.\n"
    f"{UTC}")


class Command(usage_command.Command):
    """A home of its own with the records of the jobs `acme`, which goes by UTC, and `globex`."""

    def command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(reads_cli.time, "time", lambda: self.now), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "reads", *words])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def read(self, at, agent, what, first=None, last=None, job="acme"):
        """Have a line in the records of what an agent was given at a moment."""
        now, self.now = self.now, at
        with self.records() as store:
            store.reads.leave(job, agent, what, first, last, None)
            store.reads.write()
        self.now = now


class Lines(Command):
    """What two agents read on two days: the daily pass of Hermes on Friday evening, and on Saturday
    a question about Tuesday and one about a meeting."""

    def setUp(self):
        super().setUp()
        self.read(FRIDAY + 18.5 * HOUR + 2, "Hermes", "meetings", FRIDAY, TODAY)
        self.read(FRIDAY + 18.5 * HOUR + 7, "Hermes", "words", FRIDAY, TODAY)
        nine = TODAY + 9 * HOUR
        self.read(nine + 725, "Claude Code", "words", TUESDAY + 9 * HOUR, TUESDAY + 12.5 * HOUR)
        for second, moment in ((760, 10 * HOUR + 120), (782, 11 * HOUR + 2400),
                               (800, 10 * HOUR + 1500)):
            self.read(nine + second, "Claude Code", "picture", TUESDAY + moment, TUESDAY + moment)
        self.read(nine + 870, "Claude Code", "search", TUESDAY - 2 * DAY)
        self.read(TODAY + 10 * HOUR + 310, "Hermes", "said", FRIDAY + 14 * HOUR,
                  FRIDAY + 15 * HOUR)
        for second in (330, 340):
            self.read(TODAY + 10 * HOUR + second, "Hermes", "notes")
        self.read(TODAY + 10 * HOUR, "Hermes", "notes", job="globex")


class WhatItPrints(Lines):
    def test_it_prints_the_days_with_their_sums_and_their_lines(self):
        self.assertEqual(self.printed("acme"), SHOWN)

    def test_the_guide_shows_these_lines_as_the_command_prints_them(self):
        """A sentence that is longer than the page is broken there, and a line that goes on begins
        with a small letter and has no columns."""
        begins = "What agents read of acme"
        block = read("docs/agents.md").split(f"```\n{begins}", 1)[1].split("```", 1)[0]
        lines = []
        for shown in f"{begins}{block}".split("\n"):
            if shown[:1].islower():
                lines[-1] += f" {shown}"
            else:
                lines.append(shown)
        self.assertEqual("\n".join(lines), SHOWN)

    def test_the_guide_has_the_names_and_the_numbers_of_the_code(self):
        guide = flat("docs/agents.md")
        for told in (f"An agent that gives none is `{reads_api.NAMELESS}`.",
                     f"asks the server with the owner token is `{reads_api.UNNAMED}`.",
                     f"what was read in 1 to {reads.KEEP_DAYS} days up to today",
                     f"and up to {reads.WAITING:,} lines wait until they can"):
            with self.subTest(told):
                self.assertIn(told, guide)

    def test_the_guide_says_of_each_kind_of_line_what_it_stands_for(self):
        told = flat("docs/agents.md").split("Each line has the time at which JobOS gave", 1)[1]
        told = told.split("No line holds a word", 1)[0].replace("**", "").lower()
        for what, kind in reads.WHAT.items():
            name = kind.said if kind.form is None else kind.once.removesuffix(" once")
            with self.subTest(what):
                self.assertIn("a search" if what in reads.SEARCHES else name.removeprefix("1 "),
                              told)

    def test_what_was_read_of_a_day_is_told_whenever_it_was_read(self):
        self.assertEqual(self.printed("acme", "--of", "2026-03-10"), OF_TUESDAY)
        self.now = TODAY + 300 * DAY
        self.assertEqual(self.printed("acme", "--of", "2026-03-10"), OF_TUESDAY)
        self.now = TODAY + 366 * DAY + HOUR
        self.assertIn("The list has nothing that an agent read of 2026-03-10 from acme.\n",
                      self.printed("acme", "--of", "2026-03-10"))

    def test_one_day_and_other_periods(self):
        _, saturday, friday, last = SHOWN.split("\n\n")
        self.assertEqual(self.printed("acme", "--day", "2026-03-13"), "\n\n".join((
            "What agents read of acme on 2026-03-13", friday, last)))
        self.assertEqual(self.printed("acme", "--days", "1"), "\n\n".join((
            "What agents read of acme on 2026-03-14", saturday, last)))
        self.assertEqual(self.printed("acme", "--days", "2"),
                         SHOWN.replace("from 2026-03-08", "from 2026-03-13"))

    def test_a_period_without_a_line_says_so_and_where_the_list_begins(self):
        self.assertEqual(self.printed("acme", "--day", "2026-03-12"), (
            f"The list has nothing that an agent read of acme on 2026-03-12.\n\n{FENCE}"
            "The list begins on 2026-03-13: what was read before that is not in it.\n"
            f"A line goes from it after a year.\n{UTC}"))

    def test_the_answer_as_it_is_for_programs(self):
        with self.records() as store:
            wanted = store.reads.asked("acme", [TODAY - DAY, TODAY, TODAY + DAY])
            of = store.reads.asked("acme", [TODAY - DAY, TODAY, TODAY + DAY],
                                   (TUESDAY, TUESDAY + DAY))
        self.assertEqual(json.loads(self.printed("acme", "--days", "2", "--json")), wanted)
        answer = json.loads(self.printed("acme", "--of", "2026-03-10", "--json"))
        self.assertEqual((answer["agents"], [day["lines"] for day in answer["days"]]),
                         (of["agents"], [day["lines"] for day in of["days"]]))

    def test_a_day_with_more_lines_than_are_given_says_how_many_are_left_out(self):
        with mock.patch.object(reads, "MOST", 2):
            lines = self.printed("acme").split("\n")
        self.assertEqual([line for line in lines if "left out" in line],
                         ["  and before them 3 more, which are left out here",
                          "  and before them 2 more, which are left out here"])

    def test_the_list_is_cleared(self):
        self.assertEqual(self.printed("acme", "--clear"),
                         "Cleared the list of what the agents of acme have read, lines in it: "
                         "10.\n")
        self.assertEqual(json.loads(self.printed("acme", "--clear", "--json")), {"cleared": 0})
        self.assertIn("The list is empty: nothing was read since JobOS began to keep it, or it was "
                      "cleared.\n", self.printed("acme"))
        with self.records() as store:
            self.assertEqual([(line["way"], line["what"], line["name"])
                              for line in store.changes.listed("acme")],
                             [("command", "reads_cleared", "10")])
        self.assertIn("Hermes: notes of the job", self.printed("globex"))


class WhoRead(Command):
    def test_a_program_that_gives_no_name_is_explained(self):
        self.read(TODAY, "Hermes", "notes")
        self.assertNotIn("script of yours", self.printed("acme"))
        self.read(TODAY + 60, reads_api.UNNAMED, "notes")
        self.assertIn(
            f"\n{FENCE}After an update of JobOS, Hermes stands here by its own name from its next "
            "start on; until then its readings are among those of a program that gives no name. A "
            "script of yours gives no name either.\n", self.printed("acme"))

    def test_no_name_drives_the_terminal(self):
        self.read(TODAY, "\x1b[31mred\nHermes: notes", "melodies\x1b[2J")
        out = self.printed("acme")
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\nHermes", out)

    def test_a_question_that_cannot_be_answered_is_refused(self):
        for words, said in (
                (("nowhere",), "there is no job called nowhere. Your jobs are acme "
                               '("Acme Ltd") and globex.'),
                (("acme", "--days", "0"), "--days is a whole number from 1 to 366"),
                (("acme", "--days", "367"), "--days is a whole number from 1 to 366"),
                (("acme", "--day", "yesterday"), "not a day: yesterday (try 2026-03-13)"),
                (("acme", "--of", "2026-3-1"), "not a day: 2026-3-1 (try 2026-03-13)"),
                (("acme", "--day", "2026-03-15"), "2026-03-15 is still to come"),
                (("acme", "--of", "2026-03-15"), "2026-03-15 is still to come")):
            with self.subTest(words=words):
                self.assertEqual(self.command(*words), (1, "", f"jobos: {said}\n"))
        self.assertEqual(self.command("acme", "--day", "2026-03-12", "--clear")[0], 2)
        for words in (("--days", "366"), ("--day", "2026-03-14"), ("--of", "2026-03-14")):
            self.printed("acme", *words)

    def test_the_days_are_those_of_the_jobs_clock(self):
        """One that the clock passes over has no hour in which something was read."""
        case = CASE["forward by a day at midnight"]
        self.now = case.ends + DAY + 600
        self.read(case.begins - 5, "Hermes", "notes")
        self.read(case.ends, "Codex", "notes")
        with self.clock_of(case):
            self.assertEqual(self.command("acme", "--day", case.day), (
                1, "", f"jobos: {case.day} has no hour: the clock is put forward over that day\n"))
            lines = self.printed("acme", "--days", "4").split("\n")
            self.assertEqual(lines[0], "What agents read of acme from 2026-07-09 to 2026-07-12")
            self.assertEqual([line for line in lines if line.startswith("2026-")],
                             ["2026-07-11, Sat", "2026-07-09, Thu"])
            self.assertIn("  23:59:55  Hermes: notes of the job", lines)
            self.assertIn("  00:00:00  Codex: notes of the job", lines)


class Times(unittest.TestCase):
    """The time of a line in its sentence, for who reads the line on Saturday the 14th."""

    def told(self, form, first, last, by=None, day=TODAY):
        by = by or clock.Clock("acme", "UTC", True, lambda moment: 0)
        return reads_cli._time({"form": form, "first": first, "last": last}, by, by.date(day))

    def test_a_moment_has_its_day_where_that_is_another_one(self):
        self.assertEqual(self.told("moment", TODAY + 617 * 60 + 59, None), "10:17")
        self.assertEqual(self.told("start", FRIDAY + 14 * HOUR, TODAY), "2026-03-13 14:00")
        self.assertEqual(self.told("moment", TODAY - 1, None), "2026-03-13 23:59")

    def test_a_stretch_says_each_day_once(self):
        for first, last, said in (
                (TODAY, TODAY + HOUR, "00:00 to 01:00"),
                (FRIDAY + 9 * HOUR, FRIDAY + 10 * HOUR, "2026-03-13 09:00 to 10:00"),
                (FRIDAY + 23 * HOUR, TODAY, "2026-03-13 23:00 to 24:00"),
                (FRIDAY + 23 * HOUR, TODAY + 60, "2026-03-13 23:00 to 2026-03-14 00:01"),
                (TODAY + 9 * HOUR, TODAY + 9 * HOUR + 50, "09:00"),
                (FRIDAY + 9 * HOUR, FRIDAY + 9 * HOUR + 50, "2026-03-13 09:00"),
                (TODAY + 9 * HOUR, TODAY + 33 * HOUR, "09:00 to 2026-03-15 09:00")):
            with self.subTest(said=said):
                self.assertEqual(self.told("span", first, last), said)

    def test_whole_days_are_told_as_days(self):
        for form in ("span", "days"):
            for first, last, said in ((TODAY, TODAY + DAY, "2026-03-14"),
                                      (FRIDAY, TODAY + DAY, "2026-03-13 to 2026-03-14"),
                                      (None, TODAY, "every day up to 2026-03-13")):
                with self.subTest(form=form, said=said):
                    self.assertEqual(self.told(form, first, last), said)
        self.assertEqual(self.told("days", FRIDAY + HOUR, TODAY + HOUR), "2026-03-13 to 2026-03-14")
        self.assertEqual(self.told("days", TODAY + HOUR, TODAY + 2 * HOUR), "2026-03-14")

    def test_what_has_no_time_is_told_without_one(self):
        self.assertEqual(self.told(None, None, None), "")

    def test_a_time_that_comes_twice_has_its_offset(self):
        case = next(case for case in CASE.values() if any(hour.twice for hour in case.hours))
        hour = next(hour for hour in case.hours if hour.twice)
        by = clock.Clock("acme", "Nowhere/Town", True, case.offset)
        self.assertRegex(self.told("moment", hour.start, None, by, hour.start),
                         r"^[0-9]{2}:[0-9]{2} [+-][0-9]{2}:[0-9]{2}$")


if __name__ == "__main__":
    unittest.main()
