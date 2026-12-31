"""A time that somebody types without its day (`--from 14:00`, `--at 9:30`): one of today by the
clock that the answer names, and never one that is still to come.
"""

import argparse
import unittest
from datetime import datetime

from jobos.client import cli as client_cli
from jobos.server import cli as server_cli
from jobos.server import clock
from tests.job_times_case import BACK, HOUR, TimesCase, this_computer
from tests.test_care_records_commands import Keyboard

TODAY, YESTERDAY = "2026-03-14", "2026-03-13"


class Asked:
    """What is held of the commands of the server and of that of a recorded computer alike."""

    def whole(self, now="10:21:30", **given):
        """The stretch that the words of a command ask for at this time of today."""
        given = {"last": None, "day": None, "begin": None, "end": None, **given}
        return self.stretch(argparse.Namespace(**given), self.at(f"{TODAY}T{now}"))

    def refused(self, sentence, **given):
        with self.assertRaises(ValueError) as refused:
            self.whole(**given)
        self.assertEqual(str(refused.exception), sentence)

    def test_a_time_alone_is_one_of_today(self):
        for typed, meant in (("10:00", "10:00"), ("9:30", "09:30"), ("09:30:15", "09:30:15"),
                             ("9:30:15.250", "09:30:15"), ("0:00", "00:00"), ("10:21", "10:21")):
            with self.subTest(typed=typed):
                self.assertEqual(self.whole(begin=typed)[0], self.at(f"{TODAY}T{meant}"))
        self.assertEqual(self.whole(begin="9:30", end="10:00"),
                         (self.at(f"{TODAY}T09:30"), self.at(f"{TODAY}T10:00")))

    def test_one_that_is_still_to_come_is_refused_with_the_line_for_yesterday(self):
        for end, line in (({}, ""), ({"end": "14:10"}, f" --to {YESTERDAY}T14:10"),
                          ({"end": f"{TODAY}T09:00"}, f" --to {TODAY}T09:00")):
            with self.subTest(end=end):
                self.refused("14:00 is still to come today. For yesterday type --from "
                             f"{YESTERDAY}T14:00{line}", begin="14:00", **end)
        self.refused("9:00 is still to come today. For yesterday type --from "
                     f"{YESTERDAY}T09:00 --to {YESTERDAY}T09:05",
                     now="08:59:59", begin="9:00", end="9:05")

    def test_the_end_of_a_stretch_is_one_of_the_day_on_which_it_begins(self):
        """Taken for one of today, it could be a day more than is meant, and be deleted."""
        begins, ends = self.at(f"{YESTERDAY}T09:30"), self.at(f"{YESTERDAY}T10:00")
        for begin in (f"{YESTERDAY}T09:30", str(begins)):
            with self.subTest(begin=begin):
                self.assertEqual(self.whole(begin=begin, end="10:00"), (begins, ends))
        for begin in (f"{YESTERDAY}T09:30", "9:30"):
            with self.subTest(begin=begin):
                self.refused("--to has to be later than --from", begin=begin, end="9:00")
        with self.assertRaisesRegex(ValueError, "^11:00 is still to come. Without --to "):
            self.whole(begin="9:30", end="11:00")

    def test_a_time_with_its_day_and_what_is_no_time_are_read_as_before(self):
        self.assertEqual(self.whole(begin=f"{YESTERDAY}T14:00")[0], self.at(f"{YESTERDAY}T14:00"))
        self.assertEqual(self.whole(begin="1000")[0], 1000, "seconds since 1970")
        with self.assertRaisesRegex(ValueError, "in the past"):
            self.whole(begin=f"{TODAY}T14:00")
        for typed in ("25:00", "10:60", "10:0", "at 10:00", "10:00 ", "10.00", ":30"):
            with self.subTest(typed=typed):
                self.refused(f"not a moment: {typed} (try 2026-03-14T10:17:30)", begin=typed)

    def test_a_day_by_its_word(self):
        begins = self.at(f"{TODAY}T00:00")
        self.assertEqual(self.whole(day="yesterday"), (self.at(f"{YESTERDAY}T00:00"), begins))
        self.assertEqual(self.whole(day="today"), self.whole(day=TODAY))
        self.assertEqual(self.whole(day="today")[0], begins)
        for typed in ("tomorrow", "Today", "yesterday ", "noon", ""):
            with self.subTest(typed=typed):
                self.refused(f"not a day: {typed} (try {YESTERDAY})", day=typed)


