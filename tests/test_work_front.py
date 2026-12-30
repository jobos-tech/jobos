"""How a day is cut by the log of the windows that were in front (`jobos.server.work_cut`): on days
whose words were read, on days of which nobody has read a word, and on days of which the log has a
part. What is said of a day without a log is in `tests/test_work_cut.py`."""

import copy
import dataclasses
import random
import unittest

from jobos.server import work_cut
from jobos.server.work_cut import NUMBERS
from tests import test_work_cut
from tests.test_work_cut import (NOTHING, STANDS, T0, asked, by_chance, computer, line, meeting,
                                 shot, spans)


def window(begins: float, ends: float, title: str | None, name: str = "Writer",
           client: str = "c_1") -> dict:
    """A window that was in front from one minute to another, as `front.Front.between` gives it."""
    return {"client": client, "start": T0 + 60 * begins, "until": T0 + 60 * ends,
            "app": name.lower(), "name": name, "title": title, "left_out": False}


def left_out(begins: float, ends: float, client: str = "c_1") -> dict:
    """A time in which something was in front that is not recorded."""
    return {"client": client, "start": T0 + 60 * begins, "until": T0 + 60 * ends, "app": None,
            "name": None, "title": None, "left_out": True}


def fronts(*parts, begins: float = 0, client: str = "c_1") -> list[dict]:
    """The windows of a log from the minute `begins` on, each given as its title, its application
    and for how many minutes it was in front. None in the place of a title is something that was
    left out, and `NOTHING` a time of which the log has nothing."""
    found, at = [], begins
    for title, name, minutes in parts:
        if title is None:
            found.append(left_out(at, at + minutes, client))
        elif title != NOTHING:
            found.append(window(at, at + minutes, title, name, client))
        at += minutes
    return found


def unread(minutes: int, client: str = "c_1", **more) -> dict:
    """A computer that was recorded for so many minutes, and of whose screen nobody read a word."""
    return computer((STANDS, minutes), client=client,
                    **{"pictures": [], "unread": spans((0, minutes)), **more})


class Case(test_work_cut.Case):
    def still(self, *computers, **more) -> list[tuple[int, int]]:
        """From when to when nothing happened, in minutes."""
        return [(begins, ends) for begins, ends, why in self.cut(*computers, **more)["aside"]
                if why == "still"]


