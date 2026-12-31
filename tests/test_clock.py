"""The clock of a job, held to the made-up changes of `clock_changes.json` (`tests.clock_case`).

A text with an offset is built from the numbers of that file. No test asks which zone the machine
has that runs it."""

import contextlib
import struct
import sys
import tempfile
import time
import unittest
import zoneinfo
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos.server import engines
from jobos.server.clock import Clock, Hour, checked, named, of
from jobos.server.store import Store
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.test_text_cli import clocks_that_change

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
                self.assertEqual(by.date(case.ends), day + timedelta(days=1))
                if case.hours:      # a day that the clock passes over has no moment
                    self.assertEqual((by.date(case.begins), by.date(case.ends - 1)), (day, day))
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

    def test_a_clock_that_is_put_back_over_midnight_shows_an_hour_of_each_day_twice(self):
        """The new day has begun by then, and does not end again. So it has an hour of the day
        before once more, and that day has it with the other offset. Its own evening comes once."""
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
                    Hour(midnight, f"0 {signed(after)}"),
                    *(Hour(midnight + hour * HOUR, str(hour)) for hour in range(1, 24))])
                self.assertEqual(by.date(change), date(2026, 10, 29))
                self.assertEqual(by.hours(date(2026, 10, 29)), [
                    Hour(first - DAY + hour * HOUR, f"{hour} {signed(before)}"
                         if hour in evening else str(hour)) for hour in range(24)])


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

    def test_what_is_written_can_be_typed_again(self):
        """Somebody copies a time from what one command printed into the next one. Python reads an
        offset with one space in front of it, which its manual does not promise."""
        for case in CASES:
            by, change = clock(case.offset), case.change or case.ends
            for moment in (case.begins, change - 1, change):
                for sure in (False, True):
                    with self.subTest(case=case.name, moment=moment, sure=sure):
                        self.assertEqual(by.moment(by.written(moment, sure=sure)), moment)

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


def zone_file(*cases):
    """The clock of a case as a file of a database of time zones (RFC 8536, the first version). Of
    several cases it has the changes of all, one after the other."""
    changes = [case.change for case in cases if case.change is not None]
    offsets = [cases[0].before, *(case.after for case in cases if case.change is not None)]
    return b"".join([
        b"TZif", bytes(16), struct.pack(">6l", 0, 0, 0, len(changes), len(offsets), 4),
        *(struct.pack(">l", change) for change in changes), bytes(range(1, len(offsets))),
        *(struct.pack(">lbb", offset, 0, 0) for offset in offsets), b"-00\0"])


@contextlib.contextmanager
def zones(files):
    """This computer with a database of time zones that has these files, each by its name. Python
    reads them by itself, on every system. A `tzdata` package that is installed stays in reach."""
    with tempfile.TemporaryDirectory() as root:
        for name, content in files.items():
            Path(root, name).parent.mkdir(exist_ok=True)
            Path(root, name).write_bytes(content)
        try:
            zoneinfo.reset_tzpath(to=[root])
            zoneinfo.ZoneInfo.clear_cache()
            yield
        finally:
            zoneinfo.reset_tzpath()
            zoneinfo.ZoneInfo.clear_cache()


@contextlib.contextmanager
def package(files):
    """The package `tzdata` is installed here and has these files, each by its name. Python finds
    them in the way in which it finds those of the real one, which is out of reach meanwhile."""
    def forget():
        return {name: sys.modules.pop(name) for name in list(sys.modules)
                if name.partition(".")[0] == "tzdata"}

    with tempfile.TemporaryDirectory() as root:
        held = Path(root, "tzdata", "zoneinfo")
        for name, content in files.items():
            Path(held, name).parent.mkdir(parents=True, exist_ok=True)
            Path(held, name).write_bytes(content)
        for directory in {held.parent, held, *(Path(held, name).parent for name in files)}:
            Path(directory, "__init__.py").touch()
        Path(held.parent, "zones").write_text("\n".join(files), encoding="utf-8")
        installed = forget()
        try:
            with mock.patch.object(sys, "path", [root, *sys.path]):
                zoneinfo.ZoneInfo.clear_cache()
                yield
        finally:
            zoneinfo.ZoneInfo.clear_cache()
            forget()
            sys.modules.update(installed)


