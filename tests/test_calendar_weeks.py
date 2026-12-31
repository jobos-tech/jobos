"""The weeks of a calendar that an agent read off a picture of the screen
(`jobos.server.calendar_weeks`): what is taken, what is refused, and what is said of a week that was
read, that could not be read, and that nobody read."""

import contextlib
import copy
import dataclasses
import math
import time
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from jobos.server import calendar_weeks
from tests.calendar_case import (BLURRED, CLOSED, COUNT, DAYS, MONDAY, PARTY, REVIEW, STAND_UP,
                                 WEEK, Case, at, said, shifted)
from tests.clock_case import CASES, NOBODYS_ZONE
from tests.test_clock import zone_file, zones

HOUR, DAY = 3600, 24 * 3600
CASE = {case.name: case for case in CASES}


def timed(title: str, start: str, end: str | None = None,
          picture: str = "2026-12-28T11:59") -> dict:
    """A meeting as the records give it, whose times are written by UTC."""
    return {"title": title, "start": at(start), "end": end and at(end), "picture": at(picture)}


class AWeek(Case):
    def test_it_is_given_back_as_it_was_read(self):
        self.keeps()
        week = self.week()
        self.assertEqual({key: week[key] for key in week if key != "days"}, {
            "week": "2026-12-28", "state": "read", "picture": at("2026-12-28T11:59"),
            "read_at": self.now, "client": self.client.id, "zone": "UTC", "moved": False,
            "left_out": [], "failed": None})
        self.assertEqual([one["day"] for one in week["days"]], DAYS)
        self.assertEqual([(one["all_day"], one["meetings"], one["left_out"])
                          for one in week["days"]], [
            ([], [timed("Stand-up", "2026-12-28T09:00", "2026-12-28T09:15")], []),
            ([], [timed("Stock count, north", "2026-12-29T10:30", "2026-12-29T12:00")], []),
            ([], [timed("Review of the count", "2026-12-30T14:00")], []),
            ([], [timed("New Year at the lake", "2026-12-31T19:00", "2027-01-01T01:30")], []),
            ([{"title": "Office closed", "day": "2027-01-01", "end_day": "2027-01-01"}], [], []),
            ([], [], [BLURRED["what"]]),
            ([], [], [])])

    def test_any_day_of_it_names_it(self):
        self.keeps()
        for day in DAYS:
            self.assertEqual(self.week(day), self.week())
        self.assertEqual(self.week("2027-01-04")["week"], "2027-01-04")
        self.assertEqual(self.week("2026-12-27")["week"], "2026-12-21")

    def test_the_answer_to_whoever_read_it_is_the_week_as_it_is_kept(self):
        self.assertEqual(self.keeps(), self.week())

    def test_what_stands_on_a_day_is_in_the_order_of_time(self):
        late = {**STAND_UP, "title": "B", "begin": "16:00", "end": "17:00"}
        self.keeps(said(late, {**late, "title": "A"}, {**late, "title": "C", "end": "16:30"},
                        STAND_UP))
        self.assertEqual(self.titles(), {"2026-12-28": ["Stand-up", "C", "A", "B"]})

    def test_an_entry_for_several_days_stands_on_each_of_them(self):
        self.keeps(said({**CLOSED, "day": "2026-12-31", "end_day": "2027-01-02"}))
        self.assertEqual(self.titles(), dict.fromkeys(DAYS[3:6], ["Office closed"]))

    def test_one_that_goes_on_after_the_last_day_shown_ends_with_that(self):
        self.keeps(said({**CLOSED, "day": "2027-01-02", "end_day": "2027-01-08"}))
        self.assertEqual(self.week()["days"][6]["all_day"], [
            {"title": "Office closed", "day": "2027-01-02", "end_day": "2027-01-03"}])

    def test_each_job_has_its_own(self):
        self.store.add_job("globex")
        self.keeps()
        self.assertEqual(self.calendar.week("globex", MONDAY)["state"], "unread")
        self.assertEqual(self.calendar.coming("globex", self.now), [])

    def test_what_is_secret_in_a_text_is_not_kept(self):
        self.store.variables.set("acme", "default", "SHOP_TOKEN", "command", 0,
                                 value="north-4711-gate")
        word = "Count with north-4711-gate"
        self.keeps(said({**STAND_UP, "title": word}, {**CLOSED, "title": word},
                        left_out=[{"what": word}]))
        self.keeps({"unreadable": word}, picture=self.now)
        kept = "".join(str(tuple(row)) for table in ("calendar_weeks", "calendar_failures")
                       for row in self.store._all(f"SELECT * FROM {table}"))
        self.assertEqual((kept.count("north-4711-gate"), kept.count("[variable left out]")), (0, 4))

    def test_a_text_is_one_line_that_can_be_printed(self):
        self.keeps(said({**STAND_UP, "title": " Stand\x1b[2J \n up\u2028now\ud83d "}))
        self.assertEqual(self.titles(), {"2026-12-28": ["Stand [2J up now"]})
        self.keeps(said({**STAND_UP, "title": "x" * 900}))
        self.assertEqual(self.titles(), {"2026-12-28": ["x" * calendar_weeks.LONGEST]})


