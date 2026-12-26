"""What the upload loop does, and what `jobos client status` says, while a server is away.

The two computers are those of `tests/test_client_cli.py`. A server that does not answer is the
client's own interface raising what it raises then, as in `tests/test_repairs5_unanswered.py`.
No wait of the loop is slept through: the loop is given a clock that a wait moves.
"""

import json
import threading
import time
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import pairing, uploader
from jobos.client import run as client_run
from jobos.client.api import Refused, Unreachable
from tests import test_repairs5_unanswered as shared

T0 = shared.T0
SILENT = Unreachable("http://192.0.2.10:8760 did not answer: timed out")
REFUSED = Refused(507, {"error": "storage", "message": "the server could not store this"})
IN_USE = PermissionError(13, "in use")


class Clock:
    """The clock of a module of the client, which stands still unless a test moves it. The rest
    of the module `time` is the real one."""

    def __init__(self, now=T0):
        self.now = now

    def time(self):
        return self.now

    monotonic = time

    def __getattr__(self, name):
        return getattr(time, name)


class Case(shared.Computers):
    def setUp(self):
        super().setUp()
        self.note = client_run.unanswered_file(self.client_dirs)
        self.loop_clock = Clock()

    def noted(self):
        """The note as it stands, None where there is none."""
        return json.loads(self.note.read_text(encoding="utf-8")) if self.note.exists() else None

    def loop_makes(self, *passes):
        """Run the upload loop for these passes. Each is an error that it ends with, what a pass
        that went well did, or None for a real one. Returns the seconds of the wait after each
        pass, the note as it stood when that wait began, and what the passes over the ring were
        told."""
        waits, notes, told, stop = [], [], [], threading.Event()
        ends, real = iter(passes), client_run.Uploader.run_once

        def run_once(sending, **more):
            told.append(more)
            end = next(ends)
            if isinstance(end, Exception):
                raise end
            return end or real(sending, **more)

        def wait(_loop, stop, seconds):
            waits.append(seconds)
            notes.append(self.noted())
            self.loop_clock.now += seconds
            if len(waits) == len(passes):
                stop.set()

        with mock.patch.object(client_run.Uploader, "run_once", run_once), \
                mock.patch.object(client_run._Loop, "wait", wait), \
                mock.patch.object(client_run, "time", self.loop_clock), \
                self.assertLogs("jobos.client", level="INFO"):
            client_run.upload_until(stop, self.client_dirs)
        return waits, notes, told


class TheWaits(Case):
    def test_a_server_that_does_not_answer_is_looked_at_every_minute(self):
        waits, _, _ = self.loop_makes(*[SILENT] * 6)
        self.assertEqual(waits, [15, 30, 60, 60, 60, 60])

    def test_the_waits_after_a_refusal_and_after_a_file_in_use_are_as_they_were(self):
        for end in (REFUSED, IN_USE):
            with self.subTest(end):
                waits, _, _ = self.loop_makes(*[end] * 7)
                self.assertEqual(waits, [15, 30, 60, 120, 300, 300, 300])

    def test_every_failure_in_a_row_counts_whatever_it_was(self):
        waits, _, _ = self.loop_makes(REFUSED, IN_USE, REFUSED, IN_USE, SILENT, REFUSED)
        self.assertEqual(waits, [15, 30, 60, 120, 60, 300])

    def test_a_pass_that_went_well_begins_the_count_anew(self):
        waits, _, _ = self.loop_makes(SILENT, SILENT, client_run.Pass(), SILENT)
        self.assertEqual(waits, [15, 30, client_run.INTERVAL, 15])


class TheNote(Case):
    def test_it_holds_when_the_recorder_tries_next_and_since_when_it_was_in_vain(self):
        _, notes, _ = self.loop_makes(*[SILENT] * 5)
        whose = {"server": self.url, "client": self.known.client, "since": T0}
        self.assertEqual(notes, [dict(whose, again=T0 + seconds)
                                 for seconds in (15, 45, 105, 165, 225)])
        self.assertIs(type(notes[0]["again"]), int)

    def test_it_is_gone_once_the_server_answers(self):
        _, notes, _ = self.loop_makes(SILENT, SILENT, client_run.Pass(sent=["one"]), SILENT)
        self.assertEqual([note and (note["since"], note["again"]) for note in notes],
                         [(T0, T0 + 15), (T0, T0 + 45), None, (T0 + 60, T0 + 75)])

    def test_a_pass_that_fails_on_this_computer_moves_the_next_try_and_nothing_else(self):
        """What is known of the server is what the pass before told."""
        _, notes, _ = self.loop_makes(SILENT, IN_USE, IN_USE, IN_USE, IN_USE)
        self.assertEqual([(note["since"], note["again"] - T0) for note in notes],
                         [(T0, 15), (T0, 45), (T0, 105), (T0, 225), (T0, 525)])
        self.note.unlink()
        _, notes, _ = self.loop_makes(IN_USE, IN_USE)
        self.assertEqual(notes, [None, None], "no word of a server that was not asked")

    def test_a_pairing_that_cannot_be_read_does_not_end_the_loop(self):
        """The loop knows no server then, as after a start at which another program has the
        pairing's file open. What an earlier run has noted of one stays as it is."""
        for earlier in (None, {"server": self.url, "client": self.known.client, "since": T0}):
            with self.subTest(earlier):
                if earlier:
                    files.write_json(self.note, earlier)
                with mock.patch.object(pairing, "load", side_effect=IN_USE):
                    waits, notes, told = self.loop_makes(None, None, None)
                self.assertEqual((waits, notes, told), ([15, 30, 60], [earlier] * 3, []))

    def test_a_pass_by_hand_leaves_what_the_loop_has_noted(self):
        """Nothing tries again after it, so it knows no next try of its own."""
        self.record("v", T0)
        with self.away():
            self.assertEqual(self.client("upload", "--once")[0], 1)
            self.assertEqual(sorted(self.noted()), ["client", "server", "since"])
            self.loop_makes(SILENT)
            noted = self.noted()
            self.assertIn("again", noted)
            self.assertEqual(self.client("upload", "--once")[0], 1)
        self.assertEqual(self.noted(), noted)


