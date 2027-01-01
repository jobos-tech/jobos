"""The meeting chat: who has it open and until when, what the agent is asked, and what a phone shows
of the answer. The agent is a stand-in with the form of `Asking.ask`."""

import inspect
import logging
import unittest
from typing import NamedTuple
from unittest import mock

from jobos.server import asking, live
from jobos.server.bot import live as live_bot
from jobos.server.bot import meeting
from jobos.server.bot.feature import Bold, Feature, Screen
from jobos.server.live import Call
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER
from tests.live_case import Case

SINCE = int(NOW)
KEYS = [["Suggest reply"], ["Suggest reply, with my screen"], ["Transcript", "End"]]
ANSWER = ("Asked: Can it go out by Friday?\nSay: Let me look that up and come back to you today.\n"
          "For you: The records have no date for it.")


class Question(NamedTuple):
    job: str
    chat: str
    text: str
    picture: bytes | None
    seconds: float
    reads: bool
    first: bool


class Asks:
    """Stands in the place of `asking.Asking`."""

    def __init__(self):
        self.asked: list[Question] = []
        self.answers: list[asking.Answer] = []
        self.interrupted: list[str] = []
        self.left: list[str] = []
        self.looked_up: list[str] = []
        self.hinders: dict | None = None
        self.meanwhile = lambda: None           # what happens while the agent is at it

    def ask(self, job, chat, text, picture=None, seconds=asking.SECONDS, reads=False,
            first=False):
        self.asked.append(Question(job, chat, text, picture, seconds, reads, first))
        self.meanwhile()
        return self.answers.pop(0) if self.answers else \
            asking.Answer(asking.ANSWERED, ANSWER, "")

    def interrupt(self, job, chat):
        self.interrupted.append(chat)
        return True

    def leave(self, job, chat):
        self.left.append(chat)

    def look_up(self, job):
        self.looked_up.append(job)

    def hindered(self, job, reads=False):
        return self.hinders if reads else None      # as each question is asked here


class Another(Feature):
    """A part that has asked somebody something, as one whose answer may be answered."""

    name = "mem"
    label = "Ask"

    def __init__(self):
        self.heard = []

    def pressed(self, press):
        press.desk.later(lambda: press.desk.ask(press.who, "it", "What do you want to know?"))

    def said(self, press, text, picture):
        self.heard.append(text)


class Meets(Case):
    def features(self):
        self.asks, self.other = Asks(), Another()
        self.seen: live.Look | Exception = live.Look(b"\xff\xd8\xffa picture", SINCE + 41.0)
        self.prepared: str | None = None
        return (*super().features(), self.other, meeting.Meeting(
            self.listener, self.asks, self.look, *self.brief()))

    def brief(self):
        return ()

    def look(self, job):
        if isinstance(self.seen, Exception):
            raise self.seen
        return self.seen

    def setUp(self):
        super().setUp()
        self.store.job_settings.change(self.job, {"person": "Maria"}, "command")
        self.store.outbox.turn(self.job, "meetings", False)
        self.store.outbox.turn(self.job, "name", False)
        self.begins(SINCE)

    def open(self, who=OWNER):
        self.write(who, "/menu")
        self.press(who, "Meeting chat")

    def say(self, *said):
        """Somebody says this in the call, and nobody is called by it."""
        self.listener.said += [
            {"start": SINCE + at, "end": SINCE + at + 2.0, "side": side, "text": text}
            for at, side, text in said]

    def rows(self):
        return [tuple(row) for row in self.store._all(
            "SELECT person, client, since FROM bot_chats ORDER BY person")]

    def lines(self, question=-1):
        """The lines of the call in a question."""
        return [line for line in self.asks.asked[question].text.splitlines()
                if line[:1].isdigit() and (" them: " in line or " me: " in line)]


