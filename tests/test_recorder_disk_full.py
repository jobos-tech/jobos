"""A recorder whose disk has too little room. It writes nothing until there is more, because it
would take what the person's other programs need. It deletes nothing for the sake of room that
something else has taken, it says why nothing is recorded, and it goes on by itself."""

import errno
import inspect
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client import pairing
from jobos.client.recorder import supervisor as S
from tests import test_recorder_ring_away as away
from tests import test_recorder_supervisor as shared

LEAST = 2 * 1024 ** 3
AGAIN = LEAST + 256 * 1024 ** 2


class OnASmallDisk(away.OnAVolume):
    """A recorder in the default ring, whose disk has `free` bytes free. The ring has a recording of
    each track from the hour before."""

    def setUp(self):
        super().setUp()
        self.settings()
        self.free = LEAST
        self.enterContext(mock.patch.object(S, "disk_free", lambda _path: self.free))
        self.default.mkdir(parents=True, exist_ok=True)
        self.kept = [shared.put(self.default, track, shared.T0 - 300 * back, 1000)
                     for back in (12, 11, 10) for track in (ring.VIDEO, ring.AUDIO)]

    def recorder(self, **settings):
        self.cfg = S.load_config(self.file)
        return (self.new_ring if "capture" in settings else self.capturing_ring)(**settings)

    def has(self, free):
        """That so much is free from now on."""
        def happens():
            self.free = free
        return happens

    def records(self, whether):
        """That both writers run by now, or that none does and the status says why."""
        def look():
            status = self.says(self.default)
            self.assertEqual([writer.proc is not None for writer in self.made.writers],
                             [whether] * 2)
            self.assertEqual("disk_full" in status, not whether)
            self.assertEqual(status["capture"]["gate"], "recording" if whether else "disk_full")
        return look

    def goes_through(self, *happens, **settings):
        self.made = self.recorder(**settings)
        self.passes(self.made, *happens)
        return self.made


class WhenItStops(OnASmallDisk):
    def test_it_records_down_to_the_limit(self):
        self.goes_through(self.records(True), self.has(LEAST), self.records(True))
        self.assertEqual(self.stopped, ["video", "audio"], "at its end alone")

    def test_below_the_limit_it_closes_its_files_and_deletes_nothing(self):
        def look():
            self.assertEqual(self.stopped, ["video", "audio"])
            status = self.says(self.default)
            self.assertEqual(status["disk_full"], {"least": LEAST, "again": AGAIN})
            self.assertEqual((status["signal"], status["disk_free_bytes"]), ("", LEAST - 1))
            self.assertEqual([status[track]["state"] for track in ("video", "audio")],
                             ["no_signal"] * 2)
            self.assertEqual(status["pruned"], {"files": 0, "bytes": 0})

        self.goes_through(self.has(LEAST - 1), look, self.has(0), self.records(False))
        self.assertEqual([path for path in self.kept if not os.path.exists(path)], [])
        self.assertIn("the disk of the ring has less than 2147483648 bytes free, so nothing is "
                      "recorded until it has 2415919104", self.log_text())

    def test_where_there_is_no_room_from_the_beginning_no_writer_begins_a_file(self):
        self.free = LEAST - 1
        self.goes_through(self.records(False), self.records(False))
        self.assertEqual(self.started, [])

    def test_it_goes_on_by_itself_once_there_is_somewhat_more_than_the_limit(self):
        """At the limit itself it would stop and begin with every file that another program writes
        and removes."""
        self.goes_through(self.has(LEAST - 1), self.records(False), self.has(LEAST),
                          self.records(False), self.has(AGAIN - 1), self.records(False),
                          self.has(AGAIN), self.records(True), self.has(LEAST),
                          self.records(True))
        self.assertEqual(len(self.started), 4)
        self.assertIn("the disk of the ring has room again", self.log_text())

    def test_the_setting_counts(self):
        self.free = 5000
        self.goes_through(self.records(True), min_free_bytes=5000).lock.close()
        self.free = 0
        self.goes_through(self.records(True), min_free_bytes=0)

    def test_a_disk_that_does_not_say_what_it_has_free_changes_nothing(self):
        self.goes_through(self.has(None), self.records(True), self.has(LEAST - 1),
                          self.records(False), self.has(None), self.records(False))

    def test_without_a_capture_module(self):
        with mock.patch.object(S, "display_alive", return_value=True):
            self.goes_through(self.records(True), self.has(LEAST - 1), self.records(False),
                              self.has(AGAIN), self.records(True), capture="none", display=":7",
                              far_source="far.monitor", near_source="mic")


