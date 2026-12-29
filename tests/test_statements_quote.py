"""What a word is, and whether a quote stands in a transcript or in a document
(`jobos.server.statements`), on texts and turns alone."""

import unicodedata
import unittest

from jobos.server import clock
from jobos.server.statements import (
    bad_quote, found, no_quote_in_document, no_quote_in_meeting, place, stands, words)

T0 = 1773483300  # 2026-03-14 10:15:00 UTC

TABLE = (
    ("I\u2019ll send it, by Friday.", "i'll send it by friday", True),
    ("I'll send it by Friday", "Ill send it by Friday", False),
    ("we are unable to ship it", "able to ship it", False),
    ("the twenty-third of March", "the twenty third of March", True),
    ("at 16:00 on Fridays", "at 1600 on Fridays", False),
    ("the r\u00e9sum\u00e9 of Ada Byron", "the resume of Ada Byron", False),
    ("\u91d1\u66dc\u65e5\u307e\u3067\u306b\u9001\u308a\u307e\u3059",
     "\u91d1\u66dc\u65e5\u307e\u3067\u306b\u9001\u308b", False),
)
"""A source, a quote, and whether the quote stands there."""

SPACELESS = ((0x0E00, 0x0EFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x3040, 0x30FF),
             (0x3400, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF))
"""The scripts that are written without spaces, from their first sign to their last."""


def turns(*said):
    """Turns as a transcript has them, each from its second, its length, its side and its text."""
    return [{"start": round(T0 + second, 2), "end": round(T0 + second + long, 2), "side": side,
             "text": text} for second, long, side, text in said]


class Words(unittest.TestCase):
    def test_each_line_of_the_table_of_words(self):
        for source, quote, there in TABLE:
            with self.subTest(source=source, quote=quote):
                self.assertIs(stands(words(quote), words(source)), there)
                self.assertIs(found(source, quote) is not None, there)
                self.assertIs(place(turns((0, 2, "me", source)), quote) is not None, there)

    def test_a_word_goes_on_over_letters_digits_and_the_marks_behind_them(self):
        for text, cut in (
                ("I\u2019ll send it, by Friday.", ["i'll", "send", "it", "by", "friday"]),
                ("Yard 7b, bay A4!", ["yard", "7b", "bay", "a4"]),
                ("twenty-third", ["twenty", "third"]),
                ("16:00", ["16", "00"]),
                ("caf\u00e9 cafe\u0301 CAFE\u0301", ["caf\u00e9"] * 3),
                ("\u0663\u0664 \u0915\u093f\u0932\u094b", ["\u0663\u0664",
                                                          "\u0915\u093f\u0932\u094b"]),
                ("7\u0307b", ["7\u0307b"]),
                ("Stra\u00dfe STRASSE", ["strasse"] * 2),
                (" \n\t", []), ("", [])):
            with self.subTest(text=text):
                self.assertEqual(words(text), cut)

    def test_a_mark_an_apostrophe_and_a_fraction_without_a_letter_are_no_word(self):
        for text, cut in (
                ("\u0301 a", ["a"]), ("- \u0301", []), ("x' \u0301y", ["x", "y"]),
                ("' \u2019 \u02bc", []), ("'tis the dogs' own", ["tis", "the", "dogs", "own"]),
                ("rock \u2019n\u2019 roll", ["rock", "n", "roll"]), ("the '90s", ["the", "90s"]),
                ("5'9 80's", ["5", "9", "80", "s"]), ("a''b", ["a", "b"]),
                ("\u02bctwas", ["twas"]), ("2\u00bd m\u00b2 for \u20ac5", ["2", "m", "for", "5"]),
                ("\u00bd", [])):
            with self.subTest(text=text):
                self.assertEqual(words(text), cut)
        with self.subTest("the three apostrophes are one, also behind a mark"):
            self.assertEqual(words("e\u0301'a e\u0301\u2019a \u00e9\u02bca"), ["\u00e9'a"] * 3)

    def test_a_script_without_spaces_is_compared_sign_by_sign_with_its_marks(self):
        water = "\u0e19\u0e49\u0e33"     # three signs, of which the second is a mark
        for text, cut in (
                (water, ["\u0e19\u0e49", "\u0e33"]),
                (f"PC{water}7", ["pc", "\u0e19\u0e49", "\u0e33", "7"]),
                ("\u304b\u3099\u304c", ["\u304c", "\u304c"]),
                ("\u7b2c3\u56de", ["\u7b2c", "3", "\u56de"]),
                ("l'\u91d1", ["l", "\u91d1"]), ("\u91d1'a", ["\u91d1", "a"]),
                ("\u0e53\u0e54", ["\u0e53\u0e54"])):
            with self.subTest(text=text):
                self.assertEqual(words(text), cut)
        self.assertIsNotNone(found("\u91d1\u66dc\u65e5\u307e\u3067\u306b\u9001\u308a\u307e\u3059",
                                   "\u66dc\u65e5\u307e\u3067"))

    def test_the_letters_of_these_scripts_are_words_by_themselves_and_no_others(self):
        """Every letter there is up to U+FFFF, and those at the ends of the scripts behind it."""
        behind = [code for first, last in (SPACELESS[-1], (0x10000, 0x1FFFF))
                  for code in (*range(first, first + 300), *range(last - 300, last + 1))]
        wrong = []
        for code in (*range(0x10000), *behind, 0x2A6D6, 0x3134A, *range(0x40000, 0x40010)):
            if unicodedata.category(chr(code))[0] == "L" and code != 0x2BC:
                alone = any(first <= code <= last for first, last in SPACELESS)
                if len(words(chr(code) * 2)) != (2 if alone else 1):
                    wrong.append(f"U+{code:04X}")
        self.assertEqual(wrong, [])

    def test_no_words_stand_nowhere(self):
        self.assertFalse(stands([], ["a", "b"]))
        self.assertFalse(stands(["a"], []))
        self.assertTrue(stands(["a", "a", "b"], ["a", "a", "a", "b"]))