class Opened(Meets):
    def test_the_agent_is_ready_for_a_question_when_a_call_begins(self):
        self.assertEqual(self.asks.looked_up, [self.job])
        # The server was started anew in the middle of a long call.
        self.calls.began(self.listener.call._replace(since=SINCE - 7200))
        self.assertEqual(self.asks.looked_up, 2 * [self.job])
        self.store.people.disconnect(self.job)      # so nobody can ask there
        self.calls.began(self.listener.call)
        self.assertEqual(self.asks.looked_up, 2 * [self.job])

    def test_the_keys_stand_beside_the_message_field(self):
        self.open(READER)
        shown = self.last(READER)
        self.assertEqual(shown.keys, KEYS)
        self.assertEqual(shown.text, (
            "Meeting chat\nThe call goes on since 14:53. \"Suggest reply\" writes what you can say "
            "now. Write a question, or a correction with ! in front. All that you write goes to "
            "your agent until you press End."))
        self.assertEqual(self.rows(), [(READER, self.studio.id, SINCE)])
        self.assertEqual(self.asks.asked, [], "nobody asked anything yet")

    def test_who_looks_after_the_computer_has_none(self):
        self.write(KEEPER, "/menu")
        self.assertNotIn("Meeting chat", sum(self.last(KEEPER).rows, []))
        self.press_data(KEEPER, "meeting:")
        self.assertEqual(self.rows(), [])

    def test_without_a_call_there_is_none(self):
        self.ends()
        self.write(OWNER, "/menu")
        self.assertEqual(self.press(OWNER, "Meeting chat"), "No meeting goes on now.")
        self.assertEqual(self.rows(), [])

    def test_without_an_agent_it_says_what_brings_one(self):
        self.asks.hinders = {"says": "No agent has this job yet. This gives it to yours:",
                             "does": "jobos hermes install acme"}
        self.open()
        self.assertEqual(self.last(OWNER).text, "No agent has this job yet. This gives it to "
                                                "yours: jobos hermes install acme")
        self.assertEqual(self.rows(), [])

    def test_a_button_of_an_earlier_call_opens_nothing(self):
        for data in (f"meeting:open:{SINCE - 60}", f"meeting:reply:{SINCE - 60}"):
            self.assertEqual(self.press_data(OWNER, data), "This call is over.")
        self.assertEqual((self.rows(), self.asks.asked), ([], []))

    def test_an_answer_that_stands_open_gives_way_to_it(self):
        """A question of the bot goes before the chat, and the first thing that is typed into the
        chat would go to another one."""
        self.write(OWNER, "/menu")
        self.press(OWNER, "Ask")
        self.assertIn("What do you want to know?", self.last(OWNER).text)
        self.open_from_the_message()
        self.write(OWNER, "What did we promise?")
        self.assertEqual(self.other.heard, [])
        self.assertIn("What did we promise?", self.asks.asked[0].text)

    def open_from_the_message(self):
        """By the button of the message that a meeting began, which opens no menu before."""
        self.press_data(OWNER, f"meeting:open:{SINCE}")

    def test_the_message_that_a_meeting_began_leads_to_it(self):
        self.store.outbox.turn(self.job, "meetings", True)
        self.begins(SINCE + 5)
        self.assertEqual(self.last(OWNER).rows, [["Meeting chat", "Transcript"], ["Menu"]])
        self.press(OWNER, "Meeting chat")
        self.assertEqual(self.rows(), [(OWNER, self.studio.id, SINCE + 5)])

    def test_the_call_is_heard_while_a_chat_is_open(self):
        self.assertIsNone(self.calls.wants(self.job))
        self.open()
        self.assertEqual(self.calls.wants(self.job), ["Maria"])
        self.write(OWNER, "End")
        self.assertIsNone(self.calls.wants(self.job))

    def test_no_key_for_a_picture_that_the_agent_does_not_get(self):
        self.store.job_settings.change(self.job, {"agent_pictures": False}, "command")
        self.open()
        self.assertEqual(self.last(OWNER).keys, [["Suggest reply"], ["Transcript", "End"]])

    def test_of_a_call_at_another_computer_nothing_is_suggested(self):
        """Its words come minutes later, and a reply to these would be one to something else."""
        self.ends()
        laptop = self.pairs("laptop")
        self.store.report(laptop.id, {"call": {"since": SINCE + 3, "ended": None}})
        self.open()
        shown = self.last(OWNER)
        self.assertEqual(shown.keys, [["Transcript", "End"]])
        self.assertIn("Meeting chat on laptop", shown.text)
        self.assertIn(live_bot.ELSEWHERE, shown.text)
        self.recorded(laptop, SINCE, (10, "them", "It is about the budget."))
        self.meets(laptop, (SINCE, SINCE + 600, True))
        self.write(OWNER, "What is the budget?")
        self.assertEqual(self.lines(), ["14:53 them: It is about the budget."])
        self.write(OWNER, "Suggest reply")
        self.assertEqual(len(self.asks.asked), 1)
        self.assertEqual(self.listener.waited, [])

    def test_the_menu_can_be_opened_in_between(self):
        self.open()
        self.write(OWNER, "/menu")
        self.assertIn("Meeting chat", sum(self.last(OWNER).rows, []))
        self.write(OWNER, "What did we promise?")
        self.assertEqual(len(self.asks.asked), 1)


