"""A message that is longer than a messenger takes is cut by JobOS itself (`telling.due`): between
two replies, and each piece says of which task it is and which one it is of how many."""

import re
import unittest
from unittest import mock

from jobos.hermes_plugin import replies
from jobos.server import drafts, telling
from tests.telling_case import COUNT, MEETING, REPLY, SCREEN, LooksCase, at
from tests.test_telling_text import LAST

LABELS = ("this week", "next week", "neither of them")


def signs(text):
    """The length of a text as Telegram counts it: a sign beyond the first 65,536 is two."""
    return len(text.encode("utf-16-le")) // 2


def long(word, length=1500):
    """A reply of so many characters, in lines of some twenty words."""
    line = " ".join([word] * 20)
    return "\n".join([line] * length)[:length - 1].rstrip() + "."


class PiecesCase(LooksCase):
    def pieces(self, tell):
        """The pieces of a message. Each keeps to the length, and together they have the words of
        the whole, with a first line of their own."""
        count = len(tell["pieces"])
        self.assertGreater(count, 1)
        rest = []
        for number, piece in enumerate(tell["pieces"], 1):
            self.assertEqual(set(piece), {"text", "exact"})
            self.assertLessEqual(signs(piece["text"]), telling.PIECE)
            first, mark, others = piece["text"].partition(f" ({number} of {count})")
            self.assertTrue(mark, piece["text"][:80])
            self.assertTrue(tell["text"].startswith(first), first)
            self.assertNotIn("\n", first)
            rest.append(first + others if number == 1 else others.removeprefix("\n\n"))
        self.assertEqual("".join("".join(rest).split()), "".join(tell["text"].split()))
        return tell["pieces"]

    def choice(self, number=21, length=1500, **more):
        """The message about a choice of three replies, and these."""
        texts = [long(word, length) for word in ("Thursday", "Tuesday", "never")]
        self.looked(number, "09:12", choices=[
            {"label": label, "text": text} for label, text in zip(LABELS, texts)], **more)
        return self.told(), texts


class BetweenTheReplies(PiecesCase):
    def test_a_message_that_fits_is_one(self):
        self.looked(12, "09:12", resting=(MEETING, SCREEN))
        self.assertEqual(set(self.told()), {"looks", "text", "exact"})

    def test_a_choice_of_three_long_replies_is_cut_between_them(self):
        tell, texts = self.choice(resting=(MEETING, SCREEN))
        self.assertGreater(len(tell["text"]), 4096)
        self.assertEqual(tell["exact"], texts)
        first, second = self.pieces(tell)
        self.assertEqual(first["text"].splitlines()[0],
                         "acme, task 21 (1 of 2). Ada Example asks, 09:12:")
        self.assertTrue(first["text"].endswith(f"\n\nIf next week:\n{texts[1]}"))
        self.assertEqual(second["text"],
                         f"acme, task 21 (2 of 2)\n\nIf neither of them:\n{texts[2]}\n\n"
                         "Copy one of them into the chat yourself, or answer here.")
        self.assertEqual([first["exact"], second["exact"]], [texts[:2], texts[2:]])

    def test_the_limit_is_that_of_the_whole_piece(self):
        """One sign more is a second piece, and no piece is longer than it says."""
        self.assertEqual(telling.PIECE, 3800)
        self.looked(12, "09:12", resting=(MEETING, SCREEN))
        with self.store.transaction() as db:
            length = len(telling.due(self.store, "acme", self.clock.now)["text"])
            for most in range(length + 3, 230, -1):
                with mock.patch.object(telling, "PIECE", most):
                    tell = telling.due(self.store, "acme", self.clock.now)
                    self.assertEqual("pieces" in tell, most < length, most)
                    if most < length:
                        [*_, last] = self.pieces(tell)
                        self.assertEqual([one for piece in tell["pieces"]
                                          for one in piece["exact"]], [REPLY], most)

    def test_what_introduces_a_reply_goes_with_it(self):
        self.looked(12, "09:12")
        with self.store.transaction() as db:
            length = len(telling.due(self.store, "acme", self.clock.now)["text"])
            for most in range(length - 1, 230, -1):
                with mock.patch.object(telling, "PIECE", most):
                    pieces = self.pieces(telling.due(self.store, "acme", self.clock.now))
                [piece] = [piece["text"] for piece in pieces if REPLY in piece["text"]]
                self.assertIn(f"\nYour reply:\n\n{REPLY}", piece, most)

    def test_each_piece_names_every_message_that_the_reply_answers(self):
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        self.settled(12, 13, look=look, choices=[
            {"label": label, "text": long(label.split()[0])} for label in LABELS])
        firsts = [piece["text"].splitlines()[0] for piece in self.pieces(self.told())]
        self.assertEqual(firsts, ["acme, tasks 12 and 13 (1 of 2). Ada Example asks, 09:12:",
                                  "acme, tasks 12 and 13 (2 of 2)"])

    def test_after_the_persons_word_and_after_an_edit_as_well(self):
        self.looked(12, "09:12")
        self.told()
        drafts.ask(self.store, "acme", 12, "shorter", self.clock.now, "page")
        self.settled(12, look=self.begun(self.newest()), choices=[
            {"label": label, "text": long(label.split()[0])} for label in LABELS])
        first, second = self.pieces(self.told())
        self.assertTrue(first["text"].startswith(
            "acme, task 12 (1 of 2) again, after your 'shorter'.\n"), first["text"][:80])
        self.assertTrue(second["text"].startswith("acme, task 12 (2 of 2)\n\n"))

    def test_the_last_look_of_the_day_is_named_at_the_end_of_the_last_piece(self):
        self.store.looks.used = self.store.looks.most = 20
        first, second = self.pieces(self.choice()[0])
        self.assertNotIn(LAST, first["text"])
        self.assertTrue(second["text"].endswith(f"\n\n{LAST}"))


