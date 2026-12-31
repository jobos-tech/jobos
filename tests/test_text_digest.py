"""What the text of a stretch says (`jobos.server.digest`), rule by rule: which pictures are one
scene, which lines are the desktop's own, what a row and a title are, what is told of an entry, what
is told beside the words, and the title that the search gives a place."""

import copy
import unittest

from jobos.server import digest
from tests import text_digest_hour as hour
from tests.text_digest_hour import met

T0 = 1773496800  # 2026-03-14 14:00:00 UTC


def line(text: str, top: int = 100, left: int = 100, height: int = 18, width: int = 90) -> dict:
    return {"text": text, "left": left, "top": top, "width": width, "height": height}


def shot(begins: float, ends: float, *lines, of: str | None = None) -> dict:
    """A picture that stands for the time from `begins` to `ends`, in seconds after 14:00. A line
    that is given as its text alone stands forty pixels below the one before it. Without `of`, the
    name of its recording, no other picture is of the same one."""
    return {"recording": ["c_1", of or f"v-{begins}.mkv"], "at": T0 + begins,
            "from": T0 + begins, "to": T0 + ends,
            "lines": [line(one, 40 * place) if isinstance(one, str) else one
                      for place, one in enumerate(lines)]}


def computer(*pictures, name: str = "studio", **more) -> dict:
    """A computer that was recorded all the time, unless `more` says otherwise."""
    return {"client": "c_1", "name": name, "recorded": [[T0, T0 + 3600]], "deleted": [],
            "unread": [], "failed": [], "pictures": list(pictures), "meetings": [], **more}


def asked(*pictures, **more) -> dict:
    """What `tell` is asked: the hour after 14:00, of one computer with these pictures."""
    return {"start": T0, "end": T0 + 3600, "now": T0 + 3600.0, "offset": 0,
            "computers": [computer(*pictures)], **more}


def titles(*pictures) -> list[str]:
    """The titles of the entries that the text has for these pictures."""
    return [row.split("  ", 1)[-1] for row in digest.tell(asked(*pictures)).split("\n")
            if not row.startswith("  ")]


class Case(unittest.TestCase):
    maxDiff = None

    def told(self, what: dict, *rows: str) -> None:
        """The text for `what` has these rows and no others."""
        self.assertEqual(digest.tell(what).split("\n"), list(rows))


class TheText(Case):
    def test_a_desk_of_one_window_for_an_hour_is_one_entry(self):
        self.told(asked(*(shot(300 * n, 300 * n + 300, "north.md - Notes", "Suppliers", "Archive")
                          for n in range(12))),
                  "14:00:00 to 15:00:00  north.md - Notes", "  = Suppliers", "  = Archive")

    def test_a_stretch_that_reaches_beyond_what_was_asked_is_cut_to_it(self):
        self.told(asked(shot(-40, 20, "Notes"), shot(20, 3500, "Mail"), shot(3500, 3700, "Table")),
                  "14:00:00 to 14:00:20  Notes", "14:00:20 to 14:58:20  Mail",
                  "14:58:20 to 15:00:00  Table")

    def test_times_are_whole_seconds_rounded_down(self):
        self.told(asked(shot(5.999, 60.31, "Notes")), "14:00:05 to 14:01:00  Notes")

    def test_times_are_those_of_the_one_who_asks(self):
        what = asked(shot(0, 60, "Notes"))
        self.told({**what, "offset": 90}, "15:30:00 to 15:31:00  Notes")
        self.told({**what, "offset": -90}, "12:30:00 to 12:31:00  Notes")

    def test_several_computers_have_a_heading_each(self):
        self.told(asked(computers=[computer(shot(0, 60, "Notes")),
                                   computer(shot(0, 60, "Mail"), name="laptop")]),
                  "studio:", "14:00:00 to 14:01:00  Notes",
                  "laptop:", "14:00:00 to 14:01:00  Mail")

    def test_no_computer_gives_no_text(self):
        self.assertEqual(digest.tell(asked(computers=[])), "")

    def test_what_it_is_given_stays_as_it_was(self):
        what = hour.asked()
        kept = copy.deepcopy(what)
        digest.tell(what)
        digest.heading(what["computers"][0]["pictures"], what["computers"][0]["pictures"][9]["at"])
        self.assertEqual(what, kept)

    def test_the_same_question_has_the_same_answer_whatever_was_asked_before(self):
        one, other = asked(shot(0, 60, "Notes", "one")), asked(shot(0, 60, "Notes", "one", "two"))
        before = digest.tell(one)
        digest.tell(other)
        self.assertEqual(digest.tell(one), before)