class Suggested(Meets):
    def setUp(self):
        super().setUp()
        self.open()
        self.say((10, "them", "The last point is the budget."), (14, "me", "Yes."))

    def test_the_agent_gets_what_was_said_and_the_phone_what_can_be(self):
        self.listener.behind = [{"start": SINCE + 20.0, "end": SINCE + 23.0, "side": "them",
                                 "text": "Can it go out by Friday?"}]
        self.write(OWNER, "Suggest reply")
        [asked] = self.asks.asked
        self.assertEqual(asked[:2] + asked[3:],
                         (self.job, f"meeting:{self.studio.id}:{SINCE}", None, meeting.SECONDS,
                          True, True))
        self.assertEqual(self.lines(), ["14:53 them: The last point is the budget.",
                                        "14:53 me: Yes.", "14:53 them: Can it go out by Friday?"])
        self.assertIn("Maria is to say something now.", asked.text)
        self.assertIn("Guess nothing.", asked.text)
        shown = self.last(OWNER)
        self.assertEqual(shown.text, "Asked\nCan it go out by Friday?\n\nSay\nLet me look that up "
                                     "and come back to you today.\n\nFor you\nThe records have no "
                                     "date for it.")
        self.assertEqual(shown.marks, [("bold", "Asked"), ("bold", "Say"), ("bold", "For you")])
        self.assertEqual(shown.buttons["Copy"]["copy_text"],
                         {"text": "Let me look that up and come back to you today."})
        self.assertNotIn(meeting.WRITES, self.texts(OWNER), "the answer took its place")

    def test_the_form_of_the_question_is_that_of_asking(self):
        """The two are held against each other by the names and the defaults."""
        [mine, its] = [[(one.name, one.default) for one in
                        inspect.signature(each.ask).parameters.values()]
                       for each in (Asks, asking.Asking)]
        self.assertEqual(mine, its)

    def test_the_next_one_has_what_was_said_since(self):
        self.write(OWNER, "Suggest reply")
        self.say((60, "them", "And who does it?"))
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.lines(), ["14:54 them: And who does it?"])
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.lines(), [])
        self.assertIn("Nothing new was heard", self.asks.asked[-1].text)

    def test_a_sentence_that_was_heard_later_is_not_lost(self):
        """A computer that is behind hears the newest first."""
        self.say((100, "them", "And who does it?"))
        self.write(OWNER, "Suggest reply")
        self.say((20, "me", "One moment."))
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.lines(), ["14:53 me: One moment."])

    def test_after_a_failure_it_has_everything_again(self):
        """What it had is in the chat of before, and the next question can begin another one."""
        self.write(OWNER, "Suggest reply")
        self.say((60, "them", "And who does it?"))
        self.asks.answers = [asking.Answer(asking.FAILED, "", "Your agent was ended.")]
        self.write(OWNER, "Suggest reply")
        self.assertEqual((self.last(OWNER).text, len(self.lines())),
                         ("Nothing was guessed. Your agent was ended.", 1))
        self.write(OWNER, "Suggest reply")
        self.assertEqual(len(self.lines()), 3)

    def test_the_newest_150_lines_are_enough(self):
        self.say(*((20 + at, "them", f"number {at}") for at in range(200)))
        self.write(OWNER, "Suggest reply")
        self.assertEqual((len(self.lines()), self.lines()[0][6:], self.lines()[-1][6:]),
                         (150, "them: number 50", "them: number 199"))

    def test_and_no_more_letters_than_a_question_can_have(self):
        self.say(*((20 + at, "them", f"{at} " + "x" * 5000) for at in range(30)))
        self.write(OWNER, "Suggest reply")
        self.assertLess(len(self.asks.asked[0].text), meeting.LETTERS + 5000)
        self.assertIn("29 xxx", self.lines()[-1])

    def test_before_anybody_spoke_nothing_is_asked(self):
        self.listener.said.clear()
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.last(OWNER).text,
                         "Nobody has said anything yet. So nothing was asked.")
        self.listener.sentence = "The recognizer is being loaded."
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.last(OWNER).text,
                         "The recognizer is being loaded. So nothing was asked.")
        self.listener.sentence, self.listener.is_slow = "", True
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.last(OWNER).text,
                         "The server's computer is too slow to hear this call as it goes on. So "
                         "nothing was asked.")
        self.assertEqual(self.asks.asked, [])

    def test_while_nobody_hears_the_call_there_is_no_reply_to_what_was_said_before(self):
        self.listener.sentence = "The battery is low."
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.last(OWNER).text, "The battery is low. So nothing was asked.")
        self.assertEqual(self.asks.asked, [])
        self.write(OWNER, "What did we promise?")
        self.assertEqual(len(self.lines()), 2, "a question is answered from the records as well")

    def test_one_question_of_a_meeting_after_the_other(self):
        self.open(ADMIN)
        meanwhile = []

        def another():
            self.asks.meanwhile = lambda: None
            self.bots.features["meeting"]._answer(
                self.bots.desk(self.job, "meeting"),
                self.store.people.person(self.job, ADMIN), self.listener.call, "Suggest reply")
            meanwhile.append(self.last(ADMIN).text)
        self.asks.meanwhile = another
        self.write(OWNER, "Suggest reply")
        self.assertEqual((meanwhile, len(self.asks.asked)), ([meeting.STILL], 1))
        self.write(ADMIN, "Suggest reply")
        self.assertEqual(len(self.asks.asked), 2, "and then it is free again")

    def test_under_a_name_it_opens_the_chat_and_asks(self):
        self.write(OWNER, "End")
        self.store.outbox.turn(self.job, "name", True)
        self.says("What do you think, Maria?", 30)
        self.assertEqual(self.last(OWNER).rows, [["Suggest reply"], ["Not meant"]])
        self.press(OWNER, "Suggest reply")
        opened, answer = self.chat(OWNER)[-2:]
        self.assertEqual(opened.keys, KEYS)
        self.assertIn("Say\nLet me look that up", answer.text)
        self.assertIn("them: What do you think, Maria?", self.asks.asked[0].text)
        before = len(self.chat(OWNER))
        self.press(OWNER, "Suggest reply")
        self.assertEqual(len(self.chat(OWNER)), before + 1, "it was open, and only asks")


