"""A recording that the person has had deleted lies on a volume, and comes back with it.

`jobos client delete` can remove only what it finds. A volume that is taken off, with an empty
directory in its place, or a copy of the recordings, brings one back after the deletion was finished
on this computer. The computers are those of `tests/test_pairing_since.py`: a real server that has
two jobs, and a client whose commands run as a person runs them.
"""

import dataclasses
import os
import time
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from jobos.server import deletion as on_the_server
from tests import test_pairing_since as since

T0 = since.T0
A_YEAR = 365 * 86400


class ComesBack(since.AnotherJob):
    """The computer records for acme on a volume. One recording there is to be deleted, and the one
    after it is not."""

    HOURS = 10 ** 6
    """How many hours back the server lets a computer delete. The recordings are of a day in the
    past."""

    def setUp(self):
        self.enterContext(mock.patch.object(on_the_server, "CLIENT_HOURS", self.HOURS))
        super().setUp()
        self.deleted, self.other = self.record("v", T0), self.record("v", T0 + 900)

    def goes_away(self, mount_point=False):
        """The volume is taken off. With `mount_point` an empty directory lies in its place, and
        nothing tells that from a ring without recordings."""
        self.volume.rename(self.volume.with_name("in a drawer"))
        if mount_point:
            (self.volume / "ring").mkdir(parents=True)

    def comes_back(self):
        if self.volume.exists():
            for path in sorted(self.volume.rglob("*"), reverse=True):
                path.unlink() if path.is_file() else path.rmdir()
            self.volume.rmdir()
        self.volume.with_name("in a drawer").rename(self.volume)

    def deletes(self):
        """The person has the first recording deleted. Returns what is printed."""
        _code, out, _err = self.client("delete", "--from", "2026-03-14T10:15:00Z", "--to",
                                       "2026-03-14T10:20:00Z", "--yes")
        self.changes(asked=lambda one: one.asked - deletions.AT_WORK_SECONDS)
        return out

    def changes(self, **fields):
        """Write each deletion of the list anew, with each of these fields as its function has
        it."""
        kept = deletions.entries(self.client_dirs)
        if kept:
            files.write_json(deletions.deletions_file(self.client_dirs), [dataclasses.asdict(
                dataclasses.replace(one, **{name: made(one) for name, made in fields.items()}))
                for one in kept])

    def passes(self):
        loop = client_run._Loop(self.client_dirs, 15.0, 3600.0)
        try:
            loop.step()
        finally:
            loop.close()

    def in_the_ring(self):
        return [one.name for one in ring.list_segments(pairing.ring_dir(self.client_dirs))]


class WhileItStaysPaired(ComesBack):
    def test_a_server_that_has_deleted_the_time_turns_it_away(self):
        """The deletion has left the list by then. The pass offers the recording, and deletes it by
        the answer."""
        self.goes_away(mount_point=True)
        self.assertIn("Nothing of that time was on this computer.", self.deletes())
        self.assertEqual(deletions.entries(self.client_dirs), [])
        self.comes_back()
        self.passes()
        self.assertEqual((self.arrived("acme"), self.in_the_ring()), ([self.other], [self.other]))


class WhereTheServerHasRefused(ComesBack):
    HOURS = 24

    def test_it_is_deleted_whenever_it_comes_back(self):
        """No server would turn it away. The person has been told for a week that this one has
        refused."""
        self.goes_away(mount_point=True)
        self.deletes()
        self.assertIn("The server at ", self.said())
        self.changes(closed=lambda one: one.closed - A_YEAR)
        self.passes()
        self.assertEqual(self.said(), "")
        self.comes_back()
        self.passes()
        self.assertEqual((self.arrived("acme"), self.in_the_ring()), ([self.other], [self.other]))

    def said(self):
        """What the status says of the deletion."""
        return "\n".join(line for line in self.client("status")[1].splitlines()
                         if " what this computer recorded from " in line)

    def test_also_under_a_later_pairing_for_the_same_job(self):
        self.goes_away(mount_point=True)
        self.deletes()
        self.changes(closed=lambda one: one.closed - A_YEAR)
        self.passes()
        self.assertEqual((self.client("leave")[0], self.join("acme")[0]), (0, 0))
        self.comes_back()
        self.passes()
        self.assertEqual((self.arrived("acme"), self.in_the_ring()), ([self.other], [self.other]))


class WhereNoServerWasAsked(ComesBack):
    def test_a_deletion_of_a_computer_that_was_not_paired_holds_for_the_next_pairing(self):
        """Something of the time was here, so the deletion was written down and carried out."""
        copy = (self.volume / "ring" / self.deleted).read_bytes()
        self.client("leave")
        self.assertIn("Deleted here: 1 recording", self.deletes())
        back = self.volume / "ring" / self.deleted
        back.write_bytes(copy)
        os.utime(back, (T0 + ring.PERIOD,) * 2)
        self.assertEqual(self.join("acme")[0], 0)
        self.passes()
        self.assertEqual((self.arrived("acme"), self.in_the_ring()), ([self.other], [self.other]))


class Many(ComesBack):
    def test_the_ring_is_gone_through_once_for_all_deletions_and_not_for_each(self):
        """They stay on the list for good, there is a pass every few seconds, and a ring can hold
        thousands of recordings. Of a stretch that lies before all of them none is looked at."""
        def looks(many):
            files.write_json(deletions.deletions_file(self.client_dirs), [
                dataclasses.asdict(deletions.Deletion(
                    f"{number:032x}", T0 - 9000 * number, T0 - 9000 * number + 60,
                    int(time.time()) - 3600, here=False, shut=True, request=deletions.CLOSED,
                    closed=1)) for number in range(1, many)])
            listing = mock.patch.object(ring, "list_segments", side_effect=ring.list_segments)
            with listing as listed, mock.patch.object(deletions, "recording_end") as ends:
                self.assertEqual(deletions.covered(self.client_dirs), set())
                deletions.go_on(self.client_dirs, None, None, True)
                deletions.as_they_stand(self.client_dirs)
            ends.assert_not_called()
            return listed.call_count

        self.assertEqual(looks(2), looks(30))
        self.assertEqual(len(deletions.entries(self.client_dirs)), 29)


if __name__ == "__main__":
    unittest.main()
