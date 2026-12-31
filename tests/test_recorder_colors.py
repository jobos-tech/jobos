"""A color on the screen is the same color in the film, and the film says how its colors are coded.

The real ffmpeg gets a picture of eight patches by the arguments that the recorder has for each
system, and the film is read again.
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import gnome, linux, macos, shared, supervisor, windows
from tests.color_patches import MARKS, PATCHES, coded, marks, middles, nv12, tiled

FFMPEG = shutil.which("ffmpeg")

WIDTH, HEIGHT = 320, 180

SETTINGS = {"ffmpeg": FFMPEG, "fps": 10, "gop_seconds": 5, "video_crf": 28,
            "video_preset": "veryfast", "display": ":7"}

SCREEN = tiled([bytes((blue, green, red, 255)) for red, green, blue in PATCHES], WIDTH, HEIGHT)
"""The screen as Windows, an X display and a Wayland desktop hand it over: blue, green, red and a
byte that means nothing."""


def raw(form) -> list[str]:
    """The words of ffmpeg that take a picture from its standard input, in place of the words
    that grab one from a screen."""
    return ["-f", "rawvideo", "-pix_fmt", form, "-video_size", f"{WIDTH}x{HEIGHT}",
            "-framerate", "10", "-i", "-"]


def capture(module, **known):
    """The capture module of a system, which has not looked at this computer. `known` is what it
    would have learned there."""
    made = object.__new__(module.Capture)
    vars(made).update(known, cfg=SETTINGS)
    return made


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class TheFilmOf(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.film = Path(directory.name) / "v.mkv"

    @staticmethod
    def run_program(command, given=b"") -> bytes:
        return subprocess.run(command, input=given, stdout=subprocess.PIPE, check=True,
                              timeout=60).stdout

    def write(self, arguments, picture):
        """The writer's ffmpeg makes the film of what a feeder has delivered."""
        self.run_program([FFMPEG, "-v", "error", *arguments, *supervisor.FLUSHED, self.film],
                         picture)

    def shows_the_screen(self):
        with self.subTest("what the film says"):
            self.assertEqual(marks(self.film), MARKS)
        planes = self.run_program([FFMPEG, "-v", "error", "-i", self.film, "-frames:v", "1",
                                   "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"])
        for patch, (across, down) in zip(PATCHES, middles(WIDTH, HEIGHT)):
            blue = WIDTH * HEIGHT + down // 2 * (WIDTH // 2) + across // 2
            found = (planes[down * WIDTH + across], planes[blue],
                     planes[blue + WIDTH * HEIGHT // 4])
            with self.subTest(patch):
                for value, wanted in zip(found, coded(patch)):
                    self.assertAlmostEqual(value, wanted, delta=3)

    def test_windows(self):
        """A program of its own codes the picture. The writer gets it raw and takes it as it is."""
        grab = windows.grab_command(FFMPEG, WIDTH, HEIGHT, 0, 10, "gdigrab", once=True)
        grab[grab.index("gdigrab") - 1:grab.index("desktop") + 1] = raw("bgra")
        writer = capture(windows, encoder="libx264", tested=(WIDTH, HEIGHT),
                         screens=[windows.Monitor("", (0, 0, WIDTH, HEIGHT), True, 0)])
        handed = io.BytesIO()
        shared.Dated(handed, WIDTH, HEIGHT, b"NV12", 10).write(self.run_program(grab, SCREEN))
        self.write(writer.video_arguments()[1], handed.getvalue())
        self.shows_the_screen()

    def test_macos(self):
        """macOS codes the picture as the helper application asks it to (`colorMatrix`)."""
        arguments = capture(macos, shape=(1, WIDTH, HEIGHT)).video_arguments()[1]
        if sys.platform != "darwin":
            # Apple's encoder is on a Mac alone. What comes before it is the same with another.
            arguments[arguments.index("-c:v"):arguments.index("-bf")] = ["-c:v", "libx264"]
        self.write(arguments, nv12(WIDTH, HEIGHT))
        self.shows_the_screen()

    def test_an_x_display_that_x264_encodes(self):
        """ffmpeg grabs the display, codes the picture and encodes it."""
        writer = supervisor.Writer("video", "v", SETTINGS, None)
        writer.encoder = "libx264"
        command = writer.video_command(str(self.film))
        command[command.index("x11grab") - 1:command.index(":7") + 1] = raw("bgr0")
        self.run_program(command, SCREEN)
        self.shows_the_screen()

    def test_an_x_display_that_a_feeder_hands_to_x264(self):
        """One ffmpeg grabs the display, and the writer's codes the picture and encodes it."""
        video = mock.Mock(**{"video_encoder.return_value": "libx264"})
        writer = capture(linux, session=("1", "x11"), video=video)
        self.write(writer.video_arguments()[1], self.handed_over("bgr0"))
        self.shows_the_screen()

    def handed_over(self, form):
        """The stream of the feeder with one picture of the display."""
        grab, handed = linux.grab_command(FFMPEG, form, WIDTH, HEIGHT, 10), io.BytesIO()
        grab[grab.index("x11grab") - 1:grab.index("-i") + 2] = raw("bgr0")
        shared.Dated(handed, WIDTH, HEIGHT, linux.FORMS[form][0], 10).write(
            self.run_program(grab, SCREEN))
        return handed.getvalue()

    def test_an_x_display_whose_recorder_is_from_before_an_update(self):
        """It goes on with the words that it knows, here those of x264, for the pictures of the new
        feeder."""
        self.write([*shared.COLORS, "-f", "matroska", "-i", "-", "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "28", *shared.COLORS], self.handed_over("libx264"))
        self.shows_the_screen()

    def test_wayland(self):
        """GStreamer codes the picture and encodes it, and ffmpeg copies the stream."""
        if not shutil.which("gst-launch-1.0") or not shutil.which("gst-inspect-1.0"):
            self.skipTest("needs GStreamer")
        for element in ("rawvideoparse", "videorate", "videoconvert", "x264enc", "h264parse"):
            if subprocess.run(["gst-inspect-1.0", "--exists", element]).returncode:
                self.skipTest(f"needs GStreamer's {element}")
        feeder = linux.pipeline(0, linux.Stream(0), 10, 5, 28, "veryfast")
        feeder[feeder.index("pipewiresrc"):feeder.index("!")] = [
            "fdsrc", "fd=0", "!", "rawvideoparse", "format=bgrx", f"width={WIDTH}",
            f"height={HEIGHT}", "framerate=10/1"]
        writer = capture(linux, session=("1", "wayland"), tells=False)
        self.write(writer.video_arguments()[1], self.run_program(feeder, SCREEN * 3))
        self.shows_the_screen()

    def test_gnome_with_the_extension(self):
        """GStreamer codes the picture, the feeder hands it on as it is, and ffmpeg encodes it."""
        if not shutil.which("gst-launch-1.0") or not shutil.which("gst-inspect-1.0"):
            self.skipTest("needs GStreamer")
        for element in ("rawvideoparse", "videorate", "videoconvert", "gdppay"):
            if subprocess.run(["gst-inspect-1.0", "--exists", element]).returncode:
                self.skipTest(f"needs GStreamer's {element}")
        with tempfile.TemporaryFile() as screen:
            screen.write(SCREEN * 3)
            screen.seek(0)
            given = os.dup(screen.fileno())
        command = gnome.pipeline(given, linux.Stream(0), "10")
        command[command.index("pipewiresrc"):command.index("!")] = [
            "fdsrc", f"fd={given}", "!", "rawvideoparse", "format=bgrx", f"width={WIDTH}",
            f"height={HEIGHT}", "framerate=10/1"]
        with mock.patch.object(gnome, "pipeline", return_value=command):
            share = gnome.Share(given, linux.Stream(0), "10")
        self.addCleanup(share.close)
        with share.changed:
            self.assertTrue(share.changed.wait_for(lambda: share.count or share.ended, 30))
        stream, moments = io.BytesIO(), iter((0.0, 0.1, 0.2))
        feeder = gnome.Written(stream, WIDTH, HEIGHT, b"NV12", 10.0, lambda: next(moments))
        for _ in range(3):
            feeder.write(share.picture)
        writer = capture(linux, session=("1", "wayland"), tells=True)
        self.write(writer.video_arguments()[1], stream.getvalue())
        self.shows_the_screen()


if __name__ == "__main__":
    unittest.main()