class WithAPicture(Meets):
    def setUp(self):
        super().setUp()
        self.open()
        self.say((10, "them", "Look at the third row."))

    def test_the_agent_sees_the_screen_as_it_is(self):
        self.now = self.seen.at + 13.25
        self.write(OWNER, "Suggest reply, with my screen")
        [asked] = self.asks.asked
        self.assertEqual(asked.picture, b"\xff\xd8\xffa picture")
        self.assertIn("The picture is Maria's screen at 14:54:01, 13 seconds before this question. "
                      "What changes by itself, such as a count, can be another by now.", asked.text)
        self.assertIn(" Where it is plain gray, something was on the screen that JobOS is not to "
                      "record.\n", asked.text)

    def test_one_of_just_now_is_a_second_old(self):
        self.now = self.seen.at + 0.25
        self.write(OWNER, "Suggest reply, with my screen")
        self.assertIn(" at 14:54:01, 1 second before this question. ", self.asks.asked[0].text)

    def test_without_a_picture_nothing_is_asked(self):
        self.seen = live.NoLook("There is no picture of the last seconds.")
        self.write(OWNER, "Suggest reply, with my screen")
        self.assertEqual(self.last(OWNER).text,
                         "There is no picture of the last seconds. So nothing was asked.")
        self.assertEqual(self.asks.asked, [])

    def test_also_before_anybody_spoke(self):
        self.listener.said.clear()
        self.write(OWNER, "Suggest reply, with my screen")
        self.assertEqual(len(self.asks.asked), 1)

    def test_one_that_somebody_sends_goes_with_its_words(self):
        self.write(OWNER, "What does the red one mean?", b"\x89PNG\r\n\x1a\nsent")
        self.write(OWNER, "", b"\x89PNG\r\n\x1a\nsent")
        first, second = self.asks.asked
        self.assertEqual(first.picture, b"\x89PNG\r\n\x1a\nsent")
        self.assertIn("Maria asks about the picture: What does the red one mean?", first.text)
        self.assertIn("Maria asks about the picture: What is this?", second.text)

    def test_a_picture_called_as_a_key_is_a_question(self):
        """Its caption is what was typed, and the picture is what it is about."""
        for caption in ("End", "Suggest reply", "! wrong"):
            self.write(OWNER, caption, b"\x89PNG\r\n\x1a\nsent")
        self.assertEqual(len(self.asks.asked), 3)
        self.assertEqual(len(self.rows()), 1)


