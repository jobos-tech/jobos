"""What a person is told, before a stretch of a job is deleted, of what agents have read of it. The
deletion does not reach that any more (`Reads.of`, `reads_cli.out_of_reach`)."""

import json
import time
import unittest
from unittest import mock

from jobos import ring
from jobos.client import cli as client_cli
from jobos.client import describe
from jobos.server import reads_api, reads_cli
from jobos.server.deletion import DeletionError
from tests.care_records_case import P, T0, Case
from tests.test_care_records_commands import STAYS, CommandCase, Keyboard

REST = "what a person has saved or copied and what a package keeps for itself is out of reach."
STAY = f"That, {REST} The lines about it stay in the list of what agents have read."


class Lines:
    """A job of which one recording goes, from `T0` on, and a list of what was read."""

    def recorded(self):
        self.laptop = self.paired()
        for start in (T0, T0 + P):
            self.deliver(self.laptop, start, start + P - 1)

    def left(self, agent, what, first=None, last=None):
        self.store.reads.leave("acme", agent, what, first, last, None)
        self.store.reads.write()


class ThePlan(Lines, Case):
    def setUp(self):
        super().setUp()
        self.recorded()

    def read(self, first, last):
        return self.plan(first, last)["plan"]["read"]

    def test_it_counts_what_was_read_of_the_recordings_that_go(self):
        """They go whole, so they can begin before the stretch that was asked for and end after
        it."""
        self.assertEqual(self.read(T0 + 60, T0 + 90), {"reads": 0, "searches": 0, "agents": []})
        self.left("Claude Code", "picture", T0 + 3, T0 + 3)
        self.left("Hermes", "words", T0 + 120, T0 + 180)
        self.left("Hermes", "words", T0 + P, T0 + 2 * P)
        self.left("Codex", "search")
        self.assertEqual(self.read(T0 + 60, T0 + 90),
                         {"reads": 2, "searches": 1, "agents": ["Claude Code", "Hermes"]})
        self.assertEqual(self.read(T0 + 60, T0 + P + 5)["reads"], 3)

    def test_a_sound_that_goes_on_after_the_pictures_counts_to_its_own_end(self):
        self.deliver(self.laptop, T0 + 3 * P, T0 + 4 * P - 1, ring.AUDIO)
        self.deliver(self.laptop, T0 + 3 * P, T0 + 3 * P + 60)
        self.left("Hermes", "said", T0 + 3 * P + 100, T0 + 3 * P + 200)
        self.assertEqual(self.read(T0 + 3 * P, T0 + 3 * P + 10)["reads"], 1)

    def test_where_nothing_was_recorded_it_counts_what_was_read_of_the_time_that_was_asked(self):
        self.left("Hermes", "words", T0 - 5 * P, T0 - 4 * P)
        self.assertEqual(self.read(T0 - 5 * P, T0 - 4 * P)["reads"], 1)
        self.assertEqual(self.read(T0 - 4 * P, T0 - 3 * P)["reads"], 0)

    def test_a_plan_that_is_given_because_more_would_go_counts_as_well(self):
        self.left("Hermes", "said", T0, T0 + 60)
        with self.assertRaises(DeletionError) as refused:
            self.deletions.by_owner("acme", {"from": T0, "to": T0 + 60,
                                             "within": {"from": T0, "to": T0 + 60}})
        self.assertEqual(refused.exception.code, "changed")
        self.assertEqual(refused.exception.more["plan"]["read"]["agents"], ["Hermes"])

    def test_the_lines_stay_when_what_was_read_is_gone(self):
        self.left("Hermes", "words", T0, T0 + 60)
        self.delete(T0, T0 + 60)
        self.assertEqual(self.names(self.laptop), [ring.segment_name(ring.VIDEO, T0 + P)])
        self.assertEqual(self.read(T0, T0 + 60)["reads"], 1)


