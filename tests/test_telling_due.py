"""Which message about the replies goes out now (`telling.due`): one for what came together, none
for what needs nothing of the person, and none twice."""

import json
import unittest
from unittest import mock

from jobos.server import drafts, telling
from tests.telling_case import (COUNT, MEETING, OTHER_CHAT, REPLY, SCREEN, LooksCase, at, thing)
from tests.test_rests_secrets import PASSWORD, VALUE
from tests.test_telling_text import LAST, ONE, WORK

BEN = {"text": "When are the shelves free?", "author": "Ben Sample", "chat": OTHER_CHAT}


class DueCase(LooksCase):
    def head(self, tell):
        return tell["text"].splitlines()[0]


class OneMessage(DueCase):
    def test_a_reply_alone_is_told_at_once_and_once(self):
        look = self.looked(12, "09:12")
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"]), ([look], [REPLY]))
        self.assertEqual(self.head(tell), "acme, task 12. Ada Example asks, 09:12:")
        self.assertIsNone(self.told())

    def test_what_is_ready_within_three_minutes_goes_in_one_message(self):
        first = self.looked(12, "09:12", what="whether the count includes the returns")
        second = self.look(self.asked(14, "09:14", **BEN))
        self.assertIsNone(self.told())
        self.now("09:17")
        self.settled(14, text="On Thursday.", look=second)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"]), ([first, second], [REPLY, "On Thursday."]))
        self.assertEqual([line for line in tell["text"].splitlines() if "asks" in line],
                         ["acme, task 12. Ada Example asks, 09:12:",
                          "acme, task 14. Ben Sample asks, 09:14:"])
        self.assertIsNone(self.told())

    def test_more_than_three_go_as_a_list(self):
        """It has no reply in it that a messenger could set off."""
        looks = [self.looked(number, "09:12", asked={"chat": f"19:{number}@x"}, what="when")
                 for number in (12, 13, 14, 15)]
        self.assertEqual(self.told(), {"looks": looks, "exact": [], "text": "\n".join((
            "acme: 4 tasks are yours.",
            *(f"{number}  Ada Example: when. A reply is ready." for number in (12, 13, 14, 15)),
            "Read them on the page of JobOS under Tasks, or answer here with a number."))})

    def test_one_of_a_few_can_be_a_reply_again(self):
        self.looked(12, "09:12")
        self.told()
        drafts.ask(self.store, "acme", 12, "shorter", self.clock.now, "page")
        [again] = self.store._one("SELECT MAX(id) FROM looks")
        self.settled(12, look=self.begun(again), text="No.")
        self.looked(14, "09:14", asked=BEN)
        self.assertEqual([line for line in self.told()["text"].splitlines() if "task" in line],
                         ["acme, task 12 again, after your 'shorter'.",
                          "acme, task 14. Ben Sample asks, 09:14:"])

    def test_a_message_waits_three_minutes_at_the_most(self):
        """They count from the end of the first look that it tells of."""
        first = self.looked(12, "09:12")
        slow = self.look(self.asked(14, "09:14", **BEN))
        self.now("09:16")
        second = self.looked(15, "09:15")
        self.clock.now = at("09:18") - 1
        self.assertIsNone(self.told())
        self.now("09:18")
        self.assertEqual(self.told()["looks"], [first, second])
        self.settled(14, text="On Thursday.", look=slow)
        self.assertEqual(self.told()["looks"], [slow])

    def test_a_reply_that_the_person_asked_for_in_a_chat_waits_for_no_look(self):
        """They are there, and were told that it comes within a minute. What the agent found by
        itself goes on waiting."""
        first = self.looked(12, "09:12")
        slow = self.look(self.asked(14, "09:14", **BEN))
        self.assertIsNone(self.told())
        chat = self.looked(15, "09:15", why="chat")
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"], self.head(tell)),
                         ([chat], [REPLY], "acme, task 15. Ada Example asks, 09:15:"))
        self.assertIsNone(self.told())
        self.settled(14, text="On Thursday.", look=slow)
        self.assertEqual(self.told()["looks"], [first, slow])

    def test_a_reply_from_a_chat_goes_whole_and_before_those_that_are_ready_as_well(self):
        """In one list with them it would have no words, and the person waits for these."""
        first, second = self.looked(12, "09:12"), self.looked(14, "09:14", asked=BEN)
        chat = self.looked(15, "09:15", why="chat", asked={"chat": "19:15@x"})
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"], self.head(tell)),
                         ([chat], [REPLY], "acme, task 15. Ada Example asks, 09:15:"))
        self.assertEqual(self.told()["looks"], [first, second])

    def test_a_look_without_a_message_does_not_end_the_waiting(self):
        self.now("09:10")
        self.looked(11, "09:09", outcome="nothing")
        self.now("09:15")
        look = self.looked(12, "09:12")
        self.look(self.asked(14, "09:14", **BEN))
        self.assertIsNone(self.told())
        self.now("09:18")
        self.assertEqual(self.told()["looks"], [look])

    def test_a_look_of_another_job_is_neither_told_nor_waited_for(self):
        self.asked(5, "09:12", job="globex")
        theirs = self.look(5, job="globex")
        look = self.looked(12, "09:12")
        self.assertEqual(self.told()["looks"], [look])
        self.settled(5, text=REPLY, job="globex", look=theirs)
        self.assertIsNone(self.told())

    def test_the_tasks_of_a_list_stand_in_the_order_of_their_numbers(self):
        for number in (12, 14):
            self.asked(number, "09:12", chat=f"19:{number}@x")
        for number in (14, 12):
            self.settled(number, text=REPLY, look=self.look(number))
        self.assertEqual([line[:13] for line in self.told()["text"].splitlines()
                          if "task" in line], ["acme, task 12", "acme, task 14"])