class Scenes(Case):
    """Two pictures are one scene where the text has one title for them, that of the first."""

    def test_screens_that_share_half_of_the_characters_are_one_scene(self):
        few, many = ("window", "shared"), ("others", "shared", "and a line that is much longer")
        self.assertEqual(titles(shot(0, 60, *few), shot(60, 120, *many)), ["window"])
        self.assertEqual(titles(shot(0, 60, *many), shot(60, 120, *few)), ["others"])

    def test_screens_that_share_a_character_less_are_two(self):
        few, many = ("windows", "share"), ("others", "share", "and a line that is much longer")
        self.assertEqual(titles(shot(0, 60, *few), shot(60, 120, *many)), ["windows", "others"])
        self.assertEqual(titles(shot(0, 60, *many), shot(60, 120, *few)), ["others", "windows"])

    def test_every_run_of_digits_counts_as_one_digit(self):
        self.assertEqual(titles(shot(0, 60, "a b", "Row 1 of 90"),
                                shot(60, 120, "c d", "Row 5777 of 90")), ["a b"])
        self.assertEqual(titles(shot(0, 60, "window", "20260314"),
                                shot(60, 120, "others", "20260314")), ["window", "others"],
                         "the eight digits are one character of seven")

    def test_a_line_that_stands_twice_counts_once(self):
        self.assertEqual(titles(shot(0, 60, "window", "share", "share"),
                                shot(60, 120, "others", "share", "share")), ["window", "others"])

    def test_lines_are_compared_as_the_search_compares_them(self):
        self.assertEqual(titles(shot(0, 60, "window", "Caf\u00e9 menu"),
                                shot(60, 120, "others", "CAFE\u0301 MENU")), ["window"])
        self.assertEqual(titles(shot(0, 60, "window", "cafe menu"),
                                shot(60, 120, "others", "caf\u00e9 menu")), ["window", "others"])

    def test_a_screen_without_words_is_alike_to_another_such_and_to_no_other(self):
        self.told(asked(shot(0, 60, "Notes", "one"), shot(60, 120), shot(120, 180),
                        shot(180, 240, "Notes", "one")),
                  "14:00:00 to 14:01:00  Notes", "  = one", "14:01:00 to 14:03:00  (no words)",
                  "14:03:00 to 14:04:00  Notes")

    def test_screens_without_words_are_one_scene_over_pictures_that_wait(self):
        self.told(asked(shot(0, 60, of="v-20260314T140000.mkv"),
                        shot(200, 260, of="v-20260314T140000.mkv")),
                  "14:00:00 to 14:04:20  (no words)")

    def test_a_scene_goes_on_over_sixty_seconds_and_not_over_sixty_one(self):
        first = shot(0, 100.5, "first", "the same in both")
        self.assertEqual(titles(first, shot(160.5, 200, "second", "the same in both")), ["first"])
        self.assertEqual(titles(first, shot(161.5, 200, "second", "the same in both")),
                         ["first", "second"])

    def test_a_recording_of_which_the_first_go_alone_is_done_is_one_scene(self):
        """Between two pictures of one recording there can only be pictures that wait."""
        five = [shot(begins, begins + 9, "Notes" if begins else "First", "the same in all",
                     of="v-20260314T140000.mkv") for begins in (0, 80, 150, 220, 291)]
        self.told(asked(*five), "14:00:00 to 14:05:00  First", "  = the same in all", "  + Notes")

    def test_two_pairings_can_have_recordings_of_one_name(self):
        first = shot(0, 100, "first", "the same in both", of="v-20260314T140000.mkv")
        second = shot(200, 300, "second", "the same in both", of="v-20260314T140000.mkv")
        second["recording"][0] = "c_2"
        self.assertEqual(titles(first, second), ["first", "second"])

    def test_two_recordings_that_overlap_are_told_as_one_stretch(self):
        """The stretch of a picture ends where that of the next one begins, so the pictures of the
        two come one after the other."""
        self.told(asked(shot(0, 299.8, "Notes", "one", of="v-20260314T140002.mkv"),
                        shot(299.8, 306.1, "Notes", "one", of="v-20260314T140502.mkv"),
                        shot(306.1, 500, "Notes", "one", "two", of="v-20260314T140502.mkv")),
                  "14:00:00 to 14:08:20  Notes", "  = one", "  + two")


WINDOWS = (("north.md - Notes", "The count of the north shelves began on Monday"),
           ("Mail - user@example.com", "Two pallets went out on the wrong day of the week"),
           ("ledger.csv - Table", "The sum is given without the seven that are missing"),
           ("Weekly planning - Call", "Photographs of the third aisle and of its labels"),
           ("Pallet label sizes - Browser", "A label is read from four meters and no farther"))


def desk(*own, windows: int = 4) -> list[dict]:
    """So many windows, a minute each. `own` has for each window the lines of the desktop."""
    return [shot(60 * n, 60 * n + 60, *(own[n] if n < len(own) else ()),
                 line(WINDOWS[n][0], 34, 700), line(WINDOWS[n][1], 200)) for n in range(windows)]


