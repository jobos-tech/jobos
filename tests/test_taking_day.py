"""How many tasks the autopilot takes by itself in a day (`jobos.server.taking`), by the clock of
the job, and what does not count."""

import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos.server import autopilot, clock
from jobos.server.autopilot import AT_ONCE
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS
from tests.clock_case import NOBODYS_ZONE
from tests.looks_case import DAY
from tests.taking_case import TakingCase

NEXT = datetime(2026, 12, 25, tzinfo=timezone.utc).timestamp()
"""The first second of the day after that of the tests."""

FULL = "it has taken the 2 tasks of today by itself"


class DayCase(TakingCase):
    A_DAY = 2

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.taking.set("acme", a_day=self.A_DAY)

    def works(self):
        """Have the agent do all that begins, until nothing begins. -> those tasks."""
        found = []
        while begun := self.runs():
            found += begun
            for task in begun:
                self.ends(task)
        return found

    def held(self):
        """What the log says of what is held back, the oldest first."""
        return [line["says"] for line in reversed(self.autopilot.log("acme", 1000))
                if line["what"] == "held"]


class TheNumber(DayCase):
    def test_the_rest_waits_for_the_next_day(self):
        tasks = [self.looked() for _ in range(5)]
        self.assertEqual(self.works(), tasks[:2])
        self.assertEqual([self.state(task) for task in tasks], ["closed"] * 2 + ["yours"] * 3)
        self.clock.now = NEXT - 1
        self.assertEqual(self.works(), [])
        self.clock.now = NEXT
        self.assertEqual(self.works(), tasks[2:4])
        self.clock.now = NEXT + DAY
        self.assertEqual(self.works(), tasks[4:])

    def test_it_is_ten_at_first(self):
        self.assertEqual(self.taking.settings("globex")["a_day"], 10)
        self.assertEqual(self.taking.told("globex")["day"], {"taken": 0, "of": 10})

    def test_a_place_that_is_left_is_for_the_next_one_that_can_be_taken(self):
        """Three places are free and one of today is left, so two of them go to another job."""
        self.taking.set("acme", a_day=1)
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.taking.set("globex", "by-itself")
        self.later(1)
        ours = [self.due("acme", urgency="high") for _ in range(AT_ONCE)]
        theirs = [self.due("globex") for _ in range(AT_ONCE)]
        self.assertEqual(len(self.taking.take()), AT_ONCE)
        self.assertEqual([self.state(task) for task in ours], ["working", "yours", "yours"])
        self.assertEqual([self.state(task, "globex") for task in theirs],
                         ["working", "working", "yours"])
        self.assertEqual(self.taking.told("globex")["day"], {"taken": 2, "of": 10})

    def test_what_they_give_to_it_counts_for_nothing_and_is_not_held_back(self):
        handed, first, asks = self.looked(), self.looked(agent="no"), self.looked(agent="no")
        self.autopilot.hand_over("acme", handed, None, "page")
        self.agent.will(asks, {"outcome": "needs", "question": "Which of the two?"})
        self.autopilot.hand_over("acme", asks, None, "bot")
        self.works()
        self.assertEqual(self.taking.told("acme")["day"], {"taken": 0, "of": 2})
        taken = [self.looked() for _ in range(3)]
        self.assertEqual(self.works(), taken[:2])
        self.assertEqual(self.taking.told("acme")["day"], {"taken": 2, "of": 2})
        self.taking.first("acme", first, "page")
        [turn] = self.shown("needs")
        self.agent.will(asks, DONE)
        self.autopilot.answer("acme", turn, "The first.", "page")
        self.assertEqual(self.works(), [first, asks])
        self.taking.first("acme", taken[2], "page")
        self.assertEqual(self.works(), [taken[2]])
        self.assertEqual(self.taking.told("acme")["day"], {"taken": 2, "of": 2})

    def taken(self):
        """How many of today are taken, as it is shown."""
        return self.taking.told("acme")["day"]["taken"]

    def test_what_was_taken_counts_whatever_came_of_it(self):
        tasks = [self.looked() for _ in range(3)]
        self.agent.will(tasks[0], {"outcome": "not_mine", "reason": "It takes a key."})
        self.assertEqual(self.works(), tasks[:2])

    def test_what_is_to_begin_still_counts_and_what_never_began_does_not(self):
        tasks = [self.looked() for _ in range(3)]
        [first, _] = self.taking.take()
        self.assertEqual((self.taking.take(), self.taken()), ([], 2))
        self.autopilot.stop("acme", first, "page")
        self.assertEqual(self.taken(), 1)
        self.assertEqual(self.works(), tasks[1:])

    def test_a_message_that_goes_on_in_a_turn_of_another_task_counts_once(self):
        """Its own turn is over and never began, and the other task gets one of the same way."""
        other = self.looked(agent="no")
        self.looked()
        [turn] = self.taking.take()
        with self.store.transaction() as db:
            self.autopilot._over(db, self.turn(turn), "stopped", self.clock.now, settled=True)
            self.autopilot.hand_over("acme", other, None, self.turn(turn)["way"], db=db)
        self.assertEqual((self.runs(), self.taken()), ([other], 1))

    def test_what_was_cut_off_counts_for_the_day_on_which_it_began(self):
        task = self.looked()
        self.runs()
        self.ends(task, how="failed", fault="no_credit")
        self.assertEqual(self.taken(), 1)
        self.clock.now = NEXT
        self.assertEqual((self.taken(), self.runs(), self.taken()), (0, [task], 0))

    def test_the_day_is_that_of_the_clock_of_the_job(self):
        """Twelve hours behind UTC the day has just begun, and it ends at noon by UTC."""
        if not clock.by_zone("acme", NOBODYS_ZONE).known:
            self.skipTest("this computer knows no time zones")
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        tasks = [self.looked() for _ in range(3)]
        self.assertEqual(self.works(), tasks[:2])
        self.assertEqual(self.taking.told("acme")["waits"][0]["until"], NEXT + 12 * HOUR)
        self.clock.now = NEXT + 12 * HOUR - 1
        self.assertEqual(self.works(), [])
        self.clock.now += 1
        self.assertEqual(self.works(), tasks[2:])

    def test_another_number_holds_from_now_on(self):
        tasks = [self.looked() for _ in range(4)]
        self.works()
        self.taking.set("acme", a_day=3)
        self.assertEqual(self.works(), tasks[2:3])
        self.taking.set("acme", a_day=1)
        self.assertEqual((self.works(), self.taking.told("acme")["day"]),
                         ([], {"taken": 3, "of": 1}))

    def test_it_is_a_whole_number_from_1_to_50(self):
        for number in (0, 51, -1, "5", 2.5, True):
            with self.subTest(number=number):
                no = self.refuses(400, "bad_request", self.taking.set, "acme", a_day=number)
                self.assertIn("1 to 50", str(no))
        for number in (1, 50):
            self.assertEqual(self.taking.set("acme", a_day=number)["a_day"], number)

    def test_to_set_it_begins_nothing_anew_and_is_on_record(self):
        task = self.looked()
        self.later(1)
        before = self.taking.settings("acme")
        for _ in range(2):
            self.assertEqual(self.taking.set("acme", a_day=7), before | {"a_day": 7})
        self.assertEqual(self.runs(), [task])
        self.taking.set("acme", "handed-over")
        self.assertEqual(self.taking.settings("acme")["a_day"], 7)
        self.assertEqual([line["name"] for line in self.store.changes.listed("acme")
                          if "a day" in line["name"]][:2],
                         ["how many tasks the autopilot takes in a day to 7",
                          "how many tasks the autopilot takes in a day to 2"])


