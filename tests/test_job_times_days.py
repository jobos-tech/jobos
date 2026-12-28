"""Which records of days a deletion names. The record of a day has the date of a calendar: of the
job's clock, of this computer's from before the job had a time zone, or of another zone's from
before that was changed."""

import contextlib
import unittest

from tests.clock_case import NOBODYS_ZONE
from tests.job_times_case import CASE, FORWARD, HOUR, SAID, TimesCase, this_computer
from tests.care_records_case import P
from tests.test_care_records_commands import Keyboard

WEST = CASE["west of UTC, back at 2:00"]

NOON = 1784030400
"""2026-07-14 12:00 UTC. It is the 14th by every clock of these tests."""

MIDNIGHT = NOON + 11 * HOUR
"""When the 15th begins by the clock of this computer. By that of `FORWARD` it began three hours
before, and by that of `WEST` it begins almost three hours later."""


class TheRecordsOfDays(TimesCase):
    """A record of each day from the 11th to the 18th of July, in this computer's calendar."""

    def setUp(self):
        super().setUp()
        self.at(NOON + 96 * HOUR)
        self.notes = {day: self.written("day", f"The {day}th", day=f"2026-07-{day}")["id"]
                      for day in range(11, 19)}
        computer = this_computer()
        computer.__enter__()
        self.addCleanup(computer.__exit__, None, None, None)

    def named(self, first: int, last: int) -> tuple[list[int], list[int]]:
        """The days whose records the plan for a stretch has: those that it lies in, and those
        around them."""
        found = self.plan(first, last)["plan"]["day_notes"]
        self.assertEqual({note["goes"] for note in found}, {False})
        self.assertEqual({note["near"] for note in found if "near" in note} - {True}, set())
        return tuple([int(note["day"][-2:]) for note in found if ("near" in note) is near]
                     for near in (False, True))

    def set_at(self, moment: float, value: str = NOBODYS_ZONE) -> None:
        """The zone of the job was set at this moment, or cleared then where `value` is empty."""
        with self.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO job_settings VALUES ('acme', 'zone', ?, ?, 1)",
                       (value, moment))

    def left(self) -> list[int]:
        """The days that still have their record."""
        there = {note["id"] for note in self.store.notes.listed("acme")[0]}
        return [day for day, identifier in self.notes.items() if identifier in there]

    def test_a_deletion_lists_the_record_of_each_day_by_both_clocks(self):
        # By the clock of the job it is the next day here, and by this computer's it is not yet.
        evening = MIDNIGHT - HOUR, MIDNIGHT - HOUR + 60
        self.assertEqual(self.named(*evening), ([14], []), "a job without a zone")
        with self.zone(FORWARD):
            self.assertEqual(self.named(*evening), ([14, 15], [13, 16]))
        # And here it is the other way round.
        night = MIDNIGHT + HOUR, MIDNIGHT + HOUR + 60
        with self.zone(WEST):
            self.assertEqual(self.named(*night), ([14, 15], [13, 16]))
            self.assertEqual(self.named(NOON - 48 * HOUR, night[1]), ([12, 13, 14, 15], [11, 16]))

    def test_where_both_clocks_have_the_same_days_no_others_are_listed(self):
        for case in (FORWARD, WEST):
            with self.subTest(case=case.name), self.zone(case):
                self.assertEqual(self.named(NOON, NOON + 60), ([14], []))
                self.assertEqual(self.named(NOON - 24 * HOUR, NOON), ([13, 14], []))

    def test_a_stretch_that_ends_with_a_day_is_not_of_the_next_one(self):
        """By neither of the clocks."""
        with self.zone(FORWARD):
            begins = MIDNIGHT + HOUR - FORWARD.after        # the job's 15th
            for last, days in ((begins, [14]), (begins + 1, [14, 15])):
                self.assertEqual(self.named(NOON, last)[0], days)
        with self.zone(WEST):
            for last, days in ((MIDNIGHT, [14]), (MIDNIGHT + 1, [14, 15])):
                self.assertEqual(self.named(NOON, last)[0], days)

    def test_after_a_change_of_the_zone_it_lists_the_days_around_and_deletes_none_of_them_by_itself(
            self):
        with self.zone(FORWARD):
            for changed, around in ((NOON - 1, []), (NOON, []), (NOON + 1, [13, 15]),
                                    (NOON + 48 * HOUR, [13, 15])):
                for value in (NOBODYS_ZONE, ""):
                    self.set_at(changed, value)
                    with self.subTest(changed=changed - NOON, value=value):
                        self.assertEqual(self.named(NOON, NOON + 60), ([14], around))
            status, out, err = self.deletes("--from", str(NOON), "--to", str(NOON + 60),
                                            "--day-notes", "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertIn(
            "These records of days are deleted:\n"
            f"  {self.notes[14]}  2026-07-14  The 14th\n"
            "These records of the days around it can hold some of that time too, because the "
            "job's time zone was changed since or is not this computer's. One goes with `jobos "
            "server note remove acme ID`:\n"
            f"  {self.notes[13]}  2026-07-13  The 13th\n"
            f"  {self.notes[15]}  2026-07-15  The 15th\n", out)
        self.assertEqual(self.left(), [11, 12, 13, 15, 16, 17, 18])

    def test_day_notes_deletes_the_records_of_the_days_by_both_clocks(self):
        evening = MIDNIGHT - HOUR
        for case, gone in ((None, [14]), (FORWARD, [14, 15])):
            self.doCleanups()
            self.setUp()
            with self.zone(case) if case else contextlib.nullcontext():
                status, _, err = self.deletes("--from", str(evening), "--to", str(evening + 60),
                                              "--day-notes", "--yes")
            with self.subTest(case=case and case.name):
                self.assertEqual((status, err), (0, ""))
                self.assertEqual([day for day in self.notes if day not in self.left()], gone)

    def test_without_day_notes_both_kinds_are_kept_and_each_is_said(self):
        with self.zone(FORWARD):
            self.set_at(NOON + 1)
            _, out, _ = self.deletes("--from", str(NOON), "--to", str(NOON + 60),
                                     keyboard=Keyboard("y"))
        self.assertIn(
            "These records of days may mention that time and are kept. `--day-notes` deletes them "
            f"as well:\n  {self.notes[14]}  2026-07-14  The 14th\n"
            "These records of the days around it can hold ", out)
        self.assertTrue(out.index("days around it") < out.index(SAID))
        self.assertEqual(len(self.left()), 8)

    def test_a_record_around_it_is_listed_where_no_day_of_the_stretch_has_one(self):
        self.store.notes.remove("acme", self.notes[14])
        with self.zone(FORWARD):
            self.set_at(NOON + 1)
            _, out, _ = self.deletes("--from", str(NOON), "--to", str(NOON + 60),
                                     keyboard=Keyboard("n"))
        self.assertNotIn("These records of days", out)
        self.assertIn("These records of the days around it can hold ", out)

    def test_the_request_takes_both_kinds_and_no_other(self):
        with self.zone(FORWARD):
            self.set_at(NOON + 1)
            answer = self.delete(NOON, NOON + 60, day_notes=[self.notes[day]
                                                             for day in (12, 13, 14, 16)])
        self.assertEqual(answer["notes"], 2)
        self.assertEqual({note["day"][-2:]: (note["goes"], note.get("near"))
                          for note in answer["plan"]["day_notes"]},
                         {"13": (True, True), "14": (True, None), "15": (False, True)})
        self.assertEqual(self.left(), [11, 12, 15, 16, 17, 18])

    def test_where_the_rules_of_the_zone_are_not_known_the_days_around_are_listed(self):
        """Nobody can say here which day the job's clock had."""
        with self.zone_that_is_not_known():
            self.assertEqual(self.named(NOON, NOON + 60), ([14], [13, 15]))

    def test_a_meeting_that_loses_sound_is_of_the_day_on_which_it_began_by_either_clock(self):
        """It has begun before midnight, by the one clock or by the other, and the stretch lies
        behind that midnight by both."""
        for case, midnight in ((FORWARD, MIDNIGHT), (WEST, MIDNIGHT + HOUR - WEST.before)):
            self.doCleanups()
            self.setUp()
            start = midnight // P * P - 5 * P
            self.day(self.client, start, "qqqqLLLLqqqq")
            self.watch.once()
            [meeting] = self.store.meetings("acme")
            self.assertTrue(meeting["start"] < midnight < start + 7 * P < meeting["end"])
            with self.subTest(case=case.name), self.zone(case):
                self.assertEqual(self.named(start + 7 * P, start + 7 * P + 60),
                                 ([14, 15], [13, 16]))
                self.assertEqual(self.named(meeting["end"] + P, meeting["end"] + P + 60),
                                 ([15], []))


if __name__ == "__main__":
    unittest.main()