class TheDesktopsOwn(Case):
    def test_a_panel_is_dropped_and_other_lines_with_numbers_are_not(self):
        panel = [[line("Files", 4, 0), line(f"Sat 14 Mar 14:0{n}", 4, 900),
                  line(f"Inbox {12 + n}", 1040, 20)] for n in range(4)]
        rows = []
        for n, (title, said) in enumerate(WINDOWS[:4]):
            rows += [f"14:0{n}:00 to 14:0{n + 1}:00  {title}", f"  = {said}", f"  = Inbox {12 + n}"]
        self.told(asked(*desk(*panel)), *rows)

    def test_with_three_scenes_there_is_no_telling(self):
        panel = [[line("Files", 4, 0), line("14:00", 4, 900)]] * 3
        self.assertEqual(titles(*desk(*panel, windows=3)), ["Files | 14:00"],
                         "three scenes with one title are one entry")

    def test_three_of_four_scenes_are_enough_and_two_are_not(self):
        for windows, enough in ((4, 3), (5, 4)):
            for number in (enough, enough - 1):
                with self.subTest(windows=windows, number=number):
                    found = titles(*desk(*[[line("Files", 4, 0)]] * number, windows=windows))
                    own = [title for title, _ in WINDOWS[:windows]]
                    # Told, the line is the title of its scenes, and they are one entry.
                    self.assertEqual(found, own if number == enough else
                                     ["Files", *own[number:]])

    def test_a_line_counts_once_for_a_scene(self):
        first, *others = desk(*[[line("Files", 4, 6)]] * 2)
        again = [{**first, "from": T0 + 15 * n, "to": T0 + 15 * n + 15} for n in range(4)]
        self.assertEqual(titles(*again, *others)[0], "Files", "in four pictures of one scene")
        twice = desk([line("Files", 4, 6)], [line("Files", 4, 0), line("Files", 4, 13)])
        self.assertEqual(titles(*twice)[0], "Files", "twice in one picture, near the same place")

    def test_a_side_that_moved_by_twelve_pixels_is_the_same_place_and_by_thirteen_another(self):
        box = {"top": 4, "left": 40, "width": 90, "height": 26}
        for side, moved in (("left", ("left", "width", -1)), ("top", ("top", "height", -1)),
                            ("right", ("width", None, 0)), ("bottom", ("height", None, 0))):
            for pixels in (12, 13):
                with self.subTest(side=side, pixels=pixels):
                    key, other, times = moved
                    away = {**box, key: box[key] + pixels}
                    if other:
                        away[other] += times * pixels
                    own = [[line("Files", **box)], [line("Files", **box)], [line("Files", **away)]]
                    self.assertEqual(titles(*desk(*own))[0],
                                     WINDOWS[0][0] if pixels == 12 else "Files")

    def test_a_box_that_moved_as_a_whole_is_held_against_by_its_sides(self):
        """Its right side has moved by twenty pixels, though neither its left nor its width has
        changed by more than twelve."""
        box, away = line("Files", 4, 40, width=90), line("Files", 4, 50, width=100)
        self.assertEqual(titles(*desk([box], [box], [away]))[0], "Files")

    def test_the_same_words_at_another_place_are_told(self):
        panel = [[line("Files", 4, 0)]] * 4
        pictures = desk(*panel)
        pictures[1]["lines"].append(line("Files", 600, 300))
        self.assertIn("  = Files", digest.tell(asked(*pictures)).split("\n"))

    def test_it_is_dropped_from_a_scene_that_shows_it_somewhere_near(self):
        own = [[line("Files", 4, 0)], [line("Files", 9, 6)], [line("files", 0, 0)], []]
        self.assertEqual(titles(*desk(*own)), [title for title, _ in WINDOWS[:4]])

    def test_a_line_that_is_near_to_two_places_is_dropped_where_either_is_the_desktops(self):
        """It is twenty pixels from the one place to the other, and ten from each to the line."""
        first, *others, last = desk([line("Files", 4, 0)], *[[line("Files", 4, 20)]] * 4,
                                    windows=5)
        again = shot(300, 360, line("Files", 4, 10), *last["lines"][1:])
        self.assertNotIn("Files", digest.tell(asked(first, *others, last, again)).split(
            WINDOWS[1][0])[1])

    def test_the_digits_of_a_line_with_a_time_of_day_do_not_count(self):
        for forms, dropped in (
                (("9:58", "9:59", "10:00", "10:01"), True),
                (("Sat 14 Mar 23.58", "Sat 14 Mar 23.59", "Sat 15 Mar 0.00", "Sat 15 Mar 0.01"),
                 True),
                (("2:05:58 PM", "2:05:59 PM", "2:06:00 PM", "2:06:01 PM"), True),
                (("12 pallets", "13 pallets", "14 pallets", "15 pallets"), False),
                (("84:75", "84:76", "84:77", "84:78"), False),
                (("10:60", "10:61", "10:62", "10:63"), False),
                (("24:10", "25:10", "26:10", "27:10"), False),
                (("110:15", "111:15", "112:15", "113:15"), False),
                (("10:155", "11:155", "12:155", "13:155"), False)):
            with self.subTest(forms[0]):
                self.assertEqual(titles(*desk(*([line(form, 4, 0)] for form in forms))),
                                 [title for title, _ in WINDOWS[:4]] if dropped else list(forms))


