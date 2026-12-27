"""In what order the server has its recordings read (`jobos.server.text_pass.Pass`), when it asks
for the next one, which it leaves alone, and the rest that lies between two of them."""

import unittest
from unittest import mock

from jobos.server import text_engines, text_pass
from tests.care_records_case import T0
from tests.text_pass_case import Reading, Said, settings

DAY = 86400
MORE = ((0, 0, 10000, 1), (10000, 10000, 20000, 2), (20000, 20000, 30000, 2))
"""A choice of which the first picture waits for the first go and the others for the second."""


class TheOrder(Reading):
    def first_go(self, *chosen) -> str:
        """Have the process that runs read the first picture and come to its end. Its recording."""
        child = self.child
        self.assertEqual(child.task["go"], 1)
        child.reads((0, "read"), chosen=chosen or MORE)
        child.is_done()
        self.looks()
        return child.task["path"]

    def test_the_newest_recording_is_read_first_and_a_new_one_goes_before_the_backlog(self):
        old = [self.recorded(period) for period in (0, 1, 2)]
        self.looks()
        self.first_go()
        new = self.recorded(5)
        self.first_go()
        self.first_go()
        self.first_go()
        self.assertEqual(self.begun()[:4], [(old[2], 1), (old[1], 1), (new, 1), (old[0], 1)])

    def test_no_second_go_is_made_before_the_last_first_one(self):
        names = [self.recorded(period) for period in (0, 1)]
        self.looks()
        self.first_go()
        self.first_go()
        self.assertEqual(self.begun(), [(names[1], 1), (names[0], 1), (names[1], 2)])
        self.assertEqual(self.child.task["chosen"], [[10000, 10000, 20000], [20000, 20000, 30000]],
                         "what waits for it, and nothing is chosen anew")

    def test_a_second_go_gives_way_to_a_new_recording_and_goes_on_later_with_what_waits(self):
        old = self.recorded(0)
        self.looks()
        self.first_go()
        second = self.child
        self.assertEqual(second.task["go"], 2)
        second.stage("picture", 10000)
        self.looks(20)
        self.assertFalse((self.work / "enough").exists(), "nothing else waits")
        new = self.recorded(1)
        self.looks(10)
        self.assertTrue((self.work / "enough").exists())
        self.assertIsNone(second.returncode, "it ends by itself, after the picture that it reads")
        second.reads((10000, "read"), chosen=())
        second.is_done()
        self.looks()
        self.first_go((0, 0, 10000, 1))
        self.assertEqual(self.begun(), [(old, 1), (old, 2), (new, 1), (old, 2)])
        self.assertEqual(self.child.task["chosen"], [[20000, 20000, 30000]])

    def test_whether_it_has_to_give_way_is_asked_every_twenty_seconds(self):
        self.recorded(0)
        self.looks()
        self.first_go()
        self.child.stage("picture", 10000)
        self.recorded(1)
        self.looks(9)
        self.assertFalse((self.work / "enough").exists())
        self.looks(1)
        self.assertTrue((self.work / "enough").exists())

    def test_a_first_go_does_not_give_way(self):
        self.recorded(0)
        self.looks()
        self.child.stage("picture", 0)
        self.recorded(1)
        self.looks(30)
        self.assertFalse((self.work / "enough").exists())
        self.assertEqual(len(self.started), 1)

    def test_a_newest_recording_that_cannot_be_got_out_does_not_hold_up_the_next(self):
        names = [self.recorded(period) for period in (0, 1)]
        self.looks()
        for _ in range(2):
            self.child.is_done(failure=text_pass.UNREAD)
            self.looks()
        self.assertEqual(self.begun(), [(names[1], 1), (names[1], 1), (names[0], 1)])

    def test_the_task_says_all_that_a_go_needs(self):
        self.archive.reserve = 7
        name = self.recorded(0, ended=200)
        self.looks()
        self.assertEqual(self.child.task, {
            "path": str(self.file(self.studio, name)), "start": T0, "ended": T0 + 200,
            "sha256": self.store.segment(self.studio.id, name)["sha256"], "go": 1,
            "chosen": None, "reserve": 7, "settings": settings()})


class WhatIsLeftAlone(Reading):
    def due(self) -> list[tuple[str, int]]:
        """What a server that has just started begins with."""
        self.started.clear()
        self.looks()
        if self.reading.child is not None:
            self.reading.end()
        return self.begun()

    def test_what_began_before_back_days_is_left_alone(self):
        name = self.recorded(0)
        for days, now, begun in ((1, T0 + DAY, [(name, 1)]), (1, T0 + DAY + 1, []),
                                 (None, T0 + 7 * DAY, [(name, 1)]), (None, T0 + 7 * DAY + 1, []),
                                 (30, T0 + 7 * DAY + 1, [(name, 1)])):
            with self.subTest(days=days, now=now - T0):
                self.now = now
                self.reading = self.server(**{"back_days": days} if days else {})
                self.assertEqual(self.due(), begun)

    def test_a_job_that_is_skipped_is_left_alone(self):
        self.store.add_job("globex")
        tower = self.paired("tower", job="globex")
        mine, other = self.recorded(0), self.recorded(1, tower)
        self.assertEqual(self.due(), [(other, 1)])
        self.reading = self.server(skip_jobs=["globex"])
        self.assertEqual(self.due(), [(mine, 1)])
        self.reading = self.server(skip_jobs=["globex", "acme"])
        self.assertEqual(self.due(), [])

    def test_a_computer_that_is_skipped_is_left_alone_also_under_its_earlier_pairing(self):
        laptop = self.paired("laptop")
        earlier = self.recorded(2, laptop)
        self.store.leave(laptop.id)
        now, mine = self.recorded(1, self.paired("laptop")), self.recorded(0)
        self.assertEqual(self.due(), [(earlier, 1)])
        self.reading = self.server(skip_computers=["laptop"])
        self.assertEqual(self.due(), [(mine, 1)])
        self.reading = self.server(skip_computers=[laptop.id])
        self.assertEqual(self.due(), [(now, 1)], "one pairing alone")

    def test_what_names_nobody_is_said_once_at_the_start(self):
        said = Said(self)
        self.reading = self.server(skip_jobs=["acme", "globx"],
                                   skip_computers=["hall", "studio"])
        self.assertEqual(said.lines, [
            "WARNING `screen_text.skip_jobs` and `screen_text.skip_computers` name globx and "
            "hall, and no job and no computer here has that name"])
        self.looks(3)
        self.server(skip_jobs=["acme"], skip_computers=["studio"])
        self.assertEqual(len(said.lines), 1)

    def test_a_recording_whose_file_is_gone_for_its_age_is_left_alone(self):
        name = self.recorded(0)
        self.store.mark_pruned(self.store.segment(self.studio.id, name))
        self.assertEqual(self.due(), [])