class AnotherWindow(Case):
    """What the log adds to what happened. The screen stands still from the minute 20 to 60."""

    def seen(self, *windows, **more) -> list[tuple[int, int]]:
        return self.still(computer(("a", 20), (STANDS, 40), ("a", 20), windows=list(windows),
                                   **more))

    def test_another_window_or_another_title_is_something_that_happened(self):
        self.assertEqual(self.seen(window(0, 80, "rules.md")), [(20, 60)])
        for then in (window(40, 80, "ledger.ods", "Calc"), window(40, 80, "rules.md", "Calc"),
                     window(40, 80, "ledger.ods")):
            with self.subTest(then=then):
                self.assertEqual(self.seen(window(0, 40, "rules.md"), then), [(20, 40), (41, 60)])

    def test_it_happened_in_the_minute_in_which_the_window_came(self):
        for second, minute in ((0, 40), (59.9, 40), (60, 41)):
            at = 40 + second / 60
            with self.subTest(second=second):
                self.assertEqual(self.seen(window(0, at, "rules.md"), window(at, 80, "ledger.ods")),
                                 [(20, minute), (minute + 1, 60)])

    def test_the_digits_and_the_marks_of_a_title_do_not_count(self):
        """A player writes its time into its title, and an editor marks what is not saved yet."""
        for titles in (("03:12 - The harbor - Player", "08:12 - The harbor - Player"),
                       ("(3) Inbox", "(4) Inbox"), ("rules.md", "* RULES.md")):
            with self.subTest(titles=titles):
                self.assertEqual(self.seen(*(window(5 * number, 5 * number + 5, titles[number % 2])
                                             for number in range(16))), [(20, 60)])

    def test_the_first_window_of_the_log_is_not_known_to_be_another_one(self):
        """The computer began to note its windows then, and nobody can say what was there before."""
        self.assertEqual(self.seen(window(40, 80, "rules.md")), [(20, 60)])

    def test_a_gap_in_the_log_is_nothing_that_happened(self):
        self.assertEqual(self.seen(window(0, 35, "rules.md"), window(45, 80, "rules.md")),
                         [(20, 60)])
        self.assertEqual(self.seen(window(0, 35, "rules.md"), window(45, 80, "ledger.ods")),
                         [(20, 45), (46, 60)], "there is another one behind the gap")

    def test_a_window_from_before_the_day_is_not_new_in_it(self):
        still = [shot(5 * number, 5 * number + 5, [line("one")]) for number in range(-6, 6)]
        for title, expected in (("rules.md", [(0, 30)]), ("ledger.ods", [(0, 10), (11, 30)])):
            one = computer((STANDS, 30), pictures=still[6:], around=still[:6],
                           windows=[window(-30, 10, "rules.md"), window(10, 30, title)])
            with self.subTest(title=title):
                self.assertEqual(self.still(one), expected)

    def test_something_happens_in_every_minute_in_which_something_was_left_out(self):
        rules = window(0, 25, "rules.md"), window(45.5, 80, "rules.md")
        self.assertEqual(self.seen(rules[0], left_out(25, 45.5), rules[1]), [(46, 60)])
        self.assertEqual(self.seen(rules[0], left_out(25, 25.1), window(25.1, 80, "rules.md")),
                         [(26, 60)])
        self.assertEqual(self.seen(rules[0], left_out(25, 45.5)), [(46, 60)],
                         "also where the log ends with it")

    def test_a_gray_picture_counts_where_the_log_says_why_it_is_gray(self):
        one = computer(("a", 60))
        for picture in one["pictures"][20:40]:
            picture["lines"] = []
        self.assertEqual(self.still(one), [(20, 40)])
        [found] = self.cut({**one, "windows": [window(0, 20, "rules.md"), left_out(20, 40),
                                               window(40, 60, "rules.md")]},
                           numbers=dataclasses.replace(NUMBERS, low=0.0))["stretches"]
        self.assertEqual((found["minutes"], found["gaps"]), (60, []))

    def test_the_log_takes_nothing_away(self):
        """Somebody writes for an hour, and the window and its title stay as they are."""
        one = computer(("a", 60), windows=[window(0, 60, "rules.md")])
        self.assertEqual(self.still(one), [])

    def test_a_window_on_another_computer_counts_also_where_its_words_are_not_read(self):
        other = unread(80, client="c_2", windows=[window(0, 40, "Inbox", "Mail", "c_2"),
                                                  window(40, 80, "Outbox", "Mail", "c_2")])
        one = computer(("a", 20), (STANDS, 40), ("a", 20))
        self.assertEqual(self.still(one, other), [(20, 40), (41, 60)])

    def test_a_title_that_lost_something_secret_is_the_title_that_had_it(self):
        """The titles that are kept are gone over again when more is left out than before."""
        had, lacks = "password: north-Shelves - Notes", "password: [password left out] - Notes"
        for first, then in ((had, lacks), (lacks, had)):
            self.assertEqual(self.seen(window(0, 40, first), window(40, 80, then)), [(20, 60)])
        self.assertEqual(self.seen(window(0, 40, lacks), window(40, 80, "Which gate")),
                         [(20, 40), (41, 60)])

    def test_a_title_is_known_by_all_of_its_letters(self):
        """A line on a screen is the same with nine letters of ten, because it is read from a
        picture. A title comes from the system."""
        self.assertEqual(self.seen(window(0, 40, "the rules for the returns of the north"),
                                   window(40, 80, "the rules for the returns of the south")),
                         [(20, 40), (41, 60)])

    def test_a_computer_that_keeps_no_titles_has_its_applications(self):
        self.assertEqual(self.seen(window(0, 40, None), window(40, 80, None, "Calc")),
                         [(20, 40), (41, 60)])
        self.assertEqual(self.seen(window(0, 40, None), window(40, 80, None)), [(20, 60)])


