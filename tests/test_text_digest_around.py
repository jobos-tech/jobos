"""That the text of a short stretch leaves out the desktop's own lines (`jobos.server.digest`): they
are learned from the time around the stretch as well, and nothing is told of that time."""

import copy

from jobos.server import digest
from tests import text_digest_hour as hour
from tests.test_text_digest import T0, WINDOWS, Case, asked, computer, line, shot


def part(begins: int, ends: int) -> dict:
    """The invented hour, asked for from one of its minutes to another, with the rest of its
    pictures as the time around."""
    what = hour.asked()
    start, end = hour.START + 60 * begins, hour.START + 60 * ends
    [studio] = what["computers"]
    every = studio["pictures"]
    studio["pictures"] = [picture for picture in every
                          if picture["to"] > start and picture["from"] < end]
    studio["around"] = [picture for picture in every
                        if picture["to"] <= start or picture["from"] >= end]
    studio["recorded"] = [[max(start, since), min(end, until)]
                          for since, until in studio["recorded"] if since < end and until > start]
    studio["meetings"] = [meeting for meeting in studio["meetings"]
                          if meeting["start"] < end and meeting["end"] > start]
    return {**what, "start": start, "end": end}


def window(number: int, begins: float, *own, lasts: float = 60) -> dict:
    """A picture of one of the windows of `WINDOWS`, below the lines `own` of the desktop."""
    title, said = WINDOWS[number]
    return shot(begins, begins + lasts, *own, line(title, 34, 700), line(said, 200))


PANEL = line("Files", 4, 0)


class ThePartsOfTheHour(Case):
    def test_ten_minutes_have_the_titles_of_their_windows_and_no_row_of_the_clock(self):
        for begins, ends, rows, heads in (
                (0, 10, 43, ["14:00:05 to 14:10:00  north-shelves-count.md - Notes"]),
                (14, 24, 117, ["14:14:00 to 14:16:00  Mail - user@example.com",
                               "14:16:00 to 14:24:00  intake_ledger_07.csv - Table"]),
                (40, 50, 10, ["14:40:00 to 14:50:00  (a meeting, 20260314T1431-9f2a: its "
                              "transcript is ready)",
                              "14:40:00 to 14:50:00  Weekly planning - Call"])):
            with self.subTest(begins=begins, ends=ends):
                text = digest.tell(part(begins, ends))
                self.assertEqual([row for row in text.split("\n") if not row.startswith("  ")],
                                 heads)
                self.assertEqual(len(text.split("\n")), rows)
                self.assertNotIn("Activities", text)
                self.assertNotIn("Sat 14 Mar", text)

    def test_the_rows_of_a_part_are_those_that_stood_there_in_its_first_picture_and_later(self):
        self.told(part(40, 50),
                  "14:40:00 to 14:50:00  (a meeting, 20260314T1431-9f2a: its transcript is ready)",
                  "14:40:00 to 14:50:00  Weekly planning - Call", "  = 4 people",
                  "  = Found stock", "  = Seven pallets are booked on Friday",
                  "  = The ledger gets a line of its own for them",
                  "  = Mute | Camera | Share | Leave", "  + South shelves",
                  "  + Counted from the 23rd on", "  + Two people, three days")

    def test_without_the_time_around_it_the_panel_is_the_title(self):
        """What the time around is for. A caller that gives none has the text that it had."""
        for around in ({}, {"around": []}):
            with self.subTest(around=around):
                what = part(40, 50)
                del what["computers"][0]["around"]
                what["computers"][0].update(around)
                rows = digest.tell(what).split("\n")
                self.assertEqual(rows[1], "14:40:00 to 14:50:00  Activities | Sat 14 Mar 14:40")
                self.assertEqual(sum("Sat 14 Mar" in row for row in rows), 10)

    def test_the_whole_hour_is_told_the_same_with_an_empty_time_around(self):
        what = hour.asked()
        what["computers"][0]["around"] = []
        self.assertEqual(digest.tell(what), hour.text("whole"))
        self.assertEqual(digest.tell(what, 3300), hour.text("short"))

    def test_what_it_is_given_stays_as_it_was(self):
        what = part(14, 24)
        kept = copy.deepcopy(what)
        digest.tell(what)
        self.assertEqual(what, kept)


