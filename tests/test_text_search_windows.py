"""Words that stood in two windows one after the other (`jobos.server.text_search.search`): each
window is a place of its own where it showed a line with one of them that the next one does not
show."""

import random
import unittest

from tests import test_text_cli
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.test_front_search import Case
from tests.test_text_search_next import Pages
from tests.text_search_case import P, T0, WAITS, line

PANEL = line("Applications", 4, 0)
COUNT = ("mousepad", "Mousepad", "~/count.txt - Mousepad")
CHAT = ("firefox", "Firefox", "Warehouse team | Chat \u2014 Mozilla Firefox")
ROWS = ["row A: 312 boxes", "row C: 305 boxes, counted twice"]
ASKED = "Can you send me the number of boxes in row C?"


def titled(title: str) -> tuple[str, str, str]:
    """A window of the browser with this title."""
    return "firefox", "Firefox", title


class TwoWindows(Case):
    def said(self, question: str, **more) -> list[tuple]:
        """Of each place from when to when it is, its title and its lines."""
        return [(place["from"] - T0, place["to"] - T0, place["title"],
                 [one["text"] for one in place["lines"]])
                for place in self.places(question, **more)]

    def test_a_word_that_stands_in_both_is_found_in_both(self):
        self.shown(T0, (0, ROWS[:1]), (30, ROWS), (120, ASKED), (150, "-"), ended=T0 + 300)
        self.noted((0, COUNT), (119, CHAT), end=300)
        chat, count = (120, 150, "Firefox: " + CHAT[2], [ASKED]), "Mousepad: " + COUNT[2]
        self.assertEqual(self.said("boxes"), [chat, (0, 120, count, ROWS)])
        self.assertEqual(self.said("305"), [(30, 120, count, ROWS[1:])])
        self.assertEqual({place["more_lines"] for place in self.places("boxes")}, {0})

    def test_a_line_with_one_of_several_words_counts_and_one_with_none_does_not(self):
        self.shown(T0, (0, ["row A", "312 boxes", "File"]), (60, ["row A", "312 boxes", "Reply"]),
                   (120, ["row A", "298 boxes", "File"]), ended=T0 + 180)
        self.noted((0, COUNT), (60, CHAT), (120, MAIL), end=180)
        self.assertEqual(self.found("row boxes"), [(120, 180), (0, 120)])

    def test_what_stands_in_both_pictures_holds_nothing_together(self):
        """The menu of a panel has a letter that is looked for, and a button of the panel or a tab
        of the browser the title of the other window."""
        for beside in ("Applications", "row C, boxes - Mous...", "row C, boxes \u00d7"):
            with self.subTest(beside=beside):
                self.studio = self.client = self.paired(beside)
                self.shown(T0, (0, [beside, "", *ROWS]), (60, [beside, "", ASKED]), ended=T0 + 120)
                self.noted((0, COUNT), (60, CHAT), end=120)
                self.assertEqual(self.found("row c", clients=[self.client.id]),
                                 [(60, 120), (0, 60)])

    def test_nor_does_it_part_anything(self):
        """A word that stands in the panel all day is one place, whatever window comes to the front.
        A window that has it as well is a place where the next one has no more than the panel."""
        self.shown(T0, (0, [PANEL]), (60, [PANEL]), (120, [PANEL, line("applications of May")]),
                   (180, [PANEL]), (240, [PANEL]), ended=T0 + 300)
        self.noted((0, MAIL), (60, NOTES), (120, SHEET), (180, MAIL), (240, NOTES), end=300)
        self.assertEqual(self.found("applications"), [(180, 300), (0, 180)])

    def test_the_same_lines_under_another_title_are_one_place(self):
        """The title of a page counts what is not read yet, and one more message has come. A window
        stands beside another one, and now that one is in front."""
        self.shown(T0, (0, ROWS[:1]), (60, ROWS), ended=T0 + 120)
        for windows in ((titled("(1) Chat"), titled("(2) Chat")), (COUNT, CHAT)):
            with self.subTest(windows=windows):
                self.noted((0, windows[0]), (60, windows[1]), end=120)
                self.assertEqual(self.found("boxes"), [(0, 120)])

    def test_a_line_that_is_typed_is_one_place_also_where_the_title_is_marked_meanwhile(self):
        """An editor puts a mark before the title with the first letter that is typed, and takes it
        away when the text is saved."""
        typed = [f"row C: 305 boxes{', counted twice'[:number]}" for number in (0, 5, 9, 15)]
        self.shown(T0, *((20 * number, text) for number, text in enumerate(typed)), ended=T0 + 80)
        name = "count.txt - Mousepad"
        for titles in ((name,) * 4, ("Untitled 1", "*Untitled 1", "*Untitled 1", "Untitled 1"),
                       (name, "*" + name, name, "\u25cf " + name)):
            with self.subTest(titles=titles):
                self.noted(*((20 * number, ("mousepad", "Mousepad", title))
                             for number, title in enumerate(titles)), end=80)
                self.assertEqual(self.found("boxes"), [(0, 80)])

    def test_a_window_is_its_application_and_its_title(self):
        self.shown(T0, (0, "one a"), (60, "one b"), ended=T0 + 120)
        both, second = [(0, 120)], [(60, 120), (0, 60)]
        for before, after, there in (
                (CHAT, CHAT, both),
                (titled("ledger 07.csv"), titled("ledger 08.csv"), second),
                (titled("Chat"), ("chromium", "Chromium", "Chat"), second),
                (("editor", "Text Editor", None), ("editor", "Text Editor", None), both),
                (("editor", "Text Editor", None), ("mail", "Mail", None), second),
                (OUT, MAIL, second), (OUT, OUT, both)):
            with self.subTest(before=before, after=after):
                self.noted((0, before), (60, after), end=120)
                self.assertEqual(self.found("one"), there)

    def test_a_time_of_which_nobody_noted_a_window_is_as_before(self):
        self.shown(T0, (0, "one a"), (60, "one b"), (120, "one c"), ended=T0 + 180)
        self.assertEqual(self.found("one"), [(0, 180)])
        self.take(self.log((0, MAIL), end=50))
        self.assertEqual(self.found("one"), [(0, 180)], "nobody knows where the last one stood")
        self.studio = self.client = self.paired("another")
        self.shown(T0, (0, "one a"), (60, "one b"), (120, "one c"), ended=T0 + 180)
        self.take(self.log((119, MAIL), start=119, end=180))
        self.assertEqual(self.found("one", clients=[self.client.id]), [(0, 180)])

    def test_the_other_window_can_come_with_the_next_recording(self):
        self.shown(T0, (0, "one a"), ended=T0 + P + 3)
        self.shown(T0 + P, (0, "one b"), ended=T0 + 2 * P)
        self.noted((0, NOTES), (P, MAIL), end=2 * P)
        self.assertEqual(self.found("one"), [(P, 2 * P), (0, P)])
        self.noted((0, NOTES), end=2 * P)
        self.assertEqual(self.found("one"), [(0, 2 * P)])

    def test_the_window_is_known_between_two_files_of_the_log(self):
        """The log goes into a new file when the recording does, and can be some seconds late."""
        self.shown(T0, (0, "one a"), (290, "one b", 299.5), ended=T0 + P)
        self.shown(T0 + P, (0, "one c", 0.2), (60, "-"), ended=T0 + 2 * P)
        self.take(self.log((0, MAIL), (289, NOTES), end=298),
                  self.log((303, NOTES), start=303, end=2 * P))
        self.assertEqual(self.found("one"), [(290, 360), (0, 290)])
        self.assertEqual(self.found("one", end=T0 + P), [(290, 300), (0, 290)])

    def test_a_picture_that_waits_between_the_two_changes_nothing(self):
        self.shown(T0, (0, "one a"), (60, WAITS), (120, "one b"), ended=T0 + 180)
        self.noted((0, NOTES), (90, MAIL), end=180)
        self.assertEqual(self.found("one"), [(120, 180), (0, 60)])

    def test_it_is_the_picture_that_is_shown_which_counts(self):
        """What the mail had stands in the next picture too, and is scrolled out of the one that the
        place shows."""
        self.shown(T0, (0, "one a"), (60, ["one a", "one b"]), (120, "one b"), ended=T0 + 180)
        self.noted((0, MAIL), (60, NOTES), end=180)
        self.assertEqual(self.found("one"), [(60, 180), (0, 60)])

    def test_a_window_that_was_covered_for_a_moment_is_one_place(self):
        """A dialog stood over it, which shows no line that the last picture lacks."""
        self.shown(T0, (0, "one a"), (60, "one b"), (120, "one b"), ended=T0 + 180)
        self.noted((0, NOTES), (60, ("editor", "Text Editor", "Save as")), (120, NOTES), end=180)
        self.assertEqual(self.found("one"), [(0, 180)])

    def test_another_reading_of_a_line_is_the_same_line_and_another_number_is_not(self):
        for before, after, there in (("w Plywood - one", "wplywood  -one \u00d7", [(0, 120)]),
                                     ("one: 305", "one: 306", [(60, 120), (0, 60)])):
            with self.subTest(before=before):
                self.studio = self.client = self.paired(before)
                self.shown(T0, (0, before), (60, after), ended=T0 + 120)
                self.noted((0, NOTES), (60, MAIL), end=120)
                self.assertEqual(self.found("one", clients=[self.client.id]), there)

    def test_two_windows_of_one_application_are_two_places_in_a_search_there(self):
        self.shown(T0, (0, "one a"), (60, "one b"), ended=T0 + 120)
        self.noted((0, titled("a")), (60, titled("b")), end=120)
        self.assertEqual(self.found("one", app="firefox"), [(60, 120), (0, 60)])

    def test_the_window_is_the_one_of_the_title_also_where_the_picture_reaches_beyond_the_end(self):
        """A picture stands from before the moment at which it was taken, and the stretch that is
        asked about can end there."""
        self.shown(T0, (0, "one a"), (60, "one b", 160), ended=T0 + 200)
        self.noted((0, NOTES), (100, MAIL), end=200)
        for end in (200, 90):
            self.assertEqual(self.found("one", end=T0 + end), [(60, end), (0, 60)])
            self.assertEqual([title for *_, title, _ in self.said("one", end=T0 + end)],
                             ["Mail: " + MAIL[2], "Text Editor: " + NOTES[2]])


