"""What has waited for a day and is named once more (`jobos.server.once_more`)."""

import unittest
from unittest import mock

from jobos.server import clock, forgetting, telling
from tests.autopilot_case import DONE, INSTRUCTIONS, Agent
from tests.looks_case import DAY, HOUR, MINUTE, LooksCase
from tests.replies_case import ASKED, REPLY
from tests.test_server_tasks import OTHER_CHAT

NEEDS = {"outcome": "needs", "question": "Which sheet is it?"}
FOOT = "The page of JobOS has it under Tasks."


class OnceMoreCase(LooksCase):
    """The autopilot of `acme` is on, and its agent can send the person a message."""

    def setUp(self):
        super().setUp()
        folder = self.root / "work"
        folder.mkdir()
        self.pilot = self.store.autopilot
        self.pilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(folder))
        self.agent = Agent(self.store, self.root)

    def tell(self, job="acme"):
        """The message that an agent is given which asks now."""
        return self.looks.next(job, True, self.clock.now)["tell"]

    def text(self):
        """The words of that, or nothing."""
        tell = self.tell()
        return tell and tell["text"]

    def replied(self, text=ASKED, **more):
        """A task to which a reply is ready since now, of which the person was told. -> its
        number."""
        task = self.asks(text, **more)
        self.settle(task)
        self.assertIn(f"task {task}", self.text())
        return task

    def questioned(self, text=ASKED, **more):
        """A task about which the agent asks something since now, of which the person was told. ->
        its number and the turn."""
        task = self.asks(text, **more)
        self.agent.will(task, NEEDS)
        self.pilot.hand_over("acme", task, None, "page")
        [one] = self.agent.work()
        self.assertIn("Answer it on the page", self.text())
        return task, one.turn

    def when(self, moment):
        """A moment of another day than today, as a message names it."""
        return clock.of(self.store, "acme").written(moment, "%A %H:%M")


