"""What leaving a pairing says of itself to whoever calls it, as `jobos client leave` does.

The two computers are those of `tests/test_client_cli.py`, and the recorder beside a command is
the stand-in of `tests/test_repairs5_leave.py`. What `jobos client leave` prints has its tests
there.
"""

import contextlib
import dataclasses
import functools
import io
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import api, leaving, pairing
from jobos.client import run as client_run
from tests import test_repairs5_leave as shared

T0 = shared.T0


class Leaves(shared.Leaving):
    """The two computers, with the client paired."""

    def leaves(self, *words, **more):
        """`leaving.leave` for the client, by the test's clock. Holds that it prints nothing."""
        more.setdefault("deliver", functools.partial(leaving.deliver_the_last, clock=self.clock))
        out, err = io.StringIO(), io.StringIO()
        with self.at(self.client_home), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            left = leaving.leave(self.client_dirs, *words, **more)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        self.assertIsNone(pairing.load(self.client_dirs))
        return left


class WhatItReturns(Leaves):
    def test_a_server_that_takes_the_last_recordings_and_takes_note(self):
        names = [self.record("v", T0), self.being_recorded("v", T0 + 300)]
        left = self.leaves()
        self.assertEqual(self.arrived(), names)
        self.assertEqual(left, leaving.Left(known=self.known, server=api.TOLD, deletions=[],
                                            recordings=[], still=None, paused=False))
        self.assertEqual(ring.list_segments(self.root), [], "what the server has is dropped")
        self.assertIsNotNone(self.paired_on_the_server().left_at)

    def test_a_server_that_is_away(self):
        """Nothing is raised, and what stays behind comes with the reason that is noted."""
        name = self.being_recorded("v", T0)
        with self.away():
            left = self.leaves()
        self.assertEqual((left.known, left.server), (self.known, api.NOT_TOLD))
        self.assertEqual([segment.name for segment in left.recordings], [name])
        self.assertIsNone(left.still.refusal)
        self.assertIn(" has not answered since ", left.still.why(left.known.server))

    def test_a_server_that_does_not_know_the_computer(self):
        pairing.save(self.client_dirs, dataclasses.replace(self.known, token="not-the-token"))
        self.assertEqual(self.leaves().server, api.NOT_KNOWN)

    def test_a_computer_that_is_not_paired(self):
        name = self.record("v", T0)
        pairing.clear(self.client_dirs)
        left = self.leaves()
        self.assertEqual((left.known, left.server, left.still, left.paused),
                         (None, None, None, False))
        self.assertEqual([segment.name for segment in left.recordings], [name])

    def test_recordings_that_are_deleted_are_neither_sent_nor_left(self):
        self.record("v", T0)
        self.being_recorded("a", T0 + 300)
        left = self.leaves(True)
        self.assertEqual((left.known, left.recordings), (self.known, []))
        self.assertEqual((self.arrived(), ring.list_segments(self.root)), ([], []))

    def test_one_that_cannot_be_deleted_is_left(self):
        name = self.record("v", T0)
        remove = files.remove

        def in_use(path):
            if path == self.root / name:
                raise PermissionError(13, "in use")
            return remove(path)

        with mock.patch.object(files, "remove", in_use):
            left = self.leaves(True)
        self.assertEqual([segment.name for segment in left.recordings], [name])


class TheDelivery(Leaves):
    def test_recording_that_was_paused_for_it_goes_on_afterward(self):
        name = self.being_recorded("v", T0)
        self.a_recorder_runs()
        left = self.leaves()
        self.assertEqual((left.paused, left.recordings), (True, []))
        self.assertEqual(self.arrived(), [name])
        self.assertFalse(self.flag.exists())

    def test_a_pause_that_the_person_made_is_not_said_to_be_made_here(self):
        self.being_recorded("v", T0)
        self.flag.touch()
        self.a_recorder_runs()
        self.assertFalse(self.leaves().paused)
        self.assertTrue(self.flag.exists())

    def test_the_caller_can_have_it_made_and_is_asked_only_where_something_waits(self):
        """A command says that it waits before it does, and nothing is to be waited for on a
        computer whose server has everything."""
        asked = []

        def deliver(dirs):
            asked.append(dirs)
            return False

        self.assertEqual(self.leaves(deliver=deliver).recordings, [])
        self.assertEqual(asked, [])
        pairing.save(self.client_dirs, self.known)
        name = self.record("v", T0)
        left = self.leaves(deliver=deliver)
        self.assertEqual(asked, [self.client_dirs])
        self.assertEqual([segment.name for segment in left.recordings], [name])

    def test_without_one_it_is_made_all_the_same(self):
        """As for a caller that has nothing to say, by the clock of the computer."""
        name = self.being_recorded("v", T0)
        self.assertEqual(self.leaves(deliver=None).recordings, [])
        self.assertEqual(self.arrived(), [name])
        self.assertEqual(self.clock.waits, [])

    def test_it_has_thirty_seconds(self):
        self.assertEqual(leaving.LEAVE_SECONDS, 30)
        self.being_recorded("v", T0)
        with mock.patch.object(client_run, "deliver_the_rest") as delivers:
            self.leaves()
        delivers.assert_called_once_with(self.client_dirs, budget_seconds=30)


if __name__ == "__main__":
    unittest.main()
