"""What a run that was cut off in the middle of a write has left is removed at the start."""

import os
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client.recorder import AlreadyRunning
from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as shared

T0 = shared.T0


class Cut(BaseException):
    """The power went. Nothing that a program does about an error is done any more."""


class Leftovers(shared.Case):
    """A ring and a state directory in which an earlier run ended between the writing of a
    temporary file and its move into place."""

    def setUp(self):
        super().setUp()
        self.state = self.cfg["state_dir"]
        os.mkdir(self.state)

    def cut_off(self, directory, name):
        """What is left of a write of the file `name` that was cut off, by its path. The
        write is the one that the recorder makes, so the name is the one that it gives."""
        before = set(os.listdir(directory))
        with mock.patch.object(files.os, "replace", side_effect=Cut), \
                mock.patch.object(files.os, "unlink"), self.assertRaises(Cut):
            files.write_json(os.path.join(directory, name), {"state": "running"})
        [left] = set(os.listdir(directory)) - before
        self.assertNotEqual(left, name)
        return os.path.join(directory, left)

    def put(self, directory, *names):
        for name in names:
            with open(os.path.join(directory, name), "w", encoding="utf-8") as out:
                out.write("{}")
        return names

    def test_a_start_removes_them_from_the_ring(self):
        """Of the status and of the kept sizes of the sound tracks, each as often as a run
        was cut off."""
        left = [self.cut_off(self.root, name)
                for name in ("status.json", "status.json", "tracks.json")]
        self.new_ring()
        self.assertEqual([path for path in left if os.path.exists(path)], [])
        self.assertEqual(os.listdir(self.root), [S.LOCK])

    def test_a_start_removes_what_is_left_of_the_capture_modules_status(self):
        """It is written in the state directory, where other programs of JobOS write too."""
        left = self.cut_off(self.state, "capture.json")
        others = [self.cut_off(self.state, name) for name in ("uploaded.json", "status.json")]
        self.new_ring()
        self.assertFalse(os.path.exists(left))
        self.assertEqual([path for path in others if not os.path.exists(path)], [])

    def test_a_start_removes_what_is_left_of_the_note_of_the_ring(self):
        note = os.path.join(self.state, "the note.json")
        left = self.cut_off(self.state, "the note.json")
        self.new_ring(note_path=note)
        self.assertFalse(os.path.exists(left))

    def test_a_status_that_is_written_elsewhere_is_looked_for_there(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.mkdir(elsewhere)
        left = self.cut_off(elsewhere, "recorder-status.json")
        of_another_name = self.cut_off(self.root, "status.json")
        self.new_ring(status_path=os.path.join(elsewhere, "recorder-status.json"))
        self.assertFalse(os.path.exists(left))
        self.assertTrue(os.path.exists(of_another_name))

    def test_no_other_file_is_removed(self):
        shared.put(self.root, "v", T0)
        shared.put(self.root, "a", T0)
        kept = self.put(
            self.root, "status.json", "tracks.json", S.LOCK, "status.json.tmp",
            "status.json.before-my-change.tmp", "status.json.k0r_qni.tmp",
            "status.json.k0r_qnidx.tmp", "status.json.k0r-qnid.tmp", "status.json.k0r_qnid",
            "status.json.k0r_qnid.tmp.txt", "my-status.json.k0r_qnid.tmp",
            "status.jsonl.k0r_qnid.tmp", "notes.json.k0r_qnid.tmp", "k0r_qnid.tmp",
            "window.json.k0r_qnid.tmp",     # a name as long as the status file's
            "capture.json.k0r_qnid.tmp",
            ring.segment_name("a", T0 + 300) + ".k0r_qnid.tmp")
        self.new_ring()
        self.assertEqual(sorted(os.listdir(self.root)),
                         sorted([*kept, ring.segment_name("v", T0), ring.segment_name("a", T0)]))

    def test_one_that_cannot_be_removed_is_left_and_the_recorder_starts(self):
        left = [self.cut_off(self.root, name) for name in ("status.json", "status.json")]
        real, refused = os.remove, []

        def remove(path):
            if not refused:
                refused.append(path)
                raise PermissionError(13, "in use")
            real(path)

        with mock.patch.object(S.os, "remove", remove):
            made = self.new_ring()
        self.assertIsNotNone(made.lock)
        self.assertEqual([path for path in left if os.path.exists(path)], refused)

    def test_a_directory_that_cannot_be_read_does_not_keep_the_recorder_from_starting(self):
        left = self.cut_off(self.root, "status.json")
        real = os.listdir

        def listing(path):
            if os.fspath(path) == self.state:
                raise PermissionError(13, "not allowed")
            return real(path)

        with mock.patch.object(S.os, "listdir", listing):
            self.assertIsNotNone(self.new_ring().lock)
        self.assertFalse(os.path.exists(left))

    def test_a_recorder_that_is_refused_the_ring_removes_nothing(self):
        """The recorder that has the ring may be about to move such a file into place."""
        left = self.cut_off(self.root, "status.json")
        holds = S.claim(self.root)
        self.addCleanup(holds.close)
        with self.assertRaises(AlreadyRunning):
            S.Ring(self.cfg)
        self.assertTrue(os.path.exists(left))


if __name__ == "__main__":
    unittest.main()
