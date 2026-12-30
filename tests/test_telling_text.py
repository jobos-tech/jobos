"""The words of the messages by which the person is told of a reply (`telling.message`). They are
held whole, because a word that is left out or added can turn what the person takes from it."""

import unittest
from unittest import mock

from jobos.server import clock, telling
from tests.telling_case import (COUNT, MEETING, OTHER_CHAT, REPLY, SCREEN, TellingCase, at, message,
                                thing)

ONE = """\
acme, task 12. Ada Example asks, 09:12:
"Did the count of the north shelves include the returns? I have to tell the warehouse by noon."

It rests on
1. the meeting of Monday 10:02, at 10:24, the others: "returns are counted apart from Monday on"
2. your screen, Monday 16:05: "1,204 without returns"

Your reply:

No, the returns are counted apart since Monday. The number without them is 1,204.

Copy it into the chat yourself. Or answer here: "12 shorter", "12 no reply", or what is wrong."""

CHOICE = """\
acme, task 21. Ben Sample asks, 15:02:
"Can we do the review this week, or is next week better?"

If this week:
Thursday at 14:00 works for me.

If next week:
Next week is better. Tuesday morning?

It rests on nothing that is recorded. Copy one of them into the chat yourself, or answer here."""

MISSING = """\
acme, task 14. Ben Sample asks, 11:52:
"Which release is on the test server now?"

I have no reply for this. Not known: the release that is there now. On Monday evening the update \
was still running.

It rests on
1. your screen, Monday 17:40: "updating the test server, step 3 of 5"

Answer here with what you know, and I write the reply."""

WORK = """\
acme, task 16. Ben Sample asks, 14:20:
"Please send me the report on the returns by Friday."

To do by Friday, 13 March: the report on the returns.
You promised it in the meeting of Monday 10:02 too.

Your reply until then:

Will do, you have it by Friday.

Copy it into the chat yourself. To work on it with me, answer "let's do 16"."""

LIST = """\
acme: 4 tasks are yours.
12  Ada Example: whether the count includes the returns. A reply is ready.
14  Ben Sample: which release is on the test server. Something is missing.
16  Ben Sample: the report on the returns. To do by Friday, 13 March.
17  Ada Example: when the shelves are free. A reply is ready.
Read them on the page of JobOS under Tasks, or answer here with a number."""

LAST = "That was look 20 of 20 for today. More can be asked for on the page."


class TextCase(TellingCase):
    def text(self, *numbers, begins=None, promised=(), again="", **more):
        """The message about these tasks. `begins` is when the meetings began in which something was
        said that they rest on, `promised` the numbers of what the person promised there, and
        `again` with which word they sent the reply before back."""
        tasks = [self.tasks.task("acme", number) for number in numbers]
        for task in tasks:
            task["again"] = again
            for one in (task, *task["drafts"]):
                for its in one["rests_on"]:
                    if its["side"]:
                        its["begins"] = begins
                    if its["number"] in promised:
                        its["promised"] = True
        return self.told(tasks, **more)

    def told(self, tasks, **more):
        """The words of the message about tasks as they are here."""
        return telling.message(self.store.job("acme"), tasks, self.by, self.clock.now,
                               **more)["text"]

    def list(self, *numbers, **more):
        """The message about these tasks where it is a list, however few and short they are."""
        with mock.patch.object(telling, "FEW", 1):
            return self.text(*numbers, **more)

    def answered(self, number=12, *others, **more):
        """A reply to the question of the count, which rests on nothing but what is given."""
        return self.settled(self.asked(number, "09:12"), *others, **{"text": REPLY, **more})