class OnTheServer(Asked, unittest.TestCase):
    """By the clock of the job."""

    def at(self, text):
        return clock.by_zone("acme", "UTC").moment(text)

    def stretch(self, args, now):
        return server_cli._asked_stretch(args, now, clock.by_zone("acme", "UTC"))


class OnARecordedComputer(Asked, unittest.TestCase):
    """By the clock of that computer."""

    def at(self, text):
        return int(datetime.fromisoformat(text).timestamp())

    def stretch(self, args, now):
        return client_cli._stretch(args, now)


class TheCommands(TimesCase):
    """The job has a clock of its own, and its hours are not those of this computer."""

    def test_a_deletion_names_both_full_times_in_its_question(self):
        ends = BACK.change + 9 * HOUR
        self.at(ends + 90)
        day, time = BACK.written(ends)[:10], BACK.written(ends)[11:16]
        with self.zone(BACK), this_computer():
            _, out, _ = self.deletes("--from", time, keyboard=Keyboard("n"))
            self.assertIn(f" acme from {day} {time}:00 {BACK.written(ends)[-6:]} to ", out)
            later = BACK.written(ends + HOUR)[11:16]
            before = BACK.written(ends - 23 * HOUR)[:10]
            for words in (("delete", "acme", "--from", later, "--yes"),
                          ("activity", "acme", "--from", later),
                          ("frame", "acme", "--at", later)):
                with self.subTest(words=words):
                    self.assertEqual(self.command(*words), (
                        1, "", f"jobos: {later} is still to come today. For yesterday type "
                               f"{words[2]} {before}T{later}\n"))

    def test_a_day_by_its_word_is_one_of_the_jobs_calendar(self):
        """Shortly after midnight there, while it is still the day before elsewhere."""
        self.at((BACK.change // (24 * HOUR) + 3) * 24 * HOUR - 2 * HOUR)
        today, yesterday = (BACK.written(self.now - ago)[:10] for ago in (0, 24 * HOUR))
        with self.zone(BACK), this_computer():
            for command, option in (("activity", "--day"), ("front", "--day"), ("work", "--day"),
                                    ("work", "--week"), ("usage", "--day"), ("reads", "--day"),
                                    ("reads", "--of"), ("calendar", "--week")):
                for word, day in (("today", today), ("yesterday", yesterday)):
                    with self.subTest(command=command, option=option, word=word):
                        said = self.command(command, "acme", option, word)
                        self.assertEqual(said, self.command(command, "acme", option, day))
                        self.assertNotIn("not a day", said[2])
            self.assertEqual(self.command("search", "acme", "lamp", "--day", "yesterday"),
                             self.command("search", "acme", "lamp", "--day", yesterday))
            _, out, _ = self.deletes("--day", "yesterday", keyboard=Keyboard("n"))
            self.assertIn(f" acme from {yesterday} 00:00:00 ", out)

    def test_the_picture_of_a_time_of_today(self):
        """The same as with its day, which nothing is recorded of here."""
        self.at(BACK.change + 9 * HOUR)
        with self.zone(BACK), this_computer():
            time = BACK.written(self.now - HOUR)
            said = self.command("frame", "acme", "--at", time[11:16])
            self.assertEqual(said, self.command("frame", "acme", "--at", time[:16]))
            self.assertNotIn("not a moment", said[2])

    def test_a_time_that_comes_twice_today_is_refused_with_both(self):
        self.at(BACK.change + 9 * HOUR)
        there = [BACK.written(at, "%Y-%m-%dT%H:%M")
                 for at in (BACK.change - 1800, BACK.change + 1800)]
        with self.zone(BACK), this_computer():
            self.assertEqual(self.command("delete", "acme", "--from", there[0][11:16], "--yes")[2],
                             f"jobos: {there[0][11:16]} comes twice on {there[0][:10]} by acme's "
                             f"clock: write {there[0]} for the first or {there[1]} for the second"
                             "\n")


if __name__ == "__main__":
    unittest.main()
