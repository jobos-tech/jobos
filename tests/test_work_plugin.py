"""`jobos_work` (`jobos.hermes_plugin.work`): what an agent is told of a day, of several days and of
one piece of work, beside the server that has the invented Tuesday."""

import json
import re
import types
import unittest
from unittest import mock

from jobos import mcp, paths, ring
from jobos.hermes_plugin import evening, tools, work
from jobos.server import digest, text_engines, work_cut
from jobos.server import work as server_work
from tests import work_plugin_case
from tests.test_work_cli import CommandCase
from tests.text_search_case import ENGINE
from tests.work_case import CUT, DAY, DESK, MEETING, NOW, at
from tests.work_plugin_case import CLOCK, OTHER, PASS

SAID = {"today": "2026-03-10", "clock": CLOCK, "job": "acme"}
"""What every answer has."""

DESIGNED = (
    "Give each stretch that you can tell to a piece of work, all of them in one call of "
    "jobos_name_work. Look first whether it goes on with one of `pieces`: the same purpose is the "
    "same piece, also in another program and with other words, and what the person corrected there "
    "shows what belongs to it and what does not. Begin a new piece only where none fits. Its title "
    "is two to eight words for what was worked on and not for the program, such as `Booking rules "
    "for returns`: no person's name, no time, no period at the end, in the language of the titles "
    "that are there. Put short things of one kind into one piece, such as mail and small requests. "
    "The sentence says what was done of it on this day and where it stood at the end, from what "
    "stood on the screens and nothing else, without a time or a length. Leave out what was "
    "private, what has neither words nor the title of a window, and what these do not explain: it "
    "stays without a name, and that is right.")

BARE = """\
Tuesday 2026-03-10, acme: 6 h 19 min without a name.

Nobody has named this day yet.
Not counted: 13:54 to 14:10, nothing changed on the screen
Not recorded: 09:48 to 09:56, 11:40 to 12:25"""
"""The list of the day while nothing of it has a name. Its stretches stand beside it."""


class Case(work_plugin_case.Case, CommandCase):
    """The tool beside the command, both over the same records."""

    def stretches(self, answer: dict) -> list[str]:
        """The first lines of the stretches that are to be named."""
        return [line for line in answer["without_a_name"].splitlines() if line[0] != " "]


class ADay(Case):
    def test_nothing_of_it_has_a_name(self):
        answer = self.work()
        self.assertEqual({key: value for key, value in answer.items() if key != "without_a_name"},
                         {**SAID, "day": "2026-03-10", "list": BARE, "how": DESIGNED, "open": [],
                          "pieces": "None yet: every piece of this job is a new one.",
                          "note": None})
        self.assertEqual(self.stretches(answer), [
            "09:02 to 10:09  59 min, without 09:48 to 09:56, not recorded",
            "10:09 to 10:25  16 min",
            "10:25 to 11:00  35 min  a meeting: Weekly planning", "11:00 to 11:40  40 min",
            "12:25 to 13:20  55 min", "13:20 to 13:45  25 min", "13:45 to 13:54  9 min",
            "14:10 to 15:05  55 min", "15:05 to 15:48  43 min", "15:48 to 16:12  24 min",
            "16:12 to 16:30  18 min"])
        self.assertEqual(self.asked(), [("GET", "work", {"day": "2026-03-10", "words": "11000"})])

    def test_below_each_stretch_stands_what_was_on_its_screens(self):
        given = self.store.work.day("acme", DAY, self.by, self.settings, NOW, words=11_000)
        told = self.work()["without_a_name"].split("\n")
        for one in given["unnamed"]:
            begins = next(place for place, line in enumerate(told)
                          if line.startswith(self.by.written(one["from"], "%H:%M")))
            self.assertTrue(one["rows"])
            self.assertEqual(told[begins + 1:begins + 1 + len(one["rows"])], one["rows"])

    def test_all_but_the_private_mail_has_a_name(self):
        self.with_names()
        answer = self.work()
        self.assertEqual(self.stretches(answer), ["13:45 to 13:54  9 min"])
        self.assertTrue(answer["list"].startswith(
            "Tuesday 2026-03-10, acme: 6 h 10 min of work in 5 pieces.\n\n"
            "  14  Booking rules for returns         2 h 50 min   goes on from Monday 2026-03-09\n"
            "      09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05\n"
            "      Wrote the exception for damaged goods into the rules and sent it to be reviewed."
            "\n  16  Count of the north shelves"), answer["list"])
        self.assertIn("\n\nWithout a name: 9 min\nNot counted:", answer["list"])
        self.assertEqual(answer["pieces"].splitlines()[2],
                         "14  Booking rules for returns; last on 2026-03-10, 4 h 30 min in all")

    def test_where_everything_has_a_name_only_the_list_is_given(self):
        self.with_names()
        self.piece("News and private mail", "13:45 13:54", counts=0)
        answer = self.work()
        self.assertEqual({*answer}, {*SAID, "day", "list", "note"})
        self.assertLess(len(json.dumps(answer)), 1_500)

    def test_a_day_that_is_asked_for_by_its_date(self):
        self.now += 5 * 86400
        answer = self.work(day="2026-03-10")
        self.assertEqual((answer["today"], answer["day"]), ("2026-03-15", "2026-03-10"))
        self.assertEqual(answer["list"], BARE)

    def test_a_day_without_time(self):
        self.now += 12 * 86400
        self.assertEqual(self.work(day="2026-03-21"), {
            **SAID, "today": "2026-03-22", "day": "2026-03-21",
            "note": "Nothing was recorded on 2026-03-21."})
        self.assertEqual(self.work()["note"], "Nothing was recorded on 2026-03-22 so far.")

    def test_a_day_that_was_deleted(self):
        self.delete(at("08:00"), at("18:00"))
        self.assertEqual(self.work(), {
            **SAID, "day": "2026-03-10",
            "note": "Nothing is left of 2026-03-10: what was recorded was deleted."})

    def test_a_day_without_time_has_the_earlier_ones_that_have_something_to_name(self):
        """Nothing else says it on a free Saturday, to a chat or to the pass."""
        self.now += 4 * 86400
        friday = [{"day": "2026-03-10", "minutes": 379}]
        for run in (None, PASS):
            with self.subTest(run=run):
                self.assertEqual(self.work(run), {
                    **SAID, "today": "2026-03-14", "day": "2026-03-14", "open": friday,
                    "note": "Nothing was recorded on 2026-03-14 so far."})
        self.assertNotIn("open", self.work(OTHER), "it can name nothing")

    def test_earlier_days_that_have_something_to_name_are_named(self):
        with mock.patch.object(server_work.Work, "_open", return_value=[
                {"day": "2026-03-09", "minutes": 95}]):
            self.assertEqual(self.work()["open"], [{"day": "2026-03-09", "minutes": 95}])
            self.with_names()
            self.timed(None, "13:45 13:54")
            answer = self.work(PASS)
            self.assertNotIn("without_a_name", answer)
            self.assertEqual(answer["open"], [{"day": "2026-03-09", "minutes": 95}],
                             "the pass goes on with it where it left the rest of today out")

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"name_work": True}, "command")


