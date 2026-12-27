"""How the pictures of a recording are got out of its file (`jobos.server.text_pass.get_out`): that
each one is the picture that the server shows of its moment, how many there are, and what is no
picture recording."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import text_pass, timeline
from jobos.server.archive import ffmpeg_input

FFMPEG = shutil.which("ffmpeg")


class InADirectory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class WhatIsChecked(InADirectory):
    """On files that the test writes as ffmpeg does."""

    HEADER = "#software: Lavf61.7.103\n#tb 0: 1/1000000\n#dimensions 0: 3x2\n"

    def given(self, pictures: int = 3, gray: bytes = bytes(range(18)),
              times=(2300000, 7300000, 12300000), more: str = ""):
        """What comes of so many JPEGs, of these small copies of six dots and of these times."""
        for old in self.root.iterdir():
            old.unlink()
        for number in range(1, pictures + 1):
            (self.root / f"{number:03}.jpg").write_bytes(b"a picture")
        (self.root / "small.gray").write_bytes(gray)
        rows = [f"0, {at:10}, {at:10},   100000, {6:8}, 0x9c71c109\n" for at in times]
        (self.root / "times.txt").write_text(self.HEADER + "".join(rows) + more, encoding="utf-8")
        return text_pass._got_out(self.root)

    def test_as_many_pictures_as_small_copies_and_times_are_taken(self):
        found = self.given()
        self.assertEqual(found.moments, [0, 5000, 10000])
        self.assertEqual(found.copies, [bytes(range(6)), bytes(range(6, 12)), bytes(range(12, 18))])
        self.assertEqual(found.files, [self.root / f"00{number}.jpg" for number in (1, 2, 3)])
        self.assertEqual(self.given(1, bytes(6), (5,)).moments, [0], "one is enough")

    def test_three_outputs_of_different_lengths_are_not_taken(self):
        for name, given in {
                "a picture is missing": {"pictures": 2},
                "a picture too many": {"pictures": 4},
                "a small copy is missing": {"gray": bytes(12)},
                "a small copy too many": {"gray": bytes(24)},
                "a part of a small copy is missing": {"gray": bytes(17)},
                "a part of a small copy too many": {"gray": bytes(19)},
                "a time is missing": {"times": (0, 5000000)},
                "a time too many": {"times": (0, 5000000, 10000000, 15000000)},
                "no small copy": {"gray": b""},
                "no time": {"times": ()},
                "a time that is cut off": {"more": "0,   173"},
                "a time that is no number": {"more": "0, now, now, 1, 6, 0x0\n"}}.items():
            with self.subTest(name):
                self.assertIsNone(self.given(**given))

    def test_no_picture_at_all_is_not_taken(self):
        self.assertIsNone(self.given(0, b"", ()))
        for name in ("times.txt", "small.gray"):
            self.given()
            (self.root / name).unlink()
            self.assertIsNone(text_pass._got_out(self.root), name)

    def test_a_moment_is_counted_from_the_first_picture_in_whole_thousandths_rounded_down(self):
        self.assertEqual(self.given(times=(2300400, 7300399, 12301400)).moments,
                         [0, 4999, 10001])


class HowItIsRun(InADirectory):
    def test_ffmpeg_is_the_one_of_the_settings_and_is_given_the_file_as_a_recording(self):
        """`engines.run` starts it, so that it ends with the process that waits for it."""
        with mock.patch.object(text_pass.engines, "run") as run:
            self.assertIsNone(text_pass.get_out(self.root / "v.mkv", self.root, "/a/place/ffmpeg"))
        [[command], _] = run.call_args
        self.assertEqual(command[0], "/a/place/ffmpeg")
        self.assertIn(" ".join(ffmpeg_input(self.root / "v.mkv")), " ".join(command))

    def test_an_ffmpeg_that_is_not_there_is_no_fault_of_the_recording(self):
        with self.assertRaises(OSError):
            text_pass.get_out(self.root / "v.mkv", self.root, str(self.root / "no" / "ffmpeg"))


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class FromARecording(InADirectory):
    """With the real ffmpeg, on recordings of which every picture is another one."""

    def recorded(self, seconds: float, times: str = "100*N", every: int = 50,
                 rate: str = "10", size: str = "326x186") -> Path:
        """A recording. `times` is when picture N was taken, in thousandths of a second, and each
        `every`th picture is a key frame.

        The encoder is told to count in thousandths. Left to itself, ffmpeg 9.1 counts in pictures
        of the stated rate, and a time that lies between two of them is written as the nearer."""
        path = self.root / "v.mkv"
        subprocess.run([
            FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
            f"testsrc2=size={size}:rate={rate}:duration={seconds}", "-vf",
            f"settb=1/1000,setpts={times}", "-fps_mode", "passthrough", "-enc_time_base",
            "1:1000", "-c:v", "libx264",
            "-preset", "ultrafast", "-g", str(every), "-keyint_min", str(every), "-sc_threshold",
            "0", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
        return path

    def got_out(self, path: Path, name: str = "out"):
        directory = self.root / name
        directory.mkdir()
        return text_pass.get_out(path, directory, FFMPEG)

    def cut(self, path: Path, at: int) -> bytes:
        """The picture that the server shows of a moment, in thousandths from the start."""
        return timeline.cut_frame(path, at / 1000, None, FFMPEG)

    def are_the_servers(self, path: Path, found) -> None:
        """Hold each picture that was got out against the server's own of that moment."""
        for at, picture in zip(found.moments, found.files, strict=True):
            self.assertEqual(self.cut(path, at), picture.read_bytes(), at)

    def test_each_key_frame_comes_and_not_the_picture_a_tenth_of_a_second_beside_it(self):
        path = self.recorded(15.5)
        found = self.got_out(path)
        self.assertEqual(found.moments, [0, 5000, 10000, 15000])
        self.are_the_servers(path, found)
        for at in (4900, 5100):
            self.assertNotEqual(self.cut(path, at), found.files[1].read_bytes(), at)

    def test_times_that_are_not_even_are_kept_to_the_thousandth(self):
        path = self.recorded(15.5, "100*N+13*mod(N\\,7)")
        found = self.got_out(path)
        self.assertEqual(found.moments, [0, 5013, 10026, 15039])
        self.are_the_servers(path, found)
        self.assertNotEqual(self.cut(path, 5014), found.files[1].read_bytes())

    def test_a_file_whose_first_picture_lies_seconds_after_its_beginning(self):
        path = self.recorded(10.5, "100*N+2300+13*mod(N\\,7)")
        found = self.got_out(path)
        self.assertEqual(found.moments, [0, 5013, 10026])
        self.are_the_servers(path, found)

    def test_the_last_picture_of_a_recording_that_ended_half_a_second_after_it(self):
        path = self.recorded(10.5)
        found = self.got_out(path)
        self.assertEqual(found.moments[-1], 10000)
        self.assertEqual(self.cut(path, 10000), found.files[-1].read_bytes())
        self.assertEqual(self.cut(path, 10500), b"", "there is no later picture")

    def test_a_dot_of_the_small_copy_stands_for_twelve_by_twelve_pixels(self):
        """Or for a little less, where twelve does not divide the sides of the screen."""
        path = self.root / "halves.mkv"
        subprocess.run([
            FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "color=black:size=326x186:rate=1:duration=6", "-vf",
            "drawbox=x=0:y=0:w=163:h=ih:color=white:t=fill", "-c:v", "libx264", "-g", "5",
            "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
        found = self.got_out(path)
        self.assertEqual(found.moments, [0, 5000])
        for copy in found.copies:
            self.assertEqual(len(copy), 28 * 16)
            for row in range(16):
                dots = copy[28 * row:28 * (row + 1)]
                self.assertTrue(min(dots[:14]) > 200 and max(dots[14:]) < 50, list(dots))
        self.assertEqual(text_pass.differing(*found.copies), 0)

    def test_what_changes_within_twelve_by_twelve_pixels_changes_one_dot(self):
        path = self.root / "box.mkv"
        subprocess.run([
            FFMPEG, "-v", "error", "-f", "lavfi", "-i",
            "color=black:size=324x180:rate=1:duration=6", "-vf",
            "drawbox=x=120:y=60:w=12:h=12:color=white:t=fill:enable='gte(t,5)'", "-c:v", "libx264",
            "-qp", "0", "-g", "5", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
        before, after = self.got_out(path).copies
        self.assertEqual([dot for dot in range(27 * 15) if before[dot] != after[dot]],
                         [27 * 5 + 10])

    def test_a_file_that_is_cut_off_gives_the_pictures_before_the_cut(self):
        path = self.recorded(20.5)
        whole = path.read_bytes()
        path.write_bytes(whole[:len(whole) * 2 // 3])
        found = self.got_out(path)
        self.assertEqual(found.moments, [0, 5000, 10000])
        self.are_the_servers(path, found)

    def test_a_file_of_key_frames_alone_gives_one_in_four_seconds(self):
        path = self.recorded(20, every=1, size="64x48")
        self.assertEqual(self.got_out(path).moments, [0, 4000, 8000, 12000, 16000])

    def test_a_recording_of_an_hour_gives_eighty_pictures(self):
        path = self.recorded(3600, "5000*N", every=1, rate="1/5", size="64x48")
        found = self.got_out(path)
        self.assertEqual(found.moments, [5000 * number for number in range(80)])
        self.assertEqual((len(found.copies), len(found.files)), (80, 80))
        self.assertEqual(len(list((self.root / "out").iterdir())), 82)

    def test_a_file_without_a_picture_gives_nothing(self):
        path = self.recorded(6)
        whole = path.read_bytes()
        path.write_bytes(whole[:600])
        self.assertIsNone(self.got_out(path, "the header alone"))
        path.write_bytes(b"")
        self.assertIsNone(self.got_out(path, "nothing"))
        path.unlink()
        self.assertIsNone(self.got_out(path, "no file"))
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=duration=6", "-c:a",
                        "flac", str(path)], check=True, timeout=60)
        self.assertIsNone(self.got_out(path, "sound"))

    def test_a_file_that_names_another_one_is_not_followed(self):
        """A paired computer decides what bytes a recording has."""
        path = self.recorded(6)
        path.rename(self.root / "other.mkv")
        path.write_text("ffconcat version 1.0\nfile other.mkv\n", encoding="utf-8")
        self.assertIsNone(self.got_out(path))

    def test_a_directory_with_a_percent_sign_in_its_name(self):
        """ffmpeg reads the name of the pictures as a pattern."""
        self.assertEqual(self.got_out(self.recorded(6), "100%d of it").moments, [0, 5000])


if __name__ == "__main__":
    unittest.main()
