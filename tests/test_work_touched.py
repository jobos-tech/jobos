"""What of a day counts by who was at the computer (`jobos.server.work_cut`): the times in which
nobody touched a key or the mouse, and what figures tell while somebody does. On small invented days
as in `tests/test_work_cut.py`."""

import dataclasses
import random
import unittest

from jobos.server import work_cut
from jobos.server.work_cut import NUMBERS, Numbers
from tests import test_work_cut
from tests.test_work_cut import (NOTHING, STANDS, T0, asked, by_chance, computer, desk_by_chance,
                                 line, meeting, rows, shot, spans, words)
from tests.test_work_front import titled, window

ALWAYS = spans((-60, 1500))
"""A computer that somebody touches at least once a minute, all day."""


class Case(test_work_cut.Case):
    def aside(self, *computers, **more) -> list[tuple[int, int, str]]:
        return [tuple(one) for one in self.cut(*computers, **more)["aside"]]


class NobodyTouchedIt(Case):
    """The screen changes all the time in these days."""

    def test_ten_minutes_without_a_touch_do_not_count(self):
        """A minute in which such a time begins or ends had a touch, and counts."""
        for first, last, out in ((20, 30, [(20, 30)]), (20, 29.9, []), (20.5, 30.5, [(21, 30)]),
                                 (20.5, 30.4, []), (20.9, 50.1, [(21, 50)]), (-30, 12, [(0, 12)]),
                                 (40, 90, [(40, 60)])):
            with self.subTest(first=first, last=last):
                self.assertEqual(
                    self.aside(computer(("a", 60), untouched=spans((first, last)))),
                    [(*one, "untouched") for one in out])

    def test_a_shorter_one_changes_nothing(self):
        plain = self.cut(computer(("a", 20), (STANDS, 20), ("b", 20)))
        self.assertEqual(self.cut(computer(("a", 20), (STANDS, 20), ("b", 20),
                                           untouched=spans((5, 14), (16, 25), (50, 59)))), plain)

    def test_with_other_numbers_it_is_as_long_as_time_in_which_nothing_happened(self):
        numbers = dataclasses.replace(NUMBERS, still=5)
        there = computer(("a", 60), untouched=spans((20, 25), (30, 34)))
        self.assertEqual(self.aside(there, numbers=numbers), [(20, 25, "untouched")])

    def test_two_of_them_with_a_touch_between_them(self):
        self.assertEqual(self.aside(computer(("a", 60), untouched=spans((10, 25.5), (25.5, 45)))),
                         [(10, 25, "untouched"), (26, 45, "untouched")])

    def test_a_stretch_has_the_reason_of_its_gap(self):
        [found] = self.cut(computer(("a", 60), untouched=spans((20, 32))))["stretches"]
        self.assertEqual((found["minutes"], found["gaps"]), (48, [[20, 32, "untouched"]]))

    def test_a_meeting_goes_before_it(self):
        """Whoever listens for an hour touches nothing."""
        found = self.cut(computer(("a", 60), meetings=[meeting(10, 50)],
                                  untouched=spans((5, 60))))
        self.assertEqual([(one["from"], one["to"], one["meeting"]) for one in found["stretches"]],
                         [(0, 5, None), (15, 45, "m1")])
        self.assertEqual([tuple(one) for one in found["aside"]],
                         [(5, 15, "untouched"), (45, 60, "untouched")])

    def test_neither_the_log_of_the_windows_nor_words_that_are_to_be_read_make_it_count(self):
        for title in ("ledger.ods", None):
            with self.subTest(title=title):
                there = titled(("rules.md", "Writer", 30), (title, "Calc", 30),
                               untouched=spans((10, 60)))
                self.assertEqual(self.aside(there), [(10, 60, "untouched")])

    def test_time_beside_it_in_which_nothing_happened_belongs_to_it(self):
        """Together they are long enough. Each has its own reason."""
        def day(last, **more):
            return computer(("a", 20), (STANDS, 5), ("b", 35), untouched=spans((25, last)), **more)
        self.assertEqual(self.aside(day(35)), [(20, 25, "still"), (25, 35, "untouched")])
        self.assertEqual(self.aside(day(35, unread=spans((25, 35)))),
                         [(20, 25, "still"), (25, 35, "untouched")])
        self.assertEqual(self.aside(day(34)), [])

    def test_where_nothing_changed_either_the_reason_is_that_nobody_was_there(self):
        self.assertEqual(self.aside(computer(("a", 20), (STANDS, 40), untouched=spans((20, 60)))),
                         [(20, 60, "untouched")])

    def test_what_a_person_has_named_is_not_among_it(self):
        self.assertEqual(self.aside(computer(("a", 60), untouched=spans((10, 60))),
                                    named=[(20, 40)]),
                         [(10, 20, "untouched"), (40, 60, "untouched")])

    def test_time_that_is_in_doubt_is_so_beside_it_too(self):
        """Eight minutes without another window that are not read are too few to doubt. Where a time
        follows that nobody touched, nothing may have happened in both."""
        for minutes, checked in ((9, [True, True, True]), (24, [True, True, None])):
            there = titled(("rules.md", "Writer", 8), ("ledger.ods", "Calc", 8),
                           ("letter to Kim", "Mail", minutes), untouched=spans((25, 40)))
            with self.subTest(minutes=minutes):
                found = self.cut(there)["stretches"]
                self.assertEqual([one["to"] for one in found], [8, 16, 25])
                self.assertEqual([one.get("checked") for one in found], checked)


