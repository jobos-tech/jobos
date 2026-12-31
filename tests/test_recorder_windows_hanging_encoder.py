"""An encoder that hangs and takes no picture any more, as the one of a graphics chip does once the
driver of the chip has been started anew. No screen is read, and nothing of Windows is needed."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import windows as W
from tests import test_recorder_windows as recorders

FEEDER = """
import sys
import time
from unittest import mock
from jobos.client.recorder import front_windows, windows as W

W.HANGS_SECONDS, W.LOOK_SECONDS = 1, 0.05
PICTURES = '''
import sys, time
while True:
    sys.stdout.buffer.write(bytes(1920 * 1080 * 3 // 2))
    sys.stdout.buffer.flush()
    time.sleep(0.01)
'''
with mock.patch.object(W, "own_job"), mock.patch.object(W, "in_turns"), \\
        mock.patch.object(W, "display_mode", return_value=(1920, 1080, 0)), \\
        mock.patch.object(W, "running", time.monotonic), \\
        mock.patch.object(W, "session_state", return_value=(True, False)), \\
        mock.patch.object(W, "grab_command", return_value=[sys.executable, "-c", PICTURES]), \\
        mock.patch.object(front_windows, "look", return_value=[]):
    sys.exit(W.main(["screen", sys.argv[1], "ffmpeg", "1920", "1080", "0", "15", "ddagrab"]))
"""
"""The screen feeder as a program of its own. In place of ffmpeg it has one that makes pictures."""


class TheFeeder(unittest.TestCase):
    def test_it_ends_although_it_is_in_the_middle_of_a_picture(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "list.json").write_text('{"apps": [], "titles": []}',
                                                    encoding="utf-8")
            feeder = subprocess.Popen(
                [sys.executable, "-c", FEEDER, directory], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(os.environ, PYTHONPATH=str(Path(W.__file__).parents[3])))
            try:
                # The encoder takes two pictures and then nothing more.
                self.assertEqual(len(feeder.stdout.read(1920 * 1080 * 3)), 1920 * 1080 * 3)
                self.assertEqual(feeder.wait(60), W.NOT_TAKEN)
                self.assertIn(b"the encoder takes no pictures any more", feeder.stderr.read())
            finally:
                feeder.kill()
                feeder.wait()
                feeder.stdout.close()
                feeder.stderr.close()


class ThePipe(unittest.TestCase):
    """`W.ToEncoder`, looked at by the test in the place of its thread."""

    def setUp(self):
        self.enterContext(mock.patch.object(W.threading, "Thread"))
        self.reader = mock.Mock()
        self.pipe = W.ToEncoder(self.reader)
        self.enough = round(W.HANGS_SECONDS / W.LOOK_SECONDS)

    def picture(self, looks):
        """Write one that the encoder takes only after so many looks. What the last one said."""
        said = []

        def take(_):
            said.extend(self.pipe.hangs() for _ in range(looks))
        self.reader.write.side_effect = take
        self.pipe.write(b"picture")
        self.pipe.flush()
        return said[-1] if said else None

    def test_one_that_is_not_taken_in_time_means_that_the_encoder_hangs(self):
        self.picture(1)
        self.assertFalse(self.picture(self.enough), "the first look has seen it and counts nothing")
        self.assertTrue(self.picture(self.enough + 1))

    def test_the_first_one_has_all_the_time(self):
        """A program is slow to start on a computer that is busy, as after the login."""
        self.assertFalse(self.picture(5 * self.enough))

    def test_an_encoder_that_is_slow_does_not_hang(self):
        self.picture(1)
        for _ in range(5):
            self.assertFalse(self.picture(self.enough))

    def test_nothing_to_write_is_no_hanging(self):
        self.picture(1)
        self.assertFalse(any(self.pipe.hangs() for _ in range(3 * self.enough)))

    def test_the_end_of_the_encoder_is_told_to_who_writes(self):
        self.picture(1)
        self.reader.write.side_effect = BrokenPipeError
        with self.assertRaises(BrokenPipeError):
            self.pipe.write(b"picture")
        self.assertFalse(any(self.pipe.hangs() for _ in range(3 * self.enough)))


class TheRecorder(recorders.WithCapture):
    def hangs(self, after):
        """The feeder ends so many seconds after the start of its encoder, which still runs."""
        self.video.started_at = W.time.time() - after
        self.video.feeder.code = W.NOT_TAKEN
        return self.tick()

    def test_both_are_started_anew_with_the_same_encoder(self):
        self.tick()
        for _ in range(4):
            report = self.hangs(3600)
        self.assertEqual((self.capture.encoder, report["grabber"], report["error"]),
                         ("h264_qsv", "ddagrab", ""))

    def test_one_that_hangs_from_its_start_on_gives_way_to_x264(self):
        self.tick()
        for _ in range(3):
            self.assertEqual(self.capture.encoder, "h264_qsv")
            self.hangs(W.HANGS_SECONDS + 15)
        self.assertEqual(self.capture.encoder, "libx264")


if __name__ == "__main__":
    unittest.main()