class WhatIsLearned(Case):
    def test_the_scenes_of_the_stretch_and_those_around_it_are_counted_together(self):
        """Four scenes tell the desktop's lines from a window's, wherever they lie, and three do
        not."""
        before, after = window(1, -60, PANEL), window(2, 60, PANEL)
        for around, title in (([window(3, -120, PANEL), before, after], WINDOWS[0][0]),
                              ([before, after, window(3, 120, PANEL)], WINDOWS[0][0]),
                              ([before, after], "Files")):
            with self.subTest(scenes=1 + len(around)):
                rows = digest.tell(asked(computers=[computer(
                    window(0, 0, PANEL), around=around)], end=T0 + 60)).split("\n")
                self.assertEqual(rows[0], f"14:00:00 to 14:01:00  {title}")
                self.assertEqual(len(rows), 2 if title == WINDOWS[0][0] else 3)

    def test_a_window_that_stood_there_before_the_stretch_is_one_scene_with_it(self):
        """The scenes are those of the whole time in its order. Three windows are three scenes,
        also where the stretch begins in the middle of one of them."""
        self.told(asked(computers=[computer(window(0, 0, PANEL), around=[
                      window(1, -120, PANEL), window(0, -60, PANEL), window(2, 60, PANEL)])],
                        end=T0 + 60),
                  "14:00:00 to 14:01:00  Files", f"  = {WINDOWS[0][0]}", f"  = {WINDOWS[0][1]}")

    def test_a_line_of_the_desktop_that_the_stretch_does_not_show_changes_nothing(self):
        """A window that fills the whole screen covers the panel."""
        around = [window(number, 60 * number, PANEL) for number in range(1, 5)]
        self.told(asked(computers=[computer(window(0, 0), around=around)], end=T0 + 60),
                  f"14:00:00 to 14:01:00  {WINDOWS[0][0]}", f"  = {WINDOWS[0][1]}")

    def test_a_line_that_stands_in_the_stretch_alone_is_no_line_of_the_desktop(self):
        """Also where it stood there in each scene of the stretch."""
        note = line("One note", 300)
        around = [window(number, 60 * number) for number in range(1, 5)]
        self.told(asked(computers=[computer(window(0, 0, note), around=around)], end=T0 + 60),
                  f"14:00:00 to 14:01:00  {WINDOWS[0][0]}", f"  = {WINDOWS[0][1]}",
                  "  = One note")

    def test_each_computer_learns_from_its_own_time_around(self):
        around = [window(number, 60 * number, PANEL) for number in range(1, 5)]
        for first, second in ((around, None), (None, around)):
            with self.subTest(first=bool(first)):
                computers = [computer(window(0, 0, PANEL), name=name,
                                      **({"around": near} if near else {}))
                             for name, near in (("studio", first), ("laptop", second))]
                heads = [row for row in digest.tell(asked(computers=computers, end=T0 + 60)).split(
                    "\n") if not row.startswith("  ")]
                self.assertEqual(heads, [
                    "studio:", f"14:00:00 to 14:01:00  {WINDOWS[0][0] if first else 'Files'}",
                    "laptop:", f"14:00:00 to 14:01:00  {WINDOWS[0][0] if second else 'Files'}"])


class WhatIsTold(Case):
    def test_nothing_of_the_time_around_is_told(self):
        """Neither its windows and its rows nor how long a window stood there before and after.
        A row that stood there before is told, because the text has not told it yet."""
        said = "The sum is given without the seven that are missing"
        around = [shot(-60, 0, "Before", said, "Only before"),
                  shot(120, 180, "During", said, "Only after"),
                  *(window(number, 180 + 60 * number) for number in range(4))]
        self.told(asked(computers=[computer(shot(0, 60, "During", said),
                                            shot(60, 120, "During", said, "New"), around=around)],
                        end=T0 + 120),
                  "14:00:00 to 14:02:00  During", f"  = {said}", "  + New")

    def test_a_stretch_without_pictures_has_none_of_those_around_it(self):
        around = [window(number, 60 + 60 * number, PANEL) for number in range(4)]
        self.told(asked(computers=[computer(around=around, recorded=[[T0 + 60, T0 + 300]])],
                        end=T0 + 60),
                  "14:00:00 to 14:01:00  (no recording of the screen)")
