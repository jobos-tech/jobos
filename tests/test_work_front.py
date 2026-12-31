"""How a day is cut by the log of the windows that were in front (`jobos.server.work_cut`): on days
whose words were read, on days of which nobody has read a word, and on days of which the log has a
part. What is said of a day without a log is in `tests/test_work_cut.py`."""

import copy
import dataclasses
import random
import unittest
from collections import Counter

from jobos.server import digest, work_cut
from jobos.server.work_cut import NUMBERS
from tests import test_work_cut
from tests.test_work_cut import (NOTHING, STANDS, T0, asked, by_chance, computer, line, meeting,
                                 shot, spans, words)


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


def titled(*parts, client: str = "c_1", **more) -> dict:
    """A computer of which only the log of its windows is known, with these parts as `fronts` takes
    them."""
    return unread(round(sum(minutes for *_, minutes in parts)), client,
                  windows=fronts(*parts, client=client), **more)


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
        found = self.cut({**one, "windows": [window(0, 20, "rules.md"), left_out(20, 40),
                                             window(40, 60, "rules.md")]})
        self.assertEqual(sum(part["minutes"] for part in found["stretches"]), 60)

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
        self.assertEqual(self.checked(part), [(0, 30, False), (30, 60, True)])
        part["windows"] = [one for one in self.every(4, 60) if one["start"] != T0 + 1200]
        self.assertEqual(self.checked(part), [(0, 60, False)],
                         "a stretch of which the log has a part is not known as a whole")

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
        self.assertEqual(self.checked(one)[0], (0, 16, False))
        one["windows"][1:2] = [window(0, 8, "a long page"), window(8, 16, "a long page, once more")]
        self.assertEqual(self.checked(one)[0], (0, 16, True))

    def test_a_window_that_comes_on_another_computer_is_enough(self):
        """Somebody sits at one of the two. The other one speaks, because a picture of it was read
        in each recording."""
        other = unread(40, client="c_2", windows=[
            {**one, "client": "c_2"} for one in self.every(4, 40)])
        begins = range(0, 40, 5)
        one = computer((STANDS, 40), windows=[window(0, 40, "a long page")],
                       pictures=[shot(minute, minute + 1, [line("one")]) for minute in begins],
                       unread=spans(*((minute + 1, minute + 5) for minute in begins)))
        self.assertEqual({client for client, *_ in work_cut.spoken(asked(one, other))}, {"c_1"})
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
        self.assertEqual(self.checked(one, named=[(25, 40)]),
                         [(0, 20, True), (20, 25, False), (40, 60, True)])

    def test_of_a_stretch_that_was_read_nothing_is_said(self):
        one = computer(("a", 40), windows=self.every(4, 40))
        self.assertTrue(all("checked" not in part for part in self.cut(one)["stretches"]))
        call = unread(60, windows=self.every(4, 60), meetings=[meeting(5, 55, said=None)])
        self.assertTrue(all("checked" not in part for part in self.cut(call)["stretches"]
                            if part["meeting"]))


RULES = "booking-rules.odt - LibreOffice Writer", "LibreOffice Writer"
WIKI = "Booking of returns - Wiki \u2014 Mozilla Firefox", "Firefox"
SHEET = "north-shelves.ods - LibreOffice Calc", "LibreOffice Calc"
SERVER = "user@testserver: ~", "Terminal"
NEWS = "Stock service 4.2: what is new \u2014 Mozilla Firefox", "Firefox"
"""Windows of three things that somebody does: the title of each, and its application."""


