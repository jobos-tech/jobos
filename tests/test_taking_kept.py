"""A task of which the person said that it is not for their agent (`Taking.keep`), and what somebody
writes about it later: that is theirs as well, unless they hand it over."""

import unittest

from jobos.server import sorting, taking
from jobos.server.workstreams import ADDS, ALONE, Choice
from tests.autopilot_case import DONE, HOUR, WORK
from tests.looks_case import DAY
from tests.taking_case import CAME, TakingCase
from tests.test_server_tasks import said

MORE = "And can you do the same for those of December?"
LEFT = "Left to you: it adds to task {}, which you said is not for your agent."


class KeptCase(TakingCase):
    def setUp(self):
        super().setUp()
        self.workstreams = self.store.workstreams
        self.workstreams.serve(self.autopilot)

    def keep(self, task):
        self.taking.keep("acme", task, "page")

    def worked(self, came="reply", way=None, **said):
        """A task with which the agent is through, taken by itself or handed over by this `way`."""
        task = self.looked(**said)
        self.agent.will(task, CAME.get(came, DONE))
        if way:
            self.autopilot.hand_over("acme", task, None, way)
        self.taking.take()
        self.workstreams.placed("acme", task, Choice(ALONE, reason="It goes on with nothing."))
        [one] = self.agent.begin()
        if came != "runs":
            self.agent.end(one)
        return task

    def writes_again(self, task, text=MORE):
        """Somebody writes once more in the chat of a task, and a look says that an agent can do
        that. -> the number of its task."""
        self.later(60)
        return self.looked(text, chat=self.tasks.task("acme", task)["conversation"])

    def adds(self, task, to, way=None):
        """The autopilot takes a task, or the person hands it over, and the agent says that it adds
        to another one. -> the tasks whose turns begin then."""
        if way:
            self.autopilot.hand_over("acme", task, None, way)
        self.taking.take()
        self.workstreams.placed("acme", task, Choice(ADDS, number=to, reason="It asks for more."))
        return self.begins()

    def begins(self):
        self.store.additions.look()
        return [one.task for one in self.agent.begin()]

    def offered(self, task):
        """To which tasks the agent is told that the message of a task can add, and how they stand
        by its words."""
        return {one["task"]: one["stands"] for one in self.store.additions.takes("acme", task)}


class IsKept(KeptCase):
    def kept(self, task):
        return self.taking.is_kept(task)

    def test_a_reply_that_is_ready_stays_and_the_task_is_the_persons(self):
        task = self.worked()
        self.keep(task)
        self.assertEqual((self.state(task), self.kept(task)), ("ready", True))
        self.assertEqual(self.log_of(task)[-1],
                         "Left to you: you said that it is not for your agent.")
        before = self.rows()
        self.keep(task)
        self.assertEqual(self.rows(), before, "it says so once")

    def test_a_turn_is_stopped_and_the_task_is_the_persons(self):
        task = self.worked("runs")
        self.keep(task)
        self.assertEqual((self.state(task), self.kept(task)), ("yours", True))
        self.assertEqual(self.log_of(task)[-1], "Stopped: you stopped it.")

    def test_the_person_hands_it_over_and_it_is_the_agents_again(self):
        task = self.worked()
        self.keep(task)
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertFalse(self.kept(task))
        self.assertIn("you are to do it", self.offered(self.writes_again(task)).values())

    def test_an_edit_of_its_message_changes_nothing_of_it(self):
        chat, number = self.chat(), self.stamp(90)
        self.deliver(said(number, WORK), chat=chat)
        [task] = [task["id"] for task in self.tasks.tasks("acme", "new")]
        self.look(task)
        self.keep(task)
        self.deliver(said(number, "Can you put the numbers of all sheets together?"), chat=chat)
        [edited] = [one["id"] for one in self.tasks.tasks("acme", "yours")]
        self.assertEqual((edited == task, self.kept(edited)), (False, True))