class Rows(Case):
    def rows(self, *lines) -> list[str]:
        """The rows that are told of a picture with these lines under its title."""
        text = digest.tell(asked(shot(0, 60, line("Title", 0), *lines)))
        return [row.removeprefix("  = ") for row in text.split("\n")[1:]]

    def test_a_line_belongs_to_a_row_down_to_half_the_height_of_the_smaller_one(self):
        for first, second, half in ((20, 20, 10), (19, 19, 9), (40, 20, 10), (20, 40, 10)):
            for below in (half, half + 1):
                with self.subTest(first=first, second=second, below=below):
                    told = self.rows(line("one", 100, 100, first),
                                     line("two", 100 + below, 300, second))
                    self.assertEqual(told, ["one | two"] if below == half else ["one", "two"])

    def test_the_first_line_of_a_row_is_what_the_others_are_held_against(self):
        self.assertEqual(self.rows(line("one", 100, 100), line("two", 109, 300),
                                   line("three", 118, 500)), ["one | two", "three"])

    def test_of_two_lines_at_one_height_the_left_one_is_the_first(self):
        self.assertEqual(self.rows(line("two", 100, 300, 40), line("one", 100, 100, 18),
                                   line("three", 112, 500, 40)), ["one | two", "three"])

    def test_the_lines_of_a_row_are_told_from_left_to_right(self):
        self.assertEqual(self.rows(line("three", 100, 500), line("one", 106, 100),
                                   line("two", 103, 300)), ["one | two | three"])

    def test_rows_are_told_from_the_top(self):
        self.assertEqual(self.rows(line("two", 300), line("three", 500), line("one", 100)),
                         ["one", "two", "three"])

    def test_two_windows_side_by_side_are_told_across(self):
        self.told(asked(shot(0, 60, line("north.md - Notes", 34, 200), line("Mail", 34, 1200),
                             line("The count began", 90, 60), line("Inbox 12", 96, 1010),
                             line("on Monday.", 120, 60), line("Sent", 150, 1010))),
                  "14:00:00 to 14:01:00  north.md - Notes | Mail",
                  "  = The count began | Inbox 12", "  = on Monday.", "  = Sent")


class Entries(Case):
    def test_the_title_is_the_topmost_row_of_the_first_picture(self):
        self.told(asked(shot(0, 60, line("the same in both", 500), line("Notes", 30, 400),
                             line("Edit", 32, 20)),
                        shot(60, 120, line("the same in both", 500), line("A menu", 5))),
                  "14:00:00 to 14:02:00  Edit | Notes", "  = the same in both", "  + A menu")

    def test_scenes_with_one_title_are_one_entry_over_sixty_seconds_and_not_over_sixty_one(self):
        first = shot(0, 100, "Notes", "The count of the north shelves")
        self.told(asked(first, shot(160, 200, "NOTES", "South: two people")),
                  "14:00:00 to 14:03:20  Notes", "  = The count of the north shelves",
                  "  + South: two people")
        self.told(asked(first, shot(161, 200, "NOTES", "South: two people")),
                  "14:00:00 to 14:01:40  Notes", "  = The count of the north shelves",
                  "14:02:41 to 14:03:20  NOTES", "  = South: two people")

    def test_a_window_that_is_gone_back_to_has_its_title_again_and_only_its_new_rows(self):
        notes = ("north.md - Notes", "The count of the north shelves", "Suppliers")
        self.told(asked(shot(0, 60, *notes), shot(60, 120, "Mail", "Two pallets went out"),
                        shot(120, 180, *notes), shot(180, 240, *notes, "Agreed on Friday")),
                  "14:00:00 to 14:01:00  north.md - Notes", "  = The count of the north shelves",
                  "  = Suppliers", "14:01:00 to 14:02:00  Mail", "  = Two pallets went out",
                  "14:02:00 to 14:04:00  north.md - Notes", "  + Agreed on Friday")

    def test_a_screen_without_words_has_no_title(self):
        self.told(asked(shot(0, 60)), "14:00:00 to 14:01:00  (no words)")

    def test_a_screen_with_nothing_but_the_panel_has_no_title(self):
        panel = line("Files", 4, 0)
        pictures = desk(*[[panel]] * 4)
        pictures[2] = shot(200, 260, panel)
        pictures[3].update({"from": T0 + 330, "to": T0 + 400})
        self.assertEqual(titles(*pictures),
                         [WINDOWS[0][0], WINDOWS[1][0], "(no words)", WINDOWS[3][0]])


