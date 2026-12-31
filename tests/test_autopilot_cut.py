"""A turn that is cut off because nobody can be asked for the moment (`autopilot.RESTS`): it waits
like the others and goes on in its chat, and what the person said yes to counts once."""

import json
import unittest

from jobos import hermes
from jobos.hermes_plugin import outward
from jobos.server import autopilot
from jobos.server.autopilot import CUT_OFF, NO_YES, RESTS, YES_GONE
from tests.autopilot_case import DONE, HOUR, AutopilotCase
from tests.test_usage_server import lie, line

STEP = {"outcome": "needs", "question": "May I send Ada the sheet?",
        "step": "Send Ada the sheet by mail."}


class CutCase(AutopilotCase):
    def begins(self):
        """The one turn that begins now, with the name that Hermes gives its chat."""
        [one] = self.agent.begin()
        self.autopilot.chat_is("acme", one.turn, self.agent.session(one))
        return one

    def cut(self, one, fault="no_credit"):
        """The model's service takes no more in the middle of a turn."""
        self.clock.now += 60
        self.agent.end(one, how="failed", fault=fault, said="Half of it.")

    def goes_on(self):
        self.clock.now += HOUR
        return self.begins()


class Waiting(CutCase):
    def test_it_waits_with_the_reason_and_goes_on_in_the_same_chat(self):
        task, turn = self.hand()
        one = self.begins()
        began = self.clock.now
        self.cut(one)
        told = self.autopilot.told("acme")
        self.assertEqual((told["needs"], told["came"], self.state(task)), ([], [], "working"))
        [waits] = told["working"]
        self.assertEqual((waits["turn"], waits["state"], waits["says"], told["rests"]["says"]), (
            turn, "waits", "It waits since {at}.",
            "the plan or the credit of your agent's model is used up"))
        self.assertEqual(self.logged()[-2:], [("held", None), ("cut", task)])
        self.assertEqual(self.autopilot.log("acme")[0]["says"], "Cut off: the plan or the credit "
                         "of your agent's model is used up. It goes on when that is over.")
        self.assertEqual(self.agent.begin(), [])
        again = self.goes_on()
        self.assertEqual((again.turn, again.chat, again.session), (turn, one.chat, "local-0001"))
        text = self.agent.texts[turn]
        self.assertEqual(outward.turn_of(text), turn, "the plugin takes it for a turn")
        self.assertIn("\n\n" + CUT_OFF.format(at="Thursday 2026-12-24 13:46") + "\n\n", text)
        self.assertEqual(began, 1_798_120_005.0)
        self.agent.end(again)
        self.assertEqual((self.turn(turn)["how"], self.state(task)), ("done", "closed"))

    def test_the_reason_has_its_command_in_the_log_and_where_the_person_looks(self):
        self.hand()
        self.cut(self.begins(), "old_gateway")
        reason = autopilot.because("old_gateway")
        self.assertIn(f"({hermes.by_hand('default', 'gateway restart')})", reason)
        self.assertEqual(self.autopilot.told("acme")["rests"]["says"], reason)
        for line in self.autopilot.log("acme")[:2]:
            with self.subTest(what=line["what"]):
                self.assertIn(reason, line["says"])

    def test_it_is_cut_off_as_often_as_it_takes_and_counts_from_its_first_go(self):
        _, turn = self.hand()
        self.cut(self.begins())
        for _ in range(3):
            self.cut(self.goes_on())
        self.assertEqual(self.logged().count(("held", None)), 1, "it is said once")
        self.goes_on()
        self.assertIn(CUT_OFF.format(at="Thursday 2026-12-24 13:46"), self.agent.texts[turn])

    def test_what_meets_one_task_alone_still_gives_it_back(self):
        for fault in ("nothing", "no_network"):
            with self.subTest(fault=fault):
                task, turn = self.hand()
                self.cut(self.begins(), fault)
                self.assertEqual((self.turn(turn)["how"], self.state(task)), ("failed", "yours"))

    def test_one_whose_agent_was_never_asked_is_begun_as_if_nothing_had_been(self):
        """That there is no agent for the job is seen before Hermes starts the chat."""
        for fault in ("no_agent", "gone", "no_tools", "other_job", "old_gateway"):
            with self.subTest(fault=fault):
                task, turn = self.hand()
                [one] = self.agent.begin()
                first = self.agent.texts[turn]
                self.agent.end(one, how="failed", fault=fault)
                self.assertEqual((self.turn(turn)["state"], self.state(task)), ("waits", "working"))
                self.autopilot.rest("acme", None)
                [one] = self.agent.begin()
                self.assertEqual(self.agent.texts[turn], first)
                self.agent.end(one)
        self.assertEqual({"no_agent", "gone", "no_tools", "other_job", "old_gateway",
                          "no_sign_in", "no_model", "no_credit", "busy"}, set(RESTS))

    def test_a_chat_that_the_person_has_deleted_meanwhile_shows_nothing_of_it(self):
        _, turn = self.hand()
        self.cut(self.begins())
        self.autopilot.chat_is("acme", turn, "")
        self.clock.now += HOUR
        self.agent.begin()
        text = self.agent.texts[turn]
        self.assertIn(autopilot.BEFORE_THIS.format(at="Thursday 2026-12-24 13:46"), text)
        self.assertNotIn("cut off", text)

    def test_an_outcome_that_was_stored_before_the_cut_holds(self):
        task, turn = self.hand()
        one = self.begins()
        self.agent.store_it(one)
        self.cut(one)
        self.assertEqual((self.turn(turn)["how"], self.state(task)), ("done", "closed"))
        self.assertIsNone(self.autopilot.rests("acme"))

    def test_the_second_go_of_one_that_stored_nothing_is_cut_off_as_well(self):
        _, turn = self.hand(outcome=None)
        one = self.begins()
        self.assertEqual(self.autopilot.ended("acme", turn, "answered", "", "local-0001"), "again")
        self.cut(one)
        self.goes_on()
        self.assertEqual(self.autopilot.ended("acme", turn, "answered", "", "local-0001"), "again",
                         "it has both goes again")

    def test_it_goes_on_before_what_came_after_it(self):
        self.store.taking.set("acme", "handed-over")
        _, turn = self.hand()
        one = self.begins()
        _, other = self.hand()
        self.cut(one)
        self.assertEqual([waits["turn"] for waits in self.store.taking.told("acme")["waits"]],
                         [turn, other])
        self.clock.now += HOUR
        self.assertEqual([one.turn for one in self.agent.begin()], [turn, other])

    def test_the_person_can_take_it_while_it_waits(self):
        task, turn = self.hand()
        self.cut(self.begins())
        self.autopilot.stop("acme", turn, "page")
        self.assertEqual((self.turn(turn)["how"], self.state(task)), ("stopped", "yours"))
        self.clock.now += HOUR
        self.assertEqual(self.agent.begin(), [])


