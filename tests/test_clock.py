"""The clock of a job, held to the made-up changes of `clock_changes.json` (`tests.clock_case`).

A text with an offset is built from the numbers of that file. No test asks which zone the machine
has that runs it."""

import unittest
import zoneinfo
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from jobos.server.clock import Clock, Hour, checked, named
from tests.clock_case import CASES, NOBODYS_ZONE, signed

HOUR, DAY = 3600, 86400
CASE = {case.name: case for case in CASES}
CHANGED = [case for case in CASES if case.change is not None]
BACK, FORWARD = CASE["back at 3:00"], CASE["forward at 2:00"]

OTHER_FILES = ("../x", "/etc/x", "a//b", "UTC\n", "a" * 65, "", "/", "a/", "a/../b", "a/./b", "a.b",
               "a/b/c/d", "a b", "a\\b", "C:x", "+1", "a\0b", "\u0430")
"""Texts that are no name of a time zone, most of which would lead the look-up to another file."""

DATABASE = unittest.skipUnless(NOBODYS_ZONE in zoneinfo.available_timezones(),
                               "this system has no database of time zones for Python")


def clock(offset, **more):
    """The clock of the job `acme` that goes by a function from a moment to its offset."""
    return Clock(**{"job": "acme", "name": "Nowhere/Town", "known": True, "offset": offset, **more})


def changed(before, at, after):
    """A clock of a test's own: from `at` on, a date and time by the offset `before`, it goes by the
    offset `after`. It, and the moment of the change."""
    change = wall(at) - before
    return clock(lambda moment: before if moment < change else after), change


def wall(text):
    """The seconds of a date and time as if it were UTC."""
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def shown(case, moment, form="%Y-%m-%d %H:%M:%S"):
    """What the clock of a case shows at a moment, without its offset."""
    return case.written(moment, form)[:-len(signed(0))]


class TheMadeUpChanges(unittest.TestCase):
    def test_the_clock_gives_the_numbers_of_the_made_up_changes(self):
        for case in CASES:
            by, day = clock(case.offset), date.fromisoformat(case.day)
            with self.subTest(case=case.name):
                self.assertEqual(by.day(day), (case.begins, case.ends))
                self.assertEqual(by.hours(day), [
                    Hour(one.start, name) for one, name in zip(case.hours, case.names())])
                for one in case.typed:
                    self.assertEqual(by.moments(wall(one.time)), list(one.moments))
                    if one.read is not None:
                        self.assertEqual(by.moment(one.time), one.read)

    def test_the_days_around_a_change_have_their_24_hours_and_follow_each_other(self):
        for case in CASES:
            by, day = clock(case.offset), date.fromisoformat(case.day)
            for away in (-2, 2):
                other = day + timedelta(days=away)
                with self.subTest(case=case.name, away=away):
                    first, last = by.day(other)
                    self.assertEqual(by.hours(other), [
                        Hour(first + hour * HOUR, str(hour)) for hour in range(24)])
                    self.assertEqual(last - first, DAY)
            with self.subTest(case=case.name):
                self.assertEqual(by.day(day - timedelta(days=1))[1], case.begins)
                self.assertEqual(by.day(day + timedelta(days=1))[0], case.ends)

    def test_a_moment_has_the_date_and_the_time_that_the_clock_shows(self):
        for case in CASES:
            by, day = clock(case.offset), date.fromisoformat(case.day)
            with self.subTest(case=case.name):
                self.assertEqual(by.date(case.begins - 1), day - timedelta(days=1))
                self.assertEqual((by.date(case.begins), by.date(case.ends - 1)), (day, day))
                self.assertEqual(by.date(case.ends), day + timedelta(days=1))
                for moment in (case.begins, case.ends - 0.25, case.change or case.begins):
                    at = by.at(moment)
                    self.assertEqual(at.timestamp(), moment)
                    self.assertEqual(at.utcoffset().total_seconds(), case.offset(moment))
                    self.assertEqual(f"{at:%Y-%m-%d %H:%M:%S}", shown(case, moment))

    def test_a_clock_as_far_from_utc_as_any_place_is_read_as_well(self):
        """Places reach a bit further than the clocks of the file do, on both sides."""
        far = 14 * HOUR + FORWARD.before % HOUR
        for before, after in ((far, far - HOUR), (far - HOUR, far),
                              (HOUR - far, -far), (-far, HOUR - far)):
            by, change = changed(before, "2026-10-30T02:00", after)
            back = before > after
            with self.subTest(before=before, after=after):
                self.assertEqual(by.day(date(2026, 10, 30)), (change - 2 * HOUR,
                                                              wall("2026-10-31") - after))
                self.assertEqual(len(by.hours(date(2026, 10, 30))), 25 if back else 23)
                for typed, moments in (("01:00", [change - HOUR, *[change] * back]),
                                       ("01:59", [change - 60, *[change + HOUR - 60] * back]),
                                       ("03:00", [change + 2 * HOUR * back])):
                    self.assertEqual(by.moments(wall(f"2026-10-30T{typed}")), moments)

    def test_the_first_day_of_1970_can_be_shown(self):
        """A stretch without a beginning begins there, and Windows refuses to say what its own clock
        showed on that day."""
        behind = CASE["west of UTC, back at 2:00"]
        for case, day in ((CASE["none"], date(1970, 1, 1)), (behind, date(1969, 12, 31))):
            by = clock(case.offset)
            with self.subTest(case=case.name):
                self.assertEqual(by.date(0), day)
                self.assertEqual(by.at(0).timestamp(), 0)
                self.assertEqual(by.written(0), shown(case, 0))
                self.assertEqual(by.day(date(1970, 1, 1))[0], -case.before)


