"""The lock of the pass for meetings: whoever holds it has the measurements, the meetings and the
transcript in work to themselves. And a measurement is kept only for what the records hold."""

import threading
import unittest
from unittest import mock

from jobos import ring
from jobos.server import meetings
from tests.care_records_case import P, T0, WAIT, Case, Doing

MEASURED = {"far": 60_000, "near": 60_000, "seconds": 299.0}


class Publishing(Case):
    """A measurement takes a while, and the recording can be another one by its end."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        [self.name] = self.day(self.client, T0, "q", measured=False)
        self.watch = meetings.Pass(self.store, self.archive, clock=self.clock)

    def once(self, meanwhile=lambda: None):
        """One pass whose measuring takes as long as `meanwhile`."""
        def measure(path, ffprobe):
            meanwhile()
            return MEASURED

        with mock.patch.object(meetings, "measure", measure):
            return self.watch.once()

    def kept(self) -> list[dict]:
        return self.store.sound(self.client.id, 0)

    def test_a_measurement_of_a_recording_whose_row_is_gone_is_not_written(self):
        def removed():
            with self.store._write() as db:
                db.execute("DELETE FROM segments WHERE name = ?", (self.name,))

        self.assertEqual(self.once(removed)["measured"], 1)
        self.assertEqual(self.kept(), [])

    def test_a_measurement_of_bytes_that_were_replaced_meanwhile_is_not_written(self):
        again = b"the same second, with other bytes"
        self.once(lambda: self.request(self.client, self.name, again, T0 + 299))
        self.assertEqual(self.kept(), [])
        self.once()
        [row] = self.kept()
        self.assertEqual(row["sha256"],
                         self.store.segment(self.client.id, self.name)["sha256"])

    def test_a_measurement_of_what_the_records_hold_is_written(self):
        self.once()
        [row] = self.kept()
        self.assertEqual({key: row[key] for key in MEASURED}, MEASURED)

    def test_it_measures_outside_the_lock_and_writes_down_under_it(self):
        measured = threading.Event()
        with self.watch.lock:
            passing = Doing(self.once, measured.set)
            self.assertTrue(measured.wait(WAIT), "the measuring waited for the lock")
            self.assertTrue(passing.waits(), "the pass went on without the lock")
            self.assertEqual(self.kept(), [])
        self.assertTrue(passing.ended())
        self.assertEqual(len(self.kept()), 1)


class WorkingOut(Case):
    def test_the_meetings_are_worked_out_under_the_lock(self):
        client = self.paired()
        self.day(client, T0, "qqqqLLLLqqqq")
        watch = meetings.Pass(self.store, self.archive, clock=self.clock)
        with watch.lock:
            passing = Doing(watch.once)
            self.assertTrue(passing.waits(), "the pass went on without the lock")
            self.assertEqual(self.store.meetings("acme"), [])
        self.assertTrue(passing.ended())
        self.assertEqual([(found["start"], found["end"]) for found in
                          self.store.meetings("acme")], [(T0 + 3 * P, T0 + 9 * P)])


class Maker:
    """Stands in for what makes the transcripts, and says what was asked of it."""

    def __init__(self):
        self.asked = []
        self.tended = threading.Event()

    def begin(self):
        self.asked.append("begin")

    def tend(self):
        self.asked.append("tend")
        self.tended.set()

    def end(self):
        self.asked.append("end")


class LookingAfterTheMaker(Case):
    def running(self, tick: float):
        """A pass that runs in a thread of its own, its maker, and what ends it."""
        maker, stop = Maker(), threading.Event()
        watch = meetings.Pass(self.store, self.archive, clock=self.clock, maker=maker)
        with watch.lock:
            passing = Doing(watch.run, stop, tick=tick)
            self.addCleanup(passing.ended)
            self.addCleanup(stop.set)
            self.assertTrue(passing.waits())
            self.assertEqual(maker.asked, [], "the maker was begun without the lock")
        self.assertTrue(maker.tended.wait(WAIT))
        return watch, maker, stop, passing

    def test_the_maker_is_begun_and_looked_after_under_the_lock(self):
        watch, maker, _, passing = self.running(tick=0.01)
        with watch.lock:
            asked = list(maker.asked)
            self.assertTrue(passing.waits())
            self.assertEqual(maker.asked, asked, "the maker was looked after without the lock")
        self.assertEqual(maker.asked[0], "begin")

    def test_the_maker_is_ended_under_the_lock(self):
        # After its first look at the maker the pass does nothing for a minute but wait.
        watch, maker, stop, passing = self.running(tick=60)
        with watch.lock:
            stop.set()
            self.assertTrue(passing.waits(), "the maker was ended without the lock")
            self.assertNotIn("end", maker.asked)
        self.assertTrue(passing.ended())
        self.assertIsNone(passing.error)
        self.assertEqual(maker.asked, ["begin", "tend", "end"])


if __name__ == "__main__":
    unittest.main()
