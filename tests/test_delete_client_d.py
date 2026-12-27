"""The end of the newest recording of a track. While its writer may have it open, nobody knows it,
and the recording counts to the end of its period. Where no writer has a file open, it ended where
its file says, as every other one did."""

import unittest
from unittest import mock

from jobos.client import deletions
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST, LAST = T0 + 450, T0 + 500


class AShortRecordingBefore(support.Computer):
    """The screen was recorded for some seconds of a period, and again from a later moment of it on.
    The sound went on. The stretch lies in the second recording, after the first one's end."""

    def setUp(self):
        super().setUp()
        self.short = self.recording("v", T0 + 300, ended=T0 + 350)
        self.later = self.recording("v", T0 + 400, ended=T0 + 599)
        self.sound = self.recording("a", T0 + 300, ended=T0 + 599)

    def deletes(self, runs=False):
        with mock.patch("jobos.autostart.runs", return_value=runs):
            return self.delete("--from", str(FIRST), "--to", str(LAST))

    def step(self):
        """A pass of the loop when the command has long ended."""
        self.clock.now += deletions.AT_WORK_SECONDS
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def test_it_stays_when_it_has_become_the_newest_and_is_delivered(self):
        """The sound is in use when the person asks, so the loop goes on with the deletion."""
        with self.in_use(self.sound):
            self.assertEqual(self.deletes()[0], 1)
        self.assertEqual(self.in_the_ring(), [self.sound, self.short])
        self.assertEqual((self.entry().here, self.entry().shut), (True, True))
        self.step()
        self.assertEqual(self.in_the_ring(), [self.short])
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual(self.server.kept, {self.short: (T0 + 300, T0 + 350)})

    def test_it_stays_where_it_is_the_newest_from_the_beginning(self):
        """The recorder does not run, or has closed its files for a pause."""
        (self.root / self.later).unlink()
        for runs in (False, True):
            with self.subTest(runs=runs):
                self.recording("a", T0 + 300, ended=T0 + 599)
                self.paused_and_closed()
                self.assertEqual(self.deletes(runs)[::2], (0, ""))
                self.assertIn(" 2 recordings here ", self.question, "nobody knew better then")
                self.assertEqual(self.in_the_ring(), [self.short])

    def test_it_goes_where_it_reaches_the_first_second_of_the_stretch(self):
        for ended, left in ((FIRST - 1, 1), (FIRST, 0), (FIRST + 1, 0)):
            with self.subTest(ended - FIRST):
                for name in self.in_the_ring():
                    (self.root / name).unlink()
                self.recording("v", T0 + 300, ended=ended)
                self.deletes()
                self.assertEqual(len(self.in_the_ring()), left)

    def test_status_does_not_take_it_for_something_that_is_left(self):
        """What was in use went by another road, as `jobos client leave --delete-recordings`."""
        with self.in_use(self.sound):
            self.deletes()
        said = support.STILL_HERE.format(self.at(FIRST), self.at(LAST))
        self.assertIn(said, self.command("status")[1])
        (self.root / self.sound).unlink()
        self.assertNotIn(said, self.command("status")[1])

    def test_it_is_not_delivered_before_the_deletion_is_done(self):
        """A writer may have the newest of a track open whenever a pass looks."""
        with self.in_use(self.sound):
            self.deletes()
        self.assertEqual(deletions.covered(self.dirs), {self.short, self.sound})


if __name__ == "__main__":
    unittest.main()