class ReadEmptyFailedAndNeverRead(Case):
    """Four things that nobody may take for one another."""

    def states(self, *days) -> list[str]:
        return [self.week(day)["state"] for day in days or (MONDAY,)]

    def test_a_week_that_nobody_read_says_so(self):
        week = self.week()
        self.assertEqual((week["state"], week["picture"], week["failed"]), ("unread", None, None))
        self.assertEqual([(one["day"], one["picture"], one["seen"]) for one in week["days"]],
                         [(day, None, []) for day in DAYS])

    def test_a_week_without_a_meeting_was_read(self):
        self.keeps(said())
        week = self.week()
        self.assertEqual((week["state"], week["picture"]), ("empty", self.now - 60))
        self.assertEqual({one["picture"] for one in week["days"]}, {self.now - 60})

    def test_an_entry_for_a_whole_day_alone_makes_no_empty_week(self):
        self.keeps(said(CLOSED))
        self.assertEqual(self.states(), ["read"])

    def test_nor_does_something_that_could_not_be_read(self):
        for one in (BLURRED, "Two struck-through entries"):
            self.keeps(said(left_out=[one]))
            self.assertEqual(self.states(), ["read"])

    def test_one_that_could_not_be_read_says_why(self):
        answer = self.keeps({"unreadable": "The picture shows a month, without any time."})
        self.assertEqual(answer, self.week())
        self.assertEqual((answer["state"], answer["picture"], answer["failed"]), (
            "failed", None, {"reason": "The picture shows a month, without any time.",
                             "picture": self.now - 60, "tried_at": self.now}))

    def test_the_week_of_a_failure_is_that_of_its_days_or_that_of_the_picture(self):
        self.keeps({"unreadable": "It is too small."})
        self.keeps({"unreadable": "It is cut off.", "days": shifted(WEEK, 7)["days"]})
        self.assertEqual(self.states("2026-12-21", MONDAY, "2027-01-04", "2027-01-11"),
                         ["unread", "failed", "failed", "unread"])
        self.assertEqual(self.week("2027-01-04")["failed"]["reason"], "It is cut off.")

    def test_a_failure_whose_days_cannot_be_read_is_of_the_week_of_the_picture(self):
        for days in (["2026-12-28"], "Monday", ["31"], None, shifted(WEEK, -364)["days"]):
            self.keeps({"unreadable": "Only a day.", "days": days})
            self.assertEqual(self.states(), ["failed"])

    def test_a_failure_leaves_what_was_read_before_and_says_so(self):
        self.keeps(picture=self.now - 600)
        self.keeps({"unreadable": "Another window lies over it."})
        week = self.week()
        self.assertEqual((week["state"], week["picture"], week["failed"]["reason"]),
                         ("read", self.now - 600, "Another window lies over it."))
        self.assertEqual(len(self.titles()), 5)

    def test_a_reading_takes_the_failure_of_an_earlier_picture_away(self):
        self.keeps({"unreadable": "Another window lies over it."}, picture=self.now - 600)
        self.keeps(picture=self.now - 600)
        self.assertEqual((self.week()["state"], self.week()["failed"]), ("read", None))

    def test_a_failure_with_an_earlier_picture_than_what_is_there_is_not_kept(self):
        self.keeps(picture=self.now - 600)
        self.keeps({"unreadable": "It is too small."}, picture=self.now - 601)
        self.assertIsNone(self.week()["failed"])
        self.keeps({"unreadable": "It is cut off."}, picture=self.now - 300)
        self.keeps({"unreadable": "It is too small."}, picture=self.now - 301)
        self.assertEqual(self.week()["failed"]["reason"], "It is cut off.")

    def test_a_reading_with_an_earlier_picture_leaves_the_failure(self):
        self.keeps({"unreadable": "It is cut off."}, picture=self.now - 300)
        self.keeps(picture=self.now - 600)
        self.assertEqual((self.week()["state"], self.week()["failed"]["reason"]),
                         ("read", "It is cut off."))

    def test_a_failure_says_why_in_a_sentence(self):
        for reason in ("  ", 7, ["no"]):
            self.refused("unreadable is a sentence that says why", {"unreadable": reason})

    def test_a_picture_gives_a_week_or_none(self):
        self.refused("this one has meetings", said(COUNT, unreadable="One half is hidden."))
        for nothing in ("", None):
            self.keeps(said(COUNT, unreadable=nothing))
            self.assertEqual((self.week()["state"], self.week()["failed"]), ("read", None))


class WhetherOneWasRead(Case):
    def test_only_a_week_of_this_job_that_was_read_counts(self):
        self.store.add_job("globex")
        self.assertFalse(self.calendar.was_read("acme"))
        self.keeps({"unreadable": "It shows a month."})
        self.assertFalse(self.calendar.was_read("acme"))
        self.keeps(said())
        self.assertEqual([self.calendar.was_read(job) for job in ("acme", "globex")],
                         [True, False])


class ANewReading(Case):
    def test_it_takes_the_place_of_the_whole_week(self):
        """A meeting that was moved is not there twice, and one that was called off is gone."""
        self.keeps()
        self.now += HOUR
        moved = {**COUNT, "day": "2026-12-30"}
        self.keeps(said(STAND_UP, moved))
        self.assertEqual(self.titles(), {"2026-12-28": ["Stand-up"],
                                         "2026-12-30": ["Stock count, north"]})
        self.assertEqual([one["left_out"] for one in self.week()["days"]], [[]] * 7)
        self.assertEqual((self.week()["picture"], self.week()["read_at"]),
                         (self.now - 60, self.now))

    def test_the_days_that_it_does_not_show_are_not_filled_from_the_older_one(self):
        self.keeps()
        self.now += HOUR
        self.keeps(said(STAND_UP, days=DAYS[:4]))
        self.assertEqual(self.titles(), {"2026-12-28": ["Stand-up"]})
        self.assertEqual([one["picture"] is None for one in self.week()["days"]],
                         [False] * 4 + [True] * 3)

    def test_an_earlier_picture_does_not_take_the_place_of_a_later_one(self):
        self.keeps()
        refused = self.refused("a later picture of that week was read already", said(COUNT),
                               picture=self.now - 61)
        self.assertEqual((refused.status, refused.code), (409, "older"))
        self.assertEqual(len(self.titles()), 5)

    def test_the_same_picture_can_be_read_again(self):
        self.keeps(said(COUNT))
        self.keeps(said(STAND_UP))
        self.assertEqual(self.titles(), {"2026-12-28": ["Stand-up"]})

    def test_other_weeks_stay(self):
        self.keeps()
        self.keeps(shifted(WEEK, 7), picture=self.now)
        self.assertEqual((len(self.titles()), len(self.titles("2027-01-04"))), (5, 5))


