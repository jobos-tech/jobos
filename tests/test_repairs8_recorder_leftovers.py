"""What an unfinished write of the desktop's permission has left is removed at the next start.

On Wayland the recorder keeps a restore token of the desktop, and saves the next one each time
it opens the share. A loss of power at that moment leaves the temporary file of the write.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client.recorder import linux
from tests import test_recorder_linux as stand_ins


class Cut(BaseException):
    """The power went. Nothing that a program does about an error is done any more."""


class Leftovers(unittest.TestCase):
    """A state directory with a saved token, in which an earlier run was cut off."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.token = self.state / "portal-token"
        self.token.write_text("saved")

    def start(self):
        """The capture module as a recorder that starts makes it."""
        capture, _ = stand_ins.recorder_of(stand_ins.settings(self.root))
        self.addCleanup(capture.close)
        self.assertEqual(capture.token, self.token)

    def cut_off(self, name="portal-token"):
        """What is left of a write of the file `name` that was cut off. The write is the one
        that the holder makes, so the name is the one that it gives."""
        before = set(self.state.iterdir())
        with mock.patch.object(files.os, "replace", side_effect=Cut), \
                mock.patch.object(files.os, "unlink"), self.assertRaises(Cut):
            files.write_atomic(self.state / name, "next", private=True)
        [left] = set(self.state.iterdir()) - before
        return left

    def names(self):
        return sorted(path.name for path in self.state.iterdir())

    def test_a_start_removes_them_and_leaves_the_token(self):
        for _ in range(2):
            self.cut_off()
        # The names are drawn at random. This one has every kind of character that one can have.
        (self.state / "portal-token.k0r_qnid.tmp").write_text("next")
        self.assertEqual(len(self.names()), 4)
        self.start()
        self.assertEqual(self.names(), ["portal-token"])
        self.assertEqual(self.token.read_text(), "saved")

    def test_no_other_file_is_removed(self):
        """What other programs of JobOS have left there is theirs, and a file with nearly the
        same name is a person's."""
        kept = [self.cut_off(name).name for name in ("uploaded.json", "status.json")]
        for name in ("portal-token.tmp", "portal-token.before-my-change.tmp",
                     "portal-token.k0r_qni.tmp", "portal-token.k0r_qnidx.tmp",
                     "portal-token.k0r-qnid.tmp", "portal-token.K0R_QNID.tmp",
                     "portal-token.k0r_qnid", "portal-token.k0r_qnid.tmp.txt",
                     "portal-token-k0r_qnid.tmp", "my-portal-token.k0r_qnid.tmp",
                     "k0r_qnid.tmp"):
            (self.state / name).write_text("")
            kept.append(name)
        self.start()
        self.assertEqual(self.names(), sorted([*kept, "portal-token"]))

    def test_one_that_cannot_be_removed_is_left_and_the_recorder_starts(self):
        left = [self.cut_off() for _ in range(2)]
        remove, refused = os.unlink, []

        def refuse_one(path, **options):
            if not refused:
                refused.append(Path(path))
                raise PermissionError(13, "not allowed")
            remove(path, **options)

        with mock.patch.object(linux.os, "unlink", refuse_one):
            self.start()
        self.assertEqual([path for path in left if path.exists()], refused)

    def test_a_directory_that_cannot_be_read_does_not_keep_the_recorder_from_starting(self):
        left = self.cut_off()
        with mock.patch.object(linux.os, "listdir", side_effect=PermissionError(13, "no")):
            self.start()
        self.assertTrue(left.exists())


if __name__ == "__main__":
    unittest.main()