class WhatAComputerIsAnswered(Lines, Case):
    """A recorded computer that has some of its own time deleted is told in a number how many agents
    have read some of it, and never which."""

    def setUp(self):
        super().setUp()
        self.recorded()

    def test_it_counts_the_agents_and_not_what_they_read(self):
        """A search is over days, and read nothing of this time."""
        self.left("Claude Code", "picture", T0 + 3, T0 + 3)
        self.left("Claude Code", "words", T0 + 60, T0 + 90)
        self.left("Hermes", "words", T0 + 120, T0 + 180)
        self.left("Cursor", "words", T0 + P, T0 + P + 60)
        self.left("Codex", "search")
        answer = self.asks(self.laptop, T0 + 60, T0 + 90, "0" * 32)
        self.assertEqual(answer["read_by"], 2)
        for name in ("Claude", "Hermes", "agents"):
            self.assertNotIn(name, json.dumps(answer))
        self.assertEqual({**self.asks(self.laptop, T0 + 60, T0 + 90, "0" * 32), "read_by": 2},
                         answer, "a request that is made again is not told it")

    def test_one_that_came_twice_at_the_same_moment_is_answered_without_it(self):
        """The second one finds that the deletion is made only once it may begin."""
        self.left("Hermes", "words", T0, T0 + 60)
        first = self.asks(self.laptop, T0, T0 + 10, "0" * 32)
        made = self.deletions._asked_before(self.laptop, "0" * 32)
        with mock.patch.object(self.deletions, "_asked_before", side_effect=[None, made]):
            again = self.asks(self.laptop, T0, T0 + 10, "0" * 32)
        self.assertEqual({**again, "read_by": 1}, first)

    def test_where_nobody_read_it_nothing_is_said_of_them(self):
        self.left("Hermes", "words", T0 + P, T0 + P + 60)
        self.left("Codex", "search")
        self.assertNotIn("read_by", self.asks(self.laptop, T0 + 60, T0 + 90))


class AtARecordedComputer(unittest.TestCase):
    """What `jobos client delete` prints of the server's answer."""

    def said(self, first, last, **counts):
        """What stands behind the times that were deleted."""
        said = client_cli._what_went_there({"removed": {"from": first, "to": last},
                                            "recordings": 1, **counts}, last, "acme")
        return said.partition(f"to {describe.moment(last, last)}")[2]

    def test_it_says_how_many_agents_read_it_and_where_that_is_listed(self):
        day = time.strftime("%Y-%m-%d", time.localtime(T0))
        lists = (f"on the server's computer `jobos server reads acme --of {day}` lists what was "
                 "read of that day.")
        for count, said in (
                (1, ". 1 agent has read some of that time, and no deletion reaches what it has "
                    f"kept of it: {lists}"),
                (3, ". 3 agents have read some of that time, and no deletion reaches what they "
                    f"have kept of it: {lists}"), (0, "."), (None, ".")):
            with self.subTest(count=count):
                self.assertEqual(self.said(T0, T0 + 299, read_by=count), said)
        self.assertEqual(self.said(T0, T0 + 299), ".", "an older server does not say it")

    def test_a_stretch_over_midnight_has_the_list_of_both_days(self):
        midnight = int(time.mktime((2026, 3, 15, 0, 0, 0, 0, 0, -1)))
        self.assertTrue(self.said(midnight - 300, midnight + 299, read_by=1).endswith(
            ": on the server's computer `jobos server reads acme --of 2026-03-14` and `jobos "
            "server reads acme --of 2026-03-15` list what was read of these days."))
        self.assertIn("--week 2026-03-14` lists",
                      self.said(midnight - 300, midnight + 299, titles_left=1))
        self.assertIn("--of 2026-03-14` lists", self.said(midnight - 300, midnight - 1, read_by=1))
        self.assertIn("--of 2026-03-15` lists", self.said(midnight, midnight + 299, read_by=1))

    def test_both_are_said_behind_what_went(self):
        said = self.said(T0, T0 + 299, work=1, titles_left=1, read_by=1, being_written=[
            {"from": T0, "to": T0 + 60}])
        places = [said.index(words) for words in (
            "; 1 piece of work loses the time", ". 1 title of", " 1 agent has", " A record of the")]
        self.assertEqual(places, sorted(places))


