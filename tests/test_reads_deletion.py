"""What a person is told, before a stretch of a job is deleted, of what agents have read of it. The
deletion does not reach that any more (`Reads.of`, `reads_cli.out_of_reach`)."""

import unittest
from unittest import mock

from jobos import ring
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
