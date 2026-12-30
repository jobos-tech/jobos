"""The words of a reply that stand in nothing on which it rests: `rests.loose`."""

import unittest
from datetime import datetime

from jobos.server import rests

MEETING = "So the test server moves on Thursday, at 14:00, and Ada looks after it."


class Loose(unittest.TestCase):
    def loose(self, text: str, *texts: str) -> list[str]:
        return rests.loose(text, texts or [MEETING])

    def test_friday_is_loose_where_the_meeting_said_thursday(self):
        self.assertEqual(self.loose("It moves on Friday."), ["Friday"])
        self.assertEqual(self.loose("It moves on Thursday."), [])

    def test_the_first_word_of_a_sentence_is_never_loose(self):
        for before in ("", "Yes. ", "Yes! ", "Really? ", "Well\u2026 ", "Well... ", "Yes.\n",
                       "Hello,\n", "Hello,\n\n", "- ", "Hello,\n- ", "Hello,\n\u2022 ", "\"", "(",
                       "\u201cYes.\u201d ", "(Yes.) ", "Yes. (", "Yes. \"", "Hello,\n1. ", "2) "):
            with self.subTest(before=before):
                self.assertEqual(self.loose(f"{before}Friday is fine"), [])

    def test_every_other_word_with_a_capital_is_looked_at(self):
        for before in ("on ", "yes, ", "one thing: ", "yes; ", "on (", "on \"", "yes - ",
                       "yes \u2013 ", "a day,\tsay ", "until 5 p.m. ", "a day (e.g. "):
            with self.subTest(before=before):
                self.assertEqual(self.loose(f"{before}Friday is fine", "until 5 p.m. e.g."),
                                 ["Friday"])

    def test_behind_a_short_form_only_a_day_is_looked_at(self):
        """A sentence can begin there, and `by 5 p.m. Friday` goes on."""
        for word in ("He'll", "Ben", "Please", "May", "Monika", "\"Ben"):
            with self.subTest(word=word):
                self.assertEqual(self.loose(f"it is at 9 a.m. {word} come", "9 a.m."), [])
        for word in ("Friday", "Fri", "Tues", "March", "Sept"):
            with self.subTest(word=word):
                self.assertEqual(self.loose(f"it is at 9 a.m. {word} then", "9 a.m."), [word])

    def test_a_word_without_a_capital_and_a_digit_is_not_looked_at(self):
        self.assertEqual(self.loose("it moves on friday, they say, with an iPad"), [])

    def test_a_word_with_a_digit_is_looked_at_wherever_it_stands(self):
        self.assertEqual(self.loose("15:30 it is. 3 of us come.\n12 boxes, by OPS-311, for 5%."),
                         ["15:30", "3", "12", "OPS-311", "5%"])

    def test_the_whole_of_a_number_has_to_stand_there(self):
        for number, *texts in (("14:30", "at 14:00", "30 boxes"),
                               ("1,240", "1,204 of them", "240 of them"),
                               ("OPS-311", "see OPS-312", "311 boxes"),
                               ("2026-03-15", "on 2026-03-14", "15 boxes")):
            with self.subTest(number=number):
                self.assertEqual(self.loose(f"it is {number} then", *texts), [number])
                self.assertEqual(self.loose(f"it is {number} then", *texts, number), [])

    def test_one_way_to_write_a_thing_is_as_good_as_another(self):
        for text, held in (("on THURSDAY", MEETING), ("on Thursday\u2019s list", MEETING),
                           ("on Thursday", "Thursday's list"),
                           ("on Thursday", "THURSDAY\u2019S list"),
                           ("the caf\u00e9 Lum\u00e9n", "LUME\u0301N"),
                           ("all 1,204", "1204"), ("all 1204", "1,204"), ("all 1.204", "1,204"),
                           ("on the 13th", "13 March"), ("on 13 March", "March the 13th"),
                           ("at 5pm", "5 pm"), ("at 5 pm", "5PM"), ("by OPS-311", "OPS 311"),
                           ("(1,204)", "1,204"), ("\u201cThursday\u201d", MEETING)):
            with self.subTest(text=text, held=held):
                self.assertEqual(self.loose(f"it is {text}", held), [])

    def test_a_number_in_words_is_as_good_as_one_in_digits(self):
        """What was said in a meeting is often written out."""
        for text, held in (("on 18 January", "the eighteenth of January"), ("the 1st", "the first"),
                           ("on the 21st", "on the twenty-first"), ("all 7", "seven pallets"),
                           ("all 45", "forty five of them"), ("on 30 March", "March the thirtieth"),
                           ("all 20", "twenty of them"), ("all 90", "ninety"), ("all 0", "zero"),
                           ("the 12th at 3", "the twelfth, at three"), ("all 13", "THIRTEEN"),
                           ("20 to 0", "twenty zero"),
                           ("all 380", "three hundred and eighty pieces"), ("all 100", "a hundred"),
                           ("all 125", "one hundred twenty-five"), ("all 1,200", "twelve hundred"),
                           ("all 1,204", "one thousand two hundred and four"),
                           ("in 2027", "in two thousand and twenty-seven"),
                           ("all 5000", "five thousand of them"), ("all 1000", "A thousand"),
                           ("all 120,000", "a hundred and twenty thousand"),
                           ("300 and 5", "three hundred, and then five")):
            with self.subTest(text=text, held=held):
                self.assertEqual(self.loose(f"it is {text}", held), [])
        for text, held in (("8", "eighteen of them"), ("21", "twenty, and then one"),
                           ("5", "forty-five"), ("40", "forty-five"), ("25", "twenty fifteen"),
                           ("30", "twenty ten"), ("23", "twenty thirty"), ("6", "sixty"),
                           ("300", "three hundred and eighty"), ("80", "three hundred and eighty"),
                           ("3", "three hundred"), ("100", "some hundred of them"),
                           ("1000", "ten hundreds"), ("5000", "five or a thousand"),
                           ("300", "three, a hundred")):
            with self.subTest(text=text, held=held):
                self.assertEqual(self.loose(f"it is {text}", held), [text])

    def test_a_day_and_a_time_of_what_it_rests_on_count(self):
        """In each way in which a reply can name them."""
        moment = datetime(2026, 12, 22, 16, 5, 9)
        def loose(text):
            return rests.loose(f"it is {text}", ["nothing"], [moment, datetime(2026, 5, 3, 9, 30)],
                               2026)
        for text in ("Tuesday", "Tue", "on Tuesday's list", "at 16:05", "at 4:05 pm", "4:05",
                     "22 December", "22 Dec", "the 22nd of December", "Dec 22", "Dec. 22nd",
                     "DECEMBER 22, 2026", "22 Dec 2026", "2026-12-22", "3 May", "May 3rd, 2026",
                     "Tuesday, 22 December 2026, at 16:05", "on Sunday (09:30)"):
            with self.subTest(text=text):
                self.assertEqual(loose(text), ["PM"] if "PM" in text else [])
        for text, words in (("22", ["22"]), ("22 boxes", ["22"]), ("16 boxes", ["16"]),
                            ("5", ["5"]), ("16:06", ["16:06"]), ("116:05", ["116:05"]),
                            ("16:05:30", ["16:05:30"]), ("16.05", ["16.05"]),
                            ("Monday", ["Monday"]), ("21 December", ["21", "December"]),
                            ("22 January", ["22", "January"]),
                            ("122 December", ["122", "December"]),
                            ("3 December", ["3", "December"]), ("Tuesdays", ["Tuesdays"]),
                            ("2026-12-223", ["2026-12-223"])):
            with self.subTest(text=text):
                self.assertEqual(loose(text), words)

    def test_this_year_and_the_next_count_behind_a_month(self):
        """What was said of a day in January rarely has the year, and a reply can add it."""
        held = "the eighteenth of January, or on 3 May"
        for text, words in (("18 January 2027", []), ("January 18, 2027", []),
                            ("Jan 2026", ["Jan"]), ("3 May 2026", []),
                            ("18 January 2028", ["2028"]),
                            ("18 January 2025", ["2025"]), ("2027", ["2027"]),
                            ("2027 boxes", ["2027"]), ("18 2027", ["2027"])):
            with self.subTest(text=text):
                self.assertEqual(rests.loose(f"it is {text}", [held], (), 2026), words)
        self.assertEqual(rests.loose("it is 18 January 2027", [held]), ["2027"])

    def test_two_numbers_are_not_taken_for_one(self):
        for text, held in (("12:04", "1,204"), ("1:100", "1,100"), ("12.04", "1204"),
                           ("1,2045", "12045"), ("13", "13,204"), ("13", "1 or 3")):
            with self.subTest(text=text, held=held):
                self.assertEqual(self.loose(text, held), [text])

    def test_the_word_for_oneself_is_none(self):
        self.assertEqual(self.loose("yes, I can, and I'll do it, as I\u2019m here", "nothing"), [])
        self.assertEqual(self.loose("yes, Ivo can, and plan A or O'Brien's", "nothing"),
                         ["Ivo", "A", "O'Brien"])

    def test_the_number_of_a_list_is_none(self):
        self.assertEqual(self.loose("Two things:\n1. the count\n 2) the list\n3 boxes\n10.5 kg",
                                    "nothing"), ["3", "10.5"])
        self.assertEqual(self.loose("We have 12. Or (13) of them.", "nothing"), ["12", "13"])

    def test_a_part_of_a_word_is_not_the_word(self):
        self.assertEqual(self.loose("ask Ann about 12", "Joanna has 312"), ["Ann", "12"])

    def test_they_are_given_in_their_order_and_each_once(self):
        self.assertEqual(self.loose("on Monday, or Friday, or Monday, or MONDAY, 7 or Ben, 7"),
                         ["Monday", "Friday", "7", "Ben"])

    def test_above_six_only_those_with_a_digit_are_given(self):
        six = "it is Ab, Cd, Ef, Gh, 12 or 13"
        self.assertEqual(self.loose(six), ["Ab", "Cd", "Ef", "Gh", "12", "13"])
        self.assertEqual(self.loose(f"{six} or Ij"), ["12", "13"])
        self.assertEqual(self.loose("it is 1 2 3 4 5 6 7 8"), list("12345678"))

    def test_the_words_of_every_text_count_and_no_word_goes_on_from_one_to_the_next(self):
        self.assertEqual(self.loose("on Monday with Ben", "Monday", "Ben"), [])
        self.assertEqual(self.loose("at 14:30", "at 14", "30 boxes"), ["14:30"])
        self.assertEqual(rests.loose("on Monday", iter(["no", "Monday"])), [])

    def test_without_words_nothing_is_loose_and_without_texts_everything_is(self):
        for text in ("", " \n ", "[...]", "yes, done", "..."):
            with self.subTest(text=text):
                self.assertEqual(rests.loose(text, []), [])
        self.assertEqual(rests.loose("on Monday at 9", []), ["Monday", "9"])

    def test_each_is_given_as_the_reply_has_it(self):
        text = "it is \u201cFriday\u2019s\u201d list, (1,240), v2.3! and [OPS-7]."
        words = self.loose(text)
        self.assertEqual(words, ["Friday", "1,240", "v2.3", "OPS-7"])
        self.assertTrue(all(word in text for word in words))


if __name__ == "__main__":
    unittest.main()