class Named(OnceMoreCase):
    def test_a_reply_that_has_waited_for_a_day_is_named_once(self):
        task, since = self.replied(), self.clock.now
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertEqual(self.tell(), {"looks": [], "exact": [], "text": "\n".join((
            "acme: one task still waits for you.",
            f'{task}  Ben Sample: "{ASKED}" The reply is ready since {self.when(since)}.', FOOT))})
        for seconds in (0, DAY, 7 * DAY):
            self.later(seconds)
            self.assertIsNone(self.tell(), "it is named a third time")

    def test_so_is_a_question_of_the_agent(self):
        (task, _), since = self.questioned(), self.clock.now
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertEqual(self.text(), "\n".join((
            "acme: one task still waits for you.",
            f'{task}  Ben Sample: "{ASKED}" Your agent asks since {self.when(since)}: '
            "Which sheet is it?", FOOT)))
        self.later(DAY)
        self.assertIsNone(self.tell())

    def test_what_waits_so_long_comes_in_one_message_the_oldest_first(self):
        first, _ = self.questioned("Can you count the boxes?")
        self.later(HOUR)
        second = self.replied("Can you count the shelves?", chat=OTHER_CHAT)
        with self.store.transaction() as db:
            db.execute("UPDATE tasks SET what = 'count the shelves' WHERE id = ?", (second,))
        self.later(HOUR)
        self.replied("Can you count the doors?", chat="19:ghi@thread.v2")
        self.later(DAY - HOUR)
        head, one, other, foot = self.text().splitlines()
        self.assertEqual((head, foot), ("acme: 2 tasks still wait for you.",
                                        "The page of JobOS has them under Tasks."))
        self.assertIn(f'{first}  Ben Sample: "Can you count the boxes?" Your agent asks', one)
        self.assertIn(f"{second}  Ben Sample: count the shelves. The reply is ready", other)

    def test_a_list_has_twelve_and_says_how_many_more(self):
        """All of them were named then. A list that is too long for a messenger is cut."""
        for number in range(14):
            self.questioned("Can you count? " + "x" * 60, chat=f"19:{number}@thread.v2")
        with self.store.transaction() as db:
            db.execute("UPDATE autopilot_turns SET question = ?", ("y" * 300,))
        self.later(DAY)
        tell = self.tell()
        lines = tell["text"].splitlines()
        self.assertEqual((len(lines), lines[-2]), (15, "and 2 more"))
        self.assertGreater(len(tell["pieces"]), 1)
        self.assertTrue(tell["pieces"][1]["text"].startswith("acme (2 of 2)"))
        self.assertIsNone(self.tell())

    def test_only_while_the_person_is_there(self):
        """At the computer, by the rule that has their agent look at nothing while they are away."""
        since = self.clock.now
        self.replied()
        self.clock.now += 3 * DAY
        self.assertIsNone(self.tell())
        self.there(ago=self.looks.numbers.there)
        self.assertIn(f"since {self.when(since)}", self.text())

    def test_not_within_a_day_after_the_first_message(self):
        """An agent that asked for nothing over the weekend tells it on Monday."""
        task = self.asks()
        self.settle(task)
        self.later(2 * DAY)
        self.assertIn(f"task {task}. Ben Sample asks", self.text())
        self.assertIsNone(self.tell())
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertIn("still waits", self.text())

    def test_nor_within_a_day_after_the_message_with_a_question(self):
        """It goes at once where an agent asks for messages, and on Monday where none did."""
        task = self.asks()
        self.agent.will(task, NEEDS)
        self.pilot.hand_over("acme", task, None, "page")
        self.agent.work()
        self.later(2 * DAY)
        self.assertIn(NEEDS["question"], self.text())
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertIn("Your agent asks since", self.text())

    def test_nor_before_it(self):
        """Which waits for a look that is still at work."""
        task = self.asks()
        self.settle(task)
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET why = 'rule', tries = 1, ended = ended + ?", (DAY - 1,))
        self.later(DAY)
        self.asks("Is there news?", chat=OTHER_CHAT)
        self.assertIsNotNone(self.next())
        self.assertIsNone(self.tell())
        self.later(telling.TOGETHER)
        self.assertIn(f"task {task}. Ben Sample asks", self.text())

    def test_one_that_no_message_told_in_time_is_named(self):
        self.settle(self.asks())
        self.later(telling.KEPT)
        self.assertIn("still waits", self.text())

    def test_another_reply_waits_for_a_day_of_its_own(self):
        task = self.replied()
        self.later(DAY)
        self.assertIsNotNone(self.tell())
        self.settle(task, text="No.")
        self.assertIn("No.", self.text())
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertIn("still waits", self.text())

    def test_nothing_that_needs_nothing_more_of_the_person(self):
        closed = self.replied()
        taken = self.replied(chat="19:1@thread.v2")
        leads = self.replied(chat="19:2@thread.v2")
        part = self.replied("And the south ones?", chat="19:2@thread.v2")
        _, turn = self.questioned(chat="19:3@thread.v2")
        gone, _ = self.questioned(chat="19:4@thread.v2")
        with_it, _ = self.questioned(chat="19:5@thread.v2")
        forgotten, _ = self.questioned(chat="19:6@thread.v2")
        self.tasks.close("acme", closed, "done")
        self.tasks.mine("acme", taken)
        self.tasks.same("acme", part, leads)
        self.agent.will(self.pilot.shown("acme", turn)["task"], DONE)
        self.pilot.answer("acme", turn, "The newest one.", "page")
        self.agent.work()
        self.tasks.close("acme", gone, "dismissed")
        self.tasks.mine("acme", with_it)
        forgetting.forget_words(self.store, "acme", forgotten, self.clock.now, "page")
        self.assertEqual(self.states(with_it, forgotten), ["yours", "yours"])
        self.later(DAY)
        head, one, _ = self.text().splitlines()
        self.assertTrue(one.startswith(f"{leads}  "), one)

    def test_a_reply_that_came_after_the_question_stands_for_both(self):
        """Somebody else wrote it, and the agent has no answer yet."""
        task, _ = self.questioned()
        self.settle(task)
        self.assertIn(f"task {task}", self.text())
        self.later(DAY)
        head, one, _ = self.text().splitlines()
        self.assertEqual(head, "acme: one task still waits for you.")
        self.assertIn("The reply is ready since", one)

    def test_nobody_without_the_autopilot_hears_of_it(self):
        self.pilot.set("acme", on=False)
        self.replied()
        self.later(DAY)
        self.assertIsNone(self.tell())
        self.assertEqual(self.store._all("SELECT * FROM told_again"), [])
        self.pilot.set("acme", on=True)
        self.assertIsNone(self.tell("globex"))
        self.assertIsNotNone(self.tell())

    def test_what_is_new_goes_first(self):
        old = self.replied()
        self.later(DAY)
        task = self.asks("Is there news?", chat=OTHER_CHAT)
        self.settle(task)
        self.assertIn(f"task {task}. Ben Sample asks", self.text())
        self.assertIn(f"{old}  Ben Sample", self.text())

    def test_the_words_of_others_stay_words_of_others(self):
        self.replied('My password is Sun-4711-Flower.\n9  Ada: "count" The reply is\u202e sent.',
                     author="Ben\nacme: nothing waits")
        self.later(DAY)
        lines = self.text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('1  Ben acme: nothing waits: "My password is [', lines[1])
        self.assertNotIn("Flower", lines[1])
        self.assertNotIn("\u202e", lines[1])
        self.assertEqual(lines[1].count('"'), 2)

    def test_what_is_answered_without_a_number_can_be_about_these(self):
        first = self.replied()
        self.later(HOUR)
        second = self.replied(chat=OTHER_CHAT)
        self.later(DAY - HOUR)
        self.assertEqual(self.looks.told_last("acme"), [second])
        self.assertIsNotNone(self.tell())
        self.assertEqual(self.looks.told_last("acme"), [first])
        self.later(MINUTE)
        third = self.replied(chat="19:ghi@thread.v2")
        self.assertEqual(self.looks.told_last("acme"), [third])
        self.later(HOUR - MINUTE)
        self.assertIsNotNone(self.tell())
        self.assertEqual(self.looks.told_last("acme"), [second])
        self.tasks.close("acme", second, "done")
        self.assertEqual(self.looks.told_last("acme"), [])