class WhatIsToldOfAnEntry(Case):
    def test_the_marks_say_when_a_row_was_first_seen(self):
        self.told(asked(shot(0, 60, "Notes", "one", "two"), shot(60, 120, "Notes", "two", "three"),
                        shot(120, 180, "Notes", "one", "four")),
                  "14:00:00 to 14:03:00  Notes", "  = one", "  = two", "  + three", "  + four")

    def test_the_title_is_not_told_as_a_row(self):
        self.told(asked(shot(0, 60, "Notes", "one", "NOTES"),
                        shot(60, 120, "Edit", "one", "Notes")),
                  "14:00:00 to 14:02:00  Notes", "  = one", "  + Edit")

    def test_a_row_that_was_a_title_is_told_where_it_is_none(self):
        self.told(asked(shot(0, 60, "Notes", "The count of the north shelves"),
                        shot(60, 120, "All windows", "Notes", "Mail")),
                  "14:00:00 to 14:01:00  Notes", "  = The count of the north shelves",
                  "14:01:00 to 14:02:00  All windows", "  = Notes", "  = Mail")

    def test_a_row_is_told_once_in_the_whole_answer_where_it_was_first_seen(self):
        """The laptop showed it first, though the studio stands before it in the text."""
        self.told(asked(computers=[
            computer(shot(100, 200, "Notes", "The count", "Suppliers")),
            computer(shot(50, 80, "Mail", "THE COUNT"), shot(300, 400, "Mail", "Suppliers"),
                     name="laptop")]),
            "studio:", "14:01:40 to 14:03:20  Notes", "  = Suppliers",
            "laptop:", "14:00:50 to 14:01:20  Mail", "  = THE COUNT",
            "14:05:00 to 14:06:40  Mail")

    def typed(self, *rows) -> list[dict]:
        """The same window ten seconds each with one of `rows` in it, a line or its text alone."""
        lines = [line(row, 300) if isinstance(row, str) else row for row in rows]
        return [shot(10 * n, 10 * n + 10, line("Notes", 0), line("Archive", 900), one)
                for n, one in enumerate(lines)]

    def test_a_line_that_is_typed_is_told_once_at_its_end(self):
        said = "The count of the north shelves began on Monday"
        before = "What stood there before is longer than what is typed"
        words = said.split()
        self.told(asked(shot(0, 5, line("Notes", 0), line(before, 200)),
                        *(shot(5 * n, 5 * n + 5, line("Notes", 0), line(before, 200),
                               line(" ".join(words[:n]), 300, width=50 * n))
                          for n in range(1, 10))),
                  "14:00:00 to 14:00:50  Notes", f"  = {before}", f"  + {said}")

    def test_where_a_line_that_is_typed_is_most_of_the_screen_each_picture_is_a_scene(self):
        """With the same title they are one entry all the same, as long as fewer than four scenes
        leave the title to the window."""
        self.told(asked(*self.typed("The count of the north shelves",
                                    "The count of the north shelves began on Monday")),
                  "14:00:00 to 14:00:20  Notes", "  = Archive",
                  "  + The count of the north shelves began on Monday")

    def test_a_line_that_stood_there_and_grows_has_the_mark_of_a_later_one(self):
        self.told(asked(*self.typed("The count", "THE COUNT began", "The count began on Monday")),
                  "14:00:00 to 14:00:30  Notes", "  = Archive", "  + The count began on Monday")

    def test_a_line_that_grows_keeps_its_place_in_the_order(self):
        self.told(asked(shot(0, 10, "Notes"), shot(10, 20, "Notes", "one", "two"),
                        shot(20, 30, "Notes", "one more", "two")),
                  "14:00:00 to 14:00:30  Notes", "  + one more", "  + two")

    def test_only_a_line_at_the_same_place_is_taken_for_one_that_grew(self):
        for left, top, same in ((112, 300, True), (113, 300, False), (88, 300, True),
                                (87, 300, False), (100, 312, True), (100, 313, False),
                                (100, 288, True), (100, 287, False)):
            with self.subTest(left=left, top=top):
                self.told(asked(*self.typed("The count", line("The count began", top, left))),
                          "14:00:00 to 14:00:20  Notes",
                          *([] if same else ["  = The count"]), "  = Archive",
                          "  + The count began")

    def test_a_row_begins_where_its_leftmost_line_does_and_is_as_high_as_its_topmost(self):
        self.told(asked(*self.typed("The count"),
                        shot(10, 20, line("Notes", 0), line("began", 306, 200),
                             line("The count", 314, 100), line("Archive", 900))),
                  "14:00:00 to 14:00:20  Notes", "  = Archive", "  + The count | began")

    def test_a_line_that_moves_while_it_is_typed_is_held_against_where_it_was_last(self):
        self.told(asked(*self.typed(line("The", 300), line("The count", 308),
                                    line("The count began", 316))),
                  "14:00:00 to 14:00:30  Notes", "  = Archive", "  + The count began")

    def test_it_takes_the_place_of_the_longest_one_that_it_begins_with(self):
        self.told(asked(shot(0, 10, line("Notes", 0)),
                        shot(10, 20, line("Notes", 0), line("The count", 289), line("The", 311)),
                        shot(20, 30, line("Notes", 0), line("The count began", 300))),
                  "14:00:00 to 14:00:30  Notes", "  + The count began", "  + The")

    def test_a_row_that_still_stands_there_is_not_taken_for_the_beginning_of_another(self):
        self.told(asked(*self.typed("QF-2081"),
                        shot(10, 20, line("Notes", 0), line("Archive", 900), line("QF-2081", 300),
                             line("QF-20811", 311))),
                  "14:00:00 to 14:00:20  Notes", "  = QF-2081", "  = Archive", "  + QF-20811")

    def test_two_rows_of_one_picture_are_two(self):
        self.told(asked(*self.typed("Two"), shot(10, 20, line("Notes", 0), line("QF-2", 300),
                                                 line("QF-20", 311))),
                  "14:00:00 to 14:00:20  Notes", "  = Two", "  = Archive", "  + QF-2", "  + QF-20")

    def test_what_an_entry_before_told_is_not_continued(self):
        self.told(asked(*self.typed("The count"), shot(10, 20, line("Mail", 0),
                                                       line("The count began", 300))),
                  "14:00:00 to 14:00:10  Notes", "  = The count", "  = Archive",
                  "14:00:10 to 14:00:20  Mail", "  = The count began")

    def test_two_rows_at_one_place_that_differ_in_a_number_are_both_told(self):
        self.told(asked(*self.typed("Row 1 of 90", "Row 5 of 90", "Row 57 of 90", "Row 5 of 90")),
                  "14:00:00 to 14:00:40  Notes", "  = Row 1 of 90", "  = Archive",
                  "  + Row 5 of 90", "  + Row 57 of 90")

    def test_a_number_that_gets_one_more_digit_is_taken_for_a_line_that_grows(self):
        self.told(asked(*self.typed("Inbox 1", "Inbox 12", "Inbox 13")),
                  "14:00:00 to 14:00:30  Notes", "  = Archive", "  + Inbox 12", "  + Inbox 13")

    def test_a_table_that_is_scrolled_has_each_of_its_rows_once(self):
        def table(first: int) -> list[dict]:
            cells = [(f"QF-{20800 + n}", f"A{n % 9}", f"{17 * n}.50") for n in range(12)]
            return [line("ledger.csv - Table", 0), *(
                line(cell, 100 + 32 * row, 60 + 190 * column)
                for row, of_row in enumerate(cells[first:first + 6])
                for column, cell in enumerate(of_row))]
        rows = [f"QF-{20800 + n} | A{n % 9} | {17 * n}.50" for n in range(12)]
        self.told(asked(*(shot(30 * n, 30 * n + 30, *table(2 * n)) for n in range(4))),
                  "14:00:00 to 14:02:00  ledger.csv - Table",
                  *(f"  = {row}" for row in rows[:6]), *(f"  + {row}" for row in rows[6:]))


