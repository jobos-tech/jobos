import copy
import unittest

from jobos.server.matching import answered, share

SENT = 1773483300000  # when the person's message was sent: 2026-03-14 10:15:00 UTC, in ms
MINUTE = 60_000

# Two group conversations, and the person's chats with two colleagues, titled by their names.
TEAM, OPS, ADA, BEN = "team", "ops", "ada", "ben"
TITLES = {TEAM: "Release planning", OPS: "Operations", ADA: "Ada Example", BEN: "Ben Sample"}

ASKED = "Can you send me the figures for the quarterly report today?"
REPLY = "The figures for the quarterly report are in the shared folder now."  # ten different words
LONGER = "The figures for the quarterly report are in the shared folder now, I checked."
CHANGED = "The figures for the quarterly report are in the folder, sorry for the delay."
REVIEW = "Yes, I will join the review on Friday."
BRIEF = "Yes, that works."
OWN = "Give me an hour, I am in a meeting."


def words(count, first=0):
    """`count` different invented words in a row, numbered from `first`."""
    return " ".join(f"word{number}" for number in range(first, first + count))


def asked(text=ASKED, author="Ada Example", conversation=TEAM, number=1):
    """The message a task was filed for, as a draft names it."""
    return {"conversation": conversation, "title": TITLES[conversation], "author": author,
            "id": str(SENT - 60 * MINUTE + number), "text": text}


def draft(number, text=REPLY, conversation=TEAM, created=SENT - MINUTE, state="ready",
          replaced=None, task=None, **of_asked):
    """A waiting draft for the conversation its task was filed from, written a minute before
    the message unless `created` says otherwise. Its task is its own unless `task` names
    another draft's, and `of_asked` is what differs in the message the task was filed for."""
    return {"id": number, "conversation": conversation, "text": text, "created": created,
            "state": state, "replaced": replaced,
            "asked": asked(conversation=conversation, number=task or number, **of_asked)}


def message(text, conversation=TEAM, title=None, sent=SENT):
    """A message of the person's own."""
    return {"conversation": conversation,
            "title": TITLES[conversation] if title is None else title,
            "id": str(sent), "sent": sent, "text": text, "quote": ""}


def taken(number, how, part=1.0):
    """What `answered` says when the message is the draft `number`."""
    return {"draft": number, "share": part, "how": how}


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


class Case(unittest.TestCase):
    def answer(self, message, drafts):
        """What `answered` says. The order of the drafts must not decide it, and it must
        leave what it was given as it was."""
        before = copy.deepcopy((message, drafts))
        got = answered(message, drafts)
        self.assertEqual(answered(message, drafts[::-1]), got, "the order of the drafts decided")
        self.assertEqual((message, drafts), before, "what was given has been changed")
        return got


class Candidates(Case):
    """Only a draft that was the person's to send when the message was sent counts."""

    def test_a_draft_counts_only_if_it_was_written_before_the_message_was_sent(self):
        for created, expected in ((SENT - 1, taken(1, "same")), (SENT, None), (SENT + 1, None)):
            with self.subTest(created=created - SENT):
                self.assertEqual(self.answer(message(REPLY), [draft(1, created=created)]), expected)

    def test_a_replaced_draft_counts_unless_it_was_replaced_before_the_message_was_sent(self):
        for replaced, expected in ((SENT - 1, None), (SENT, taken(1, "same")),
                                   (SENT + 1, taken(1, "same")), (None, None)):
            with self.subTest(replaced=replaced):
                old = draft(1, state="superseded", replaced=replaced)
                self.assertEqual(self.answer(message(REPLY), [old]), expected)

    def test_a_draft_in_any_other_state_does_not_count(self):
        for state in ("sent", "closed", ""):
            with self.subTest(state=state):
                other = draft(1, state=state, replaced=SENT + 1)
                self.assertIsNone(self.answer(message(REPLY), [other]))

    def test_of_a_draft_and_its_replacement_exactly_one_stands_at_any_moment(self):
        """A message is often read long after it was sent, and the draft may have been
        replaced meanwhile. The replacement was written when the old one was replaced."""
        newer = "No, the figures are not ready, I will send them on Monday."
        pair = [draft(1, REPLY, created=SENT - 10 * MINUTE, state="superseded", replaced=SENT),
                draft(2, newer, created=SENT, task=1)]
        for sent, text, expected, why in (
            (SENT - 1, REPLY, taken(1, "same"), "the old words, sent before the replacement"),
            (SENT - 1, newer, None, "the new words before they were drafted"),
            (SENT, REPLY, taken(1, "same"), "the old words in the millisecond of the replacement"),
            (SENT, newer, None, "the new words in that millisecond"),
            (SENT + 1, REPLY, None, "the old words when they no longer stood"),
            (SENT + 1, newer, taken(2, "same"), "the new words after the replacement"),
        ):
            with self.subTest(why):
                self.assertEqual(self.answer(message(text, sent=sent), pair), expected)

    def test_of_several_versions_the_one_that_stood_when_it_was_sent_is_the_draft(self):
        """Without the moment the first version would be carried as well as the second, and
        neither would be taken."""
        versions = [
            draft(1, "I will join the review.", created=SENT - 9 * MINUTE,
                  state="superseded", replaced=SENT - 5 * MINUTE),
            draft(2, "I will join the review at ten.", created=SENT - 5 * MINUTE,
                  state="superseded", replaced=SENT + MINUTE, task=1),
            draft(3, "I will join the review at ten and bring the slides.", created=SENT + MINUTE,
                  state="superseded", replaced=SENT + 2 * MINUTE, task=1),
            draft(4, "I cannot join the review.", created=SENT + 2 * MINUTE, task=1),
        ]
        said = message("I will join the review at ten.")
        self.assertEqual(self.answer(said, versions), taken(2, "same"))

    def test_nothing_waits(self):
        self.assertIsNone(self.answer(message(REPLY), []))