class AReplyThatIsTooLong(PiecesCase):
    """An agent can store no such reply, and another program can."""

    def of_another_program(self, text, number=12):
        """The pieces of the message about such a reply, and what they have of it."""
        self.looked(number, "09:12", asked={"chat": f"19:{number}@x"})
        self.tasks.draft("acme", number, text)
        tell = self.told()
        return self.pieces(tell), [one for piece in tell["pieces"] for one in piece["exact"]]

    def test_it_goes_over_two_messages_at_the_end_of_a_line(self):
        reply = "\n".join(f"{number}. {'word ' * 12}and." for number in range(1, 85))
        self.assertGreater(len(reply), 5000)
        pieces, exact = self.of_another_program(reply)
        self.assertEqual(("\n".join(exact), len(exact)), (reply, 2))
        self.assertIn(f"\n\nYour reply:\n\n{exact[0]}", pieces[1]["text"])
        self.assertTrue(pieces[2]["text"].startswith(f"acme, task 12 (3 of 3)\n\n{exact[1]}\n\n"))

    def test_an_empty_line_at_which_it_is_cut_stays_in_it(self):
        reply = "\n\n".join(f"{number}. {'word ' * 12}and." for number in range(1, 80))
        for number in range(12, 15):
            with mock.patch.object(telling, "PIECE", telling.PIECE - 25 * number):
                _, exact = self.of_another_program(reply, number)
            self.assertEqual("\n".join(exact), reply)

    def test_one_line_is_cut_between_two_words(self):
        reply = "word " * 1100 + "and."
        _, exact = self.of_another_program(reply)
        self.assertEqual((" ".join(exact), len(exact)), (reply, 2))

    def test_one_word_is_cut_where_it_has_to_be(self):
        """Also between signs that count twice, of which none is torn."""
        for number, sign in ((12, "x"), (13, "\U0001f642")):
            _, exact = self.of_another_program(sign * 5600, number)
            self.assertEqual("".join(exact), sign * 5600)


    def test_a_line_that_fills_the_room_is_followed_by_the_next_one(self):
        for text, room, parts in (("ab\ncd\nef", 2, ["ab", "cd", "ef"]),
                                  ("ab\ncd\nef", 5, ["ab\ncd", "ef"]),
                                  ("ab cd ef", 7, ["ab cd", "ef"]), ("a b\nc d", 4, ["a b", "c d"]),
                                  ("\nabcd", 3, ["\nab", "cd"]), ("abc", 3, ["abc"])):
            with self.subTest(text=text, room=room):
                self.assertEqual(telling._cut(text, room), parts)

    def test_a_head_that_fills_a_piece_by_itself_holds_nobody_up(self):
        """So many messages are answered by no reply, and the records wait while one is cut."""
        title, rest = "acme, tasks " + "1, " * 2000, ["word " * 2000]
        pieces = telling._pieces(title, [[title], rest])
        self.assertLess(len(pieces), 12)
        self.assertEqual("".join(line for piece in pieces[-6:] for line in piece[-1]).count("word"),
                         2000)


class AList(PiecesCase):
    def test_a_long_one_is_cut_between_two_tasks(self):
        name = "Ada " + "Example " * 9
        for number in range(1, 14):
            self.looked(number, "09:12", asked={"chat": f"19:{number}@x", "author": name},
                        to_do="t" * 199, by="2026-03-13")
        tell = self.told()
        self.assertGreater(len(tell["text"]), 3800)
        first, second = self.pieces(tell)
        self.assertEqual((first["exact"], second["exact"]), ([], []))
        self.assertTrue(first["text"].startswith("acme: 13 tasks are yours (1 of 2).\n1  Ada "))
        self.assertTrue(second["text"].startswith("acme: 13 tasks are yours (2 of 2)\n\n"))
        lines = tell["text"].splitlines()
        self.assertEqual([*first["text"].splitlines()[1:], *second["text"].splitlines()[2:]],
                         lines[1:])

    def test_a_few_are_told_whole_by_the_length_that_counts(self):
        """Signs that count twice make a list of them sooner."""
        for number, sign in ((1, "x"), (4, "\U0001f642")):
            for more, word in enumerate(("yes", "no")):
                self.looked(number + more, "09:12", text=f"{sign} " * 500 + word,
                            asked={"chat": f"19:{number + more}@x"})
            tell = self.told()
            self.assertEqual((len(tell["exact"]), "pieces" in tell),
                             (2 if sign == "x" else 0, False))


class AtTheMessenger(PiecesCase):
    def test_each_reply_arrives_word_for_word_in_a_block_of_its_own(self):
        marks = "*3*4* is _60_\n# [x](https://example.com)\n"
        texts = [f"{marks}{long(word, 1400)}" for word in ("Thursday", "Tuesday", "never")]
        self.looked(21, "09:12", asked={"text": f"``` {COUNT}"}, choices=[
            {"label": label, "text": text} for label, text in zip(LABELS, texts)])
        given = [replies.handed_over(piece["text"], piece["exact"], True)
                 for piece in self.pieces(self.told())]
        self.assertEqual([block for text in given
                          for block in re.findall(r"(?ms)^```\n(.*?)\n```$", text)], texts)
        self.assertLess(max(map(signs, given)), 4096)


if __name__ == "__main__":
    unittest.main()