class NotTwice(DueCase):
    def test_a_message_that_nobody_reported_is_not_given_out_again(self):
        self.looked(12, "09:12")
        self.told()
        for seconds in (1, 60, 300, 3600):
            self.clock.now += seconds
            self.assertIsNone(self.told())

    def test_one_that_could_not_be_sent_comes_again_after_one_and_after_five_minutes(self):
        self.looked(12, "09:12")
        tell = self.told()
        for seconds in (60, 300):
            self.reported(tell, "2")
            self.clock.now += seconds - 1
            self.assertIsNone(self.told())
            self.clock.now += 1
            self.assertEqual(self.told(), tell)
        self.reported(tell, "2")
        self.clock.now += 24 * 3600
        self.assertIsNone(self.told())

    def test_one_that_was_sent_is_over(self):
        self.looked(12, "09:12")
        self.reported(self.told())
        self.clock.now += 3600
        self.assertIsNone(self.told())

    def test_what_comes_again_goes_with_what_is_ready_by_then(self):
        first = self.looked(12, "09:12")
        self.reported(self.told(), "2")
        self.clock.now += 30
        second = self.looked(14, "09:14", asked=BEN)
        self.assertEqual(self.told()["looks"], [second])
        self.clock.now += 30
        third = self.looked(15, "09:15")
        self.assertEqual(self.told()["looks"], [first, third])

    def test_the_last_look_at_a_task_tells_of_it_and_no_other(self):
        first = self.looked(12, "09:12")
        self.reported(self.told(), "2")
        drafts.ask(self.store, "acme", 12, "shorter", self.clock.now, "page")
        second = self.begun(self.newest())
        self.settled(12, text="No, they are apart.", look=second)
        self.now("09:20")
        tell = self.told()
        self.assertEqual((tell["looks"], self.head(tell)),
                         ([second], "acme, task 12 again, after your 'shorter'."))
        self.now("09:40")
        self.assertIsNone(self.told())
        self.assertLess(first, second)

    def test_a_task_that_became_a_part_of_another_one_is_told_with_that(self):
        """The person says so in a chat with the agent. A look joins what one colleague asked."""
        self.looked(12, "09:12")
        self.reported(self.told(), "2")
        self.now("09:20")
        look = self.looked(14, "09:14", why="chat", same_as=12, asked=BEN)
        tell = self.told()
        self.assertEqual((tell["looks"], self.head(tell)),
                         ([look], "acme, tasks 14 and 12. Ben Sample asks, 09:14:"))

    def test_what_was_ready_three_days_ago_is_told_no_more(self):
        """An agent that asks for nothing over a weekend is given on Monday what was ready on
        Friday."""
        look = self.looked(12, "09:12")
        self.now("09:15", 3)
        self.assertIsNone(self.told())
        self.clock.now -= 1
        self.assertEqual(self.told()["looks"], [look])


