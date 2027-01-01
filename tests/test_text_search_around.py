"""The rows that stand next to the lines of a place (`around` of `text_search.search`): which they
are, in which answers they are, and what is never among them."""

import json
import unittest

from tests.front_case import NOTES, OUT
from tests.test_front_search import Case
from tests.test_text_search_next import Pages
from tests.test_text_search_own import SEARCH
from tests.text_search_case import T0, line

MENU = "File | Edit | Search | View | Document Help"
LETTER = ["thank you for the offer for 24 shelf bays.", "Can you hold the price until 22 January?",
          "I still need the drawings of the end frames.", "Best regards"]


def letter() -> list[dict]:
    """A letter in an editor, with the places that a recognizer gave for it on a screen of 1920
    pixels. Each entry of the menu is a line of its own."""
    return [line("Applications", 1, 0, 23), line("offer.txt - Editor", 4, 136, 17),
            line("Home", 100, 42), line("File System", 200, 22, 25),
            line("offer.txt - Editor", 302, 802, 17), line("x", 300, 1235, 21),
            *(line(entry, 328, left, 17) for entry, left in zip(
                MENU.split(" | "), (644, 684, 723, 784, 830))),
            line("Dear Ada,", 350, 639, 23),
            *(line(text, top, 639, 23) for text, top in zip(LETTER, (369, 386, 404, 422))),
            line("Line 1 of 5", 980, 640)]


class TheRows(Case):
    def around(self, question: str, *pictures, **more) -> list[str]:
        self.shown(T0, *pictures, ended=T0 + 60)
        [place] = self.places(question, **more)
        return place["around"]

    def test_a_letter_goes_on_below_the_line_that_was_found(self):
        """Nine lines would end before the one that counts: the menu alone has five."""
        self.assertEqual(self.around("ada", (0, letter())), [
            "Home", "File System", "offer.txt - Editor | x", MENU, *LETTER, "Line 1 of 5"])

    def test_they_are_the_nine_nearest_from_the_top(self):
        """Of two that are as near it is the one below."""
        said = [f"number {number}" for number in range(40)]
        said[20] = "the count"
        self.assertEqual(self.around("count", (0, said)),
                         [f"number {number}" for number in (16, 17, 18, 19, 21, 22, 23, 24, 25)])

    def test_the_nearest_to_any_of_the_lines_count(self):
        said = [f"number {number}" for number in range(40)]
        said[10] = said[30] = "the count"
        self.assertEqual(self.around("count", (0, said)),
                         [f"number {number}" for number in (8, 9, 11, 12, 13, 28, 29, 31, 32)])

    def test_they_have_nine_hundred_characters_together_and_none_is_cut_for_it(self):
        """A row by itself has two hundred at the most, as in the text of a stretch."""
        said = [f"{number} " + "x" * 177 for number in range(10, 20)]
        said[4] = "the count"
        self.assertEqual(self.around("count", (0, ["Notes", *said])),
                         [said[number] for number in (2, 3, 5, 6, 7)])
        self.shown(T0 + 100, (0, ["Notes", "the sum", "y" * 201]), ended=T0 + 160)
        self.assertEqual(self.places("sum")[0]["around"], ["y" * 197 + "..."])

    def test_the_row_of_a_table_is_given_with_what_stands_beside_the_word(self):
        cells = [line(text, 200 + 30 * row, 100 + 300 * column)
                 for row, texts in enumerate((("shelf", "boxes", "pallets"), ("row C", "305", "7"),
                                              ("row D", "289", "6")))
                 for column, text in enumerate(texts)]
        self.assertEqual(self.around("row d", (0, [line("Table", 20), *cells])),
                         ["shelf | boxes | pallets", "row C | 305 | 7", "row D | 289 | 6"])

    def test_a_line_with_a_word_that_is_not_given_is_among_them(self):
        said = ["Notes", "row A: 312", "row B: 298", "row C: 305", "row D: 289", "sum: 1204"]
        self.shown(T0, (0, said), ended=T0 + 60)
        [place] = self.places("row")
        self.assertEqual([one["text"] for one in place["lines"]], said[1:4])
        self.assertEqual((place["more_lines"], place["around"]), (1, said[4:]))

    def test_with_the_word_in_the_title_alone_they_are_the_rows_next_to_that(self):
        said = [line("north.md", 34, 700),
                *(line(f"number {at}", 60 + 30 * at) for at in range(12))]
        self.shown(T0, (0, said), ended=T0 + 60)
        [place] = self.places("north")
        self.assertEqual((place["title"], place["lines"]), ("north.md", []))
        self.assertEqual(place["around"], [f"number {at}" for at in range(9)])

    def test_a_screen_with_nothing_else_has_none(self):
        self.assertEqual(self.around("one", (0, ["Notes", "one"])), [])