class WhereTheClockIsPutBack(unittest.TestCase):
    """What the clock shows once more, and what no case of the file has."""

    def test_a_time_that_comes_twice_is_printed_with_its_offset_and_refused_without_one(self):
        for case in CHANGED:
            by, again = clock(case.offset), max(0, case.before - case.after)
            for moment in (case.change - again - 1, case.change - again, case.change - 1,
                           case.change, case.change + again - 1, case.change + again):
                twice = case.change - again <= moment < case.change + again
                with self.subTest(case=case.name, moment=moment):
                    self.assertEqual(by.written(moment),
                                     case.written(moment) if twice else shown(case, moment))
                    self.assertEqual(by.written(moment + 0.5, "%H:%M"),
                                     case.written(moment, "%H:%M ") if twice
                                     else shown(case, moment, "%H:%M"))
            for one in case.typed:
                if len(one.moments) < 2:
                    continue
                first, second = (case.written(moment, "%Y-%m-%dT%H:%M") for moment in one.moments)
                day, _, time = one.time.partition("T")
                with self.subTest(case=case.name, typed=one.time):
                    self.refused(by, one.time, f"{time} comes twice on {day} by acme's clock: "
                                 f"write {first} for the first or {second} for the second")
                    self.assertEqual([by.moment(first), by.moment(second)], list(one.moments))

    def refused(self, by, text, sentence, **more):
        with self.assertRaises(ValueError) as caught:
            by.moment(text, **more)
        self.assertEqual(str(caught.exception), sentence)

    def test_the_refusal_repeats_the_time_as_closely_as_it_was_typed(self):
        by, change = clock(BACK.offset), BACK.change
        for typed, time, form in (
                ("2026-10-25T02:00:15", "02:00:15", "%Y-%m-%dT%H:%M:%S"),
                ("2026-10-25 02:00:15,5", "02:00:15.500", "%Y-%m-%dT%H:%M:%S.500"),
                ("20261025T0200", "02:00", "%Y-%m-%dT%H:%M")):
            seconds = 15 if "15" in time else 0
            first, second = (BACK.written(moment + seconds, form)
                             for moment in (change - HOUR, change))
            with self.subTest(typed=typed):
                self.refused(by, typed, f"{time} comes twice on 2026-10-25 by acme's clock: write "
                             f"{first} for the first or {second} for the second")
                self.assertEqual(by.moment(second), change + float(time[6:] or 0))

    def test_without_a_zone_the_refusal_says_whose_clock_it_is(self):
        first, second = (BACK.written(moment, "%Y-%m-%dT%H:%M")
                         for moment in (BACK.change - HOUR, BACK.change))
        for more in ({"name": None, "known": False}, {"known": False}):
            with self.subTest(more=more):
                self.refused(clock(BACK.offset, **more), "2026-10-25T02:00",
                             "02:00 comes twice on 2026-10-25 by this computer's clock: write "
                             f"{first} for the first or {second} for the second")

    def test_a_day_whose_midnight_comes_twice_begins_with_the_first(self):
        before, after = CASE["back at midnight"].before, CASE["back at midnight"].after
        by, change = changed(before, "2026-10-30T01:00", after)
        first, last = by.day(date(2026, 10, 30))
        self.assertEqual((first, last), (change - HOUR, wall("2026-10-31T00:00") - after))
        self.assertEqual(by.hours(date(2026, 10, 30)), [
            Hour(first, f"0 {signed(before)}"), Hour(change, f"0 {signed(after)}"),
            *(Hour(change + hour * HOUR, str(hour)) for hour in range(1, 24))])
        self.assertEqual(by.day(date(2026, 10, 29)), (first - DAY, first))

    def test_a_clock_that_is_put_back_over_midnight_shows_the_hour_before_in_the_new_day(self):
        """The new day has begun by then, and does not end again. It has two evenings then, that of
        the day before and its own. The day before keeps its 24 hours, and has none of the times
        that are shown a second time."""
        before = BACK.before
        for at, back, evening in (("2026-10-30T00:30", HOUR, {23: 1800}),
                                  ("2026-10-30T01:00", 2 * HOUR, {23: HOUR}),
                                  ("2026-10-30T00:30", 2 * HOUR, {22: 1800, 23: HOUR})):
            after = before - back
            by, change = changed(before, at, after)
            first, last = by.day(date(2026, 10, 30))
            with self.subTest(at=at, back=back):
                self.assertEqual(first, wall("2026-10-30T00:00") - before)
                self.assertEqual(last, wall("2026-10-31T00:00") - after)
                midnight = last - DAY
                self.assertEqual(by.hours(date(2026, 10, 30)), [
                    Hour(first, f"0 {signed(before)}"),
                    *(Hour(first + start, f"{hour} {signed(after)}")
                      for hour, start in evening.items()),
                    *(Hour(midnight + hour * HOUR, f"{hour} {signed(after)}"
                           if hour in {0, *evening} else str(hour)) for hour in range(24))])
                self.assertEqual(by.date(change), date(2026, 10, 29))
                self.assertEqual(by.hours(date(2026, 10, 29)), [
                    Hour(first - DAY + hour * HOUR, str(hour)) for hour in range(24)])