class WhichWeek(Case):
    def sundays(self, first: str, *meetings) -> dict:
        """A picture whose week begins on the Sunday `first`."""
        begins = date.fromisoformat(first)
        return said(*meetings, days=[str(begins + timedelta(days=day)) for day in range(7)])

    def test_a_week_that_begins_on_a_sunday_is_that_of_its_last_day(self):
        self.keeps(self.sundays("2026-12-27", STAND_UP))
        self.assertEqual([self.week(day)["state"] for day in ("2026-12-27", "2026-12-28",
                                                              "2027-01-03")],
                         ["unread", "read", "read"])
        self.assertEqual([one["picture"] is None for one in self.week()["days"]],
                         [False] * 6 + [True])

    def test_its_sunday_is_shown_with_the_week_before(self):
        self.keeps(self.sundays("2027-01-03", {**STAND_UP, "day": "2027-01-03"}))
        self.assertEqual(self.week()["state"], "unread")
        self.assertEqual(self.titles(), {"2027-01-03": ["Stand-up"]})

    def test_of_two_that_show_the_same_sunday_the_later_picture_counts(self):
        on = {"day": "2027-01-03"}
        older, newer = ({**COUNT, **on}, {**CLOSED, **on}), {**REVIEW, **on}
        for first, second, stands in (
                (said(*older), self.sundays("2027-01-03", newer), "Review of the count"),
                (self.sundays("2027-01-03", *older), said(newer), "Review of the count")):
            with self.subTest(second=second["days"][0]):
                self.now += HOUR
                self.keeps(first, picture=self.now - 120)
                self.keeps(second, picture=self.now - 60)
                self.assertEqual(self.titles(), {"2027-01-03": [stands]})
                sunday = self.calendar.day("acme", date(2027, 1, 3))
                self.assertEqual((sunday["all_day"], sunday["picture"]), ([], self.now - 60))
                self.assertEqual([one["title"] for one in self.calendar.coming(
                    "acme", at("2027-01-02T12:00"))], [stands])

    def test_a_work_week_says_of_the_other_days_that_nobody_saw_them(self):
        self.keeps(said(STAND_UP, days=DAYS[:5]))
        self.assertEqual([bool(one["seen"]) for one in self.week()["days"]],
                         [True] * 5 + [False] * 2)

    def test_four_days_are_a_week_and_fewer_are_none(self):
        self.keeps(said(STAND_UP, days=DAYS[:4]))
        self.assertEqual(self.week()["state"], "read")
        for days in (DAYS[:3], DAYS[:1], []):
            self.refused("four days of one week at the least", said(days=days))

    def test_its_days_are_of_one_week(self):
        for days in ([*DAYS, "2027-01-04"],
                     ["2026-01-01" if day == "2027-01-01" else day for day in DAYS]):
            self.refused("within seven days", said(days=days))

    def test_a_wrong_year_is_noticed(self):
        """In the first days of a year a model takes the old one."""
        self.now = at("2027-01-04T09:00")
        self.keeps(shifted(said(), 7))
        self.refused("look at the year", shifted(said(), 7 - 364))
        self.refused("look at the year", shifted(said(), 7 + 364))
        self.keeps(shifted(said(), 7 + 28 * 7))

    def test_a_day_is_written_as_a_date(self):
        for day in ("Monday", "28", 28, None, "2026-13-01"):
            self.refused("is a day such as 2026-03-14", said(days=[*DAYS[:4], day]))
        for days in (None, "2026-12-28", {}):
            self.refused("days is a list", said(days=days))

    def test_a_day_that_is_named_twice_counts_once(self):
        self.refused("four days of one week at the least", said(days=DAYS[:3] + DAYS[:1]))

    def test_on_a_weekend_the_coming_week_is_shown_once_it_was_read(self):
        friday, saturday, sunday = (at(f"2027-01-0{day}T10:00") for day in (1, 2, 3))
        coming = MONDAY + timedelta(days=7)
        self.keeps({"unreadable": "It is too small.", "days": shifted(WEEK, 7)["days"]})
        self.assertEqual([self.calendar.current("acme", now) for now in (friday, saturday, sunday)],
                         [MONDAY] * 3)
        self.keeps(shifted(WEEK, 7), picture=self.now)
        self.assertEqual([self.calendar.current("acme", now) for now in (friday, saturday, sunday)],
                         [MONDAY, coming, coming])