class BesideWhatElseKeepsItFromRecording(OnASmallDisk):
    def setUp(self):
        super().setUp()
        self.free = LEAST - 1

    def gate(self, word):
        def look():
            status = self.says(self.default)
            self.assertEqual((status["capture"]["gate"], "disk_full" in status), (word, True))
        return look

    def test_the_pause_and_the_pairing_come_first(self):
        paused, paired = pairing.paused_flag(self.dirs), pairing.paired_flag(self.dirs)
        self.goes_through(self.gate("disk_full"), paused.touch, self.gate("paused"),
                          paired.unlink, self.gate("unbound"))

    def test_the_word_of_the_module_stands(self):
        def locks():
            self.made.capture.answer = ""       # and its report says `paused`

        self.goes_through(self.gate("disk_full"), locks, self.gate("paused"))

    def test_while_the_ring_is_away_nobody_knows_of_its_disk(self):
        self.settings(root=self.named)
        self.passes(made := self.recorder(), lambda: self.assertEqual(
            self.says(self.default)["capture"]["gate"], "ring_away"))
        self.assertEqual(made.capture.asked, ["close"])


class HowMuchIsFree(unittest.TestCase):
    def test_the_system_is_asked(self):
        look = inspect.unwrap(S.disk_free)      # `tests/__init__.py` has another in its place
        with mock.patch.object(S.shutil, "disk_usage",
                               return_value=types.SimpleNamespace(free=77)) as usage:
            self.assertEqual(look("/a/ring"), 77)
        usage.assert_called_once_with("/a/ring")
        with tempfile.TemporaryDirectory() as directory:
            self.assertGreater(look(directory), 0)
            self.assertIsNone(look(os.path.join(directory, "no such directory")))


class WhatTheDocumentsSay(unittest.TestCase):
    def test_the_limits_are_those_of_the_recorder(self):
        root = Path(__file__).resolve().parent.parent
        for name, more in (("ARCHITECTURE.md", "2 GiB are free"),
                           ("docs/privacy.md", f"2 GiB ({LEAST}) without it")):
            with self.subTest(name):
                text = " ".join((root / name).read_text(encoding="utf-8").split())
                self.assertIn(more, text)
                self.assertIn("256 MiB more", text)
        self.assertEqual((S.defaults()["min_free_bytes"], S.MORE_ROOM), (LEAST, AGAIN - LEAST))


class TheStatusOnADiskWithoutAnyRoom(shared.Case):
    """There is no room for a second file beside the old one. That one would go on saying that the
    recorder records."""

    def setUp(self):
        super().setUp()
        self.made = self.new_ring()
        self.path = Path(self.cfg["status_path"])

    def write(self, *writers, error=None):
        status = self.made.status([{"state": state} for state in writers])
        with mock.patch.object(S.files.tempfile, "mkstemp", side_effect=error) \
                if error else mock.MagicMock():
            self.made.write_status(status)
        return status

    def test_the_new_one_takes_the_place_of_the_old_one(self):
        self.write("running", "running")
        before = self.path.stat()
        self.made.disk_full = True
        status = self.write("no_signal", "no_signal",
                            error=OSError(errno.ENOSPC, "No space left on device"))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), status)
        self.assertIn("disk_full", status)
        after = self.path.stat()
        self.assertEqual(after.st_ino, before.st_ino)
        self.assertLess(after.st_size, before.st_size, "it needs no room that was not its own")
        self.write("running", "running")
        self.assertEqual(self.says(), ["running"] * 2, "with room again a file of its own")

    def says(self):
        found = json.loads(self.path.read_text(encoding="utf-8"))
        return [found[track]["state"] for track in ("video", "audio")]

    def test_any_other_error_leaves_the_old_one(self):
        self.write("running", "running")
        self.write("no_signal", "no_signal", error=PermissionError(errno.EACCES, "denied"))
        self.assertEqual(self.says(), ["running"] * 2)

    def test_where_there_is_none_yet_the_recorder_goes_on_without(self):
        self.write("running", "running", error=OSError(errno.ENOSPC, "No space left on device"))
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
