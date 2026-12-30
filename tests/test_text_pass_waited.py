"""The words of a recording for which somebody waits (`jobos.server.text_pass.Pass.wait_for`): it is
read before every other one and without a rest, and the rest is taken afterward. And the reading
begins as soon as a recording has arrived (`Pass.wake`).
"""

import threading
import unittest
from unittest import mock

from jobos.server import text_pass
from tests import test_text_child as child
from tests.care_records_case import WAIT, Doing
from tests.text_pass_case import Reading, line

PROBE = child.PROBE
ONE = ((0, 0, 10000, 1),)


class WithoutARest(child.Case):
    """The process that reads, while the file `hurry` lies beside its task."""

    def hurry(self):
        (self.work / text_pass.HURRY).write_bytes(b"")

    def test_it_reads_on_at_once_and_owes_the_rest_of_every_stage(self):
        self.takes = {"out": 1, PROBE: 2, 30000: 4, 20000: 8, 5000: 16}
        self.hurry()
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.clock.slept, [])
        self.assertEqual(self.ended(), {"owes": 3 * (1 + 2 + 4 + 8 + 16), "broken": None,
                                        "failure": None})
        self.assertEqual(sorted(self.states()), [5000, 20000, 30000])

    def test_it_owes_ten_minutes_at_the_most(self):
        self.takes = {30000: 150, 20000: 8 * 3600, 5000: 100}
        self.hurry()
        self.go()
        self.assertEqual(self.ended()["owes"], 600)

    def test_a_rest_that_it_is_in_ends_with_the_next_second(self):
        self.takes = {30000: 10, 20000: 1}
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: (sleep(seconds),
                                            self.hurry() if len(self.clock.slept) == 4 else None)
        self.go()
        self.assertEqual(len(self.clock.slept), 4)
        self.assertEqual(self.given, [PROBE, 30000, 20000, 5000])
        self.assertEqual(self.ended()["owes"], 26 + 3)

    def test_once_nobody_waits_any_more_it_rests_for_all_that_it_owes(self):
        self.takes = {30000: 2, 20000: 3, 5000: 1}
        self.hurry()

        def lines(at):
            if at == 20000:
                (self.work / text_pass.HURRY).unlink()
            return [line("read")]

        self.lines = lines
        self.go()
        self.assertEqual(sum(self.clock.slept), 6 + 9)
        self.assertEqual(self.ended()["owes"], 3)

    def test_it_ends_all_the_same_where_the_server_has_enough(self):
        self.takes = {30000: 2}
        self.hurry()
        self.lines = lambda at: (self.work / "enough").write_bytes(b"") and [] or []
        self.go()
        self.assertEqual(self.given, [PROBE, 30000])
        self.assertEqual(self.ended()["owes"], 6)

    def test_no_rest_is_noted_that_is_not_taken(self):
        noted, real = [], text_pass.files.write_json

        def write(path, value):
            noted.append(value.get("stage"))
            real(path, value)

        self.takes = {"out": 1, PROBE: 2, 30000: 4}
        self.hurry()
        with mock.patch.object(text_pass.files, "write_json", write):
            self.go()
        self.assertEqual([stage for stage in noted if stage],
                         ["pictures", "engine", "picture", "picture", "picture"])


class AnArrival(Reading):
    def test_its_reading_begins_with_the_next_look(self):
        self.looks()
        self.recorded(0)
        self.looks(3)
        self.assertEqual(self.started, [], "twenty seconds are not over")
        self.reading.wake()
        self.looks()
        self.assertEqual(len(self.started), 1)

    def test_one_wake_is_for_one_look(self):
        self.reading.wake()
        self.looks()
        self.recorded(0)
        self.looks(5)
        self.assertEqual(self.started, [])

    def test_the_rest_that_is_owed_is_taken(self):
        self.recorded(0)
        self.looks()
        self.child.reads((0, "read"), chosen=ONE)
        self.child.is_done(owes=40)
        self.looks()
        self.recorded(1)
        self.reading.wake()
        self.looks(19)
        self.assertEqual(len(self.started), 1)
        self.looks(1)
        self.assertEqual(len(self.started), 2)

    def test_nor_is_a_reading_that_failed_tried_again_before_its_time(self):
        self.recorded(0)
        self.looks()
        self.child.is_done(broken="It is broken.")
        self.looks()
        self.recorded(1)
        self.reading.wake()
        self.looks(20)
        self.assertEqual(len(self.started), 1)

    def test_a_second_go_gives_way_to_it_at_once(self):
        self.recorded(0)
        self.looks()
        self.child.reads((0, "read"), chosen=((0, 0, 10000, 1), (10000, 10000, 20000, 2)))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.child.task["go"], 2)
        self.recorded(1)
        self.looks()
        self.assertFalse((self.work / "enough").exists())
        self.reading.wake()
        self.looks()
        self.assertTrue((self.work / "enough").exists())

    def test_the_thread_looks_at_once_and_ends_at_once(self):
        """However long it would have waited for its next look."""
        looked, stop = threading.Semaphore(0), threading.Event()
        self.reading.look = looked.release
        with mock.patch.object(text_pass, "LOOK", 3600):
            running = Doing(self.reading.run, stop)
            self.assertTrue(looked.acquire(timeout=WAIT))
            self.reading.wake()
            self.assertTrue(looked.acquire(timeout=WAIT))
            self.assertFalse(looked.acquire(timeout=0.2), "once")
            stop.set()
            self.assertTrue(running.ended())
        for thread in threading.enumerate():
            if thread.name == "jobos-text-end":
                thread.join(WAIT)
                self.assertFalse(thread.is_alive())