class TheYes(CutCase):
    """The agent has the person's yes to a step, and is cut off."""

    def setUp(self):
        super().setUp()
        self.number, asked = self.hand(outcome=STEP)
        self.agent.end(self.begins())
        self.yes = self.autopilot.answer("acme", asked, "yes", "page")
        self.agent.will(self.number, DONE)
        self.one = self.begins()

    def text(self):
        return self.agent.texts[self.yes]

    def takes_the_step(self):
        return self.agent.store_it(self.one, outcome={"outcome": "step_done", "yes": self.yes})

    def test_it_holds_where_nothing_was_let_through_on_it(self):
        self.cut(self.one)
        self.goes_on()
        self.assertIn("The person said yes on Thursday 2026-12-24 13:46 to this one step: "
                      "Send Ada the sheet by mail.\n", self.text())
        for words in (YES_GONE, NO_YES):
            self.assertNotIn(words, self.text())
        self.assertTrue(self.autopilot.may_reach("acme", self.yes, "mail"))
        self.assertEqual(self.takes_the_step()["stored"], "step_done")
        self.assertTrue(self.autopilot.may_reach("acme", self.yes, "mail"), "it is taking it")

    def test_what_a_go_before_the_cut_used_is_gone_whatever_the_clock_says(self):
        for sends in (lambda: self.autopilot.may_reach("acme", self.yes, "mail"),
                      self.takes_the_step):
            with self.subTest(sends=sends):
                self.assertTrue(sends())
                self.cut(self.one)
                self.autopilot.rest("acme", None)
                self.clock.now -= HOUR
                [again] = self.agent.begin()
                self.assertEqual(again.turn, self.yes)
                self.assertIn(YES_GONE, self.text())
                self.assertFalse(self.autopilot.may_reach("acme", self.yes, "mail"))
                self.agent.end(again)
                self.setUp()

    def test_it_is_used_where_something_was_let_through_on_it(self):
        """Nobody knows whether that arrived, so it is not sent a second time."""
        self.assertTrue(self.autopilot.may_reach("acme", self.yes, "mail"))
        self.cut(self.one)
        self.goes_on()
        self.assertIn("\n\n" + CUT_OFF.format(at="Thursday 2026-12-24 13:46") + "\n\n" + YES_GONE
                      + "\n\n", self.text())
        self.assertIn(NO_YES, self.text())
        self.assertNotIn("The yes is good for that step alone", self.text())
        self.assertFalse(self.autopilot.may_reach("acme", self.yes, "mail"))
        self.assertEqual(self.takes_the_step().code, "no_yes")
        asks = self.agent.store_it(self.one, outcome=STEP)
        self.assertEqual((asks["stored"], self.state(self.number)), ("needs", "yours"))
        [asked] = self.shown("needs")
        self.agent.end(self.one)
        self.clock.now += 60
        yes = self.autopilot.answer("acme", asked, "yes", "page")
        self.begins()
        self.assertTrue(self.autopilot.may_reach("acme", yes, "mail"), "another yes holds")

    def test_it_is_used_where_the_agent_had_said_that_it_takes_the_step(self):
        """What cannot be undone reaches nobody, and the plugin asks about none of that."""
        self.takes_the_step()
        self.cut(self.one)
        self.goes_on()
        self.assertIn(YES_GONE, self.text())
        self.assertFalse(self.autopilot.may_reach("acme", self.yes, "mail"))

    def test_a_chat_without_what_was_done_says_that_the_yes_is_gone_too(self):
        self.autopilot.may_reach("acme", self.yes, "mail")
        self.cut(self.one)
        self.autopilot.chat_is("acme", self.yes, "")
        self.clock.now += HOUR
        self.agent.begin()
        self.assertIn(autopilot.BEFORE_THIS.format(at="Thursday 2026-12-24 13:46") + "\n\n"
                      + YES_GONE, self.text())


