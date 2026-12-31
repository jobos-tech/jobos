"""The plugin's clock of a job (`jobos.hermes_plugin.clock`), which is made from what the server
answers. Its rules are a copy of those in `jobos.server.clock`, so it is held to the made-up changes
of `clock_changes.json` and, on clocks of this module's own, to the server's clock itself.

A text with an offset is built from numbers. No test asks which zone the machine has that runs
it."""

import os
import tempfile
import time
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from jobos.hermes_plugin import clock as plugin
from jobos.server import clock as server
from jobos.server import timeline
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.test_clock import zone_file

MINUTE, HOUR, DAY = 60, 3600, 86400
NOW = 1773484268.25     # 2026-03-14 10:31:08 UTC
ISO, SECOND = "%Y-%m-%dT%H:%M:%S", "%H:%M:%S"
CASE = {case.name: case for case in CASES}
BACK, FORWARD = CASE["back at 3:00"], CASE["forward at 2:00"]


def answer(*offsets, zone=NOBODYS_ZONE, known=True, now=NOW):
    """What the server answers of the clock of a job."""
    return {"zone": zone, "known": known, "now": now, "offsets": [list(one) for one in offsets]}


def of_case(case, now=NOW):
    """The plugin's clock with the offsets of a case of the file."""
    changes = [] if case.change is None else [(case.change, case.after)]
    return plugin.given("acme", answer((case.begins - 90 * DAY, case.before), *changes, now=now))


def wall(text):
    """The seconds of a date and time as if it were UTC."""
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def as_text(seconds):
    """The date and time that lies so many seconds after the beginning of 1970, as it is typed."""
    return (datetime(1970, 1, 1) + timedelta(seconds=seconds)).isoformat(timespec="minutes")


def own(offset, now=NOW):
    """This computer with a clock that goes by the function `offset`, at the moment `now`. Its zone
    lies in no file, as on Windows."""
    def localtime(seconds):
        return types.SimpleNamespace(tm_gmtoff=offset(seconds))

    return mock.patch.multiple(plugin, LOCALTIME=os.devnull, time=types.SimpleNamespace(
        time=lambda: now, localtime=localtime))


class TheMadeUpChanges(unittest.TestCase):
    """What the file has of each clock, whatever cases it holds."""

    def test_the_clock_gives_the_numbers_of_the_made_up_changes(self):
        for case in CASES:
            by = of_case(case)
            with self.subTest(case=case.name):
                self.assertEqual(by.day(date.fromisoformat(case.day)), (case.begins, case.ends))
                for one in case.typed:
                    self.assertEqual(by.moments(wall(one.time)), list(one.moments))
                    if one.read is not None:
                        self.assertEqual(by.moment(one.time), one.read)
                        continue
                    first, second = (case.written(moment, "%Y-%m-%dT%H:%M")
                                     for moment in one.moments)
                    day, _, at = one.time.partition("T")
                    with self.assertRaises(plugin.Twice) as refused:
                        by.moment(one.time)
                    self.assertEqual(str(refused.exception), (
                        f"{at} comes twice on {day} by acme's clock: write {first} for the first "
                        f"or {second} for the second"))
                    self.assertEqual([by.moment(first), by.moment(second)], list(one.moments))

    def test_a_moment_is_written_as_the_clock_shows_it(self):
        """And with its offset behind it where the clock shows it twice."""
        for case in CASES:
            by, again = of_case(case), max(0, case.before - (case.after or 0)) * bool(case.change)
            change = case.change or case.begins
            for moment in (case.begins, change - again - 1, change - again, change - 1, change,
                           change + again - 1, change + again, case.ends - 0.25):
                shown = case.written(int(moment), ISO)
                if not change - again <= moment < change + again:
                    shown = shown.removesuffix(signed(case.offset(moment)))
                with self.subTest(case=case.name, moment=moment):
                    self.assertEqual(by.written(moment, ISO).replace(" ", ""), shown)


def changed(at, before, after):
    """A clock that goes by the offset `before` until it would show the date and time `at`, and by
    `after` from then on: the moment of the change, and the two offsets."""
    return wall(at) - before, before, after


ODD = 11 * MINUTE
"""Added to an offset, so that it is no place's: those are whole quarters of an hour."""