class WhatIsRefused(Case):
    def test_each_with_a_sentence_that_names_the_meeting(self):
        cases = {
            "\"Stand-up\" on 2027-01-04: that is none of the days that the picture shows":
                {"day": "2027-01-04"},
            "\"Stand-up\": day is a day such as 2026-03-14": {"day": "Monday"},
            "\"Stand-up\": begin is a time such as 09:30": {"begin": None},
            "\"Stand-up\": end is a time such as 09:30": {"end": "a quarter past"},
            "\"Stand-up\": it ends at 08:00, and begins at 09:00": {"end": "08:00"},
            "\"Stand-up\": it ends at 09:00, and begins at 09:00": {"end": "09:00"},
            "\"Stand-up\": end_day is before its day": {"end_day": "2026-12-27"},
            "\"Stand-up\" begins at 06:59, and the picture shows the hours from 07:00 to 20:00":
                {"begin": "06:59"},
            "\"Stand-up\" begins at 20:00, and the picture shows": {"begin": "20:00", "end": None},
            "\"Stand-up\": all_day is true or false": {"all_day": "no"},
            "\"Stand-up\" is said to last all day, and has a time": {"all_day": True}}
        for sentence, change in cases.items():
            with self.subTest(sentence):
                refused = self.refused(sentence, said(COUNT, {**STAND_UP, **change}))
                self.assertEqual((refused.status, refused.code), (400, "bad_calendar"))
        self.assertEqual(self.week()["state"], "unread")

    def test_a_meeting_has_a_title(self):
        for title in (None, "", " \n", 7):
            self.refused("meeting 2 has no title", said(COUNT, {**STAND_UP, "title": title}))
        for one in ("Stand-up", None, ["Stand-up"]):
            self.refused("meeting 2 is none", said(COUNT, one))
        self.refused("meetings is a list", {**said(), "meetings": None})

    def test_the_second_line_of_a_block_is_no_title(self):
        """That is all that a picture has of a block which is cut off at the upper edge."""
        for title in ("8am, https://meet.example/x", "8am, h...", "8 - 9a...", "8 \u2013 9am",
                      "10:30am, Room 4", "11am \u2013 12pm", "14:00\u2026", "9:00 - 9:30",
                      "8 A.M."):
            with self.subTest(title=title):
                self.refused(f"\"{title}\" is a time and no title",
                             said(COUNT, {**STAND_UP, "title": title}))
        titles = ["7-8 Huskies / Spartans", "1:1", "1:1 with Ada", "2027", "5 a day", "9-10 Year",
                  "10:30 Coffee", "3 am shift", "24", "8D review", "12 apostles, Friday"]
        self.keeps(said(*({**STAND_UP, "title": title} for title in titles)))
        self.assertEqual(sorted(self.titles()["2026-12-28"]), sorted(titles))

    def test_no_meeting_is_there_twice(self):
        """A list beside the grid repeats what stands in it, and the end is what is read worst."""
        for again in (STAND_UP, {**STAND_UP, "end": None}, {**STAND_UP, "title": "STAND-UP "}):
            self.refused("\"Stand-up\" on 2026-12-28 at 09:00 is there twice",
                         said(STAND_UP, COUNT, again))
        self.refused("\"Office closed\" on 2027-01-01 is there twice", said(CLOSED, CLOSED))
        # Python has one object for all texts of one such letter.
        for one in ({**STAND_UP, "title": "A"}, {**CLOSED, "title": "A"}):
            self.refused("\"A\" on 20", said(one, one))
        self.keeps(said(STAND_UP, {**STAND_UP, "begin": "10:00", "end": "10:15"},
                        {**STAND_UP, "title": "Coffee"},
                        {"title": "Stand-up", "day": "2026-12-28", "all_day": True}))
        self.assertEqual(self.titles(), {
            "2026-12-28": ["Stand-up", "Coffee", "Stand-up", "Stand-up"]})

    def test_the_hours_that_the_picture_shows_have_to_be_said(self):
        for change, sentence in (({"from": None}, "from is a time such as 09:30"),
                                 ({"to": "noon"}, "to is a time such as 09:30"),
                                 ({"from": "24:00"}, "from is a time such as 09:30"),
                                 ({"to": "24:30"}, "to is a time such as 09:30"),
                                 ({"to": "9:60"}, "to is a time such as 09:30"),
                                 ({"from": "20:00"}, "from is before to")):
            self.refused(sentence, said(**change))

    def test_what_was_left_out_is_a_list_of_sentences_and_days(self):
        for left_out, sentence in (
                ("nothing", "left_out is a list"), ([{}], "left_out has a sentence"),
                ([{"what": " "}], "left_out has a sentence"),
                ([{"what": "x", "day": "2027-01-04"}], "none of the days that the picture shows")):
            self.refused(sentence, said(left_out=left_out))

    def test_what_was_left_out_can_be_a_text_alone(self):
        self.keeps(said(left_out=["A struck-through entry", {"what": "One more", "day": None}]))
        self.assertEqual(self.week()["left_out"], ["A struck-through entry", "One more"])

    def test_nothing_was_left_out_where_it_is_not_said(self):
        for given in ({**said(), "left_out": None}, {key: value for key, value in said().items()
                                                     if key != "left_out"}):
            self.keeps(given)
            self.assertEqual(self.week()["left_out"], [])

    def test_no_reading_is_endless(self):
        many = [{**STAND_UP, "title": f"Number {number}"}
                for number in range(calendar_weeks.MOST + 1)]
        self.refused("at most", said(*many))
        self.keeps(said(*many[1:]))
        self.refused("at most", said(left_out=["x"] * (calendar_weeks.MOST + 1)))


