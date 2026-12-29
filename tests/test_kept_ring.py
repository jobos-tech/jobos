"""The recordings that a person kept when JobOS was taken off a computer, and a JobOS that comes
later.

`jobos uninstall` leaves two notes with them: which of them a server has, and that the person keeps
them. A pairing that is made afterward sends none of them and removes none, whichever server and
job it is for."""

import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import pairing
from jobos.client import run as client_run
from tests import test_pairing_since as since

T0 = since.T0


class Kept(since.AnotherJob):
    """A computer that has recorded for acme. The server has two of its three recordings. JobOS was
    taken off, and the person has kept them."""

    def setUp(self):
        super().setUp()
        self.sent = [self.record("v", T0), self.record("v", T0 + 300)]
        self.assertEqual(self.client("upload", "--once")[0], 0)
        self.sent = [name for name in self.sent if name in self.in_the_ring()]
        self.sent += [self.record("a", T0)]
        self.assertEqual(self.client("upload", "--once")[0], 0)
        self.unsent = self.record("v", T0 + 600)
        pairing.clear(self.client_dirs)
        pairing.keep(self.client_dirs)

    def in_the_ring(self):
        return [one.name for one in ring.list_segments(pairing.ring_dir(self.client_dirs))]

    def where(self):
        """The recordings that were set aside, by the directory in which each is."""
        aside = client_run.set_aside_dir(self.client_dirs)
        return {path.name.partition("-")[0][15:] + path.name[path.name.index("-"):]:
                sorted(one.name for one in path.iterdir()) for path in aside.iterdir()}

    def all_are_moved(self, job):
        """The computer is paired for `job`. What a server has is not deleted, as it is where the
        person has only left the job before."""
        self.assertEqual(sorted(self.in_the_ring()), sorted([*self.sent, self.unsent]))
        code, out, err = self.join(job)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("3 recordings (6.0 KB) that were made for acme were moved to "
                      f"{client_run.set_aside_dir(self.client_dirs)}: 2 that a server has, and 1 "
                      "that was never sent. Nothing there is sent to this server.\n", out)
        self.assertEqual(self.in_the_ring(), [])
        self.assertEqual(self.where(), {".sent-acme": sorted(self.sent), "-acme": [self.unsent]})
        self.assertFalse(pairing.is_kept(self.client_dirs))
        sent = self.record("v", since.GLOBEX + 200)
        self.assertIn("Sent 1 recording", self.client("upload", "--once")[1])
        self.assertIn(sent, self.arrived(job))
        self.assertNotIn(self.unsent, self.arrived(job))

    def test_a_pairing_for_another_job_moves_all_of_them_aside(self):
        self.all_are_moved("globex")

    def test_and_so_does_one_for_the_same_server_and_the_same_job(self):
        self.all_are_moved("acme")

    def said_of(self, *kept):
        """What `join` says where the ring has these recordings, and the place that it names."""
        for name in {*self.in_the_ring()} - {*kept}:
            files.remove(pairing.ring_dir(self.client_dirs) / name)
        out = self.join("globex")[1]
        [where] = client_run.set_aside_dir(self.client_dirs).iterdir()
        return out.partition("\n")[2], where

    def test_where_a_server_has_each_of_them_that_is_said(self):
        out, where = self.said_of(*self.sent)
        self.assertEqual(out, "2 recordings (4.0 KB) that were made for acme were moved to "
                              f"{where}. A server has them. Nothing there is sent to this "
                              "server.\n")

    def test_and_where_there_is_one(self):
        out, where = self.said_of(self.sent[0])
        self.assertEqual(out, "1 recording (2.0 KB) that was made for acme was moved to "
                              f"{where}. A server has it. Nothing there is sent to this server.\n")

    def test_where_no_server_has_any_it_is_said_as_of_a_job_that_the_person_has_left(self):
        out, where = self.said_of(self.unsent)
        self.assertEqual(out, "1 recording (2.0 KB) that was made for acme and never sent was "
                              f"moved to {where}. Nothing there is sent to this server.\n")

    def test_where_the_ring_is_away_then_a_pass_sets_them_aside_and_removes_none(self):
        """On a disk that is attached again later. The pairing is for the same server and job."""
        aside, all_of_them = self.volume.with_name("in a drawer"), self.in_the_ring()
        self.volume.rename(aside)
        self.assertIn("could not look for recordings", self.join("acme")[1])
        aside.rename(self.volume)
        arrived = self.arrived("acme")
        self.record("v", since.GLOBEX + 200)
        self.record("a", since.GLOBEX + 200)
        self.assertEqual(self.client("upload", "--once")[0], 0)
        self.assertEqual([name for names in self.where().values() for name in names],
                         sorted(all_of_them))
        self.assertNotIn(self.unsent, self.arrived("acme"))
        self.assertEqual(len(self.arrived("acme")), len(arrived) + 2)

    def test_a_pairing_that_cannot_be_made_leaves_them_and_the_note(self):
        with mock.patch.object(files, "move", side_effect=PermissionError(13, "is in use")):
            self.assertEqual(self.join("acme")[0], 1)
        self.assertEqual(sorted(self.in_the_ring()), sorted([*self.sent, self.unsent]))
        self.assertTrue(pairing.is_kept(self.client_dirs))
        self.assertEqual(client_run.delivered(pairing.ring_dir(self.client_dirs),
                                              client_run.uploaded_file(self.client_dirs)),
                         set(self.sent))

    def test_the_note_says_as_before_for_whom_and_since_when_they_were_recorded(self):
        path = pairing.recorded_for_file(self.client_dirs)
        noted = json.loads(path.read_text("utf-8"))
        self.assertEqual((pairing.recorded_for(self.client_dirs), noted["kept"]),
                         ({"server": self.url, "job": "acme"}, True))
        # One that an earlier JobOS wrote has no moment in it: the time of the file says it.
        files.write_json(path, {"server": self.url, "job": "acme"})
        since.os.utime(path, (T0 - 5, T0 - 5))
        pairing.keep(self.client_dirs)
        self.assertEqual(json.loads(path.read_text("utf-8")),
                         {"server": self.url, "job": "acme", "since": T0 - 5, "kept": True})

    def test_a_ring_of_which_nobody_knows_for_whom_it_is_can_be_kept_too(self):
        path = pairing.recorded_for_file(self.client_dirs)
        for noted in (None, ["x"], {"job": "acme"}):
            with self.subTest(noted):
                files.remove(path) if noted is None else files.write_json(path, noted)
                self.assertFalse(pairing.is_kept(self.client_dirs))
                pairing.keep(self.client_dirs)
                self.assertTrue(pairing.is_kept(self.client_dirs))
                self.assertIsNone(pairing.recorded_for(self.client_dirs))


if __name__ == "__main__":
    unittest.main()