def own_clock(case):
    """This computer's own clock is that of a case, and the system refuses to give a local time
    before 1970, as Windows does."""
    def localtime(seconds):
        if seconds < 0:
            raise OSError(22, "Invalid argument")
        return SimpleNamespace(tm_gmtoff=case.offset(seconds))

    return mock.patch.object(time, "localtime", localtime)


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

    def test_a_name_that_the_system_lacks_and_the_package_has_is_taken(self):
        """Some systems leave the older names of zones out of their database, and a browser can give
        one of those."""
        with zones({"Nowhere/Town": zone_file(FORWARD)}):
            self.refused(checked, "Nowhere/Old_Town")
            with package({"Nowhere/Old_Town": zone_file(FORWARD)}):
                for name in ("Nowhere/Old_Town", "nowhere/old_town"):
                    self.assertEqual(checked(name), ("Nowhere/Old_Town", True))
                self.assertEqual(checked("Nowhere/Town"), ("Nowhere/Town", True))
                self.refused(checked, "Nowhere/Village")

    def test_without_a_database_a_name_is_kept_as_it_was_given_and_its_rules_are_not_known(self):
        with database():
            for name in ("Nowhere/Town", "nowhere/town"):
                self.assertEqual(checked(name), (name, False))
        with database("localtime"):
            self.assertEqual(checked("Nowhere/Town"), ("Nowhere/Town", False))