class NotRead(Case):
    """Time of which nobody has read a word. It counts whatever the log says, and the log can show
    that something happened in it."""

    def checked(self, *computers, **more) -> list[tuple[int, int, bool]]:
        """The stretches, and whether somebody can say of each that something happened in it."""
        return [(one["from"], one["to"], one.get("checked", False))
                for one in self.cut(*computers, **more)["stretches"]]

    def every(self, minutes: float, until: int, begins: float = 0) -> list[dict]:
        """A log in which another window comes after so many minutes, again and again."""
        found, at = [], begins
        while at < until:
            title = "ledger" if len(found) % 2 else "rules"
            found.append(window(at, min(until, at + minutes), title))
            at += minutes
        return found

    def test_a_time_without_another_window_counts_and_nobody_could_check_it(self):
        """Whoever reads a long page changes no window and no title."""
        found = self.cut(unread(40, windows=[window(0, 40, "rules.md")]))
        self.assertEqual(found["aside"], [])
        self.assertEqual([(one["minutes"], one["words"], one.get("checked"))
                          for one in found["stretches"]], [(40, "unread", None)])

    def test_time_in_which_windows_come_is_known_to_have_been_used(self):
        for kind in ("unread", "failed", "in_part"):
            one = computer((STANDS, 40), pictures=[], windows=self.every(4, 40),
                           **{kind: spans((0, 40))})
            with self.subTest(kind=kind):
                [found] = self.cut(one)["stretches"]
                self.assertEqual((found["minutes"], found["checked"]), (40, True))
                [bare] = self.cut({**one, "windows": []})["stretches"]
                self.assertNotIn("checked", bare, "without a log nothing is said of it")

    def test_nine_minutes_without_another_window_are_too_few_to_doubt(self):
        for minutes, checked in ((10, True), (11, False)):
            windows = [window(-5, 0, "ledger"), window(0, minutes, "rules"),
                       window(minutes, 16, "ledger"), window(16, 20, "rules")]
            with self.subTest(minutes=minutes):
                self.assertEqual(self.checked(unread(20, windows=windows)), [(0, 20, checked)])

    def test_what_was_left_out_is_not_in_doubt(self):
        one = unread(40, windows=[window(0, 8, "rules"), left_out(8, 33), window(33, 40, "rules")])
        self.assertEqual({checked for _, _, checked in self.checked(one)}, {True})

    def test_a_log_of_half_of_the_day_says_nothing_of_the_other_half(self):
        one = unread(120, meetings=[meeting(50, 70)], windows=self.every(4, 120, begins=60))
        self.assertEqual(self.checked(one), [(0, 55, False), (55, 65, False), (65, 120, True)])
        part = unread(60, windows=self.every(4, 60, begins=30))
        self.assertEqual(self.checked(part, numbers=dataclasses.replace(NUMBERS, low=0.0)),
                         [(0, 60, False)], "one of which the log has a part is not known whole")

    def test_the_log_has_a_minute_of_which_it_has_half(self):
        """It says enough of one of which it has less, where another window came in it."""
        for missing, then, checked in ((0.5, "rules", True), (0.6, "rules", False),
                                       (0.6, "Inbox", True)):
            windows = [window(0, 5, "ledger"), window(5, 8, "rules"),
                       window(8 + missing, 14, then), window(14, 20, "ledger")]
            with self.subTest(missing=missing, then=then):
                self.assertEqual({one for *_, one in self.checked(unread(20, windows=windows))},
                                 {checked})

    def test_a_time_that_is_read_in_part_is_as_long_as_it_is(self):
        """For sixteen minutes no other window comes. In the first eight the words are read, and
        no line comes either."""
        one = computer((STANDS, 24), unread=spans((8, 24)),
                       pictures=[shot(0, 5, [line("one")]), shot(5, 8, [line("one")])],
                       windows=[window(-5, 0, "ledger"), window(0, 16, "a long page"),
                                *self.every(4, 24, begins=16)])
        self.assertFalse(self.checked(one)[-1][-1])
        one["windows"][1:2] = [window(0, 8, "a long page"), window(8, 16, "ledger")]
        self.assertTrue(self.checked(one)[-1][-1])

    def test_a_window_that_comes_on_another_computer_is_enough(self):
        """Somebody sits at one of the two."""
        other = unread(40, client="c_2", windows=[
            {**one, "client": "c_2"} for one in self.every(4, 40)])
        one = unread(40, windows=[window(0, 40, "a long page")])
        self.assertEqual(self.checked(one, other), [(0, 40, True)])
        self.assertEqual(self.checked({**one, "windows": []}, other), [(0, 40, False)],
                         "this computer has no log, and what is said of it stays as it was")

    def test_a_meeting_beside_it_says_nothing_of_a_computer_without_a_log(self):
        """The second computer was asked about when the time got its name, and speaks for it no
        more."""
        what = asked(unread(40, meetings=[meeting(-5, 45)]), unread(40, client="c_2"))
        self.assertEqual(work_cut.about(what, [["c_2", T0, T0 + 2400]]),
                         {"meeting": None, "words": "unread"})

    def test_a_time_that_a_name_covers_in_part_is_in_doubt_as_a_whole(self):
        one = unread(60, windows=[*self.every(4, 20), window(20, 40, "a long page"),
                                  *self.every(4, 60, begins=40)])
        found = self.cut(one, named=[(25, 40)])["stretches"]
        self.assertEqual([(part["from"], part["to"], part.get("checked", False))
                          for part in found], [(0, 25, False), (40, 60, True)])

    def test_of_a_stretch_that_was_read_nothing_is_said(self):
        one = computer(("a", 40), windows=self.every(4, 40))
        self.assertTrue(all("checked" not in part for part in self.cut(one)["stretches"]))
        call = unread(60, windows=self.every(4, 60), meetings=[meeting(5, 55, said=None)])
        self.assertTrue(all("checked" not in part for part in self.cut(call)["stretches"]
                            if part["meeting"]))


