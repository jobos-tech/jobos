"""A recording whose end nobody can tell. Its file was never closed, as after a loss of power, so it
has the time at which it was made, and its packets cannot be read. No end is sent with it, and a
deletion counts it to the end of its period."""

import json
import subprocess
import unittest
from unittest import mock

from jobos import ring
from jobos.client import deletions, uploader
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

START = T0 + 300
REACHES = ring.period_end(START) + ring.LATE_SECONDS


def none_there(command, **_options):
    raise FileNotFoundError(2, "No such file or directory", command[0])


def fails(command, **_options):
    return subprocess.CompletedProcess(command, 1, '{"packets": [{"pts_time": "9.0"}]}')


def takes_too_long(command, timeout, **_options):
    raise subprocess.TimeoutExpired(command, timeout)


def finds_nothing(command, **_options):
    return subprocess.CompletedProcess(command, 0, '{"packets": []}')


def reads(command, **_options):
    """A recording of 130 seconds."""
    return subprocess.CompletedProcess(command, 0, json.dumps(
        {"packets": [{"pts_time": "129.500000", "duration_time": "0.1"}]}))


class NeverClosed(support.Computer):
    """A computer with such a recording of one period, and a whole one of a later."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        self.cut = self.recording("v", START, ended=START)
        self.whole = self.recording("v", T0 + 900, ended=T0 + 960)

    def ffprobe(self, answers):
        """Let the start of the ffprobe be this."""
        return mock.patch.object(uploader.subprocess, "run", answers)

    def each(self):
        """The four ways in which the packets cannot be read."""
        return [(answers.__name__, answers)
                for answers in (none_there, fails, takes_too_long, finds_nothing)]

    def gone_for(self, first, last):
        """Delete this stretch. Returns whether the recording went, and puts it back."""
        self.assertEqual(self.delete("--from", str(first), "--to", str(last))[0], 0)
        gone = self.cut not in self.in_the_ring()
        self.recording("v", START, ended=START)
        return gone


class TheDelivery(NeverClosed):
    def sent(self):
        """The end that every request of a pass sends with a recording, by the recording's name."""
        ends, takes = {}, self.server.delivery

        def delivery(name, data, headers):
            ends.setdefault(name, []).append(headers.get("X-JobOS-Ended"))
            # Without one the server counts the recording to the end of its period.
            return takes(name, data, {"X-JobOS-Ended": str(REACHES), **headers})

        with mock.patch.object(self.server, "delivery", delivery):
            done = client_run.deliver_the_rest(self.dirs)
        self.assertEqual(done.sent, [self.cut, self.whole])
        return ends

    def test_no_end_is_sent_with_it(self):
        for name, answers in self.each():
            with self.subTest(name), self.ffprobe(answers):
                self.cut = self.recording("v", START, ended=START)
                client_run.uploaded_file(self.dirs).unlink(missing_ok=True)
                self.server.kept.clear()
                ends = self.sent()
                self.assertEqual(set(ends[self.cut]), {None})
                self.assertEqual(set(ends[self.whole]), {str(T0 + 960)}, "it was closed")
                self.assertEqual({len(said) for said in ends.values()}, {2},
                                 "with the question and with the piece")

    def test_one_that_can_be_read_has_its_end(self):
        with self.ffprobe(reads):
            self.assertEqual(set(self.sent()[self.cut]), {str(START + 130)})


class TheDeletion(NeverClosed):
    def test_it_goes_with_a_later_minute_of_its_period(self):
        for name, answers in self.each():
            with self.subTest(name), self.ffprobe(answers):
                self.assertTrue(self.gone_for(START + 120, START + 180))

    def test_it_goes_as_far_as_a_recording_of_its_period_can_reach(self):
        for first, gone in ((REACHES - 1, True), (REACHES, True), (REACHES + 1, False)):
            with self.subTest(first - REACHES), self.ffprobe(fails):
                self.assertEqual(self.gone_for(first, first + 60), gone)

    def test_one_that_can_be_read_goes_by_its_end(self):
        with self.ffprobe(reads):
            self.assertTrue(self.gone_for(START + 130, START + 180))
            self.assertFalse(self.gone_for(START + 131, START + 180))

    def test_a_file_that_was_closed_keeps_its_end(self):
        """The time of its last write tells it, and no program is started."""
        self.recording("v", START, ended=START + 2)
        with self.ffprobe(mock.Mock(side_effect=AssertionError("nothing is to be read"))):
            self.assertTrue(self.gone_for(START + 2, START + 180))
            self.recording("v", START, ended=START + 2)
            self.assertFalse(self.gone_for(START + 3, START + 180))

    def test_one_that_was_set_aside_goes_as_well(self):
        where = self.aside()
        self.recording("v", START, ended=START, where=where)
        with self.ffprobe(fails):
            self.assertTrue(self.gone_for(START + 120, START + 180))
        self.assertEqual(list(where.iterdir()), [])

    def test_the_command_says_how_far_it_can_have_reached(self):
        with self.ffprobe(fails):
            _status, out, _err = self.delete("--from", str(START + 120), "--to", str(START + 180))
        self.assertIn(f"Deleted here: 1 recording from {self.at(START)} to {self.at(REACHES)}.\n",
                      out)

    def test_nothing_of_it_is_sent_before_the_deletion_is_done(self):
        """The server is away, and the recording is in use."""
        self.server.away = True
        with self.ffprobe(fails):
            with self.in_use(self.cut):
                self.delete("--from", str(START + 120), "--to", str(START + 180))
            self.server.away = False
            client_run.deliver_the_rest(self.dirs)
        self.assertEqual(list(self.server.kept), [self.whole])

    def test_beside_a_recorder_it_counts_as_one_that_may_be_open(self):
        """Which a pause settles, as it does for the newest of a track."""
        with self.ffprobe(fails):
            self.deletion(START + 120, START + 180)
            with self.assertLogs("jobos.client"):
                self.loop().step()
            self.assertEqual((self.in_the_ring(), self.entry().shut),
                             ([self.cut, self.whole], False))
            self.a_recorder_runs()
            self.assertTrue(self.gone_for(START + 120, START + 180))
        self.assertEqual(sum(self.clock.waits), 4.25)
        self.assertEqual(deletions.covered(self.dirs), {self.cut}, "by the one that was left")


if __name__ == "__main__":
    unittest.main()