class WhereItLies(Case):
    """The place of a block on the picture is held against its day and its time."""

    LINES = [{"hour": "08:00", "y": 354.0}, {"hour": "18:00", "y": 909.0}]     # 55.5 for an hour
    COLUMNS = [{"day": "2026-12-28", "x": 60.0}, {"day": "2027-01-03", "x": 840.0}]     # 130 each

    def of(self, *blocks: tuple[str, float | None], **more) -> dict:
        """A reading of meetings on Saturday, each given with its begin and its height."""
        return said(*({"title": f"Match {number}", "day": "2027-01-02", "begin": begin, "top": top}
                      for number, (begin, top) in enumerate(blocks, 1)), **{"lines": self.LINES,
                                                                            **more})

    def on(self, day: str, left: float | None, **more) -> dict:
        """A reading of a meeting at eight on this day, whose block lies so far to the right."""
        return said({"title": "Match", "day": day, "begin": "08:00", "top": 354.0, "left": left},
                    **{"lines": self.LINES, "columns": self.COLUMNS, **more})

    def test_a_time_that_was_counted_on_from_the_block_above(self):
        """Each lasts fifty minutes, and a model took them for an hour each."""
        self.keeps(self.of(("11:00", 520.5), ("11:50", 566.8), ("12:40", 613.0), ("13:30", 659.3)))
        self.assertEqual(len(self.titles()["2027-01-02"]), 4)
        self.refused(
            "\"Match 3\" is said to begin on 2027-01-02 at 13:00, and its block lies on 2027-01-02 "
            "at 12:40; \"Match 4\" is said to begin on 2027-01-02 at 14:00, and its block lies on "
            "2027-01-02 at 13:30. Look at each block",
            self.of(("11:00", 520.5), ("11:50", 566.8), ("13:00", 613.0), ("14:00", 659.3)))
        self.assertEqual(self.week()["picture"], self.now - 60)
        self.assertEqual([one["start"] for one in self.week()["days"][5]["meetings"]], [
            at(f"2027-01-02T{begin}") for begin in ("11:00", "11:50", "12:40", "13:30")])

    def test_a_refusal_names_the_five_minutes_that_fit(self):
        """A model rounds what it is told: from 11:53 it made 11:55, and the meeting was at
        11:50."""
        a_minute = 55.5 / 60
        for minutes, fits in ((232.6, "11:50"), (233.6, "11:50"), (233.8, "11:55"),
                              (238.8, "12:00"), (240.0, "12:00"), (243.6, "12:00")):
            with self.subTest(minutes=minutes):
                self.refused(f"at 10:00, and its block lies on 2027-01-02 at {fits}. Look",
                             self.of(("10:00", 354 + minutes * a_minute)))

    def test_how_far_the_height_and_the_time_may_lie_apart(self):
        """A block lies up to three minutes below its line, and no time five minutes off passes."""
        a_minute = 55.5 / 60
        for minutes in (-1.2, 0, 3, 3.9):
            self.keeps(self.of(("08:00", 354 + minutes * a_minute)))
        for minutes in (-60, -5, -2, -1.4, 4.1, 5, 15):
            self.refused("\"Match 1\" is said to begin on 2027-01-02 at 08:00, and its block lies "
                         "on 2027-01-02 at ", self.of(("08:00", 354 + minutes * a_minute)))

    def test_a_meeting_in_the_next_column(self):
        self.keeps(self.on("2026-12-29", 192.0))
        self.refused("\"Match\" is said to begin on 2026-12-30 at 08:00, and its block lies on "
                     "2026-12-29 at 08:00. Look", self.on("2026-12-30", 192.0))
        self.refused("begin on 2026-12-30 at 09:00, and its block lies on 2026-12-29 at 08:00.",
                     {**self.on("2026-12-30", 192.0), "meetings": [
                         {**self.on("2026-12-30", 192.0)["meetings"][0], "begin": "09:00"}]})

    def test_where_in_its_column_a_block_can_begin(self):
        """A little before it, and anywhere within it where others lie beside it."""
        for left in (178.0, 190.0, 255.0, 306.0):
            self.keeps(self.on("2026-12-29", left))
        for left, day in ((176.0, "2026-12-28"), (308.0, "2026-12-30")):
            self.refused(f"its block lies on {day} at 08:00", self.on("2026-12-29", left))

    def test_a_block_that_the_upper_edge_of_the_grid_can_have_cut_off(self):
        """It is said to begin with the first hour of the picture and lies a little lower. Nobody
        can see when it begins, so no time is named that an agent could take over."""
        cut = {"from": "09:00", "lines": self.LINES}
        self.refused(
            "\"Match 1\" is said to begin on 2027-01-02 at 09:00, and its block lies on "
            "2027-01-02, but lower: leave it out if the upper edge of the grid cuts it off. Look",
            self.of(("09:00", 354.0 + 68 * 55.5 / 60), **cut))
        self.refused("lies on 2027-01-02 at 08:30. Look",
                     self.of(("09:00", 354.0 + 30 * 55.5 / 60), **cut))
        self.refused("lies on 2027-01-02 at 09:10. Look",
                     self.of(("09:05", 354.0 + 70 * 55.5 / 60), **cut))
        self.refused("lies on 2026-12-29 at 08:00. Look",
                     self.on("2026-12-30", 192.0, **{"from": "08:00"}))

    def test_the_unit_and_the_order_of_the_lines_are_free(self):
        for factor in (0.001, 1, 7.5):
            lines = [{**one, "y": one["y"] * factor} for one in reversed(self.LINES)]
            columns = [{**one, "x": one["x"] * factor} for one in reversed(self.COLUMNS)]
            its = {"title": "Match", "day": "2026-12-29", "top": 576 * factor, "left": 190 * factor}
            self.keeps(said({**its, "begin": "12:00"}, lines=lines, columns=columns))
            self.refused("at 12:15, and its block lies on 2026-12-29 at 12:00",
                         said({**its, "begin": "12:15"}, lines=lines, columns=columns))

    def test_no_more_are_named_than_can_be_looked_at(self):
        there = [("09:00", 354.0)] * 5
        for more, says in ((0, " at 08:00. Look"), (2, " at 08:00; and 2 more. Look")):
            refusal = str(self.refused(says, self.of(*there, *there[:more])))
            self.assertEqual(refusal.count("is said to begin"), 5)

    def test_a_place_outside_of_the_picture(self):
        self.refused("lies on 2027-01-02 at 00:00", self.of(("08:00", -900.0)))
        self.refused("lies on 2027-01-02 at 24:00", self.of(("08:00", 1900.0)))
        self.refused("lies on 2026-12-20 at 08:00", self.on("2026-12-28", -900.0))

    def test_what_the_lines_have_to_be(self):
        ten = {"hour": "10:00", "y": 465}
        for lines in ([ten], [ten, ten], [ten, {"hour": "11:00", "y": 465}],
                      [ten, {"hour": "11:00", "y": 400}], [ten, {"hour": "11:00"}],
                      [{"hour": "09:00"}, ten], [ten, {"hour": "10:00", "y": 520}],
                      [ten, {"hour": "11:00", "y": "520"}], [ten, {"hour": "11:00", "y": True}],
                      [ten, {"hour": "11:00", "y": math.nan}], [ten, "11:00"],
                      [*self.LINES, ten], None, "08:00", ten):
            with self.subTest(lines=lines):
                self.refused("lines has two lines of the grid, each with its hour and its y. The "
                             "later one lies further down and has the larger y",
                             self.of(("10:00", 465), lines=lines))
        self.refused("hour in lines is a time", self.of(("10:00", 465), lines=[ten, {"y": 500}]))
        self.keeps(self.of(("10:00", 465), lines=[ten, {"hour": "24:00", "y": 1242}]))

    def test_what_the_columns_have_to_be(self):
        first, last = self.COLUMNS
        for columns in ([first], [first, first], [first, {**last, "x": 60.0}], None,
                        [first, {**last, "x": 10.0}], [first, last, last]):
            with self.subTest(columns=columns):
                self.refused("columns has two lines of the grid, each with its day and its x. The "
                             "later one lies further to the right and has the larger x",
                             self.on("2026-12-28", 60.0, columns=columns))
        self.refused("day in columns is a day such as",
                     self.on("2026-12-28", 60.0, columns=[first, {"day": "Sunday", "x": 840.0}]))

    def test_every_meeting_with_a_time_has_its_place(self):
        for none in (None, "465", True, math.inf, math.nan, 10 ** 400, -(10 ** 7)):
            self.refused("\"Match 2\": top and left are numbers",
                         self.of(("10:00", 465), ("10:00", none)))
            self.refused("\"Match\": top and left are numbers", self.on("2026-12-28", none))

    def test_two_lines_that_lie_almost_at_the_same_place(self):
        """The place that follows from them is farther away than a number can say."""
        lines = [{"hour": "08:00", "y": 0.0}, {"hour": "18:00", "y": 5e-324}]
        self.refused("at 24:00", self.of(("08:00", 10 ** 6), lines=lines))
        self.refused("at 00:00", self.of(("08:00", -(10 ** 6)), lines=lines))
        columns = [{"day": "2026-12-28", "x": 0.0}, {"day": "2027-01-03", "x": 5e-324}]
        for left, day in ((10 ** 6, "9999-12-31"), (-(10 ** 6), "0001-01-01")):
            self.refused(f"lies on {day} at", self.on("2026-12-28", left, columns=columns))

    def test_where_there_is_no_grid_there_is_no_place(self):
        """An entry for a whole day has none, and neither has a list."""
        self.keeps(said(CLOSED, lines=None, columns=None))
        self.keeps(said(lines=None, columns=None))
        whole = {"from": "00:00", "to": "24:00"}
        self.keeps(self.of(("10:00", None), lines=None, columns=None, **whole))
        self.refused("at 08:00. Look", self.of(("10:00", 354.0), **whole))
        self.refused("lines has two lines of the grid",
                     self.of(("10:00", None), lines=None, **{**whole, "to": "23:59"}))


