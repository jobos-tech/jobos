"""The words on the screens while nobody is at the computer (`jobos.server.text_pass`): they are
read without a rest then, with one whole processor, and no rest of that time is taken afterward."""

import unittest

from jobos.server import text_pass
from tests import test_text_child as child
from tests.text_pass_case import Reading, line

PROBE = child.PROBE
ONE = ((0, 0, 10000, 1),)


class WithoutARest(child.Case):
    """The process that reads, while the file `alone` lies beside its task."""

    def leaves(self):
        (self.work / text_pass.ALONE).write_bytes(b"")

    def comes_back(self):
        (self.work / text_pass.ALONE).unlink()

    def at(self, moment, happens):
        """Have something happen while the picture of that moment is read."""
        self.lines = lambda at: (happens() if at == moment else None) or [line("read")]

    def test_it_reads_on_at_once_and_owes_nothing(self):
        self.takes = {"out": 1, PROBE: 2, 30000: 4, 20000: 8, 5000: 16}
        self.leaves()
        for share in ({}, {"share": 5}, {"share": 50}, {"share": 100}):
            with self.subTest(share=share):
                self.clock.slept.clear()
                self.assertEqual(self.go(**share), 0)
                self.assertEqual(self.clock.slept, [])
                self.assertEqual(self.ended()["owes"], 0)
                self.assertEqual(sorted(self.states()), [5000, 20000, 30000])

    def test_the_rest_that_it_is_in_is_over_with_the_next_second_and_is_not_owed(self):
        self.takes = {30000: 10, 20000: 1}
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: (sleep(seconds),
                                            self.leaves() if len(self.clock.slept) == 4 else None)
        self.go()
        self.assertEqual(len(self.clock.slept), 4)
        self.assertEqual(self.given, [PROBE, 30000, 20000, 5000])
        self.assertEqual(self.ended()["owes"], 0)

    def test_when_somebody_comes_back_the_picture_is_finished_and_its_rest_is_taken(self):
        self.takes = {30000: 2, 20000: 3, 5000: 1}
        self.leaves()
        self.at(20000, self.comes_back)
        self.go()
        self.assertEqual(self.given, [PROBE, 30000, 20000, 5000])
        self.assertEqual(sum(self.clock.slept), 9, "that of the second picture alone")
        self.assertEqual(self.ended()["owes"], 3)

    def test_the_share_of_the_settings_holds_again_then(self):
        self.takes = {20000: 3}
        self.leaves()
        self.at(20000, self.comes_back)
        self.go(share=50)
        self.assertEqual(sum(self.clock.slept), 3)

    def test_what_was_owed_to_somebody_who_waited_is_not_taken_either(self):
        self.takes = {"out": 5, 30000: 10}
        (self.work / text_pass.HURRY).write_bytes(b"")
        self.at(20000, self.leaves)
        self.go()
        self.assertEqual(self.clock.slept, [])
        self.assertEqual(self.ended()["owes"], 0)

    def test_it_ends_all_the_same_where_the_server_has_enough(self):
        self.leaves()
        self.at(30000, lambda: (self.work / text_pass.ENOUGH).write_bytes(b"") and None)
        self.go()
        self.assertEqual(self.given, [PROBE, 30000])

    def test_no_rest_is_noted_that_is_not_taken(self):
        noted, real = [], text_pass.files.write_json

        def write(path, value):
            noted.append(value.get("stage"))
            real(path, value)

        self.takes = {"out": 1, PROBE: 2, 30000: 4}
        self.leaves()
        with child.mock.patch.object(text_pass.files, "write_json", write):
            self.go()
        self.assertEqual([stage for stage in noted if stage],
                         ["pictures", "engine", "picture", "picture", "picture"])


class NobodyIsThere(Reading):
    """The server, which looks whether somebody is at its computer."""

    def setUp(self):
        self.nobody = False
        self.asked = 0
        super().setUp()

    def server(self, engine="hooked", **options):
        made = text_pass.Pass(self.store, self.archive, self.state,
                              child.settings(engine, **options), self.ticks, nobody=self.is_nobody)
        made.begin()
        return made

    def is_nobody(self):
        self.asked += 1
        return self.nobody

    def alone(self) -> bool:
        return (self.work / text_pass.ALONE).exists()

    def goes(self, owes=0.0):
        """The process that runs reads the first picture, and its end is seen."""
        self.child.reads((0, "read"), chosen=ONE)
        self.child.is_done(owes=owes)
        self.looks()

    def test_the_process_is_told_from_its_start_on(self):
        for period, self.nobody in enumerate((True, True, False)):
            with self.subTest(period=period):
                self.recorded(period)
                self.reading.wake()
                self.looks()
                self.assertEqual(self.alone(), self.nobody)
                self.goes()

    def test_one_that_runs_is_told_when_somebody_leaves_and_when_they_come_back(self):
        self.recorded(0)
        for self.nobody in (False, True, True, False, True):
            self.looks()
            self.assertEqual(self.alone(), self.nobody)
        self.assertEqual(len(self.started), 1)
        self.assertIsNone(self.child.returncode)

    def test_it_is_looked_at_once_with_each_look(self):
        self.recorded(0)
        self.looks(3)
        self.assertEqual(self.asked, 3)

    def test_nobody_looks_for_a_server_that_reads_nothing(self):
        self.reading = self.server("off")
        self.recorded(0)
        self.looks(3)
        self.assertEqual(self.asked, 0)

    def test_the_rest_between_two_recordings_is_over_when_somebody_leaves(self):
        self.recorded(0)
        self.recorded(1)
        self.looks()
        self.goes(owes=100)
        self.looks(5)
        self.assertEqual(len(self.started), 1)
        self.nobody = True
        self.looks()
        self.assertEqual(len(self.started), 2)

    def test_nothing_of_it_comes_back_with_the_person(self):
        """What was left of a rest when the next process was started is owed after that one as a
        rule."""
        for period in range(3):
            self.recorded(period)
        self.looks()
        self.goes(owes=100)
        self.nobody = True
        self.looks()
        self.nobody = False
        self.goes(owes=4)
        self.assertEqual(len(self.started), 2)
        self.looks(2)
        self.assertEqual(len(self.started), 3)

    def test_a_process_that_did_not_come_to_its_end_owes_nothing_either(self):
        self.recorded(0)
        self.recorded(1)
        self.nobody = True
        self.looks()
        self.child.stage("picture", 0)
        self.looks(20)
        self.child.ends(9)
        self.looks()
        self.assertEqual(len(self.started), 2)

    def test_a_server_that_nobody_tells_of_it_rests_as_ever(self):
        self.reading = super().server()
        self.recorded(0)
        self.recorded(1)
        self.looks()
        self.assertFalse(self.alone())
        self.goes(owes=100)
        self.looks(45)
        self.assertEqual(len(self.started), 1)


if __name__ == "__main__":
    unittest.main()