class WhatAPersonTypes(unittest.TestCase):
    def test_a_time_that_the_day_has_not_is_read_by_the_offset_before_and_shown_as_what_it_became(
            self):
        for name, typed, became in (
                ("forward at 2:00", "2026-03-29T02:30", "2026-03-29 03:30:00"),
                ("forward at midnight", "2026-04-24", "2026-04-24 01:00:00"),
                ("forward from 23:30 to 0:30", "2026-05-08T23:45", "2026-05-09 00:45:00"),
                ("forward by half an hour at 2:00", "2026-10-04T02:10", "2026-10-04 02:40:00")):
            by = clock(CASE[name].offset)
            with self.subTest(case=name):
                self.assertEqual(by.moments(wall(typed)), [])
                self.assertEqual(by.moment(typed), wall(typed) - CASE[name].before)
                self.assertEqual(by.written(by.moment(typed)), became)

    def test_a_time_with_an_offset_keeps_it_and_a_number_is_seconds_since_1970(self):
        there = FORWARD.written(1773483300, "%Y-%m-%dT%H:%M")
        for case in (CASE["none"], FORWARD, CASE["west of UTC, back at 2:00"]):
            by = clock(case.offset)
            for text in ("2026-03-14T10:15+00:00", "2026-03-14 10:15:00Z", there, "1773483300"):
                with self.subTest(case=case.name, text=text):
                    self.assertEqual(by.moment(text), 1773483300)
                    self.assertIs(type(by.moment(text)), int)
            self.assertEqual(by.moment("0"), 0)

    def test_a_time_with_thousandths_keeps_them(self):
        """`timeline.frame` gives the very picture of a moment that has a fraction, also `.000`, and
        the one before it for a whole second. So the two have to stay two."""
        by = clock(FORWARD.offset)
        second = wall("2026-03-14T10:17:30") - FORWARD.before
        for text, fraction in (("2026-03-14T10:17:30.250", 0.25), ("2026-03-14T10:17:30,5", 0.5),
                               ("2026-03-14T10:17:30.000", 0.0),
                               ("2026-03-14T10:17:30.12349", 0.123),
                               (FORWARD.written(second, "%Y-%m-%dT%H:%M:%S.250"), 0.25),
                               (f"{second}.25", 0.25), (f"{second}.0", 0.0)):
            with self.subTest(text=text):
                self.assertEqual(by.moment(text), round(second + fraction, 3))
                self.assertIs(type(by.moment(text)), float)
        self.assertIs(type(by.moment("2026-03-14T10:17:30")), int)

    def test_a_text_that_is_no_time_is_refused(self):
        by = clock(FORWARD.offset)
        for text in ("teatime", "", "nan", "1e400", "10:15", "2026-02-30", "2026-03-14T25:00",
                     "2026-03-14T10:15 Nowhere/Town"):
            with self.subTest(text=text), self.assertRaises(ValueError) as caught:
                by.moment(text)
            self.assertEqual(str(caught.exception),
                             f"not a moment: {text} (try 2026-03-14T10:17:30)")

    def test_a_moment_that_no_calendar_has_is_refused_where_it_is_shown(self):
        """A command prints a `ValueError` as one line, and any other error as a traceback."""
        by = clock(FORWARD.offset)
        for seconds in (10 ** 14, -10 ** 14, 1e300):
            for show in (by.at, by.date, by.written):
                with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                    show(seconds)

    def test_where_the_zone_is_not_known_a_sure_time_needs_its_offset(self):
        by = clock(FORWARD.offset, known=False)
        with self.assertRaises(ValueError) as caught:
            by.moment("2026-03-14T10:15", sure=True)
        self.assertEqual(str(caught.exception),
                         "this computer does not know the rules of Nowhere/Town, so a time needs "
                         "its offset here, as in 2026-03-14T10:15+00:00")
        for text in ("2026-03-14T10:15+00:00", "1773483300"):
            self.assertEqual(by.moment(text, sure=True), 1773483300)
        read = wall("2026-03-14T10:15") - FORWARD.before
        self.assertEqual(by.moment("2026-03-14T10:15"), read)
        # The clock of a zone that is known is sure, and so is this computer's own for a job that
        # has no zone.
        for more in ({}, {"name": None, "known": False}):
            by = clock(FORWARD.offset, **more)
            self.assertEqual(by.moment("2026-03-14T10:15", sure=True), read)


