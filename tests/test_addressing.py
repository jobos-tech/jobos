"""Whether a message is meant for the person: one test for each rule, and what is too short to be
a question."""

import unittest

from jobos.server import addressing

NAMES = ("Ben Sample", "Benny")
LONG = "The count of the north shelves is done, returns are counted apart."
"""A message of the person's own that is long enough to be known in a quote."""


def meant(text="Please look at the build.", author="Ada Example", quote="", mentions=(),
          title="Release", kind="group", follow=None, others=2, names=NAMES, his=()):
    return addressing.meant(
        {"author": author, "text": text, "quote": quote, "mentions": list(mentions)},
        {"title": title, "kind": kind, "follow": follow, "others": others}, names, iter(his))


class ForThePerson(unittest.TestCase):
    """The first rule that fits decides."""

    def test_every_message_of_a_chat_that_the_person_set_to_every_message(self):
        for kind in ("group", "meeting", "two", ""):
            self.assertEqual(meant(kind=kind, follow="all"), "", kind)

    def test_every_message_of_a_chat_of_two_people(self):
        self.assertEqual(meant(kind="two", title="Ada Example"), "")
        self.assertEqual(meant(kind="two", title="Builds"), "", "the reader has said it")

    def test_every_message_in_the_chat_of_a_meeting_while_one_other_person_writes_there(self):
        """A weekly talk of two that stands in the calendar has such a chat."""
        self.assertEqual(meant(kind="meeting", title="Weekly", others=1), "")
        self.assertEqual(meant(kind="meeting", title="Weekly", others=2), "not_named")
        self.assertEqual(meant(kind="meeting", others=1, follow="named"), "not_named")
        self.assertEqual(meant(kind="group", others=1), "not_named",
                         "it can be a program that reports each build")

    def test_a_chat_of_two_in_which_only_a_name_counts(self):
        """As one with a program that reports each build."""
        self.assertEqual(meant(kind="two", follow="named"), "not_named")
        self.assertEqual(meant("Ben Sample broke the build.", kind="two", follow="named"), "")

    def test_a_mention_of_him_is_for_him_and_one_of_somebody_else_is_not(self):
        self.assertEqual(meant(mentions=["Ada Other", "Ben Sample"]), "")
        self.assertEqual(meant(mentions=["Ben"]), "", "a mention can be the first name alone")
        self.assertEqual(meant(mentions=["@Ben", "Sample"]), "",
                         "or come in parts, each with its mark")
        self.assertEqual(meant(mentions=["Ada Other"]), "not_named")
        self.assertEqual(meant(mentions=["Everyone"]), "not_named")

    def test_his_name_in_the_words_whole_and_in_any_case(self):
        for text in ("benny, can you look at this?", "Can BEN  SAMPLE look at this?",
                     "Look at this (Ben Sample)."):
            self.assertEqual(meant(text), "", text)
        for text in ("Can Ben look at this?", "The Bennys look at this.",
                     "Ben and Ada Sample look at this.", "Sample Ben is not his name."):
            self.assertEqual(meant(text), "not_named", text)

    def test_his_name_with_and_without_its_accents(self):
        for name, text in (("Ren\u00e9", "Rene, can you look at it?"),
                           ("Rene", "REN\u00c9, can you look at it?"),
                           ("Ren\u00e9", "Rene\u0301, can you look at it?"),
                           ("\u0130pek", "ipek, can you look at it?"),
                           ("\u0130PEK", "\u0130pek, can you look at it?"),
                           ("I\u015f\u0131l", "\u0131\u015f\u0131l, can you look at it?"),
                           ("I\u015f\u0131l", "ISIL, can you look at it?")):
            with self.subTest(name=name, text=text):
                self.assertEqual(meant(text, names=[name]), "")
        self.assertEqual(meant("Reno, can you look at it?", names=["Ren\u00e9"]), "not_named")

    def test_a_mark_that_makes_another_letter_parts_two_names(self):
        """In Japanese ga is ka with a mark."""
        self.assertEqual(meant("\u304b\u304d\u3055\u3093", names=["\u304c\u304d"]), "not_named")
        self.assertEqual(meant("\u304b\u3099\u304d\u3055\u3093", names=["\u304c\u304d"]), "")

    def test_a_name_without_capitals_is_found_where_no_space_parts_it_from_other_words(self):
        for name, text in (("\u7530\u4e2d", "\u7530\u4e2d\u3055\u3093\u3001\u898b\u3066\u304f"
                                              "\u3060\u3055\u3044"),
                           ("\u7530\u4e2d \u592a\u90ce", "@\u7530\u4e2d\u592a\u90ce \u898b"
                                                       "\u3066"),
                           ("\ubbfc\uc218", "\ubbfc\uc218\uc528 \ud655\uc778 "
                                              "\ubd80\ud0c1\ud569\ub2c8\ub2e4")):
            with self.subTest(name=name):
                self.assertEqual(meant(text, names=[name]), "")
                self.assertEqual(meant(text, names=["\u4f50\u85e4"]), "not_named")

    def test_a_quote_of_a_message_of_his(self):
        quote = "The count of the north shelves is done, returns are"
        self.assertEqual(meant("Which returns do you mean?", quote=quote, his=["Yes.", LONG]), "")
        self.assertEqual(meant("Which returns do you mean?", quote=quote, his=["Yes."]),
                         "not_named")

    def test_a_quote_under_his_name(self):
        """A quote is read with the name of whoever is quoted, and one of a short message shows
        nothing else of it."""
        self.assertEqual(meant("That is a holiday, no?", quote="Ben Sample\n14:03\nYes, Friday",
                               his=["Yes, Friday"]), "")
        self.assertEqual(meant("That is a holiday, no?", quote="Ada Other\n14:03\nYes, Friday"),
                         "not_named")

    def test_nothing_else(self):
        for kind in ("group", "meeting"):
            for follow in (None, "named"):
                self.assertEqual(meant(kind=kind, follow=follow), "not_named")
        self.assertEqual(meant(title="Ada Example"), "not_named",
                         "a group that is called like the one who wrote")

    def test_no_name_is_in_every_message(self):
        self.assertEqual(meant(mentions=["Ada Other"], names=["", "  ", "-"]), "not_named")
        self.assertEqual(meant(mentions=[""]), "not_named")