class TheTimesOfAMeeting(Case):
    def only(self, *meetings, **more) -> dict:
        self.keeps(said(*meetings, **more))
        [found] = [one for day in self.week()["days"] for one in day["meetings"]]
        return found

    def test_an_end_that_the_picture_does_not_show_is_not_known(self):
        self.assertIsNone(self.only(REVIEW)["end"])

    def test_midnight_ends_the_day(self):
        for end in ("00:00", "24:00"):
            self.assertEqual(self.only({**PARTY, "end": end, "end_day": None})["end"],
                             at("2027-01-01T00:00"))
        self.assertEqual(self.only({**PARTY, "end": "00:00", "end_day": "2026-12-31"})["end"],
                         at("2027-01-01T00:00"))
        self.assertEqual(self.only({**PARTY, "end": "00:00"})["end"], at("2027-01-01T00:00"))

    def test_an_end_can_lie_past_the_days_and_the_hours_that_are_shown(self):
        self.assertEqual(self.only({**PARTY, "day": "2027-01-03", "end_day": "2027-01-04"}),
                         timed("New Year at the lake", "2027-01-03T19:00", "2027-01-04T01:30"))

    def test_a_time_can_have_one_digit_for_its_hour(self):
        self.assertEqual(self.only({**STAND_UP, "begin": "9:00", "end": " 9:15 "}),
                         timed("Stand-up", "2026-12-28T09:00", "2026-12-28T09:15"))


class WhatThePictureShows(Case):
    """A week view shows some hours of a day, and nothing on it hints at a meeting at another
    one."""

    def seen(self, day: int = 0) -> list[list[int]]:
        return self.week()["days"][day]["seen"]

    def test_each_day_says_which_hours_were_seen(self):
        self.keeps()
        self.assertEqual(self.seen(), [[at("2026-12-28T07:00"), at("2026-12-28T20:00")]])
        self.assertEqual(self.seen(4), [[at("2027-01-01T07:00"), at("2027-01-01T20:00")]])

    def test_a_list_without_a_grid_shows_the_whole_day(self):
        self.keeps(said(**{"from": "00:00", "to": "24:00"}))
        self.assertEqual(self.seen(), [[at("2026-12-28T00:00"), at("2026-12-29T00:00")]])


@contextlib.contextmanager
def this_computer(offset: int):
    """This computer's own clock is so many seconds from UTC."""
    with mock.patch.object(time, "localtime", lambda _: SimpleNamespace(tm_gmtoff=offset)):
        yield


