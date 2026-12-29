"""A still picture that the server makes of a film shows the colors that the film says it has.

A JPEG cannot say how its colors are coded, and every reader takes it for BT.601. The films of a
recorder are coded by BT.709, and say so.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jobos.server import text_pass, timeline
from jobos.server.archive import ffmpeg_input
from tests.color_patches import BT601, BT709, PATCHES, middles, nv12

FFMPEG = shutil.which("ffmpeg")

WIDTH, HEIGHT = 640, 360

SAYS_SO = ("-colorspace", "bt709", "-color_range", "tv", "-color_primaries", "bt709",
           "-color_trc", "bt709")


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class StillPictures(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.film = self.root / "v.mkv"

    @staticmethod
    def ffmpeg(*words, given=b"") -> bytes:
        return subprocess.run([FFMPEG, "-v", "error", *words], input=given,
                              stdout=subprocess.PIPE, check=True, timeout=60).stdout

    def make(self, standard, *words):
        """A film of the patches whose colors are coded by that standard. `words` says what the
        film says of it."""
        self.ffmpeg(*words, "-f", "rawvideo", "-pix_fmt", "nv12", "-video_size",
                    f"{WIDTH}x{HEIGHT}", "-framerate", "10", "-i", "-", "-c:v", "libx264",
                    "-crf", "10", "-pix_fmt", "yuv420p", "-f", "matroska", str(self.film),
                    given=nv12(WIDTH, HEIGHT, standard))

    def stills(self) -> dict[str, tuple[bytes, int]]:
        """Every still picture that the server makes of the film, and how wide it is."""
        self.root.joinpath("out").mkdir()
        read = text_pass.get_out(self.film, self.root / "out", FFMPEG)
        return {"the picture of a moment": (timeline.cut_frame(self.film, 0, None, FFMPEG), WIDTH),
                "a small one": (timeline.cut_frame(self.film, 0, 160, FFMPEG), 160),
                "the one that is read for its words": (read.files[0].read_bytes(), WIDTH)}

    def shows_the_patches(self, jpeg, width):
        height = width * HEIGHT // WIDTH
        seen = self.ffmpeg("-f", "mjpeg", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                           given=jpeg)
        self.assertEqual(len(seen), 3 * width * height)
        for patch, (across, down) in zip(PATCHES, middles(width, height)):
            at = 3 * (down * width + across)
            with self.subTest(patch):
                for value, wanted in zip(seen[at:at + 3], patch):
                    self.assertAlmostEqual(value, wanted, delta=8)

    def test_a_film_that_says_how_it_is_coded_is_taken_at_its_word(self):
        self.make(BT709, *SAYS_SO)
        for name, still in self.stills().items():
            with self.subTest(name):
                self.shows_the_patches(*still)

    def test_a_film_that_says_nothing_gives_the_pictures_that_it_always_gave(self):
        """The recordings of an X display say nothing where JobOS made them before December 30,
        2026. They are coded by BT.601."""
        self.make(BT601)
        stills = self.stills()
        for name, still in stills.items():
            with self.subTest(name):
                self.shows_the_patches(*still)
        plain = self.ffmpeg(*ffmpeg_input(self.film), "-frames:v", "1", "-f", "image2pipe",
                            "-vcodec", "mjpeg", "-q:v", "4", "-")
        self.assertEqual(stills["the picture of a moment"][0], plain)


if __name__ == "__main__":
    unittest.main()