CLOCKS = {
    "the clocks of the file": [(case.change, case.before, case.after) for case in CASES
                               if case.change is not None],
    "put back over midnight": [
        changed("2026-10-30T00:30", 4 * HOUR + ODD, 3 * HOUR + ODD),
        changed("2026-10-30T01:00", 4 * HOUR + ODD, 2 * HOUR + ODD),
        changed("2026-10-30T00:00", ODD - 3 * HOUR, ODD - 4 * HOUR)],
    "a day that is skipped": [
        changed("2026-12-30T00:00", ODD - 11 * HOUR, ODD + 13 * HOUR),
        changed("2026-12-30T09:00", ODD - 11 * HOUR, ODD + 13 * HOUR)],
    "a day that comes twice": [
        changed("2026-12-30T00:00", ODD + 13 * HOUR, ODD - 11 * HOUR)],
    "changed within an hour": [
        changed("2026-10-30T02:20", 4 * HOUR + ODD, 4 * HOUR + ODD - 30 * MINUTE),
        changed("2026-10-30T02:20", 4 * HOUR + ODD, 4 * HOUR + ODD + 20 * MINUTE),
        changed("2026-10-30T23:50", ODD - 3 * HOUR, ODD - 3 * HOUR + 40 * MINUTE)],
    "as far from UTC as the rules go": [
        changed("2026-10-30T02:00", 14 * HOUR + 44 * MINUTE, 13 * HOUR + 44 * MINUTE),
        changed("2026-10-30T02:00", -13 * HOUR - 44 * MINUTE, -14 * HOUR - 44 * MINUTE)],
}
"""Clocks that are changed once, by what is odd in the change."""


