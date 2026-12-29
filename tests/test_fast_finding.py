"""A meeting is looked for while it goes on: when a period of a computer is over, and whether it has
sound before and after that.

The clock stands where a test sets it, and the measurements are made up. A silent period holds
`QUIET` bytes on the side that a computer plays, so a whole one has sound above `ASKED`. What was
there before for periods that are long over is held by `tests/test_server_meetings.py`.
"""

import unittest

from jobos import ring
from jobos.server import meetings
from tests.test_server_meetings import LOUD, QUIET, T0, P, PassCase, quiet_hours, row

ASKED = 270_000
"""Six times the 45,000 bytes of a silent period: a whole period that holds more has sound."""

TALK = 120_000
"""What forty seconds of talk leave in a file of a hundred seconds: more than six times what silence
of that length holds, and less than a whole period is asked for."""


def files(period, *given):
    """The measurements of the sound files of a period. Each is given as the second of the period at
    which it begins, its length and the bytes of its far side: None for a file that could not be
    measured, whose length is not known then either."""
    return [row(period, far=far, near=None if far is None else QUIET, late=begins,
                seconds=None if far is None else seconds) for begins, seconds, far in given]


class OnePeriod(unittest.TestCase):
    """Whether a period has sound, by its files and by the moment at which that is asked."""

    PERIOD = 8
    END = T0 + 9 * P

    def sounds(self, *given, at=0):
        """Whether the period has sound `at` seconds after its end, with these files of it. The
        forty minutes before it were silent."""
        rows = quiet_hours(periods=self.PERIOD) + files(self.PERIOD, *given)
        found = meetings.sounding(rows, self.END + at)
        self.assertIn(found, ([], [T0 // P + self.PERIOD]))
        return bool(found)

    def test_the_two_bounds_of_a_period_that_is_over(self):
        self.assertEqual((ring.LATE_SECONDS, meetings.DELIVERY), (10, 120))

    def test_a_short_file_with_talk_does_not_list_a_meeting_that_the_rest_of_its_period_takes_back(
            self):
        talk, rest = (0, 100.0, TALK), (100, 200.0, 30_000)
        self.assertGreater(TALK, ASKED * 100 / 300, "above what is asked of its own length")
        self.assertFalse(self.sounds(talk, at=-190))
        self.assertFalse(self.sounds(talk, rest, at=5))

    def test_twenty_seconds_of_silence_do_not_take_the_sound_from_a_period_that_had_it(self):
        """Files that follow each other overlap, so the lengths of a period's files can come to
        more than its five minutes."""
        first, silence = (0, 285.0, ASKED + 1), (285, 20.0, 3_000)
        self.assertTrue(self.sounds(first, at=-10))
        self.assertTrue(self.sounds(first, silence, at=8))
        self.assertLess(ASKED + 1 + 3_000, ASKED * 305 / 300, "too few for 305 seconds")

    def test_the_file_that_closes_a_run_is_judged_as_the_whole_period_that_it_is(self):
        """It reaches the end of its period to within ten seconds, so nothing more of the period is
        awaited, and its own length says what silence would have held."""
        self.assertTrue(self.sounds((0, 295.0, 268_000), at=2))
        self.assertTrue(self.sounds((0, 295.0, 265_501), at=2))
        self.assertFalse(self.sounds((0, 295.0, 265_500), at=2))

    def test_the_sound_of_a_period_reaches_its_end_to_within_ten_seconds_and_no_less(self):
        """From the second in the name of its file on. What the file holds would be enough for a
        period that is over, and is too little for one that goes on."""
        for begins, seconds, over in ((0, 290.0, True), (0, 289.9, False), (7, 283.0, True),
                                      (7, 282.9, False), (200, 90.0, True), (200, 89.9, False)):
            with self.subTest(begins=begins, seconds=seconds):
                holds = round(ASKED * seconds / 300) + 100
                self.assertEqual(self.sounds((begins, seconds, holds), at=5), over)

    def test_a_period_is_over_two_minutes_after_its_end_whatever_arrived_of_it(self):
        for at, over in ((-200, False), (0, False), (119.9, False), (120, True), (9999, True)):
            with self.subTest(at=at):
                self.assertEqual(self.sounds((0, 100.0, TALK), at=at), over)

    def test_the_sound_of_a_period_reaches_as_far_as_the_furthest_of_its_files(self):
        """A second file lies within the first, as where a recorder was started beside one."""
        self.assertTrue(self.sounds((0, 295.0, 262_000), (100, 1.0, 6_000), at=2))

    def test_a_file_that_cannot_be_measured_leaves_its_period_to_the_clock(self):
        """The file after the talk brings the period to its end, but nobody can say how far."""
        talk, damaged = (0, 100.0, TALK), (100, 200.0, None)
        for at, sound in ((5, False), (119, False), (120, True)):
            with self.subTest(at=at):
                self.assertEqual(self.sounds(talk, damaged, at=at), sound)
        self.assertTrue(self.sounds((0, 100.0, None), (100, 195.0, 180_000), at=5),
                        "the file that was measured reaches the end")

    def test_without_a_floor_a_period_that_goes_on_has_no_sound_either(self):
        for at in (-10, 500):
            self.assertEqual(meetings.sounding(files(8, (0, 200.0, LOUD)), self.END + at), [])


class WhatIsHeldBack(unittest.TestCase):
    """From where on the measurements do not count as taken into account."""

    def hold(self, now, *given):
        return meetings.found(quiet_hours(periods=8) + list(given), T0 + now)[1]

    def test_the_first_period_that_is_not_over_is_judged_again(self):
        short, unknown, whole = (files(8, given) for given in (
            (30, 100.0, TALK), (30, 100.0, None), (0, 296.0, QUIET)))
        later = files(9, (0, 40.0, 5_000))
        for given, now, hold in ((short, 9 * P + 119, 8 * P), (unknown, 9 * P + 119, 8 * P),
                                 (unknown, 9 * P + 120, None), (whole, 9 * P - 3, None),
                                 (whole + later, 9 * P + 60, 9 * P),
                                 (short + later, 9 * P + 60, 8 * P),
                                 (whole + later, 10 * P + 120, None)):
            with self.subTest(now=now, files=len(given)):
                self.assertEqual(self.hold(now, *given), hold if hold is None else T0 + hold)


class WhatThePageIsTold(PassCase):
    def test_a_file_has_the_word_that_the_pass_has_for_its_period_at_that_moment(self):
        self.hours(self.one, periods=8)
        self.segment(self.one, 8, far=TALK, seconds=100.0)
        for after, word, sound in ((-150, "quiet", []), (119, "quiet", []),
                                   (120, "speech", [T0 // P + 8])):
            with self.subTest(after=after):
                self.now = T0 + 9 * P + after
                self.watch.once()
                spans = meetings.heard(self.store, "acme", T0, T0 + 9 * P)[self.one.id]
                self.assertEqual(spans[-1][2], word)
                self.assertEqual(meetings.sounding(self.store.sound(self.one.id, 0), self.now),
                                 sound)


if __name__ == "__main__":
    unittest.main()
