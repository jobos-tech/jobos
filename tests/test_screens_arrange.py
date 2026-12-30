"""How several screens lie in one picture, which of them are recorded, and what a person is told of
that. No screen of this computer is asked for."""

import itertools
import random
import unittest

from jobos.client.recorder import screens
from jobos.client.recorder.screens import ALL, MAIN, Screen, arrange

MUCH = 100_000, 100_000


def screen(left, top, width, height, size=None, main=False):
    return Screen((left, top, width, height), size or (width, height), main)


FULL_HD = screen(0, 0, 1920, 1080, main=True)
ON_THE_RIGHT = screen(1920, 0, 1920, 1080)


class Beside(unittest.TestCase):
    def lie(self, *given, most=MUCH):
        found = arrange(given, most)
        return found.size, list(found.places)

    def test_one_screen_is_the_whole_picture(self):
        self.assertEqual(self.lie(FULL_HD), ((1920, 1080), [(0, 0, 1920, 1080)]))
        self.assertEqual(self.lie(screen(0, 0, 1367, 769)), ((1366, 768), [(0, 0, 1366, 768)]))

    def test_without_a_screen_there_is_no_picture(self):
        self.assertEqual(self.lie(), ((0, 0), []))

    def test_two_screens_beside_each_other_lie_beside_each_other(self):
        self.assertEqual(self.lie(FULL_HD, ON_THE_RIGHT),
                         ((3840, 1080), [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]))

    def test_they_go_from_left_to_right_whatever_the_order_in_which_they_are_named(self):
        """The place of each is given in the order in which they came."""
        on_the_left = screen(-1280, 0, 1280, 1024)
        self.assertEqual(self.lie(FULL_HD, on_the_left),
                         ((3200, 1080), [(1280, 0, 1920, 1080), (0, 0, 1280, 1024)]))

    def test_their_upper_edges_are_at_the_top_and_no_gap_is_between_them(self):
        """However far the person has moved one of them down."""
        self.assertEqual(self.lie(FULL_HD, screen(1920, 700, 1280, 1024)),
                         ((3200, 1080), [(0, 0, 1920, 1080), (1920, 0, 1280, 1024)]))

    def test_a_screen_above_the_other_lies_above_it(self):
        above = screen(200, -1440, 2560, 1440)
        self.assertEqual(self.lie(FULL_HD, above),
                         ((2560, 2520), [(0, 1440, 1920, 1080), (0, 0, 2560, 1440)]))

    def test_one_that_shares_a_single_column_with_the_other_is_above_it(self):
        self.assertEqual(self.lie(FULL_HD, screen(1919, 1080, 800, 600))[0], (1920, 1680))

    def test_two_that_touch_at_a_corner_lie_beside_each_other(self):
        self.assertEqual(self.lie(FULL_HD, screen(1920, 1080, 800, 600)),
                         ((2720, 1080), [(0, 0, 1920, 1080), (1920, 0, 800, 600)]))

    def test_three_in_a_column_lie_in_a_column(self):
        self.assertEqual(
            self.lie(screen(0, 0, 100, 50), screen(10, 50, 100, 60), screen(20, -40, 100, 40)),
            ((100, 150), [(0, 40, 100, 50), (0, 90, 100, 60), (0, 0, 100, 40)]))

    def test_three_that_do_both_lie_in_a_row_by_their_left_edges(self):
        self.assertEqual(
            self.lie(screen(0, 0, 100, 50), screen(-20, 50, 100, 60), screen(100, 0, 80, 40)),
            ((280, 60), [(100, 0, 100, 50), (0, 0, 100, 60), (200, 0, 80, 40)]))

    def test_a_screen_counts_with_the_size_in_which_it_is_recorded(self):
        """Its place goes by what the system says, which can count in points."""
        self.assertEqual(
            self.lie(screen(0, 0, 1512, 982, size=(2560, 1662)), screen(1512, 0, 1920, 1080)),
            ((4480, 1662), [(0, 0, 2560, 1662), (2560, 0, 1920, 1080)]))

    def test_a_picture_that_is_too_large_is_made_smaller_by_one_factor(self):
        for most, size, places in (
                ((1920, 4000), (1920, 540), [(0, 0, 960, 540), (960, 0, 960, 540)]),
                ((9999, 270), (960, 270), [(0, 0, 480, 270), (480, 0, 480, 270)]),
                ((3839, 1080), (3836, 1078), [(0, 0, 1918, 1078), (1918, 0, 1918, 1078)]),
                ((3840, 1080), (3840, 1080), [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)])):
            self.assertEqual(self.lie(FULL_HD, ON_THE_RIGHT, most=most), (size, places))
        # The smaller of the two shrinks as much as the larger one.
        self.assertEqual(self.lie(FULL_HD, screen(1920, 0, 960, 540), most=(1440, 9999)),
                         ((1440, 540), [(0, 0, 960, 540), (960, 0, 480, 270)]))

    def test_the_finest_screen_is_made_smaller_first(self):
        """A notebook of 1,512 by 982 points beside a monitor that has one pixel for each point."""
        book = screen(0, 0, 1512, 982, size=(2560, 1662), main=True)
        self.assertEqual(self.lie(book, screen(1512, 0, 2560, 1440), most=(4096, 2304)),
                         ((4096, 1440), [(0, 0, 1536, 996), (1536, 0, 2560, 1440)]))
        # As much as it has to, and no more.
        self.assertEqual(self.lie(book, screen(1512, 0, 1920, 1080), most=(4096, 2304)),
                         ((4096, 1412), [(0, 0, 2176, 1412), (2176, 0, 1920, 1080)]))
        # Below the other one it is the height that counts.
        self.assertEqual(self.lie(book, screen(0, -1080, 1920, 1080), most=(4096, 2304)),
                         ((1920, 2304), [(0, 1080, 1884, 1224), (0, 0, 1920, 1080)]))

    def test_where_that_is_not_enough_all_have_as_many_pixels_for_each_point(self):
        book = screen(0, 0, 1500, 1000, size=(3000, 2000), main=True)
        desk, wall = screen(1500, 0, 2000, 1200), screen(3500, 0, 2500, 1400, size=(3750, 2100))
        self.assertEqual(self.lie(book, desk, wall, most=(3000, 9999)),
                         ((3000, 700), [(0, 0, 750, 500), (750, 0, 1000, 600),
                                        (1750, 0, 1250, 700)]))
        # The two finer ones alone, while there is room enough for the third.
        self.assertEqual(self.lie(book, desk, wall, most=(7000, 9999)),
                         ((6998, 1750), [(0, 0, 1874, 1250), (1874, 0, 2000, 1200),
                                         (3874, 0, 3124, 1750)]))
        # One that is too high for the picture makes the others smaller too.
        self.assertEqual(self.lie(desk, screen(3500, 0, 500, 2400), most=(9999, 1200)),
                         ((1250, 1200), [(0, 0, 1000, 600), (1000, 0, 250, 1200)]))

    def test_what_holds_for_any_screens(self):
        chance = random.Random(20261230)
        for number in range(3000):
            there = [screen(chance.randint(-60, 60), chance.randint(-60, 60), chance.randint(9, 60),
                            chance.randint(9, 60), (chance.randint(9, 90), chance.randint(9, 90)))
                     for _ in range(chance.randint(1, 5))]
            most = chance.randint(30, 200), chance.randint(30, 200)
            (width, height), places = arrange(there, most)
            told = number, there, most
            self.assertEqual((width <= most[0], height <= most[1]), (True, True), told)
            self.assertEqual([side % 2 for place in (*places, (width, height)) for side in place],
                             [0] * (4 * len(there) + 2), told)
            self.assertEqual((width, height), (max(x + w for x, _, w, _ in places),
                                               max(y + h for _, y, _, h in places)), told)
            for (x, y, w, h), (x2, y2, w2, h2) in itertools.combinations(places, 2):
                self.assertTrue(x + w <= x2 or x2 + w2 <= x or y + h <= y2 or y2 + h2 <= y, told)
            in_a_row = all(y == 0 for _, y, _, _ in places)
            self.assertTrue(in_a_row or all(x == 0 for x, _, _, _ in places), told)
            self.assertEqual(sum(w if in_a_row else h for _, _, w, h in places),
                             width if in_a_row else height, f"a gap: {told}")