class WhoseClock(Case):
    """The times on a screen are the job's, unless the picture names another clock."""

    @contextlib.contextmanager
    def job_in(self, name: str, **files):
        """The job has the time zone `name`, whose rules are in one of these files."""
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 9)",
                       (name,))
        with zones({name: files["rules"]} if files else {}):
            yield

    def start(self) -> int:
        [found] = [one for day in self.week()["days"] for one in day["meetings"]]
        return found["start"]

    def test_the_job_s_and_not_this_computer_s(self):
        with this_computer(5 * HOUR), self.job_in(NOBODYS_ZONE, rules=zone_file(CASE["none"])):
            self.keeps(said(STAND_UP))
            self.assertEqual((self.start(), self.week()["zone"]),
                             (at("2026-12-28T09:00"), NOBODYS_ZONE))

    def test_this_computer_s_where_the_job_has_none(self):
        self.store.job_settings.change("acme", {"zone": None}, "command")
        with this_computer(5 * HOUR):
            self.keeps(said(STAND_UP))
            self.assertEqual((self.start(), self.week()["zone"]), (at("2026-12-28T04:00"), None))

    def test_nothing_is_read_by_a_clock_whose_rules_are_not_known_here(self):
        with this_computer(HOUR), self.job_in("Nowhere/Town"):
            self.assertEqual(self.refused("does not know the rules of Nowhere/Town",
                                          said(STAND_UP)).status, 409)
            self.keeps({"unreadable": "It is too small."})
            self.keeps(said(STAND_UP, zone="GMT+01"))
            self.assertEqual((self.start(), self.week()["zone"]),
                             (at("2026-12-28T08:00"), "+01:00"))

    def test_the_one_that_the_picture_names(self):
        behind = dataclasses.replace(CASE["none"], before=-12 * HOUR)
        for named, start, kept in (
                ("GMT+01", "08:00", "+01:00"), ("GMT-08", "17:00", "-08:00"),
                ("GMT\u22128", "17:00", "-08:00"), ("UTC+4:30", "04:30", "+04:30"),
                ("+0430", "04:30", "+04:30"), ("-03:30", "12:30", "-03:30"),
                ("gmt +2", "07:00", "+02:00"), (NOBODYS_ZONE, "21:00", NOBODYS_ZONE)):
            with self.subTest(named), zones({NOBODYS_ZONE: zone_file(behind)}):
                self.keeps(said(STAND_UP, zone=named))
                self.assertEqual((self.start(), self.week()["zone"]),
                                 (at(f"2026-12-28T{start}"), kept))

    def test_what_is_seen_of_a_day_by_the_job_s_clock_then(self):
        """Seven to twenty by a clock that is eight hours behind is three in the afternoon to four
        in the morning."""
        self.keeps(said({**STAND_UP, "begin": "19:00", "end": "19:30"}, zone="GMT-08"))
        monday, tuesday = self.week()["days"][:2]
        self.assertEqual(monday["seen"], [[at("2026-12-28T15:00"), at("2026-12-29T00:00")]])
        self.assertEqual(tuesday["seen"], [[at("2026-12-29T00:00"), at("2026-12-29T04:00")],
                                           [at("2026-12-29T15:00"), at("2026-12-30T00:00")]])
        self.assertEqual(self.titles(), {"2026-12-29": ["Stand-up"]})
        self.assertEqual(self.week("2027-01-04")["days"][0]["seen"],
                         [[at("2027-01-04T00:00"), at("2027-01-04T04:00")]])

    def test_two_pictures_of_a_day_each_count_for_the_hours_that_they_show(self):
        """The Sunday of the one week ends on the Monday of the next one by the job's clock. A later
        picture of it says nothing about the afternoon of that Monday."""
        blurred = "a block whose title is too small to read"
        monday = shifted(said({**STAND_UP, "begin": "10:00", "end": "10:15"},
                              {**CLOSED, "day": "2026-12-28"}, zone="GMT-08",
                              left_out=[{"what": blurred, "day": "2026-12-28"}]), 7)
        sunday = said({**COUNT, "day": "2027-01-03", "begin": "17:00", "end": "17:30"},
                      zone="GMT-08")
        for first, second in ((monday, sunday), (sunday, monday)):
            with self.subTest(second=second["days"][0]):
                self.now += HOUR
                self.keeps(first, picture=self.now - 120)
                self.keeps(second, picture=self.now - 60)
                day = self.calendar.day("acme", date(2027, 1, 4))
                self.assertEqual([one["title"] for one in day["meetings"]],
                                 ["Stock count, north", "Stand-up"])
                self.assertEqual(day["seen"], [[at("2027-01-04T00:00"), at("2027-01-04T04:00")],
                                               [at("2027-01-04T15:00"), at("2027-01-05T00:00")]])
                # Of the day itself says the picture that has it in a column.
                its = self.now - (120 if first is monday else 60)
                self.assertEqual(day["picture"], its)
                self.assertEqual([one["title"] for one in day["all_day"]], ["Office closed"])
                self.assertEqual(day["left_out"], [blurred])
                self.assertEqual(
                    [(one["title"], one["start"], one["picture"]) for one in
                     self.calendar.coming("acme", at("2027-01-03T20:00"), sure=True)],
                    [("Stock count, north", at("2027-01-04T01:00"),
                      self.now - (60 if first is monday else 120)),
                     ("Stand-up", at("2027-01-04T18:00"), its)])

    def test_what_two_pictures_of_a_day_show_is_said_as_one(self):
        """One of them shows the Sunday in a week from Monday on, the other one in the next week."""
        on, days = {"day": "2027-01-03"}, [str(date(2027, 1, 3) + timedelta(days=number))
                                           for number in range(7)]
        for first, second in ((("12:00", "18:00"), ("08:00", "14:00")),
                              (("08:00", "18:00"), ("09:00", "10:00"))):
            with self.subTest(first), self.subTest(second):
                self.now += HOUR
                for (begins, ends), shows, meeting in (
                        (first, DAYS, REVIEW), (second, days, STAND_UP)):
                    self.now += 1
                    self.keeps(said({**meeting, **on}, days=shows, **{"from": begins, "to": ends}),
                               picture=self.now)
                day = self.calendar.day("acme", date(2027, 1, 3))
                self.assertEqual(day["seen"], [[at("2027-01-03T08:00"), at("2027-01-03T18:00")]])
                self.assertEqual([one["title"] for one in day["meetings"]],
                                 ["Stand-up", "Review of the count"])

    def test_the_job_s_own_where_it_is_the_same(self):
        for named in ("GMT", "UTC", "GMT+00", "+00:00", "", None):
            self.keeps(said(STAND_UP, zone=named))
            self.assertEqual((self.start(), self.week()["zone"]), (at("2026-12-28T09:00"), "UTC"))

    def test_a_text_that_names_no_clock_is_refused(self):
        for named in ("XYZ", "GMT+15", "+1:75", "Town time", 1, "GMT+"):
            self.refused("zone is an offset such as GMT+01", said(STAND_UP, zone=named))


class WhereTheClocksChange(Case):
    """Made-up clocks, each on the day of its change (`tests.clock_case`)."""

    @contextlib.contextmanager
    def on(self, name: str):
        """The job goes by the clock of this case, and it is the Monday of the week of the change.
        Gives the case, and the day of its change."""
        case = CASE[name]
        day = date.fromisoformat(case.day)
        self.now = case.begins - day.weekday() * DAY + 9 * HOUR
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 9)",
                       (NOBODYS_ZONE,))
        with zones({NOBODYS_ZONE: zone_file(case)}):
            yield case, day

    def of(self, day: date, *meetings, **more) -> dict:
        """A picture of that week which shows every hour, with meetings on this day, and what is
        given back of the day."""
        monday = day - timedelta(days=day.weekday())
        self.keeps(said(*({"day": str(day), **one} for one in meetings), **{
            "days": [str(monday + timedelta(days=number)) for number in range(7)],
            "from": "00:00", "to": "24:00", **more}))
        return self.week(day)["days"][day.weekday()]

    def test_the_times_before_the_change_and_after_it_are_right(self):
        for name in ("forward at 2:00", "back at 3:00", "west of UTC, back at 2:00"):
            with self.subTest(name), self.on(name) as (case, day):
                shown = self.of(day, {"title": "Before", "begin": "00:30", "end": "04:00"},
                                {"title": "After", "begin": "09:00", "end": "10:00"})
                nine = next(one.start for one in case.hours if one.hour == 9)
                self.assertEqual(
                    [(one["title"], one["start"], one["end"]) for one in shown["meetings"]],
                    [("Before", case.begins + HOUR // 2,
                      next(one.start for one in case.hours if one.hour == 4)),
                     ("After", nine, nine + HOUR)])
                self.assertEqual(shown["seen"], [[case.begins, case.ends]])

    def test_a_time_that_comes_twice_is_not_guessed(self):
        """Nobody can tell from a picture which of the two is meant."""
        with self.on("back at 3:00") as (case, day):
            shown = self.of(day, {"title": "Night shift", "begin": "02:30", "end": "04:00"})
            self.assertEqual((shown["meetings"], shown["left_out"]), ([], [
                "\"Night shift\" at 02:30: the clock shows that time twice on this day"]))

    def test_nor_is_one_that_the_day_has_not(self):
        with self.on("forward at 2:00") as (case, day):
            shown = self.of(day, {"title": "Night shift", "begin": "02:30", "end": "04:00"})
            self.assertEqual((shown["meetings"], shown["left_out"]), ([], [
                "\"Night shift\" at 02:30: the clock does not show that time on this day"]))

    def test_an_end_at_such_a_time_is_not_known(self):
        for name in ("forward at 2:00", "back at 3:00"):
            with self.subTest(name), self.on(name) as (case, day):
                [meeting] = self.of(day, {"title": "Early", "begin": "01:00", "end": "02:30"}
                                    )["meetings"]
                self.assertEqual((meeting["start"], meeting["end"]), (case.begins + HOUR, None))

    def test_the_hours_that_are_shown_can_begin_and_end_at_such_a_time(self):
        for name in ("forward at 2:00", "back at 3:00"):
            with self.subTest(name), self.on(name) as (case, day):
                [typed] = [one for one in case.typed if one.time.endswith("02:30")]
                first, last = typed.moments or (typed.read, typed.read)
                self.assertEqual(self.of(day, **{"from": "02:30", "to": "20:00"})["seen"][0][0],
                                 first)
                self.assertEqual(self.of(day, **{"from": "00:00", "to": "02:30"})["seen"][0][1],
                                 last)

    def test_the_offset_in_the_corner_of_such_a_week_is_the_job_s_own_clock(self):
        """The corner names one offset, and the grid goes by the clock with its change."""
        for name in ("forward at 2:00", "back at 3:00"):
            for of in ("before", "after"):
                with self.subTest(name, of=of), self.on(name) as (case, day):
                    offset = getattr(case, of) // 60
                    named = f"GMT+{offset // 60}:{offset % 60:02}"
                    [meeting] = self.of(day, {"title": "Lunch", "begin": "12:00"}, zone=named)[
                        "meetings"]
                    self.assertEqual(meeting["start"],
                                     next(one.start for one in case.hours if one.hour == 12))
                    self.assertEqual(self.week(day)["zone"], NOBODYS_ZONE)


