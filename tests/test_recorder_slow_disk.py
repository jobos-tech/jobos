"""The sound goes on while the disk takes nothing, and the log says when its clock has leapt.

A disk to which other programs write can stand still for ten seconds and more. The ffmpeg of the
sound reads and writes in one program, so it has to keep what comes meanwhile.
"""

import io
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.client.recorder import linux, shared
from jobos.client.recorder import supervisor as S
from tests import test_asleep as asleep
from tests import test_recorder_linux as recorders

T0 = asleep.T0
RATE = 8000
FFMPEG = shutil.which("ffmpeg")


class TheWordsForAWait(unittest.TestCase):
    """ffmpeg does not start with a word that it does not know at that place."""

    def test_an_ffmpeg_that_does_not_know_them_for_an_output_gets_none(self):
        for version, known in (((56, 70), False), ((57, 17), False), ((57, 28), True),
                               ((59, 39), True), (None, True)):
            with self.subTest(version=version), \
                    mock.patch.object(shared, "version_of", return_value=version) as asked:
                self.assertEqual(S.lets_sound_wait("/some/ffmpeg"),
                                 ("-thread_queue_size", "6000") if known else ())
                asked.assert_called_once_with("/some/ffmpeg")

    def test_a_minute_of_both_sides_can_wait(self):
        """Opus makes a packet of every 20 ms."""
        self.assertGreaterEqual(S.WAITING_PACKETS, 2 * 60 / 0.02)

    def test_they_stand_with_the_output_whoever_cuts_the_files(self):
        """In front of an input they would mean what waits to be encoded."""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(shared, "version_of", return_value=(59, 39)):
            cfg = dict(S.defaults(), root=tmp, ffmpeg="ffmpeg", far_source="far",
                       near_source="near", display=":0")
            film, sound = S.ring_writers(cfg, io.StringIO())
            for lasting in ((), ("audio",)):
                with self.subTest(lasting=lasting):
                    sound.capture = SimpleNamespace(
                        lasting=lasting, audio_maps=("0:a", "1:a"),
                        audio_inputs=lambda: ["-i", "far", "-i", "near"])
                    command = sound.audio_command("a.mkv")
                    at = command.index("-thread_queue_size")
                    self.assertEqual(command[at + 1], str(S.WAITING_PACKETS))
                    self.assertGreater(at, command.index("near"))
                    self.assertLess(at, command.index("-f", command.index("near")))
            film.encoder = "libx264"
            self.assertNotIn("-thread_queue_size", film.video_command("v.mkv"))


@unittest.skipUnless(FFMPEG and hasattr(os, "mkfifo"), "needs ffmpeg and pipes with a name")
class AFileThatNobodyTakes(unittest.TestCase):
    """A real ffmpeg with the recorder's own command, whose file is a pipe that nobody reads."""

    SECONDS = 40

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "sound.mkv")
        os.mkfifo(self.path)
        cfg = dict(S.defaults(), root=tmp.name, ffmpeg=FFMPEG)
        self.sound = S.Writer("audio", ring.AUDIO, cfg, io.StringIO())
        self.sound.capture = SimpleNamespace(
            lasting=(), audio_maps=("0:a", "0:a"),
            audio_inputs=lambda: ["-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-"])

    def test_all_the_sound_is_read_and_is_there_once_it_is_taken(self):
        if not S.lets_sound_wait(FFMPEG):
            self.skipTest("this ffmpeg is older than 5.1")
        # Opened without a wait for the writer, and so that a read waits for it later.
        disk = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, disk)
        writer = subprocess.Popen(self.sound.audio_command(self.path), stdin=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)

        def give():
            with writer.stdin:
                writer.stdin.write(os.urandom(2 * RATE * self.SECONDS))

        giver = threading.Thread(target=give, daemon=True)
        giver.start()
        giver.join(60)
        self.assertFalse(giver.is_alive(), "ffmpeg reads no sound while its file is not taken")
        self.assertIsNone(writer.poll())
        os.set_blocking(disk, True)
        taken = Path(self.path + ".taken")
        with open(disk, "rb", closefd=False) as pipe:
            taken.write_bytes(pipe.read())
        self.assertEqual(writer.wait(60), 0)
        packets = subprocess.check_output([
            FFMPEG, "-v", "error", "-nostdin", "-i", str(taken), "-map", "0:a:0", "-f", "s16le",
            "-ar", str(RATE), "-"])
        self.assertAlmostEqual(len(packets) / 2 / RATE, self.SECONDS, delta=0.1)