class WhatIsWritten(unittest.TestCase):
    def test_with_sure_every_time_has_its_offset(self):
        for case in CASES:
            by = clock(case.offset)
            for moment in (case.begins, case.begins + 12 * HOUR, case.change or case.ends):
                with self.subTest(case=case.name, moment=moment):
                    self.assertEqual(by.written(moment, sure=True), case.written(moment))
                    self.assertEqual(by.written(moment, "%H:%M", sure=True),
                                     case.written(moment, "%H:%M "))

    def test_an_offset_that_is_no_whole_minute_is_written_to_the_second(self):
        """As one was in some places when 1970 began."""
        by = clock(lambda moment: FORWARD.before + 30)
        self.assertEqual(by.written(0, "%S", sure=True), f"30 {signed(FORWARD.before)}:30")


class WhenTheOffsetChanges(unittest.TestCase):
    def test_a_change_within_a_stretch_is_found_to_the_second(self):
        for case in CHANGED:
            by, change = clock(case.offset), case.change
            for first, last, found in (
                    (change - 1, change + 1, [change]), (change - DAY, change + 7, [change]),
                    (change - 400 * DAY, change + 400 * DAY, [change]),
                    # What begins or ends with the change is not cut by it.
                    (change, change + 400 * DAY, []), (change - 400 * DAY, change, []),
                    (change, change, [])):
                with self.subTest(case=case.name, first=first - change, last=last - change):
                    self.assertEqual(by.turns(first, last), found)
        self.assertEqual(clock(CASE["none"].offset).turns(0, 400 * DAY), [])

    def test_all_changes_of_a_year_are_found_in_the_order_of_time(self):
        between = (FORWARD.change + BACK.change) // 2
        by = clock(lambda moment: (FORWARD if moment < between else BACK).offset(moment))
        self.assertEqual((FORWARD.after, BACK.after), (BACK.before, FORWARD.before))
        self.assertEqual(by.turns(wall("2026-01-01"), wall("2027-01-01")),
                         [FORWARD.change, BACK.change])

    def test_two_changes_a_day_and_a_half_apart_are_both_found(self):
        again = FORWARD.change + 36 * HOUR
        by = clock(lambda moment: FORWARD.after if FORWARD.change <= moment < again
                   else FORWARD.before)
        for early in range(0, 36, 5):
            with self.subTest(early=early):
                self.assertEqual(by.turns(FORWARD.change - early * HOUR - 1, again + 7 * DAY),
                                 [FORWARD.change, again])


