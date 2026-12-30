"""Which pictures of a recording are read (`jobos.server.text_pass.choose`), on small gray copies
that the tests draw: what becomes of a screen that somebody types on, leaves or watches, and what
is decided at each edge of the rule."""

import itertools
import random
import unittest

from jobos.server import text_pass

DOTS = 160 * 90
"""The dots of the small copy of a screen of 1920 by 1080 pixels."""

CURSOR, POINTER, LETTER, WORD = 2, 5, 5, 29
"""How many dots a text cursor changes, the mouse pointer where it is or where it was, a letter and
a word of six."""

EVERY = 5000
"""Thousandths of a second from one key frame to the next, as the recorder makes them."""


def drawn(*marks, paper: int = 240) -> bytes:
    """A small copy of an empty screen on which the dots of these ranges are dark."""
    made = bytearray([paper]) * DOTS
    for dot in itertools.chain(*marks):
        made[dot] = 60
    return bytes(made)


def typed(dots: int) -> range:
    """What a text covers in which so many dots are written."""
    return range(2000, 2000 + dots)


def window(number: int) -> bytes:
    """A screen that is another one in every dot than that of each other number."""
    return drawn(paper=100 + 5 * number)


def chosen(copies: list[bytes], moments: list[int] | None = None, end: int | None = None) -> list:
    """What is chosen of the pictures with these small copies, which came every five seconds."""
    moments = [EVERY * number for number in range(len(copies))] if moments is None else moments

    def differ(one: int, other: int) -> int:
        if not 0 <= one < other < len(copies):
            raise AssertionError(f"there are no two pictures {one} and {other}")
        return text_pass.differing(copies[one], copies[other])

    return text_pass.choose(moments, differ, DOTS,
                            (moments[-1] if moments else 0) + EVERY if end is None else end)