class WhatIsWrittenLater(KeptCase):
    def test_what_adds_to_it_is_the_persons_too(self):
        """Whatever the agent had done there when they said it. One such task it never had, and one
        they have done themselves by now."""
        for came in ("reply", "question", "undone", "runs", None, "their own"):
            with self.subTest(came=came):
                kept = self.worked(came) if came in CAME or came == "runs" else self.looked()
                self.keep(kept)
                if came == "their own":
                    self.tasks.close("acme", kept, "done")
                task = self.writes_again(kept)
                self.assertEqual(self.adds(task, kept), [])
                self.assertEqual(self.log_of(task)[-1], LEFT.format(kept))
                self.assertEqual((self.state(task), self.tasks.task("acme", task)["part_of"]),
                                 ("yours", None))
                self.assertEqual(self.runs(), [], "it is not taken once more")

    def test_what_adds_to_that_is_theirs_as_well(self):
        kept = self.worked()
        self.keep(kept)
        second = self.writes_again(kept)
        self.adds(second, kept)
        third = self.writes_again(kept, "And those of January.")
        self.assertEqual(self.adds(third, second), [])
        self.assertEqual(self.log_of(third)[-1], LEFT.format(second))

    def test_it_counts_for_nothing_in_the_number_of_the_day(self):
        kept = self.worked()
        self.keep(kept)
        self.taking.set("acme", a_day=2)
        self.adds(self.writes_again(kept), kept)
        other = self.looked()
        self.taking.take()
        self.workstreams.placed("acme", other, Choice(ALONE))
        self.assertEqual(self.begins(), [other])

    def test_one_that_waited_for_the_end_of_a_turn_is_theirs_where_they_take_that_away(self):
        kept = self.worked("runs")
        task = self.writes_again(kept)
        self.assertEqual(self.adds(task, kept), [], "it waits until that turn is over")
        self.keep(kept)
        self.agent.end(self.agent.begun[-1], how="stopped")
        self.assertEqual(self.begins(), [])
        self.assertEqual((self.log_of(task)[-1], self.state(task)), (LEFT.format(kept), "yours"))
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.begins(), [task], "and it waits for nothing where they want it")

    def test_one_that_adds_to_a_message_that_waits_for_such_a_task(self):
        kept = self.worked("runs")
        second = self.writes_again(kept)
        self.adds(second, kept)
        self.keep(kept)
        third = self.writes_again(kept, "And those of January.")
        self.assertEqual(self.adds(third, second), [])
        self.assertEqual(self.log_of(third)[-1], LEFT.format(kept))

    def test_one_that_adds_to_a_message_that_they_took_away_while_it_waited(self):
        first = self.worked("runs")
        second = self.writes_again(first)
        self.adds(second, first)
        self.keep(second)
        third = self.writes_again(first, "And those of January.")
        self.assertEqual(self.offered(third), {first: "you are to do it"})
        self.taking.take()
        self.assertEqual(self.offered(third)[second], "the person does it themselves")
        self.assertEqual(self.adds(third, second), [])
        self.assertEqual((self.log_of(third)[-1], self.state(first)),
                         (LEFT.format(second), "working"))

    def test_one_that_the_person_hands_over_is_worked_by_itself(self):
        kept = self.worked()
        self.keep(kept)
        task = self.writes_again(kept)
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.offered(task), {})
        self.workstreams.placed("acme", task, Choice(ALONE, reason="It goes on with nothing."))
        self.assertEqual((self.begins(), self.state(kept)), ([task], "ready"))

    def test_one_that_they_handed_over_stays_with_the_agent_where_they_take_that_away(self):
        kept = self.worked("runs")
        task = self.writes_again(kept)
        self.adds(task, kept, way="page")
        self.keep(kept)
        self.agent.end(self.agent.begun[-1], how="stopped")
        self.assertEqual(self.begins(), [task])

    def test_the_agent_is_told_that_it_is_the_persons(self):
        kept = self.worked()
        self.keep(kept)
        task = self.writes_again(kept)
        self.taking.take()
        [turn] = self.workstreams.asks("acme")
        self.assertEqual(self.offered(task), {kept: "the person does it themselves"})
        text = sorting.question(self.store, self.root, "acme", turn)
        self.assertIn(", the person does it themselves: ", text)
        self.assertIn("`adds to 7`", text)

    def test_of_a_task_that_it_never_had_it_is_told_nothing(self):
        """An agent has taken that one in a chat with the person, who has said where it belongs."""
        first = self.looked(agent="no")
        self.workstreams.move("acme", first, None, "page")
        self.settle(first, outcome="taken")
        self.assertEqual(self.state(first), "working")
        self.later(HOUR)
        task = self.writes_again(first)
        self.taking.take()
        self.assertEqual(self.offered(task), {})

    def test_of_what_was_dismissed_or_done_long_ago_it_is_told_no_more(self):
        dismissed, done = self.looked(), self.looked()
        for task, why in ((dismissed, "dismissed"), (done, "done")):
            self.keep(task)
            self.tasks.close("acme", task, why)
        self.later(14 * DAY - HOUR)
        for kept, stands in ((dismissed, []), (done, ["the person does it themselves"])):
            task = self.writes_again(kept)
            self.taking.take()
            self.assertEqual(list(self.offered(task).values()), stands)
        self.later(HOUR)
        self.assertEqual(self.offered(task), {})

    def test_one_that_asks_for_the_same_is_theirs(self):
        """The newer message leads then, and the task that they keep is a part of it."""
        kept = self.worked()
        self.keep(kept)
        self.later(60)
        task = self.asks("Did you get to the numbers?", chat=self.chat())
        self.look(task, same_as=kept)
        self.assertEqual(self.tasks.task("acme", kept)["part_of"], task)
        self.assertEqual(self.runs(), [])
        self.assertEqual(taking.standing(self.taking.of(task), 0), "kept")
        self.assertEqual(self.log_of(task)[-1],
                         "Left to you: you said that it is not for your agent.")
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertFalse(self.taking.is_kept(task), "it is one task, and they handed that over")

    def test_what_they_only_answered_is_not_kept(self):
        """They sent the reply that the agent wrote, and it asks something back. What somebody
        answers to that goes on with the agent."""
        first = self.looked()
        self.agent.will(first, {"outcome": "draft", "reply": {
            "text": "Which of the two sheets?", "waits_for": "Ben Sample"}})
        self.taking.take()
        self.workstreams.placed("acme", first, Choice(ALONE))
        self.agent.work()
        self.writes_in(first, "Which of the two sheets?")
        self.assertIsNotNone(self.taking.of(first)["left_at"], "they did something with it")
        self.later(HOUR)
        answer = self.writes_again(first, "The second one.")
        self.agent.will(first, DONE)
        self.assertEqual(self.adds(answer, first), [first])


if __name__ == "__main__":
    unittest.main()