class BeforeTheEndOfItsLook(DueCase):
    """A look has several tasks where several messages of one chat ask something. One of them can
    keep the agent for twenty minutes, and nobody waits so long for the reply to another."""

    def of_two(self):
        """A look at two messages that has stored a reply to the first one."""
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        self.settled(12, text=REPLY, look=look)
        return look

    def test_a_reply_is_told_at_once_and_the_end_brings_what_is_left(self):
        look = self.of_two()
        tell = self.told()
        self.assertEqual((tell["exact"], self.head(tell)),
                         ([REPLY], "acme, task 12. Ada Example asks, 09:12:"))
        self.assertNotIn("south", tell["text"])
        self.assertIsNone(self.told())
        self.now("09:30")
        self.assertIsNone(self.told())
        self.settled(13, text="Not yet.", look=look)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"], self.head(tell)),
                         ([look], ["Not yet."], "acme, task 13. Ada Example asks, 09:13:"))
        self.assertIsNone(self.told())

    def test_each_of_three_is_told_when_it_is_ready(self):
        look = self.look(*(self.asked(number, f"09:{number}") for number in (11, 12, 13)))
        for number in (12, 11, 13):
            self.settled(number, text=REPLY, look=look)
            self.assertEqual(self.head(self.told()),
                             f"acme, task {number}. Ada Example asks, 09:{number}:")

    def test_what_is_no_reply_waits_for_the_end(self):
        for number, more in enumerate(({"outcome": "missing", "text": "the number"},
                                       {"outcome": "to_do", "to_do": "count"}), 1):
            with self.subTest(**more):
                here = {"chat": f"19:{number}@x"}
                look = self.look(self.asked(2 * number, "09:12", **here),
                                 self.asked(2 * number + 1, "09:13", **here))
                self.settled(2 * number, look=look, **more)
                self.assertIsNone(self.told())
                self.settled(2 * number + 1, look=look, outcome="nothing")
                self.assertEqual((tell := self.told())["looks"], [look])
                self.assertTrue(self.head(tell).startswith(f"acme, task {2 * number}."))

    def test_where_the_rest_needs_no_reply_the_end_brings_no_message(self):
        look = self.of_two()
        self.told()
        self.settled(13, outcome="nothing", look=look)
        self.assertIsNone(self.told())

    def test_it_waits_for_no_other_look_and_takes_along_what_is_ready(self):
        first = self.looked(10, "09:10", asked=BEN)
        self.look(self.asked(11, "09:11", chat="19:11@x"))
        self.assertIsNone(self.told())
        look = self.of_two()
        tell = self.told()
        self.assertEqual([line for line in tell["text"].splitlines() if "asks" in line],
                         ["acme, task 10. Ben Sample asks, 09:10:",
                          "acme, task 12. Ada Example asks, 09:12:"])
        self.assertEqual((tell["looks"][0], look in tell["looks"]), (first, False))
        self.now("09:16")
        self.looked(15, "09:15", asked={"chat": "19:15@x"})
        self.assertIsNone(self.told(), "a look that has ended waits for the others as before")

    def test_one_that_could_not_be_sent_comes_again_by_itself(self):
        """The message of the end has a time of its own."""
        look = self.of_two()
        early = self.told()
        self.reported(early, "2")
        self.clock.now += 30
        self.settled(13, text="Not yet.", look=look)
        self.assertEqual((self.told()["looks"], self.told()), ([look], None))
        self.clock.now += 30
        self.assertEqual(self.told(), early)

    def test_a_reply_that_the_person_sent_back_is_told_anew(self):
        look = self.of_two()
        self.reported(self.told(), "2")
        drafts.ask(self.store, "acme", 12, "shorter", self.clock.now, "page")
        again = self.newest()
        self.settled(13, text="Not yet.", look=look)
        self.settled(12, look=self.begun(again), text="No.")
        self.now("09:40")
        tell = self.told()
        self.assertEqual((sorted(tell["looks"]), tell["exact"], self.head(tell)),
                         (sorted((look, again)), ["No.", "Not yet."],
                          "acme, task 12 again, after your 'shorter'."))
        self.assertIsNone(self.told())