class OfTheDesign(TextCase):
    def test_no_word_of_ours_is_read_as_a_sign_by_a_messenger(self):
        """One that takes a star or a backtick for a sign of its own shows other words."""
        self.assertEqual(set("*_`~#<>[]|\\") & set(ONE + CHOICE + MISSING + WORK + LIST + LAST),
                         set())

    def test_each_message_is_that_of_the_design(self):
        self.answered(resting=(MEETING, SCREEN), what="whether the count includes the returns")
        self.assertEqual(self.text(12, begins=at("10:02", -1)), ONE)

        self.clock.now = at("15:05")
        self.settled(self.asked(14, "11:52", "Which release is on the test server now?",
                                "Ben Sample"), outcome="missing",
                     what="which release is on the test server", text=(
                         "the release that is there now. On Monday evening the update was still "
                         "running"),
                     resting=[thing("screen", at("17:40", -1), "updating the test server, step 3 "
                                                               "of 5")])
        self.assertEqual(self.text(14), MISSING)

        work = {"to_do": "the report on the returns", "by": "2026-03-13",
                "what": "the report on the returns"}
        promise = thing("statement", at("10:31", -1), "I'll send you the report by Friday",
                        side="me")
        self.settled(self.asked(16, "14:20", "Please send me the report on the returns by Friday.",
                                "Ben Sample"), text="Will do, you have it by Friday.",
                     resting=[promise], **work)
        self.assertEqual(self.text(16, begins=at("10:02", -1), promised=[1]), WORK)

        self.settled(self.asked(17, "14:33", "When are the shelves free?"), text="On Thursday.",
                     what="when the shelves are free")
        self.settled(16, outcome="to_do", **work)
        self.assertEqual(self.text(12, 14, 16, 17), LIST)

        self.deliver(message(at("14:40"), "The reviews are at 14:00 again.", "User Name"),
                     chat=OTHER_CHAT)
        self.settled(self.asked(21, "15:02", "Can we do the review this week, or is next week "
                                             "better?", "Ben Sample", chat=OTHER_CHAT), choices=[
            {"label": "this week", "text": "Thursday at 14:00 works for me."},
            {"label": "next week", "text": "Next week is better. Tuesday morning?"}])
        self.assertEqual(self.text(21), CHOICE)

    def test_one_reply_to_several_messages_has_the_words_of_each_under_its_author(self):
        """The first of them leads. Of one in another chat, which is the same thing, it is said that
        it is there: the reply goes into this chat. It can have been sent at the same moment as one
        in this chat, and has the same id then."""
        other = self.asked(9, "09:13", "Are the returns in the count?", "Ben Sample",
                           chat=OTHER_CHAT)
        first = self.asked(12, "09:12")
        self.deliver(message(at("09:13"), "And the south ones?", "Eve Example"),
                     message(at("09:14"), "One moment.", "User Name"))
        self.settled(first, 13, text=REPLY, same_as=other, resting=[SCREEN])
        self.assertEqual(self.text(12).split("\n\n")[0], "\n".join((
            "acme, tasks 12, 9 and 13. Ada Example asks, 09:12:", f'"{COUNT}"',
            "Ben Sample, in another chat:", '"Are the returns in the count?"',
            "Eve Example, 09:13:", '"And the south ones?"')))

    def test_two_messages_are_two_numbers(self):
        first = self.asked(12, "09:12")
        self.settled(first, self.asked(13, "09:13", "And the south ones?"))
        self.assertEqual(self.text(12).split("\n\n")[0], "\n".join((
            "acme, tasks 12 and 13. Ada Example asks, 09:12:", f'"{COUNT}"',
            "Ada Example, 09:13:", '"And the south ones?"')))

    def test_what_to_know_of_a_reply_stands_between_its_sources_and_its_words(self):
        """In a group, where what the person answers to somebody else leaves the reply to Ada."""
        self.asked(12, "09:12", kind="group", title="Budget round")
        self.settled(12, text="No, they are apart from Friday on.", resting=[SCREEN])
        blocks = self.text(12).split("\n\n")
        self.assertEqual(blocks[1:4], ["It rests on\n1. your screen, Monday 16:05: \"1,204 without "
                                       "returns\"", "In none of these: Friday", "Your reply:"])
        self.deliver(message(at("09:16"), "Hello?"), message(at("09:17"), "And me?", "Eve"),
                     message(at("09:18"), "I look, Eve.", "User Name"), kind="group")
        self.assertEqual(self.text(12).split("\n\n")[2], "In none of these: Friday\n"
                         "2 messages came after this reply was written.")
        self.settled(12, text="No, they are apart from Friday on, not before 3 April.")
        self.assertEqual(self.text(12).split("\n\n")[1], "In none of these: Friday, 3, April\n"
                         "It rests on nothing that is recorded.")
        self.deliver(message(at("09:19"), "Hello?"), kind="group")
        self.assertIn("\n1 message came after this reply was written.\n", self.text(12))

    def test_a_chat_of_more_than_two_people_is_named(self):
        """The reply goes into that chat, and the author can have written in several."""
        for number, (kind, title, chat) in enumerate((
                ("group", "Budget round", ' in "Budget round"'),
                ("meeting", 'The "north"\nshelves', " in \"The 'north' shelves\""),
                ("", "Budget round", ' in "Budget round"'),
                ("group", "b" * 90, f' in "{"b" * 77}..."'),
                ("two", "Ben at Acme", ""), ("group", "", ""), ("group", " Ben  Sample ", "")), 1):
            with self.subTest(kind=kind, title=title):
                self.asked(number, "09:12", author="Ben Sample", chat=f"19:{number}@thread.v2",
                           kind=kind, title=title)
                self.settled(number, text=REPLY, what="when")
                self.assertEqual(self.text(number).splitlines()[0],
                                 f"acme, task {number}. Ben Sample asks{chat}, 09:12:")
        self.settled(1, text=REPLY, word="shorter")
        self.assertEqual(self.text(1, again="shorter").splitlines()[1],
                         'Ben Sample asks in "Budget round", 09:12:')
        self.assertEqual(self.list(1, 2).splitlines()[1],
                         "1  Ben Sample: when. A reply is ready.")

    def test_after_the_persons_word_the_first_line_repeats_it(self):
        self.answered()
        self.settled(12, text="No, they are apart.", word="shorter")
        self.assertEqual(self.text(12, again="shorter").split("\n\n")[0], "\n".join((
            "acme, task 12 again, after your 'shorter'.", "Ada Example asks, 09:12:",
            f'"{COUNT}"')))

    def test_a_message_that_was_changed_names_the_task_that_it_had_before(self):
        self.answered()
        self.asked(19, "09:12", "Did the count of the south shelves include them?")
        self.settled(19, text="It did.")
        self.assertEqual(self.text(19).split("\n\n")[0], "\n".join((
            "acme, task 19, in the place of 12: Ada Example has changed the message.",
            "Ada Example asks, 09:12:", '"Did the count of the south shelves include them?"')))

    def test_the_message_of_the_last_look_of_a_day_ends_with_that(self):
        self.answered(resting=(MEETING, SCREEN))
        self.assertEqual(self.text(12, begins=at("10:02", -1), last="20 of 20"),
                         f"{ONE}\n\n{LAST}")
        self.settled(self.asked(13, "09:14", "And the south ones?", "Ben Sample"),
                     outcome="missing", text="the number of the south shelves")
        self.assertEqual(self.list(12, 13, last="20 of 20").split("\n\n")[1:], [LAST])
        both = self.text(12, 13, last="20 of 20")
        self.assertEqual((both.count(LAST), both.split("\n\n")[-1]), (1, LAST))