class InAMeeting(unittest.TestCase):
    def test_a_word_left_out_added_or_exchanged_is_refused(self):
        said = turns((0, 3, "me", "Well, it is not ready for the yard."))
        self.assertEqual(place(said, "it is NOT ready, for the yard"),
                         (0, "me", T0, T0 + 3, "it is not ready for the yard"))
        for quote in ("it is ready for the yard", "it is not yet ready for the yard",
                      "it was not ready for the yard", "it is not ready for the yard today",
                      "ready for the yard it is not"):
            with self.subTest(quote=quote):
                self.assertIsNone(place(said, quote))

    THREE = ((0, 2, "them", "And the pilot?"), (3, 3, "me", "So, we start the pilot"),
             (6.5, 2, "me", "on the twenty-third,"), (9, 3.25, "me", "with two yards. Good."))

    def test_a_quote_over_three_turns_of_one_side_is_found_and_keeps_its_line_breaks(self):
        self.assertEqual(
            place(turns(*self.THREE), "we start the pilot on the twenty third with two yards"),
            (1, "me", T0 + 3, T0 + 12.25,
             "we start the pilot\non the twenty-third,\nwith two yards"))
        two = place(turns(*self.THREE), "the twenty third with")
        self.assertEqual((two.turn, two.at, two.until, two.passage),
                         (2, T0 + 6.5, T0 + 12.25, "the twenty-third,\nwith"))

    def test_the_stretch_covers_every_turn_of_the_quote(self):
        """Also where a recognizer lets a turn end after the one that follows it."""
        said = turns((0, 9, "me", "we start the pilot"), (2, 3, "me", "on the twenty-third"))
        self.assertEqual(place(said, "the pilot on the")[2:4], (T0, T0 + 9))

    def refused(self, said, quote, side=None):
        """The sentence with which a quote is refused that does not stand in the meeting."""
        self.assertIsNone(place(said, quote, side=side))
        refusal = no_quote_in_meeting("20260314T1015-9f3a", said, quote,
                                      clock.by_zone("acme", "UTC"), side)
        self.assertEqual((refusal.status, refusal.code, refusal.more), (422, "no_quote", {}))
        return str(refusal)

    PIECES = ("these words stand in the meeting 20260314T1015-9f3a at {}, but not in one piece: "
              "the other side speaks between them, or more than 10 seconds pass. Quote one piece")

    def test_a_yes_of_the_other_side_in_between_makes_two_quotes_and_the_refusal_says_so(self):
        said = turns((61, 3, "me", "So we start the pilot"), (64, 1, "them", "Yes."),
                     (65, 3, "me", "on the twenty-third"))
        quote = "we start the pilot on the twenty third"
        for side in (None, "me"):
            self.assertEqual(self.refused(said, quote, side), self.PIECES.format("10:16:01"))
        self.assertEqual(place(said, "we start the pilot").until, T0 + 64)
        self.assertEqual(place(said, "on the twenty third").turn, 2)
        said[1]["text"] = "..."
        self.assertEqual(self.refused(said, quote), self.PIECES.format("10:16:01"),
                         "a turn without a word stands between them too")
        self.assertIn("this quote does not stand in the meeting",
                      self.refused(said, quote, "them"), "it is of the other side")
        again = turns((90, 3, "me", "We start the pilot"), (110, 3, "me", "on the twenty-third"))
        self.assertEqual(self.refused(said + again, quote), self.PIECES.format("10:16:01"),
                         "the first of two")

    def test_ten_seconds_between_two_turns_are_one_quote_and_eleven_are_two(self):
        """At every hundredth of a second, which a computer's numbers do not hold exactly."""
        quote = "the pilot on the"
        for hundredth in range(100):
            for wait, there in ((10, True), (10.01, False), (11, False)):
                said = turns((0, 2 + hundredth / 100, "me", "we start the pilot"),
                             (2 + hundredth / 100 + wait, 2, "me", "on the twenty-third"))
                with self.subTest(hundredth=hundredth, wait=wait):
                    self.assertIs(place(said, quote) is not None, there)
        self.assertEqual(self.refused(said, quote), self.PIECES.format("10:15:00"))

    TWICE = ((0, 2, "me", "Yes, that works for me."), (30, 2, "them", "that works for me"),
             (60, 2, "me", "Right. That works for me"))

    def test_words_said_twice_are_found_first_or_nearest_to_the_time_that_is_named(self):
        said = turns(*self.TWICE)
        for near, turn in ((None, 0), (T0 - 100, 0), (T0 + 14, 0), (T0 + 15, 0), (T0 + 16, 1),
                           (T0 + 45, 1), (T0 + 46, 2), (T0 + 9999, 2)):
            with self.subTest(near=near):
                self.assertEqual(place(said, "that works for me", near).turn, turn)

    def test_the_time_that_is_named_is_that_at_which_a_turn_begins(self):
        """The transcript shows it in whole seconds, so it can lie within the turn before."""
        said = turns((0, 5.6, "me", "that works for me"), (5.7, 2, "me", "that works for me"))
        self.assertEqual(place(said, "that works for me", T0 + 5).turn, 1)

    def test_the_same_words_at_one_moment_are_told_apart_by_their_side(self):
        said = turns((0, 2, "them", "that works for me"), (0, 2, "me", "that works for me"))
        for side, turn in ((None, 0), ("them", 0), ("me", 1)):
            for near in (None, T0):
                with self.subTest(side=side, near=near):
                    there = place(said, "that works for me", near, side)
                    self.assertEqual((there.turn, there.side), (turn, side or "them"))

    def test_words_of_the_other_side_are_refused_and_the_refusal_names_that_side(self):
        said = turns((61, 3, "me", "So we start the pilot."), (70, 2, "them", "Start the engine."))
        self.assertEqual(self.refused(said, "we start the pilot", "them"),
                         "these words stand in the meeting 20260314T1015-9f3a at 10:16:01 on the "
                         "side me, and not on the side them")

    def test_two_words_501_characters_and_a_passage_of_1001_are_refused(self):
        self.assertEqual(bad_quote("start, today!"), "a quote has three words at least")
        self.assertIsNone(bad_quote("we start today"))
        self.assertIsNone(bad_quote("we start " + "x" * 491))
        self.assertEqual(bad_quote("we start " + "x" * 492),
                         "the quote has 501 characters and may have 500")
        for long, there in ((1000, True), (1001, False)):
            source = f"we start{'.' * (long - 13)}today"
            with self.subTest(long=long):
                self.assertIs(place(turns((0, 2, "me", source)), "we start today") is not None,
                              there)
                self.assertIs(found(source, "we start today") is not None, there)
        said = turns((0, 2, "me", source), (9, 2, "me", "We start today."))
        self.assertEqual(place(said, "we start today").turn, 1, "another place still counts")
        self.assertIn('has "we start" at 10:15:00. Quote the words as',
                      self.refused(said[:1], "we start today"), "it is in one piece")

    def test_a_refusal_names_the_turn_that_has_most_of_the_quote(self):
        said = turns((0, 2, "them", "Do we start the pilot soon?"),
                     (701, 4, "me", "So we start the pilot on the twenty-third with the two "
                                    "northern yards."),
                     (800, 4, "them", "We start the pilot."))
        ends = "Quote the words as the transcript has them, without leaving any out"
        self.assertEqual(
            self.refused(said, "we start the pilot on the twenty fourth"),
            "this quote does not stand in the meeting 20260314T1015-9f3a, whose transcript has "
            "\"So we start the pilot on the twenty-third with the two northern yards.\" at "
            f"10:26:41. {ends}")
        self.assertIn('has "Do we start the pilot soon?" at 10:15:00.',
                      self.refused(said, "we start the engine"),
                      "the first of two that have as much")
        for quote in ("the pilot is ready", "nobody has said a word of this"):
            self.assertEqual(self.refused(said, quote),
                             f"this quote does not stand in the meeting 20260314T1015-9f3a. {ends}")

    def test_of_a_run_over_two_turns_the_refusal_names_the_one_that_has_more_of_it(self):
        said = turns((61, 3, "me", "So we start"), (65, 3, "me", "the pilot on\nFriday"))
        self.assertIn('has "the pilot on Friday" at 10:16:05.',
                      self.refused(said, "we start the pilot on Thursday"))
        self.assertIn('has "So we start" at 10:16:01.',
                      self.refused(said, "we start the engine or we start the wrong pilot"),
                      "both have as much")

    def test_a_refusal_repeats_200_characters_of_a_turn_around_the_words_it_is_about(self):
        before, run, behind = "one two " * 60, "we start the pilot", " nine ten" * 60
        for text, begins, ends in ((before + run + behind, 91, 91), (run + behind, 0, 182),
                                   (before + run, 182, 0),
                                   ("something " * 30 + "abcd " + run, 175, 0)):
            # The words of the turns around this one, which are of the same piece, are not its own.
            said = turns((0, 1, "me", "no no no"), (1, 8, "me", text), (9, 1, "me", "no no no"))
            shown = self.refused(said, "we start the pilot soon").split('"')[1]
            with self.subTest(begins=begins, ends=ends):
                self.assertIn(f" {shown} ", f" {text} ", "it begins and ends with a whole word")
                for length, most in zip(map(len, shown.split(run)), (begins, ends)):
                    self.assertTrue(most - 9 <= length <= most + 5, (length, most))
                self.assertLessEqual(len(shown), 200)
        for long, whole in ((200, True), (201, False)):
            text = "we start the pilot".ljust(long, ".")
            shown = self.refused(turns((0, 9, "me", text)), "we start the pilot soon").split('"')[1]
            self.assertIs(shown == text, whole)

    def test_a_quote_of_many_equal_signs_is_looked_for_as_any_other(self):
        said = turns((0, 9, "me", "\u55ef" + "\u597d\u7684" * 150))
        self.assertIn('has "\u597d\u7684', self.refused(said, "\u597d\u7684" * 110 + "\u574f"))

    def test_a_word_that_is_longer_than_what_a_refusal_repeats_is_cut(self):
        long = "x" * 300
        shown = self.refused(turns((0, 9, "me", f"So {long} we start")), f"{long} we start it")
        self.assertIn(f'has "{"x" * 200}" at', shown)