class NothingToTell(DueCase):
    def test_no_reply_needed_is_no_message(self):
        self.looked(12, "09:12", outcome="nothing", text="It thanks for a reply")
        self.assertIsNone(self.told())

    def test_what_the_person_settled_before_the_message_is_in_none(self):
        """Also where there was something to do beside the reply."""
        for number, (settle, more) in enumerate((
                (lambda number: self.tasks.close("acme", number, "dismissed"), {}),
                (lambda number: self.tasks.close("acme", number, "done"), {"to_do": "count"}),
                (lambda number: self.tasks.mine("acme", number), {}),
                (lambda number: self.settle(number, outcome="taken"), {"to_do": "count"}),
                (lambda number: self.settle(number, outcome="waiting", waits_for="Ben Sample"),
                 {"to_do": "count"}),
                (lambda number: self.sends("They are not in it.", f"19:{number}@x"), {})), 1):
            with self.subTest(number=number):
                self.looked(number, "09:12", asked={"chat": f"19:{number}@x"}, **more)
                settle(number)
                self.assertIsNone(self.told())

    def test_of_two_the_one_that_is_left_is_told_whole(self):
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        for number in (12, 13):
            self.settled(number, text=REPLY, look=look)
        self.tasks.close("acme", 12, "dismissed")
        self.assertEqual(self.head(self.told()), "acme, task 13. Ada Example asks, 09:13:")

    def test_a_reply_that_the_agent_gave_them_in_a_chat_is_not_told_again(self):
        """They began the work on it before the message went. The other one is told, and so is what
        is written for the same task later."""
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        for number in (12, 13):
            self.settled(number, text=REPLY, look=look, to_do="count")
        self.assertEqual(self.settle(12, outcome="taken")["to_send"][0]["text"], REPLY)
        self.assertEqual(self.head(self.told()), "acme, task 13. Ada Example asks, 09:13:")
        self.settled(12, text="Monday, then.")
        self.assertIn("Monday, then.", self.told()["text"])

    def test_one_reply_to_two_messages_is_one_message(self):
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        self.settled(12, 13, text=REPLY, look=look)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["exact"], self.head(tell)),
                         ([look], [REPLY], "acme, tasks 12 and 13. Ada Example asks, 09:12:"))

    def test_a_look_that_the_person_overtook_is_told_nowhere(self):
        self.settled(self.asked(12, "09:12"), outcome="missing", text="the number")
        look = self.look(12, why="asked")
        self.tasks.mine("acme", 12)
        self.assertEqual(self.store.looks.of("acme", look)["how"], "overtaken")
        self.assertIsNone(self.told())

    def test_of_a_look_that_was_given_up_the_replies_that_it_wrote_are_told(self):
        """And nothing that was there before: what was missing already, and a reply that the person
        sent back."""
        both = self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?")
        self.settled(13, outcome="missing", text="the number of the south ones")
        first = self.look(*both)
        self.settled(12, text=REPLY, look=first)
        self.given_up(first)
        self.assertEqual(self.tasks.task("acme", 13)["missing"], "the number of the south ones")
        tell = self.told()
        self.assertEqual((first in tell["looks"], self.head(tell)),
                         (False, "acme, task 12. Ada Example asks, 09:12:"))
        self.now("09:40")
        self.given_up(self.look(12, why="asked"))
        self.assertEqual(self.tasks.task("acme", 12)["state"], "ready")
        self.assertIsNone(self.told())


