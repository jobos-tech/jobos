"""How ffmpeg names the files that it cuts itself, as it does for the recorder on Wayland."""

import os
import subprocess
import time
import unittest

from jobos import ring
from tests import test_recorder_linux as their

PERIOD = 2
"""Seconds of a period in these tests."""


@their.linux_only
@their.needs_ffmpeg
class KeyFramesRightAfterABoundary(their.Encoders):
    """ffmpeg sees by one clock that a boundary has passed and names the next file by
    another. On Linux the second one moves on at the ticks of the kernel, so it still shows
    the second before the boundary for some milliseconds after it. A key frame that comes in
    those milliseconds must not begin a file, because the file would be named a second early.
    It would then have the name of a file that was begun in that second, and replace it."""

    def setUp(self):
        super().setUp()
        self.half = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=128x72:rate=30", "-t",
            "0.5", "-c:v", "libx264", "-tune", "zerolatency", "-f", "h264", "-"])
        self.given = 0

    def give(self, writer, moment):
        """Hand half a second of pictures to the writer at `moment`, to a fraction of a
        millisecond. The first of them is a key frame."""
        time.sleep(max(0.0, moment - 0.01 - time.time()))
        while time.time() < moment:
            pass
        writer.stdin.write(self.half)
        writer.stdin.flush()
        self.given += 15

    def cut(self, before):
        """Have a writer begin its first file `before` seconds before a boundary, give it a
        key frame right after the boundary, and go on until it has begun a second file.
        Returns the files."""
        writer = subprocess.Popen(their.cutting_ffmpeg(self.capture, self.ring, PERIOD),
                                  stdin=subprocess.PIPE, env=dict(os.environ, TZ="UTC"))
        self.addCleanup(writer.stdin.close)
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)
        # Two minutes, which only a writer that hangs uses up.
        patience = time.monotonic() + 120

        # Half a second at least for the writer to come up.
        boundary = (int(time.time() + before + 0.5) // PERIOD + 1) * PERIOD
        self.give(writer, boundary - before)
        self.give(writer, boundary - before)
        while not (begun := ring.list_segments(self.ring)):
            self.assertLess(time.monotonic(), patience, "the writer began no file")
            time.sleep(0.005)
        # The same boundary, unless this computer took long to let the writer begin.
        boundary = (begun[0].start // PERIOD + 1) * PERIOD
        self.give(writer, boundary + 0.0003)
        while len(ring.list_segments(self.ring)) < 2:
            self.assertLess(time.monotonic(), patience, "the writer began no second file")
            self.give(writer, time.time() + 0.4)
        writer.stdin.close()
        self.assertEqual(writer.wait(120), 0)
        return ring.list_segments(self.ring)

    def assertCut(self, segments):
        """Every picture is there, and each later file is named by the boundary that ended
        the file before it, or by a later second where this computer was late."""
        self.assertEqual(sum(len(their.packets(self.ring / segment.name))
                             for segment in segments), self.given, "a file was replaced")
        for earlier, later in zip(segments, segments[1:]):
            boundary = (earlier.start // PERIOD + 1) * PERIOD
            self.assertGreaterEqual(later.start, boundary, "named before its boundary")

    def test_a_file_begun_in_the_second_before_the_boundary_is_not_replaced(self):
        self.assertCut(self.cut(before=0.6))

    def test_a_file_begun_at_the_boundary_is_not_named_by_the_second_before_it(self):
        self.assertCut(self.cut(before=1.6))


if __name__ == "__main__":
    unittest.main()