def database(*names):
    """This computer with a database that has these zones, or with none."""
    return mock.patch.object(zoneinfo, "available_timezones", return_value=set(names))


class TheNameOfAZone(unittest.TestCase):
    def refused(self, ask, name):
        with self.assertRaises(ValueError) as caught:
            ask(name)
        self.assertEqual(str(caught.exception), f"no time zone is called {name}; names look like "
                                                "UTC or Region/City")

    def test_a_zone_name_that_leads_to_another_file_is_refused_before_it_is_looked_up(self):
        with mock.patch.multiple(zoneinfo, ZoneInfo=mock.DEFAULT,
                                 available_timezones=mock.DEFAULT) as looked_up:
            for name in OTHER_FILES:
                with self.subTest(name=name):
                    self.refused(named, name)
                    self.refused(checked, name)
            for one in looked_up.values():
                one.assert_not_called()

    def test_a_name_of_up_to_three_parts_and_64_characters_can_be_one(self):
        for name in ("UTC", "Nowhere/Town", "Nowhere/Old_Town/East-2", "A+1", "a" * 64):
            with self.subTest(name=name):
                self.assertEqual(named(name), name)

    @DATABASE
    def test_every_zone_of_this_system_has_a_name_of_that_form(self):
        for name in zoneinfo.available_timezones():
            self.assertEqual(named(name), name)

    def test_utc_is_known_without_a_database(self):
        for name in ("UTC", "utc"):
            for with_a_database in (database(), database("Nowhere/Town")):
                with self.subTest(name=name), with_a_database:
                    self.assertEqual(checked(name), ("UTC", True))

    def test_a_zone_that_the_database_does_not_have_is_refused(self):
        """Some Pythons count `localtime` among the names. It is what this computer's own clock is
        set to and no zone: no browser knows it, and it would mean another clock elsewhere."""
        with database("Nowhere/Town", "localtime"):
            for name in ("Nowhere/Village", "Nowhere", "localtime", "Localtime"):
                with self.subTest(name=name):
                    self.refused(checked, name)

    def test_a_name_in_other_capitals_is_taken_as_the_database_writes_it(self):
        with database("Nowhere/Town", "UTC"):
            for name in ("Nowhere/Town", "nowhere/town", "NOWHERE/tOWN"):
                with self.subTest(name=name):
                    self.assertEqual(checked(name), ("Nowhere/Town", True))

    @DATABASE
    def test_the_database_that_is_asked_is_that_of_this_system(self):
        for name in (NOBODYS_ZONE, NOBODYS_ZONE.swapcase()):
            self.assertEqual(checked(name), (NOBODYS_ZONE, True))

    def test_without_a_database_a_name_is_kept_as_it_was_given_and_its_rules_are_not_known(self):
        with database():
            for name in ("Nowhere/Town", "nowhere/town"):
                self.assertEqual(checked(name), (name, False))
        with database("localtime"):
            self.assertEqual(checked("Nowhere/Town"), ("Nowhere/Town", False))


if __name__ == "__main__":
    unittest.main()
