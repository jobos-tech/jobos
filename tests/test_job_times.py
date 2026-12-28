"""By whose clock the commands of a job print and read its times (`jobos.server.clock`).

Here are the session of a job without a time zone, which has to stay what it was, the moment and the
stretch that a command takes and prints, and with them `jobos server timeline` and `frame`. The
other commands have modules of their own beside this one.
"""

import unittest
from datetime import date
from types import SimpleNamespace
from unittest import mock

from jobos.server import cli as server_cli
from jobos.server import timeline
from jobos.server.clock import by_zone
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.job_times_case import (BACK, CASE, FORWARD, HOUR, OWN, SAID, START, TimesCase,
                                  comes_twice, confirmed, session, shown, this_computer)
from tests.test_clock import changed, clock, own_clock, zone_file, zones

DAY = 24 * HOUR
WEST = CASE["west of UTC, back at 2:00"]


class BeforeAJobHadAZone(TimesCase):
    def test_every_command_of_a_job_without_a_zone_prints_what_it_printed_before(self):
        """But for the offsets in the question of `delete`."""
        self.lay()
        with this_computer():
            for line, printed in session():
                if line.startswith("delete "):
                    printed = confirmed(printed, OWN, said="")
                with self.subTest(line=line):
                    self.assertEqual(self.run_line(line), printed)


class AStretch(unittest.TestCase):
    """`Clock.span`, which writes both ends of a stretch."""

    def test_the_end_has_its_day_where_that_is_another_one_by_the_clock_of_the_job(self):
        for case in CASES:
            by, midnight = clock(case.offset), case.ends
            with self.subTest(case=case.name):
                self.assertEqual(
                    by.span(midnight - 90, midnight - 1),
                    f"{shown(case, midnight - 90)} to {shown(case, midnight - 1, '%H:%M:%S')}")
                self.assertEqual(by.span(midnight - 90, midnight, "%H:%M"),
                                 f"{shown(case, midnight - 90, '%Y-%m-%d %H:%M')} to "
                                 f"{shown(case, midnight, '%Y-%m-%d %H:%M')}")

    def test_an_end_that_comes_twice_has_its_offset_and_with_sure_each_end_has(self):
        by, change = clock(BACK.offset), BACK.change
        first, last = change - HOUR - 60, change - HOUR
        self.assertEqual(by.span(first, last, "%H:%M"),
                         f"{shown(BACK, first, '%Y-%m-%d %H:%M')} to "
                         f"{BACK.written(last, '%H:%M ')}")
        self.assertEqual(by.span(last, change + HOUR, "%H:%M"),
                         f"{BACK.written(last, '%Y-%m-%d %H:%M ')} to "
                         f"{shown(BACK, change + HOUR, '%H:%M')}")
        self.assertEqual(by.span(first, first + 1, sure=True),
                         f"{BACK.written(first)} to {BACK.written(first + 1, '%H:%M:%S ')}")

    def test_one_that_begins_with_1970_can_be_written(self):
        """Where the system refuses to say what its clock showed on that day, as Windows does."""
        with own_clock(FORWARD):
            by = by_zone("acme", None)
            self.assertEqual(by.span(0, START), f"{shown(FORWARD, 0)} to {shown(FORWARD, START)}")


class TheClockByItsZone(unittest.TestCase):
    """`clock.by_zone`, for whoever has the name of a job's zone and not the records."""

    def test_it_is_the_clock_that_the_records_give(self):
        for case in CASES:
            with self.subTest(case=case.name), zones({NOBODYS_ZONE: zone_file(case)}):
                by = by_zone("acme", NOBODYS_ZONE)
                self.assertEqual((by.job, by.name, by.known, f"{by.said()}\n"),
                                 ("acme", NOBODYS_ZONE, True, SAID))
                self.assertEqual(by.day(date.fromisoformat(case.day)), (case.begins, case.ends))

    def test_without_a_name_it_is_the_clock_of_this_computer(self):
        with own_clock(FORWARD):
            by = by_zone("acme", None)
            self.assertEqual((by.job, by.name, by.known, by.said()), ("acme", None, False, ""))
            self.assertEqual(by.written(START, sure=True), FORWARD.written(START))


class ATimeThatComesTwice(unittest.TestCase):
    def test_the_clock_says_of_each_moment_whether_its_time_comes_twice(self):
        for case in CASES:
            by = clock(case.offset)
            for moment in range(case.begins - HOUR, case.ends + HOUR, 60):
                if by.twice(moment) is not comes_twice(case, moment):
                    self.fail(f"{case.name}: {moment}")
            if case.change is not None:
                for away in (-HOUR, -1, 0, HOUR - 1):
                    for part in (0, 0.5):
                        moment = case.change + away + part
                        with self.subTest(case=case.name, moment=moment):
                            self.assertIs(by.twice(moment), comes_twice(case, moment))