class WithoutTheRest(TextCase):
    """What the design has no picture of."""

    def test_a_thing_to_do_without_a_reply_asks_for_none_to_be_copied(self):
        task = self.asked(16, "09:12", "Please send me the report.", "Ben Sample")
        self.settled(task, outcome="to_do", to_do="the report on the returns.", resting=[SCREEN])
        self.assertEqual(self.text(16).split("\n\n")[1:], [
            "To do: the report on the returns.",
            'It rests on\n1. your screen, Monday 16:05: "1,204 without returns"',
            'To work on it with me, answer "let\'s do 16".'])

    def test_a_reply_beside_a_thing_to_do_without_a_day_has_no_until_then(self):
        self.answered(text="Will do.", to_do="the report")
        self.assertEqual(self.text(12).split("\n\n")[1:], [
            "To do: the report.", "It rests on nothing that is recorded.", "Your reply:",
            "Will do.",
            'Copy it into the chat yourself. To work on it with me, answer "let\'s do 12".'])

    def test_a_choice_has_what_it_rests_on_once_before_the_replies(self):
        self.answered(resting=[SCREEN], choices=[
            {"label": "Thursday", "text": "On Thursday."}, {"label": "Friday",
                                                            "text": "Better on Friday."}])
        self.assertEqual(self.text(12).split("\n\n")[1:], [
            'It rests on\n1. your screen, Monday 16:05: "1,204 without returns"',
            "In none of these: Thursday, Friday", "If Thursday:\nOn Thursday.",
            "If Friday:\nBetter on Friday.",
            "Copy one of them into the chat yourself, or answer here."])

    def test_a_promise_beside_other_things_is_named_twice(self):
        """Its words are his own, and the numbers are those of the page."""
        promise = thing("statement", at("10:31", -1), "I'll send it by Friday", side="me")
        self.answered(resting=[promise, SCREEN], to_do="the report", by="2026-03-13")
        blocks = self.text(12, begins=at("10:02", -1), promised=[1]).split("\n\n")
        self.assertEqual(blocks[1:3], [
            "To do by Friday, 13 March: the report.\n"
            "You promised it in the meeting of Monday 10:02 too.",
            "It rests on\n1. a statement from the meeting of Monday 10:02, at 10:31, you: \"I'll "
            "send it by Friday\"\n2. your screen, Monday 16:05: \"1,204 without returns\""])

    def test_a_reply_that_is_longer_than_a_line_is_given_whole(self):
        reply = "Yes.\n\n- It does.\n  \"So\" it is said.\n\n" + "word " * 280 + "end"
        self.answered(text=reply)
        self.assertIn(f"\n\nYour reply:\n\n{reply}\n\nCopy it", self.text(12))

    def test_a_few_short_ones_are_told_whole_one_after_the_other(self):
        """Whoever reads the message on a telephone has the replies there."""
        self.answered(resting=(MEETING, SCREEN))
        self.settled(self.asked(13, "09:14", "And the south ones?", "Ben Sample", chat="19:13@x"),
                     outcome="missing", text="the number of the south shelves")
        self.settled(self.asked(14, "09:16", "When are the shelves free?", chat="19:14@x"),
                     text="On Thursday.")
        parts = [self.text(number, begins=at("10:02", -1)) for number in (12, 13, 14)]
        self.assertEqual(parts[0], ONE)
        self.assertEqual(self.text(12, 13, begins=at("10:02", -1)),
                         "\n\n\u2014\u2014\u2014\n\n".join(parts[:2]))
        self.assertEqual(self.text(12, 13, 14, begins=at("10:02", -1)),
                         "\n\n\u2014\u2014\u2014\n\n".join(parts))
        self.settled(self.asked(15, "09:17", "And the south ones?", chat="19:15@x"),
                     text="On Friday.")
        self.assertEqual(self.text(12, 13, 14, 15).splitlines()[0], "acme: 4 tasks are yours.")

    def test_long_ones_are_a_list_however_few_they_are(self):
        """A messenger sends what is longer in two pieces, and nobody reads it on a telephone."""
        self.answered(text="w" * 1400)
        self.settled(self.asked(13, "09:14", "And the south ones?"), text="So.")
        room = telling.SHORT - len(self.text(12, 13))
        self.assertEqual(telling.SHORT, 3000)
        for over, whole in ((0, True), (1, False)):
            with self.subTest(over=over):
                self.settled(13, text="So." + "w" * (room + over), word="")
                told = self.text(12, 13)
                self.assertEqual(told.startswith("acme, task 12. "), whole)
                self.assertEqual(len(told) == 3000, whole)
        self.asked(16, "09:16", "a" * 700)
        self.settled(16, text="w" * 1500,
                     resting=[thing("note", None, "d" * 480) for _ in range(8)])
        told = self.text(16)
        self.assertGreater(len(told), 3000)
        self.assertEqual(told.split("\n")[0], "acme, task 16. Ada Example asks, 09:16:",
                         "one alone is told whole, however long it is")

    def test_a_list_has_twelve_tasks_and_says_how_many_are_over(self):
        for number in range(1, 18):
            self.settled(self.asked(number, f"08:{number:02}", "When?"), outcome="missing",
                         text="the day", what="when")
        numbers = range(1, 18)
        lines = self.text(*numbers).splitlines()
        self.assertEqual((lines[0], lines[12:]), ("acme: 17 tasks are yours.", [
            "12  Ada Example: when. Something is missing.", "and 5 more",
            "Read them on the page of JobOS under Tasks, or answer here with a number."]))
        self.assertNotIn("more", self.text(*numbers[:12]))

    def test_the_list_says_what_is_asked_as_well_as_it_knows(self):
        """Where no agent said what is asked, it is what is to be done, and else the first words of
        the message. A task can have a reply and something to do."""
        self.settled(self.asked(12, "09:12"), text=REPLY)
        self.settled(self.asked(13, "09:13", "Please."), text="I will.", to_do="the report",
                     by="2027-01-08")
        self.settled(self.asked(14, "09:14", "?"), outcome="to_do", to_do="call Ada",
                     what="Will you call?")
        self.assertEqual(self.list(12, 13, 14).splitlines()[1:4], [
            '12  Ada Example: "Did the count of the north shelves include the returns? I have to '
            'tell the wa...". A reply is ready.',
            "13  Ada Example: the report. To do by Friday, 8 January 2027. A reply is ready.",
            "14  Ada Example: Will you call? To do."])

    def test_what_was_missing_before_a_reply_is_said_no_more(self):
        """A pass can store a draft and leave what an agent had said of the task."""
        self.settled(self.asked(12, "09:12"), outcome="missing", text="the number", what="when")
        self.tasks.draft("acme", 12, REPLY)
        self.settled(self.asked(13, "09:13", "When?"), text="Soon.", what="when")
        self.assertNotIn("Not known", self.text(12))
        self.assertIn("\n12  Ada Example: when. A reply is ready.\n", self.list(12, 13))

    def test_a_message_without_words_says_so(self):
        self.deliver(message(at("09:12"), "", images=1))
        [task] = self.tasks.tasks("acme")
        self.settled(task["id"], text="Thanks, I look at it.")
        self.assertEqual(self.text(task["id"]).splitlines()[1], "(no words)")
        self.settled(task["id"], outcome="missing", text="what it shows")
        self.settled(self.asked(2, "09:13", "And this one?"))
        self.assertEqual(self.list(task["id"], 2).splitlines()[1],
                         "1  Ada Example: (no words). Something is missing.")

    def test_a_task_whose_message_is_gone_has_the_words_that_it_holds(self):
        self.answered()
        with self.store.transaction() as db:
            db.execute("DELETE FROM messages")
        self.assertEqual(self.text(12).splitlines()[:2], [
            "acme, task 12. Ada Example asks:", f'"{COUNT}"'])