class TheLastOfTheDay(DueCase):
    def test_its_message_says_so(self):
        self.store.looks.used = self.store.looks.most = 20
        self.looked(12, "09:12")
        self.assertTrue(self.told()["text"].endswith(f"\n\n{LAST}"))
        for used in (19, 21):       # before it, and one more that the person asked for
            with self.subTest(used=used):
                self.store.looks.used = used
                self.looked(used, f"08:{used}", asked=BEN)
                self.assertNotIn("That was look", self.told()["text"])

    def test_where_it_needs_no_reply_the_message_of_the_one_before_says_so(self):
        """Else a silence in the afternoon would look like a quiet one. It is said once."""
        self.store.looks.used = self.store.looks.most = 20
        first = self.look(self.asked(12, "09:12"))
        last = self.looked(14, "09:14", asked=BEN, outcome="nothing")
        self.settled(12, text=REPLY, look=first)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["text"].endswith(LAST)), ([first, last], True))
        self.looked(15, "09:15", why="chat")
        self.assertNotIn(LAST, self.told()["text"])

    def test_a_reply_from_a_chat_that_goes_before_it_says_nothing_of_it(self):
        """Else the last look would count as told, and nobody would hear of its reply."""
        self.store.looks.used = self.store.looks.most = 20
        first = self.look(self.asked(12, "09:12"))
        last = self.looked(14, "09:14", asked=BEN)
        chat = self.looked(15, "09:15", why="chat", asked={"chat": "19:15@x"})
        tell = self.told()
        self.assertEqual((tell["looks"], LAST in tell["text"]), ([chat], False))
        self.settled(12, text=REPLY, look=first)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["text"].endswith(LAST)), ([first, last], True))

    def test_a_reply_that_was_written_in_a_chat_is_no_look_of_the_day(self):
        self.store.looks.used = self.store.looks.most = 0
        self.looked(12, "09:12", why="chat")
        self.assertNotIn("That was look", self.told()["text"])
        self.now("00:01", 1)        # one of yesterday, where none is made without being asked for
        self.looked(13, "09:13", why="asked")
        self.assertNotIn("That was look", self.told()["text"])

    def test_one_after_which_the_person_has_asked_for_one_more_is_not_the_last(self):
        self.store.looks.used = self.store.looks.most = 20
        self.looked(12, "09:12")
        drafts.ask(self.store, "acme", self.asked(14, "09:14", **BEN), None, self.clock.now, "page")
        self.now("09:18")
        self.assertNotIn(LAST, self.told()["text"])

    def test_a_reply_before_the_end_of_the_last_one_says_nothing_of_it(self):
        """The look goes on, and its last message is still to come."""
        self.store.looks.used = self.store.looks.most = 20
        look = self.look(self.asked(12, "09:12"), self.asked(13, "09:13", "And the south ones?"))
        self.settled(12, text=REPLY, look=look)
        self.assertNotIn(LAST, self.told()["text"])
        self.settled(13, text=REPLY, look=look)
        tell = self.told()
        self.assertEqual((tell["looks"], tell["text"].endswith(LAST)), ([look], True))

    def test_one_that_was_given_up_says_nothing_of_it(self):
        self.store.looks.used = self.store.looks.most = 20
        first = self.looked(12, "09:12")
        self.given_up(self.look(self.asked(14, "09:14", **BEN)))
        tell = self.told()
        self.assertEqual((tell["looks"], LAST in tell["text"]), ([first], False))


