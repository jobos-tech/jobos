"""Which recordings hold a moment of a stretch: the one rule that a deletion goes by
(`jobos.ring.may_hold`)."""

import unittest

from jobos import ring
from jobos.server import timeline

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD


class TheRule(unittest.TestCase):
    def test_a_recording_with_a_known_end_holds_the_second_in_which_it_ended_and_no_later_one(self):
        first, last = T0 + 100, T0 + 200
        for ended, holds in ((first - 1, False), (first, True), (first + 1, True),
                             (last + 50, True)):
            with self.subTest(ended=ended - T0):
                self.assertIs(ring.may_hold(T0, ended, first, last), holds)

    def test_a_recording_that_begins_at_the_last_moment_holds_nothing_of_the_stretch(self):
        first, last = T0 + 100, T0 + 200
        for start, holds in ((last - 1, True), (last, False), (last + 1, False)):
            for ended in (None, last + 60):
                with self.subTest(start=start - T0, ended=ended):
                    self.assertIs(ring.may_hold(start, ended, first, last), holds)

    def test_one_without_a_known_end_may_reach_ten_seconds_past_its_period_and_not_a_second_more(
            self):
        reach = T0 + P + 10
        self.assertIs(ring.may_hold(T0, None, reach, reach + 60), True)
        self.assertIs(ring.may_hold(T0, None, reach + 1, reach + 60), False)
        # The period is the one that it began in, however late in it that was.
        self.assertIs(ring.may_hold(T0 + P - 1, None, reach, reach + 60), True)
        self.assertIs(ring.may_hold(T0 + P - 1, None, reach + 1, reach + 60), False)

    def test_a_stretch_of_one_second_is_that_second_alone(self):
        self.assertIs(ring.may_hold(T0, T0 + 60, T0 + 60, T0 + 61), True)
        self.assertIs(ring.may_hold(T0, T0 + 59, T0 + 60, T0 + 61), False)
        self.assertIs(ring.may_hold(T0 + 60, T0 + 90, T0 + 60, T0 + 61), True)
        self.assertIs(ring.may_hold(T0 + 61, T0 + 90, T0 + 60, T0 + 61), False)

    def test_a_recording_that_ended_in_the_second_in_which_it_began_holds_that_second(self):
        self.assertIs(ring.may_hold(T0, T0, T0, T0 + 1), True)
        self.assertIs(ring.may_hold(T0, T0, T0 + 1, T0 + 2), False)

    def test_the_timeline_goes_by_the_same_seconds(self):
        self.assertEqual((ring.LATE_SECONDS, timeline.LATE_SECONDS), (10, 10))
        last = ring.period_end(T0) + ring.LATE_SECONDS
        self.assertEqual(timeline.reported_end(T0, str(last)), last)
        self.assertIsNone(timeline.reported_end(T0, str(last + 1)),
                          "no end is believed that the rule does not reach")


if __name__ == "__main__":
    unittest.main()