class WhatStandsBesideAStretch(Case):
    def lines(self, **more) -> list[str]:
        return self.stretches(self.work(**more))

    def test_a_meeting_without_a_record_and_without_words(self):
        self.store.notes.remove("acme", self.store.notes.listed("acme")[0][0]["id"])
        self.assertIn(f"10:25 to 11:00  35 min  a meeting, {MEETING}", self.lines())
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard")
            db.execute("UPDATE meetings SET state = 'waiting'")
        answer = self.work()
        self.assertIn(f"10:25 to 11:00  about 35 min  a meeting, {MEETING}", self.stretches(answer))
        self.assertIsNone(answer["note"], "a screen that is not read is another matter")

    def test_time_that_nobody_read_stands_there_with_the_reason(self):
        self.forget("15:50", "16:30")
        self.assertIn("15:50 to 16:30  40 min  recorded, not read yet", self.lines())
        self.now += 8 * 86400
        self.assertIn("15:50 to 16:30  40 min  recorded, not read", self.lines(day="2026-03-10"))

    def test_a_computer_that_the_settings_leave_out_is_not_read_later(self):
        self.forget("15:50", "16:30")
        self.settings["screen_text"] = {"skip_computers": ["desk"]}
        self.assertIn("15:50 to 16:30  40 min  recorded, not read", self.lines())

    def test_what_the_daily_pass_left_out_is_listed_again_in_a_chat_alone(self):
        self.store.job_settings.change("acme", {"name_work": True}, "command")
        self.with_names()
        self.timed(None, "13:45 13:54")
        self.assertEqual(self.lines(),
                         ["13:45 to 13:54  9 min  (the daily pass did not say what this was)"])
        answer = self.work(PASS)
        self.assertEqual({*answer}, {*SAID, "day", "list", "note"})
        self.assertIn("Without a name: 9 min\n      13:45 to 13:54  Mail - user@example.com (the "
                      "daily pass did not say what this was)\n", answer["list"])

    def test_what_is_too_short_is_counted_below_the_stretches(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE start >= ?", (at("11:40"),))
        for first, last in (("12:25", "12:28"), ("13:00", "13:01"), ("14:00", "14:03")):
            self.store.record_segment(DESK, "acme", ring.segment_name("v", at(first)), "v",
                                      at(first), 10, f"{at(first):064x}", at(last) - 1)
        answer = self.work()
        self.assertEqual(self.stretches(answer)[-1], "7 min in 3 places of less than 5 minutes")
        self.assertNotIn(" places of less than ", answer["list"])

    def test_nothing_in_a_title_or_in_a_row_begins_a_line_or_drives_a_terminal(self):
        given = self.store.work.day("acme", DAY, self.by, {}, NOW, words=5000)
        given["unnamed"] = given["unnamed"][:1]
        given["unnamed"][0]["rows"] = ["  9 min  One\n10:00 to 11:00  1 h\x1b[2J", "  + \u2028two"]
        given["known"] = [{"id": 3, "title": "Three\nfour", "was": "Fi\x07ve", "counts": True,
                           "last": "2026-03-09", "minutes": 5, "writer": "chat",
                           "joined": ["Six\n7  Seven"], "out": ["Eight\r\nnine"]}]
        with mock.patch.object(server_work.Work, "day", return_value=given):
            answer = self.work()
        self.assertEqual(answer["without_a_name"].splitlines()[1:], [
            "  9 min  One 10:00 to 11:00  1 h\\x1b[2J", "  +  two"])
        self.assertEqual(answer["pieces"], (
            "3  Three four; last on 2026-03-09, 5 min in all; the person joined to it: Six 7 "
            "Seven; the person took out of it: Eight nine; an agent called it: Fi\\x07ve"))


class TwoComputers(Case):
    SECOND = True

    def test_each_stretch_has_the_names_of_those_that_speak_for_it(self):
        lines = self.stretches(self.work())
        self.assertIn("15:05 to 15:48  43 min  desk, rack", lines)
        self.assertIn("15:48 to 16:12  24 min  desk", lines)

    def test_where_the_person_stopped_the_computer_is_named_for_the_picture(self):
        self.piece("Update of the test server", "15:05 15:30", id=19)
        stopped = self.work(piece="19")["stopped"]
        self.assertEqual((stopped["at"], stopped["computer"]), ("2026-03-10T15:29:00", "rack"))


class WhatThePersonCorrected(Case):
    def test_each_piece_that_the_day_can_go_on_with_has_it_in_its_line(self):
        """The five lines are those of the design."""
        self.with_names()
        self.piece("Stock report for February", "-1 09:00 18:20", id=12, writer="person",
                   was="February numbers")
        self.piece("News and private mail", "-1 18:30 19:32", id=7, counts=0, counted="person")
        self.piece("Photographs of the shelves", "-2 13:20 13:45", id=17)
        self.join(17, 16)
        with self.store.transaction() as db:
            db.execute("DELETE FROM work_times WHERE start = ?", (at("16:12"),))
        self.timed(None, "13:45 13:54", writer="person", was=9)
        lines = {line.split("  ")[0]: line.partition("  ")[2]
                 for line in self.work()["pieces"].splitlines()}
        self.assertEqual({number: lines[number].partition("; ")[2] for number in lines}, {
            "14": "last on 2026-03-10, 4 h 30 min in all",
            "16": "last on 2026-03-10, 1 h 45 min in all; the person joined to it: Photographs of "
                  "the shelves",
            "9": "last on 2026-03-09, 42 min in all; the person took out of it: Mail - "
                 "user@example.com",
            "12": "last on 2026-03-09, 9 h 20 min in all; an agent called it: February numbers",
            "7": "last on 2026-03-09, 1 h 02 min in all; no work, as the person said",
            "19": "last on 2026-03-10, 1 h 07 min in all", "11": mock.ANY})

    def test_of_many_the_first_are_told_and_the_others_counted(self):
        one = {"id": 3, "title": "Three", "was": None, "counts": True, "last": "2026-03-09",
               "minutes": 5, "joined": ["A", "B", "C"], "out": ["D", "E", "F", "G", "H"]}
        self.assertEqual(work._known(one), "3  Three; last on 2026-03-09, 5 min in all; the person "
                         "joined to it: A, B, C; the person took out of it: D, E, F and 2 more")


class AsTheCommandPrintsIt(Case):
    """What the plugin writes is a copy of what `jobos server work` prints. The line about the clock
    is left out, and what an agent has no use for."""

    def same(self, *words, without=(), **args) -> str:
        """Hold the list to the print, but for lines that begin with one of the texts `without`. A
        run that can name nothing is given the whole of it."""
        printed = self.printed(*words).splitlines()
        self.assertEqual(printed.pop(), "Times are acme's clock, Region/City.")
        kept = [line for line in printed if not line.strip().startswith(tuple(without))]
        said = self.work(OTHER, **args)["list"]
        self.assertEqual(said.splitlines(), kept)
        return said

    def test_a_day_in_every_state(self):
        self.same()
        self.with_names()
        self.assertIn("6 h 10 min of work in 5 pieces", self.same())
        self.piece("News and private mail", "13:45 13:50", counts=0)
        self.timed(None, "13:50 13:54", writer="person")
        said = self.same()
        self.assertIn("\nNo work: 5 min\n", said)
        self.assertIn("\nIn no piece: 4 min\n", said)

    def test_a_day_on_which_nothing_was_work(self):
        self.piece("News", *(f"{row[:5]} {row[6:11]}" for row in CUT.splitlines()), counts=0)
        self.assertTrue(self.same().startswith("Tuesday 2026-03-10, acme: 0 min of work.\n"))

    def test_a_meeting_without_words(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard")
            db.execute("UPDATE meetings SET state = 'waiting'")
        self.assertRegex(self.same(), r"  10:25 to 11:00 \(about 35 min\)  (desk +)?a meeting: "
                                      r"Weekly planning\n")

    def test_what_is_not_read_what_was_left_out_and_what_was_deleted(self):
        self.timed(None, "13:45 13:54")
        self.forget("15:50", "16:20")
        self.assertIn("recorded, not read yet", self.same())
        self.delete(at("12:40"), at("13:05"))
        said = self.same()
        self.assertIn("Deleted: 12:40 to 13:05", said)
        self.assertIn("Counts whole, because not all of its words are read: 15:50 to 16:20", said)
        self.now += 8 * 86400
        self.assertIn("  recorded, not read\n", self.same("--day", "2026-03-10", day="2026-03-10"))

    def test_what_is_not_read_and_known_by_the_log_of_the_windows(self):
        self.log_windows()
        self.forget("15:50", "16:20")
        self.assertNotIn("Counts whole", self.same())
        self.assertNotIn("nobody can say", self.work()["note"] or "")
        self.forget("13:20", "15:05")
        self.assertIn("Counts whole, because not all of its words are read: ", self.same())

    def test_time_in_which_nobody_touched_the_computer(self):
        self.log_windows(untouched="09:20-09:32")
        self.assertIn("\nNot counted: 09:20 to 09:32, nobody touched the computer\n", self.same())
        self.assertIn(", without 09:20 to 09:32, nobody touched the computer",
                      self.work()["without_a_name"])

    def test_a_plugin_from_before_can_read_a_day_with_such_a_time(self):
        """A server can be newer than the plugin on another computer. That one looks each reason up
        in a table of these three, and any other word ends its tool with an error."""
        table = {"still": "nothing changed on the screen", "not_recorded": "not recorded",
                 "deleted": "deleted"}
        self.log_windows(untouched="09:20-09:32 13:20-13:32 13:54-14:10 14:20-14:32")
        self.timed(None, "12:25 13:20", "13:32 13:54")
        self.timed(None, "14:10 14:20", "14:32 15:05", writer="person")
        number = self.piece("Booking rules", "09:02 09:20", "09:32 09:48")
        day = self.day()
        [piece], [its] = day["pieces"], self.one(number)["piece"]["days"]
        for place, holders, name in (
                ("a piece", piece["stretches"], "gaps"), ("its days", its["stretches"], "gaps"),
                ("without a name", day["unnamed"], "gaps"), ("out", day["out"], "gaps"),
                ("between them", [day], "aside")):
            with self.subTest(place=place):
                told = [table[why] for one in holders for _, _, why, *_ in one[name]]
                self.assertIn("nothing changed on the screen", told)
                self.assertTrue(any(one.get("untouched") for one in holders))

    def test_what_the_recorder_left_out_is_named_so(self):
        self.log_windows(left_out=("order",))
        self.forget("09:00", "16:30")
        self.assertIn("something that is not recorded could be seen\n", self.same())

    def test_what_is_too_short(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE start >= ?", (at("11:40"),))
        for first, last in (("12:25", "12:28"), ("13:00", "13:01")):
            self.store.record_segment(DESK, "acme", ring.segment_name("v", at(first)), "v",
                                      at(first), 10, f"{at(first):064x}", at(last) - 1)
        self.assertIn("  4 min in 2 places of less than 5 minutes\n", self.same())

    def test_the_hours_of_several_days(self):
        self.with_names()
        self.piece("News", "-1 18:30 19:32", counts=0)
        printed = self.printed("--from", "2026-03-06", "--to", "2026-03-10").splitlines()[:-1]
        answer = self.work(OTHER, days=5)
        table, _, below = answer["list"].partition("\n\n")
        self.assertEqual(table.splitlines(), printed)
        self.assertEqual((answer["from_day"], answer["to_day"], answer["note"]),
                         ("2026-03-06", "2026-03-10", None))
        self.assertTrue(below.startswith(
            "Monday 2026-03-09: work 2 h 22 min, no work 1 h 02 min\n"
            "  14  Booking rules for returns, 1 h 40 min\n  20  News, 1 h 02 min, no work\n"
            "   9  Mail and small requests, 42 min\n\nTuesday 2026-03-10: "), below)
        self.assertIn("\n\nTuesday 2026-03-10: work 6 h 10 min, without a name 9 min\n"
                      "  14  Booking rules for returns, 2 h 50 min\n      Wrote the exc", below)

    def test_a_week_with_a_saturday_that_has_time(self):
        """And with one that has none."""
        self.with_names()
        for has_time in (False, True):
            if has_time:
                self.piece("Move of the office", "-3 10:00 12:00")
            printed = self.printed("--from", "2026-03-04", "--to", "2026-03-10").splitlines()[:-1]
            table = self.work(OTHER, days=7)["list"].partition("\n\n")[0]
            self.assertEqual(table.splitlines(), printed)
            self.assertIs("  Sat 7  " in table, has_time)
            self.assertNotIn("Sun 8", table)

    def test_days_without_time(self):
        self.now += 5 * 86400
        self.assertEqual(self.work(days=3), {
            **SAID, "today": "2026-03-15", "from_day": "2026-03-13", "to_day": "2026-03-15",
            "note": "Nothing was recorded from 2026-03-13 to 2026-03-15."})

    def test_more_than_seven_days_by_weeks(self):
        self.with_names()
        printed = self.printed("--from", "2026-02-20", "--to", "2026-03-10").splitlines()[:-1]
        table = self.work(OTHER, days=19)["list"].partition("\n\n")[0].splitlines()
        self.assertEqual(printed[0], f"{table[0]} `--csv` has the single days.")
        self.assertEqual(table[1:], printed[1:])
        self.assertEqual(self.asked()[0][2], {"from": "2026-02-20", "to": "2026-03-10"})

    def test_a_piece_of_work(self):
        self.with_names()
        self.join(self.piece("Rules in the wiki", "-3 10:00 10:20"), 14)
        for piece in ("14", "booking", "11", "19"):
            with self.subTest(piece=piece):
                self.same("--piece", piece, piece=piece, without=["The picture of that moment: "])
        self.piece("Mail of the winter", "-9 10:00 10:20")
        self.assertIn("Several pieces of work fit. Ask for one by its number:\n",
                      self.same("--piece", "mail", piece="mail"))

    def test_the_numbers_that_both_go_by(self):
        self.assertEqual((work.STILL, work.SHORT, work.MOST_DAYS),
                         (work_cut.NUMBERS.still, work_cut.NUMBERS.short, server_work.MOST_DAYS))
        for minutes in range(200):
            self.assertEqual(work._length(minutes), server_work.length(minutes))
        self.assertEqual(work.LEFT_OUT, digest.LEFT_OUT)


class AsTheCommandPrintsItForTwo(AsTheCommandPrintsIt):
    SECOND = True


class APiece(Case):
    def setUp(self):
        super().setUp()
        self.with_names()

    def test_where_the_person_left_it_leads_to_the_picture(self):
        answer = self.work(piece=" booking rules ")
        self.assertEqual(self.asked()[0], ("GET", "work/piece", {"of": "booking rules"}))
        self.assertEqual(answer["stopped"], {
            "day": "2026-03-10", "from": "2026-03-10T14:10:00", "to": "2026-03-10T15:05:00",
            "film": "kept", "at": "2026-03-10T15:04:00"})
        self.assertTrue(answer["list"].startswith(
            "14  Booking rules for returns: 4 h 30 min on 2 days.\n\nYou stopped on Tuesday "
            "2026-03-10 at 15:05, after 55 min:\n"), answer["list"])

    def test_without_the_film_no_moment_is_given_for_a_picture(self):
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET pruned_at = 5.0")
        answer = self.work(piece="14")
        self.assertEqual(answer["stopped"]["film"], "not_kept")
        self.assertNotIn("at", answer["stopped"])
        self.assertIn("The picture of that moment is no longer kept.", answer["list"])

    def test_a_number_that_no_piece_has_and_words_that_none_has(self):
        self.assertEqual(self.work(piece="41"), {
            "today": "2026-03-10", "clock": CLOCK, "code": "no_piece",
            "error": "This job has no piece of work 41. Words of its title find it as well."})
        self.assertEqual(self.work(piece="gardening"), {
            **SAID, "note": "No piece of work has these words in its title or in a sentence."})

    def test_a_very_long_number_or_word_is_not_repeated_whole(self):
        for piece in ("4" * 1_000, "x" * 1_000):
            self.assertEqual(self.work(piece=piece), self.work(piece="gardening"))
        self.assertIn("no piece of work 999999999999999.", self.work(piece="9" * 15)["error"])

    def test_a_number_may_be_given_as_one_and_a_blank_is_none(self):
        self.assertIn("14  Booking", self.work(piece=14)["list"])
        self.assertEqual(self.work(piece="  ")["day"], "2026-03-10")


class Notes(Case):
    """The sentences of the note, each with the state in which it is said."""

    def test_the_end_of_the_day_is_not_read_yet(self):
        self.forget("15:50", "16:30")
        self.assertEqual(self.work()["note"], (
            "The words from 15:50 to 16:30 are not read yet. They come once their recording is "
            "read.\n"
            "From 15:50 to 16:30 nobody can say whether the screen stood still, so all of it "
            "counts."))
        self.assertEqual([what for _, what, _ in self.asked()], ["work", "text"])

    def test_of_time_that_nobody_reads_any_more_no_later_answer_is_promised(self):
        self.forget("16:25", "16:30")
        self.now += 8 * 86400
        self.assertEqual(self.work(day="2026-03-10")["note"], (
            "The words from 16:25 to 16:30 are not read, and JobOS does not read them by itself "
            "any more."))

    def test_nothing_reads_the_words(self):
        self.forget("16:25", "16:30")
        self.there = False
        _, why = text_engines.choose({})
        self.assertTrue(why.endswith("."))
        self.assertEqual(self.work()["note"], (
            f"The words of the screens are not read: {' '.join(why.split())} What has no words "
            "cannot be named from here, but a meeting that has a record can."))
        self.assertEqual([what for _, what, _ in self.asked()], ["work"], "what waits is not asked")

    def test_nothing_reads_the_words_and_the_windows_are_known(self):
        self.forget("16:10", "16:30")
        self.there = False
        self.assertIn(". What has no words cannot be named from here, ", self.work()["note"])
        self.log_windows()
        self.assertIn(". What has neither words nor the title of a window cannot be named from "
                      "here, but a meeting that has a record can.", self.work()["note"])

    def test_that_nothing_reads_is_said_only_where_something_is_not_read(self):
        self.there = False
        self.assertIsNone(self.work()["note"])

    def test_a_long_reason_leaves_room_for_the_rest(self):
        self.forget("15:50", "16:30")
        self.store.screen_text.note_state(ENGINE, "It broke. " * 200)
        note = self.work()["note"]
        self.assertLessEqual(len(note), 1_000)
        self.assertRegex(note, "^The words of the screens are not read: It broke[^\n]+\u2026. What")

    def test_times_that_follow_each_other_are_one_and_of_many_some_are_counted(self):
        def stretch(first, last):
            return {"from": at(first), "to": at(last)}
        say = work._Say(self.by, {}, frozenset())
        spans = [stretch("09:00", "10:00"), stretch("10:00", "11:00"), stretch("12:00", "12:30")]
        self.assertEqual(work._when(spans, say), "from 09:00 to 11:00 and from 12:00 to 12:30")
        spans.append(stretch("13:00", "13:10"))
        three = "from 09:00 to 11:00, from 12:00 to 12:30{}from 13:00 to 13:10"
        self.assertEqual(work._when(spans, say), three.format(" and "))
        spans.append(stretch("14:00", "14:10"))
        self.assertEqual(work._when(spans, say), three.format(", ") + " and at 1 other time")
        spans.append(stretch("15:00", "15:10"))
        self.assertTrue(work._when(spans, say).endswith(" and at 2 other times"))


class WhoAsks(Case):
    def test_the_pass_is_told_that_the_switch_is_off_and_nothing_else(self):
        """As the setting is shipped. Nothing of the day is asked for then."""
        for args in ({}, {"days": 7}, {"piece": "14"}):
            with self.subTest(args=args):
                self.assertEqual(self.work(PASS, **args), {
                    **SAID, "note": "The daily pass does not name the work of this job, because "
                                    "the person has not turned that on."})
                self.assertEqual(self.asked(), [("GET", "settings", {})])
        self.store.job_settings.change("acme", {"name_work": True}, "command")
        self.assertIn("how", self.work(PASS))

    def test_a_server_that_does_not_say_whether_the_pass_names_is_asked_for_the_day(self):
        with mock.patch.object(type(self.store.job_settings), "shown", return_value={
                "settings": {}, "switches": [{"name": "agent_pictures", "on": False}]}):
            self.assertIn("how", self.work(PASS))

    def test_the_switch_holds_the_pass_alone(self):
        self.assertIn("how", self.work())
        self.assertEqual([what for _, what, _ in self.asked()], ["work"])

    def test_a_run_that_can_name_nothing_is_given_the_list_and_no_words(self):
        for run in (OTHER, RuntimeError("Hermes does not say")):
            with self.subTest(run=run):
                answer = self.work(run)
                self.assertEqual({*answer}, {*SAID, "day", "list", "note"})
                self.assertIn("\n  09:02 to 10:09 (59 min)  booking-rules.md - Editor\n",
                              answer["list"])
                self.assertEqual(self.asked(), [("GET", "work", {"day": "2026-03-10"})])

    def test_a_pass_without_the_screens_does_not_get_the_tool(self):
        self.store.job_settings.change("acme", {"name_work": True}, "command")
        self.context.settings["evening_screens"] = "without"
        self.assertEqual(self.work(PASS), {"error": evening.REFUSED})
        self.assertEqual(self.asked(), [])

    def test_arguments_that_are_no_days(self):
        for args, said in (({"days": 32}, "`days` is a whole number from 1 to 31."),
                           ({"day": "tuesday"},
                            "`day` is 'tuesday', which is not a day like 2026-03-14.")):
            self.assertEqual(self.work(**args), {
                "error": said, "today": "2026-03-10", "clock": CLOCK})

    def test_an_older_server_is_told_in_one_sentence(self):
        ask = tools.Server._ask

        def older(server, method, target, body=None, **more):
            if "/work" in target or "/settings" in target:
                raise tools.No("there is nothing at this address", code="not_found")
            return ask(server, method, target, body, **more)

        with mock.patch.object(tools.Server, "_ask", older):
            for run in (None, PASS):
                for args in ({}, {"days": 7}, {"piece": "14"}):
                    with self.subTest(run=run, args=args):
                        self.assertEqual(self.work(run, **args), {
                            "today": "2026-03-10", "clock": CLOCK,
                            "error": "This JobOS server does not know pieces of work yet. `jobos "
                                     "update` on its computer brings it up to date."})


class HowLong(Case):
    """An answer has a bound, whatever the day was like."""

    def full(self, stretches: int, rows: int, letter: str = "x", pieces: int = 0) -> str:
        """The answer for a day of so many stretches, each with so many rows, beside thirty known
        pieces and so many of the day."""
        day = self.store.work.day("acme", DAY, self.by, {}, NOW)
        title = " ".join([letter * 9] * 6)
        [first, *_] = day["unnamed"]
        day["unnamed"] = [{**first, "from": at("06:00") + 900 * number, "minutes": 14, "gaps": [],
                           "to": at("06:00") + 900 * number + 840,
                           "rows": [f"  14 min  {title}", *(
                               f"  + {number} {row} {letter * 60}" for row in range(rows))]}
                          for number in range(stretches)]
        day["pieces"] = [{"id": number, "title": title, "counts": True, "writer": "pass",
                          "minutes": 20, "before": None, "stretches": [
                              {"from": at("05:00"), "to": at("05:20"), "minutes": 20,
                               "gaps": [], "times": [[DESK, at("05:00"), at("05:20")]]}],
                          "sentences": [{"text": letter * 290}]} for number in range(pieces)]
        day["sums"].update(work=20 * pieces, unnamed=14 * stretches)
        day["known"] = [{"id": number, "title": title, "was": title, "last": "2026-03-09",
                         "minutes": 500, "counts": True, "joined": [title] * 3, "out": [title] * 3}
                        for number in range(100, 130)]
        with mock.patch.object(server_work.Work, "day", return_value=day):
            return self.said("jobos_work")

    def test_the_answer_of_a_full_day_has_no_more_than_seventeen_thousand_characters(self):
        for stretches, rows, letter, pieces in (
                (24, 7, "x", 0), (24, 7, "x", 10), (40, 20, "x", 0), (40, 20, "x", 30),
                (1, 400, "x", 0), (24, 7, "\u0436", 0), (40, 20, "\u0436", 30), (70, 3, "x", 12)):
            with self.subTest(stretches=stretches, rows=rows, letter=letter, pieces=pieces):
                said = self.full(stretches, rows, letter, pieces)
                self.assertLessEqual(len(said), 17_000)
                self.assertGreater(len(said), 14_500, "the room is used")

    def test_the_bound_is_that_of_the_text_as_it_is_given_out(self):
        """It holds whether an answer writes a letter outside ASCII as six characters or as it is.
        In the second way a day on such screens has more rows, and no more characters."""
        rows = {}
        for escaped in (True, False):
            def dumps(given, ensure_ascii=None, escaped=escaped):
                return json.dumps(given, ensure_ascii=escaped)

            with mock.patch.object(tools, "json", types.SimpleNamespace(loads=json.loads,
                                                                        dumps=dumps)):
                said = self.full(24, 9, "\u0436")
            self.assertLessEqual(len(said), 17_000)
            self.assertGreater(len(said), 14_500)
            rows[escaped] = len(json.loads(said)["without_a_name"].splitlines())
        self.assertGreater(rows[False], 2 * rows[True])

    def test_rows_go_before_a_stretch_does_and_each_keeps_its_title(self):
        told = json.loads(self.full(24, 9))["without_a_name"]
        self.assertEqual(len(re.findall(r"^\d\d:\d\d to ", told, re.MULTILINE)), 24)
        self.assertEqual(told.count("  14 min  xxx"), 24)
        self.assertNotIn("no room", told)
        # What was seen first and what was seen last stay, and the row in between that counts.
        [first] = [one for one in told.split("\n06:15")[:1]]
        self.assertRegex(first, r"\n  \+ 0 8 x+\n  \d+ more rows?$")

    def test_of_very_many_stretches_each_keeps_one_row_before_one_is_left_out(self):
        told = json.loads(self.full(70, 5))["without_a_name"]
        self.assertEqual(len(re.findall(r"^\d\d:\d\d to ", told, re.MULTILINE)), 70)
        self.assertEqual(told.count("  14 min  xxx"), 70)
        self.assertNotIn("no room", told)

    def test_a_stretch_that_lost_rows_always_says_so_or_goes_whole(self):
        """Each has six rows, and nobody can take what is left of one for all that there was."""
        for stretches in (24, 40, 60, 70, 76, 80, 90, 120):
            told = json.loads(self.full(stretches, 5))["without_a_name"]
            parts = re.split(r"\n(?=\d\d:\d\d to |\()", told)
            left_out = re.fullmatch(r"\(no room here for (\d+) more of the stretches\)", parts[-1])
            with self.subTest(stretches=stretches):
                listed = parts[:-1] if left_out else parts
                self.assertEqual(len(listed) + int(left_out[1] if left_out else 0), stretches)
                for part in listed:
                    _, *rows = part.split("\n")
                    more = re.fullmatch(r"  (\d+) more rows?", rows[-1])
                    self.assertEqual(len(rows) - 1 + int(more[1]) if more else len(rows), 6, part)
        self.assertTrue(left_out, "the last of these days has too many stretches")

    def test_a_stretch_loses_the_row_in_its_middle_and_counts_it(self):
        part = ["09:00", "  9 min  A", "  + b", "  + c", "  + d"]
        for left in (["09:00", "  9 min  A", "  + c", "  + d", "  1 more row"],
                     ["09:00", "  9 min  A", "  + d", "  2 more rows"],
                     ["09:00", "  9 min  A", "  3 more rows"]):
            self.assertTrue(work._can_lose(part))
            part = work._shorter(part)
            self.assertEqual(part, left)
        self.assertEqual(work._shorter(["09:00", "  9 min  A", "  + b", "  4 more rows"]),
                         ["09:00", "  9 min  A", "  5 more rows"])
        for part in (left, ["09:00", "  9 min  A"], ["09:00  a meeting"], ["40 min in 9 places"]):
            self.assertFalse(work._can_lose(part), "one row stays, and the row that counts")

    def test_the_stretches_for_which_there_is_no_room_are_counted(self):
        told = json.loads(self.full(200, 5, "x", 30))
        listed = len(re.findall(r"^\d\d:\d\d to ", told["without_a_name"], re.MULTILINE))
        self.assertGreater(listed, 40)
        self.assertTrue(told["without_a_name"].endswith(
            f"\n(no room here for {200 - listed} more of the stretches)"))
        self.assertIn("`piece` of jobos_work finds one by its title)", told["pieces"])
        self.assertRegex(told["list"], r"\n\(no room here for \d+ more of this day\)$")

    def test_the_list_of_a_day_that_has_every_name_has_more_room(self):
        for pieces, whole in ((20, True), (60, False)):
            with self.subTest(pieces=pieces):
                told = json.loads(self.full(0, 0, "x", pieces))["list"]
                self.assertGreater(len(told), 7_000)
                self.assertLessEqual(len(told), 12_000)
                self.assertIs("no room here" not in told, whole)

    def test_the_list_of_many_days_and_that_of_a_piece_have_a_bound(self):
        self.with_names()
        hours = self.store.work.hours("acme", DAY, DAY, self.by, {}, NOW)
        for one in hours["pieces"]:
            one.update(minutes=one["minutes"] * 31, sentences=[[{"text": "x" * 290}]] * 31)
        hours |= {name: hours[name] * 31 for name in ("work", "no_work", "unnamed", "out")}
        hours["days"] = [f"2026-03-{day:02}" for day in range(1, 32)]
        with mock.patch.object(server_work.Work, "hours", return_value=hours):
            told = json.loads(self.said("jobos_work", days=31))["list"]
        self.assertLessEqual(len(json.dumps(told)), 12_000)
        self.assertGreater(len(told), 9_000)
        self.assertRegex(told, r"\n\n\(no room here for \d\d more of these days: ask for fewer\)$")

        piece = self.store.work.piece("acme", "14", self.by, {}, NOW)
        piece["piece"]["days"] = [{**piece["piece"]["days"][0],
                                   "sentences": [{"text": "x" * 290}] * 3}] * 31
        with mock.patch.object(server_work.Work, "piece", return_value=piece):
            told = self.work(piece="14")["list"]
        self.assertLessEqual(len(json.dumps(told)), 12_000)
        self.assertIn(" on 31 days or more.", told)
        self.assertRegex(told, r"\n\(no room here for \d\d? more of its days\)$")


class ByMcp(Case):
    def test_an_agent_over_mcp_is_given_what_a_chat_is(self):
        """And nobody asks the person whether the tool may run, because it only reads."""
        paths.prepare(paths.dirs())
        with mock.patch.object(mcp.hermes, "settings", lambda dirs, job: self.context.settings):
            answer = mcp._call("acme", {"name": "jobos_work", "arguments": {}})
        self.assertEqual(json.loads(answer["content"][0]["text"]), self.work())
        self.assertIs(answer["isError"], False)
        [tool] = [one for one in mcp._list("acme", {})["tools"] if one["name"] == "jobos_work"]
        self.assertEqual(tool["annotations"], {"readOnlyHint": True})


if __name__ == "__main__":
    unittest.main()