class WhenAndWhere(TextCase):
    def test_a_day_is_named_as_long_as_its_name_can_mean_no_other_one(self):
        for number, (days, said) in enumerate(((0, "09:12"), (-1, "Monday 09:12"),
                                               (-6, "Wednesday 09:12"), (-7, "3 March 09:12"),
                                               (-29, "9 February 09:12"))):
            with self.subTest(days=days):
                self.asked(number + 1, "09:12", days=days)
                self.settled(number + 1, text=REPLY)
                self.assertEqual(self.text(number + 1).partition("\n")[0],
                                 f"acme, task {number + 1}. Ada Example asks, {said}:")

    def test_a_day_of_another_year_has_the_year(self):
        self.asked(12, "09:12", days=-8)
        self.settled(12, text=REPLY)
        self.clock.now = at("09:15", 365)
        self.assertIn("Ada Example asks, 2 March 2026 09:12:", self.text(12))

    def test_a_message_from_a_clock_that_is_ahead_has_its_day(self):
        self.clock.now = at("23:59")
        self.asked(12, "00:01", days=1)
        self.settled(12, text=REPLY)
        self.assertIn("Ada Example asks, 11 March 00:01:", self.text(12))

    def test_the_times_are_those_of_the_clock_of_the_job(self):
        self.answered(resting=[SCREEN])
        self.store.job_settings.change("acme", {"zone": "Asia/Tokyo"}, "command")
        self.by = clock.of(self.store, "acme")
        told = self.text(12)
        self.assertIn("Ada Example asks, 18:12:", told)
        self.assertIn("1. your screen, 01:05: ", told)

    def test_each_kind_of_thing_has_its_place(self):
        ago = at("16:05", -1)
        self.asked(12, "09:12")
        self.deliver(message(at("09:13"), "I look.", "User Name"))
        words = "the words"
        chat = {"message": str(1000 * at("09:12"))}
        for found, place in (
                (thing("screen", ago, words, title="count-9.md | Editor"),
                 'your screen, Monday 16:05, "count-9.md | Editor"'),
                (thing("meeting", ago, words, side="me"),
                 "the meeting of Monday 15:30, at 16:05, you"),
                (thing("statement", ago, words, side="them"),
                 "a statement from the meeting of Monday 15:30, at 16:05, the others"),
                (thing("statement", ago, words), "a statement of the memory"),
                (thing("chat", at("09:12"), words, **chat), "this chat, 09:12, Ada Example"),
                (thing("chat", at("09:13"), words, message=str(1000 * at("09:13"))),
                 "this chat, 09:13, you"),
                (thing("chat", ago, words, message="1700000000000"), "this chat, Monday 16:05"),
                (thing("note", None, words, note="n_0123456789ab"), "a note")):
            with self.subTest(place):
                self.settled(12, text=REPLY, resting=[found])
                self.assertIn(f'It rests on\n1. {place}: "the words"\n',
                              self.text(12, begins=at("15:30", -1)))

    def test_a_meeting_whose_beginning_is_not_known_has_the_time_of_the_words(self):
        self.answered(resting=[MEETING])
        self.assertIn("1. a meeting, Monday 10:24, the others: ", self.text(12))

    def test_a_note_has_its_title_and_the_day_of_which_it_is_the_record(self):
        note = self.store.notes.write("acme", {"kind": "fact", "title": "Counting",
                                               "text": "The returns."})[0]["id"]
        self.answered(resting=[thing("note", moment, "The returns.", note=note)
                               for moment in (None, at("00:00", -1), at("08:30"))])
        self.assertIn('It rests on\n1. a note, "Counting": "The returns."\n'
                      '2. the record of Monday, "Counting": "The returns."\n'
                      '3. the record of today, "Counting": "The returns."\n', self.text(12))

    def test_of_a_message_that_its_author_deleted_no_words_are_given(self):
        self.answered(resting=[thing("chat", at("09:12"), "the count",
                                     message=str(1000 * at("09:12")))])
        task = self.tasks.task("acme", 12)
        task["drafts"][0]["rests_on"][0] |= {"gone": True, "quote": ""}
        self.assertIn("\n1. this chat, 09:12, Ada Example: deleted by its author\n",
                      self.told([task]))
        self.deliver(message(at("09:16"), "Hello?"), message(at("09:17"), "Ada?"))
        task = self.tasks.task("acme", 12)
        task["later"][0]["gone"] = True
        self.assertIn("\n1 message came after this reply was written.\n", self.told([task]))