class WhereTheyAreGiven(Pages, Case):
    def test_only_where_an_answer_has_three_places_at_the_most_and_no_older_one(self):
        for number in range(4):
            self.shown(T0 + 100 * number, (0, ["Notes", "one", f"number {number}"]),
                       ended=T0 + 100 * number + 50)

        def given(**more) -> tuple[list, bool]:
            answer = self.search("one", **more)
            return [place.get("around") for place in answer["places"]], answer["next"] is not None

        self.assertEqual(given(), ([None] * 4, False))
        self.assertEqual(given(start=T0 + 100), ([["number 3"], ["number 2"], ["number 1"]], False))
        self.assertEqual(given(limit=3), ([None] * 3, True))
        self.assertEqual(given(limit=3, after=self.search("one", limit=3)["next"]), ([None], False),
                         "the question has four places, and this is the last of them")

    def test_a_place_that_shows_the_page_of_jobos_has_none_and_does_not_count(self):
        """What stands there is what somebody looked for, and what the page found. Who looks there
        often has many such places."""
        self.shown(T0, (0, ["one", "two"]), *((60 * number, ["one" if number % 2 else "-", "three"])
                                              for number in range(1, 9)), ended=T0 + 600)
        self.noted((0, NOTES), (59, SEARCH), end=600)
        self.assertEqual([(place["own"], place.get("around")) for place in self.places("one")],
                         [(False, ["two"])] + 4 * [(True, None)])


class WhatIsNeverAmongThem(Case):
    def test_a_moment_at_which_something_was_left_out(self):
        """Nothing tells whose the other rows are, and a panel has the name of every window."""
        self.shown(T0, (0, letter()), ended=T0 + 300)
        self.noted((0, OUT), end=300)
        [place] = self.places("ada")
        self.assertEqual(place["title"], "(left out)")
        self.assertNotIn("around", place)

    def test_the_lines_of_the_desktop(self):
        """Four scenes tell them from those of a window."""
        for number in range(4):
            self.shown(T0 + 300 * number, (0, [line("Files", 4, 0), line(f"{number}.md", 34, 700),
                                               line(f"{number} of {'abcd'[number] * 30}", 200),
                                               line("Trash", 240, 20)]),
                       ended=T0 + 300 * number + 60)
        [place] = self.places("aaa")
        self.assertEqual((place["title"], place["around"]), ("0.md", []))

    def test_but_a_window_that_stood_there_all_the_time_is_not_taken_for_the_desktop(self):
        """As on a second screen. Its line that was found would be one of the desktop as well."""
        for number in range(4):
            self.shown(T0 + 300 * number, (0, [line(f"{number}.md", 34, 700),
                                               line("abcd"[number] * 200, 300, 900),
                                               line("gate code", 200), line("4711", 240)]),
                       ended=T0 + 300 * number + 290)
        for place in self.places("gate", start=T0 + 900):
            self.assertIn("4711", place["around"])

    def test_what_a_person_deleted(self):
        self.shown(T0, (0, ["Notes", "Dear Ada,", "the old price"]), ended=T0 + 300)
        self.shown(T0 + 300, (0, ["Notes", "Dear Ada,", "the new price"]), ended=T0 + 600)
        self.assertEqual(self.places("ada")[0]["around"], ["the new price"])
        self.delete(T0 + 310, T0 + 590)
        answer = self.search("ada")
        self.assertEqual(answer["places"][0]["around"], ["the old price"])
        self.assertNotIn("new price", json.dumps(answer))


if __name__ == "__main__":
    unittest.main()
