"""The made-up clocks of `clock_changes.json`, held against a count.

The count knows no rule of a clock. It walks the minutes of the three days around a change with the
two offsets of the case alone, writes down what the clock shows in each, and looks there for what
the file says. Nothing of JobOS has a part in it, so that the file can show whether JobOS reckons
rightly."""

import json
import re
import unittest
from datetime import datetime, timedelta, timezone
from itertools import pairwise

from tests import clock_case

MINUTE, HOUR = 60, 3600

KINDS = {
    # the day of the case, the time that the clock would have shown at the change, the time that it
    # shows there instead, and how many hours of the clock the day has, whole or in part
    "none": ("2026-03-14", None, None, 24),
    "forward at 2:00": ("2026-03-29", "2026-03-29T02:00", "2026-03-29T03:00", 23),
    "back at 3:00": ("2026-10-25", "2026-10-25T03:00", "2026-10-25T02:00", 25),
    "west of UTC, back at 2:00": ("2026-11-01", "2026-11-01T02:00", "2026-11-01T01:00", 25),
    "forward at midnight": ("2026-04-24", "2026-04-24T00:00", "2026-04-24T01:00", 23),
    "forward from 23:30 to 0:30": ("2026-05-09", "2026-05-08T23:30", "2026-05-09T00:30", 24),
    "back at midnight": ("2026-10-29", "2026-10-30T00:00", "2026-10-29T23:00", 25),
    "back by half an hour at 2:00": ("2026-04-05", "2026-04-05T02:00", "2026-04-05T01:30", 25),
    "forward by half an hour at 2:00": ("2026-10-04", "2026-10-04T02:00", "2026-10-04T02:30", 24),
    "back from 0:01 to 23:01": ("2026-11-08", "2026-11-08T00:01", "2026-11-07T23:01", 26),
    "forward by a day at midnight": ("2026-07-10", "2026-07-10T00:00", "2026-07-11T00:00", 0),
    "forward at 2:45": ("2026-06-07", "2026-06-07T02:45", "2026-06-07T03:45", 24),
}

TYPED = {
    # how often the clock shows each time that a person types
    "none": {"2026-03-14T10:15": 1},
    "forward at 2:00": {"2026-03-29T02:30": 0},
    "back at 3:00": {"2026-10-25T02:30": 2, "2026-10-25T03:00": 1},
    "back at midnight": {"2026-10-29T23:30": 2},
    "back by half an hour at 2:00": {"2026-04-05T01:15": 1, "2026-04-05T01:45": 2},
    "back from 0:01 to 23:01": {"2026-11-07T23:30": 2, "2026-11-08T00:00": 2,
                                "2026-11-08T00:01": 1},
    "forward by a day at midnight": {"2026-07-10T10:15": 0},
}

AGAIN = {
    # for how many minutes the clock shows the day before once more, after the day has begun
    "back from 0:01 to 23:01": 59,
}


def as_shown(seconds):
    """The date and time that lie so many seconds after the beginning of 1970, as text."""
    return (datetime(1970, 1, 1) + timedelta(seconds=seconds)).isoformat(timespec="minutes")


def as_python_writes(offset):
    """An offset as Python writes it behind a time."""
    zone = timezone(timedelta(seconds=offset))
    return datetime(2026, 3, 14, tzinfo=zone).isoformat()[len("2026-03-14T00:00:00"):]


def walked(case):
    """What the clock of a case shows in each minute of the three days around its change, or around
    the middle of its day where it has none: the moment, and the date and time as text."""
    middle = case.change
    if middle is None:
        middle = int(datetime.fromisoformat(f"{case.day}T12:00+00:00").timestamp())
    return [(moment, as_shown(moment + case.offset(moment)))
            for moment in range(middle - 36 * HOUR, middle + 36 * HOUR, MINUTE)]