class AtTheEndsOfTheCalendar(TimesCase):
    """What lies in the year 1 or in 9999 by UTC, and by the clock before the one or after the
    other. A command prints a `ValueError` as one line, and any other error as a traceback."""

    FIRST, LAST = -62135596800, 253402300799
    """0001-01-01 00:00:00 and 9999-12-31 23:59:59, both UTC."""

    def refusal(self, moment: int) -> str:
        return f"no calendar has a day for the moment {moment}"

    def test_a_moment_that_the_offset_carries_over_an_end_is_refused_with_a_sentence(self):
        for case, last, step, day in (
                (WEST, self.FIRST - WEST.before, -1, date.min),
                (FORWARD, self.LAST - FORWARD.after, 1, date.max)):
            with zones({NOBODYS_ZONE: zone_file(case)}), own_clock(case):
                for by in (clock(case.offset), by_zone("acme", NOBODYS_ZONE),
                           by_zone("acme", None)):
                    with self.subTest(case=case.name, name=by.name, known=by.known):
                        self.assertEqual((by.at(last).timestamp(), by.date(last)), (last, day))
                        for show in (by.at, by.date, by.written):
                            with self.assertRaises(ValueError) as caught:
                                show(last + step)
                            self.assertEqual(str(caught.exception), self.refusal(last + step))

    def test_a_command_that_meets_such_a_moment_ends_with_that_sentence(self):
        """A computer whose clock is wrong names its recordings by it. Windows has no name for one
        of the year 9999, so none is made here."""
        start = self.LAST - 299
        stretch = {"client": self.client.id, "start": start, "end": self.LAST, "video_bytes": 1,
                   "audio_bytes": 0, "video_deleted": False}
        with mock.patch.object(timeline, "stretches", return_value=[stretch]), \
                mock.patch.object(timeline, "frame", return_value=b"a picture"):
            for with_the_clock in (self.zone(FORWARD), own_clock(FORWARD)):
                with with_the_clock:
                    for words in (("timeline", "acme"), ("frame", "acme", "--at", str(start))):
                        with self.subTest(words=words):
                            self.assertEqual(self.command(*words),
                                             (1, "", f"jobos: {self.refusal(start)}\n"))
                    with self.store.transaction() as db:
                        db.execute("DELETE FROM job_settings")
        self.assertEqual(list(self.here.iterdir()), [])