class TheSentence(unittest.TestCase):
    def test_it_says_who_read_it_how_often_and_where_that_went(self):
        for times, searches, agents, said in (
                (3, 0, ["Claude Code"],
                 "Claude Code has read this time 3 times; what it read went to the provider of its "
                 "model. "),
                (1, 2, ["codex-cli"],
                 "codex-cli has read this time once, and days that hold it were searched 2 times; "
                 "what it read went to the provider of its model. "),
                (5, 1, ["Claude Code", "Hermes"],
                 "Claude Code and Hermes have read this time 5 times, and days that hold it were "
                 "searched once; what they read went to the providers of their models. "),
                (1200, 0, ["A", "B", "C"],
                 "A, B and C have read this time 1,200 times; what they read went to the providers "
                 "of their models. "),
                (1, 0, [reads_api.NAMELESS],
                 "An agent over MCP has read this time once; what it read went to the provider of "
                 "its model. "),
                (2, 0, ["codex-cli", reads_api.NAMELESS],
                 "An agent over MCP and codex-cli have read this time 2 times; what they read went "
                 "to the providers of their models. "),
                (0, 2, [],
                 "Days that hold this time were searched 2 times, and what an agent finds goes to "
                 "the provider of its model. "),
                (1, 0, ["\x1b[31mred"],
                 "\\x1b[31mred has read this time once; what it read went to the provider of its "
                 "model. ")):
            with self.subTest(said=said):
                self.assertEqual(reads_cli.out_of_reach({
                    "reads": times, "searches": searches, "agents": agents}), said + STAY)

    def test_of_a_program_that_gives_no_name_it_does_not_say_where_its_reading_went(self):
        """It can be a script of the person's."""
        for agents, who in (([reads_api.UNNAMED], "A program that gives no name has"),
                            ([reads_api.UNNAMED, "z-agent"],
                             "z-agent and a program that gives no name have")):
            self.assertEqual(
                reads_cli.out_of_reach({"reads": 2, "searches": 0, "agents": agents}),
                f"{who} read this time 2 times; what an agent reads goes to the provider of its "
                f"model. {STAY}")

    def test_without_a_line_it_says_what_holds_anyway(self):
        """The list can have been cleared, and a server from before it does not say."""
        for read in ({"reads": 0, "searches": 0, "agents": []}, {}):
            self.assertEqual(reads_cli.out_of_reach(read),
                             f"What an agent or an AI provider has kept of an answer, {REST}")


class TheCommand(Lines, CommandCase):
    def test_it_stands_in_the_place_of_the_general_sentence(self):
        self.recorded()
        words = self.stretch(T0, T0 + 60)
        general = f"\n{STAYS}\n"
        self.assertIn(general, self.deletes(*words, keyboard=Keyboard("n"))[1])
        for _ in range(3):
            self.left("Claude Code", "words", T0, T0 + 60)
        out = self.deletes(*words, keyboard=Keyboard("n"))[1]
        self.assertNotIn("has kept of an answer", out)
        self.assertIn("\nClaude Code has read this time 3 times; what it read went to the provider "
                      f"of its model. {STAY}{STAYS.partition(REST)[2]}\n", out)

    def test_a_server_from_before_the_list_gets_the_general_sentence(self):
        """It runs on after an update, and its plan does not say who read of the time."""
        self.recorded()
        whole = self.deletions.by_owner

        def older(*given):
            answer = whole(*given)
            del answer["plan"]["read"]
            return answer

        with mock.patch.object(self.deletions, "by_owner", older):
            out = self.deletes(*self.stretch(T0, T0 + 60), keyboard=Keyboard("n"))[1]
        self.assertIn(f"\n{STAYS}\n", out)


if __name__ == "__main__":
    unittest.main()