class TheClockOfAJob(unittest.TestCase):
    MOMENT = 1773483300

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "records.sqlite3")
        self.addCleanup(self.store.close)
        for job in ("acme", "globex"):
            self.store.add_job(job)

    def given(self, zone):
        """The clock of `acme`, whose records have this zone, whatever a command would say of it."""
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 1)",
                       (zone,))
        return of(self.store, "acme")

    def assertGoesByThisComputer(self, by, case):
        """That a clock is the one of `case`, which `own_clock` gave to this computer."""
        self.assertEqual((by.job, by.known), ("acme", False))
        for moment in (self.MOMENT, case.change - 1, case.change):
            self.assertEqual(by.written(moment, sure=True), case.written(moment))

    def test_a_zone_that_is_known_gives_the_numbers_of_its_rules(self):
        for case in CASES:
            with self.subTest(case=case.name), zones({"Nowhere/Town": zone_file(case)}):
                self.store.job_settings.change("acme", {"zone": "nowhere/town"}, "command")
                by, day = of(self.store, "acme"), date.fromisoformat(case.day)
                self.assertEqual((by.job, by.name, by.known), ("acme", "Nowhere/Town", True))
                self.assertEqual((by.day(day), [one.start for one in by.hours(day)]),
                                 ((case.begins, case.ends), [one.start for one in case.hours]))
                for moment in (case.begins, case.ends - 0.5, case.change or 0,
                               (case.change or 1) - 1):
                    self.assertEqual(by.offset(moment), case.offset(moment))
                    self.assertIs(type(by.offset(moment)), int)
                self.assertEqual(by.said(), "Times are acme's clock, Nowhere/Town.")
                self.assertIsNone(by.lacking())
                self.assertIsNone(of(self.store, "globex").name, "another job has another clock")

    def test_utc_needs_no_database(self):
        with own_clock(FORWARD), database(), mock.patch.object(zoneinfo, "ZoneInfo") as asked:
            by = self.given("UTC")
            self.assertEqual((by.name, by.known), ("UTC", True))
            self.assertEqual(by.written(self.MOMENT, sure=True), "2026-03-14 10:15:00 +00:00")
            self.assertEqual(by.said(), "Times are acme's clock, UTC.")
            self.assertIsNone(by.lacking())
        asked.assert_not_called()

    def test_a_zone_has_the_rules_of_the_system_and_those_of_the_package_where_it_lacks_them(self):
        with zones({"Nowhere/Town": zone_file(FORWARD)}), \
                package({"Nowhere/Town": zone_file(BACK), "Nowhere/Old_Town": zone_file(BACK)}):
            for name, case in (("Nowhere/Town", FORWARD), ("Nowhere/Old_Town", BACK)):
                with self.subTest(name=name):
                    by = self.given(name)
                    self.assertEqual((by.known, by.lacking()), (True, None))
                    self.assertEqual([by.offset(case.change - 1), by.offset(case.change)],
                                     [case.before, case.after])

    def test_on_a_system_without_a_database_the_package_is_one(self):
        with own_clock(FORWARD), zones({}), package({"Nowhere/Town": zone_file(BACK)}):
            self.store.job_settings.change("acme", {"zone": "nowhere/town"}, "command")
            by = of(self.store, "acme")
            self.assertEqual((by.name, by.known, by.lacking()), ("Nowhere/Town", True, None))
            self.assertEqual(by.written(BACK.change), BACK.written(BACK.change))
            by = self.given("Nowhere/Village")
            self.assertGoesByThisComputer(by, FORWARD)
            self.assertEqual((by.said(), by.lacking()),
                             ("Times are this computer's clock: its database of time zones does "
                              "not have Nowhere/Village.", None))

    @DATABASE
    def test_a_zone_of_the_system_is_on_the_right_side_of_utc(self):
        """The sign in the name of this zone is the reverse of its offset's."""
        by = self.given(NOBODYS_ZONE)
        behind = int(NOBODYS_ZONE.partition("+")[2])
        self.assertEqual(by.offset(self.MOMENT), -behind * HOUR)
        self.assertEqual(by.at(self.MOMENT).replace(tzinfo=None),
                         datetime(2026, 3, 14, 10, 15) - timedelta(hours=behind))
        self.assertTrue(by.known)

    @unittest.skipUnless(hasattr(time, "tzset"), "this system has no zone for one program alone")
    def test_without_a_zone_it_is_the_clock_that_this_computer_shows(self):
        with clocks_that_change():
            by = of(self.store, "acme")
            for month, hour in ((3, 10), (7, 11)):
                moment = wall(f"2026-{month:02}-14T10:15")
                self.assertEqual(by.written(moment), f"2026-{month:02}-14 {hour}:15:00")
                self.assertEqual(by.at(moment), datetime.fromtimestamp(moment).astimezone())
            self.assertEqual(len(by.turns(wall("2026-01-01"), wall("2027-01-01"))), 2)

    def test_without_a_zone_nothing_is_said_of_the_clock_and_no_database_is_missed(self):
        with own_clock(FORWARD), database():
            for by in (of(self.store, "acme"), self.given("")):
                self.assertIsNone(by.name)
                self.assertGoesByThisComputer(by, FORWARD)
                self.assertEqual((by.said(), by.lacking()), ("", None))

    def test_a_moment_for_which_the_system_has_no_local_time_has_the_offset_of_the_first_that_has(
            self):
        """The offsets that hold fifteen hours before and after a time are looked up for it, and
        for one on the first day of 1970 the first of them lies before that day."""
        with own_clock(FORWARD):
            by = of(self.store, "acme")
            self.assertEqual(by.day(date(1970, 1, 1)), (-FORWARD.before, DAY - FORWARD.before))
            self.assertEqual(by.written(0), shown(FORWARD, 0))
            self.assertEqual(by.moment("1970-01-01T05:00"), 5 * HOUR - FORWARD.before)

    def test_a_zone_that_the_database_does_not_have_leaves_the_job_on_this_computers_clock(self):
        """The records came from another computer, or a file of the database is damaged."""
        files = {"Nowhere/Village": zone_file(BACK), "Nowhere/Damaged": b"TZif",
                 "Nowhere/Empty": b""}
        with own_clock(FORWARD), zones(files):
            for name in ("Nowhere/Town", "Nowhere/Damaged", "Nowhere/Empty", "Nowhere"):
                with self.subTest(name=name):
                    by = self.given(name)
                    self.assertEqual(by.name, name)
                    self.assertGoesByThisComputer(by, FORWARD)
                    self.assertEqual(by.said(), "Times are this computer's clock: its database of "
                                                f"time zones does not have {name}.")
                    self.assertIsNone(by.lacking(), "a package would not help")

    def test_a_zone_name_in_the_records_that_leads_to_another_file_opens_none(self):
        with own_clock(FORWARD), mock.patch.object(zoneinfo, "ZoneInfo") as asked:
            for name in filter(None, OTHER_FILES):
                with self.subTest(name=name):
                    self.assertGoesByThisComputer(self.given(name), FORWARD)
            asked.assert_not_called()

    def test_without_a_database_the_sentence_names_the_line_that_installs_one(self):
        with own_clock(FORWARD), database():
            by = self.given("Nowhere/Town")
            self.assertGoesByThisComputer(by, FORWARD)
            self.assertEqual(by.said(), "Times are this computer's clock: it has no database of "
                                        "time zones and does not know Nowhere/Town.")
            lead = ("This computer has no database of time zones, so JobOS could not check the "
                    "name. The page shows the job's times in it. The commands and the agent go "
                    "by this computer's clock until the package tzdata is installed beside JobOS:")
            line = engines.line_for("tzdata")
            for left_out, before, said in (
                    (None, None, f"{lead} {line}"), ("One.", None, f"{lead}\n\n    {line}\n\nOne."),
                    ("One.", "Two.", f"{lead}\n\n    {line}\n\nOne. Two.")):
                with mock.patch.multiple(engines, _left_out=lambda: left_out,
                                         before_install=lambda: before):
                    self.assertEqual(by.lacking(), said)


if __name__ == "__main__":
    unittest.main()