def numbers(copies: list[bytes]) -> list[int]:
    """The chosen pictures by their numbers."""
    return [at // EVERY for at, _, _ in chosen(copies)]


class Differing(unittest.TestCase):
    def test_a_dot_counts_when_it_changed_by_more_than_four_of_255(self):
        """The encoder draws a screen that stands still a little differently each time."""
        before, after = bytes([100] * 6), bytes([100, 104, 105, 96, 95, 0])
        self.assertEqual(text_pass.differing(before, after), 3)
        self.assertEqual(text_pass.differing(window(0), window(0)), 0)
        self.assertEqual(text_pass.differing(window(0), window(1)), DOTS)

    def test_copies_of_two_sizes_are_not_compared(self):
        with self.assertRaises(ValueError):
            text_pass.differing(bytes(9), bytes(8))


class WhatBecomesOfAScreen(unittest.TestCase):
    def test_a_cursor_that_blinks_while_the_pointer_is_moved_now_and_then_is_one_picture(self):
        copies = []
        for number in range(60):
            place = 100 + 10 * (number // 7)
            copies.append(drawn(range(CURSOR * (number % 2)), range(place, place + POINTER)))
        self.assertEqual(chosen(copies), [[59 * EVERY, 0, 60 * EVERY]])

    def test_a_word_that_is_typed_a_letter_at_a_time_is_read(self):
        """Each picture is as good as the one before it, and the letters add up all the same."""
        copies = [drawn(typed(LETTER * min(letters, 8))) for letters in range(20)]
        self.assertEqual(chosen(copies), [
            [3 * EVERY, 0, 4 * EVERY], [7 * EVERY, 4 * EVERY, 8 * EVERY],
            [19 * EVERY, 8 * EVERY, 20 * EVERY]])

    def test_a_word_that_is_finished_behind_the_first_picture_of_its_screen_is_read(self):
        """Its last letter alone makes no other screen, so the last picture of the same one is
        read. The first word has eight letters here, of which that picture had seven."""
        word = [drawn(typed(LETTER * letters)) for letters in (7, 8, 8, 8, 8, 8)]
        self.assertEqual(chosen([drawn(), *word]), [[0, 0, EVERY], [6 * EVERY, EVERY, 7 * EVERY]])
        self.assertEqual(chosen([drawn(), *word, window(1), window(1)]),
                         [[0, 0, EVERY], [6 * EVERY, EVERY, 7 * EVERY],
                          [8 * EVERY, 7 * EVERY, 9 * EVERY]], "a window that comes changes nothing")

    def test_a_line_that_is_typed_for_four_minutes_is_read_at_each_rest_and_every_30_seconds(self):
        written = [min(number, 48) - (number > 20) for number in range(60)]
        self.assertEqual(written[20], written[21], "somebody thinks for a moment")
        self.assertEqual(numbers([drawn(typed(WORD * words)) for words in written]),
                         [0, 6, 12, 18, 21, 27, 33, 39, 45, 59])

    def test_a_window_that_goes_is_read_as_it_was_last_seen(self):
        mail = [drawn(typed(WORD * words)) for words in range(5)]
        self.assertEqual(chosen([*mail, window(1), window(1)]), [
            [0, 0, EVERY], [4 * EVERY, EVERY, 5 * EVERY], [6 * EVERY, 5 * EVERY, 7 * EVERY]])

    def test_a_film_gives_eleven_pictures(self):
        self.assertEqual(numbers([window(number % 25) for number in range(60)]),
                         [0, 6, 12, 18, 24, 30, 36, 42, 48, 54, 59])

    def test_of_thirty_screens_twenty_are_read_with_the_first_and_the_last_among_them(self):
        """They stood alike, and of two neighbors that did the later one is read."""
        copies = [window(number // 2) for number in range(60)]
        found = chosen(copies)
        self.assertEqual([at // (2 * EVERY) for at, _, _ in found],
                         [0, *range(2, 20, 2), *range(20, 30)])
        self.assertEqual(found[1], [5 * EVERY, 2 * EVERY, 6 * EVERY], "with the stretch of both")

    def test_a_change_that_goes_back_adds_no_picture(self):
        copies = [window(0), window(0), window(1), window(0), window(0)]
        self.assertEqual(chosen(copies), [[4 * EVERY, 0, 5 * EVERY]])

    def test_no_key_frame_one_and_five(self):
        self.assertEqual(chosen([]), [])
        self.assertEqual(chosen([window(0)]), [[0, 0, EVERY]])
        self.assertEqual(chosen([window(number // 2) for number in range(5)]), [
            [EVERY, 0, 2 * EVERY], [3 * EVERY, 2 * EVERY, 4 * EVERY],
            [4 * EVERY, 4 * EVERY, 5 * EVERY]])


class AtTheEdges(unittest.TestCase):
    def test_sixteen_dots_are_the_same_picture_and_seventeen_another(self):
        self.assertEqual(numbers([drawn(), drawn(typed(16)), drawn(typed(16))]), [2])
        self.assertEqual(numbers([drawn(), drawn(typed(17)), drawn(typed(17))]), [0, 2])

    def test_the_screen_rests_where_the_next_picture_is_the_same(self):
        for dots, wanted in ((16, [0, 2, 3]), (17, [0, 3])):
            with self.subTest(dots=dots):
                self.assertEqual(numbers([drawn(), drawn(typed(100)), drawn(typed(100 + dots)),
                                          drawn(typed(200))]), wanted)

    def test_the_last_picture_is_always_read(self):
        self.assertEqual(numbers([window(0), window(1)]), [0, 1])
        self.assertEqual(numbers([window(0), window(0)]), [1])

    def test_the_screen_goes_where_a_tenth_of_all_dots_change_at_once(self):
        tenth = DOTS // 10
        for dots, wanted in ((tenth - 1, [0, 3]), (tenth, [0, 1, 3])):
            with self.subTest(dots=dots):
                self.assertEqual(numbers([drawn(), drawn(typed(WORD)), drawn(typed(WORD + dots)),
                                          drawn(typed(2 * WORD + dots))]), wanted)

    def test_a_screen_that_came_the_same_moment_is_not_one_that_goes(self):
        """What was in front for one picture between two others is passed over."""
        tenth = DOTS // 10
        for dots, wanted in ((tenth - 1, [0, 1, 3]), (tenth, [0, 3])):
            with self.subTest(dots=dots):
                self.assertEqual(numbers([drawn(), drawn(typed(dots)), window(1), window(2)]),
                                 wanted)

    def test_a_screen_that_never_rests_is_read_30_seconds_after_the_last_was_seen(self):
        for late, wanted in ((0, [0, 6]), (-1, [0, 7])):
            with self.subTest(late=late):
                moments = [0, *(EVERY * number + late for number in range(1, 8)), 8 * EVERY]
                copies = [window(number) for number in range(9)]
                self.assertEqual([moments.index(at) for at, _, _ in chosen(copies, moments)],
                                 [*wanted, 8])

    def test_the_30_seconds_count_from_when_the_last_was_seen_and_not_from_when_it_came(self):
        copies = [*[window(0)] * 12, *(window(number) for number in range(1, 10))]
        self.assertEqual(numbers(copies), [11, 17, 20])

    def test_the_first_picture_is_always_read(self):
        for copies in ([window(0), window(1), window(2)], [drawn(), drawn(typed(WORD))]):
            self.assertEqual(chosen(copies)[0][:2], [0, 0])

    def test_a_stretch_begins_where_the_one_before_was_no_longer_seen(self):
        """And not where its own picture was taken: here a text was typed for ten seconds."""
        texts = [drawn(typed(WORD * words)) for words in (0, 0, 1, 2, 2, 2)]
        self.assertEqual(chosen(texts, [0, 5010, 10007, 15023, 20011, 25002], 27000),
                         [[5010, 0, 10007], [25002, 10007, 27000]])

    def test_a_change_that_goes_back_belongs_to_the_picture_before_it(self):
        copies = [window(0), window(1), window(0), window(2), window(2)]
        self.assertEqual(chosen(copies),
                         [[2 * EVERY, 0, 3 * EVERY], [4 * EVERY, 3 * EVERY, 5 * EVERY]])

    def test_twenty_are_read_and_of_one_more_the_one_that_stood_the_shortest_is_given_up(self):
        moments = list(itertools.accumulate([0, *[10000] * 6, 9999, *[10000] * 12]))
        copies = [window(number) for number in range(20)]
        # A screen that stands for ten seconds has two key frames in them.
        moments, copies = ([moment for at in moments for moment in (at, at + 4000)],
                           [copy for copy in copies for _ in range(2)])
        self.assertEqual([at for at, _, _ in chosen(copies, moments)], moments[1::2])
        moments += [moments[-2] + 10000, moments[-2] + 14000]
        copies += [window(20), window(20)]
        found = chosen(copies, moments)
        self.assertEqual([at for at, _, _ in found],
                         [at for at in moments[1::2] if at != 6 * 10000 + 4000])
        self.assertEqual(found[6], [73999, 60000, 79999], "the next one takes over its stretch")

    def test_the_first_and_the_last_are_never_given_up(self):
        """Though they stood shorter than all the others."""
        moments = [0, *range(1000, 211000, 5000), 211000]
        copies = [window(0), *(window(1 + number // 2) for number in range(42)), window(22)]
        moments.insert(1, 500)
        copies.insert(1, window(0))
        found = chosen(copies, moments, 212000)
        self.assertEqual(len(found), 20)
        self.assertEqual((found[0], found[-1]), ([500, 0, 1000], [211000, 211000, 212000]))

    def test_the_end_is_five_seconds_after_the_last_picture_or_the_earlier_one_that_is_known(self):
        for last, lasted, wanted in ((295000, None, 300000), (295000, 299, 299000),
                                     (295000, 302, 300000), (295000, 300, 300000),
                                     (295000, 296, 296000), (295000, 295, 296000),
                                     (295500, 296, 296500), (0, 0, 1000)):
            with self.subTest(last=last, lasted=lasted):
                self.assertEqual(text_pass.end_after(last, lasted), wanted)


class AnyRecording(unittest.TestCase):
    def test_what_holds_of_the_choice_from_any_recording(self):
        """On made recordings in which a screen stands, changes a little, changes wholly or goes
        back, at the uneven times of real key frames."""
        chance = random.Random(20260314)
        many = 0
        for _ in range(400):
            shades, moments, at = [[0] * 40], [0], 0
            for _ in range(chance.randrange(75)):
                shade = list(shades[-1])
                kind = chance.random()
                if kind < 0.15:
                    shade = [chance.randrange(9) * 10 for _ in shade]
                elif kind < 0.45:
                    shade[chance.randrange(40)] += 10
                elif kind < 0.5:
                    shade = list(chance.choice(shades))
                shades.append(shade)
                at += chance.randrange(4000, 9000)
                moments.append(at)
            # Each number stands for ten dots, so one that changed passes for the same screen.
            copies = [bytes(value % 251 for value in shade for _ in range(10)) for shade in shades]
            end = text_pass.end_after(at, None)

            def same(one, other, dots=16):
                return text_pass.differing(copies[one], copies[other]) <= dots

            found = text_pass.choose(moments, lambda i, j: text_pass.differing(
                copies[i], copies[j]), 400, end)
            many += len(found) == 20
            self.assertTrue(1 <= len(found) <= 20)
            self.assertEqual(found[-1][0], moments[-1], "the last picture")
            self.assertEqual([begins for _, begins, _ in found] + [end],
                             [0] + [ends for *_, ends in found], "no gap, and nothing twice")
            for taken, begins, ends in found:
                self.assertTrue(begins <= taken < ends)
                there = [number for number, at in enumerate(moments) if begins <= at < ends]
                before = [number for number in there if moments[number] <= taken]
                self.assertTrue(any(same(one, before[-1]) and not any(
                    same(one, later) for later in there[len(before):]) for one in before),
                    "the last one of a screen")
            if len(found) < 20:
                read = [moments.index(taken) for taken, _, _ in found]
                for number in range(len(moments) - 1):
                    if same(number, number + 1):
                        # It and the one that is read can each differ so much from the chosen one.
                        self.assertTrue(any(same(number, other, 2 * 16) for other in read),
                                        "a screen that rested")
        self.assertGreater(many, 20, "recordings of which some had to be given up")


if __name__ == "__main__":
    unittest.main()