class Written(Meets):
    def setUp(self):
        super().setUp()
        self.open()
        self.open(READER)
        self.say((10, "them", "The last point is the budget."))

    def test_a_question_goes_to_the_agent_with_who_asks(self):
        self.write(OWNER, "What did we promise?")
        self.write(READER, "Who is Ben?")
        own, others = self.asks.asked
        self.assertIn("\n\nMaria asks: What did we promise?", own.text)
        self.assertIn("\n\nAda, who reads along, asks: Who is Ben?", others.text)
        self.assertEqual(own.chat, others.chat)
        self.assertTrue(own.reads and others.reads, "both read what comes of it")

    def test_a_correction_counts_for_everybody_from_then_on(self):
        self.write(OWNER, "!The date is the 14th.")
        self.assertEqual(self.last(OWNER).text, meeting.NOTED)
        self.assertEqual(self.asks.asked, [])
        self.write(READER, "When is it?")
        self.write(OWNER, "Suggest reply")
        for asked in self.asks.asked:
            self.assertIn("What is right, whatever the records or the call have:\n"
                          "- The date is the 14th.\n", asked.text)

    def test_who_reads_along_corrects_nothing(self):
        self.write(READER, "!The date is the 15th.")
        self.assertEqual(self.last(READER).text, meeting.NOT_YOURS)
        self.write(READER, "When is it?")
        self.assertNotIn("15th", self.asks.asked[0].text)

    def test_an_empty_correction_says_how_it_goes(self):
        self.write(OWNER, "!")
        self.assertIn("such as: !The date is the 14th.", self.last(OWNER).text)

    def test_the_corrections_of_a_long_meeting_have_an_end(self):
        for number in range(meeting.CORRECTIONS + 5):
            self.write(OWNER, f"!number {number} " + "x" * 600)
        self.write(OWNER, "When is it?")
        [text] = [asked.text for asked in self.asks.asked]
        self.assertNotIn("- number 4 ", text)
        self.assertIn("- number 5 ", text)
        self.assertNotIn("x" * 500, text)

    def test_its_keys_are_for_it_also_while_another_part_waits_for_words(self):
        """Somebody presses Answer under a message that comes in the middle of the call, and then a
        key of the chat."""
        self.write(OWNER, "/menu")
        self.press(OWNER, "Ask")
        self.write(OWNER, "Suggest reply")
        self.assertEqual((self.other.heard, len(self.asks.asked)), ([], 1))
        self.write(OWNER, "What did we promise?")
        self.assertEqual((self.other.heard, len(self.asks.asked)), ([], 2), "and what follows")

    def test_other_words_are_for_the_part_that_has_just_asked_for_them(self):
        for words in ("What is open?", "Brief"):        # which is no key here
            self.write(OWNER, "/menu")
            self.press(OWNER, "Ask")
            self.write(OWNER, words)
        self.assertEqual((self.other.heard, self.asks.asked), (["What is open?", "Brief"], []))

    def test_the_transcript_leaves_the_keys_where_they_are(self):
        self.write(OWNER, "Transcript")
        shown = self.last(OWNER)
        self.assertIn("Them: The last point is the budget.", shown.text)
        self.assertEqual((shown.rows, shown.keys), ([], None))

    def test_no_word_of_it_is_in_a_record_or_in_a_log(self):
        self.asks.answers = [asking.Answer(asking.ANSWERED, "Say: Quokka.", "")]
        self.say((20, "them", "Quokka said hello."))
        with self.assertLogs("jobos", logging.DEBUG) as logged:
            logging.getLogger("jobos").debug("the test")
            self.write(OWNER, "!Quokka is right.")
            self.write(OWNER, "What is a Quokka?")
        self.assertIn("Quokka", self.last(OWNER).text)
        self.assertNotIn("Quokka", "".join(logged.output))
        self.assertNotIn("Quokka", "\n".join(self.store._connection.iterdump()))

    def test_that_the_agent_was_given_it_is_noted(self):
        with mock.patch.object(self.store.reads, "leave") as left:
            self.write(OWNER, "Suggest reply, with my screen")
        self.assertEqual([one.args for one in left.call_args_list], [
            (self.job, "Hermes", "said", SINCE, None, self.studio.id),
            (self.job, "Hermes", "picture", SINCE + 41.0, SINCE + 41.0, self.studio.id)])