class SomebodyWaits(Reading):
    def setUp(self):
        super().setUp()
        self.who = object()

    def hurries(self) -> bool:
        return (self.work / text_pass.HURRY).exists()

    def enough(self) -> bool:
        return (self.work / "enough").exists()

    def waits_for(self, *names, client=None, who=None):
        self.reading.wait_for(who or self.who, {((client or self.studio).id, name)
                                                for name in names})

    def looks_soon(self, count: int) -> None:
        """So many looks while somebody waits."""
        for _ in range(count):
            self.reading.look()
            self.ticks.now += text_pass.SOON

    def goes(self, *read, owes: float = 0.0, chosen=ONE) -> None:
        """The process that runs reads the first picture, and its end is seen."""
        self.child.reads(*(read or ((0, "read"),)), chosen=chosen)
        self.child.is_done(owes=owes)
        self.looks()

    def test_the_process_for_it_is_told_from_its_start_on(self):
        self.waits_for(self.recorded(0))
        self.looks()
        self.assertTrue(self.hurries())

    def test_one_that_runs_already_is_told_and_told_when_nobody_waits_any_more(self):
        name = self.recorded(0)
        self.looks()
        self.assertFalse(self.hurries())
        self.waits_for(name)
        self.looks()
        self.assertTrue(self.hurries())
        self.assertFalse(self.enough())
        other = object()
        self.waits_for(name, who=other)
        self.waits_for()
        self.looks()
        self.assertTrue(self.hurries(), "the other one still waits")
        self.waits_for(who=other)
        self.looks()
        self.assertFalse(self.hurries())
        self.assertIsNone(self.child.returncode)

    def test_the_rest_that_is_owed_does_not_come_before_it(self):
        self.recorded(0)
        self.looks()
        self.goes(owes=100)
        self.waits_for(self.recorded(1))
        self.looks()
        self.assertEqual(len(self.started), 2)

    def test_but_before_every_other_one(self):
        self.recorded(0)
        self.recorded(1)
        self.looks()
        self.goes(owes=100)
        self.waits_for("v-20260314T120000.mkv")     # which is not there any more
        self.looks(45)
        self.assertEqual(len(self.started), 1)
        self.looks(5)
        self.assertEqual(len(self.started), 2)

    def test_nor_is_its_second_go_begun_without_a_rest(self):
        name = self.recorded(0)
        self.waits_for(name)
        self.looks()
        self.goes(owes=100, chosen=((0, 0, 10000, 1), (10000, 10000, 20000, 2)))
        self.looks(45)
        self.assertEqual(self.begun(), [(name, 1)])
        self.waits_for()
        self.looks(5)
        self.assertEqual(self.begun(), [(name, 1), (name, 2)])
        self.waits_for(name)
        self.looks()
        self.assertFalse(self.hurries(), "whoever waits has what the first one read")

    def test_it_goes_before_a_newer_one(self):
        other = self.paired("laptop")
        name = self.recorded(0)
        newer = self.recorded(1, client=other)
        self.waits_for(name)
        self.looks()
        self.goes()
        self.waits_for()
        self.looks()
        self.assertEqual(self.begun(), [(name, 1), (newer, 1)])

    def test_of_two_the_newer_one_goes_first(self):
        names = [self.recorded(0), self.recorded(1)]
        self.recorded(2)
        self.waits_for(*names)
        self.looks()
        self.goes()
        self.assertEqual([name for name, _go in self.begun()], names[::-1])
        self.assertTrue(self.hurries(), "the second process is told as the first one was")

    def test_while_a_rest_is_owed_the_records_are_asked_for_nothing(self):
        self.recorded(0)
        self.looks()
        self.goes(owes=100)
        self.recorded(1)
        with mock.patch.object(self.reading.texts, "due", side_effect=AssertionError):
            self.looks(40)
        self.looks(10)
        self.assertEqual(len(self.started), 2)

    def test_a_first_go_at_another_one_gives_way_after_its_picture(self):
        name, newer = self.recorded(0), self.recorded(1)
        self.looks()
        self.assertEqual(self.begun(), [(newer, 1)])
        self.waits_for(name)
        self.looks()
        self.assertTrue(self.enough())
        self.assertFalse(self.hurries())
        self.assertIsNone(self.child.returncode)
        self.child.reads((0, "read"))
        self.child.is_done(owes=9)
        self.looks()
        self.assertEqual(self.begun(), [(newer, 1), (name, 1)])

    def test_what_is_left_of_a_rest_is_taken_with_the_next_one(self):
        self.recorded(0)
        self.looks()
        self.goes(owes=100)                         # until 100 s from now, less this look
        self.waits_for(self.recorded(1))
        self.looks()
        self.goes(owes=30)
        self.waits_for()
        self.recorded(2)
        since = self.ticks.now
        while len(self.started) == 2:
            self.looks()
            self.assertLess(self.ticks.now - since, 2000)
        self.assertAlmostEqual(self.ticks.now - since, 130, delta=3 * text_pass.LOOK)

    def test_a_rest_does_not_pass_while_another_recording_is_read(self):
        """The reading takes its share of the processor then as well."""
        self.recorded(0)
        self.looks()
        self.goes(owes=100)
        self.waits_for(self.recorded(1))
        self.looks()
        self.looks(30)                              # a minute
        self.goes(owes=180)
        self.waits_for()
        self.recorded(2)
        since = self.ticks.now
        while len(self.started) == 2:
            self.looks()
            self.assertLess(self.ticks.now - since, 2000)
        self.assertAlmostEqual(self.ticks.now - since, 280, delta=3 * text_pass.LOOK)

    def test_a_rest_that_is_over_is_not_owed_again(self):
        self.recorded(0)
        self.looks()
        self.goes(owes=100)
        self.waits_for(self.recorded(1))
        self.looks()                                # with nearly all of that left
        self.goes(owes=10)
        self.waits_for()
        for period, looks in ((2, 60), (3, 12)):
            self.recorded(period)
            self.looks(looks)
            self.assertEqual(len(self.started), period + 1)
            self.goes(owes=10)

    def test_a_rest_does_not_grow_past_ten_minutes(self):
        for period in range(4):
            self.waits_for(self.recorded(period))
            self.looks()
            self.goes(owes=400)
        self.waits_for()
        self.recorded(5)
        self.looks(299)
        self.assertEqual(len(self.started), 4)
        self.looks(2)
        self.assertEqual(len(self.started), 5)

    def test_a_reading_that_failed_waits_its_time_whoever_waits(self):
        """A process would be started for it at every look otherwise."""
        self.recorded(0)
        self.looks()
        self.child.is_done(broken="It is broken.")
        self.looks()
        self.waits_for(self.recorded(1))
        self.looks(100)
        self.assertEqual(len(self.started), 1)

    def test_a_stage_has_its_ten_minutes_though_the_looks_are_more(self):
        self.waits_for(self.recorded(0))
        self.looks()
        self.child.stage("engine")
        self.looks_soon((text_pass.LOOKS - 1) * int(text_pass.LOOK / text_pass.SOON))
        self.assertIsNone(self.child.returncode)
        self.looks_soon(9)
        self.assertTrue(self.started[0].was_ended)

    def test_looks_that_were_woken_take_nothing_of_the_ten_minutes(self):
        """A server that was away gets a hundred recordings at once, and looks at each arrival."""
        self.recorded(0)
        self.looks()
        self.child.stage("engine")
        self.looks()
        for _ in range(3 * text_pass.LOOKS):
            self.reading.wake()
            self.reading.look()
        self.assertIsNone(self.child.returncode)
        self.looks(text_pass.LOOKS - 1)
        self.assertIsNone(self.child.returncode)
        self.looks(2)
        self.assertTrue(self.started[0].was_ended)

    def test_a_computer_that_slept_has_lost_one_look(self):
        self.recorded(0)
        self.looks()
        self.child.stage("engine")
        self.looks()
        for _ in range(9):
            self.ticks.now += 8 * 3600
            self.looks()
        self.assertIsNone(self.child.returncode)

    def test_the_thread_looks_four_times_a_second(self):
        waited, stop = [], threading.Event()
        name = self.recorded(0)

        class Woken(threading.Event):
            def wait(event, timeout=None):
                waited.append(timeout)
                if len(waited) == 1:
                    self.waits_for(name)
                elif len(waited) == 2:
                    self.waits_for()
                else:
                    stop.set()

        self.reading._woken = Woken()
        self.reading.run(stop)
        self.assertEqual(waited, [text_pass.LOOK, text_pass.SOON, text_pass.LOOK])
        self.assertEqual(text_pass.SOON, 0.25)

    def test_who_begins_to_wait_wakes_the_thread_and_who_waits_on_does_not(self):
        name, newer = self.recorded(0), self.recorded(1)
        for names, woken in (((name,), True), ((name,), False), ((name, newer), True),
                             ((newer,), False), ((), False), ((), False)):
            with self.subTest(names=names):
                self.reading._woken.clear()
                self.waits_for(*names)
                self.assertEqual(self.reading._woken.is_set(), woken)


for _name in dir(child.Case):       # what that module has tests of itself runs there
    if _name.startswith("test_"):
        setattr(WithoutARest, _name, None)


if __name__ == "__main__":
    unittest.main()
