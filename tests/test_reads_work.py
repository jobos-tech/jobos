"""What a person is told of an agent that was given what the days of a job went to
(`jobos.server.reads_api`): the day or the days, beside the server that has the invented Tuesday."""

import time
import unittest

from jobos.server import reads
from tests import work_plugin_case
from tests.work_case import at
from tests.work_plugin_case import OTHER, PASS

DAY = 86400
MIDNIGHT = at("00:00")


class Told(work_plugin_case.Case):
    def lines(self) -> list[tuple]:
        """The lines that were left since this was last asked: the word, and from when to when. A
        line is left behind its answer, so the server is asked for something else first."""
        self.said("jobos_said", words="yard")
        for _ in range(3000):
            self.store.reads.write()
            found = [(row["agent"], row["what"], row["first"], row["last"], row["client"])
                     for row in self.store._all("SELECT * FROM reads ORDER BY number", ())]
            if found and found[-1][1] == "search_said":
                self.store.reads.clear("acme", "command")
                self.assertEqual({agent for agent, *_ in found}, {"Hermes"})
                return [tuple(line) for _, *line in found[:-1]]
            time.sleep(0.01)
        self.fail("the server wrote nothing down")

    def test_a_day(self):
        self.work()
        self.assertEqual(self.lines(), [("work", MIDNIGHT, MIDNIGHT + DAY, None)])

    def test_several_days(self):
        self.with_names()
        self.work(days=5)
        self.assertEqual(self.lines(), [("work", MIDNIGHT - 4 * DAY, MIDNIGHT + DAY, None)])

    def test_a_piece_has_the_days_from_its_first_to_its_last(self):
        self.with_names()
        self.work(piece="11")
        self.assertEqual(self.lines(), [("work", MIDNIGHT - 7 * DAY, MIDNIGHT + DAY, None)])

    def test_where_several_pieces_fit_it_has_the_days_that_are_named(self):
        self.piece("Mail of the winter", "-9 10:00 10:20")
        self.piece("Mail of the spring", "-4 10:00 10:20")
        self.work(piece="mail")
        self.assertEqual(self.lines(), [("work", MIDNIGHT - 9 * DAY, MIDNIGHT - 3 * DAY, None)])

    def test_an_answer_that_holds_nothing_leaves_no_line(self):
        self.now += 9 * DAY
        self.work()
        self.work(days=3)
        self.work(piece="gardening")
        self.work(piece="41")
        self.assertEqual(self.lines(), [])

    def test_a_pass_that_leaves_the_step_out_has_read_nothing(self):
        self.work(PASS)
        self.assertEqual(self.lines(), [])

    def test_the_names_are_no_reading_where_the_day_was_given_before(self):
        self.work()
        self.lines()
        self.name({"stretches": ["09:02"], "title": "Booking rules"})
        self.assertEqual(self.lines(), [])
        self.name({"stretches": ["10:09"], "title": "Review"}, chat="another")
        self.assertEqual(self.lines(), [("work", MIDNIGHT, MIDNIGHT + DAY, None)])

    def test_a_run_from_which_no_name_is_taken_was_given_nothing(self):
        self.name({"stretches": ["09:02"], "title": "Booking rules"}, run=OTHER)
        self.assertEqual(self.lines(), [])

    def test_the_sentences_for_the_person(self):
        self.with_names()
        for _ in range(2):
            self.work()
        self.work(days=5)
        self.said("jobos_said", words="yard")
        self.lines_are_written(4)
        told = self.store.reads.asked("acme", [MIDNIGHT, MIDNIGHT + DAY])
        self.assertEqual(told["agents"][0]["said"],
                         "what the time went to 3 times and 1 search of the meetings")
        [_, several, one] = told["days"][0]["lines"]
        self.assertEqual((several["said"], several["form"]), ("what the time went to, {}", "days"))
        self.assertEqual(one["said"], "what the time went to, {}, 2 times")
        self.assertEqual(self.store.reads.of("acme", at("10:00"), at("10:10")),
                         {"reads": 3, "searches": 1, "agents": ["Hermes"]},
                         "a deletion of that time names the agent")

    def lines_are_written(self, number: int) -> None:
        for _ in range(3000):
            self.store.reads.write()
            if len(self.store._all("SELECT 1 FROM reads", ())) >= number:
                return
            time.sleep(0.01)
        self.fail("the server wrote nothing down")


class Words(unittest.TestCase):
    def test_what_the_time_went_to_is_something_out_of_that_time(self):
        self.assertIn("work", reads.READINGS)
        self.assertEqual([what for what in reads.WHAT if what in reads.READINGS],
                         list(reads.READINGS), "in the order in which a day's sum has them")


if __name__ == "__main__":
    unittest.main()
