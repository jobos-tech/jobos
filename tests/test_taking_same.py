"""A message that asks for what the agent has already. A look says so with `same_as`, and then the
message goes with that task, which stays as it is. The looks are real ones, and the agent is played
by `tests.autopilot_case.Agent`."""

import unittest

from jobos.server import drafts
from jobos.server.autopilot import AT_ONCE, LONGEST
from tests import promises_case
from tests.autopilot_case import DONE, INSTRUCTIONS
from tests.promises_case import T0
from tests.replies_case import REPLY
from tests.taking_case import CAME, TO_DO, TakingCase

AGAIN = "Any news of the numbers?"
MINUTE = 60


class AskedAgain(TakingCase):
    def again(self, task, text=AGAIN, chat=None, **said):
        """The same person writes once more, in a chat of its own where `chat` names none, and a
        look says that this is the same as a task. -> the number of the new one."""
        self.later(MINUTE)
        return self.looked(text, chat=chat, same_as=task, **said)

    def at_it(self, comes=DONE):
        """A task whose turn runs, and of which this will come."""
        task = self.looked()
        self.agent.will(task, comes)
        self.assertEqual(self.runs(), [task])
        return task

    def parts(self, task):
        """What the person sees at a task of those who asked for the same."""
        return [(part["id"], part["author"], part["text"])
                for part in self.tasks.task("acme", task)["parts"]]

    def test_a_turn_that_runs_goes_on_and_what_comes_of_it_is_for_both(self):
        for says in ({}, {"agent": "no"}, {"outcome": "reply"}, {"outcome": "missing"}):
            with self.subTest(**says):
                task = self.at_it()
                again = self.again(task, **says)
                self.assertEqual((self.runs(), self.shown("working")),
                                 ([], [self.agent.begun[-1].turn]))
                self.assertEqual([self.state(one) for one in (task, again)], ["working"] * 2)
                self.assertEqual(self.parts(task), [(again, "Ben Sample", AGAIN)])
                self.assertEqual(self.drafts_of(again), [])
                self.assertEqual(self.tasks.task("acme", again)["to_do"],
                                 TO_DO if says.get("outcome", "to_do") == "to_do" else "")
                self.assertEqual(self.log_of(again), [
                    f"Joined: it asks for the same as task {task}, which your agent has."])
                self.ends(task)
                self.assertEqual([self.tasks.task("acme", one)["why"] for one in (task, again)],
                                 ["done"] * 2)
                self.assertEqual(self.runs(), [])

    def test_the_look_is_through_with_it(self):
        """Although the new task is `working` as the one is that leads it. The reply that the look
        wrote awaits nobody, so there is no message about one."""
        task = self.at_it()
        self.later(MINUTE)
        chat = self.chat()
        first, second = self.asks(AGAIN, chat=chat), self.asks("Is it there?", chat=chat)
        look = self.next()
        self.assertEqual(self.about(look), [first, second])
        self.given(look)
        answer = self.stores(look, first, to_do=TO_DO, same_as=task)
        self.assertEqual((answer["stored"], answer["left"]), ([first], [second]))
        self.assertEqual((self.drafts_of(first), self.rows(ahead=True)), ([], []))
        self.stores(look, second, outcome="nothing", text="It is asked above.")
        self.assertEqual([row["how"] for row in self.rows() if row["id"] == look], ["stored"])
        self.assertEqual([self.state(one) for one in (task, first, second)],
                         ["working", "working", "aside"])

    def test_several_messages_go_with_it_together(self):
        task = self.at_it()
        self.later(MINUTE)
        chat = self.chat()
        both = [self.asks(AGAIN, chat=chat), self.asks("Is it there?", chat=chat)]
        look = self.next()
        self.given(look)
        self.stores(look, *both, text=REPLY, same_as=task)
        self.assertEqual([part for part, _, _ in self.parts(task)], both)
        self.assertEqual({self.tasks.task("acme", one)["part_of"] for one in both}, {task})

    def test_a_turn_that_waits_is_begun_with_what_they_wrote_last(self):
        busy = [self.at_it() for _ in range(AT_ONCE)]
        chat = self.chat()
        task = self.looked(chat=chat, agent="no")
        turn = self.autopilot.hand_over("acme", task, None, "page")
        again = self.again(task, chat=chat)
        self.assertEqual((self.runs(), self.turn(turn)["state"]), ([], "waits"))
        self.assertEqual(self.tasks.task("acme", again)["part_of"], task)
        self.ends(busy[0])
        self.assertEqual(self.runs(), [task])
        self.assertIn(AGAIN, self.agent.texts[turn])

    def test_a_question_waits_for_its_answer_as_before(self):
        for name in ("question", "step"):
            with self.subTest(name):
                task = self.at_it(CAME[name])
                self.ends(task)
                asks = self.agent.begun[-1].turn
                again = self.again(task)
                self.assertEqual(self.shown("needs"), [asks])
                self.assertEqual(self.tasks.task("acme", task)["missing"], CAME[name]["question"])
                self.assertEqual([self.state(one) for one in (task, again)], ["yours"] * 2)
                self.assertEqual(self.log_of(again), [
                    f"Joined: it asks for the same as task {task}, about which your agent asks "
                    "you."])
                self.assertEqual(self.runs(), [])
                self.agent.will(task, DONE)
                self.autopilot.answer("acme", asks, "The second one.", "page")
                self.assertEqual((self.runs(), self.state(again)), ([task], "working"))
                self.ends(task)
                self.assertEqual([self.state(one) for one in (task, again)], ["closed"] * 2)

    def test_a_reply_to_the_one_is_a_reply_to_the_other(self):
        """Once it is sent nothing is left to do of either, where the agent has done it."""
        for comes, then in ((DONE | {"reply": {"text": REPLY}}, "closed"),
                            ({"outcome": "draft", "reply": {"text": REPLY}}, "yours")):
            with self.subTest(comes=comes["outcome"]):
                task = self.at_it(comes)
                again = self.again(task)
                self.ends(task)
                self.assertEqual([self.state(one) for one in (task, again)], ["ready"] * 2)
                self.assertEqual((self.drafts_of(task), self.drafts_of(again)), (["ready"], []))
                self.writes_in(task, REPLY)
                self.assertEqual([self.state(one) for one in (task, again)], [then] * 2)

    def test_a_reply_answers_what_they_wrote_last_in_that_chat(self):
        chat = self.chat()
        task = self.looked(chat=chat)
        self.agent.will(task, CAME["reply"])
        self.runs()
        again = self.again(task, chat=chat)
        no = self.agent.store_it(self.agent.begun[-1])
        self.assertEqual((no.code, AGAIN in str(no.more["said"])), ("went_on", True))
        self.ends(task)
        reply = self.store._one("SELECT state, read FROM drafts WHERE task = ?", (task,))
        self.assertEqual((reply["state"], reply["read"]),
                         ("ready", self.tasks.task("acme", again)["message"]))

    def test_it_goes_back_to_the_person_with_the_one_that_leads_it(self):
        task = self.at_it()
        again = self.again(task)
        self.autopilot.stop("acme", self.agent.begun[-1].turn, "page")
        self.assertEqual([self.state(one) for one in (task, again)], ["yours"] * 2)
        self.assertEqual(self.tasks.task("acme", again)["part_of"], task)
        self.assertEqual(self.runs(), [])

    def test_the_same_as_a_part_is_the_same_as_the_one_that_leads_it(self):
        task = self.at_it()
        again = self.again(task)
        third = self.again(again, "Hello?")
        self.assertEqual([part for part, _, _ in self.parts(task)], [again, third])
        self.assertEqual((self.state(task), self.parts(again)), ("working", []))

    def test_a_look_at_a_task_with_a_part_has_both_to_settle(self):
        """As it had without an autopilot: the part is one of its own tasks."""
        chat = self.chat()
        first = self.looked(chat=chat, agent="no")
        second = self.again(first, chat=chat, agent="no")
        drafts.ask(self.store, "acme", second, None, self.clock.now, "page")
        look = self.next()
        self.assertEqual(self.looks.left(self.looks.of("acme", look)), [first, second])
        self.given(look)
        self.assertEqual(self.stores(look, second, first)["left"], [])

    def test_what_the_agent_has_not_is_led_by_the_new_message(self):
        """As everywhere where there is no autopilot."""
        def came_back(task):
            self.agent.will(task, CAME["undone"])
            self.runs()
            self.ends(task)

        def lost(task):
            self.runs()
            with self.store.transaction() as db:
                db.execute("UPDATE autopilot_turns SET state = 'unknown' WHERE task = ?", (task,))
            self.later(LONGEST)
            self.autopilot.give_up()

        for name, does in (("nobody was at it", lambda task: None), ("it came back", came_back),
                           ("they have it", lambda task: self.tasks.mine("acme", task, "page")),
                           ("nobody knows what came of it", lost)):
            with self.subTest(name):
                task = self.looked()
                does(task)
                again = self.again(task, agent="no")
                self.assertEqual((self.state(again), [part for part, _, _ in self.parts(again)]),
                                 ("yours", [task]))
                self.assertEqual(self.log_of(again),
                                 ["Left to you: an agent cannot do it without you."])

    def test_a_turn_of_which_nobody_knows_yet_can_be_at_it(self):
        task = self.at_it()
        with self.store.transaction() as db:
            db.execute("UPDATE autopilot_turns SET state = 'unknown' WHERE task = ?", (task,))
        again = self.again(task)
        self.assertEqual(self.tasks.task("acme", again)["part_of"], task)

    def test_with_the_person_beside_it_an_agent_takes_the_task_along(self):
        """What they have done in a chat of theirs is done with it, and the turn is stopped."""
        task = self.at_it()
        again = self.asks(AGAIN, chat=self.chat())
        self.settle(again, outcome="to_do", to_do=TO_DO, same_as=task)
        self.assertEqual((self.state(task), self.tasks.task("acme", task)["part_of"]),
                         ("yours", again))
        self.assertEqual(self.log_of(task)[-1], "Stopped: the task was taken from it.")


class OfAPromise(promises_case.Case):
    def test_the_message_leads_what_the_person_promised(self):
        """Also where the agent has the promise: the message has the chat for a reply."""
        self.store.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.tmp))
        self.looked_for()
        number = self.promise()
        self.store.autopilot.hand_over("acme", number, None, "page")
        asked = self.asks(self.now - T0)
        self.now += 2 * MINUTE
        look = self.looks()
        drafts.for_look(self.store, self.data, "acme", look, self.by)
        self.settles(asked, writer="look", look=look, same_as=number, to_do="Send it.")
        self.assertEqual(self.of(number, "part_of", "state"), {"part_of": asked, "state": "yours"})

    def test_what_is_to_be_done_for_a_promise_is_not_done_with_the_message(self):
        """The promise stays open by itself once the reply is sent."""
        asked, number = self.asks(), self.promise()
        self.settles(number, to_do="Mail the roster.")
        self.joined(asked, number)
        with self.store.transaction() as db:
            self.tasks.did(db, asked)
        self.assertEqual([self.of(one, "to_do") for one in (asked, number)],
                         [{"to_do": ""}, {"to_do": "Mail the roster."}])


if __name__ == "__main__":
    unittest.main()