class TheWordsOfTheTitles(Case):
    """Where a day is cut of which nobody has read a word."""

    def test_an_editor_and_a_browser_for_one_thing_are_one_stretch(self):
        for minutes in (0.3, 1, 4):
            parts = [(*of, minutes * times) for _ in range(int(15 / minutes))
                     for of, times in ((RULES, 3), (WIKI, 1))]
            with self.subTest(minutes=minutes):
                self.assertEqual(len(self.times(titled(*parts))), 1)

    def test_three_things_one_after_the_other_are_three(self):
        one = titled(*[(*RULES, 4), (*WIKI, 1)] * 5, (*SHEET, 30), *[(*SERVER, 3), (*NEWS, 2)] * 4)
        self.assertEqual(self.times(one), [(0, 25, 25), (25, 55, 30), (55, 75, 20)])

    def test_one_window_all_day_is_one_stretch(self):
        """An hour of it would have nothing by which to tell it from the next one."""
        self.assertEqual(self.times(titled((*RULES, 480))), [(0, 480, 480)])
        counts = [("Page 7", "Viewer", 30), ("Page 8", "Viewer", 50)]
        self.assertEqual(self.times(titled(*counts)), [(0, 80, 80)])

    def test_a_day_between_two_windows_comes_in_pieces_of_an_hour_at_the_most(self):
        for editor, browser in ((4, 2), (50, 3)):
            parts = [(*RULES, editor), (*WIKI, browser)] * (480 // (editor + browser))
            with self.subTest(editor=editor):
                found = self.times(titled(*parts))
                self.assertGreaterEqual(len(found), 8)
                self.assertLessEqual(max(minutes for *_, minutes in found), 60)

    def test_a_long_one_is_cut_where_its_titles_are_least_alike(self):
        one = titled(("north wall paint", "Notes", 35), ("north wall tiles", "Notes", 45))
        self.assertEqual(self.times(one), [(0, 35, 35), (35, 80, 45)])
        self.assertEqual(len(self.times(titled(("north wall paint", "Notes", 30),
                                               ("north wall tiles", "Notes", 30)))), 1)

    def test_one_window_on_a_screen_that_was_read_is_cut_as_it_is_without_a_log(self):
        """Its hours have words of their own."""
        one = computer(("a", 90), windows=[window(0, 90, *RULES)])
        self.assertEqual(self.times(one), self.times({**one, "windows": []}))
        self.assertEqual(len(self.times(one)), 2)
        half = {**one, "pictures": one["pictures"][:5], "unread": spans((5, 90))}
        self.assertEqual(len(self.times(half)), 2, "also where a part of it was read")

    def test_two_hundred_changes_of_a_window_in_an_hour(self):
        rng = random.Random(7)
        one = titled(*((*rng.choice([RULES, WIKI]), 0.3) for _ in range(200)))
        self.assertEqual(self.times(one), [(0, 60, 60)])
        subjects = [(" ".join(words(subject)[:3]), "Browser") for subject in "abcdefghijklmnopqrst"]
        found = self.times(titled(*((*rng.choice(subjects), 0.3) for _ in range(200))))
        self.assertLessEqual(len(found), 12, "none is shorter than five minutes")

    def test_a_day_of_many_things_has_no_more_than_forty(self):
        parts = [(" ".join(words(f"{first}{second}")[:3]), "Browser", 6)
                 for first in "abcdefgh" for second in "abcdefg"]
        self.assertEqual(len(self.times(titled(*parts))), 40)

    def test_two_documents_in_one_program_are_two_things(self):
        """A title has few words. The name of the program, which stands at the end of many, and the
        ending of a file would make one thing of all that is done in it."""
        for first, then, name in (
                ("offer.docx - Word", "minutes.docx - Word", "Microsoft Word"),
                ("offer.docx", "minutes.docx", "Microsoft Word"),
                ("stock.py - warehouse - Visual Studio Code",
                 "import.py - deliveries - Visual Studio Code", "Visual Studio Code"),
                ("Trains to the fair \u2014 Mozilla Firefox",
                 "Delivery times \u2014 Mozilla Firefox", "Firefox")):
            with self.subTest(first=first):
                self.assertEqual(self.times(titled((first, name, 20), (then, name, 20))),
                                 [(0, 20, 20), (20, 40, 20)])

    def test_two_files_of_one_project_are_one_thing(self):
        one = titled(("stock.py - warehouse - Visual Studio Code", "Visual Studio Code", 15),
                     ("test_stock.py - warehouse - Visual Studio Code", "Visual Studio Code", 15),
                     ("ledger.py - warehouse - Visual Studio Code", "Visual Studio Code", 15))
        self.assertEqual(self.times(one), [(0, 45, 45)])

    def test_a_third_of_the_words_makes_it_one_thing_as_on_a_screen(self):
        self.assertEqual(self.times(titled(("north wall paint", "Notes", 20),
                                           ("north floor tiles", "Notes", 20))), [(0, 40, 40)])
        self.assertEqual(self.times(titled(("north wall paint today", "Notes", 20),
                                           ("north floor tiles soon", "Notes", 20))),
                         [(0, 20, 20), (20, 40, 20)])

    def test_the_application_counts_where_its_title_has_no_word(self):
        """A computer can keep no titles at all, and some windows have only the name."""
        for title in (None, "", "42", "Writer"):
            for then, expected in (("Mail", [(0, 20, 20), (20, 40, 20)]),
                                   ("Writer", [(0, 40, 40)])):
                other = title and title.replace("Writer", then)
                one = unread(40, windows=[window(0, 20, title, "Writer"),
                                          window(20, 40, other, then)])
                with self.subTest(title=title, then=then):
                    self.assertEqual(self.times(one), expected)
        two = [window(0, 20, None, "LibreOffice Writer"), window(20, 40, None, "LibreOffice Calc")]
        self.assertEqual(self.times(unread(40, windows=two)), [(0, 20, 20), (20, 40, 20)],
                         "a name is one word however many it has")

    def test_the_ending_of_a_name_is_none_of_its_words(self):
        for title, own in (("offer.docx", {"offer"}), (".env", {"env"}),
                           ("user@example.com", {"user", "example"}),
                           ("www.parcels.org: gates", {"www", "parcels", "gates"}),
                           ("4.2: what is new", {"what", "new"})):
            with self.subTest(title=title):
                self.assertEqual(work_cut._titled(window(0, 1, title, "Browser")), own)

    def test_digits_and_the_marks_of_what_was_left_out_tell_nothing(self):
        one = titled(("Order 4711", "Shop", 20), ("Order 4712", "Shop", 20))
        self.assertEqual(self.times(one), [(0, 40, 40)])
        mark = "[password left out] [key left out]"
        one = titled((f"Gate {mark}", "Shop", 20), (f"Yard {mark}", "Shop", 20))
        self.assertEqual(self.times(one), [(0, 20, 20), (20, 40, 20)])

    def test_a_minute_has_the_window_that_was_there_the_longest(self):
        for second, at in ((29, 25), (31, 26)):
            one = unread(50, windows=[window(0, 25 + second / 60, *RULES),
                                      window(25 + second / 60, 50, *SHEET)])
            with self.subTest(second=second):
                self.assertEqual(self.times(one), [(0, at, at), (at, 50, 50 - at)])
        both = [(*RULES, 0.3), (*SHEET, 0.4), (*RULES, 0.3)]
        self.assertEqual(self.times(titled(*both * 30, (*SHEET, 30))),
                         [(0, 30, 30), (30, 60, 30)], "in two parts, which count together")

    def test_what_was_left_out_and_what_the_log_does_not_have_stand_by_themselves(self):
        for title in (None, NOTHING):
            with self.subTest(title=title):
                self.assertEqual(self.times(titled((*RULES, 20), (title, "", 10), (*RULES, 20))),
                                 [(0, 20, 20), (20, 30, 10), (30, 50, 20)])
                self.assertEqual(self.times(titled((*RULES, 20), (title, "", 4), (*RULES, 20))),
                                 [(0, 44, 44)])


class WhoSpeaks(Case):
    """Which of two computers speaks for a minute where the pictures do not tell it."""

    IDLE = titled(("Lock screen", "Desktop", 60))
    USED = titled(*[(*RULES, 3), (*WIKI, 2)] * 12, client="c_2")

    def spoken(self, *computers) -> list[list]:
        return [[client, (begins - T0) // 60, (ends - T0) // 60]
                for client, begins, ends in work_cut.spoken(asked(*computers))]

    def test_it_is_the_one_on_which_windows_come(self):
        """The first computer stands still with one window, and somebody works at the second."""
        for both in ((self.IDLE, self.USED), (self.USED, self.IDLE)):
            self.assertEqual(self.spoken(*both), [["c_2", 0, 60]])
            [found] = self.cut(*both)["stretches"]
            self.assertEqual((found["clients"], found["checked"]), (["c_2"], True))

    def test_without_a_log_the_day_is_what_it_was(self):
        bare = [{key: value for key, value in one.items() if key != "windows"}
                for one in (self.IDLE, self.USED)]
        self.assertEqual(work_cut.cut(asked(*bare)), {
            "stretches": [{"from": T0, "to": T0 + 3600, "minutes": 60, "clients": ["c_1"],
                           "times": [["c_1", T0, T0 + 3600]], "gaps": [], "meeting": None,
                           "words": "unread"}],
            "small": [], "aside": []})

    def test_a_title_that_counts_is_one_window(self):
        """A player writes its time there, on a computer at which nobody sits."""
        plays = titled(*((f"Song {number}", "Player", 0.5) for number in range(120)))
        self.assertEqual(self.spoken(plays, self.USED), [["c_2", 0, 60]])

    def test_the_windows_are_counted_in_the_five_minutes_of_a_recording(self):
        busy, still = [(*RULES, 1), (*WIKI, 1.5)] * 2, (*WIKI, 5)
        first = titled(*busy, still, still, *busy)
        second = titled(still, *busy, still, still, client="c_2")
        self.assertEqual(self.spoken(first, second),
                         [["c_1", 0, 5], ["c_2", 5, 15], ["c_1", 15, 20]],
                         "where they are equal it is the one of the minute before")

    def test_the_pictures_that_were_read_go_first(self):
        for shows in ("a", STANDS):         # five pictures in each recording, and one
            read = computer((shows, 60), windows=self.IDLE["windows"])
            with self.subTest(shows=shows):
                self.assertEqual(self.spoken(self.USED, read), [["c_1", 0, 60]])
        read = computer(("a", 60), windows=self.IDLE["windows"])
        self.assertEqual(self.spoken(read, computer(("b", 60), client="c_2",
                                                    windows=self.USED["windows"])),
                         [["c_2", 0, 60]], "as many of both")


class BesideTheWordsOfTheScreen(Case):
    def test_the_words_of_the_screen_count_as_they_do_without_a_log(self):
        """One terminal has everything in it, and three pages are about one thing."""
        same = [window(0, 60, "Terminal", "Terminal")]
        self.assertEqual(self.times(computer(("a", 30), ("b", 30), windows=same)),
                         [(0, 30, 30), (30, 60, 30)])
        others = [window(20 * number, 20 * number + 20, " ".join(words(subject)[:3]), "Browser")
                  for number, subject in enumerate("xyz")]
        self.assertEqual(self.times(computer(("a", 60), windows=others)), [(0, 60, 60)])

    def test_left_out_time_does_not_hide_the_lines_of_the_desktop(self):
        """Six things with a panel over them. Of the time between them something was left out, and
        its pictures have no words: they show nothing of the panel, and say nothing about it."""
        parts, day = [], []
        for number, subject in enumerate("abcdef"):
            begins, title = 14 * number, f"Page {subject * 5}"
            day += [shot(begins, begins + 10, [
                line(f"Activities | Tue 10 Mar 14:{number:02}", top=2), line(title, top=10),
                *(line(f"{subject} says {word}", top=60 + 40 * row)
                  for row, word in enumerate(words(subject)[:5]))]),
                shot(begins + 10, begins + 14, [])]
            parts += [window(begins, begins + 10, title, "Browser"),
                      left_out(begins + 10, begins + 14)]
        one = computer((STANDS, 84), pictures=day, windows=parts)
        self.assertEqual([minutes for *_, minutes in self.times(one)], [10, 14, 14, 14, 14, 18],
                         "each thing for itself, with what was left out before it")
        found = digest.stretches(asked(one), [{"meeting": None, "times": [["c_1", T0, T0 + 600]]}],
                                 3000)
        self.assertFalse([row for row in found[0]["rows"] if "Activities" in row])

    def test_time_that_is_not_read_yet_goes_on_with_the_window_that_is_there(self):
        read = computer(("a", 30))["pictures"]
        for then, name, expected in (("offer.docx", "Word", [(0, 60, 60)]),
                                     ("minutes.docx", "Word", [(0, 30, 30), (30, 60, 30)])):
            one = computer((STANDS, 60), pictures=read, unread=spans((30, 60)), windows=[
                window(0, 30, "offer.docx", "Word"), window(30, 60, then, name)])
            with self.subTest(then=then):
                self.assertEqual(self.times(one), expected)
                self.assertEqual(self.times({**one, "windows": []}), [(0, 30, 30), (30, 60, 30)])


class WhatCanBeNamed(Case):
    """Whether somebody can say what a stretch was of which no word is known: by its windows."""

    def titled(self, *computers) -> list[bool]:
        found = self.cut(*computers)["stretches"]
        for part, one in zip(found, work_cut.cut(asked(*computers))["stretches"]):
            self.assertEqual(work_cut.about(asked(*computers), one["times"]).get("titled"),
                             part.get("titled"), "what has a row is judged in the same way")
        return [part.get("titled", False) for part in found]

    def test_the_log_has_a_window_for_it(self):
        self.assertEqual(self.titled(titled((*RULES, 20), (*SHEET, 20))), [True, True])
        self.assertEqual(self.titled(unread(40)), [False])
        self.assertEqual(self.titled(unread(40, windows=[window(0, 40, None, "Writer")])), [True])
        self.assertEqual(self.titled(titled((None, "", 40))), [False], "it was left out")
        self.assertEqual(self.titled(titled((None, "", 30), (NOTHING, "", 10), (*RULES, 20))),
                         [False, True])
        self.assertEqual(self.titled(titled(("", "", 40))), [False], "it has no name")
        self.assertEqual(self.titled(titled((*RULES, 20), (NOTHING, "", 3))), [True])

    def test_not_while_its_words_are_still_to_come(self):
        one = titled((*RULES, 40), waits=True)
        self.assertEqual(self.titled(one), [False])
        failed = {**one, "unread": [], "failed": spans((0, 40))}
        self.assertEqual(self.titled(failed), [True], "what could not be read is not read again")
        for name in ("unread", "in_part"):
            with self.subTest(name=name):
                part = {**failed, "failed": spans((0, 30)), name: spans((30, 40))}
                self.assertEqual(self.titled(part), [False])

    def test_the_words_of_the_computer_that_speaks_are_meant(self):
        idle, used = WhoSpeaks.IDLE, WhoSpeaks.USED
        self.assertEqual(self.titled({**idle, "waits": True}, used), [True])
        self.assertEqual(self.titled(idle, {**used, "waits": True}), [False])

    def test_of_what_has_words_and_of_a_meeting_nothing_is_said(self):
        read = computer(("a", 40), windows=[window(0, 40, *RULES)])
        self.assertEqual(self.titled(read), [False])
        self.assertEqual(self.titled({**read, "pictures": read["pictures"][:5],
                                      "unread": spans((5, 40))}), [False])
        call = titled((*RULES, 40), meetings=[meeting(-5, 45, said=None)])
        self.assertEqual(self.titled(call), [False])


def noted(rng: random.Random, day: dict) -> dict:
    """This day with a log of the windows for each of its computers, which has gaps and times that
    were left out. Of some computers words are still to come."""
    day = copy.deepcopy(day)
    for one in day["computers"]:
        parts = [(rng.choice(["rules", "ledger 7", "ledger 8", "Inbox", None, NOTHING]),
                  rng.choice(["Writer", "Calc"]), rng.choice([0.2, 1, 3, 8, 25]))
                 for _ in range(rng.randint(0, 80))]
        one["windows"] = fronts(*parts, begins=rng.randrange(-20, 90), client=one["client"])
        if rng.random() < 0.3:
            one["waits"] = True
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
        rng, seen = random.Random(1231), Counter()
        for number in range(80):
            what = noted(rng, by_chance(rng))
            for one in work_cut.cut(what)["stretches"]:
                about = {key: one[key]
                         for key in ("meeting", "words", "about", "checked", "titled")
                         if key in one}
                with self.subTest(number=number, begins=one["from"]):
                    self.assertEqual(work_cut.about(what, one["times"]), about)
                seen.update(about.keys())
        self.assertGreater(min(seen["checked"], seen["titled"]), 5,
                           "hardly any stretch is known by the log alone")


if __name__ == "__main__":
    unittest.main()
