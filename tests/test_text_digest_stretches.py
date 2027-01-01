"""What stands for a stretch of work (`jobos.server.digest.stretches`): its head, and the rows from
which an agent can tell what it was."""

import copy
import re
import unittest
from unittest import mock

from jobos.server import digest, notes, work_cut
from tests import work_case
from tests.test_work_cut import STANDS, T0, asked, computer, line, meeting, shot, spans, words


def window(title: str, *rows: str) -> list[dict]:
    """A screen with a title and rows below it."""
    return [line(title, top=10), *(line(row, top=60 + 40 * n) for n, row in enumerate(rows))]


def shows(*views: tuple, client: str = "c_1", **more) -> dict:
    """A computer that shows each of these screens for so many minutes."""
    pictures, at = [], 0
    for minutes, lines in views:
        pictures.append(shot(at, at + minutes, lines, client))
        at += minutes
    return computer((STANDS, round(at)), client=client, **{"pictures": pictures, **more})


class Stretches(unittest.TestCase):
    maxDiff = None

    def told(self, *computers, room: int = 12000, each: int = digest.EACH,
             parts: tuple = (), **more) -> list[dict]:
        """What stands for these parts of the day: each is one stretch, or a list of them with the
        computer that speaks for each."""
        given = [{"meeting": None, "times": [[client, T0 + 60 * begins, T0 + 60 * ends]
                                             for client, begins, ends in part]}
                 for part in ([[("c_1", *part)] if isinstance(part, tuple) else part
                               for part in parts] or [[("c_1", 0, 1440)]])]
        what = asked(*computers)
        kept = copy.deepcopy((what, given))
        found = digest.stretches(what, given, room, each, **more)
        self.assertEqual((what, given), kept, "what it is given stays as it was")
        self.assertEqual(len(found), len(given))
        used = [sum(len(row) + 1 for row in one["rows"]) for one in found]
        self.assertLessEqual(sum(used), room)
        self.assertLessEqual(max(used), each)
        return found