class AnotherComputer(Case):
    """The first one is untouched from the minute 10 to 50."""

    def first(self, **more) -> dict:
        return computer(("a", 60), untouched=spans((10, 50)), **more)

    def spoken(self, *computers) -> list[list]:
        return [[client, (begins - T0) // 60, (ends - T0) // 60]
                for client, begins, ends in work_cut.spoken(asked(*computers))]

    def test_one_that_was_used_counts_and_speaks(self):
        """Also where less changed on it."""
        first = self.first()
        first["pictures"] = [{**one, "from": one["from"] + 20 * part,
                              "to": one["from"] + 20 * part + 20}
                             for one in first["pictures"] for part in range(3)]
        second = computer((NOTHING, 20), ("b", 12), client="c_2")
        self.assertEqual(self.spoken(first, second),
                         [["c_1", 0, 20], ["c_2", 20, 32], ["c_1", 32, 60]])
        self.assertEqual(self.aside(first, second), [(10, 20, "untouched"), (32, 50, "untouched")])

    def test_one_on_which_nothing_happened_speaks_and_does_not_count(self):
        second = computer((NOTHING, 20), (STANDS, 12), client="c_2",
                          around=[shot(-5, 0, rows(), "c_2")])
        second["pictures"] = []
        self.assertEqual(self.spoken(self.first(), second),
                         [["c_1", 0, 20], ["c_2", 20, 32], ["c_1", 32, 60]])
        self.assertEqual(self.aside(self.first(), second),
                         [(10, 20, "untouched"), (20, 32, "still"), (32, 50, "untouched")])

    def test_a_window_that_comes_on_the_untouched_one_is_nothing_that_happened(self):
        """A mail program opened it. The other computer stands still."""
        first = self.first(windows=[window(0, 25, "rules.md"), window(25, 60, "3 new", "Mail")])
        second = computer((STANDS, 60), client="c_2", pictures=[],
                          around=[shot(-5, 0, rows(), "c_2")])
        self.assertEqual(self.aside(first, second), [(10, 50, "still")])

    def test_where_nobody_touched_either_of_them_neither_counts(self):
        second = computer(("b", 60), client="c_2", untouched=spans((0, 30)))
        self.assertEqual(self.aside(self.first(), second), [(10, 30, "untouched")])

    def test_a_meeting_on_one_of_them_counts(self):
        second = computer((NOTHING, 60), client="c_2", meetings=[meeting(15, 45, client="c_2")])
        self.assertEqual(self.aside(self.first(), second),
                         [(10, 20, "untouched"), (40, 50, "untouched")])


def clock(minute: float) -> dict:
    """The clock in the corner of the screen."""
    return line(f"{9 + int(minute) // 60}:{int(minute) % 60:02}", top=1050, left=1800)


def figure(number: int) -> str:
    """The figure that is typed as the one with this number. No two are the same."""
    return f"{number + 100},{(37 * number) % 90 + 10}"


class SomebodyTypesFigures(Case):
    """An hour in which nothing changes on the screen but digits."""

    def counted(self, pictures: list[dict], **more) -> int:
        """How many of its minutes count, without the first one: a screen is new in that."""
        found = self.cut(computer((STANDS, 60), pictures=pictures, **more))
        return 59 - sum(ends - begins for begins, ends, _ in found["aside"])

    def table(self, a_minute: int = 2, minutes: int = 60, beside=lambda at: []) -> list[dict]:
        """Somebody types a figure into the next cell of a table twice a minute. A picture is taken
        so many times a minute."""
        return [shot(at / a_minute, (at + 1) / a_minute, rows(
            clock(at / a_minute), *beside(at), *(
                line(figure(one), top=300 + 24 * (one // 5), left=1000 + 120 * (one % 5))
                for one in range(2 * at // a_minute)))) for at in range(minutes * a_minute)]

    def test_the_whole_hour_counts_where_the_log_says_that_somebody_was_there(self):
        for a_minute in (1, 2, 8):
            with self.subTest(a_minute=a_minute):
                self.assertEqual(self.counted(self.table(a_minute), touched=ALWAYS), 59)

    def test_without_that_log_it_is_as_it_was(self):
        self.assertEqual(self.counted(self.table()), 0)

    def test_time_that_nobody_touched_has_no_figures(self):
        """Somebody types for half an hour. Then figures come by themselves, and the minute after
        the last touch is the last one in which they tell."""
        self.assertEqual(self.counted(self.table(), touched=spans((0, 30.2)),
                                      untouched=spans((30.2, 60))), 30)
        # Of a time that is too short for that the figures do not count either. What follows it is
        # an hour in which nothing happened.
        self.assertEqual(self.counted(self.table(), touched=spans((0, 30.2), (39.5, 39.6)),
                                      untouched=spans((30.2, 39.5), (39.6, 45))), 40)

    def test_a_program_that_presses_a_key_and_changes_nothing_makes_nothing_count(self):
        """The clock goes on. On a busy screen it is another one in one picture of eight, and on an
        empty one it is all that there is."""
        rng = random.Random(7)
        still = [shot(at, at + 1, rows(clock(at))) for at in range(60)]
        busy = [shot(at / 8, (at + 1) / 8, rows(clock(at / 8), line(
            " ".join(rng.sample(words("news"), 3)), top=1300))) for at in range(480)]
        empty = [shot(at, at + 1, [clock(at)]) for at in range(60)]
        for name, pictures in (("still", still), ("busy", busy), ("empty", empty)):
            with self.subTest(name=name):
                self.assertEqual(self.counted(pictures, touched=ALWAYS), 0)

    def test_a_table_beside_what_changes_by_itself(self):
        rng = random.Random(8)
        self.assertEqual(self.counted(self.table(8, beside=lambda at: [line(
            f"{rng.randrange(1000)} readers", top=1300)]), touched=ALWAYS), 59)


class WhichFigures(Case):
    """What a figure has to be so that it tells, on a desktop with twenty lines that never change.
    The digits of each picture are given, and one picture stands for a minute."""

    def happened(self, *shown: list[dict], attended=range(-1000, 1000), minutes: float = 1,
                 numbers: Numbers = NUMBERS) -> list[int]:
        found = work_cut._happened(
            [shot(minutes * number, minutes * (number + 1), rows(*its))
             for number, its in enumerate(shown)], numbers.alike,
            range(T0 // 60, T0 // 60 + 1440), numbers, {T0 // 60 + minute for minute in attended})
        return sorted(minute - T0 // 60 for minute in found if minute != T0 // 60)

    def test_one_that_comes_tells_and_one_that_goes_does_not(self):
        some = [line("417")]
        self.assertEqual(self.happened([], [], some, some, []), [2])
        self.assertEqual(self.happened([], [], some, some, [], attended=(0, 1, 3, 4)), [])

    def test_beside_letters_that_stay_another_digit_is_enough(self):
        for before, then, tells in (("Shelf 4", "Shelf 7", [1]), ("Shelf 4", "Shelf", []),
                                    ("Shelf", "Shelf 4", [1]), ("4", "4", []), ("4", "4.", []),
                                    ("the 12 parcels of the north", "the 13 parcels of the north",
                                     [1]),
                                    ("North 12 14 18 22 31 40", "North 12 14 18 22 31 40 7", [1]),
                                    ("the 12 parcels of the north", "tne 12 parcels of the north",
                                     [])):
            with self.subTest(before=before, then=then):
                self.assertEqual(self.happened([line(before)], [line(then)]), tells,
                                 "a letter of ten may be read otherwise, and no digit")

    def test_one_that_stood_there_within_the_hour_does_not_tell(self):
        for minutes, tells in ((29, [29]), (30, [30, 60]), (31, [31, 62])):
            one, other = [[line("417")]] * minutes, [[line("9,250")]] * minutes
            with self.subTest(minutes=minutes):
                self.assertEqual(self.happened(*one, *other, *one, numbers=dataclasses.replace(
                    NUMBERS, around=30)), tells)

    def test_its_place_moves_by_itself_where_it_is_new_in_a_quarter_of_the_minutes(self):
        """Eight pictures come in each of forty-one minutes, and another figure in the first one of
        some. Ten of the others are a quarter."""
        for others, tells in ((range(1, 11), False), (range(1, 10), True), (range(31, 41), False),
                              (range(25, 34), True), ((), True)):
            comes, shown, now = {20, *others}, [], 0
            for minute in range(41):
                now += minute in comes
                shown += [[line(figure(now))]] * 8
            with self.subTest(others=others):
                self.assertEqual(20 in self.happened(*shown, minutes=1 / 8), tells)

    def test_the_minutes_of_an_hour_on_both_sides_count(self):
        """A figure comes in the minute 90, and at its place in others within five minutes."""
        for others, tells in (((29, 151), True), ((30, 31), False), ((149, 150), False)):
            comes, shown, now = {90, *others}, [], 0
            for minute in range(180):
                now += minute in comes
                shown.append([line(figure(now))])
            with self.subTest(others=others):
                self.assertEqual(90 in self.happened(*shown, numbers=dataclasses.replace(
                    NUMBERS, moving=2 / 120)), tells)

    def test_many_at_once_tell_also_where_all_of_them_stood_there_before(self):
        """Somebody goes to and fro between two tables. A fifth of the lines is not enough. With
        these numbers no place moves by itself."""
        numbers = dataclasses.replace(NUMBERS, moving=2.0)
        for many, tells in ((5, []), (6, [2, 3, 4, 5])):
            tables = [[line(figure(100 * table + number), top=1100 + 24 * number, left=900)
                       for number in range(many)] for table in range(2)]
            with self.subTest(many=many):
                self.assertEqual(self.happened(*(tables * 3), numbers=numbers), [1, *tells])

    def test_what_moves_by_itself_is_none_of_the_many(self):
        shown = [[line(figure(10 * number + place), top=1100 + 24 * place, left=900)
                  for place in range(9)] for number in range(20)]
        self.assertEqual(self.happened(*shown), [])

    def test_what_lost_a_secret_is_no_other_line(self):
        """The rest of the line has its digits still."""
        full = line("order 17: password 4400-8812 for the north", width=300)
        lacks = line("order 17: password [password left out] for the north", width=300)
        for first, then in ((full, lacks), (lacks, full)):
            self.assertEqual(self.happened([first], [then]), [])


class WhenSomebodyIsThere(Case):
    """In which minutes a figure tells. One comes in the minute 30 of an hour without anything
    else."""

    def tells(self, **more) -> bool:
        pictures = [shot(at, at + 1, rows(*([line("417")] if at >= 30 else [])))
                    for at in range(60)]
        aside = self.aside(computer((STANDS, 60), pictures=pictures, **more))
        self.assertIn(aside, ([(1, 60, "still")], [(1, 30, "still"), (31, 60, "still")]))
        return len(aside) == 2

    def test_it_is_the_minute_of_a_touch_and_the_one_after_it(self):
        for first, last, tells in ((30.2, 30.3, True), (29.0, 29.1, True), (28.8, 28.9, False),
                                   (31.0, 31.5, False), (28.9, 29.0, False), (30.99, 31.0, True)):
            with self.subTest(first=first):
                self.assertEqual(self.tells(touched=spans((first, last))), tells)

    def test_a_computer_that_does_not_say_it_has_no_such_minute(self):
        self.assertFalse(self.tells())
        self.assertFalse(self.tells(untouched=spans((10, 15))))


class AsItIsWritten(Case):
    """The rule of the figures once more, in a form that takes long."""

    def plainly(self, pictures: list[dict], numbers: Numbers) -> set[int]:
        """The numbers of the pictures whose figures tell."""
        def lines(picture):
            found: dict = {}
            for one in picture["lines"]:
                signs = work_cut._figures(one["text"])
                if any(signs):
                    left, top = one["left"], one["top"]
                    found.setdefault(signs, []).append(
                        (left, top, left + one["width"], top + one["height"]))
            return found

        hour, held = 60 * numbers.around, [lines(picture) for picture in pictures]
        late = work_cut.ring.LATE_SECONDS
        new = [None if not number or picture["from"] - pictures[number - 1]["to"] > late else
               [(signs, place) for signs, places in held[number].items() for place in places
                if work_cut._is_new(signs, place, held[number - 1], numbers.alike)]
               for number, picture in enumerate(pictures)]
        found = set()
        for number, picture in enumerate(pictures):
            if new[number] is None:
                continue
            at = picture["from"]
            others: dict[int, list] = {}
            for other, there in enumerate(pictures):
                if new[other] is not None and abs(there["from"] // 60 - at // 60) <= numbers.around:
                    others.setdefault(int(there["from"] // 60), []).extend(new[other])
            others.pop(int(at // 60))

            def is_moving(place):
                came = sum(any(abs(one[0] - place[0]) <= 12 and abs(one[1] - place[1]) <= 12
                               for _, one in its) for its in others.values())
                return came and came / len(others) >= numbers.moving

            rest = [(signs, place) for signs, place in new[number] if not is_moving(place)]
            if len(rest) / len(picture["lines"]) > numbers.many or any(all(
                    work_cut._is_new(signs, place, held[other], numbers.alike)
                    for other in range(number) if pictures[other]["to"] > at - hour)
                    for signs, place in rest):
                found.add(number)
        return found

    def test_it_is_the_rule_as_it_is_written(self):
        rng = random.Random(4)
        told = came = 0
        for number in range(30):
            [one] = desk_by_chance(rng)["computers"]
            pictures = one["pictures"]
            for picture in pictures:
                # Figures in the cells of a table, some of which change often.
                picture["lines"] += [line(f"{rng.choice([4, 4, 4, 4, rng.randrange(900)])}",
                                          top=1300 + 24 * place, left=400) for place in range(4)]
            numbers = dataclasses.replace(NUMBERS, around=rng.choice([10, 30, 60]),
                                          moving=rng.choice([1 / 4, 1 / 8, 1 / 2]))
            screen = work_cut._Figures(pictures, numbers.alike, numbers)
            follow = [at for at in range(len(pictures)) if screen.follow >> at & 1]
            expected = self.plainly(pictures, numbers)
            with self.subTest(number=number):
                self.assertEqual({at for at in follow if screen.tells(at)}, expected)
            told += len(expected)
            came += len(follow)
        self.assertTrue(0.1 < told / came < 0.9, f"too little to tell apart: {told} of {came}")

    def test_a_touched_day_never_counts_less_and_an_untouched_one_never_more(self):
        rng = random.Random(12)
        for number in range(40):
            what = by_chance(rng)
            counted = {}
            for name, more in (("plain", {}), ("touched", {"touched": ALWAYS}),
                               ("untouched", {"untouched": ALWAYS})):
                found = self.cut(*({**one, **more} for one in what["computers"]))
                counted[name] = {minute for one in found["stretches"]
                                 for _, begins, ends in one["times"]
                                 for minute in range(begins, ends)}
            meets = {minute for one in what["computers"]
                     for minute in work_cut._Computer(what, one).meets}
            with self.subTest(number=number):
                self.assertLessEqual(len(counted["plain"]), len(counted["touched"]) + 4)
                self.assertEqual({minute + T0 // 60 for minute in counted["untouched"]}, meets)


if __name__ == "__main__":
    unittest.main()