class OneAtATime(Case, Pages):
    """All answers together are the whole list, however many places each has."""

    LINES = ("one a", "one b", "one c", "one 1", "one 2")
    WINDOWS = (NOTES, MAIL, OUT, titled("a"), titled("*a"), titled("b"))

    def chance(self, rng: random.Random) -> list[dict]:
        """Three recordings of a new computer, whose pictures and windows change by chance. Returns
        what is known of each picture that was read, in the order of time."""
        self.studio = self.client = self.paired(f"studio {rng.random()}")
        made, windows = [], []
        for start in (0, P, 2 * P):
            moments = [0, *sorted(rng.sample(range(5, P, 5), rng.randint(1, 9)))]
            shown = [(at, WAITS if rng.random() < 0.1 else
                      rng.sample(self.LINES, rng.randint(1, 3)) if rng.random() < 0.9 else ["-"])
                     for at in moments]
            for number, (at, lines) in enumerate(shown):
                if number == 0 or rng.random() < 0.7:
                    windows.append((start + at, rng.choice(self.WINDOWS)))
                if lines != WAITS:
                    made.append({"from": start + at, "to": start + [*moments, P][number + 1],
                                 "lines": set(lines) - {"-"}, "window": windows[-1][1]})
            self.shown(T0 + start, *shown, ended=T0 + start + P)
        self.noted(*windows, end=3 * P)
        return made

    @staticmethod
    def by_the_rule(pictures: list[dict]) -> list[tuple]:
        """From when to when each place is, the newest first."""
        def window(one: dict) -> tuple:
            return one["window"][1], (one["window"][2] or "").strip("*")

        places: list[list[dict]] = []
        for one in reversed(pictures):
            before = places[-1] if places else []
            if not one["lines"]:
                places.append([])
            elif before and (window(one) == window(before[0])
                             or one["lines"] <= before[0]["lines"]):
                before.append(one)
            else:
                places.append([one])
        return [(place[-1]["from"], place[0]["to"]) for place in places if place]

    def test_every_answer_goes_on_where_the_one_before_it_ended(self):
        rng, parted = random.Random(20261231), 0
        for number in range(60):
            pictures = self.chance(rng)
            asked = {"clients": [self.client.id]}
            expected = self.by_the_rule(pictures)
            with self.subTest(number=number):
                self.assertEqual(self.found("one", limit=100, **asked), expected)
                whole = self.places("one", limit=100, **asked)
                for limit in (1, 2, 5):
                    pages = self.pages("one", limit, **asked)
                    self.assertEqual([place for page in pages for place in page], whole, limit)
            parted += sum(newer[0] == older[1] for newer, older in zip(expected, expected[1:]))
        self.assertGreater(parted, 200)

    def test_so_does_one_in_an_application_that_was_left_and_came_back(self):
        """The picture is taken after that, and stands for the time before it as well."""
        self.shown(T0, (0, "one", 160), (200, "-"), ended=T0 + 300)
        self.noted((0, SHEET), (100, MAIL), (103, SHEET), end=300)
        whole = [(103, 200), (0, 100)]
        self.assertEqual(self.found("one", app="calc"), whole)
        self.assertEqual([(place["from"] - T0, place["to"] - T0)
                          for page in self.pages("one", 1, app="calc") for place in page], whole)
        self.assertEqual(self.found("one", app="calc", end=T0 + 102), [(0, 100)])


class TheCommand(Log, test_text_cli.CommandCase):
    began = T0

    def test_it_names_each_of_the_two_with_its_lines(self):
        self.client = self.studio
        self.shown(T0, (0, ROWS), (120, ASKED), (150, "-"), ended=T0 + 300)
        self.noted((0, COUNT), (119, CHAT), end=300)
        said = self.printed("search", "acme", "boxes")
        self.assertIn('"boxes" stood on the screen 2 times, the newest first:', said)
        there = "\n".join(said)
        for title, lines in ((CHAT[2], [ASKED]), (COUNT[2], ROWS)):
            for one in (title, *lines):
                self.assertEqual(there.count(one), 1, one)
        self.assertLess(there.index(ASKED), there.index(ROWS[0]))


if __name__ == "__main__":
    unittest.main()