class WithABrief(Meets):
    def brief(self):
        return ((lambda job, moment: self.prepared),)

    def test_the_first_question_has_it_and_a_key_shows_it(self):
        self.prepared = "Say that the pilot goes on."
        self.open()
        self.assertEqual(self.last(OWNER).keys[-1], ["Brief", "Transcript", "End"])
        self.write(OWNER, "Brief")
        self.assertEqual(self.last(OWNER).text, self.prepared)
        self.say((10, "them", "What about the pilot?"))
        self.write(OWNER, "Suggest reply")
        self.write(OWNER, "And then?")
        first, second = (asked.text for asked in self.asks.asked)
        self.assertIn("What was prepared for this meeting:\nSay that the pilot goes on.", first)
        self.assertNotIn("pilot goes on", second)

    def test_the_key_is_one_of_the_chat_whatever_else_waits_for_words(self):
        self.prepared = "Say that the pilot goes on."
        self.open()
        self.write(OWNER, "/menu")
        self.press(OWNER, "Ask")
        self.write(OWNER, "Brief")
        self.assertEqual((self.other.heard, self.last(OWNER).text), ([], self.prepared))

    def test_its_headings_are_bold(self):
        self.prepared = "# Stand-up\nNobody has checked it.\n\n## Say\n- The count is over."
        self.open()
        self.write(OWNER, "Brief")
        shown = self.last(OWNER)
        self.assertEqual(shown.text,
                         "Stand-up\nNobody has checked it.\n\nSay\n- The count is over.")
        self.assertEqual(shown.marks, [("bold", "Stand-up"), ("bold", "Say")])

    def test_there_is_none(self):
        self.open()
        self.write(OWNER, "Brief")
        self.assertEqual(self.last(OWNER).text, "Nothing was prepared for this meeting.")


