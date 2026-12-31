import copy
import unittest

from jobos.server.matching import answered, share, teaches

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
          replaced=None, task=None, about=ASKED, **of_asked):
    """A waiting draft for the conversation its task was filed from, written a minute before
    the message unless `created` says otherwise. Its task is its own unless `task` names
    another draft's. `about` is the text of the message the task was filed for, and
    `of_asked` is what else differs in that message."""
    return {"id": number, "conversation": conversation, "text": text, "created": created,
            "state": state, "replaced": replaced,
            "asked": asked(about, conversation=conversation, number=task or number, **of_asked)}


def message(text, conversation=TEAM, title=None, sent=SENT, quote=""):
    """A message of the person's own, a reply to the message it quotes where `quote` is
    given."""
    return {"conversation": conversation,
            "title": TITLES[conversation] if title is None else title,
            "id": str(sent), "sent": sent, "text": text, "quote": quote}


def stored(number, text):
    """Another message that is stored of a conversation."""
    return {"id": str(SENT - 30 * MINUTE + number), "text": text}


def task_of(draft):
    """The message a draft's task was filed for, as one of its conversation's stored
    messages."""
    return {"id": draft["asked"]["id"], "text": draft["asked"]["text"]}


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

    def test_a_draft_is_held_whole_only_between_words(self):
        """A text that stands inside longer words of the message is not held there: it
        brings none of the draft's words with it."""
        for draft, message, expected, why in (
            ("OK", "Please book a room", 0.0, "inside a longer word"),
            ("review it", "preview items", 0.0, "two words, each inside a longer one"),
            ("review it", "Please review it.", 1.0, "the same two words, free"),
            ("review it", "I will preview it", 0.5, "only its first word inside a longer one"),
            ("review it", "review items", 0.5, "only its last word inside a longer one"),
            ("review it", "Preview it, then review it", 1.0, "once inside longer words, once free"),
            ("...and now", "Well...and now.", 1.0, "a draft that begins with a mark, after a word"),
            ("and now...", "and now...really", 1.0, "one that ends with a mark, before a word"),
            ("...and now", "Well...and nowhere", 0.5, "its mark after a word, its end inside one"),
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

    def test_a_draft_of_one_word_is_carried_only_by_a_message_that_says_nothing_else(self):
        """One word stands in many messages that are not the draft."""
        for draft, message, expected, why in (
            ("OK.", "ok!", 1.0, "the word with another mark and in other case"),
            ("ok", "ok.", 1.0, "the word before a full stop"),
            ("Yes.", " yes\n", 1.0, "the word with a space and a line break around it"),
            ("ok", "ok, will do", 0.0, "words after it"),
            ("ok", "it is ok", 0.0, "words before it"),
            ("Yes.", "Yes, both of them", 0.0, "the first word of a longer answer"),
            ("ok", "ok ok", 0.0, "the word twice"),
            ("ok", "bookkeeping is ok", 0.0, "the word once inside a longer one and once free"),
            ("Yes.", "No.", 0.0, "another word"),
            ("no no", "No, no!", 1.0, "a draft that says its one word twice"),
            ("no no", "no", 0.0, "that draft, and the word once"),
            ("no no", "no no no", 0.0, "that draft, and the word three times"),
        ):
            with self.subTest(why):
                self.assertEqual(share(draft, message), expected)

    def test_a_draft_without_a_word_is_carried_only_by_a_message_that_is_the_same(self):
        for draft, message, expected, why in (
            ("👍", "👍", 1.0, "the emoji alone"),
            ("👍", " 👍\n", 1.0, "the emoji with a space and a line break around it"),
            ("👍", "Thanks 👍", 0.0, "the emoji after a word"),
            ("👍", "👍👍", 0.0, "the emoji twice"),
            ("👍", "👍!", 0.0, "the emoji and a mark"),
            ("👍", "Thanks!", 0.0, "a word and no emoji"),
            ("👍", "👎", 0.0, "another emoji"),
            ("...", "...", 1.0, "three marks"),
            ("...", "Wait... what?", 0.0, "the marks between words"),
            ("...", "Wait, what?", 0.0, "other marks between words"),
        ):
            with self.subTest(why):
                self.assertEqual(share(draft, message), expected)

    def test_a_draft_of_two_different_words_is_measured_by_its_share(self):
        for draft, message, expected, why in (
            ("Yes, sure.", "Yes, both of them", 0.5, "one of its two words"),
            ("Yes, sure.", "Sure, yes, both of them", 1.0, "both, among others, in another order"),
        ):
            with self.subTest(why):
                self.assertEqual(share(draft, message), expected)

    def test_a_script_that_puts_no_spaces_between_words(self):
        """What stands between two marks is one word there. So a sentence of one part is a
        draft of one word, and a longer one is carried part by part."""
        one, two = "我明天上午在公司。", "我明天上午在公司，下午不在。"
        self.assertEqual(share(one, "我明天上午在公司！"), 1.0, "one part, with another mark")
        self.assertEqual(share(one, "好的，我明天上午在公司。"), 0.0, "one part, after another")
        self.assertEqual(share(one, "我今天上午在公司。"), 0.0, "one character changed")
        self.assertEqual(share(two, "好的，我明天上午在公司，下午不在。"), 1.0,
                         "two parts, after another")
        self.assertEqual(share(two, "我明天上午在公司，下午也在。"), 0.5, "one of its two parts")


class Teaches(unittest.TestCase):
    """Whether what was sent in the place of a draft shows how the person changes one."""

    def test_from_eight_different_words_of_the_draft(self):
        for draft, expected in ((words(7), False), (f"{words(7)} {words(7)}", False),
                                (words(8), True)):
            with self.subTest(draft=draft):
                self.assertIs(teaches(draft, draft), expected)

    def test_from_seven_tenths_of_them_in_the_message(self):
        for kept, expected in ((6, False), (7, True)):
            with self.subTest(kept=kept):
                self.assertIs(teaches(words(10), f"{words(kept)} {words(5, 50)}"), expected)

    def test_up_to_twice_the_length_of_the_draft_however_it_is_spaced(self):
        draft = words(10)
        longest = f"{draft} {'x' * (len(draft) - 1)}"
        for message, expected in ((longest, True), (longest.replace(" ", " \n "), True),
                                  (longest + "x", False)):
            with self.subTest(message=message):
                self.assertIs(teaches(draft, message), expected)


class Case(unittest.TestCase):
    def answer(self, message, drafts, others=()):
        """What `answered` says. Neither the order of the drafts nor that of the other
        messages must decide it, and it must leave what it was given as it was."""
        others = list(others)
        before = copy.deepcopy((message, drafts, others))
        got = answered(message, drafts, others)
        self.assertEqual(answered(message, drafts[::-1], others[::-1]), got,
                         "the order of what was given decided")
        self.assertEqual((message, drafts, others), before, "what was given has been changed")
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
            ("Yes.", "Yes, but not before Friday.", None),
            ("OK", "Please book a room", None),
            ("👍", "👍", taken(1, "same")),
            ("👍", "Thanks 👍", None),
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
            ("Yes.", "Yes.", "Yes!", "two short drafts of the same word"),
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

    def test_of_two_of_one_task_carried_equally_well_it_is_the_first(self):
        """They are replies to choose from, so the task is settled whichever it was."""
        for said, second in ((REPLY, REPLY), (LONGER, LONGER), (f"{BRIEF} {REPLY}", BRIEF)):
            with self.subTest(said=said):
                both = [draft(1, REPLY), draft(2, second, task=1)]
                self.assertEqual(self.answer(message(said), both),
                                 taken(1, "same" if said == REPLY else "words"))
        both = [draft(1, REPLY, conversation=TEAM), draft(2, REPLY, conversation=TEAM, task=1)]
        self.assertEqual(self.answer(message(REPLY, conversation=ADA), both), taken(1, "same"),
                         "also in the chat with whoever asked")
        self.assertEqual(self.answer(message(REPLY, conversation=ADA),
                                     [*both, draft(3, REPLY, conversation=ADA)]), taken(3, "same"),
                         "the one that was written for this conversation goes before them")
        self.assertEqual(self.answer(message(REPLY),
                                     [*both, draft(3, REPLY, conversation=ADA)]), taken(1, "same"))
        self.assertIsNone(self.answer(message(REPLY), [*both, draft(3, REPLY)]),
                          "nobody can tell which of two tasks it was")

    def test_of_two_of_one_task_the_one_that_is_carried_better_is_the_draft(self):
        both = [draft(1, REPLY), draft(2, CHANGED, task=1)]
        self.assertEqual(self.answer(message(CHANGED), both), taken(2, "same"))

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


class DifferentWork(Case):
    """A message that names other work than a draft and its task is not that draft."""

    PLAIN = "It can go in, I have read it and the tests pass."   # names no work

    def test_identifiers_of_one_kind_that_share_none_are_different_work(self):
        """The message of the task names one thing and the person's message another. The
        draft, which the message holds whole, names nothing."""
        link = "https://example.com/acme/app"
        for named, said, apart, why in (
            ("PR 12", "PR 12", False, "the same pull request"),
            ("PR 12", "PR 13", True, "another pull request"),
            ("PR 12", "pr #13", True, "in small letters, with a number sign"),
            ("PR12", "PR#13", True, "without a space before the number"),
            ("pull request 12", "Pull Request 13", True, "the words written out"),
            ("pull requests 12", "PR 13", True, "the words in the plural"),
            ("PR 12", "pull request #13", True, "the words and a number sign"),
            ("PR 12", "pull request: 13", True, "the words and a colon"),
            ("PR 12", f"{link}/pull/13", True, "a link to another one"),
            ("PR 12", f"{link}/pullrequest/13", True, "a link of the other form"),
            ("PR 12", f"{link}/pull/12", False, "a link to the same one"),
            (f"{link}/pullrequest/12", "pull request 12", False, "its link and its number"),
            ("PR 12", "number 13", False, "a plain number names no work"),
            ("PR 12", "#13", False, "nor does a number sign alone"),
            ("PR 12", "SPR 13", False, "nor letters that only end in PR"),
            ("PR 12", "PR 13b", False, "nor a number that runs on into a letter"),
            ("PR 12", "pull 13", False, "nor the word pull without a slash"),
            ("OPS-311", "OPS-311", False, "the same ticket"),
            ("OPS-311", "OPS-312", True, "another ticket"),
            ("OPS-311", "WEB-311", True, "the same number under another key"),
            ("OPS-311", "ops-312", False, "a key in small letters is none"),
            ("AB-1", "AB-2", True, "a key of two characters"),
            ("A-1", "A-2", False, "one character is no key"),
            ("ABCDEFGHIJ-1", "ABCDEFGHIJ-2", True, "a key of ten characters"),
            ("ABCDEFGHIJK-1", "ABCDEFGHIJK-2", False, "eleven characters are no key"),
            ("X1Y2-7", "X1Y2-8", True, "digits after the first letter of a key"),
            ("2B-7", "2B-8", False, "a key starts with a letter"),
            ("OPS-311", "OPS-312b", False, "a ticket's number that runs on into a letter"),
            ("INC0012345", "INC0012346", True, "another service-desk number"),
            ("INC0012345", "inc0012345", False, "the same one in small letters"),
            ("inc0012345", "Inc0012346", True, "another one, in letters of either size"),
            ("REQ1001", "REQ1002", True, "the prefix REQ"),
            ("RITM1001", "RITM1002", True, "the prefix RITM"),
            ("CHG1001", "CHG1002", True, "the prefix CHG"),
            ("SCTASK1001", "SCTASK1002", True, "the prefix SCTASK"),
            ("PRB1001", "PRB1002", True, "the prefix PRB"),
            ("INC1001", "INC1002", True, "the prefix INC, and four digits"),
            ("INC101", "INC102", False, "three digits are no service-desk number"),
            ("DOC1001", "DOC1002", False, "nor are digits after other letters"),
            ("INC1001", "REQ1001", True, "the same digits after another prefix"),
            ("INC1001", "INC1002b", False, "digits that run on into a letter"),
            ("INC1001", "ZINC1002", False, "a prefix at the end of a longer word"),
            ("PR 12", "OPS-13", False, "a pull request and a ticket are not compared"),
            ("PR 12 for OPS-311", "PR 12 for OPS-312", True, "one kind shared, another not"),
            ("PR 12 for OPS-311", "PR 12", False, "what the message names is shared"),
            ("PR 12 and PR 14", "PR 14", False, "one of two is shared"),
            ("PR 12 in build 88", "PR 13 in build 88", True, "a plain number both name"),
            ("PR 12", "PR 13, while 12 waits", True, "the other's number, named plainly"),
            ("build 88", "build 89", False, "plain numbers name no work"),
            ("PR 12", "as agreed", False, "the message names no work"),
            ("the list", "PR 13", False, "the draft and its task name no work"),
        ):
            with self.subTest(why, named=named, said=said):
                waiting = [draft(1, self.PLAIN, about=f"Can you look at {named} today?")]
                got = self.answer(message(f"{self.PLAIN} ({said})"), waiting)
                self.assertEqual(got, None if apart else taken(1, "words"))

    def test_a_draft_is_about_what_it_and_the_message_of_its_task_name(self):
        plain, look = self.PLAIN, "Can you look at PR 12 today?"
        for about, text, said, expected, why in (
            (look, plain, f"{plain} So can PR 13.", None,
             "the message of the task names the pull request, the draft does not"),
            (ASKED, f"{plain} That was PR 12.", f"{plain} That was PR 13.", None,
             "the draft names it, the message of its task does not"),
            (ASKED, f"{plain} That was PR 12.", f"{plain} That was PR 12, thank you.",
             taken(1, "words"), "the draft's pull request, with other words"),
            (look, f"{plain} PR 13 replaces it.", f"{plain} PR 13 replaces it.",
             taken(1, "same"), "the draft names what the message names, its task another"),
            (look, plain, plain, taken(1, "same"), "the message names no work"),
            (None, plain, f"{plain} So can PR 13.", taken(1, "words"),
             "the message of the task was stored without its words"),
        ):
            with self.subTest(why):
                waiting = [draft(1, text, about=about)]
                self.assertEqual(self.answer(message(said), waiting), expected)

    def test_no_weaker_draft_is_taken_in_place_of_one_about_other_work(self):
        """The message is the draft it carries best or none: what it carries less well is
        not looked at again."""
        best = draft(1, "PR 4127 is reviewed, two small remarks.", about="Please review PR 4127.")
        weaker = draft(2, "PR 4130 is reviewed, two small remarks about names.",
                       about="And PR 4130, please?")
        said = message("PR 4130 is reviewed, two small remarks.")
        self.assertEqual(self.answer(said, [weaker]), taken(2, "words", 0.778))
        self.assertEqual(self.answer(message(best["text"]), [best, weaker]), taken(1, "same"))
        self.assertIsNone(self.answer(said, [best, weaker]))

    def test_own_words_about_other_work_are_not_the_draft(self):
        about = "Please review PR 4127 before the release."
        waiting = [draft(1, "PR 4127 is reviewed, I left two remarks.", about=about)]
        for said, expected, why in (
            ("Done, PR 4127 can go in.", taken(1, "quoted", 0.25), "the same pull request"),
            ("Done, it can go in.", taken(1, "quoted", 0.0), "no work named"),
            ("Done, PR 4130 can go in, 4127 waits.", None,
             "another pull request, and the first by its number alone"),
        ):
            with self.subTest(why):
                self.assertEqual(self.answer(message(said, quote=about), waiting), expected)


class OwnWords(Case):
    """A message that carries no draft is the one draft that waits in its conversation, but
    only where it quotes the message that draft's task was filed for. A quote is read as it
    is shown: the name of whoever is quoted, sometimes a time, and the quoted words, which
    may be cut short."""

    JOIN = "Will you join the review on Friday?"
    QUOTED = taken(1, "quoted", 0.1)     # `OWN` has one of the ten words of `REPLY`

    def test_own_words_that_quote_the_message_of_the_task(self):
        for said, quote, expected, why in (
            (OWN, ASKED, self.QUOTED, "the message of the task, quoted whole"),
            ("Sure, I will do that.", ASKED, taken(1, "quoted", 0.0), "none of the draft's words"),
            (OWN, ASKED.upper().replace(" ", "\n"), self.QUOTED, "other lines and capitals"),
            (OWN, "", None, "own words that quote nothing"),
            (OWN, None, None, "no quote"),
            (OWN, "Is the build green yet, and who looks at it?", None,
             "a quote of some other message"),
            ("", ASKED, None, "a quote and nothing of the person's own"),
            (None, ASKED, None, "a quote and no text"),
            ("👍", ASKED, None, "a quote and an emoji"),
            ("?!", ASKED, None, "a quote and two marks"),
            ("Ok", ASKED, taken(1, "quoted", 0.0), "a quote and one short word"),
            ("7", ASKED, taken(1, "quoted", 0.0), "a quote and one digit"),
        ):
            with self.subTest(why):
                self.assertEqual(self.answer(message(said, quote=quote), [draft(1)]), expected)

    def test_a_message_that_only_begins_with_a_draft_of_one_word_is_an_answer_in_own_words(self):
        waiting = [draft(1, "Yes.")]
        said = "Yes, but not before Friday."
        self.assertIsNone(self.answer(message(said), waiting), "it quotes nothing")
        self.assertEqual(self.answer(message(said, quote=ASKED), waiting),
                         taken(1, "quoted", 0.0), "it quotes the message of the task")

    def test_a_quote_shows_a_message_whatever_stands_around_its_beginning(self):
        """A message is known in a quote by its head: its first whole words, as few as have
        twenty letters and digits. The head of `ASKED` is `Can you send me the figures`."""
        deploy = "Did everything deploy correctly?"
        for about, quote, why in (
            (ASKED, f"Ada Example\n{ASKED}", "the name, then the question"),
            (ASKED, f"Ada Example 10:14\n{ASKED}", "the name, a time in digits, the question"),
            (ASKED, f"{ASKED}\nAda Example, 10:14", "the question, then the name and a time"),
            (deploy, f"Ada Example\n{deploy}", "a question of four words under a name of two"),
            (ASKED, "Ada Example\nCan you send me the figures for the quar…",
             "the question cut off after its head"),
            (ASKED, "Can you send me the figures of last year, please", "other words after it"),
            (words(7) + " and other things", words(10), "a quote that goes on otherwise"),
            (words(6) + " and other things", words(10), "and does so one word earlier"),
            (f"{ASKED} {words(40)}", ASKED, "the beginning of a long message"),
        ):
            with self.subTest(why):
                said = message(OWN, quote=quote)
                self.assertEqual(self.answer(said, [draft(1, about=about)]), self.QUOTED)

    def test_a_quote_shows_a_message_only_by_its_whole_head_in_one_run(self):
        numbers = "Is it 1234567890 and 0987654321 again?"
        for about, quote, why in (
            (ASKED, "Can you send me the figur", "cut off inside its head, after 20 letters"),
            (ASKED, "Can you send me the figu", "cut off one letter earlier"),
            (ASKED, "You can send me the figures for the quarterly report today?",
             "the words of its head in another order"),
            (ASKED, "Can you please send me the figures for the quarterly report today?",
             "a word between the words of its head"),
            (ASKED, "Ada ExampleCan you send me the figures", "a name that runs into its head"),
            (ASKED, "Can you send me the figures10:14", "a time that runs on from its head"),
            (numbers, "1234567890 and 0987654", "words from the middle of the message"),
            (numbers, "1234567890 and 098765", "and one digit fewer of them"),
        ):
            with self.subTest(why):
                said = message(OWN, quote=quote)
                self.assertIsNone(self.answer(said, [draft(1, about=about)]))

    def test_the_head_ends_with_the_word_that_reaches_twenty_letters_and_digits(self):
        for about, quote, expected, why in (
            (ASKED, "Can you send me the figures", self.QUOTED, "a word from 15 letters to 22"),
            (ASKED, "Can you send me the", None, "the 15 letters before that word"),
            (self.JOIN, "Will you join the review", self.QUOTED, "a word that ends on the 20th"),
            (self.JOIN, "Will you join the", None, "the 14 letters before that word"),
        ):
            with self.subTest(why):
                said = message(OWN, quote=quote)
                self.assertEqual(self.answer(said, [draft(1, about=about)]), expected)

    def test_a_message_of_fewer_than_twenty_letters_and_digits_is_shown_by_no_quote(self):
        """It has no head, so an answer that quotes it leaves its task open."""
        for about, expected, why in (
            ("Is build 880 green today?", self.QUOTED, "twenty letters and digits"),
            ("Is build 88 green today?", None, "nineteen letters and digits"),
            ("Is build_88 green today?", None, "nineteen, and an underscore, which is neither"),
            ("Can you review?", None, "a short question"),
            ("", None, "a message without words"),
            (None, None, "a message that was stored without its words"),
        ):
            with self.subTest(why):
                said = message(OWN, quote=f"Ada Example\n{about}")
                self.assertEqual(self.answer(said, [draft(1, about=about)]), expected)

    def test_a_quote_that_shows_another_message_as_well_ties_to_neither(self):
        waiting = [draft(1)]
        task = task_of(waiting[0])
        for others, expected, why in (
            ([], self.QUOTED, "nothing else is stored of the conversation"),
            ([task], self.QUOTED, "the message of the task is no other message"),
            ([task, stored(1, "Good morning!"), stored(2, OWN), stored(3, None)], self.QUOTED,
             "the others say other things, and one has no words"),
            ([task, stored(1, f"{ASKED} I need them by noon.")], None, "the words once more"),
            ([stored(1, ASKED)], None, "the same words in another message"),
            ([task, stored(1, "Can you send me the figures for last year as well?")], None,
             "another message with the same beginning"),
            ([task, stored(1, "CAN YOU SEND ME THE FIGURES?")], None, "that beginning in capitals"),
            ([task, stored(1, "Can you send me the figure?")], self.QUOTED,
             "a beginning that differs in its last word"),
            ([task, stored(1, "Can you send me?")], self.QUOTED,
             "a short message, every word of which is in the quote"),
            ([task, stored(1, "The figures for the quarterly report are late.")], None,
             "a message whose beginning stands later in the quote"),
        ):
            with self.subTest(why):
                said = message(OWN, quote=ASKED)
                self.assertEqual(self.answer(said, waiting, others), expected)

    def test_another_message_is_shown_by_its_own_head(self):
        """The head of a message that begins `word0 word1 word2 word3` is those four words."""
        waiting = [draft(1, about=f"{words(10)} please")]
        for text, expected in ((f"{words(7)} and so on", None),
                               (f"{words(6)} and so on", None),
                               (f"{words(4)} and so on", None),
                               (f"{words(3)} and so on", self.QUOTED)):
            with self.subTest(text=text):
                others = [task_of(waiting[0]), stored(1, text)]
                said = message(OWN, quote=words(10))
                self.assertEqual(self.answer(said, waiting, others), expected)

    def test_the_other_messages_may_be_left_out(self):
        self.assertEqual(answered(message(OWN, quote=ASKED), [draft(1)]), self.QUOTED)

    def test_only_the_one_draft_that_waits_in_the_conversation_is_answered_so(self):
        here = draft(2, REVIEW, about=self.JOIN)
        in_ops = draft(2, REVIEW, conversation=OPS, about=self.JOIN)
        in_chat = draft(2, REVIEW, conversation=ADA, about=self.JOIN)
        for drafts, where, quote, expected, why in (
            ([draft(1)], TEAM, ASKED, self.QUOTED, "the only draft that waits here"),
            ([draft(1), here], TEAM, ASKED, None, "two wait here"),
            ([draft(1), in_ops], TEAM, ASKED, self.QUOTED, "the second one waits elsewhere"),
            ([draft(1)], ADA, ASKED, None, "the draft waits in another conversation"),
            ([draft(1), in_chat], ADA, ASKED, None, "the task of a draft that waits elsewhere"),
            ([draft(1), in_chat], ADA, self.JOIN, taken(2, "quoted", 0.125),
             "the task of the chat's own draft"),
        ):
            with self.subTest(why):
                said = message(OWN, conversation=where, quote=quote)
                self.assertEqual(self.answer(said, drafts), expected)

    def test_only_a_draft_that_stood_when_the_message_was_sent_is_answered_so(self):
        newer = "No, the figures are not ready, I will send them on Monday."
        pair = [draft(1, created=SENT - 10 * MINUTE, state="superseded", replaced=SENT),
                draft(2, newer, created=SENT, task=1)]
        for sent, expected, why in (
            (SENT - 1, self.QUOTED, "before the replacement"),
            (SENT, self.QUOTED, "in the millisecond of the replacement"),
            (SENT + 1, taken(2, "quoted", 0.083), "after the replacement"),
        ):
            with self.subTest(why):
                said = message(OWN, sent=sent, quote=ASKED)
                self.assertEqual(self.answer(said, pair), expected)
        said = message(OWN, quote=ASKED)
        gone = draft(1, state="superseded", replaced=SENT - 1)
        self.assertIsNone(self.answer(said, [gone]), "a draft that no longer stood")
        self.assertIsNone(self.answer(said, [draft(1, created=SENT)]), "a draft not written yet")
        later = draft(2, REVIEW, created=SENT + 1, about=self.JOIN)
        self.assertEqual(self.answer(said, [draft(1), later, gone]), self.QUOTED,
                         "drafts that did not stand are no second and third one")

    def test_a_message_that_carries_a_draft_is_no_answer_in_own_words(self):
        self.assertEqual(self.answer(message(REPLY, quote=ASKED), [draft(1)]), taken(1, "same"),
                         "the draft, sent as a reply to the message of its task")
        groups = [draft(1, conversation=TEAM), draft(2, conversation=OPS),
                  draft(3, REVIEW, conversation=ADA, about=self.JOIN)]
        said = message(REPLY, conversation=ADA, quote=self.JOIN)
        self.assertEqual(self.answer(said, groups[1:]), taken(2, "same"),
                         "it carries one draft and quotes the task of another")
        self.assertIsNone(self.answer(said, groups),
                          "two carried alike: the chat's own draft, whose task is quoted, waits")
        few = [draft(1, BRIEF, conversation=TEAM),
               draft(3, REVIEW, conversation=ADA, about=self.JOIN)]
        self.assertEqual(self.answer(message(BRIEF, conversation=ADA, quote=self.JOIN), few),
                         taken(3, "quoted", 0.125),
                         "a short draft from elsewhere is not carried here: the quote decides")


class WithoutSpaces(Case):
    """A script that puts no spaces between words. A word there is what stands between two
    marks, and a letter is one of its characters."""

    ONE = "我明天上午在公司。"                 # one part, which is one word
    TWO = "我明天上午在公司，下午不在。"        # two parts

    def test_a_draft_is_carried_whole_or_part_by_part(self):
        for text, said, expected, why in (
            (self.ONE, self.ONE, taken(1, "same"), "sent as written"),
            (self.ONE, "我明天上午在公司！", taken(1, "words"), "its one part, with another mark"),
            (self.ONE, f"好的，{self.ONE}", None, "its one part, after another part"),
            (self.TWO, f"好的，{self.TWO}", taken(1, "words"), "its two parts, after another part"),
            (self.ONE, "我今天上午在公司。", None, "one character of its one part changed"),
            (self.TWO, "我明天上午在公司，下午也在。", None, "one of its two parts changed"),
            (self.TWO, "下午不在，我明天上午在公司。", taken(1, "words"), "its parts in another order"),
        ):
            with self.subTest(why):
                self.assertEqual(self.answer(message(said), [draft(1, text)]), expected)

    def test_elsewhere_the_parts_are_the_words_that_are_counted(self):
        for parts, expected in ((8, taken(1, "same")), (7, None)):
            with self.subTest(parts=parts):
                text = "，".join("甲乙丙丁戊己庚辛"[:parts]) + "。"
                elsewhere = message(text, conversation=ADA)
                self.assertEqual(self.answer(elsewhere, [draft(1, text)]), expected)
        self.assertIsNone(self.answer(message(self.TWO, conversation=ADA), [draft(1, self.TWO)]),
                          "a sentence of two parts is two words, however long it is")

    def test_a_quote_shows_a_message_by_the_parts_that_begin_it(self):
        """The head of a message is whole parts there, as few as have twenty characters."""
        long = "请问你明天上午能不能把季度报告的数字发给我，谢谢。"      # parts of 21 and 2 characters
        two = "请问你能不能把数字发给我，我明天上午在公司，谢谢。"       # parts of 12, 8 and 2
        short = "请问你能不能把数字发给我，明天上午在公司。"             # 19 characters in all
        tied = taken(1, "quoted", 0.0)
        for about, quote, expected, why in (
            (long, f"Ada Example\n{long}", tied, "a first part of 21 characters, under a name"),
            (long, long[:21], tied, "that part alone"),
            (long, long[:20], None, "that part, cut one character short"),
            (long, long[:19], None, "and cut two characters short"),
            (two, two[:21], tied, "two parts that have twenty characters between them"),
            (two, two[:12], None, "the first of those two parts"),
            (short, short, None, "a message of nineteen characters, quoted whole"),
        ):
            with self.subTest(why):
                said = message("好的，马上。", quote=quote)
                waiting = [draft(1, self.ONE, about=about)]
                self.assertEqual(self.answer(said, waiting), expected)


if __name__ == "__main__":
    unittest.main()