class WhenItAsks(Reading):
    def test_with_nothing_due_it_asks_every_twenty_seconds(self):
        self.looks()
        self.recorded(0)
        self.looks(9)
        self.assertEqual(self.started, [])
        self.looks(1)
        self.assertEqual(len(self.started), 1)

    def test_after_an_end_it_asks_as_soon_as_the_rest_is_over(self):
        self.recorded(0)
        self.recorded(1)
        self.looks()
        self.child.reads((0, "read"), chosen=((0, 0, 10000, 1),))
        self.child.is_done(owes=7)
        self.looks(4)       # at 0, 2, 4 and 6 seconds after it
        self.assertEqual(len(self.started), 1)
        self.looks(1)
        self.assertEqual(len(self.started), 2)

    def test_it_looks_every_two_seconds_and_asks_every_twenty(self):
        self.assertEqual((text_pass.LOOK, text_pass.IDLE), (2, 20))


class TheRestOfAnEndedChild(Reading):
    """What a process still owes that has ended is taken before the next one begins."""

    def setUp(self):
        super().setUp()
        self.recorded(0)
        self.recorded(1)
        self.looks()

    def rests(self) -> float:
        """For how long no other process is begun, to the two seconds between two looks."""
        count, since = len(self.started), self.ticks.now
        while len(self.started) == count:
            self.assertLess(self.ticks.now - since, 2000, "no other process is begun")
            self.looks()
        return self.ticks.now - text_pass.LOOK - since

    def test_what_it_says_itself(self):
        self.child.reads((0, "read"))
        self.child.is_done(owes=40)
        self.assertEqual(self.rests(), 40)

    def test_three_times_what_its_stage_had_lasted_where_a_picture_ended_it(self):
        self.child.reads()
        self.child.stage("picture", 0)
        self.ticks.now += 9
        self.child.ends(9)
        self.assertEqual(self.rests(), 28, "27 seconds, at the next look")

    def test_by_the_share_of_the_settings(self):
        self.reading.end()
        self.reading = self.server(share=10)
        self.looks()
        self.child.stage("pictures")
        self.ticks.now += 2
        self.child.ends(1)
        self.assertEqual(self.rests(), 18)

    def test_by_the_share_of_the_engines_where_the_settings_name_none(self):
        with mock.patch.object(text_engines, "SHARE", 50):
            self.assertEqual(self.server().share, 50)

    def test_what_was_left_of_its_rest_where_it_ended_in_one(self):
        self.child.reads((0, "read"))
        self.child.rests(700)
        self.ticks.now += 30
        self.child.ends(-9)
        self.assertEqual(self.rests(), 670, "longer than the ten minutes of a broken reading")

    def test_ten_minutes_after_a_night(self):
        self.child.reads()
        self.child.stage("picture", 0)
        self.ticks.now += 8 * 3600
        self.child.ends(9)
        self.assertEqual(self.rests(), 600)

    def test_also_where_a_deletion_ended_it(self):
        self.child.reads()
        self.child.stage("picture", 0)
        self.ticks.now += 10
        self.assertTrue(self.reading.forget([(self.studio.id, self.begun()[0][0])]))
        self.assertEqual(self.rests(), 30)

    def test_one_that_ended_before_its_first_stage_owes_nothing(self):
        self.assertTrue(self.reading.forget([(self.studio.id, self.begun()[0][0])]))
        self.assertEqual(self.rests(), 0)


class TheNumbers(unittest.TestCase):
    def test_they_are_those_of_the_settings_that_are_described(self):
        """`run.settings` says what holds without a setting."""
        from jobos.server import run
        self.assertEqual((run.KINDS["screen_text.share"][1], run.KINDS["screen_text.back_days"][1]),
                         (str(text_engines.SHARE), str(text_pass.BACK_DAYS)))
        said = " ".join(run.settings.__doc__.split())
        self.assertIn(f"from 5 to 100; {text_engines.SHARE} without the setting", said)
        self.assertIn(f"from 1 on; {text_pass.BACK_DAYS} without the setting", said)
        for name in run.KINDS:
            if name.startswith("screen_text."):
                self.assertIn(f"`{name.partition('.')[2]}`", run.settings.__doc__)


if __name__ == "__main__":
    unittest.main()
