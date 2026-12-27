"""Where a stretch ends that reaches to the present. It ends once: at the moment of asking, or where
the pause of the command that asked has closed the files. Whoever goes on with it later takes that
end, so nothing goes that was recorded afterward, and a request that is made again is the same."""

import unittest
from unittest import mock

from jobos.client import deletions, leaving
from jobos.client import run as client_run
from jobos.client.api import Api, Refused
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST = T0 + 400


class ACommandThatIsGone(support.Computer):
    """A command that was ended after it had written its entry down, and the recorder goes on."""

    def setUp(self):
        super().setUp()
        self.recording("v", T0 + 300)
        self.recording("v", T0 + 900)       # which holds the moment of the asking
        self.left = self.deletion(FIRST, None, ago=0)

    def step(self):
        """One pass of the loop, whose lines in the log are held by other tests."""
        with self.assertLogs("jobos.client"):
            client_run.log.info("a pass")
            self.loop().step()

    def moments(self):
        """The two moments of each request for a deletion."""
        return [(body["from"], body["to"]) for body in self.server.asked]

    def test_a_pause_that_the_person_makes_later_does_not_reach_back(self):
        """The recorder records for another hour. Then the person pauses it, and the loop goes on
        with the deletion in that pause."""
        later = [self.recording(track, T0 + 1200 + 300 * number)
                 for number in range(12) for track in "av"]
        self.clock.now = NOW + 3660
        self.paused_and_closed()
        self.step()
        self.assertEqual(self.in_the_ring(), later[-2:], "the newest of each track stays")
        self.assertEqual(sorted(self.server.kept), sorted(later))
        self.assertEqual(self.moments(), [(FIRST, NOW)])
        self.assertEqual(self.flag.read_bytes(), b"")
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_it_ends_when_it_was_asked_for_whatever_the_recorder_does(self):
        self.server.refuses = 503, "busy", "not now"
        self.clock.now = NOW + 600
        later = self.recording("v", T0 + 1200)
        for pause, says in ((None, "running"), ("the person's", "running"),
                            ("the person's", "no_signal"), ("its own", "running"),
                            ("its own", "no_signal")):
            with self.subTest(pause=pause, says=says):
                deletions.deletions_file(self.dirs).unlink()
                self.server.asked.clear()
                made = self.deletion(FIRST, None, ago=600)
                if pause is not None:
                    self.flag.write_text(made.id if pause == "its own" else "", encoding="utf-8")
                self.recorder_says(says)
                self.step()
                self.assertEqual((self.entry().last, self.moments()), (NOW, [(FIRST, NOW)]))
                self.assertIn(later, self.in_the_ring())

    def test_a_request_that_is_made_again_names_the_same_moments(self):
        """Also by who has read the entry before its end was written, and at the leaving."""
        api = Api(self.known.server, self.known.token)
        self.addCleanup(api.close)
        self.server.refuses = 503, "busy", "not now"
        for later in (0, 600):
            self.clock.now = NOW + later
            with self.assertRaises(Refused):
                deletions.ask(self.dirs, self.left, api)
        self.clock.now = NOW + 1200
        with mock.patch("jobos.autostart.runs", return_value=False):
            leaving.leave(self.dirs)
        self.assertEqual(self.moments(), [(FIRST, NOW)] * 3)
        self.assertEqual({body["id"] for body in self.server.asked}, {self.left.id})

    def test_the_end_is_written_down_before_it_is_sent(self):
        """An answer that is lost, or a kill, leaves the request to be made again."""
        api, ends = Api(self.known.server, self.known.token), []
        self.addCleanup(api.close)
        self.server.sees = lambda path: ends.append(self.entry().last)
        deletions.ask(self.dirs, self.left, api)
        self.assertEqual(ends, [NOW])


class TheCommand(support.Computer):
    """Whose own pause can close the files some seconds after the person has asked."""

    def setUp(self):
        super().setUp()
        self.recording("v", T0 + 900, ended=NOW - 1)

    def deletes(self, status=0):
        """Delete up to now. Returns the end that the server is told."""
        self.assertEqual(self.delete("--from", str(FIRST))[0], status)
        return self.server.asked[-1]["to"]

    def test_it_ends_where_its_pause_has_closed_the_files(self):
        """What was recorded until then goes, also in a file that was begun after the asking."""
        self.a_recorder_runs(closes_after=4)
        closes = self.clock.passes

        def passes():
            if len(self.clock.waits) == 1:
                self.recording("v", NOW + 2, ended=NOW + 4)
            closes()

        self.clock.passes = passes
        self.assertEqual(self.deletes(), NOW + 4)
        self.assertEqual(self.in_the_ring(), [])

    def test_it_ends_when_it_was_asked_for_in_any_other_case(self):
        def the_persons_pause():
            self.flag.touch()
            self.a_recorder_runs(closes_after=4)

        def one_that_does_not_close_its_files():
            self.flag.unlink()
            self.a_recorder_runs(closes_after=None)

        def no_recorder():
            self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))

        def nothing_that_may_be_open():
            for name in self.in_the_ring():
                (self.root / name).unlink()

        for case, status in ((the_persons_pause, 0), (one_that_does_not_close_its_files, 1),
                             (no_recorder, 0), (nothing_that_may_be_open, 0)):
            with self.subTest(case.__name__):
                self.clock.now = NOW
                self.recording("v", T0 + 900, ended=NOW - 1)
                case()
                self.assertEqual(self.deletes(status), NOW)
        self.assertGreater(len(self.clock.waits), 80, "and some of them have waited")

    def test_an_end_that_the_loop_has_written_stays(self):
        """The command is so slow that the loop has taken it for gone, and has asked the server."""
        self.a_recorder_runs(closes_after=4)
        closes, self.server.refuses = self.clock.passes, (503, "busy", "not now")

        def passes():
            if len(self.clock.waits) == 1:
                self.clock.now = NOW + 60
                self.loop().step()
            closes()

        self.clock.passes = passes
        with mock.patch.object(deletions, "CLOSE_SECONDS", 120):
            self.assertEqual(self.deletes(1), NOW)
        self.assertEqual([body["to"] for body in self.server.asked], [NOW, NOW])
        self.assertEqual(self.entry().last, NOW)


if __name__ == "__main__":
    unittest.main()
