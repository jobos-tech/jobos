"""The log of the autopilot of a job: what a person reads of it in a terminal, how long it is kept,
and where they are told what JobOS did not let their agent do (`jobos.server.autopilot`)."""

import json
import unittest
from unittest import mock

from jobos.server.autopilot import LOG, LOG_DAYS
from tests.autopilot_case import DONE, HOUR
from tests.test_autopilot_command import CommandCase
from tests.waking_case import WakingCase

DAY = 24 * HOUR


class InATerminal(CommandCase):
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.first, self.turn_ = self.hand(outcome=DONE)
        [one] = self.agent.begin()
        self.clock.now += 2 * HOUR
        self.agent.end(one)
        self.second, _ = self.hand()

    def test_each_line_says_when_which_task_and_why_the_newest_first(self):
        self.autopilot.rest("acme", "no_credit")
        self.assertEqual(self.says("acme", "log"), f"""\
2026-12-24 15:46          Held back: the plan or the credit of your agent's model is used up.
2026-12-24 15:46  task {self.second}  Handed over: you asked for it.
2026-12-24 15:46  task {self.first}  Came back: it is done.
2026-12-24 13:46  task {self.first}  Given to a chat: turn {self.turn_} works it in chat 1.
2026-12-24 13:46  task {self.first}  Handed over: you asked for it.
2026-12-24 13:46          Switched on: you set it with a command.
Times are acme's clock, UTC.
""")

    def test_of_one_task_and_since_so_long_ago(self):
        self.assertEqual(self.says("acme", "log", "--task", self.second), f"""\
2026-12-24 15:46  task {self.second}  Handed over: you asked for it.
Times are acme's clock, UTC.
""")
        for since, lines in (("2h", 6), ("119m", 3), ("120m", 6), ("1d", 6), ("30s", 3)):
            with self.subTest(since=since):
                self.assertEqual(self.says("acme", "log", "--since", since).count("\n"), lines)
        said = self.says("acme", "log", "--since", "1h", "--task", self.first)
        self.assertEqual(said.count("\n"), 2)

    def test_where_there_is_nothing_it_says_so(self):
        self.assertEqual(self.says("globex", "log"), "The log of globex has no line yet.\n")
        self.clock.now += DAY
        self.assertEqual(self.says("acme", "log", "--since", "1h"),
                         "The log of acme has no such line.\n")
        self.assertEqual(self.says("acme", "log", "--task", self.task()),
                         "The log of acme has no such line.\n")

    def test_what_it_cannot_take_is_refused(self):
        for since in ("2", "d", "two days", "-1d", "1w", "0h"):
            self.assertIn(f"argument --since: {since!r} is no time such as 30m, 12h or 2d",
                          self.fails("acme", "log", f"--since={since}", status=2))
        self.assertIn("invalid int value", self.fails("acme", "log", "--task", "first", status=2))
        self.assertIn("this job has no task of that number",
                      self.fails("acme", "log", "--task", 99))
        self.assertIn("no job called initech", self.fails("initech", "log"))

    def test_it_has_the_newest_fifty_and_all_of_a_stretch(self):
        for number in range(60):
            self.autopilot.say("acme", self.clock.now, "held", None, f"reason {number}")
        lines = self.says("acme", "log").splitlines()
        self.assertEqual((len(lines), lines[0][-10:]), (51, "reason 59."))
        self.assertEqual(self.says("acme", "log", "--since", "1h").count("reason"), 60)

    def test_it_is_for_a_program_as_well(self):
        lines = json.loads(self.says("acme", "log", "--json", "--task", self.first))
        self.assertEqual([(line["what"], line["task"], line["turn"], line["says"])
                          for line in lines], [
            ("came_back", self.first, self.turn_, "Came back: it is done."),
            ("given", self.first, self.turn_,
             f"Given to a chat: turn {self.turn_} works it in chat 1."),
            ("handed_over", self.first, self.turn_, "Handed over: you asked for it.")])


class Kept(WakingCase):
    def test_a_line_goes_after_ninety_days(self):
        self.assertEqual(LOG_DAYS, 90)
        began = self.clock.now
        self.autopilot.say("acme", began + 1, "held", None, "it is one second younger")
        self.clock.now = began + 90 * DAY
        self.waking.look()
        self.assertEqual(self.logged(), [("on", None), ("held", None)])
        self.clock.now += 1
        self.waking.look()
        self.assertEqual(self.logged(), [("held", None)])

    def test_nothing_is_written_while_no_line_is_that_old(self):
        """The server looks every other second."""
        self.clock.now += 90 * DAY
        with mock.patch.object(self.store, "transaction", side_effect=AssertionError("it writes")):
            self.waking.look()


class NotLetThrough(CommandCase):
    SAYS = "use mail, which can reach somebody else or speak for you"

    def test_the_turn_says_what_jobos_did_not_let_it_do(self):
        _, turn = self.hand()
        other = self.hand()[1]
        self.agent.begin()
        for what in ("mail", "xurl", "mail"):
            self.assertFalse(self.autopilot.may_reach("acme", turn, what))
        told = {one["turn"]: one["details"] for one in self.autopilot.told("acme")["working"]}
        self.assertEqual(told, {other: [], turn: [{
            "about": "JobOS did not let it do this without your yes",
            "words": [self.SAYS, self.SAYS.replace("mail", "xurl")]}]})
        self.assertIn(f"""\
    JobOS did not let it do this without your yes:
        {self.SAYS}
        {self.SAYS.replace("mail", "xurl")}
""", self.says("acme"))
        self.assertIn(f"JobOS did not let your agent do this without your yes: {self.SAYS}.\n",
                      self.says("acme", "log"))

    def test_every_word_of_the_log_has_a_sentence_with_its_reason(self):
        for word, says in LOG.items():
            self.assertEqual(says.count("{why}"), 1, word)


if __name__ == "__main__":
    unittest.main()