class Heads(Stretches):
    def test_it_is_the_title_that_stood_there_for_the_longest_time(self):
        one = shows((4, window("Notes", "one")), (7, window("Mail", "two")),
                    (4, window("Notes", "three")), (2, window("Table", "four")))
        self.assertEqual(self.told(one)[0]["head"], "Notes", "eight minutes in two parts")
        self.assertEqual([stretch["head"] for stretch in self.told(one, parts=((0, 4), (4, 17)))],
                         ["Notes", "Mail"])

    def test_it_has_eighty_characters_at_most(self):
        for length, head in ((80, "x" * 80), (81, "x" * 77 + "...")):
            with self.subTest(length=length):
                self.assertEqual(self.told(shows((9, window("x" * length))))[0]["head"], head)

    def test_a_meeting_has_none_because_its_record_has_the_title(self):
        what = asked(computer(("a", 60), meetings=[meeting(5, 55)]))
        found = work_cut.cut(what)["stretches"]
        self.assertEqual([one["head"] is None for one in digest.stretches(what, found, 9000)],
                         [False, True, False])
        self.assertTrue(digest.stretches(what, found, 9000)[1]["rows"],
                        "what stood on the screen is told, for one that has no record")

    def test_time_without_words_has_none(self):
        empty = shows((9, []))
        self.assertEqual(self.told(empty), [{"head": None, "rows": ["  9 min  (no words)"]}])
        unread = computer((STANDS, 9), pictures=[], unread=spans((0, 9)))
        self.assertEqual(self.told(unread), [{"head": None, "rows": []}])
        self.assertEqual(self.told(empty, parts=((20, 30),)), [{"head": None, "rows": []}])

    def test_a_title_goes_before_a_longer_time_without_words(self):
        self.assertEqual(self.told(shows((20, []), (3, window("Mail", "one"))))[0]["head"], "Mail")

    def test_a_line_without_a_word_is_no_title(self):
        """The sign of a button is read as a line too, and can stand above the bar of the window."""
        for sign in ("(", "\u00d7", "12:41 9", "PR 7", "\u53e3", "99+"):
            with self.subTest(sign):
                screen = [line(sign, top=-30), *window("Mail", "a first row")]
                self.assertEqual(self.told(shows((9, screen)))[0], {
                    "head": "Mail", "rows": ["  9 min  Mail", f"  = {sign}", "  = a first row"]})
        alone = shows((9, [line("(")]), (2, window("Mail", "a first row")))
        self.assertEqual(self.told(alone)[0], {
            "head": "Mail", "rows": ["  9 min  (no words)", "  2 min  Mail", "  = (",
                                     "  + a first row"]}, "however long it stood there alone")

    def test_a_word_has_three_letters_or_two_signs_of_a_script_that_needs_no_more(self):
        for word in ("\u00e9t\u00e9", "\u0447\u0430\u0442", "\u4f1a\u8bae",
                     "\ud68c\uc758", "a.txt"):
            with self.subTest(word):
                self.assertEqual(self.told(shows((9, window(word, "Mail"))))[0]["head"], word)

    def test_a_row_of_tabs_is_told_without_its_buttons(self):
        """Nor does it come once more below the title for what was left out of it."""
        bar = [line("JobOS: Acme Ltd, Last 12 hours\u00d7"), line("Notes\u00d7", left=400),
               line("+", left=600), line("\u25a1", left=900)]
        tabs = "JobOS: Acme Ltd, Last 12 hours\u00d7 | Notes\u00d7"
        self.assertEqual(self.told(shows((9, [*bar, line("a first row", top=200)]))), [
            {"head": tabs, "rows": [f"  9 min  {tabs}", "  = a first row"]}])

    def test_the_lines_of_the_desktop_are_no_title(self):
        panel = line("Activities", top=-20)
        one = shows(*((10, [panel, *window(f"Window {name}", f"{name} has a row of its own")])
                      for name in "ABCDE"))
        self.assertEqual([stretch["head"] for stretch in self.told(one, parts=((0, 10), (20, 30)))],
                         ["Window A", "Window C"])
        two = {**one, "pictures": one["pictures"][:2], "around": one["pictures"][2:]}
        self.assertEqual(self.told(two, parts=((0, 10),))[0]["head"], "Window A",
                         "they are learned from the time around the day as well")

    def test_where_only_these_stand_on_the_screen_the_topmost_is(self):
        """A computer that shows one window all day, with a break now and then."""
        one = shows((50, []), pairings=[["c_1", T0, T0 + 3000]], pictures=[
            shot(10 * number, 10 * number + 8, window("testserver - Console", "The import runs"))
            for number in range(5)])
        console = [{"head": "testserver - Console", "rows": [
            "  40 min  testserver - Console", "  = The import runs"]}]
        self.assertEqual(self.told(one), console)
        for number, picture in enumerate(one["pictures"]):
            picture["lines"] = [line("Activities", top=-20),
                                line(f"Tue 10 Mar 15:{number}5", top=-20, left=700),
                                *picture["lines"]]
        self.assertEqual(self.told(one), console, "the row with the clock is the panel")
        for number, picture in enumerate(one["pictures"]):
            picture["lines"] = [line(f"15:{number}5")]
        self.assertIsNone(self.told(one)[0]["head"], "nothing else stands there")

    def test_the_bar_with_the_clock_is_no_title(self):
        """On a GNOME nothing notes the windows before the login that follows the setup, and the
        signs beside its clock are read as words, each time others."""
        signs = ("\u8679\u51f8\uff09\u5c71", "\u51f8\u5c71", "\u5c71\u8679", "\u8679\u5c71",
                 "\u5c71\u51f8")

        def screen(number: int, clock: str, *below: dict) -> tuple:
            return 9, [line(clock, top=-30, left=700), line(signs[number], top=-30, left=1500),
                       *below]

        for clock in ("Jan 1 00:20", "Fri Jan 1 12:20 AM", "Fr 31. Jan 00:20",
                      "1\u67081\u65e5 00:20"):
            for scenes in (1, 5):
                with self.subTest(clock, scenes=scenes):
                    one = shows(*(screen(number, clock, *window(f"Letter {name}", name * 9))
                                  for number, name in enumerate("ABCDE"[:scenes])))
                    self.assertEqual(self.told(one, parts=((0, 9),))[0]["head"], "Letter A")
            with self.subTest(clock, nothing="is open"):
                self.assertIsNone(self.told(shows(screen(0, clock)))[0]["head"])
        for title in ("Call 0:20", "Order 4711 from 10:30", "Order 32 from 10:30",
                      "Order 0 from 10:30", "Chapter 12", "We 3 leave here at 10:30",
                      "Jan 12 10:00 - 10:30"):
            with self.subTest(title):
                self.assertEqual(self.told(shows((9, window(title, "one"))))[0]["head"], title)

    def test_a_title_with_a_clock_is_one_title(self):
        others = [(10, window(name, f"{name} has a row of its own")) for name in ("Mail", "Notes")]
        one = shows(*others, *((3, window(f"Call 0:{minute:02}", f"{'abcd'[minute]} speaks" * 3))
                               for minute in range(4)))
        self.assertEqual(self.told(one)[0]["head"], "Call 0:00")
        one = shows((3, window("Order 4711", "one" * 9)), (3, window("Order 4712", "two" * 9)),
                    (4, window("Notes", "three" * 9)))
        self.assertEqual(self.told(one)[0]["head"], "Notes", "two orders are two titles")


