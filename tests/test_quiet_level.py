"""What nobody can hear counts as silence, however many bytes it takes: `measure` of
`jobos.server.meetings`.

A program that has its sound open and plays nothing hands the recorder a stream far below every
voice. A web page can leave one behind when its call is over. By its bytes such a stream is as loud
as talk."""

import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import programs
from jobos.server import meetings
from tests.care_records_case import P, T0

TOOLS = shutil.which("ffmpeg") and shutil.which("ffprobe")

OPEN, SILENT = -99.6, -math.inf
"""The level of an open stream in which nothing is played, and of no sound at all, in dB."""

A_SECOND, SILENCE = 2_000, 150
"""How many bytes a second of an open stream takes in these tests, and one of silence."""


class Measured(unittest.TestCase):
    """`measure` with stand-ins for what the two programs say of a file."""

    def measure(self, levels, fails=None, more="", dear=False):
        """`levels` has the level of each second of the far side, and None for one of which ffmpeg
        says nothing. A second of no sound takes as much as silence does, unless it is `dear`."""
        took = [SILENCE if level == SILENT and not dear else A_SECOND for level in levels]
        packets = [{"stream_index": 0, "pts_time": f"{second + half / 2}", "duration_time": "0.5",
                    "size": str(size // 2 + (0 if size == SILENCE else 2 * half - 1))}
                   for second, size in enumerate(took) for half in (0, 1)]
        packets += [{"stream_index": 1, "pts_time": str(second), "duration_time": "1", "size": "70"}
                    for second in range(len(took))]
        said = json.dumps({"packets": packets, "streams": [
            {"index": 0, "codec_type": "audio", "tags": {"title": "far"}},
            {"index": 1, "codec_type": "audio", "tags": {"title": "near"}}]})
        printed = "".join(
            f"frame:{second}    pts:{second * 48000}   pts_time:{second}\n"
            f"lavfi.astats.Overall.RMS_level={level}\n"
            for second, level in enumerate(levels) if level is not None) + more
        self.asked = []

        def run(command, **_):
            self.asked.append(command)
            if len(self.asked) == 1:
                return subprocess.CompletedProcess(command, 0, said, None)
            if fails is not None:
                raise fails
            return subprocess.CompletedProcess(command, 1, printed.encode(), None)

        with mock.patch.object(meetings.subprocess, "run", run):
            found = meetings.measure("a.mkv")
        self.assertEqual((found["seconds"], found["near"]), (len(took), 70 * len(took)))
        return found["loud"], found["far"]

    def test_an_open_stream_in_which_nothing_is_played_counts_as_silence(self):
        self.assertEqual(self.measure([OPEN] * 300), (0, 300 * SILENCE))

    def test_so_does_no_sound_at_all_that_takes_as_much(self):
        self.assertEqual(self.measure([SILENT] * 40, dear=True), (0, 40 * SILENCE))

    def test_what_somebody_could_hear_counts_as_it_did(self):
        for level in (-20, -60, -79.9, meetings.HEARD_DB):
            with self.subTest(level=level):
                self.assertEqual(self.measure([level] * 40), (40, 40 * A_SECOND))
        self.assertEqual(self.measure([meetings.HEARD_DB - 0.1] * 40), (0, 40 * SILENCE))

    def test_a_sound_in_an_open_stream_counts_alone(self):
        self.assertEqual(self.measure([OPEN] * 100 + [-30] * 5 + [OPEN] * 100),
                         (5, 200 * SILENCE + 5 * A_SECOND))

    def test_fewer_such_seconds_than_ten_in_a_row_are_a_pause_and_count_as_they_did(self):
        """The encoder needs a second to come to rest after a sound."""
        for pause, silent in ((1, 0), (9, 0), (10, 60)):
            with self.subTest(pause=pause):
                levels = ([-30] * 12 + [OPEN] * pause) * 6
                self.assertEqual(self.measure(levels), (
                    len(levels) - silent, len(levels) * A_SECOND - silent * (A_SECOND - SILENCE)))

    def test_a_second_of_which_nothing_is_known_counts_as_the_bytes_say(self):
        self.assertEqual(self.measure([OPEN] * 50 + [None] * 30),
                         (30, 50 * SILENCE + 30 * A_SECOND))
        self.assertEqual(self.measure([OPEN] * 9 + [None] + [OPEN] * 9), (19, 19 * A_SECOND))
        self.assertEqual(self.measure([math.nan] * 20), (20, 20 * A_SECOND))

    def test_so_do_all_of_them_where_ffmpeg_cannot_be_asked(self):
        for fault in (FileNotFoundError(), PermissionError(),
                      subprocess.TimeoutExpired("ffmpeg", 60)):
            with self.subTest(fault=fault):
                self.assertEqual(self.measure([OPEN] * 20, fails=fault), (20, 20 * A_SECOND))
        for odd in ("lavfi.astats.Overall.RMS_level=-99\n", "frame:x pts_time:soon\n", "\n", "=\n"):
            with self.subTest(odd=odd):
                self.assertEqual(self.measure([None] * 20, more=odd), (20, 20 * A_SECOND))

    def test_only_a_file_with_ten_loud_seconds_in_a_row_is_looked_at(self):
        """The look takes ten times as long as the count of the bytes."""
        for loud, asked in ((9, 1), (10, 2)):
            with self.subTest(loud=loud):
                self.measure(([-30] * loud + [SILENT] * 3) * 5)
                self.assertEqual(len(self.asked), asked)

    def test_the_far_side_alone_is_looked_at_as_matroska_and_nothing_else(self):
        self.measure([OPEN] * 20)
        command = self.asked[1]
        self.assertEqual(command[command.index("-map") + 1], "0:0")
        self.assertIn(["-f", "matroska", "-protocol_whitelist", "file", "-i", "a.mkv"],
                      [command[at:at + 6] for at in range(len(command))])

    def test_two_calls_with_an_open_sound_between_them_are_two_meetings(self):
        """The page of the first call left it behind, and the next one came twenty minutes later."""
        rows = []
        for period in range(24):
            level = -30 if period in (5, 6, 7, 12) else OPEN if period > 7 else SILENT
            loud, far = self.measure([level] * 300)
            rows.append({"name": f"a-{period}", "start": T0 + period * P, "sha256": "0" * 64,
                         "far": far, "near": 0, "seconds": 300.0, "loud": loud})
        calls = [(T0 + 5 * P, T0 + 8 * P), (T0 + 12 * P, T0 + 13 * P)]
        found, _ = meetings.found(rows, T0 + 86_400, calls)
        self.assertEqual([((one["start"] - T0) // P, (one["end"] - T0) // P) for one in found],
                         [(4, 9), (11, 14)])


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class OfAFile(unittest.TestCase):
    """The same of files that are made the way a recorder makes them."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def file(self, far, seconds=30, near="anullsrc=r=48000:cl=mono"):
        path = self.tmp / "a.mkv"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", near, "-f", "lavfi", "-i", far,
             "-t", str(seconds), "-map", "0:a", "-map", "1:a", "-c:a", "libopus", "-b:a", "40k",
             "-application", "audio", "-ac", "1", "-metadata:s:a:0", "title=near",
             "-metadata:s:a:1", "title=far", "-f", "matroska", "-cluster_time_limit", "1000",
             str(path)], check=True, capture_output=True)
        return path

    @staticmethod
    def noise(level, color="white"):
        """The source of a noise with this level in dB."""
        amplitude = 10 ** (level / 20) * 3 ** 0.5
        return f"anoisesrc=color={color}:amplitude={amplitude:.9f}:sample_rate=48000"

    @staticmethod
    def by_bytes(path):
        """What is measured where nothing says the level."""
        with mock.patch.object(meetings, "_levels", return_value={}):
            return meetings.measure(path)

    def test_of_an_open_stream_the_bytes_say_sound_and_the_level_says_silence(self):
        path = self.file(self.noise(-99))
        self.assertGreaterEqual(self.by_bytes(path)["loud"], 29)
        found = meetings.measure(path)
        self.assertEqual(found["loud"], 0)
        self.assertLess(found["far"], 2 * 30 * SILENCE)

    def test_a_faint_sound_is_heard(self):
        path = self.file(self.noise(-68))
        found = meetings.measure(path)
        self.assertGreaterEqual(found["loud"], 29)
        self.assertEqual(found, self.by_bytes(path))

    def test_the_microphone_changes_nothing(self):
        found = meetings.measure(self.file(self.noise(-99), near=self.noise(-20, "pink")))
        self.assertEqual(found["loud"], 0)
        self.assertGreater(found["near"], 20 * found["far"])


class TheProgram(unittest.TestCase):
    def test_the_ffmpeg_beside_the_ffprobe_is_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            for suffix in ("", ".exe"):
                probe, beside = Path(tmp, f"ffprobe{suffix}"), Path(tmp, f"ffmpeg{suffix}")
                for program in (probe, beside):
                    program.touch(0o755)
                self.assertEqual(programs.ffmpeg_for(str(probe)), str(beside))
                beside.unlink()
                with mock.patch.object(programs, "find", return_value=None):
                    self.assertEqual(programs.ffmpeg_for(str(probe)), "ffmpeg")


if __name__ == "__main__":
    unittest.main()