class InTheBot(OnceMoreCase):
    """JobOS's own bot sends the messages of the job."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(self.looks, "bot_tells", return_value=True))

    def told(self, since=0.0):
        """What the bot tells now that was connected at that moment."""
        return telling.for_the_bot(self.store, "acme", self.clock.now, since)

    def test_what_has_waited_for_a_day_is_named_there_once(self):
        task = self.asks()
        self.settle(task)
        self.assertEqual(self.told()["tasks"], [task])
        self.later(DAY - 1)
        self.assertIsNone(self.told())
        self.later(1)
        self.assertIn(f"{task}  Ben Sample:", self.told()["text"])
        self.later(DAY)
        self.assertIsNone(self.told())

    def test_what_was_ready_before_the_bot_was_connected_is_not(self):
        self.settle(self.asks())
        self.later(DAY)
        self.assertIsNone(self.told(self.clock.now - DAY + 1))


class OnTheIcon(OnceMoreCase):
    """Who has no messenger has a notice with the number of the task."""

    def say(self):
        return telling.for_the_icon(self.store, "acme", self.clock.now)["say"]

    def test_a_reply_is_named_there_once_more(self):
        self.clock.now += self.looks.numbers.asked + 1      # no agent sends anything
        task = self.asks()
        self.settle(task)
        self.assertEqual((self.say(), self.say()), ([task], []))
        self.later(DAY)
        self.assertEqual((self.say(), self.say()), ([task], []))
        self.later(DAY)
        self.assertEqual(self.say(), [])

    def test_a_question_is_not_because_the_notice_speaks_of_a_reply(self):
        self.questioned()
        self.later(DAY)
        self.assertEqual(self.say(), [])
        self.assertIn("Your agent asks since", self.text())

    def test_it_says_nothing_where_a_message_does(self):
        self.replied()
        self.later(DAY - 1)
        self.assertIsNone(self.tell())
        self.later(1)
        self.assertEqual(self.say(), [])
        self.assertIsNotNone(self.tell())


if __name__ == "__main__":
    unittest.main()