class BesideTheServersClock(unittest.TestCase):
    """The plugin's clock and `jobos.server.clock.Clock` on the same numbers, around each change."""

    SAME = {"at", "date", "day", "moment", "moments", "turns", "written"}
    """The functions that both have. One that both get later has to be held here too."""

    def pairs(self):
        for kind, clocks in CLOCKS.items():
            for change, before, after in clocks:
                with self.subTest(kind=kind, change=change, before=before, after=after):
                    yield change, (
                        plugin.given("acme", answer((change - 90 * DAY, before), (change, after))),
                        server.Clock("acme", NOBODYS_ZONE, True,
                                     lambda moment: before if moment < change else after))

    def test_these_are_the_functions_that_both_have(self):
        both = [{name for name in vars(module.Clock) if not name.startswith("_")
                 and callable(getattr(module.Clock, name))} for module in (plugin, server)]
        self.assertEqual(both[0] & both[1], self.SAME)

    def test_every_quarter_of_an_hour_is_written_the_same(self):
        for change, clocks in self.pairs():
            for moment in range(change - 3 * DAY, change + 3 * DAY, 15 * MINUTE):
                one, other = ((by.at(moment).isoformat(), by.date(moment), by.written(moment),
                               by.written(moment + 0.5, ISO), by.written(moment, SECOND))
                              for by in clocks)
                self.assertEqual(one, other, moment - change)

    def test_every_quarter_of_an_hour_is_read_the_same(self):
        """As a date and time that is typed, and what is refused in the same words."""
        def read(by, text):
            try:
                return by.moment(text), type(by.moment(text))
            except ValueError as error:
                return str(error)

        for change, clocks in self.pairs():
            around = change // DAY * DAY
            refused = 0
            for shown in range(around - 3 * DAY, around + 3 * DAY, 15 * MINUTE):
                text = as_text(shown)
                one, other = ((by.moments(shown), read(by, text), read(by, f"{text}:15"),
                               read(by, f"{text}:15.250"), read(by, f"{text}Z")) for by in clocks)
                self.assertEqual(one, other, text)
                refused += isinstance(one[1], str)
            back = clocks[0].offset(change - 1) - clocks[0].offset(change)
            self.assertEqual(refused, max(0, back) // (15 * MINUTE))

    def test_every_day_begins_and_ends_with_the_same_moments(self):
        for change, clocks in self.pairs():
            for away in range(-3, 4):
                day = date(1970, 1, 1) + timedelta(days=change // DAY + away)
                one, other = (by.day(day) for by in clocks)
                self.assertEqual(one, other, day)

    def test_a_change_within_a_stretch_is_found_at_the_same_moment(self):
        for change, clocks in self.pairs():
            for begins in range(change - 26 * HOUR, change + 2 * HOUR, 15 * MINUTE):
                for ends in (begins + 25 * HOUR, begins + HOUR, change, begins):
                    one, other = (by.turns(begins, ends) for by in clocks)
                    self.assertEqual(one, other)
                    self.assertEqual(one, [change] * (begins < change < ends))

    def test_a_stretch_can_have_more_changes_than_one(self):
        """As a year has, at whose two ends the clock is as far from UTC."""
        there, back = FORWARD.change, BACK.change
        offsets = (there - 90 * DAY, FORWARD.before), (there, FORWARD.after), (back, BACK.after)
        by = plugin.given("acme", answer(*offsets))
        beside = server.Clock("acme", NOBODYS_ZONE, True, by.offset)
        for first, last, found in ((there - 80 * DAY, back + 80 * DAY, [there, back]),
                                   (there + 1, back + 1, [back]), (there - 1, back, [there])):
            with self.subTest(first=first, last=last):
                self.assertEqual((by.turns(first, last), beside.turns(first, last)),
                                 (found, found))


class WhoseClock(unittest.TestCase):
    """What the clock is made of, by what the server answers, and what it says of itself."""

    def test_the_clock_of_a_zone_that_the_server_knows_goes_by_its_numbers(self):
        by = plugin.given("acme", answer((1000, -7200), (2000, 3600), (3000, 0)))
        self.assertEqual((by.said, by.known, by.now),
                         (f"the job's clock, {NOBODYS_ZONE}", True, NOW))
        for moment, offset in ((-5, -7200), (0, -7200), (1000, -7200), (1999.9, -7200),
                               (2000, 3600), (2999, 3600), (3000, 0), (10 ** 9, 0)):
            with self.subTest(moment=moment):
                self.assertEqual(by.offset(moment), offset)
        self.assertEqual(plugin.given("acme", answer((0, 0), zone="UTC")).said,
                         "the job's clock, UTC")

    def test_without_one_it_is_this_computers_and_says_why(self):
        for given, why, now in (
                (answer(zone=None, known=False), "the job has no time zone", NOW),
                (answer(known=False),
                 f"the JobOS server does not know the rules of {NOBODYS_ZONE}", NOW),
                (None, "the JobOS server is older than these tools", NOW + 5)):
            with self.subTest(why=why), own(BACK.offset, now=NOW + 5):
                by = plugin.given("acme", given)
                self.assertEqual((by.said, by.known, by.now),
                                 (f"this computer's clock: {why}", False, now))
                for moment in (BACK.change - 1, BACK.change):
                    self.assertEqual(by.offset(moment), BACK.offset(moment))
                with self.assertRaises(plugin.Twice) as refused:
                    by.moment("2026-10-25T02:30")
                self.assertIn(" comes twice on 2026-10-25 by this computer's clock: write ",
                              str(refused.exception))

    def test_a_moment_of_which_the_system_gives_no_time_has_the_first_offset_that_it_gives(self):
        """Windows gives none for the moments before 1970."""
        for error in (OSError(22, "Invalid argument"), OverflowError("out of range"),
                      ValueError("year is out of range")):
            def offset(seconds):
                if seconds < 0:
                    raise error
                return FORWARD.before + int(seconds > 0)

            with self.subTest(error=error), own(offset):
                by = plugin.given("acme", None)
                self.assertEqual((by.offset(-1), by.offset(0), by.offset(1)),
                                 (FORWARD.before, FORWARD.before, FORWARD.before + 1))

    @unittest.skipUnless(os.name == "posix", "Windows keeps its zone elsewhere")
    def test_its_own_clock_goes_by_the_zone_that_the_computer_has_by_now(self):
        """The process is Hermes's and runs for days. What Python knows of the zone stays as it was
        at the start of that process, for all else that it does."""
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(os.environ), own(lambda seconds: 1234), \
                mock.patch.object(plugin, "LOCALTIME", str(Path(directory, "localtime"))):
            os.environ.pop("TZ", None)
            made = []
            for case in (BACK, FORWARD):
                Path(plugin.LOCALTIME).write_bytes(zone_file(case))
                made.append((case, plugin.given("acme", None)))
            Path(plugin.LOCALTIME).unlink()
            for case, by in made:
                for moment in (0, case.change - 1, case.change, case.change + 0.5):
                    self.assertEqual(by.offset(moment), case.offset(moment))
                self.assertEqual(by.offset(1e18), case.offset(0), "no calendar has it")
            for damaged in (None, b"", b"TZif"):
                if damaged is not None:
                    Path(plugin.LOCALTIME).write_bytes(damaged)
                self.assertEqual(plugin.given("acme", None).offset(NOW), 1234, damaged)
            Path(plugin.LOCALTIME).write_bytes(zone_file(BACK))
            os.environ["TZ"] = "XXX+8"
            self.assertEqual(plugin.given("acme", None).offset(NOW), 1234, "somebody means it")

    def test_this_computers_own_offset_is_what_the_system_says(self):
        by = plugin.given("acme", None)
        for moment in (0, 1773483300, 1782000000.5):
            self.assertEqual(by.offset(moment), time.localtime(moment).tm_gmtoff)
        self.assertLess(abs(by.now - time.time()), 60)


class WhatIsRead(unittest.TestCase):
    """A moment as an argument of a tool has it."""

    def test_a_fraction_makes_an_exact_moment_to_the_thousandth(self):
        """What is written after the third digit is dropped, and `.000` is a fraction as well: the
        picture of an exact moment can be another one than that of its second."""
        by, second = of_case(FORWARD), wall("2026-03-14T10:17:30") - FORWARD.before
        for text, read in (("", second), (".204", second + 0.204), (",5", second + 0.5),
                           (".204999", second + 0.204), (".000", float(second)),
                           (".999999", second + 0.999)):
            with self.subTest(text=text):
                moment = by.moment(f"2026-03-14T10:17:30{text}")
                self.assertEqual((moment, type(moment)), (read, type(read)))

    def test_a_text_that_is_no_date_and_time_is_refused(self):
        by = of_case(FORWARD)
        for text in ("teatime", "", "10:15", "2026-02-30", "1773483300", "2026-03-14T25:00"):
            with self.subTest(text=text), self.assertRaises(ValueError) as refused:
                by.moment(text)
            self.assertNotIsInstance(refused.exception, plugin.Twice)

    def test_a_day_at_either_end_of_the_calendar_is_reckoned_or_refused(self):
        """And raises nothing else, whatever the clock is."""
        for case in (FORWARD, CASE["west of UTC, back at 2:00"]):
            by = of_case(case)
            for day in (date.min, date.max):
                first, last = by.day(day)
                self.assertEqual(last - first, DAY)
                with self.subTest(day=day):
                    try:
                        by.date(first), by.written(last)
                    except ValueError:
                        pass

    def test_a_moment_that_no_calendar_has_is_refused_where_it_is_shown(self):
        by = of_case(FORWARD)
        for seconds in (10 ** 14, -10 ** 14, 1e300):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                by.at(seconds)


class Today(unittest.TestCase):
    def test_it_is_the_date_of_now_by_the_clock(self):
        for case in CASES:
            for now in (case.begins - 0.25, case.begins, case.ends - 0.25, case.ends):
                with self.subTest(case=case.name, now=now):
                    self.assertEqual(of_case(case, now=now).today().isoformat(),
                                     case.written(now, "%Y-%m-%d ").split()[0])

    def test_without_a_zone_it_is_that_of_this_computer(self):
        case = CASE["back at midnight"]
        for now, day in ((case.ends - 1, case.day), (case.ends, "2026-10-30")):
            for given in (None, answer(zone=None, known=False, now=now)):
                with self.subTest(now=now, given=given), own(case.offset, now=now):
                    self.assertEqual(plugin.given("acme", given).today().isoformat(), day)


class Within(unittest.TestCase):
    """The moment of a time without its day, as it stands in front of a line of a transcript."""

    def test_it_is_the_one_moment_between_the_two(self):
        for case in CASES:
            by, first = of_case(case), case.begins + 5 * HOUR
            for moment in (first, first + 41, first + 1800):
                text = by.written(moment, SECOND)
                with self.subTest(case=case.name, text=text):
                    self.assertEqual(by.within(text, first, first + 1800), moment)
                    self.assertIs(type(by.within(text, first, first + 1800)), int)

    def test_a_meeting_can_go_over_midnight(self):
        for case in CASES:
            by = of_case(case)
            for midnight in (case.begins, case.ends):
                for moment in (midnight - 1800, midnight - 1, midnight, midnight + 1799):
                    text = by.written(moment, SECOND)
                    with self.subTest(case=case.name, moment=moment - midnight, text=text):
                        self.assertEqual(by.within(text, midnight - 1800, midnight + 1800), moment)

    def test_a_time_on_a_day_that_the_clock_skips_is_not_one_more(self):
        """It is read as the moment at which the next day has that time."""
        for change, before, after in CLOCKS["a day that is skipped"]:
            by = plugin.given("acme", answer((change - 90 * DAY, before), (change, after)))
            for moment in (change - HOUR, change - 1, change, change + 5 * HOUR):
                text = by.written(moment, SECOND)
                with self.subTest(change=change, moment=moment - change, text=text):
                    self.assertEqual(by.within(text, change - HOUR, change + 6 * HOUR), moment)

    def test_the_offset_behind_a_time_can_put_it_on_another_day(self):
        for name, begins, text in (("forward at 2:00", "2026-03-14T01:00", "{:%H:%M:%S}+00:00"),
                                   ("west of UTC, back at 2:00", "2026-03-14T23:00", "{:%H:%M}Z")):
            by = of_case(CASE[name])
            first = wall(begins) - CASE[name].before
            utc = datetime(1970, 1, 1) + timedelta(seconds=first + 600)
            with self.subTest(case=name):
                self.assertNotEqual(utc.date(), by.date(first))
                self.assertEqual(by.within(text.format(utc), first, first + 1800),
                                 first + 600 - (first + 600) % MINUTE * ("%S" not in text))

    def test_the_second_in_which_the_stretch_begins_is_in_it(self):
        """A line has the whole second of a turn that began after a part of it."""
        by, first = of_case(FORWARD), wall("2026-03-14T10:15") - FORWARD.before
        self.assertEqual(by.within("10:15:00", first + 0.75, first + 60), first)
        self.assertEqual(by.within("10:16:00", first, first + 60), first + 60)

    def test_one_that_does_not_lie_there_is_refused(self):
        by, first = of_case(FORWARD), wall("2026-03-14T10:15") - FORWARD.before
        for text in ("10:14:59", "10:45:01", "22:20", "10:20:00+00:00"):
            with self.subTest(text=text), self.assertRaises(ValueError) as refused:
                by.within(text, first, first + 1800)
            self.assertEqual(str(refused.exception),
                             f"{text} is not between 2026-03-14T10:15:00 and 2026-03-14T10:45:00 "
                             "by acme's clock")

    def test_a_text_that_is_no_time_is_refused(self):
        by, first = of_case(FORWARD), wall("2026-03-14T10:15") - FORWARD.before
        for text in ("teatime", "", "10:20:00 them", "2026-03-14T10:20", "25:00"):
            with self.subTest(text=text), self.assertRaises(ValueError) as refused:
                by.within(text, first, first + 1800)
            self.assertEqual(str(refused.exception), f"{text!r} is not a time like 10:26:41")

    def test_one_that_comes_twice_between_the_two_is_refused_without_its_offset(self):
        for name, minutes in (("back at 3:00", 30), ("back at midnight", 30),
                              ("west of UTC, back at 2:00", 30),
                              ("back by half an hour at 2:00", 10)):
            case = CASE[name]
            by, change = of_case(case), case.change
            again = case.before - case.after
            moments = change - again + minutes * MINUTE, change + minutes * MINUTE
            text, *_ = by.written(moments[0], SECOND).split(" ")
            offsets = [signed(offset) for offset in (case.before, case.after)]
            with self.subTest(case=name):
                with self.assertRaises(plugin.Twice) as refused:
                    by.within(text, change - again, change + again)
                self.assertEqual(str(refused.exception), (
                    f"{text} comes twice on {case.day} by acme's clock: write {text}{offsets[0]} "
                    f"for the first or {text}{offsets[1]} for the second"))
                for moment, offset in zip(moments, offsets):
                    for blank in ("", " "):     # as an argument has it, and a line of a transcript
                        self.assertEqual(
                            by.within(f"{text}{blank}{offset}", change - again, change + again),
                            moment)
                    self.assertIn(offset, by.written(moment, SECOND))
                # Where one of the two alone lies between them, there is no doubt.
                self.assertEqual(by.within(text, change - again, change - 1), moments[0])
                self.assertEqual(by.within(text, change, change + again), moments[1])

    def test_one_that_comes_on_two_days_is_refused(self):
        by, first = of_case(FORWARD), wall("2026-03-14T10:15") - FORWARD.before
        for text in ("10:20:00", "07:20:00+00:00"):
            with self.subTest(text=text), self.assertRaises(ValueError) as refused:
                by.within(text, first, first + 26 * HOUR)
            self.assertEqual(str(refused.exception),
                             f"{text} comes on more than one day between 2026-03-14T10:15:00 and "
                             "2026-03-15T12:15:00")


class AsTheServerReadsIt(unittest.TestCase):
    def test_a_moment_is_the_one_that_the_server_takes_for_its_number(self):
        """`jobos_screen` asks the server with the number that `moment` gives."""
        by = of_case(FORWARD)
        for text in ("2026-03-14T10:17:30", "2026-03-14T10:17:30.204", "2026-03-14T10:17Z"):
            moment = by.moment(text)
            self.assertEqual(timeline.moment(str(moment)), moment)


if __name__ == "__main__":
    unittest.main()