class WhatItTook(CutCase):
    def test_its_first_go_counts_for_the_task_in_a_chat_of_several(self):
        self.autopilot.chat_of = lambda pilot, db, job, task: (
            db.execute("SELECT * FROM autopilot_chats").fetchone() or pilot.new_chat(db, job))

        def took(tokens):
            self.clock.now += 60
            wrote = line(**{"at": self.clock.now, "chat": "local-0001", "new": tokens,
                            "written": 0, "cached": 0, "output": 0})
            lie(self.root, json.dumps(wrote).encode(), wrote["id"])
            self.assertEqual(self.store.usage.take(self.root), 0)
        start, found = int(self.clock.now), {}
        for goes in ((7,), (200, 3)):
            task, _ = self.hand()
            one = self.begins()
            for tokens in goes[:-1]:
                took(tokens)
                self.cut(one)
                self.assertEqual(self.used(start), {**found, task: tokens}, "while it waits")
                one = self.goes_on()
            took(goes[-1])
            self.agent.end(one)
            self.clock.now += 1
            found[task] = sum(goes)
        self.assertEqual(self.used(start), found)

    def used(self, start):
        answer = self.store.usage.asked("acme", [start, int(self.clock.now) + 1], self.root)
        [worked] = [entry["worked"] for entry in answer["what"] if "worked" in entry]
        return {one["task"]: one["new"] for one in worked}


if __name__ == "__main__":
    unittest.main()