class Exact(DueCase):
    """Whoever sends a message sets each reply off by itself, for a messenger that takes a star or
    an underscore for a sign of its own. So each stands in the message once as whole lines."""

    def around(self, text, reply):
        """The lines before and behind each place at which a reply stands in a message."""
        lines, own = text.split("\n"), reply.split("\n")
        return [(lines[at - 1], lines[at + len(own)]) for at in range(1, len(lines))
                if lines[at:at + len(own)] == own]

    def test_a_reply_stands_between_two_empty_lines(self):
        """Also one whose words stand in the question, and one that has empty lines itself."""
        for number, reply in enumerate((REPLY, COUNT, "*Yes.*\n\n> So \"it\" is:\n\n1. _no_",
                                        "Your reply:\n\nYes."), 1):
            with self.subTest(reply=reply):
                self.looked(number, "09:12", text=reply, asked={"chat": f"19:{number}@x"})
                tell = self.told()
                self.assertEqual(tell["exact"], [reply])
                self.assertEqual(self.around(tell["text"], reply), [("", "")])

    def test_each_of_a_choice_stands_behind_its_label(self):
        replies = ("Thursday at 14:00 works for me.", "Next week is better.\n\nTuesday morning?")
        self.looked(12, "09:12", choices=[{"label": label, "text": text} for label, text
                                          in zip(("this week", "next week"), replies)])
        tell = self.told()
        self.assertEqual(tell["exact"], list(replies))
        self.assertEqual([self.around(tell["text"], reply) for reply in replies],
                         [[("If this week:", "")], [("If next week:", "")]])

    def test_one_whose_lines_stand_there_a_second_time_is_not_named(self):
        """Nobody could tell which of the two is the reply."""
        for number, reply in enumerate((f'"{COUNT}"', "It rests on nothing that is recorded."), 1):
            with self.subTest(reply=reply):
                self.looked(number, "09:12", text=reply, asked={"chat": f"19:{number}@x"})
                tell = self.told()
                self.assertEqual((tell["exact"], len(self.around(tell["text"], reply))), ([], 2))
        self.looked(12, "09:12", choices=[{"label": "a", "text": "Yes."},
                                          {"label": "b", "text": "No.\n\nYes."}])
        self.assertEqual(self.told()["exact"], ["No.\n\nYes."])

    def test_where_no_reply_is_ready_there_is_none(self):
        self.looked(12, "09:12", outcome="missing", text="the number")
        self.assertEqual(self.told()["exact"], [])


class WithoutWhatIsSecret(DueCase):
    """The agent was not given it, and a messenger is no better place for it."""

    def setUp(self):
        super().setUp()
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page", 0, VALUE)

    def says(self, *words):
        """The message has these words, and nothing that is secret."""
        tell = self.told()
        for word in words:
            self.assertIn(word, tell["text"])
        for secret in (VALUE, PASSWORD):
            self.assertNotIn(secret, json.dumps(tell))

    def test_in_what_a_colleague_asked(self):
        for number, asked in enumerate((f"Is {VALUE} still right?",
                                        f"The password: {PASSWORD}\nIs it still right?"), 1):
            with self.subTest(asked=asked):
                self.looked(number, "09:12", outcome="missing", text="whether it was changed",
                            asked={"text": asked, "chat": f"19:{number}@x"})
                self.says("still right?", "whether it was changed")

    def test_in_a_part_of_the_task_and_in_a_list(self):
        self.asked(11, "09:10", f"Is {VALUE} still right?")
        self.asked(12, "09:12", f"And is {VALUE} the one of the shop?", chat=OTHER_CHAT)
        self.asked(13, "09:12", f"Do you know it? I have {VALUE}.")
        self.settled(13, 11, look=self.look(13, 11), same_as=12, text=REPLY)
        self.says("still right?", "the one of the shop?", "Do you know it?", REPLY)
        for number, chat in ((14, "19:a@x"), (15, "19:b@x")):
            self.asked(number, "09:13", f"Is {VALUE} still right?", chat=chat)
            self.settled(number, look=self.look(number))
        with mock.patch.object(telling, "FEW", 1):
            self.says("2 tasks are yours", "still right?")

    def test_in_what_the_person_said_of_the_reply_before(self):
        self.looked(12, "09:12")
        self.told()
        self.now("09:30")
        drafts.ask(self.store, "acme", 12, f"say that it is {VALUE}", self.clock.now, "page")
        [again] = self.store._one("SELECT MAX(id) FROM looks")
        self.settled(12, look=self.begun(again))
        self.says("again, after your 'say that it is")

    def test_in_a_reply_that_another_program_stored_meanwhile(self):
        self.looked(12, "09:12")
        self.tasks.draft("acme", 12, f"It is {VALUE}.\nBest,  User")
        self.says("It is ", "Best, User")