class WhatIsStillToCome(Case):
    def coming(self, now: str, **more) -> list[str]:
        return [one["title"] for one in self.calendar.coming("acme", at(now), **more)]

    def setUp(self):
        super().setUp()
        self.keeps()

    def test_the_meetings_from_now_on_in_the_order_of_time(self):
        self.assertEqual(self.coming("2026-12-28T08:00"), [
            "Stand-up", "Stock count, north", "Review of the count", "New Year at the lake"])
        [first, *_] = self.calendar.coming("acme", at("2026-12-28T08:00"))
        self.assertEqual(first, timed("Stand-up", "2026-12-28T09:00", "2026-12-28T09:15"))

    def test_one_that_goes_on_is_among_them_until_its_end(self):
        self.assertEqual(self.coming("2026-12-28T09:14")[0], "Stand-up")
        self.assertEqual(self.coming("2026-12-28T09:15")[0], "Stock count, north")

    def test_also_after_midnight(self):
        self.assertEqual(self.coming("2027-01-01T01:29"), ["New Year at the lake"])
        self.assertEqual(self.coming("2027-01-01T01:30"), [])

    def test_one_without_a_known_end_for_an_hour(self):
        self.assertEqual(self.coming("2026-12-30T14:59")[0], "Review of the count")
        self.assertEqual(self.coming("2026-12-30T15:00")[0], "New Year at the lake")

    def test_what_stands_for_a_whole_day_is_none_of_them(self):
        self.assertEqual(self.coming("2027-01-01T07:00"), [])

    def test_no_further_than_a_week_ahead(self):
        self.keeps(shifted(said(STAND_UP, {**REVIEW, "day": "2026-12-28"}, COUNT), 7),
                   picture=self.now)
        self.assertEqual(self.coming("2026-12-28T12:00"), [
            "Stock count, north", "Review of the count", "New Year at the lake", "Stand-up"])
        self.assertEqual(self.coming("2026-12-28T12:00", days=0), [])

    def test_a_reading_from_a_week_ago_is_sure_and_an_older_one_is_not(self):
        """What reminds is `sure` alone."""
        picture = at("2026-12-23T19:00")
        self.now = at("2026-12-30T12:00")
        self.keeps(picture=self.now)
        with self.store.transaction() as db:
            db.execute("UPDATE calendar_weeks SET picture = ?", (picture,))
        self.assertEqual(self.coming("2026-12-30T19:00", sure=True), ["New Year at the lake"])
        self.assertEqual(self.coming("2026-12-30T19:01", sure=True), [])
        self.assertEqual(self.coming("2026-12-30T19:01"), ["New Year at the lake"])

    def test_nothing_is_sure_once_the_job_has_another_zone(self):
        """Nobody can tell whether the person has moved, or has set right what was wrong."""
        self.assertEqual(len(self.coming("2026-12-28T12:00", sure=True)), 3)
        with zones({NOBODYS_ZONE: zone_file(CASE["none"])}):
            self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
            self.assertEqual(self.coming("2026-12-28T12:00", sure=True), [])
            self.assertEqual(len(self.coming("2026-12-28T12:00")), 3)
            self.assertIs(self.week()["moved"], True)
            self.keeps(said(COUNT), picture=self.now)
            self.assertEqual(self.coming("2026-12-28T12:00", sure=True), ["Stock count, north"])
            self.assertIs(self.week()["moved"], False)

    def test_what_a_picture_named_the_clock_of_stays_sure(self):
        """By its offset or by its name, also where the job has another zone after that."""
        for number, named in enumerate(("GMT+01", NOBODYS_ZONE)):
            with self.subTest(named), zones({NOBODYS_ZONE: zone_file(CASE["none"])}):
                self.keeps(said(COUNT, zone=named), picture=self.now + number)
                for zone in ("UTC", NOBODYS_ZONE, None):
                    self.store.job_settings.change("acme", {"zone": zone}, "command")
                    self.assertEqual(self.coming("2026-12-28T12:00", sure=True),
                                     ["Stock count, north"], zone)
                    self.assertIs(self.week()["moved"], False)
                self.store.job_settings.change("acme", {"zone": "UTC"}, "command")


class NothingIsChanged(Case):
    def test_what_was_given_is_left_as_it_was(self):
        given = copy.deepcopy(WEEK)
        self.keeps(given)
        self.assertEqual(given, WEEK)

    def test_a_refusal_leaves_the_week_as_it_was(self):
        self.keeps()
        before = self.week()
        self.refused("begin is a time", said(COUNT, {**STAND_UP, "begin": "nine"}),
                     picture=self.now)
        self.assertEqual(self.week(), before)


if __name__ == "__main__":
    unittest.main()
