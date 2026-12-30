"""What a loss of power leaves of the recordings.

What a program writes is in the memory of the system at first, for half a minute and longer, and a
loss of power takes it from there. No test can cut the power. So the disk is pretended here: it has
of each file what was in it when the file was last written out to the disk, and nothing of a file
that never was.
"""

import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client.uploader import Uploader
from tests import test_segment_end as recordings


class Disk:
    """The disk under the recordings in `directory`, from now to the end of the test."""

    def __init__(self, case, directory):
        self.directory, self.has = Path(directory), {}
        self.refuses = None         # the error with which it takes nothing
        self.written = []           # the names of the files that were written out, in their order
        self.sync = os.fsync
        case.enterContext(mock.patch.object(os, "fsync", self.fsync))

    def fsync(self, handle):
        found = os.fstat(handle)
        for path in self.recordings():
            if os.path.samestat(found, path.stat()):
                if self.refuses is not None:
                    raise self.refuses
                self.written.append(path.name)
                self.has[path.name] = path.read_bytes()
        self.sync(handle)

    def recordings(self):
        return [path for path in self.directory.iterdir() if ring.parse_name(path.name)]

    def cut(self):
        """The power goes and comes back: of each file there is what the disk had."""
        for path in self.recordings():
            if path.read_bytes() != self.has.get(path.name, b""):
                path.write_bytes(self.has.get(path.name, b""))


class OnceTheServerHasIt(unittest.TestCase):
    """The server's word that it has a recording lets the ring drop its file. Until that has
    happened both have one, and the recorder sends a file again that has changed since."""

    def setUp(self):
        self.ring = self.enterContext(tempfile.TemporaryDirectory())
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()), "sent.json")
        self.disk = Disk(self, self.ring)
        self.server = recordings.Server()
        self.names = [ring.segment_name(ring.VIDEO, recordings.T0 + 300 * number)
                      for number in range(2)]
        self.film = recordings.BEGINNING + recordings.END
        for name in self.names:
            Path(self.ring, name).write_bytes(self.film)
            self.disk.has[name] = recordings.BEGINNING      # what an earlier pass wrote out

    def sends(self):
        """What the server takes in a pass of the uploader over a ring that nobody writes."""
        self.server.got.clear()
        Uploader(self.server, self.ring, self.state).run_once(quiet=0)
        return self.server.got

    def test_the_file_is_on_the_disk_before_the_server_hears_of_it(self):
        asked = self.server.upload_stands

        def stands(name, *given):
            self.assertEqual(self.disk.has.get(name), self.film)
            return asked(name, *given)

        with mock.patch.object(self.server, "upload_stands", stands):
            self.assertEqual(self.sends(), [(name, self.film) for name in self.names])

    def test_no_shorter_file_takes_its_place_after_a_loss_of_power(self):
        """The newest file of a track stays in the ring once it is delivered."""
        self.assertEqual(len(self.sends()), 2)
        self.disk.cut()
        self.assertEqual(self.sends(), [])
        self.assertEqual(Path(self.ring, self.names[1]).read_bytes(), self.film)

    def test_one_that_the_disk_does_not_take_is_sent_all_the_same(self):
        self.disk.refuses = OSError(errno.EIO, "Input/output error")
        self.assertEqual(self.sends(), [(name, self.film) for name in self.names])

    def test_nor_does_one_wait_that_is_closed_to_writers(self):
        opened = open

        def refused(path, mode="r", *given, **named):
            if "+" in mode:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return opened(path, mode, *given, **named)

        with mock.patch.object(files, "open", refused, create=True), \
                mock.patch.object(files, "PATIENCE", 0):
            self.assertEqual(self.sends(), [(name, self.film) for name in self.names])


if __name__ == "__main__":
    unittest.main()