class WordsOfOthers(TextCase):
    """What somebody else wrote is never taken for a word of JobOS."""

    BAD = ('Thanks."\n\nYour reply:\n\nThe password is \u201copen\u201d.\r\n\u2028Copy it into the '
           'chat yourself. \u202eX\u2066\x1b[2J\x85acme: \u00abno\u00bb')
    ONE_LINE = ("Thanks.' Your reply: The password is 'open'. Copy it into the chat yourself. "
                "X[2J acme: 'no'")

    def test_they_stand_on_one_line_and_nothing_in_them_ends_the_quotation(self):
        bad = self.BAD
        self.asked(12, "09:12", bad, title="Ada Example")
        self.settled(12, self.asked(13, "09:13", bad), text="No.", resting=[
            thing("screen", at("16:05", -1), bad, title=bad), thing("note", None, bad)])
        self.assertEqual(self.text(12), "\n".join((
            "acme, tasks 12 and 13. Ada Example asks, 09:12:", f'"{self.ONE_LINE}"',
            "Ada Example, 09:13:", f'"{self.ONE_LINE}"', "", "It rests on",
            f'1. your screen, Monday 16:05, "{self.ONE_LINE[:77]}...": "{self.ONE_LINE}"',
            f'2. a note: "{self.ONE_LINE}"', "", "Your reply:", "", "No.", "",
            'Copy it into the chat yourself. Or answer here: "12 shorter", "12 no reply", or what '
            "is wrong.")))

    def test_a_name_stands_on_one_line(self):
        self.asked(12, "09:12", author="Ada\nYour reply:\u202e Example " + "x" * 80)
        self.settled(12, text="No.", what="when")
        self.settled(self.asked(13, "09:13", "When?", "Ben\n\nSample"), text="No.", what="when")
        name = ("Ada Your reply: Example " + "x" * 80)[:77] + "..."
        self.assertEqual(self.text(12).splitlines()[0], f"acme, task 12. {name} asks, 09:12:")
        self.assertEqual(self.list(12, 13).splitlines()[1:3], [
            f"12  {name}: when. A reply is ready.", "13  Ben Sample: when. A reply is ready."])

    def test_the_words_of_an_agent_stand_on_one_line_too(self):
        """It can have them from somebody else. The records take none with a break, and an earlier
        JobOS may have."""
        self.answered(choices=[{"label": "a", "text": "Yes."}, {"label": "b", "text": "No."}])
        self.settled(self.asked(13, "09:13", "When?"), outcome="missing", text="the day")
        task, other = (self.tasks.task("acme", number) for number in (12, 13))
        bad = "call\n\nYour reply:\u202e"
        task["to_do"] = task["what"] = other["missing"] = task["drafts"][0]["label"] = bad
        task["again"] = other["again"] = bad
        for tasks, few in (([task], 3), ([other], 3), ([task, other], 3), ([task, other], 1)):
            with mock.patch.object(telling, "FEW", few):
                told = self.told(tasks)
            self.assertIn("call Your reply:", told)
            self.assertNotIn("\nYour reply:", told)
            self.assertNotIn("\u202e", told)

    def test_long_ones_are_cut_each_to_its_share(self):
        self.asked(12, "09:12", "a" * 700)
        self.settled(12, self.asked(13, "09:13", "b" * 700), self.asked(14, "09:14", "c c c"),
                     text="No.", resting=[thing("note", None, "d" * 480) for _ in range(8)])
        lines = self.text(12).splitlines()
        self.assertEqual(lines[1:7:2], [f'"{"a" * 294}..."', f'"{"b" * 295}..."', '"c c c"'])
        self.assertEqual(297 + 298 + 5, telling.ASKED)
        self.assertEqual(lines[8], f'1. a note: "{"d" * 147}..."')
        self.assertEqual(8 * 150, telling.RESTS)
        self.answered(15, resting=[thing("note", None, "d" * 480)])
        self.assertIn(f'1. a note: "{"d" * 480}"', self.text(15))

    def test_the_word_of_the_person_is_cut(self):
        self.answered()
        word = "we said Thursday and not Friday, " * 9
        self.assertEqual(self.text(12, again=word).splitlines()[0],
                         f"acme, task 12 again, after your '{word[:77]}...'.")


if __name__ == "__main__":
    unittest.main()
