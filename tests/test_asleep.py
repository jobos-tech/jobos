"""What is recorded, and what is said of it, where the computer slept while a file was open."""

import math
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths, ring
from jobos.client import deletions, uploader
from jobos.client.api import Api
from jobos.client.recorder import listening
from jobos.client.uploader import Uploader
from jobos.server import timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
FFMPEG = shutil.which("ffmpeg")


def element(identifier, content, size=None):
    """An element of a Matroska file. Its size is written in eight bytes, as ffmpeg does it, and
    with "unknown" it is the one that stands for a size nobody knows yet."""
    written = b"\x01" + (b"\xff" * 7 if size == "unknown" else len(content).to_bytes(7, "big"))
    return bytes.fromhex(identifier) + written + content


def recording(seconds=None, unit=1_000_000, form=">d", size=None):
    """A file as ffmpeg leaves it: a head, in which a closed one says its length, and one cluster.
    Before its data the head names the places of its parts, by their identifiers."""
    said = b"" if seconds is None else element(
        "4489", struct.pack(form, seconds * 1_000_000_000 / unit))
    return (element("1a45dfa3", element("4282", b"matroska"))
            + element("18538067", b"", size="unknown")
            + element("114d9b74", element("4dbb", element("53ab", bytes.fromhex("1549a966"))))
            + element("1549a966", element("2ad7b1", unit.to_bytes(4, "big")) + said, size=size)
            + ring.CLUSTER + b"pictures")


class Ring(unittest.TestCase):
    """A ring of a paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dirs = paths.Dirs(*(self.tmp / name for name in ("config", "data", "state")))
        self.root = self.dirs.data / "ring"
        self.root.mkdir(parents=True)

    def file(self, track, start, lasts, written, **more):
        """A closed segment of so many seconds that was last written `written` seconds after its
        beginning."""
        path = self.root / ring.segment_name(track, start)
        path.write_bytes(recording(lasts, **more))
        os.utime(path, (start + written, start + written))
        return path


class WhereAFileEnds(Ring):
    def end(self, lasts, written, **more):
        path = self.file("v", T0, lasts, written, **more)
        found = uploader.recording_end(path, T0, path.stat().st_mtime)
        return found - T0

    def test_a_file_that_was_closed_after_the_wake_ends_where_the_computer_fell_asleep(self):
        """The lid was closed after 40 seconds and opened two minutes later. ffmpeg writes the end
        of the file then."""
        self.assertEqual(self.end(39.95, 160.3), 40)
        self.assertEqual(self.end(40.0, 160.3), 40, "whole seconds are not rounded up")
        self.assertEqual(self.end(0.0, 160.3), 0, "asleep with the first picture")

    def test_any_other_file_ends_with_its_last_write(self):
        """A writer closes a file some seconds after the last picture, where it waited for the next
        one. Nothing is moved by that."""
        self.assertEqual(self.end(300.02, 300.4), 300)
        self.assertEqual(self.end(290.5, 300.4), 300)
        self.assertEqual(self.end(290.3, 300.4), 291, "more than ten seconds")

    def test_a_file_that_does_not_say_its_length_ends_with_its_last_write(self):
        """Its writer was killed. What it wrote last is the end then, also with a sleep before the
        kill, of which nobody knows here."""
        self.assertEqual(self.end(None, 160.3), 160)

    def test_the_length_is_read_as_any_writer_can_have_written_it(self):
        self.assertEqual(self.end(40.0, 160.3, unit=100_000), 40)
        self.assertEqual(self.end(40.0, 160.3, form=">f"), 40)

    def test_a_length_that_cannot_be_one_is_not_taken(self):
        for lasts in (math.nan, math.inf, -5.0):
            with self.subTest(lasts):
                self.assertEqual(self.end(lasts, 160.3), 160)

    def test_a_file_that_cannot_be_followed_ends_with_its_last_write(self):
        whole = recording(40.0)
        path = self.root / ring.segment_name("v", T0)
        for what, content in (("no recording", b"\x00" * 200), ("nothing", b""),
                              ("cut off in the length", whole[:whole.index(b"\x44\x89") + 12]),
                              ("a length of three bytes",
                               whole.replace(element("4489", struct.pack(">d", 40_000.0)),
                                             element("4489", b"abc")))):
            with self.subTest(what):
                path.write_bytes(content)
                self.assertEqual(uploader.recording_end(path, T0, T0 + 160.3), T0 + 160)
        path.unlink()
        self.assertEqual(uploader.recording_end(path, T0, T0 + 160.3), T0 + 160)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_what_ffmpeg_writes_is_understood(self):
        """Both kinds of files, with the recorder's own options for one."""
        for track, source, codec in (
                ("v", "testsrc=s=64x48:r=10", ["libx264", "-preset", "ultrafast"]),
                ("a", "sine=r=48000", ["libopus"])):
            with self.subTest(track):
                path = self.root / ring.segment_name(track, T0)
                subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                                source, "-t", "7", f"-c:{track}", *codec, "-flush_packets", "1",
                                "-f", "matroska", "-cluster_time_limit", "1000", str(path)],
                               check=True)
                self.assertAlmostEqual(listening.length(path), 7, delta=0.1)
                self.assertIn(uploader.recording_end(path, T0, T0 + 200.0), (T0 + 7, T0 + 8))