class WhereTheReaderCannotTell(unittest.TestCase):
    def test_a_chat_of_two_under_another_name_than_its_author_has_stays_for_the_person(self):
        for title in ("Ada Example", "Ada Example (Guest)", "Aunt Ada", "+15550100", ""):
            with self.subTest(title=title):
                self.assertEqual(meant(kind="", title=title), "")

    def test_what_a_reader_from_before_the_kinds_gives_of_a_group_is_for_the_person(self):
        """It was a task that waits before there were these rules, and still is."""
        self.assertEqual(meant(kind="", title="Release"), "")
        self.assertEqual(meant("Thanks!", kind="", title="Release"), "short")

    def test_the_persons_word_that_they_want_to_be_named_holds_there_as_well(self):
        for title in ("Ada Example", "Release", ""):
            self.assertEqual(meant(kind="", title=title, follow="named"), "not_named", title)

    def test_only_a_kind_that_is_known_is_one_of_two_or_a_title_that_is_the_authors_name(self):
        """All that waits in a chat of two goes aside when the person writes there."""
        self.assertFalse(addressing.two({"kind": "", "title": ""}, ""))
        self.assertFalse(addressing.two({"kind": "", "title": ""}, "Ada Example"))
        self.assertFalse(addressing.two({"kind": "", "title": "Release"}, "Ada Example"))
        self.assertTrue(addressing.two({"kind": "", "title": "ada  example"}, "Ada Example"))
        self.assertTrue(addressing.two({"kind": "two", "title": ""}, "Ada Example"))
        self.assertFalse(addressing.two({"kind": "group", "title": "Ada Example"}, "Ada Example"))


class TooShort(unittest.TestCase):
    def test_one_or_two_words_that_ask_nothing(self):
        for text in ("Thanks!", "ok", "ok;", "Call me", "", "   ", "\U0001f44d", "+1",
                     "\u8c22\u8c22"):
            with self.subTest(text=text):
                self.assertEqual(meant(text, kind="two"), "short")

    def test_a_question_mark_is_a_question_whatever_stands_beside_it(self):
        for text in ("Ben?", "Any news?", "?", "\u5728\u5417\uff1f",
                     "\u0647\u0644 \u0627\u0646\u062a\u0647\u064a\u062a\u061f",
                     "\u03a0\u03bf\u03cd \u03b5\u03af\u03c3\u03b1\u03b9;",
                     "\u03a0\u03bf\u03cd \u03b5\u03af\u03c3\u03b1\u03b9\u037e"):
            with self.subTest(text=text):
                self.assertEqual(meant(text, kind="two"), "")

    def test_a_message_that_is_nothing_but_his_name_calls_him(self):
        for text in ("@Ben Sample", "Ben!", "benny", "Sample, Ben"):
            with self.subTest(text=text):
                self.assertEqual(meant(text, kind="two"), "")
        self.assertEqual(meant("@Ben Sample", mentions=["Ben Sample"]), "", "in a group as well")
        for text in ("Thanks Ben", "Ada", "Ben Other", "-"):
            with self.subTest(text=text):
                self.assertEqual(meant(text, kind="two"), "short")

    def test_three_words_are_not_short(self):
        self.assertEqual(meant("Send it over", kind="two"), "")

    def test_a_sentence_without_spaces_is_not_one_word(self):
        self.assertEqual(meant("\u8bf7\u628a\u62a5\u544a\u53d1\u7ed9\u6211", kind="two"), "")

    def test_what_is_not_for_him_is_not_called_short(self):
        self.assertEqual(meant("Thanks!"), "not_named")


class Alike(unittest.TestCase):
    def test_each_word_of_the_shorter_name_stands_in_the_longer_one(self):
        for one, other in (("Ben", "Ben Sample"), ("ben sample", "Sample, Ben"),
                           ("Ben Sample (Guest)", "Ben Sample"), ("Ben", "BEN")):
            with self.subTest(one=one, other=other):
                self.assertTrue(addressing.alike(one, other))
                self.assertTrue(addressing.alike(other, one))

    def test_a_word_that_the_other_does_not_have_parts_them(self):
        for one, other in (("Ben Sample", "Ben Other"), ("Ben S.", "Ben Sample"),
                           ("Benny", "Ben Sample"), ("", "Ben Sample"), ("", ""), ("-", "Ben")):
            with self.subTest(one=one, other=other):
                self.assertFalse(addressing.alike(one, other))
                self.assertFalse(addressing.alike(other, one))


if __name__ == "__main__":
    unittest.main()