class Rows(Stretches):
    def test_the_titles_come_first_with_their_minutes_and_then_what_came(self):
        one = shows((3, window("Mail", "From Globex", "Nine pallets came back")),
                    (12, window("Rules", "Damaged goods")),
                    (5, window("Rules", "Damaged goods", "They are blocked.")))
        self.assertEqual(self.told(one), [{"head": "Rules", "rows": [
            "  17 min  Rules", "  3 min  Mail", "  = From Globex", "  = Nine pallets came back",
            "  + Damaged goods", "  + They are blocked."]}])

    def test_with_no_room_there_are_heads_alone(self):
        one = shows((9, window("Notes", "one")))
        self.assertEqual(self.told(one, room=0), [{"head": "Notes", "rows": []}])
        self.assertEqual(self.told(one, each=0), [{"head": "Notes", "rows": []}])

    def test_a_row_is_told_once_in_a_day(self):
        first, second = window("Rules", "one", "two"), window("Rules", "one", "two", "three")
        found = self.told(shows((10, first), (10, second)), parts=((0, 10), (10, 20)))
        self.assertEqual([one["rows"] for one in found],
                         [["  10 min  Rules", "  = one", "  = two"],
                          ["  10 min  Rules", "  = three"]])

    def test_a_title_is_no_row(self):
        one = shows((9, window("Mail", "a first row")), (5, window("Notes", "Mail", "the second")))
        self.assertEqual(self.told(one)[0]["rows"], [
            "  9 min  Mail", "  5 min  Notes", "  = a first row", "  + the second"])

    def test_less_than_half_a_minute_of_a_title_is_not_told(self):
        one = shows((9, window("Mail", "one")), (0.45, window("Notes", "two")),
                    (0.5, window("Table", "three")))
        self.assertEqual(self.told(one)[0]["rows"],
                         ["  9 min  Mail", "  1 min  Table", "  = one", "  + two", "  + three"])

    def test_what_reaches_some_seconds_into_a_stretch_is_none_of_it(self):
        one = shows((10.2, window("Mail", "one")), (9.8, window("Notes", "two")))
        found = self.told(one, parts=((10, 20),))
        self.assertEqual(found, [{"head": "Notes", "rows": ["  10 min  Notes", "  = two"]}])

    def test_what_was_there_for_some_seconds_only_is_of_it(self):
        one = shows((9.8, window("Mail", "one")), (0.1, window("Mail", "one", "Sent")),
                    (0.1, window("Mail", "one")))
        self.assertIn("  + Sent", self.told(one)[0]["rows"])

    def test_only_what_counts_is_looked_at_on_the_computer_that_speaks_for_it(self):
        first = shows((10, window("Mail", "one")), (10, window("Shop", "two")),
                      (10, window("Notes", "three")))
        second = shows((30, window("Console", "four")), client="c_2")
        [found] = self.told(first, second, parts=([("c_1", 0, 10), ("c_2", 20, 30)],))
        self.assertEqual(found["rows"], ["  10 min  Mail", "  10 min  Console", "  = one",
                                         "  + four"])

    def test_a_computer_that_speaks_for_none_of_them_is_not_looked_at(self):
        """To learn the lines of a desktop takes the most time, and a day that has all of its names
        is asked for after every change of one."""
        what = asked(shows((9, window("Notes", "one"))),
                     shows((9, window("Mail", "two")), client="c_2"))
        for times, number in (([], 0), ([["c_2", T0, T0 + 540]], 1),
                              ([["c_1", T0, T0 + 60], ["c_2", T0 + 60, T0 + 540]], 2)):
            with self.subTest(number=number), \
                    mock.patch.object(digest, "_View", wraps=digest._View) as looked:
                found = digest.stretches(
                    what, [{"meeting": None, "times": times}] if times else [], 0)
                self.assertEqual([one["head"] for one in found], ["Mail"] if times else [])
                self.assertEqual(looked.call_count, number)

    def test_a_pairing_that_is_not_there_has_nothing(self):
        one = shows((9, window("Mail", "one")))
        self.assertEqual(self.told(one, parts=([("c_9", 0, 9)],)), [{"head": None, "rows": []}])