class Carried(Case):
    """A draft is carried from seven tenths of its words. Where it was written for, that is
    enough; anywhere else it takes more."""

    def test_a_draft_of_this_conversation_from_seven_tenths_of_its_words(self):
        for text, said, expected in (
            (words(10), words(7) + " and other things", taken(1, "words", 0.7)),
            (words(10), words(6) + " and other things", None),
            (words(100), words(70), taken(1, "words", 0.7)),
            (words(100), words(69) + " and other things", None),
            (words(7), words(5), taken(1, "words", 0.714)),
            (REPLY, CHANGED, taken(1, "words", 0.8)),
            (REPLY, OWN, None),
            (REPLY, "", None),
            (REPLY, None, None),
            (BRIEF, BRIEF, taken(1, "same")),
            (BRIEF, "Yes, that works. Thank you!", taken(1, "words")),
            ("Yes.", "yes", taken(1, "words")),
            ("Yes.", "No.", None),
            ("👍", "Thanks 👍", taken(1, "words")),
            ("👍", "Thanks!", None),
        ):
            with self.subTest(draft=text[:20], said=said):
                self.assertEqual(self.answer(message(said), [draft(1, text)]), expected)

    def test_a_draft_of_another_conversation_in_the_chat_with_whoever_asked(self):
        """Ada Example asked in a group, and the reply is sent to her alone."""
        for title, expected, why in (
            ("Ada Example", taken(1, "same"), "the chat's title is her name"),
            (" ada   EXAMPLE\n", taken(1, "same"), "spaces and capitals aside"),
            ("Ben Sample", None, "the chat with somebody else"),
            ("Ada Example and Ben Sample", None, "a title that only holds her name"),
            ("Ada", None, "a part of her name"),
            ("AdaExample", None, "her name without its space"),
            ("", None, "a chat without a title"),
        ):
            with self.subTest(why):
                said = message(REPLY, conversation=ADA, title=title)
                self.assertEqual(self.answer(said, [draft(1)]), expected)

    def test_no_name_is_nobodys_name(self):
        for author, title in (("", ""), (" ", "\n"), ("", " ")):
            with self.subTest(author=author, title=title):
                said = message(REPLY, conversation=ADA, title=title)
                self.assertIsNone(self.answer(said, [draft(1, author=author)]))

    def test_elsewhere_a_draft_is_known_only_by_eight_different_words(self):
        for text, expected, why in (
            (words(8), taken(1, "same"), "eight words"),
            (words(7), None, "seven words"),
            (words(7) + " word0 word1 word2", None, "ten words, seven of them different"),
            (BRIEF, None, "a short reply reads the same about anything"),
            ("👍", None, "no word at all"),
        ):
            with self.subTest(why):
                elsewhere = message(text, conversation=ADA)
                self.assertEqual(self.answer(elsewhere, [draft(1, text)]), expected)
                self.assertEqual(self.answer(message(text), [draft(1, text)]), taken(1, "same"),
                                 "where it was written for, it needs no such number")

    def test_elsewhere_a_draft_is_carried_from_the_same_share(self):
        for text, said, expected in (
            (words(10), words(7) + " and other things", taken(1, "words", 0.7)),
            (words(10), words(6) + " and other things", None),
            (REPLY, CHANGED, taken(1, "words", 0.8)),
            (REPLY, OWN, None),
        ):
            with self.subTest(said=said):
                elsewhere = message(said, conversation=ADA)
                self.assertEqual(self.answer(elsewhere, [draft(1, text)]), expected)


