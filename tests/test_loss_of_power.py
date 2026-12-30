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


class WhileItIsRecorded(recordings.Recording):
    """The recorder's passes over files that stand-ins for its encoders write."""

    def setUp(self):
        super().setUp()
        self.disk = Disk(self, self.root)

    def on_the_disk(self, encoders=None):
        """Of each of these encoders, whether the disk has all that it has written so far."""
        return [self.disk.has.get(one.path.name) == one.path.read_bytes()
                for one in encoders or self.encoders]

    def goes_on(self, seconds):
        """The recording goes on for so long, and each encoder writes something at its end."""
        self.moment += seconds
        for encoder in self.encoders:
            if encoder.code is None:
                encoder.write(b"more")

    def next_files(self):
        """Steps from the end of a period to the moment at which both older encoders have ended."""
        def period_ends():
            self.moment = recordings.T0 + 301.0

        def they_end():
            for encoder in self.encoders[:2]:
                encoder.finish()

        return period_ends, they_end

    def test_what_is_recorded_is_written_out_every_five_seconds(self):
        """Passes come more often than that where something happens, and wake no disk for it."""
        found = []

        def step(seconds):
            def looks():
                found.append((self.on_the_disk(), len(self.disk.written)))
                self.goes_on(seconds)
            return looks

        self.record(*map(step, (5, 4, 0.75, 0.25, 0)))
        self.assertEqual(found, [([False] * 2, 0), ([True] * 2, 2), ([False] * 2, 2),
                                 ([False] * 2, 2), ([True] * 2, 4)])

    def test_a_clock_that_was_set_back_holds_it_up_no_longer(self):
        found = []
        self.record(lambda: self.goes_on(5), lambda: self.goes_on(-8),
                    lambda: found.extend(self.on_the_disk()))
        self.assertEqual(found, [True] * 2)

    def test_the_end_of_a_file_that_was_closed_is_written_out_as_well(self):
        """The next file is open by the time of the next pass, and nobody names the one before it
        any more."""
        found = []
        self.record(*self.next_files(), lambda: found.extend(self.on_the_disk()),
                    lambda: self.goes_on(5), lambda: found.extend(self.on_the_disk()),
                    self.disk.written.clear, lambda: self.goes_on(5), lambda: None)
        self.assertEqual(len(self.encoders), 4)
        self.assertEqual(found[4:], [True] * 4)
        self.assertEqual(set(self.disk.written), {one.path.name for one in self.encoders[2:]},
                         "a closed file is written out once more, and not for ever")

    def test_so_is_that_of_one_that_was_closed_right_after_it_was_written_out(self):
        """The encoder has ended by itself before the next pass, which finds no file of it open."""
        found = []
        self.record(lambda: self.goes_on(5), lambda: self.encoders[0].finish(), lambda: None,
                    lambda: self.goes_on(5), lambda: found.extend(self.on_the_disk(
                        self.encoders[:1])))
        self.assertEqual(found, [True])

    def test_nothing_is_missing_once_the_recorder_has_ended(self):
        self.record(lambda: self.goes_on(5), lambda: self.goes_on(1))
        self.assertEqual([encoder.code for encoder in self.encoders], [255] * 2)
        self.assertEqual(self.on_the_disk(), [True] * 2)

    def test_a_disk_that_does_not_take_it_ends_no_recorder(self):
        """The encoder meets the same disk, and what becomes of that is seen where it is."""
        self.disk.refuses = OSError(errno.EIO, "Input/output error")
        states = []
        self.record(lambda: self.goes_on(5), lambda: states.extend(
            files.read_json(self.cfg["status_path"])[track]["state"]
            for track in ("video", "audio")))
        self.assertEqual(states, ["running"] * 2)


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