class Closed(Meets):
    def setUp(self):
        super().setUp()
        self.open()
        self.say((10, "them", "The last point is the budget."))

    def looks(self, seconds=15.0):
        self.now += seconds
        self.bots.have_looked()
        self.work()

    def is_closed(self, why):
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).keys), (why, []))
        self.assertEqual(self.rows(), [])
        self.write(OWNER, "Hello?")
        self.assertIn("JobOS, Acme Ltd", self.last(OWNER).text, "the menu again")
        self.assertEqual(self.asks.asked, [])

    def test_by_end(self):
        self.write(OWNER, "End")
        self.is_closed(meeting.CLOSED)
        one = [f"meeting:{self.studio.id}:{SINCE}"]
        self.assertEqual((self.asks.interrupted, self.asks.left), (one, one))

    def test_a_question_that_was_pressed_right_before_the_end_goes_to_no_agent(self):
        """The last words of the call are fetched first, and nothing can be interrupted yet."""
        fetched = []

        def fetches():
            fetched.append(1)
            self.write(OWNER, "End")

        with mock.patch.object(self.listener, "catch_up", fetches), \
                mock.patch.object(self.store.reads, "leave") as left:
            self.write(OWNER, "Suggest reply")
        self.assertEqual((fetched, self.asks.asked, self.rows()), ([1], [], []))
        self.assertEqual(self.last(OWNER).text, meeting.CLOSED)
        left.assert_not_called()        # the person's list of what was read has no line of it

    def test_a_question_goes_on_while_somebody_else_is_there(self):
        self.open(ADMIN)
        self.write(ADMIN, "End")
        self.assertEqual((self.asks.interrupted, self.asks.left, len(self.rows())), ([], [], 1))

    def test_ten_minutes_after_the_call(self):
        self.now += 100
        self.ends()
        self.looks()
        self.write(OWNER, "What did we promise?")
        self.assertEqual(len(self.asks.asked), 1, "there is something to ask at the end")
        self.write(OWNER, "Suggest reply")
        self.assertEqual((self.last(OWNER).text, len(self.asks.asked)), ("This call is over.", 1))
        self.asks.asked.clear()
        self.looks(meeting.STAYS)
        self.is_closed(meeting.OVER)

    def test_when_the_next_call_begins(self):
        self.now += 100
        self.ends()
        self.begins(SINCE + 160)
        self.looks()
        self.is_closed(meeting.OVER)

    def test_what_is_written_then_goes_to_no_agent(self):
        """Nobody has looked yet, and the words would go into the chat of the last meeting."""
        self.begins(SINCE + 160)
        self.write(OWNER, "What did we promise?")
        self.is_closed(meeting.OVER)

    def test_where_nobody_wrote_for_hours(self):
        self.looks(meeting.UNUSED - 100)
        self.write(OWNER, "!The date is the 14th.")
        self.looks(200)
        self.assertEqual(len(self.rows()), 1)
        self.looks(meeting.UNUSED)
        self.is_closed(meeting.FORGOTTEN)

    def test_a_server_that_is_started_anew_goes_on_with_it(self):
        self.anew()
        self.listener.call = Call(self.job, self.studio.id, SINCE)
        self.say((40, "them", "And who does it?"))
        self.write(OWNER, "Suggest reply")
        self.assertEqual(self.lines(), ["14:54 them: And who does it?"])
        self.asks.asked.clear()
        self.now += 100
        self.store.report(self.studio.id, {"call": {"since": SINCE, "ended": int(self.now)}})
        self.anew()
        self.looks(meeting.STAYS)
        self.is_closed(meeting.OVER)

    def test_ten_minutes_after_the_last_word_where_nobody_knows_of_the_call(self):
        """The server and the recorder were started anew after it, and neither can tell its end."""
        self.anew()
        self.looks(meeting.STAYS - 100)
        self.write(OWNER, "!The date is the 14th.")
        self.looks(200)
        self.assertEqual(len(self.rows()), 1)
        self.looks(meeting.STAYS)
        self.is_closed(meeting.UNKNOWN)

    def test_whoever_was_taken_out_has_none(self):
        self.open(READER)
        self.store.people.give(self.job, "owner", READER, None)
        before = self.texts(READER)
        self.looks()
        self.assertEqual([row[0] for row in self.rows()], [OWNER])
        self.assertEqual(self.texts(READER), before)

    def test_the_corrections_go_with_it(self):
        self.write(OWNER, "!The date is the 14th.")
        self.write(OWNER, "End")
        self.open()
        self.write(OWNER, "When is it?")
        self.assertNotIn("14th", self.asks.asked[0].text)


class TheParts(unittest.TestCase):
    def test_whatever_way_a_model_writes_their_names(self):
        for text in ("Asked: a?\nSay: b.\nFor you: c.",
                     "**Asked:** a?\n\n**Say:** b.\n\n**For you:** c.",
                     "**Asked**: a?\n**say** : b.\n## For You: c.",
                     "- ASKED: a?\n- SAY: b.\n- FOR YOU: c."):
            self.assertEqual(meeting.parts_of(text), {"asked": "a?", "say": "b.", "for you": "c."},
                             text)

    def test_what_names_no_part_is_for_the_person_alone(self):
        self.assertEqual(meeting.parts_of("The date is not known.")["for you"],
                         "The date is not known.")
        self.assertEqual(
            meeting.parts_of("Here it is.\nSay: Yes.\nFor you: Be careful.\nReally."),
            {"asked": "", "say": "Yes.", "for you": "Here it is.\nBe careful.\nReally."})
        self.assertEqual(meeting.parts_of("They say: no.")["say"], "")

    def test_only_what_can_be_said_is_copied(self):
        self.assertEqual(meeting.answered("Be careful."),
                         Screen((Bold("For you"), "\nBe careful.")))
        self.assertEqual(meeting.answered("Say: " + "x" * 257).rows, ())
        self.assertEqual(meeting.answered("Say: Yes.").rows[0][0].copy, "Yes.")
        self.assertEqual(meeting.answered("  ").parts, ("The answer was empty.",))


if __name__ == "__main__":
    unittest.main()