class WhatADeletionTakes(Ring):
    def held(self, *stretch):
        return [one.path for one in deletions.held(self.dirs, *stretch, closed=True)]

    def test_the_time_after_the_wake_is_not_in_the_file_from_before_the_sleep(self):
        before = self.file("a", T0, 40.0, 160.3)
        after = self.file("a", T0 + 160, 140.0, 140.2)
        self.assertEqual(self.held(T0 + 40, T0 + 60), [before])
        self.assertEqual(self.held(T0 + 41, T0 + 160), [])
        self.assertEqual(self.held(T0 + 160, T0 + 170), [after])

    def test_a_file_that_was_last_written_before_the_stretch_is_not_opened(self):
        """A ring can hold thousands, and a deletion that waits for its server looks at them again
        in every pass."""
        for number in range(5):
            self.file("v", T0 + 300 * number, 299.0, 300.0)
        with mock.patch.object(listening, "length", return_value=None) as read:
            self.assertEqual(len(self.held(T0 + 1000, T0 + 1300)), 2)
        self.assertEqual(read.call_count, 2)


class WhatTheTimelineShows(Ring):
    """The ring on one side, a server with its records on the other."""

    def setUp(self):
        super().setUp()
        self.store = Store(self.tmp / "server" / "server.db")
        self.addCleanup(self.store.close)
        self.server = make_server(Service(self.store, Archive(self.tmp / "server"), "owner"))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.store.add_job("acme")
        _client, token = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.api = Api("http://%s:%s" % self.server.server_address[:2], token)
        self.addCleanup(self.api.close)

    def stretches(self):
        Uploader(self.api, self.root, self.tmp / "uploaded.json",
                 clock=lambda: T0 + 3600.0).run_once()
        return [(found["start"] - T0, found["end"] - T0)
                for found in timeline.stretches(self.store, "acme")]

    def test_a_sleep_within_a_period_is_a_gap(self):
        for track in "va":
            self.file(track, T0, 40.0, 160.3)
            self.file(track, T0 + 161, 138.9, 139.2)
        self.assertEqual(self.stretches(), [(0, 40), (161, 300)])

    def test_a_sleep_over_the_end_of_a_period_is_a_gap(self):
        """The last write lies past what a segment of that name can reach, so the server would take
        the recording for one to the end of its period."""
        for track in "va":
            self.file(track, T0, 250.0, 1450.3)
            self.file(track, T0 + 1451, 48.9, 49.2)
        self.assertEqual(self.stretches(), [(0, 250), (1451, 1500)])


if __name__ == "__main__":
    unittest.main()