class TheMomentThatIsTyped(unittest.TestCase):
    """The stretch that a command asks for, by the clock of the job (`cli._asked_stretch`)."""

    NOW = START + HOUR

    def stretch(self, by, *words, **more):
        """What these words of a command ask for."""
        asked = dict(last=None, begin=None, day=None, end=None)
        for option, value in zip(words[::2], words[1::2]):
            asked[{"--from": "begin", "--to": "end"}.get(option, option[2:])] = value
        return server_cli._asked_stretch(SimpleNamespace(**asked), self.NOW, by, **more)

    def refused(self, sentence, by, *words, **more):
        with self.assertRaises(ValueError) as caught:
            self.stretch(by, *words, **more)
        self.assertEqual(str(caught.exception), sentence)

    def test_a_moment_is_read_by_the_clock_and_a_day_is_one_of_its_calendar(self):
        for case in CASES:
            by = clock(case.offset)
            self.NOW = case.ends + 7 * HOUR
            today = shown(case, self.NOW, "%Y-%m-%d")
            with self.subTest(case=case.name):
                first, last = case.begins + 6 * HOUR, case.begins + 7 * HOUR
                there = [case.written(at, "%Y-%m-%dT%H:%M:%S") for at in (first, last)]
                plain = [shown(case, at, "%Y-%m-%dT%H:%M:%S") for at in (first, last)]
                for begin, end in (there, plain, (str(first), str(last))):
                    self.assertEqual(self.stretch(by, "--from", begin, "--to", end), (first, last))
                self.assertEqual(self.stretch(by, "--from", plain[0]), (first, self.NOW))
                self.assertEqual(self.stretch(by, "--day", case.day), (case.begins, case.ends))
                self.assertEqual(self.stretch(by, "--day", today), (case.ends, self.NOW))
                self.assertEqual(self.stretch(by, "--last", "90s"), (self.NOW - 90, self.NOW))

    def test_a_day_that_has_not_begun_by_the_clock_is_still_to_come(self):
        """On the computer that runs the command it can have begun, or be over."""
        for case, other in ((FORWARD, WEST), (WEST, FORWARD)):
            by = clock(case.offset)
            self.NOW = case.begins - 1
            with self.subTest(case=case.name), own_clock(other):
                self.refused(f"{case.day} is still to come", by, "--day", case.day)
                self.NOW += 1
                self.assertEqual(self.stretch(by, "--day", case.day), (self.NOW, self.NOW))

    def test_a_day_that_is_none_is_refused_with_yesterday_by_the_clock(self):
        by = clock(FORWARD.offset)
        self.NOW = FORWARD.begins
        self.refused("not a day: noon (try 2026-03-28)", by, "--day", "noon")
        self.NOW -= 1
        self.refused("not a day: noon (try 2026-03-27)", by, "--day", "noon")

    def test_a_time_that_comes_twice_names_no_stretch_without_its_offset(self):
        by, first, last = clock(BACK.offset), BACK.change - HOUR, BACK.change
        self.NOW = last + 5 * HOUR
        there = [BACK.written(at, "%Y-%m-%dT%H:%M") for at in (first, last)]
        typed = there[0][:16]
        sentence = (f"{typed[11:]} comes twice on {typed[:10]} by acme's clock: write {there[0]} "
                    f"for the first or {there[1]} for the second")
        self.refused(sentence, by, "--from", typed)
        self.refused(sentence, by, "--from", there[0], "--to", typed)
        self.assertEqual(self.stretch(by, "--from", there[0], "--to", there[1]), (first, last))

    def test_a_day_whose_midnight_comes_twice_is_not_refused_as_a_time_that_does(self):
        known, change = changed(BACK.before, "2026-10-30T00:30", BACK.after)
        without = clock(known.offset, name=None, known=False)
        self.NOW = change + 9 * HOUR
        for by, more in ((known, {}), (known, {"sure": True}), (without, {}),
                         (without, {"sure": True}), (clock(known.offset, known=False), {})):
            with self.subTest(name=by.name, known=by.known, more=more):
                self.assertEqual(self.stretch(by, "--day", "2026-10-30", **more),
                                 (change - 1800, self.NOW))

    def test_a_stretch_is_one_of_whole_seconds(self):
        by, first = clock(FORWARD.offset), START
        for typed in (shown(FORWARD, first, "%Y-%m-%dT%H:%M:%S"),
                      FORWARD.written(first, "%Y-%m-%dT%H:%M:%S")):
            for fraction in ("", ".000", ".9996", ",5"):
                text = typed[:19] + fraction + typed[19:]
                with self.subTest(text=text):
                    found = self.stretch(by, "--from", text)
                    self.assertEqual(found, (first, self.NOW))
                    self.assertIs(type(found[0]), int)
        for text in (f"{first}.5", f"{first}.000", "teatime", ""):
            self.refused(f"not a moment: {text} (try 2026-03-14T10:17:30)", by, "--from", text)

    def test_where_the_zone_is_not_known_a_sure_stretch_needs_an_offset_or_no_time_at_all(self):
        by = clock(FORWARD.offset, known=False)
        lacks = (f"this computer does not know the rules of {by.name}, so a time needs its offset "
                 "here, as in 2026-03-14T10:15+00:00")
        self.NOW = START + 90 * DAY
        for words in (("--day", "2026-07-14"), ("--day", "20260714"), ("--day", "2026-W29-2"),
                      ("--day", "2050-01-01"), ("--from", "2026-07-14T10:15"),
                      ("--from", "2026-07-14"), ("--from", str(START), "--to", "2026-07-14T10:20")):
            with self.subTest(words=words):
                self.refused(lacks, by, *words, sure=True)
        for words in (("--day", "2026-07-14"), ("--from", "2026-07-14T10:15")):
            with self.subTest(words=words):
                # A command that only reads goes on by the clock that there is, and so does one that
                # deletes where the job has no zone.
                there = self.stretch(by, *words)
                self.assertEqual(self.stretch(clock(FORWARD.offset, known=False, name=None), *words,
                                              sure=True), there)
        for words, first in ((("--last", "90s"), self.NOW - 90),
                             (("--from", "2026-07-14T10:15+00:00"), START),
                             (("--from", str(START)), START)):
            with self.subTest(words=words):
                self.assertEqual(self.stretch(by, *words, sure=True), (first, self.NOW))


