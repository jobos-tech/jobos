"""What becomes of the recordings of calls while the disk of the server is full: they wait for room,
and none of them is given up for it."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import engines, meetings, transcribe
from tests.test_server_transcribe import MakerCase, needs_tools, tone
from tests.text_pass_case import Said

QUARTER = 900

WAITS = ("The disk of this computer has no room left for the server, which tries again a quarter "
         "of an hour later at the earliest.")

FULL = [OSError(number, os.strerror(number)) for number in (errno.ENOSPC, errno.EDQUOT)]
"""A disk that has no room for anybody, and one of which this account may use no more."""

ALWAYS_FULL = Path("/dev/full")
"""A device of Linux that has no room for what is written to it."""


@needs_tools
class Recordings(MakerCase):
    def setUp(self):
        super().setUp()
        self.said = Said(self)
        self.identifier = self.meeting(periods=1)

    def waits(self) -> None:
        """Nothing is noted against the recording, whose wait is said and is over after this."""
        self.assertIsNone(self.maker.child)
        self.assertIsNone(self.row())
        given = meetings.given(self.store, self.store.meeting("acme", self.identifier))
        self.assertEqual((given["transcript"], given["reason"]), ("waiting", WAITS))
        self.maker.tend()
        self.assertIsNone(self.maker.child, "a quarter of an hour goes by first")
        self.assertAlmostEqual(self.maker._next - time.monotonic(), QUARTER, delta=30)
        self.maker._next = time.monotonic()

    def is_heard(self) -> None:
        self.until(lambda: self.state_of(self.identifier) == "ready")
        self.assertIsNone(self.store.heard.held())

    def test_one_whose_child_cannot_be_started_waits_and_is_heard_once_there_is_room(self):
        for full in FULL * 2:
            with mock.patch.object(files, "write_json", side_effect=full):
                self.maker.tend()
            self.waits()
        self.assertEqual(len(self.said.of("not begun, because the disk is full; it waits again")),
                         4)
        self.is_heard()

    def test_every_other_error_of_the_start_is_the_failure_that_it_was(self):
        for number in (errno.EIO, errno.EACCES):
            with mock.patch.object(files, "write_json",
                                   side_effect=OSError(number, os.strerror(number))):
                self.maker.tend()
        self.assertEqual((self.row()["tries"], self.store.heard.held()), (2, None))
        self.assertEqual(self.state_of(self.identifier), "failed")

    def ends(self, status: int) -> None:
        """A child is started that ends at once with this status and says nothing else."""
        child = mock.Mock(pid=None, returncode=status, stdin=io.BytesIO())
        child.poll.return_value = status
        with mock.patch.object(subprocess, "Popen", return_value=child):
            self.maker.tend()
        self.maker.tend()

    def test_so_does_one_whose_child_finds_the_disk_full(self):
        """There can be room for the task of a child and none for the sound that it takes apart."""
        for _ in range(3):
            self.ends(transcribe.FULL)
            self.waits()
        self.assertEqual(len(self.said.of("ended, because the disk is full; it waits again")), 3)
        self.is_heard()

    def test_what_the_child_has_written_goes_before_the_records_are_told(self):
        """They lie on the same disk as a rule, and what goes makes the room for it."""
        held, there = self.store.heard.hold, []

        def hold(sentence):
            there.extend((self.state / "transcribe").iterdir())
            held(sentence)

        with mock.patch.object(self.store.heard, "hold", hold):
            self.ends(transcribe.FULL)
        self.assertEqual(there, [])
        self.waits()

    def test_every_other_end_without_a_word_is_the_failure_that_it_was(self):
        self.ends(1)
        self.assertEqual((self.row()["tries"], self.store.heard.held()), (1, None))

    @unittest.skipUnless(ALWAYS_FULL.exists(), "needs a device that is always full")
    def test_the_process_itself_says_so_also_where_what_it_prints_finds_no_room(self):
        """A recognizer can print something. The log for that lies on the same disk, and Python ends
        with a status of its own where it cannot be written."""
        prints = self.tmp / "prints"
        prints.mkdir()
        (prints / "sitecustomize.py").write_text("print('One moment.')\n", encoding="utf-8")
        written = files.write_json

        def begins(path, value):
            written(path, value)
            for name in ("far.wav", "near.wav"):
                Path(path).with_name(name).symlink_to(ALWAYS_FULL)

        with mock.patch.object(files, "write_json", begins), \
                mock.patch.dict(os.environ, {"PYTHONPATH": str(prints)}), \
                mock.patch.object(transcribe.Maker, "output", ALWAYS_FULL):
            self.maker.tend()
            self.assertEqual(self.maker.child.wait(60), transcribe.FULL)
            self.maker.tend()
        self.waits()
        self.is_heard()


class TheChild(unittest.TestCase):
    """The program that hears one recording, called in this process."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.tmp / "work"
        self.task(self.tmp / "sound.mkv", "")

    def task(self, path: Path, sha256: str) -> None:
        files.write_json(self.work / "task.json", {
            "path": str(path), "sha256": sha256, "work": str(self.work),
            "settings": {"transcribe": {"engine": "command",
                                        "command": [sys.executable, "-c", "print([])"]}}})

    def ends(self) -> tuple[int, str]:
        """The status with which it ends, and what it prints."""
        with contextlib.redirect_stderr(io.StringIO()) as said:
            status = transcribe.main([str(self.work / "task.json")])
        return status, said.getvalue()

    def refuses(self, name: str, full: OSError):
        """The disk has no room for the file of this name."""
        written = files.write_json

        def write_json(path, value):
            if Path(path).name == name:
                raise full
            written(path, value)

        return mock.patch.object(files, "write_json", write_json)

    def test_its_status_alone_says_that_a_disk_was_full(self):
        """Whatever else it could say would have to be written there."""
        for full in FULL:
            with self.subTest(full=full):
                with mock.patch.object(transcribe, "make", side_effect=full):
                    self.assertEqual(self.ends(), (transcribe.FULL, ""))
                for name in ("words.json", "outcome.json"):
                    with mock.patch.object(transcribe, "make", return_value={}), \
                            self.refuses(name, full):
                        self.assertEqual(self.ends(), (transcribe.FULL, ""), name)
        self.assertFalse((self.work / "outcome.json").exists())

    def test_an_error_of_another_kind_is_said_in_words(self):
        failed = OSError(errno.EIO, "Input/output error")
        with mock.patch.object(transcribe, "make", side_effect=failed):
            status, said = self.ends()
        self.assertEqual(status, 1)
        self.assertIn("Input/output error", said)
        self.assertIn("Input/output error", files.read_json(self.work / "outcome.json")["error"])
        with mock.patch.object(transcribe, "make", return_value={}), \
                self.refuses("outcome.json", failed), self.assertRaises(OSError):
            self.ends()

    @needs_tools
    def test_that_ffmpeg_finds_no_room_is_no_fault_of_the_sound(self):
        """It says so in words alone, and every version in its own."""
        sound = self.tmp / "sound.mkv"
        tone(sound, far=True, seconds=1)
        self.task(sound, hashlib.sha256(sound.read_bytes()).hexdigest())
        run, atomic = engines.run, files.write_atomic

        def runs(command):
            done = run(command)
            if "-map" in command:
                done.returncode = 228
            return done

        def full(path, data, **how):
            if len(data) > 1 << 15:
                raise FULL[0]
            return atomic(path, data, **how)

        with mock.patch.object(engines, "run", runs):
            with mock.patch.object(files, "write_atomic", full):
                self.assertEqual(self.ends(), (transcribe.FULL, ""))
            self.assertEqual(self.ends(), (1, ""), "with room it is the recording")
        self.assertEqual(files.read_json(self.work / "outcome.json"),
                         {"error": "The sound of this recording could not be read."})


if __name__ == "__main__":
    unittest.main()