class ExactlyOne(Case):
    """The message is the one draft it carries best."""

    def test_of_two_drafts_the_one_it_carries(self):
        two = [draft(1, REVIEW), draft(2, REPLY)]
        self.assertEqual(self.answer(message(REPLY + " Sorry for the delay."), two),
                         taken(2, "words"))
        self.assertEqual(self.answer(message(REVIEW), two), taken(1, "same"))
        self.assertIsNone(self.answer(message(OWN), two), "the person's own words")
        self.assertGreater(share(REVIEW, "Friday is too early for me"), 0)
        self.assertIsNone(self.answer(message("Friday is too early for me"), two),
                          "one shared word is not the draft")

    def test_of_two_drafts_it_carries_the_one_it_carries_better(self):
        self.assertEqual(self.answer(message(REPLY), [draft(1, LONGER), draft(2, REPLY)]),
                         taken(2, "same"))
        self.assertEqual(self.answer(message(CHANGED), [draft(1, CHANGED), draft(2, REPLY)]),
                         taken(1, "same"))

    def test_two_drafts_carried_equally_well_in_one_conversation_are_neither(self):
        for first, second, said, why in (
            ("Yes.", "Yes.", "Yes, both", "two short drafts of the same words"),
            (REPLY, REPLY, REPLY, "two drafts of the same text"),
            (REPLY, BRIEF, f"{BRIEF} {REPLY}", "a message that holds two drafts whole"),
            (REPLY, LONGER, LONGER, "one held whole, and every word of the other"),
        ):
            with self.subTest(why):
                self.assertEqual((share(first, said), share(second, said)), (1.0, 1.0))
                self.assertIsNone(self.answer(message(said), [draft(1, first), draft(2, second)]))

    def test_of_two_carried_equally_well_the_one_written_for_this_conversation(self):
        both = [draft(1, REPLY, conversation=TEAM), draft(2, REPLY, conversation=ADA)]
        self.assertEqual(self.answer(message(REPLY, conversation=ADA), both), taken(2, "same"))
        self.assertEqual(self.answer(message(REPLY, conversation=TEAM), both), taken(1, "same"))

    def test_two_from_elsewhere_carried_equally_well_are_neither(self):
        groups = [draft(1, REPLY, conversation=TEAM), draft(2, REPLY, conversation=OPS)]
        self.assertIsNone(self.answer(message(REPLY, conversation=ADA), groups))
        with_own = groups + [draft(3, REVIEW, conversation=ADA)]
        self.assertIsNone(self.answer(message(REPLY, conversation=ADA), with_own),
                          "the chat's own draft, which the message does not carry, waits on")

    def test_two_of_this_conversation_carried_equally_well_let_no_weaker_one_win(self):
        three = [draft(1, REPLY, conversation=ADA), draft(2, REPLY, conversation=ADA),
                 draft(3, LONGER, conversation=TEAM)]
        self.assertIsNone(self.answer(message(REPLY, conversation=ADA), three))

    def test_a_draft_from_elsewhere_that_is_carried_better_is_the_draft(self):
        """Being written for this conversation decides between equals only."""
        for others, why in (
            ([draft(2, LONGER, conversation=ADA)], "the chat's own draft is carried less well"),
            ([draft(2, LONGER, conversation=OPS)], "another draft from elsewhere is"),
            ([draft(2, REVIEW, conversation=ADA)], "the chat's own draft is not carried"),
        ):
            with self.subTest(why):
                drafts = [draft(1, REPLY, conversation=TEAM)] + others
                self.assertEqual(self.answer(message(REPLY, conversation=ADA), drafts),
                                 taken(1, "same"))


class HowItWasSent(Case):
    """Whether a carried draft was sent as written, respaced, or with other words."""

    WRITTEN = "Thank you.\nThe figures are in the shared folder."   # eight different words

    def test_how_a_carried_draft_was_sent(self):
        written = self.WRITTEN
        for text, said, how, part, why in (
            (written, written, "same", 1.0, "as written"),
            (written, f"\n  {written} \n", "same", 1.0, "with spaces and lines around it"),
            (written, written.replace("\n", "\r\n"), "same", 1.0, "with another kind of line end"),
            (written.replace("\n", "\r\n"), written, "same", 1.0, "a draft with that kind"),
            (written.replace("\n", "\r"), written, "same", 1.0, "a draft with a third kind"),
            (written, written.replace("\n", " "), "respaced", 1.0, "a space for the line break"),
            (written, written.replace("\n", "\n\n"), "respaced", 1.0, "an empty line added"),
            (written, written.replace(".\n", ". \n"), "respaced", 1.0, "a space before a line end"),
            (written, written.replace(" are", "  are"), "respaced", 1.0, "two spaces for one"),
            (written, written.lower(), "respaced", 1.0, "without its capitals"),
            (written, f"Hello Ada,\n{written}", "words", 1.0, "with a greeting before it"),
            (written, written.replace("you.", "you!"), "words", 1.0, "with another mark"),
            (written, written.replace("shared", "common"), "words", 0.875, "one word changed"),
        ):
            with self.subTest(why):
                self.assertEqual(self.answer(message(said), [draft(1, text)]),
                                 taken(1, how, part))

    def test_the_answer_names_the_draft_as_it_was_given(self):
        named = draft("7-b", task=1)
        self.assertEqual(self.answer(message(REPLY), [named]), taken("7-b", "same"))
        self.assertEqual(sorted(self.answer(message(REPLY), [draft(1)])), ["draft", "how", "share"])


if __name__ == "__main__":
    unittest.main()