class Room(Stretches):
    def many(self, number: int, rows: int) -> tuple[dict, tuple]:
        """So many stretches of ten minutes, each a window of its own with so many rows."""
        names = [f"{first}{second}" for first in "abcdefg" for second in "abcdefgh"][:number]
        return shows(*((10, window(f"Window {name}", *(
            f"{name} {word} in a row of some length" for word in words(name)[:rows])))
            for name in names)), tuple((10 * n, 10 * n + 10) for n in range(number))

    def used(self, found: list[dict]) -> list[int]:
        return [sum(len(row) + 1 for row in one["rows"]) for one in found]

    def test_forty_stretches_get_three_hundred_characters_each(self):
        one, parts = self.many(40, 30)
        found = self.told(one, parts=parts)
        self.assertTrue(all(240 <= used <= 300 for used in self.used(found)), self.used(found))
        self.assertTrue(all(len(stretch["rows"]) > 3 for stretch in found))

    def test_a_single_one_gets_a_thousand(self):
        one, parts = self.many(3, 40)
        self.assertTrue(all(900 <= used <= 1000 for used in self.used(self.told(one, parts=parts))))

    def test_what_one_does_not_need_the_others_get(self):
        long, short = window("Long", *(f"{word} in a long row" for word in words("a"))), (
            window("Short", "one"))
        found = self.told(shows((10, short), (10, long), (10, short)), room=700,
                          parts=((0, 10), (10, 20), (20, 30)))
        first, second, third = self.used(found)
        self.assertLess(first + third, 60)
        self.assertGreater(second, 600)

    def test_no_room_is_too_small(self):
        one, parts = self.many(7, 12)
        for room in (*range(1, 60), 100, 333, 1000):
            for each in (0, 5, 30, 1000):
                with self.subTest(room=room, each=each):
                    found = self.told(one, room=room, each=each, parts=parts)
                    self.assertTrue(all(stretch["head"] for stretch in found))

    def test_what_is_left_out_is_counted(self):
        one, parts = self.many(1, 40)
        [found] = self.told(one, parts=parts, each=200)
        told = sum(row.startswith("  = ") for row in found["rows"])
        self.assertEqual(found["rows"][-1], f"  {40 - told} more rows")

    def test_many_titles_leave_half_of_the_room_to_the_rows(self):
        one = shows(*((1, window(f"Window {word} of many", f"{word} is a row that is quite long"))
                      for word in words("a")))
        [found] = self.told(one)
        titles = [row for row in found["rows"] if re.match(r"  \d+ min  ", row)]
        rows = [row for row in found["rows"] if row[2] in "=+"]
        self.assertTrue(400 <= sum(len(row) + 1 for row in titles) <= 500, titles)
        self.assertTrue(400 <= sum(len(row) + 1 for row in rows) <= 550, rows)

    def test_titles_get_what_the_rows_do_not_need(self):
        one = shows(*((1, window(f"Window {word} of many")) for word in words("a")))
        [found] = self.told(one)
        self.assertGreater(self.used([found])[0], 900)

    def test_what_came_later_goes_before_what_stood_there_first(self):
        before = window("Rules", *(f"{word} stood there at the beginning" for word in words("a")))
        one = shows((10, before), (10, [*before, line("This was written.", top=9000)]))
        [found] = self.told(one, each=200)
        self.assertIn("  + This was written.", found["rows"])


class Tuesday(work_case.Case):
    def told(self, room: int = 12000) -> tuple[list[dict], list[dict]]:
        what = self.asked()
        found = work_cut.cut(what)["stretches"]
        return found, digest.stretches(what, found, room)

    def test_each_stretch_has_its_head(self):
        for room in (0, 12000):
            self.assertEqual([one["head"] for one in self.told(room)[1]], work_case.heads())

    def test_the_minutes_of_the_titles_are_those_of_the_stretch(self):
        for stretch, told in zip(*self.told()):
            minutes = [int(row.split()[0]) for row in told["rows"]
                       if re.match(r"  \d+ min  ", row)]
            with self.subTest(begins=work_case.shown(stretch["from"])):
                self.assertEqual(minutes, sorted(minutes, reverse=True))
                self.assertAlmostEqual(sum(minutes), stretch["minutes"], delta=2)

    def test_the_first_stretch_can_be_told_by_its_rows(self):
        rows = self.told()[1][0]["rows"]
        self.assertEqual([row.split("  ")[2] for row in rows[:3]],
                         ["booking-rules.md - Editor", "Stock booking rules - Wiki",
                          "Re: Returns from last week - Mail"])
        self.assertTrue(any("damaged goods" in row for row in rows), rows)

    def test_no_row_of_the_day_is_told_twice(self):
        rows = [notes.compared(row[4:]) for one in self.told()[1] for row in one["rows"]
                if row[2] in "=+"]
        self.assertGreater(len(rows), 40)
        self.assertEqual(len(rows), len(set(rows)))

    def test_the_clock_is_in_no_row(self):
        self.assertNotIn("Tue 10 Mar", repr(self.told()[1]))


if __name__ == "__main__":
    unittest.main()