@recorders.linux_only
class WhatTheLogSaysOfTheEnd(unittest.TestCase):
    """The filters of the sound end it where its clock leaps (`linux.ENDS_AT_A_LEAP`). That is
    JobOS's own doing, and no end that the program has come to by itself."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name, "ring")
        self.root.mkdir()
        cfg = dict(S.defaults(), **recorders.settings(Path(tmp.name)))
        self.writers = dict(zip(("video", "audio"), S.ring_writers(cfg, io.StringIO())))
        capture = linux.Capture(cfg, tuple(self.writers.values()), None)
        for writer in self.writers.values():
            writer.capture = capture

    def why(self, lasts, written, status=0, writer="audio", older=None):
        """What the next start is told of a writer that has ended with this status, over a file of
        the sound that lasts so long and was last written so long after its name says it began.
        Without `written` there is no file."""
        for path in self.root.iterdir():
            path.unlink()
        if older:
            (self.root / older).write_bytes(asleep.recording(10.0))
            os.utime(self.root / older, (T0 + 3610, T0 + 3610))
        if written:
            path = self.root / ring.segment_name(ring.AUDIO, T0)
            path.write_bytes(asleep.recording(lasts))
            os.utime(path, (T0 + written, T0 + written))
        ended = self.writers[writer]
        ended.ended, ended.proc = "", mock.Mock(poll=mock.Mock(return_value=status))
        ended.over()
        return ended.ended

    def test_an_end_at_a_leap_is_said_to_be_one_with_its_seconds(self):
        said = "JobOS ended it, because the clock of the sound had leapt by {} s"
        self.assertEqual(self.why(72.5, 82.75), said.format(10))
        self.assertEqual(self.why(72.5, 77.75), said.format(5))
        self.assertEqual(self.why(200.0, 3800.5), said.format(3600))

    def test_so_is_one_where_the_clock_was_set_back(self):
        """The last write is before the end of the sound then, or even before the beginning."""
        said = "JobOS ended it, because the clock of the sound had leapt back by {} s"
        self.assertEqual(self.why(72.5, 72.75 - 3600), said.format(3600))
        self.assertEqual(self.why(72.5, 72.5 - 20), said.format(20))
        self.assertEqual(self.why(72.5, 72.5 - 5), "by itself, ffmpeg with status 0")

    def test_a_file_from_before_the_clock_was_set_back_is_not_measured(self):
        """It stays the newest by its name until the clock has come to it again."""
        name = ring.segment_name(ring.AUDIO, T0 + 3600)
        self.writers["audio"].from_before = {name: T0 + 3610.0}
        self.assertEqual(self.why(72.5, 82.75, older=name),
                         "JobOS ended it, because the clock of the sound had leapt by 10 s")

    def test_any_other_end_is_its_own(self):
        """The time in the name of a file is a whole second, so one more can lie between its end
        and its last write where nothing has leapt."""
        for what, lasts, written, status in (
                ("the sound server has let go of both sides", 72.5, 73.5, 0),
                ("as much as the filters let pass", 72.5, 72.5 + shared.SLEPT_SECONDS, 0),
                ("it was killed", None, 82.75, -9), ("it says no length", None, 82.75, 0),
                ("it failed", 72.5, 82.75, 1), ("the file is gone", None, None, 0)):
            with self.subTest(what):
                self.assertEqual(self.why(lasts, written, status),
                                 f"by itself, ffmpeg with status {status}")

    def test_the_film_has_no_such_filters(self):
        self.assertEqual(self.why(72.5, 82.75, writer="video"),
                         "by itself, ffmpeg with status 0")


if __name__ == "__main__":
    unittest.main()