NONE = "(no recording of the screen)"


class WhatIsNotWords(Case):
    def aside(self, *rows: str, **more) -> None:
        """The text has these rows for a computer without a picture."""
        self.told({**asked(), "computers": [computer(**more)]}, *rows)

    def stretch(self, begins: int, ends: int) -> list[int]:
        return [T0 + begins, T0 + ends]

    def test_each_kind_of_time_has_its_words(self):
        self.aside("14:00:00 to 14:10:00  (no recording of the screen)",
                   "14:10:00 to 14:20:00  (deleted)",
                   "14:20:00 to 14:30:00  (recorded, not read)",
                   "14:40:00 to 14:50:00  (recorded, could not be read)",
                   recorded=[self.stretch(1200, 3600)], deleted=[self.stretch(600, 1200)],
                   unread=[self.stretch(1200, 1800)], failed=[self.stretch(2400, 3000)])

    def test_a_meeting_is_told_with_where_its_transcript_stands(self):
        for state, said in (("ready", "its transcript is ready"),
                            ("running", "its transcript is being made"),
                            ("waiting", "its transcript is not made yet"),
                            ("failed", "its transcript could not be made"),
                            ("unavailable", "no transcript can be made here")):
            with self.subTest(state):
                self.aside(f"14:31:00 to 14:50:00  (a meeting, 20260314T1431-9f2a: {said})",
                           meetings=[met("20260314T1431-9f2a", T0 + 1860, T0 + 3000, state)])

    def test_a_meeting_is_cut_to_what_was_asked(self):
        self.aside("14:00:00 to 15:00:00  (a meeting, m: its transcript is ready)",
                   meetings=[met("m", T0 - 900, T0 + 5400)])

    def test_a_meeting_is_told_from_when_it_began_to_when_it_ended(self):
        """Its recordings go around that, and a stretch can lie in these alone."""
        def recorded(began, ended):
            return [{**met("m", T0 - 900, T0 + 5400), "began": T0 + began, "ended": T0 + ended}]

        self.aside("14:01:33 to 14:03:04  (a meeting, m: its transcript is ready)",
                   meetings=recorded(93, 184))
        self.aside("14:59:59 to 15:00:00  (a meeting, m: its transcript is ready)",
                   meetings=recorded(3599, 3700))
        self.aside("14:00:00 to 14:00:01  (a meeting, m: its transcript is ready)",
                   meetings=recorded(-60, 1))
        for began, ended in ((-60, 0), (3600, 3700)):
            self.aside("", meetings=recorded(began, ended))

    def test_eleven_seconds_without_a_recording_are_told_and_ten_are_not(self):
        for seconds, begins, ends, recorded in (
                (10, 0, 10, [[10, 3600]]), (11, 0, 11, [[11, 3600]]),
                (10, 600, 610, [[0, 600], [610, 3600]]), (11, 600, 611, [[0, 600], [611, 3600]]),
                (10, 3590, 3600, [[0, 3590]]), (11, 3589, 3600, [[0, 3589]])):
            with self.subTest(seconds=seconds, begins=begins):
                self.assertEqual(
                    digest.tell({**asked(), "computers": [computer(
                        recorded=[self.stretch(*one) for one in recorded])]}),
                    "" if seconds == 10 else
                    f"14:{begins // 60:02}:{begins % 60:02} to "
                    f"{14 + ends // 3600}:{ends // 60 % 60:02}:{ends % 60:02}  {NONE}")

    def test_a_computer_of_which_the_stretch_holds_nothing_was_not_recorded_in_it(self):
        self.aside(f"14:00:00 to 15:00:00  {NONE}", recorded=[])

    def test_nothing_is_told_of_the_time_after_now(self):
        one = computer(recorded=[self.stretch(0, 600)])
        for now, rows in ((T0 + 1200.7, [f"14:10:00 to 14:20:00  {NONE}"]), (T0 + 610.0, [""]),
                          (T0 + 300.0, [""])):
            with self.subTest(now=now):
                self.told({**asked(computers=[one]), "now": now}, *rows)

    def test_a_recording_that_begins_after_now_ends_the_time_before_it_at_now(self):
        """The clock of a computer can be ahead of the server's."""
        self.told({**asked(computers=[computer(recorded=[self.stretch(0, 600),
                                                         self.stretch(1500, 1800)])]),
                   "now": T0 + 1200.0}, f"14:10:00 to 14:20:00  {NONE}")

    def test_a_stretch_that_has_not_begun_yet_has_no_text(self):
        self.told({**asked(computers=[computer(recorded=[])]), "now": T0 - 60.0}, "")

    def test_a_deleted_stretch_inside_a_time_without_a_recording_is_told_as_deleted(self):
        self.aside(f"14:10:00 to 14:15:00  {NONE}", "14:15:00 to 14:20:00  (deleted)",
                   f"14:20:00 to 14:30:00  {NONE}",
                   recorded=[self.stretch(0, 600), self.stretch(1800, 3600)],
                   deleted=[self.stretch(900, 1200)])

    def test_the_seconds_between_a_recording_and_a_deleted_stretch_are_no_time_of_their_own(self):
        self.aside("14:10:04 to 14:20:00  (deleted)",
                   recorded=[self.stretch(0, 600), self.stretch(1210, 3600)],
                   deleted=[self.stretch(604, 1200)])

    def test_everything_is_told_in_the_order_of_time(self):
        """Where a meeting began with a window, the meeting is told first."""
        what = asked(shot(0, 600, "Notes"), shot(1200, 1500, "Weekly planning - Call"))
        what["computers"][0].update(
            recorded=[self.stretch(0, 600), self.stretch(1200, 3600)],
            unread=[self.stretch(1500, 3600)],
            meetings=[met("m", T0 + 1200, T0 + 1500)])
        self.told(what, "14:00:00 to 14:10:00  Notes", f"14:10:00 to 14:20:00  {NONE}",
                  "14:20:00 to 14:25:00  (a meeting, m: its transcript is ready)",
                  "14:20:00 to 14:25:00  Weekly planning - Call",
                  "14:25:00 to 15:00:00  (recorded, not read)")

    def test_a_stretch_of_two_days_has_the_date_before_what_is_told_first_of_each(self):
        evening = asked(shot(9 * 3600, 35400, "Notes"), shot(35400, 36600, "Mail"),
                        shot(36600, 37000, "Table"), start=T0 + 9 * 3600, end=T0 + 37800,
                        now=T0 + 40000.0)
        evening["computers"][0].update(recorded=[self.stretch(32400, 37000)])
        self.told(evening, "2026-03-14", "23:00:00 to 23:50:00  Notes",
                  "23:50:00 to 00:10:00  Mail", "2026-03-15", "00:10:00 to 00:16:40  Table",
                  f"00:16:40 to 00:30:00  {NONE}")

    def test_the_day_begins_where_it_does_for_the_one_who_asks(self):
        def between(begins: int) -> dict:
            """The hour from this moment on, the first half of it before one window and the second
            before another."""
            what = asked(shot(begins, begins + 1800, "Notes"),
                         shot(begins + 1800, begins + 3600, "Mail"),
                         start=T0 + begins, end=T0 + begins + 3600, now=T0 + begins + 3600.0)
            what["computers"][0]["recorded"] = [self.stretch(begins, begins + 3600)]
            return what

        evening, night = between(8 * 3600), between(9 * 3600 + 1800)
        self.told(evening, "22:00:00 to 22:30:00  Notes", "22:30:00 to 23:00:00  Mail")
        self.told({**evening, "offset": 90}, "2026-03-14", "23:30:00 to 00:00:00  Notes",
                  "2026-03-15", "00:00:00 to 00:30:00  Mail")
        self.told(night, "2026-03-14", "23:30:00 to 00:00:00  Notes",
                  "2026-03-15", "00:00:00 to 00:30:00  Mail")
        self.told({**night, "offset": -90}, "22:00:00 to 22:30:00  Notes",
                  "22:30:00 to 23:00:00  Mail")

    def test_what_began_before_the_stretch_is_told_under_its_first_day(self):
        what = asked(shot(35000, 36200, "Notes"), start=T0 + 36000, end=T0 + 36000 + 86401,
                     now=T0 + 36200.0)
        what["computers"][0]["recorded"] = [self.stretch(36000, 36200)]
        self.told(what, "2026-03-15", "00:00:00 to 00:03:20  Notes")

    def test_a_stretch_that_ends_at_midnight_has_one_day(self):
        what = asked(shot(32400, 36000, "Notes"), start=T0 + 32400, end=T0 + 36000,
                     now=T0 + 40000.0)
        what["computers"][0]["recorded"] = [self.stretch(32400, 36000)]
        self.told(what, "23:00:00 to 00:00:00  Notes")