def texts(value):
    """Every text in what a JSON file holds, but for the names of its objects."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for one in value.values() if isinstance(value, dict) else value:
            yield from texts(one)


class TheCount(unittest.TestCase):
    """What the file says of each case is what a walk over its minutes finds."""

    def cases(self):
        self.assertEqual([case.name for case in clock_case.CASES], list(KINDS))
        for case in clock_case.CASES:
            with self.subTest(case=case.name):
                yield case, walked(case)

    def test_the_clock_of_each_case_changes_as_its_name_says(self):
        for case, minutes in self.cases():
            day, before, after, hours = KINDS[case.name]
            self.assertEqual((case.day, len(case.hours)), (day, hours))
            self.assertEqual(case.change is None, before is None)
            self.assertEqual(case.after is None, before is None)
            if before is not None:
                shown = dict(minutes)
                would = datetime.fromisoformat(shown[case.change - MINUTE]) + timedelta(minutes=1)
                self.assertEqual(would.isoformat(timespec="minutes"), before)
                self.assertEqual(shown[case.change], after)

    def test_the_day_begins_and_ends_where_the_file_says(self):
        """A day begins with the first minute that shows its date, or a later one where no minute
        shows it, and it ends where the next one begins."""
        for case, minutes in self.cases():
            dates = [(moment, shown[:len(case.day)]) for moment, shown in minutes]
            self.assertEqual(next(moment for moment, day in dates if day >= case.day), case.begins)
            self.assertEqual(next(moment for moment, day in dates if day > case.day), case.ends)
            of_the_day = [moment for moment, day in dates if day == case.day]
            self.assertEqual(len(of_the_day) + AGAIN.get(case.name, 0),
                             (case.ends - case.begins) // MINUTE)
            # The walk began before the day did and went on after it, and no minute out there has
            # its date.
            self.assertLess(minutes[0][0], case.begins)
            self.assertGreater(minutes[-1][0], case.ends)
            self.assertTrue(all(case.begins <= moment < case.ends for moment in of_the_day))

    def test_each_hour_of_the_day_begins_where_the_file_says(self):
        """An hour begins where the clock shows another hour than in the minute before, that of
        another day too, and where the clock is changed. It comes twice where the clock shows it
        before the change and after it."""
        for case, minutes in self.cases():
            hours = [(moment, shown[:len("2026-03-14T00")]) for moment, shown in minutes]
            change = case.change or 0
            twice = ({hour for moment, hour in hours if moment < change} &
                     {hour for moment, hour in hours if moment >= change})
            self.assertEqual([(one.start, one.hour, one.twice) for one in case.hours], [
                (moment, int(hour[len("2026-03-14T"):]), hour in twice)
                for (_, before), (moment, hour) in pairwise(hours)
                if case.begins <= moment < case.ends and (hour != before or moment == change)])

    def test_a_time_that_is_typed_means_the_moments_at_which_the_clock_shows_it(self):
        for case, minutes in self.cases():
            self.assertEqual({one.time: len(one.moments) for one in case.typed},
                             TYPED.get(case.name, {}))
            for one in case.typed:
                moments = [moment for moment, shown in minutes if shown == one.time]
                self.assertEqual(list(one.moments), moments)
                if moments:
                    # One that comes twice is not read at all: which is meant is not known.
                    self.assertEqual(one.read, moments[0] if len(moments) == 1 else None)
                    continue
                # The clock was put forward over it. It is read as if that had not been yet: so
                # many minutes after the last earlier time as it is later than that.
                moment, shown = [each for each in minutes if each[1] < one.time][-1]
                later = datetime.fromisoformat(one.time) - datetime.fromisoformat(shown)
                self.assertEqual(one.read, moment + later.total_seconds())


class TheNumbers(unittest.TestCase):
    def test_no_place_has_an_offset_of_the_file(self):
        """The clock of every place is a whole number of quarters of an hour from UTC. These are
        not, but for the zero of the case without a change, and each is a whole number of minutes,
        as each change is: so the walk by the minute finds everything to the second."""
        for case in clock_case.CASES:
            for offset in (case.before, case.after):
                with self.subTest(case=case.name, offset=offset):
                    if case.change is None:
                        self.assertIn(offset, (0, None))
                    else:
                        self.assertEqual(offset % MINUTE, 0)
                        self.assertNotEqual(offset % (15 * MINUTE), 0)
            self.assertEqual((case.change or 0) % MINUTE, 0)

    def test_the_file_holds_numbers_dates_and_the_names_of_its_cases_and_no_other_text(self):
        for one in texts(json.loads(clock_case.FILE.read_text(encoding="utf-8"))):
            with self.subTest(text=one):
                if one not in KINDS:
                    self.assertRegex(one, re.compile(r"\A\d{4}-\d\d-\d\d(T\d\d:\d\d)?\Z"))


class TheTexts(unittest.TestCase):
    """What a test expects with an offset in it is built from the numbers of the file."""

    def test_an_offset_is_written_as_python_writes_it(self):
        for case in clock_case.CASES:
            for offset in filter(None, (case.before, case.after)):
                with self.subTest(offset=offset):
                    self.assertEqual(clock_case.signed(offset), as_python_writes(offset))
        self.assertEqual(clock_case.signed(0), "+00:00")

    def test_an_hour_that_comes_twice_has_the_offset_of_its_beginning_behind_it(self):
        for case in clock_case.CASES:
            with self.subTest(case=case.name):
                self.assertEqual(case.names(), [
                    f"{one.hour} {as_python_writes(case.offset(one.start))}" if one.twice
                    else f"{one.hour}" for one in case.hours])

    def test_a_moment_is_written_as_the_clock_shows_it_with_its_offset_behind_it(self):
        for case in clock_case.CASES:
            for moment in filter(None, (case.begins, case.change and case.change - 1, case.change)):
                with self.subTest(case=case.name, moment=moment):
                    zone = timezone(timedelta(seconds=case.offset(moment)))
                    at = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=moment)
                    there = at.astimezone(zone)
                    self.assertEqual(case.written(moment, "%Y-%m-%dT%H:%M:%S"), there.isoformat())
                    offset = as_python_writes(case.offset(moment))
                    self.assertEqual(case.written(moment), f"{there:%Y-%m-%d %H:%M:%S} {offset}")


if __name__ == "__main__":
    unittest.main()
