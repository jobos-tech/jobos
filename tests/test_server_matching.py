import unittest

from jobos.server.matching import share


def words(count, first=0):
    """`count` different invented words in a row, numbered from `first`."""
    return " ".join(f"word{number}" for number in range(first, first + count))


class Share(unittest.TestCase):
    """How much of a draft a message carries."""

    def test_a_draft_held_whole_or_the_share_of_its_words(self):
        for draft, message, expected, why in (
            ("The room is  booked\nfor Monday.", "the room is booked for monday. See you there!",
             1.0, "held whole, with other spaces, lines and capitals"),
            ("one two three four", "one two five six", 0.5, "half of its words"),
            ("one two three four", "four, three, two and one", 1.0, "its words in another order"),
            ("no no no yes", "no", 0.5, "a word counts once however often the draft has it"),
            ("Yes, I will.", "yes i will", 1.0, "a comma and a full stop are no words"),
            ("one two", "one two three four", 1.0, "what else the message says takes nothing away"),
            ("one two three four", "one two", 0.5, "the share is of the draft's words"),
            ("one two three", "one two", 2 / 3, "the share is not rounded"),
            ("one two three", "four five six", 0.0, "none of its words"),
        ):
            with self.subTest(why):
                self.assertEqual(share(draft, message), expected)

    def test_an_empty_text_on_either_side_carries_nothing(self):
        for draft, message in (("", "anything"), ("anything", ""), ("", ""), (" \n\t", "anything"),
                               ("anything", " \n\t"), (None, "anything"), ("anything", None),
                               (" ", "a b")):
            with self.subTest(draft=draft, message=message):
                self.assertEqual(share(draft, message), 0.0)

    def test_the_shares_on_both_sides_of_the_limit(self):
        self.assertEqual(share(words(100), words(69) + " and something else"), 0.69)
        self.assertEqual(share(words(100), words(70)), 0.7)
        self.assertEqual(share(words(10), words(7)), 0.7)
        self.assertEqual(share(words(20), words(14)), 0.7)

    def test_a_draft_without_a_word_is_carried_only_whole(self):
        self.assertEqual(share("👍", "Thanks 👍"), 1.0)
        self.assertEqual(share("👍", "👍"), 1.0)
        self.assertEqual(share("👍", "Thanks!"), 0.0)
        self.assertEqual(share("👍", "👎"), 0.0)
        self.assertEqual(share("...", "Wait... what?"), 1.0)
        self.assertEqual(share("...", "Wait, what?"), 0.0)

    def test_a_draft_of_one_word(self):
        self.assertEqual(share("Yes.", "Yes, both of them"), 1.0, "its one word is there")
        self.assertEqual(share("Yes.", "No."), 0.0)

    def test_a_script_that_puts_no_spaces_between_words(self):
        """What stands between two marks is one word there, so a sentence is carried whole
        or not at all."""
        self.assertEqual(share("我明天上午在公司。", "好的，我明天上午在公司。"), 1.0, "held whole")
        self.assertEqual(share("我明天上午在公司。", "我今天上午在公司。"), 0.0, "one character changed")
        self.assertEqual(share("我明天上午在公司，下午不在。", "我明天上午在公司，下午也在。"), 0.5,
                         "one of its two parts")


if __name__ == "__main__":
    unittest.main()