class Heading(Case):
    def test_a_picture_has_the_title_that_it_shows_and_none_of_another_one(self):
        """The three are one scene, whose title in the text is that of the first."""
        pictures = [shot(60 * number, 60 * number + 60, title, "the same in all of them")
                    for number, title in enumerate(("Notes", "Mail", "Table"))]
        self.assertEqual(titles(*pictures), ["Notes"])
        for picture, title in zip(pictures, ("Notes", "Mail", "Table")):
            self.assertEqual(digest.heading(pictures, picture["at"]), {"title": title, "own": [0]})

    def test_with_four_scenes_the_line_of_the_desktop_is_no_title_and_with_three_it_is(self):
        panel = [[line("Files", 4, 0)]] * 4
        for windows, title, own in ((4, WINDOWS[1][0], [1]), (3, "Files", [0])):
            pictures = desk(*panel, windows=windows)
            self.assertEqual(digest.heading(pictures, pictures[1]["at"]),
                             {"title": title, "own": own})

    def test_own_names_the_lines_of_the_row_with_the_title_and_no_other(self):
        pictures = [shot(0, 60, line("Mail", 34, 900), line("the same in both", 400),
                         line("Notes", 30, 200)),
                    shot(60, 120, line("the same in both", 400), line("MAIL", 90, 900),
                         line("Notes | Mail", 700), line("notes", 88, 200), line("Mail", 800))]
        for at, title, own in ((T0, "Notes | Mail", [0, 2]), (T0 + 60, "notes | MAIL", [1, 2, 3])):
            self.assertEqual(digest.heading(pictures, at), {"title": title, "own": own})

    def test_a_picture_without_words_has_no_title(self):
        pictures = [shot(0, 60, "Notes"), shot(60, 120), shot(120, 180, "Mail")]
        self.assertEqual(digest.heading(pictures, T0 + 60), {"title": "(no words)", "own": []})

    def test_every_picture_of_the_hour_has_the_title_under_which_the_text_tells_it(self):
        """The search gives the pictures from half an hour before the one to half an hour after."""
        pictures = hour.pictures()
        heads = [row.split("  ", 1) for row in hour.text("whole").split("\n") if row[0] != " "]
        heads = [(when[:8], when[-8:], title) for when, title in heads if title[0] != "("]
        found = {title: 0 for *_, title in heads}
        for picture in pictures:
            second = int(picture["at"]) - T0
            at = f"{14 + second // 3600}:{second // 60 % 60:02}:{second % 60:02}"
            [title] = [title for begins, ends, title in heads if begins <= at < ends]
            near = [other for other in pictures if abs(other["at"] - picture["at"]) <= 1800]
            said = digest.heading(near, picture["at"])
            self.assertEqual(said["title"], title, at)
            self.assertEqual([picture["lines"][place]["text"] for place in said["own"]], [title])
            found[title] += 1
        self.assertEqual(sum(found.values()), 135)
        self.assertNotIn(0, found.values())


class TheHour(Case):
    def test_the_hour_in_the_whole_room(self):
        self.assertEqual(digest.tell(hour.asked()), hour.text("whole"))
        self.assertEqual(len(hour.text("whole")), 10777)


if __name__ == "__main__":
    unittest.main()