class TheTimelineAndAPicture(TimesCase):
    """`jobos server timeline` and `frame` of a job that has a time zone, on a computer with another
    clock."""

    def test_they_print_the_times_of_the_job_and_say_so_last(self):
        self.goes_by_the_clock_of_the_job("timeline", "frame")

    def test_where_the_zone_is_not_known_they_go_on_by_this_computers_clock_and_say_so(self):
        self.goes_on_by_this_computers_clock("timeline", "frame")

    def test_what_is_printed_for_a_program_stays_seconds_since_1970(self):
        self.prints_the_same_for_a_program("timeline acme")

    def test_where_nothing_is_recorded_nothing_is_said_of_a_clock(self):
        with self.zone(FORWARD):
            self.assertEqual(self.run_line("timeline acme"), "Nothing is recorded for acme yet.\n")

    def test_a_time_that_comes_twice_is_refused_without_its_offset(self):
        first, second = BACK.change - 900, BACK.change + 2700
        self.recorded(first, second + 60)
        there = [BACK.written(at, "%Y-%m-%dT%H:%M") for at in (first, second)]
        typed = there[0][:16]
        with self.zone(BACK), this_computer():
            self.assertEqual(self.run_line(f"frame acme --at {typed}"), (
                f"jobos: {typed[11:]} comes twice on {typed[:10]} by acme's clock: write "
                f"{there[0]} for the first or {there[1]} for the second\n"))
            self.assertEqual(self.asked, [])
            for one in there:
                self.run_line(f"frame acme --at {one}")
            self.assertEqual(self.asked, [first, second])

    def test_a_computer_whose_own_clock_shows_a_time_twice_says_which_is_meant_as_well(self):
        """A job without a zone goes by it."""
        first = BACK.change - 900
        self.recorded(first, first + 60)
        typed = BACK.written(first, "%Y-%m-%dT%H:%M")[:16]
        with own_clock(BACK):
            self.assertIn(f"jobos: {typed[11:]} comes twice on {typed[:10]} by this computer's "
                          "clock: write ", self.run_line(f"frame acme --at {typed}"))
            for line in (f"frame acme --at {first}", "timeline acme"):
                printed = self.run_line(line)
                self.assertIn(signed(BACK.before), printed)
                self.assertEqual(printed.count("\n"), 1, "nothing is said of whose clock it is")

    def test_a_time_that_the_day_has_not_is_read_by_the_offset_before_and_shown_as_what_it_became(
            self):
        [one] = [one for one in FORWARD.typed if not one.moments]
        self.recorded(FORWARD.change, FORWARD.change + HOUR)
        with self.zone(FORWARD), this_computer():
            self.assertEqual(self.run_line(f"frame acme --at {one.time}"), (
                f"acme-{shown(FORWARD, one.read, '%Y%m%dT%H%M%S')}.jpg  "
                f"({shown(FORWARD, one.read)})\n{SAID}"))
        self.assertEqual(self.asked, [one.read])
        self.assertNotIn(one.time[11:], shown(FORWARD, one.read))

    def test_the_picture_of_a_time_that_comes_twice_has_the_offset_in_its_name(self):
        """A file of the same name is replaced without a word."""
        times = (BACK.change - 1800, BACK.change + 1800)
        self.recorded(times[0], times[1] + 60)
        names = []
        with self.zone(BACK), this_computer():
            for at in times:
                for fraction in ("", ".000", ".204"):
                    offset = signed(BACK.offset(at)).replace(":", "")
                    second = BACK.written(at, "%Y%m%dT%H%M%S")[:15]
                    names.append(f"acme-{second}{fraction}{offset}.jpg")
                    with self.subTest(name=names[-1]):
                        self.assertEqual(self.run_line(f"frame acme --at {at}{fraction}"),
                                         f"{names[-1]}  ({BACK.written(at)})\n{SAID}")
        self.assertEqual(sorted(path.name for path in self.here.iterdir()), sorted(names))
        self.assertEqual(len(set(names)), 6)

    def test_a_frame_of_a_moment_with_thousandths_is_asked_for_with_them(self):
        at = START + 150
        self.recorded(START, START + 300)
        with self.zone(FORWARD), this_computer():
            for typed, asked in ((shown(FORWARD, at, "%Y-%m-%dT%H:%M:%S.204"), at + 0.204),
                                 (shown(FORWARD, at, "%Y-%m-%dT%H:%M:%S.000"), float(at)),
                                 (FORWARD.written(at, "%Y-%m-%dT%H:%M:%S.204"), at + 0.204),
                                 (f"{at}.204", at + 0.204),
                                 (shown(FORWARD, at, "%Y-%m-%dT%H:%M:%S"), at), (str(at), at)):
                with self.subTest(typed=typed):
                    self.run_line(f"frame acme --at {typed}")
                    self.assertEqual(self.asked[-1:], [asked])
                    self.assertIs(type(self.asked[-1]), type(asked))

    def test_the_help_says_whose_time_it_takes(self):
        said = " ".join(self.command("frame", "--help")[1].split())
        self.assertIn("in the job's time, or with an offset as in 2026-03-14T10:17+00:00", said)
        self.assertNotIn("computer's time", said)


if __name__ == "__main__":
    unittest.main()
