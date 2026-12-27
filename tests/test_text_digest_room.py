"""How the text of a stretch keeps to its room (`jobos.server.digest`): that it never has more
characters than it may have, in what order they are given out, and that what is left out is
counted."""

import random
import re
import unittest

from jobos.server import digest
from tests import text_digest_hour as hour
from tests.test_text_digest import NONE, T0, asked, computer, line, shot

DAY = T0 - 14 * 3600  # 2026-03-14 00:00:00 UTC


def word(number: int) -> str:
    """Four letters, others for each number. Digits would not do: any number is one digit where
    screens are compared."""
    return "".join("abcdefghijklmnopqrstuvwxyz"[number // 26 ** place % 26] for place in range(4))


def windows(*lasting: float, rows=(), begins: float = 0) -> list[dict]:
    """Windows one after the other, each for so many seconds, under the titles `window aaaa`,
    `window baaa` and so on: heads of 33 characters. The window `n` has `rows[n]` rows of twelve
    letters, each of which takes 17 characters of the room."""
    made, number = [], 0
    for place, seconds in enumerate(lasting):
        own = rows[place] if place < len(rows) else 0
        made.append(shot(begins, begins + seconds, f"window {word(place)}",
                         *(word(1000 + number + n) * 3 for n in range(own))))
        begins, number = begins + seconds, number + own
    return made


def heads(text: str) -> list[str]:
    """The rows of the text that begin with a time."""
    return [row for row in text.split("\n") if re.match(r"\d\d:\d\d:\d\d to ", row)]


class Case(unittest.TestCase):
    maxDiff = None

    def told(self, what: dict, room: int, *rows: str) -> None:
        """In `room` characters the text has these rows and no others."""
        text = digest.tell(what, room)
        self.assertEqual(text.split("\n"), list(rows))
        self.assertLessEqual(len(text), room)


class WithinAnEntry(Case):
    """The rows of one entry, whose head has 27 characters. Each takes five more than it has, and
    18 are set aside where one has to be counted."""

    FIRST = ("a" * 50, "b" * 20)
    LATER = ("c" * 30, "d" * 30, "e" * 10, "f" * 60)

    def entry(self, room: int, *names: str) -> None:
        """In `room` characters the rows with these letters are told, and the others counted."""
        what = asked(shot(0, 60, "Notes", *self.FIRST), shot(60, 120, "Notes", *self.FIRST,
                                                           *self.LATER))
        lost = 6 - len(names)
        self.told(what, room, "14:00:00 to 14:02:00  Notes",
                  *(f"  = {row}" for row in self.FIRST if row[0] in names),
                  *(f"  + {row}" for row in self.LATER if row[0] in names),
                  *([f"  {lost} more row{'s' if lost > 1 else ''}"] if lost else []))

    def test_what_fits_is_told_whole(self):
        self.entry(257, *"abcdef")

    def test_later_rows_go_before_those_of_the_first_picture(self):
        self.entry(256, *"acdef")
        self.entry(195, *"cdef")

    def test_the_longer_go_before_the_shorter_and_of_two_alike_the_later_one(self):
        self.entry(180, *"cdf")
        self.entry(145, *"df")
        self.entry(110, "f")

    def test_a_row_that_does_not_fit_is_passed_over_for_shorter_ones(self):
        self.entry(179, *"def")
        self.entry(249, *"bcdef")

    def test_an_entry_of_which_no_row_fits_says_how_many_there_are(self):
        self.entry(54)

    def test_a_row_has_two_hundred_characters_and_a_title_eighty_at_most(self):
        for letters, title, row in ((80, "t" * 80, "r" * 200), (81, "t" * 77 + "...", "r" * 200),
                                    (1000, "t" * 77 + "...", "r" * 200)):
            with self.subTest(letters=letters):
                self.told(asked(shot(0, 60, "t" * letters, "r" * 200)), 12000,
                          f"14:00:00 to 14:01:00  {title}", f"  = {row}")
        for letters in (201, 1000):
            with self.subTest(letters=letters):
                self.told(asked(shot(0, 60, "Notes", "r" * letters)), 12000,
                          "14:00:00 to 14:01:00  Notes", "  = " + "r" * 197 + "...")

    def test_rows_count_as_long_as_they_are_told(self):
        """Two rows of more than two hundred characters are alike, and the later one goes first."""
        long, longer = "x" * 300, "y" * 400
        self.told(asked(shot(0, 60, "Notes", longer, long)), 27 + 205 + 18,
                  "14:00:00 to 14:01:00  Notes", "  = " + "x" * 197 + "...", "  1 more row")


class RowsOfTheEntries(Case):
    def rows(self, room: int, *told: int, of: tuple[int, ...]) -> None:
        """In `room` characters the text has so many rows of each window, which have `of` rows, and
        counts the others."""
        text = digest.tell(asked(*windows(*[60] * len(of), rows=of)), room)
        self.assertLessEqual(len(text), room)
        found, more = [], []
        for row in text.split("\n"):
            if not row.startswith("  "):
                found.append(0)
                more.append(0)
            elif row.endswith(" more rows"):
                more[-1] = int(row.split()[0])
            else:
                found[-1] += 1
        self.assertEqual(found, list(told))
        self.assertEqual([a + b for a, b in zip(found, more)], list(of))

    # Four heads take 135 characters and a row 17. Beside the 18 that are set aside, the 120 of an
    # entry are six rows.

    def test_each_entry_has_120_characters_first_from_the_first_one_on(self):
        self.rows(135 + 4 * 18 + 102 + 102 + 51, 6, 6, 3, 0, of=(30, 30, 30, 30))

    def test_what_is_left_goes_evenly_to_those_that_have_more_to_tell(self):
        # The first needs 34 and the third 136. The others get 34 each, two rows, beside their 120.
        self.rows(135 + 34 + 3 * 120 + 16 + 2 * 34, 2, 8, 8, 8, of=(2, 30, 8, 40))
        self.rows(135 + 34 + 3 * 120 + 16 + 2 * 34 - 1, 2, 7, 8, 7, of=(2, 30, 8, 40))

    def test_an_entry_that_needs_less_leaves_it_to_the_others(self):
        self.rows(135 + 17 + 3 * 120, 1, 6, 6, 6, of=(1, 30, 30, 30))

    def test_the_rows_that_count_are_set_aside_first(self):
        """The heads have the half, and the first entry alone could take nearly all of the other."""
        self.rows(270, 3, 0, 0, 0, of=(30, 30, 30, 30))


class HeadsOfTheEntries(Case):
    """Five windows, whose heads have 169 characters together."""

    def heads(self, room: int, *rows: str) -> None:
        self.told(asked(*windows(300, 60, 120, 60, 600)), room, *rows)

    FIRST = "14:00:00 to 14:05:00  window aaaa"
    SECOND = "14:05:00 to 14:06:00  window baaa"
    THIRD = "14:06:00 to 14:08:00  window caaa"
    LAST = "14:09:00 to 14:19:00  window eaaa"

    def test_the_heads_have_half_of_the_room(self):
        self.heads(338, self.FIRST, self.SECOND, self.THIRD, "14:08:00 to 14:09:00  window daaa",
                   self.LAST)

    def test_the_shortest_is_left_out_first_and_of_two_alike_the_later_one(self):
        self.heads(337, self.FIRST, self.SECOND, self.THIRD, "  (1 shorter until 14:09:00)",
                   self.LAST)

    def test_those_that_are_left_out_are_counted_at_their_places(self):
        self.heads(327, self.FIRST, "  (1 shorter until 14:06:00)", self.THIRD,
                   "  (1 shorter until 14:09:00)", self.LAST)
        self.heads(317, self.FIRST, "  (3 shorter until 14:09:00)", self.LAST)

    def test_they_are_counted_also_where_no_entry_stands_before_or_after_them(self):
        self.heads(191, "  (4 shorter until 14:09:00)", self.LAST)
        self.heads(123, "  (5 shorter until 14:19:00)")

    def test_the_name_of_the_computer_is_part_of_the_half(self):
        what = asked(computers=[computer(*windows(300, 60, 120, 60, 600)),
                                computer(name="laptop")])
        rows = ("studio:", self.FIRST, self.SECOND, self.THIRD,
                "14:08:00 to 14:09:00  window daaa", self.LAST, "laptop:")
        self.told(what, 709, *rows)
        self.told(what, 708, *rows[:4], "  (1 shorter until 14:09:00)", *rows[5:])

    def test_an_entry_that_is_cut_lasted_as_long_as_it_is_told(self):
        """The first window stood there for an hour, and for ten seconds of what was asked."""
        first, second = windows(3600, 60, begins=-3590)
        self.told(asked(first, second), 124, "  (1 shorter until 14:00:10)",
                  "14:00:10 to 14:01:10  window baaa")

    def test_what_stands_beside_the_words_parts_those_that_are_left_out(self):
        what = asked(*windows(60, 60), *(shot(720 + 60 * n, 780 + 60 * n, f"later {word(n)}")
                                        for n in range(2)))
        what["computers"][0]["recorded"] = [[T0, T0 + 120], [T0 + 720, T0 + 3600]]
        self.told(what, 220, "  (2 shorter until 14:02:00)", f"14:02:00 to 14:12:00  {NONE}",
                  "  (2 shorter until 14:14:00)")

    def test_as_many_heads_are_told_as_the_half_has_room_for(self):
        """Titles of one letter have the shortest heads there are."""
        what = asked(*(shot(60 * n, 60 * n + 60, letter) for n, letter in enumerate("abc")))
        rows = [f"14:0{n}:00 to 14:0{n + 1}:00  {letter}" for n, letter in enumerate("abc")]
        self.told(what, 142, *rows)

    def test_a_day_of_which_the_first_windows_are_left_out(self):
        """600 windows, each of which stood there a little longer than the one before."""
        what = asked(*windows(*(24 + n * 0.4 for n in range(600)), rows=[20] * 600,
                              begins=DAY - T0), start=DAY, end=DAY + 86400, now=DAY + 86400.0)
        what["computers"][0]["recorded"] = [[DAY, DAY + 86400]]
        text = digest.tell(what)
        self.assertLessEqual(len(text), digest.ROOM)
        first, *rows = text.split("\n")
        told = heads(text)
        left_out = re.fullmatch(r"  \((\d+) shorter until (\d\d:\d\d:\d\d)\)", first)
        self.assertEqual(int(left_out[1]) + len(told), 600)
        self.assertEqual(told[0][:8], left_out[2])
        self.assertEqual([row for row in rows if "shorter" in row], [])
        # Every window that is told says of each of its twenty rows that it has it.
        self.assertGreater(len(told), 100)
        counts = []
        for row in rows:
            if row in told:
                counts.append(0)
            else:
                more = re.fullmatch(r"  (\d+) more rows", row)
                counts[-1] += int(more[1]) if more else 1
        self.assertEqual(counts, [20] * len(told))


class BesideTheWords(Case):
    """The rows for the times without words and for the meetings. One for a time without a recording
    takes 51 characters, and the row that counts takes 62."""

    COUNT = "({} more times without words or with a meeting are not listed)"

    def gaps(self, *seconds: int) -> dict:
        """A computer that was not recorded for so many seconds at a time, with a minute between."""
        at, recorded = T0, []
        for lasting in seconds:
            recorded.append([at, at + 60])
            at += 60 + lasting
        return asked(computers=[computer(recorded=[*recorded, [at, T0 + 3600]])])

    def test_a_quarter_of_the_room_is_theirs(self):
        rows = [f"14:01:00 to 14:02:00  {NONE}", f"14:03:00 to 14:05:00  {NONE}",
                f"14:06:00 to 14:07:00  {NONE}", f"14:08:00 to 14:11:00  {NONE}",
                f"14:12:00 to 14:13:00  {NONE}"]
        what = self.gaps(60, 120, 60, 180, 60)
        self.told(what, 1020, *rows)
        self.told(what, 1019, self.COUNT.format(2), rows[0], rows[1], rows[3])

    def test_the_longest_are_told_and_of_two_alike_the_earlier(self):
        what = self.gaps(60, 120, 60, 180, 60)
        self.told(what, 4 * (62 + 51), self.COUNT.format(4), f"14:08:00 to 14:11:00  {NONE}")
        self.told(what, 4 * (62 + 3 * 51) - 1, self.COUNT.format(3),
                  f"14:03:00 to 14:05:00  {NONE}", f"14:08:00 to 14:11:00  {NONE}")

    def test_what_is_counted_was_never_longer_than_what_is_told(self):
        """The meeting has no room, and the deletion after it would have."""
        what = self.gaps(1200)
        what["computers"][0].update(
            recorded=[[T0, T0 + 60], [T0 + 1260, T0 + 2400], [T0 + 2430, T0 + 3600]],
            deleted=[[T0 + 2400, T0 + 2430]],
            meetings=[{"id": "20260314T1431-9f2a", "start": T0 + 1300, "end": T0 + 1900,
                       "transcript": "ready"}])
        self.told(what, 4 * (51 + 79 + 32) - 1, self.COUNT.format(2),
                  f"14:01:00 to 14:21:00  {NONE}")

    def test_a_single_one_is_counted_as_one(self):
        what = self.gaps(1200)
        what["computers"][0]["meetings"] = [{"id": "20260314T1431-9f2a", "start": T0 + 1300,
                                             "end": T0 + 1900, "transcript": "ready"}]
        self.told(what, 4 * (51 + 79) - 1,
                  "(1 more time without words or with a meeting is not listed)",
                  f"14:01:00 to 14:21:00  {NONE}")

    def test_the_heads_have_half_of_the_room_together_with_these_rows(self):
        """Three rows of 32 characters and five heads. By themselves the heads would all fit."""
        what = asked(*windows(300, 60, 120, 60, 600))
        what["computers"][0].update(recorded=[[T0, T0 + 1800], [T0 + 2700, T0 + 3600]], deleted=[
            [T0 + 1800 + 300 * n, T0 + 2100 + 300 * n] for n in range(3)])
        rows = [*(f"14:{at}  window {word(n)}" for n, at in enumerate(
                    ("00:00 to 14:05:00", "05:00 to 14:06:00", "06:00 to 14:08:00",
                     "08:00 to 14:09:00", "09:00 to 14:19:00"))),
                *(f"14:{at}:00 to 14:{at + 5}:00  (deleted)" for at in (30, 35, 40))]
        self.told(what, 530, *rows)
        self.told(what, 529, *rows[:3], "  (1 shorter until 14:09:00)", *rows[4:])

    def test_these_rows_go_before_the_heads(self):
        """The twelve heads could take what the five times need, and would have room for all."""
        what = self.gaps(60, 60, 60, 60, 60)
        what["computers"][0]["pictures"] = windows(*[60] * 12, begins=1200)
        self.told(what, 1020,
                  *(f"14:{n:02}:00 to 14:{n + 1:02}:00  {NONE}" for n in (1, 3, 5, 7, 9)),
                  *(f"14:{20 + n}:00 to 14:{21 + n}:00  window {word(n)}" for n in range(6)),
                  "  (6 shorter until 14:32:00)")

    def test_400_times_without_a_recording(self):
        begins = [DAY + 216 * n for n in range(401)]
        lasting = [11 + n % 200 for n in range(400)]
        recorded = [[at + (lasting[n - 1] if n else 0), at + 216] for n, at in enumerate(begins)]
        what = asked(start=DAY, end=DAY + 86400, now=DAY + 90000.0,
                     computers=[computer(recorded=[[a, min(b, DAY + 86400)] for a, b in recorded
                                                   if a < DAY + 86400])])
        whole = digest.tell(what, 10 ** 6)
        self.assertEqual(whole.count(NONE), 399)
        text = digest.tell(what)
        first, *rows = text.split("\n")
        self.assertEqual(first, self.COUNT.format(399 - len(rows)))
        self.assertLessEqual(len(text) + 1, digest.ROOM // 4)
        self.assertGreater(len(text) + 1 + 51, digest.ROOM // 4)

        def seconds(row: str) -> int:
            hours = [int(number) for number in re.findall(r"\d\d", row)]
            return (hours[3] - hours[0]) * 3600 + (hours[4] - hours[1]) * 60 + hours[5] - hours[2]
        told = [seconds(row) for row in rows]
        self.assertGreaterEqual(min(told), sorted(map(seconds, whole.split("\n")))[-len(rows)])

    def test_200_meetings(self):
        what = asked(*windows(3600, rows=[400]))
        what["computers"][0]["meetings"] = [
            {"id": f"20260314T1400-{n:04x}", "start": T0 + 10 * n, "end": T0 + 20 * n + 30,
             "transcript": "ready"} for n in range(200)]
        text = digest.tell(what)
        self.assertLessEqual(len(text), digest.ROOM)
        told = text.count("(a meeting, ")
        self.assertEqual(text.split("\n")[0], self.COUNT.format(200 - told))
        self.assertGreater(told, 30)
        self.assertIn("window aaaa", text)


class OverMidnight(Case):
    def night(self, room: int, *rows: str) -> None:
        """Six windows between 23:00 and 01:00, the fourth of which stood there at midnight."""
        what = asked(*windows(60, 1800, 60, 1980, 60, 3240, begins=32400), start=T0 + 32400,
                     end=T0 + 39600, now=T0 + 39600.0)
        what["computers"][0]["recorded"] = [[T0 + 32400, T0 + 39600]]
        self.told(what, room, *rows)

    def test_the_rows_with_the_dates_are_part_of_the_heads(self):
        rows = ("2026-03-14", "23:00:00 to 23:01:00  window aaaa",
                "23:01:00 to 23:31:00  window baaa", "23:31:00 to 23:32:00  window caaa",
                "23:32:00 to 00:05:00  window daaa", "2026-03-15",
                "00:05:00 to 00:06:00  window eaaa", "00:06:00 to 01:00:00  window faaa")
        length = 2 * 11 + 6 * 34 - 1
        self.night(2 * length, *rows)
        self.night(2 * length - 1, *rows[:6], "  (1 shorter until 00:06:00)", rows[7])

    def test_the_date_stands_before_what_is_counted_first_of_a_day(self):
        self.night(2 * 210, "2026-03-14", "  (1 shorter until 23:01:00)",
                   "23:01:00 to 23:31:00  window baaa", "  (1 shorter until 23:32:00)",
                   "23:32:00 to 00:05:00  window daaa", "2026-03-15",
                   "  (1 shorter until 00:06:00)", "00:06:00 to 01:00:00  window faaa")

    def test_those_that_are_left_out_on_both_sides_of_midnight_are_one_number(self):
        self.night(2 * 84, "2026-03-14", "  (5 shorter until 00:06:00)", "2026-03-15",
                   "00:06:00 to 01:00:00  window faaa")


class Computers(Case):
    def many(self, *recorded: int, rows: int = 0) -> dict:
        """Computers that were recorded for so many seconds, with a window each."""
        computers = []
        for number, seconds in enumerate(recorded):
            pictures = windows(3600, rows=[rows])
            for one in pictures[0]["lines"]:
                one["text"] = f"{word(number)} {one['text']}"
            computers.append(computer(*pictures, name=f"c{number}",
                                      recorded=[[T0, T0 + seconds]] if seconds else []))
        return asked(computers=computers, now=T0 + 5.0)

    def names(self, what: dict, room: int = digest.ROOM) -> list[str]:
        return [row[:-1] for row in digest.tell(what, room).split("\n") if row[-1] == ":"]

    def test_six_are_told_those_that_were_recorded_the_longest(self):
        what = self.many(100, 900, 300, 300, 800, 0, 300, 700, 300)
        self.assertEqual(self.names(what), ["c1", "c2", "c3", "c4", "c6", "c7"])
        self.assertEqual(digest.tell(what).split("\n")[-1],
                         "(3 more computers: ask for one by its name)")

    def test_the_recorded_time_is_that_of_all_stretches(self):
        what = self.many(*[500] * 7)
        what["computers"][0]["recorded"] = [[T0, T0 + 499]]
        what["computers"][6]["recorded"] = [[T0, T0 + 250], [T0 + 300, T0 + 551]]
        self.assertEqual(self.names(what), [f"c{n}" for n in range(1, 7)])

    def test_a_single_one_that_is_left_out_is_counted_as_one(self):
        self.assertEqual(self.names(self.many(*[60] * 6)), [f"c{n}" for n in range(6)])
        self.assertNotIn("more", digest.tell(self.many(*[60] * 6)))
        text = digest.tell(self.many(*[60] * 7))
        self.assertTrue(text.endswith("\n(1 more computer: ask for it by its name)"), text[-60:])

    def test_a_row_that_a_computer_showed_that_is_not_told_is_told_of_another(self):
        what = self.many(*[60] * 6, 10)
        for one in what["computers"]:
            one["pictures"][0]["lines"].append(line("Suppliers", 900))
        what["computers"][6]["pictures"][0]["from"] = T0 - 60
        self.assertEqual(digest.tell(what).count("  = Suppliers"), 1)

    def test_two_computers_have_the_same_room(self):
        what = self.many(60, 60, rows=300)
        what["computers"][1]["pictures"] = windows(3600)
        one, other = digest.tell(what, 2001).split("\nc1:")
        self.assertLessEqual(len(one), 1000)
        self.assertGreater(len(one), 1000 - 21)
        self.assertEqual(other, "\n14:00:00 to 15:00:00  window aaaa")

    def test_the_line_feeds_between_the_computers_and_before_the_last_row_count(self):
        """Each has a heading of 3 characters, a head of 38 and three rows of 21."""
        for computers, last in ((2, 0), (7, len("\n(1 more computer: ask for it by its name)"))):
            what, told = self.many(*[60] * computers, rows=3), min(computers, 6)
            whole = told * (3 + 1 + 38 + 3 * 22) + told - 1 + last
            self.assertEqual(len(digest.tell(what)), whole)
            for room, rows in ((whole, 3), (whole - 1, 2)):
                with self.subTest(computers=computers, room=room):
                    text = digest.tell(what, room)
                    self.assertLessEqual(len(text), room)
                    self.assertEqual(text.count("\n  = "), told * rows)
                    self.assertEqual(text.count("\n  1 more row"), told * (3 - rows))
                    self.assertEqual(text.count("\n(1 more computer"), int(computers > 6))

    def test_the_room_is_12000_characters_where_none_is_named(self):
        what = self.many(60, rows=1000)
        self.assertEqual(digest.tell(what), digest.tell(what, 12000))
        self.assertNotEqual(digest.tell(what), digest.tell(what, 12100))

    def test_forty_computers_with_more_than_there_is_room_for(self):
        what = self.many(*range(1, 41), rows=300)
        for room in (digest.ROOM, 3000, 1201):
            with self.subTest(room=room):
                text = digest.tell(what, room)
                self.assertLessEqual(len(text), room)
                # A row takes 22 characters, and two of the 18 that are set aside are left over.
                self.assertGreater(len(text), room - 6 * 24)
                self.assertEqual(self.names(what, room), [f"c{n}" for n in range(34, 40)])
                self.assertEqual(text.split("\n")[-1],
                                 "(34 more computers: ask for one by its name)")


class TheHour(Case):
    def test_the_hour_in_the_room_of_an_hour_of_an_afternoon(self):
        self.assertEqual(digest.tell(hour.asked(), 3300), hour.text("short"))
        self.assertEqual(len(hour.text("short")), 3263)

    def test_the_hour_in_every_room(self):
        what = hour.asked()
        self.assertEqual([digest.tell(what, room) for room in (-1, 0, 1)], ["", "", ""])
        for room in (*range(0, 400, 7), *range(400, 12100, 390)):
            text = digest.tell(what, room)
            self.assertLessEqual(len(text), room)
            if room >= 10777:
                self.assertEqual(text, hour.text("whole"))


class AnyValues(Case):
    """Values of every size and shape, made by chance, always the same ones."""

    def made(self, rng: random.Random) -> dict:
        lasting = rng.choice([60, 3600, 86400, 90000])
        start = DAY + rng.randint(0, 86400)
        computers = []
        for number in range(rng.choice([1, 1, 1, 2, 5, 12, 40])):
            at, pictures, few = start - rng.randint(0, 100), [], number > 6
            for place in range(rng.choice([0, 1, 9] if few else [0, 1, 9, 100, 300])):
                to = at + rng.randint(1, max(2, lasting // 60)) + rng.random()
                title = word(rng.randrange(400)) * rng.choice([1, 9, 70])
                pictures.append({
                    "recording": ["c", f"v-{place // 9}"], "at": at, "from": at, "to": to,
                    "lines": [line(title, 30), *(
                        line(word(rng.randrange(9 ** 4)) * rng.choice([1, 8, 80]), 60 + 20 * row,
                             rng.choice([20, 500]))
                        for row in range(rng.choice([0, 3, 12])))][:rng.choice([0, 99, 99, 99])]})
                at = to + rng.choice([0, 0, 5, 100])
                if at >= start + lasting:
                    break
            stretches = sorted(rng.sample(range(start, start + lasting + 1),
                                          min(lasting, 2 * rng.choice([0, 1, 9, 200]))))
            pairs = [list(pair) for pair in zip(stretches[::2], stretches[1::2])]
            kinds = [rng.choice(["recorded", "recorded", "deleted"]) for _ in pairs]
            meetings = [{"id": f"m{n}", "start": start + 30 * n, "end": start + 30 * n + 900,
                         "transcript": rng.choice(["ready", "waiting"])}
                        for n in range(rng.choice([0, 0, 2, 200]))]
            recorded = [pair for pair, kind in zip(pairs, kinds) if kind == "recorded"]
            computers.append({
                "client": f"c{number}", "name": "n" * rng.choice([3, 60]), "recorded": recorded,
                "deleted": [pair for pair, kind in zip(pairs, kinds) if kind == "deleted"],
                "unread": recorded[::3], "failed": recorded[1::3], "pictures": pictures,
                "meetings": [one for one in meetings if one["start"] < start + lasting]})
        return {"start": start, "end": start + lasting, "now": start + rng.randint(0, 2 * lasting),
                "offset": rng.choice([0, 90, -90]), "computers": computers}

    def counted(self, text: str) -> tuple[int, int]:
        """How many entries and how many rows beside the words the text has or counts."""
        entries = beside = 0
        for row in text.split("\n"):
            if found := re.fullmatch(r"  \((\d+) shorter until [\d:]{8}\)", row):
                entries += int(found[1])
            elif found := re.fullmatch(r"\((\d+) more times? without words .*\)", row):
                beside += int(found[1])
            elif re.match(r"[\d:]{8} to [\d:]{8}  \((?!no words\))", row):
                beside += 1
            elif re.match(r"[\d:]{8} to [\d:]{8}  ", row):
                entries += 1
        return entries, beside

    def test_the_text_never_has_more_than_its_room_and_counts_what_is_left_out(self):
        rng = random.Random(9)
        cut = 0
        for turn in range(90):
            what = self.made(rng)
            whole = digest.tell(what, 10 ** 7)
            # A thousand characters for each computer that is told are enough to count the others.
            enough = 1000 * min(digest.COMPUTERS, len(what["computers"]))
            for room in (digest.ROOM, rng.randint(enough, digest.ROOM), rng.randint(0, enough)):
                with self.subTest(turn=turn, room=room):
                    text = digest.tell(what, room)
                    self.assertLessEqual(len(text), room)
                    if room >= enough:
                        self.assertEqual(self.counted(text), self.counted(whole))
                    cut += len(whole) > room
        self.assertGreater(cut, 100, "the room was too short for most of them")


if __name__ == "__main__":
    unittest.main()