class TheStatus(Case):
    """The line about the server. Whether a recorder runs is told by its status file here."""

    def line(self, runs=True, **note):
        """The line about the server beside this note, with a recorder that runs or one that
        has stopped."""
        state = {"state": "running" if runs else "stopped"}
        self.recorder_status(video=state, audio=state)
        files.write_json(self.note, {"server": self.url, "client": self.known.client,
                                     "since": T0, **note})
        code, out, err = self.client("status")
        self.assertEqual((code, err), (0, ""))
        [line] = [line for line in out.splitlines() if line.startswith("The server at ")]
        begins = f"The server at {self.url} has not answered since {self.moment(T0)}. "
        self.assertEqual(line[:len(begins)], begins)
        return line[len(begins):]

    def moment(self, seconds):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))

    def test_it_says_when_the_recorder_tries_again(self):
        again = int(time.time()) + 50
        self.assertEqual(self.line(again=again),
                         "What is recorded waits in the ring until it does, and the recorder "
                         f"tries again at {self.moment(again)}.")

    def test_a_moment_that_has_come_is_not_named(self):
        """The pass of that moment is on its way, or the computer has slept through it and
        some of the wait is left, which is a minute at most."""
        self.assertEqual(client_run._AWAY[-1], 60)
        said = ("What is recorded waits in the ring until it does, and the recorder tries again "
                "within a minute.")
        for ago in (1, 45, 86400):
            with self.subTest(ago=ago):
                self.assertEqual(self.line(again=int(time.time()) - ago), said)
        self.assertEqual(client_run.Standstill(T0, T0 + 60).waits(True, T0 + 60), said)
        self.assertNotEqual(client_run.Standstill(T0, T0 + 60).waits(True, T0 + 59.9), said)

    def test_nobody_is_said_to_try_again_where_no_recorder_runs(self):
        for again in (-40, 40):
            with self.subTest(again=again):
                self.assertEqual(self.line(runs=False, again=int(time.time()) + again),
                                 "What is recorded waits in the ring until the recorder runs "
                                 "and the server answers.")

    def test_the_note_of_an_older_jobos_says_what_it_said(self):
        said = "What is recorded waits in the ring until it does."
        for runs in (True, False):
            with self.subTest(runs=runs):
                self.assertEqual(self.line(runs), said)
        for again in ("soon", None, True, 1.5, [T0]):
            with self.subTest(again=again):
                self.assertEqual(self.line(again=again), said)

    def test_the_moments_are_those_of_this_computers_clock(self):
        clock = Clock()
        clock.localtime = lambda _seconds: time.struct_time((2031, 2, 3, 4, 5, 6, 0, 34, 0))
        with mock.patch.object(client_run, "time", clock):
            still = client_run.Standstill(T0, T0 + 60)
            self.assertIn(" since 2031-02-03 04:05.", still.why(self.url))
            self.assertIn(" at 2031-02-03 04:05.", still.waits(True, T0))


class TheReturn(Case):
    """A server that is back is known to be there before all that waits has been sent."""

    def test_the_first_pass_after_a_failure_is_a_short_one(self):
        some = client_run.Pass(sent=["one"], waiting=2)
        for failure in (SILENT, REFUSED, IN_USE):
            with self.subTest(failure):
                waits, _, told = self.loop_makes(failure, some, client_run.Pass())
                self.assertEqual([more["budget_seconds"] for more in told],
                                 [client_run.PASS_BUDGET, client_run.TRY_BUDGET,
                                  client_run.PASS_BUDGET])
                self.assertEqual(waits[1], 0, "the rest goes at once")
        self.assertEqual((client_run.TRY_BUDGET, client_run.PASS_BUDGET), (1, 60))

    def test_the_note_goes_while_the_rest_is_still_being_sent(self):
        """Each recording takes five seconds here, on the clock that a pass goes by."""
        for number in range(4):
            self.record("v", T0 + number * ring.PERIOD)
        there, send = [], client_run.Uploader._send

        def slowly(sending, segment):
            there.append(self.noted() is not None)
            self.loop_clock.now += 5
            return send(sending, segment)

        with mock.patch.object(client_run.Uploader, "_send", slowly), \
                mock.patch.object(uploader, "time", self.loop_clock):
            self.loop_makes(SILENT, None, None)
        self.assertEqual(there, [True, False, False, False])
        self.assertEqual(client_run.unsent(self.client_dirs), [])


if __name__ == "__main__":
    unittest.main()