class ToldOfIt(DayCase):
    def test_what_waits_for_the_next_day_says_so(self):
        tasks = [self.looked() for _ in range(3)]
        self.assertEqual([one["held"] for one in self.taking.told("acme")["waits"]], [""] * 3)
        self.works()
        [one] = self.taking.told("acme")["waits"]
        self.assertEqual((one["task"], one["held"], one["until"], one["says"]), (
            tasks[2], FULL, NEXT, f"It waits since {{at}}: {FULL}."))
        handed = self.looked()
        self.autopilot.hand_over("acme", handed, None, "page")
        self.assertEqual([(one["task"], one["held"]) for one in self.taking.told("acme")["waits"]],
                         [(handed, ""), (tasks[2], FULL)])

    def test_the_log_says_it_once_a_day_with_how_many_wait(self):
        for _ in range(2):
            self.looked()
        self.works()
        self.assertEqual(self.held(), [], "nothing waits yet")
        self.looked(), self.looked()
        self.taking.take()
        self.looked()
        self.later(HOUR)
        self.taking.take()
        self.assertEqual(self.held(), [f"Held back: {FULL}, and 2 wait for tomorrow."])
        self.clock.now = NEXT
        self.works()
        self.assertEqual(self.held()[1:], [f"Held back: {FULL}, and 1 waits for tomorrow."])
        self.clock.now = NEXT + DAY
        self.due()
        self.works()
        self.assertEqual(len(self.held()), 2, "nothing waits on the third day")
        self.due()
        self.taking.take()
        self.assertEqual(len(self.held()), 3)

    def test_what_is_held_back_rises_no_step(self):
        self.taking.set("acme", a_day=1)
        self.looked(), self.looked(urgency="low")
        self.works()
        self.later(2 * HOUR)
        self.assertEqual(self.taking.told("acme")["waits"][0]["urgency"], "low")

    def takes_nothing(self):
        """That a look finds nothing to take, and begins no write: the server looks every other
        second."""
        with mock.patch.object(self.store, "transaction", side_effect=AssertionError("it writes")):
            self.assertEqual(self.taking.take(), [])

    def test_nothing_is_written_while_there_is_nothing_to_take(self):
        self.takes_nothing()
        self.looked(), self.looked(), self.looked()
        self.works()
        self.taking.take()
        self.takes_nothing()

    def test_nor_while_there_is_no_place_or_nobody_to_ask(self):
        self.taking.set("acme", a_day=50)
        self.looked()
        self.autopilot.rest("acme", "no_credit")
        self.takes_nothing()
        self.autopilot.rest("acme", None)
        self.assertEqual(len(self.runs()), 1)
        for _ in range(AT_ONCE):
            self.looked()
        self.assertEqual(len(self.runs()), AT_ONCE - 1)
        self.takes_nothing()


class Ten(DayCase):
    A_DAY = 10

    def test_ten_are_taken_and_the_eleventh_is_not(self):
        tasks = [self.looked() for _ in range(11)]
        with mock.patch.object(autopilot, "AT_ONCE", 20):
            self.assertEqual(self.works(), tasks[:10])


if __name__ == "__main__":
    unittest.main()