class Which(unittest.TestCase):
    def test_every_screen_is_recorded_where_nothing_is_set(self):
        self.assertEqual([screens.chosen(said) for said in ({}, {"screens": "all"})], [ALL, ALL])

    def test_whoever_writes_another_word_wants_less_than_all(self):
        """So a mistyped word records no screen that somebody wanted to keep out."""
        for word in ("main", "Main", "primary", "", None, 1, ["all"]):
            self.assertEqual(screens.chosen({"screens": word}), MAIN, word)

    def test_the_main_one_alone_or_all_of_them(self):
        there = [ON_THE_RIGHT, FULL_HD]
        self.assertEqual(screens.recorded(there, ALL), there)
        self.assertEqual(screens.recorded(there, MAIN), [FULL_HD])
        self.assertEqual(screens.recorded([], MAIN), [])

    def test_where_the_system_names_no_main_screen_the_first_is_taken(self):
        self.assertEqual(screens.recorded([ON_THE_RIGHT, screen(0, 0, 9, 9)], MAIN), [ON_THE_RIGHT])


class Said(unittest.TestCase):
    BELOW = screen(0, 1080, 1920, 1080)
    THIRD = screen(3840, 0, 1920, 1080)

    def test_what_is_recorded_is_said_in_one_sentence(self):
        for there, wanted, said in (
                ([FULL_HD, ON_THE_RIGHT], ALL,
                 "Both of your screens are recorded, side by side in one picture."),
                ([FULL_HD, self.BELOW], ALL,
                 "Both of your screens are recorded, one below the other in one picture."),
                ([FULL_HD, ON_THE_RIGHT, self.THIRD], ALL,
                 "All 3 of your screens are recorded, side by side in one picture."),
                ([FULL_HD, ON_THE_RIGHT], MAIN,
                 "Your main screen is recorded, and the other one is in no picture."),
                ([FULL_HD, ON_THE_RIGHT, self.THIRD], MAIN,
                 "Your main screen is recorded, and the other 2 are in no picture."),
                ([FULL_HD], ALL, "Your screen is recorded. A second one is recorded as well, as "
                                 "soon as there is one."),
                ([FULL_HD], MAIN, "Your screen is recorded. Where there is a second one, only the "
                                  "main one is recorded."),
                ([], ALL, "JobOS finds no screen on this computer now. Every screen is recorded, "
                          "as soon as there is one."),
                ([], MAIN, "JobOS finds no screen on this computer now. The main one is recorded, "
                           "as soon as there is one.")):
            with self.subTest(said):
                self.assertEqual(screens.sentence(there, wanted), said)


if __name__ == "__main__":
    unittest.main()