class InADocument(unittest.TestCase):
    def test_a_quote_is_given_with_its_place_and_as_the_document_has_it(self):
        text = "\U0001f4e6\U0001f4e6 Yards.\n\n  No delivery after 16:00,\non Fridays."
        self.assertEqual(found(text, "no delivery after 16 00 on fridays"),
                         (13, "No delivery after 16:00,\non Fridays"))
        self.assertEqual(text[13:15], "No")
        self.assertIsNone(found(text, "no delivery on fridays"))

    def test_the_first_of_two_places_counts(self):
        self.assertEqual(found("It is so. It is so.", "it is so"), (0, "It is so"))

    def test_a_refusal_says_what_the_document_has(self):
        text = "Yards\n\nNo delivery after  16:00 on Fridays."
        ends = "Quote the words as the document has them, without leaving any out"
        for quote, has in (
                ("no delivery after 15:00", ", which has \"Yards No delivery after 16:00 on "
                                            "Fridays.\""),
                ("no delivery on Fridays", "")):
            refusal = no_quote_in_document("n_a4ef12e2a694", text, quote)
            self.assertEqual((refusal.status, refusal.code, str(refusal)), (
                422, "no_quote",
                f"this quote does not stand in the document n_a4ef12e2a694{has}. {ends}"))


if __name__ == "__main__":
    unittest.main()