def noted(rng: random.Random, day: dict) -> dict:
    """This day with a log of the windows for each of its computers, which has gaps and times that
    were left out."""
    day = copy.deepcopy(day)
    for one in day["computers"]:
        parts = [(rng.choice(["rules", "ledger 7", "ledger 8", "Inbox", None, NOTHING]),
                  rng.choice(["Writer", "Calc"]), rng.choice([0.2, 1, 3, 8, 25]))
                 for _ in range(rng.randint(0, 80))]
        one["windows"] = fronts(*parts, begins=rng.randrange(-20, 90), client=one["client"])
    return day


def still_in(found: dict) -> set[int]:
    """The minutes of a cut in which nothing happened."""
    return {minute for begins, ends, why, _ in found["aside"] if why == "still"
            for minute in range(begins // 60, ends // 60)}


class ByChance(Case):
    def test_a_log_takes_no_minute_out_of_what_counts(self):
        """Whatever is in it: it can only add that something happened."""
        rng, less = random.Random(1230), 0
        for number in range(80):
            what = by_chance(rng)
            day = noted(rng, what)
            bare, found = still_in(work_cut.cut(what)), still_in(work_cut.cut(day))
            with self.subTest(number=number):
                self.assertLessEqual(found, bare)
                self.adds_up(day, work_cut.cut(day))
            less += found != bare
        self.assertGreater(less, 20, "the log hardly ever shows that something happened")

    def test_it_is_said_of_time_with_a_name_as_the_cut_says_it(self):
        rng, seen = random.Random(1231), 0
        for number in range(80):
            what = noted(rng, by_chance(rng))
            for one in work_cut.cut(what)["stretches"]:
                about = {key: one[key] for key in ("meeting", "words", "checked") if key in one}
                with self.subTest(number=number, begins=one["from"]):
                    self.assertEqual(work_cut.about(what, one["times"]), about)
                seen += "checked" in one
        self.assertGreater(seen, 5, "hardly any stretch is known by the log alone")


if __name__ == "__main__":
    unittest.main()
