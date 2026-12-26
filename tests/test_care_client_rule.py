"""Which recordings hold a moment of a stretch that a person deletes."""

import unittest

from jobos import ring
from jobos.server import timeline

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the beginning of a period
FIRST, LAST = T0 + 120, T0 + 180
"""The stretch that is asked for: the third minute after that."""


class TheRule(unittest.TestCase):
    def test_one_that_ended_before_the_first_moment_holds_nothing_of_the_stretch(self):
        """Also where its period reaches into the stretch."""
        self.assertFalse(ring.may_hold(T0, FIRST - 1, FIRST, LAST))

    def test_one_that_ended_in_the_first_second_holds_it(self):
        self.assertTrue(ring.may_hold(T0, FIRST, FIRST, LAST))

    def test_one_that_ended_after_the_first_moment_holds_it(self):
        self.assertTrue(ring.may_hold(T0, FIRST + 1, FIRST, LAST))
        self.assertTrue(ring.may_hold(T0, LAST + 60, FIRST, LAST), "and goes on after the last")

    def test_one_that_begins_at_the_last_moment_holds_nothing_of_the_stretch(self):
        for ended in (LAST + 60, None):
            with self.subTest(ended=ended):
                self.assertFalse(ring.may_hold(LAST, ended, FIRST, LAST))
                self.assertTrue(ring.may_hold(LAST - 1, ended, FIRST, LAST))

    def test_one_without_a_known_end_may_reach_ten_seconds_past_its_period(self):
        """And not a second more."""
        self.assertEqual(ring.LATE_SECONDS, 10)
        reach = T0 + ring.PERIOD + 10
        for start in (T0, T0 + 60, T0 + ring.PERIOD - 1):
            with self.subTest(start=start):
                self.assertTrue(ring.may_hold(start, None, reach, reach + 60))
                self.assertFalse(ring.may_hold(start, None, reach + 1, reach + 60))

    def test_a_known_end_counts_and_not_the_end_of_the_period(self):
        """A recording of one minute that ended before the stretch is kept."""
        self.assertFalse(ring.may_hold(T0, T0 + 60, FIRST, LAST))
        self.assertTrue(ring.may_hold(T0, None, FIRST, LAST))

    def test_a_known_end_past_the_reach_of_the_period_counts_as_well(self):
        late = T0 + ring.PERIOD + 11
        self.assertTrue(ring.may_hold(T0, late, late, late + 60))

    def test_a_recording_ends_as_late_here_as_the_timeline_of_the_server_takes_it_to(self):
        self.assertEqual(ring.LATE_SECONDS, timeline.LATE_SECONDS)


if __name__ == "__main__":
    unittest.main()