class FromTheRecords(DueCase):
    """What a message says beside the task itself stands in the records of the job."""

    def setUp(self):
        super().setUp()
        with self.store.transaction() as db:
            db.execute('INSERT INTO meetings (job, id, client, start, "end", sound, state, '
                       "changed_at) VALUES ('acme', 'm_1', ?, ?, ?, '', 'ready', 0)",
                       (self.client, at("10:02", -1), at("10:45", -1)))

    def states(self, kind="commitment", whose="me", **more):
        """A statement of the memory of the job, from that meeting."""
        row = {"job": "acme", "id": "s_0123456789ab", "kind": kind, "whose": whose,
               "source": "meeting", "meeting": "m_1", "client": self.client, "side": "me",
               "at": at("10:31", -1), "writer": "chat", "recorded": 0, "changed": 0,
               "text": "The person sends the report", "quote": "I'll send it by Friday", **more}
        with self.store.transaction() as db:
            db.execute("DELETE FROM statements")
            db.execute(f"INSERT INTO statements ({', '.join(row)}) "
                       f"VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    def work(self, number, *resting):
        """The message about a thing to do that rests on what was said on Monday at 10:31."""
        self.now("14:25")
        promise = thing("statement", at("10:31", -1), "I'll send you the report by Friday",
                        side="me")
        self.looked(number, "14:20", text="Will do, you have it by Friday.",
                    to_do="the report on the returns", by="2026-03-13",
                    resting=resting or [promise], asked={
                        "text": "Please send me the report on the returns by Friday.",
                        "author": "Ben Sample", "chat": f"19:{number}@x"})
        return self.told()["text"]

    def test_the_message_of_the_design_is_made_of_what_is_stored(self):
        self.looked(12, "09:12", resting=(MEETING, SCREEN))
        self.assertEqual(self.told()["text"], ONE)
        self.states()
        self.assertEqual(self.work(16), WORK)

    def test_only_what_the_person_promised_is_called_so(self):
        for number, more in enumerate(({"whose": "Ben Sample"}, {"whose": ""}, {"kind": "fact"},
                                       {"withdrawn": 1.0}), 1):
            with self.subTest(**more):
                self.states(**more)
                told = self.work(number)
                self.assertNotIn("You promised", told)
                self.assertIn("\n1. a statement from the meeting of Monday 10:02, at 10:31, you: ",
                              told)

    def test_two_promises_of_one_meeting_are_one_line_and_both_are_sources(self):
        self.states(kind="action")
        promise = thing("statement", at("10:31", -1), "I'll send you the report", side="me")
        told = self.work(16, promise, {**promise, "quote": "and count on Thursday"})
        self.assertEqual(told.count("You promised it in the meeting of Monday 10:02 too."), 1)
        self.assertIn('\n2. a statement from the meeting of Monday 10:02, at 10:31, you: "and '
                      'count on Thursday"\n', told)

    def test_words_outside_a_meeting_that_is_known_have_their_own_time(self):
        self.states()
        with self.store.transaction() as db:
            db.execute('UPDATE meetings SET "end" = ?', (at("10:31", -1),))
        told = self.work(16)
        self.assertIn("\n1. a statement from a meeting, Monday 10:31, you: ", told)
        self.assertNotIn("You promised", told)


if __name__ == "__main__":
    unittest.main()
