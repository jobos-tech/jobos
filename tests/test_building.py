"""One video file of a stretch of a recorded day.

A file is built from the pieces that the player plays, so what the player starts is held here
too. The programs of a build are run by a function that ends them: it is shown with programs of
the tests' own, which stop writing, write without end or fill their error output.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import building, play, running, timeline
from jobos.server.archive import Archive
from jobos.server.building import BuildError
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")

LIMIT = 60
"""Seconds a test waits at most for what is due at once."""


class Case(unittest.TestCase):
    """Records and an archive in a temporary place, with one paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root / "data")
        self.store.add_job("acme")
        self.one, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def place(self, track, start, ended=None):
        """Where an archived segment lies, with its row in the records."""
        name = ring.segment_name(track, start)
        path = self.archive.path("acme", self.one.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.store.record_segment(self.one.id, "acme", name, track, start, 100, "0" * 64, ended)
        return path

    def rows(self, track):
        return self.store.segments("acme", track=track)

    def picture(self, start, seconds=6, keys=(0,), size="160x120", ended=None, more=()):
        """An archived picture recording of ten pictures a second, each unlike the others, with
        key frames at the seconds `keys`. Returns its row."""
        path = self.place("v", start, ended)
        subprocess.run(
            [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
             f"testsrc=size={size}:rate=10:duration={seconds}", "-c:v", "libx264", "-preset",
             "veryfast", "-pix_fmt", "yuv420p", "-g", "9999", "-keyint_min", "9999",
             "-sc_threshold", "0", "-force_key_frames", ",".join(map(str, keys)), *more,
             "-f", "matroska", str(path)], check=True, stdin=subprocess.DEVNULL)
        return self.store.segment(self.one.id, path.name)


PROBE = ("/programs/ffprobe -v error -show_entries stream=codec_type -of json "
         "-f matroska -protocol_whitelist file -i {}")
"""How the player asks for the streams of a sound file."""

MAKE = (
    "/programs/ffmpeg -v error -nostdin -y -f matroska -protocol_whitelist file -i VIDEO "
    "-f matroska -protocol_whitelist file -i SOUND-1 "
    "-f matroska -protocol_whitelist file -i SOUND+2 "
    "-f matroska -protocol_whitelist file -i SOUND+7 -filter_complex "
    "anullsrc=r=48000:cl=mono:d=600[silence];"
    "[1:a:0]aresample=48000,aformat=channel_layouts=mono,atrim=start_sample=48000[s1x0];"
    "[1:a:1]aresample=48000,aformat=channel_layouts=mono,atrim=start_sample=48000[s1x1];"
    "[2:a:0]aresample=48000,aformat=channel_layouts=mono,adelay=96000S:all=1[s2x0];"
    "[3:a:0]aresample=48000,aformat=channel_layouts=mono,adelay=336000S:all=1[s3x0];"
    "[3:a:1]aresample=48000,aformat=channel_layouts=mono,adelay=336000S:all=1[s3x1];"
    "[silence][s1x0][s1x1][s2x0][s3x0][s3x1]"
    "amix=inputs=6:duration=first:normalize=0:dropout_transition=0[sound] "
    "-map 0:v:0 -map [sound] -c:v copy -c:a aac -b:a 96k -ac 1 -shortest "
    "-map_metadata -1 -map_chapters -1 -movflags +faststart -f mp4 TARGET")
"""How it has a file made of a picture, a sound file that began a second before it, one with a
single stream two seconds after it, one that cannot be read, and one seven seconds after it."""


class Player(Case):
    """What `play` starts, and the part of it that a build uses too. Nothing is started here."""

    def test_what_the_player_starts_is_what_it_started_before(self):
        """The words of every program for one recording, against texts that were kept from before
        the building of a file took a function out of the making."""
        streams = {-1: 2, 2: 1, 4: 0, 7: 2}
        names = {str(self.place("v", T0)): "VIDEO"}
        for at in streams:
            names[str(self.place("a", T0 + at))] = f"SOUND{at:+d}"
        started = []

        def asked(command, **_):
            started.append([names.get(word, word) for word in command])
            count = streams[int(started[-1][-1].removeprefix("SOUND"))]
            return mock.Mock(returncode=0, stdout=json.dumps(
                {"streams": [{"codec_type": "audio"}] * count}))

        def run(command, gone=None):
            names[command[-1]] = "TARGET"
            started.append([names.get(word, word) for word in command])
            return 1        # as when ffmpeg made nothing

        with mock.patch.object(play, "_where", self.root / "work"), \
                mock.patch.object(play.subprocess, "run", asked), \
                mock.patch.object(play, "run", run), \
                mock.patch.object(play.programs, "find", lambda name: f"/programs/{name}"), \
                mock.patch.object(play.programs, "ffprobe_for",
                                  lambda ffmpeg: f"/programs/{ffmpeg}".replace("mpeg", "probe")), \
                self.assertRaises(timeline.TimelineError):
            play.recording(self.store, self.archive, "acme", T0 + 1)
        self.assertEqual([" ".join(words) for words in started],
                         [*(PROBE.format(f"SOUND{at:+d}") for at in streams), MAKE])
        # No word of the command has a space in it, so the text says where each one ends.
        self.assertEqual([word for words in started for word in words if " " in word], [])

    def test_the_sounds_are_laid_by_their_starts_and_one_without_streams_is_left_out(self):
        self.place("v", T0)
        paths = {at: self.place("a", T0 + at) for at in (-3, 0, 5)}
        counted = []

        def count(path):
            counted.append(path)
            return {-3: 2, 0: 0, 5: 1}[next(at for at in paths if paths[at] == path)]

        found = play.laid(self.archive, "acme", self.rows("v")[0], self.rows("a"), count)
        self.assertEqual(found, [(paths[-3], -3, 2), (paths[5], 5, 1)])
        self.assertEqual(counted, list(paths.values()), "each file is asked once, in its order")
        self.assertEqual(play.laid(self.archive, "acme", self.rows("v")[0], [], count), [])


STAND_IN = """import os
import subprocess
import sys
import time

way, noted = sys.argv[1], sys.argv[2]
if way != "second":
    second = subprocess.Popen([sys.executable, __file__, "second", noted])
    with open(noted + ".part", "w") as numbers:
        numbers.write(f"{os.getpid()} {second.pid}")
    os.replace(noted + ".part", noted)
os.write(1, b"a little")
for _ in range(9000):
    if way == "writes":
        os.write(1, bytes(65536))
    time.sleep(0.01)
"""
"""A stand-in for a small program that starts the real one, as some that are called ffmpeg are on
Windows. It notes the numbers of both in a file, writes a little, and then stops or writes on
without end. Both go on for longer than a test waits for their end."""


class Runner(unittest.TestCase):
    """How the programs of a build are run and ended. ffmpeg is not needed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.root = Path(tmp.name)
        self.where = self.root / "1.part"
        self.where.mkdir()
        self.noted = self.root / "numbers"
        self.program = self.root / "program.py"
        self.program.write_text(STAND_IN, encoding="utf-8")
        self.addCleanup(self.end)
        self.started, real = [], subprocess.Popen

        def start(*arguments, **more):
            self.given = more
            self.started.append(real(*arguments, **more))
            return self.started[-1]

        patch = mock.patch.object(building.subprocess, "Popen", start)
        patch.start()
        self.addCleanup(patch.stop)

    def end(self):
        """End what a test has left running, by the numbers that were noted."""
        for number in self.numbers():
            if running.alive(number):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(number, getattr(signal, "SIGKILL", signal.SIGTERM))

    def numbers(self):
        try:
            return [int(number) for number in files.patiently(self.noted.read_text).split()]
        except FileNotFoundError:
            return []

    def run_it(self, words, seconds=LIMIT, most=10 ** 7, gone=lambda: False):
        return building.worked([sys.executable, *words], self.where, seconds, most, gone)

    def refused(self, code, *arguments, **more):
        with self.assertRaises(BuildError) as caught:
            self.run_it(*arguments, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_it_returns_the_status_and_keeps_both_outputs(self):
        status = self.run_it(["-c", "import os, sys; print(repr(sys.stdin.read()), os.getcwd()); "
                                    "print('a word', file=sys.stderr); raise SystemExit(3)"])
        self.assertEqual(status, 3)
        read, place = (self.where / "out").read_text().strip().split(" ", 1)
        self.assertEqual((read, self.given["stdin"]), ("''", subprocess.DEVNULL),
                         "its input is empty, whatever that of the tests is")
        self.assertEqual(Path(place).resolve(), self.where.resolve())
        self.assertEqual((self.where / "said").read_text().strip(), "a word")
        self.assertEqual(self.run_it(["-c", ""]), 0)
        self.assertEqual((self.where / "said").read_text(), "", "the words are of the last one")

    def test_the_log_has_the_last_line_that_a_failed_program_said(self):
        lines = ("import sys; sys.stderr.write('first\\n' * 5000 + 'x' * 300 + '\\n\\n'); "
                 "sys.exit(1)")
        with self.assertLogs("jobos.server", "INFO") as logs:
            self.run_it(["-c", lines])
            self.run_it(["-c", "raise SystemExit(2)"])
        self.assertEqual([line.split(" ended with ")[1] for line in logs.output],
                         ["status 1: " + "x" * 200, "status 2: it said nothing"])
        with self.assertNoLogs("jobos.server"):
            self.run_it(["-c", "import sys; print('a word', file=sys.stderr)"])

    def test_a_program_that_stops_writing_is_ended_at_its_deadline(self):
        began = time.monotonic()
        error = self.refused("timeout", [str(self.program), "stops", str(self.noted)], seconds=1)
        self.assertEqual(str(error), "ffmpeg took too long over a part of it")
        self.assertGreaterEqual(time.monotonic() - began, 1)
        self.assertLess(time.monotonic() - began, 40, "it was left to end by itself")

    def test_a_program_that_writes_without_end_is_ended_at_the_bound(self):
        """What lies in the directory from before counts too."""
        (self.where / "p0000.mp4").write_bytes(bytes(100_000))
        error = self.refused("too_large", [str(self.program), "writes", str(self.noted)],
                             seconds=20, most=300_000)
        self.assertEqual(str(error), "the file grew larger than it can be")

    def test_a_program_that_has_ended_above_the_bound_is_refused_too(self):
        writes = ["-c", "import sys; sys.stdout.write('x' * 5000)"]
        self.refused("too_large", writes, most=4999)
        self.assertEqual(self.run_it(writes, most=5000), 0)

    def test_a_program_that_fills_its_error_output_is_waited_for(self):
        """A pipe that nobody empties takes 64 KB, and the program then waits for ever."""
        self.assertEqual(self.run_it(["-c", "import sys; sys.stderr.write('x' * 4_000_000)"],
                                     seconds=20), 0)
        self.assertEqual((self.where / "said").stat().st_size, 4_000_000)

    def test_no_program_is_left_after_a_cancel_a_deadline_the_bound_and_an_error_of_jobos(self):
        """Neither the program nor the one that it started itself, and the first has been waited
        for when the function returns. Each way out is taken once both have begun."""
        def begun():
            return self.noted.exists()

        def fails():
            if begun():
                raise OSError("the records cannot be read")
            return False

        class Clock:
            @staticmethod
            def monotonic():
                return 1000 * begun()

        ways = {"a cancel": ("stops", {"gone": begun}, "gone"),
                "a deadline": ("stops", {"seconds": 900}, "timeout"),
                "the bound": ("writes", {"most": 1000}, "too_large"),
                "an error": ("stops", {"gone": fails}, None)}
        for name, (way, more, code) in ways.items():
            with self.subTest(name):
                self.noted.unlink(missing_ok=True)
                before = len(self.started)
                clock = Clock if name == "a deadline" else time
                with mock.patch.object(building, "time", clock), \
                        self.assertRaises(BuildError if code else OSError) as caught:
                    self.run_it([str(self.program), way, str(self.noted)], **more)
                self.assertIsNotNone(self.started[before].returncode, "it was not waited for")
                self.assertEqual(getattr(caught.exception, "code", None), code)
                self.assertEqual(len(self.numbers()), 2)
                self.assertEqual(self.left(), [], "a program still runs")

    def left(self):
        """The noted numbers of programs that have not ended after some seconds."""
        deadline = time.monotonic() + 20
        while (still := [one for one in self.numbers() if running.alive(one)]) \
                and time.monotonic() < deadline:
            time.sleep(0.05)
        return still

    def test_nothing_is_started_for_a_build_that_nobody_waits_for(self):
        error = self.refused("gone", ["-c", ""], gone=lambda: True)
        self.assertEqual(str(error), "nobody waits for the file any more")
        self.assertEqual((self.started, list(self.where.iterdir())), ([], []))

    def test_a_missing_program_is_told_from_a_missing_directory(self):
        with self.assertRaises(BuildError) as caught:
            building.worked([str(self.root / "no-such-program")], self.where, 1, 1, lambda: False)
        self.assertEqual((caught.exception.code, str(caught.exception)),
                         ("no_ffmpeg", "ffmpeg was not found on the server"))
        with self.assertRaises(FileNotFoundError):
            building.worked([sys.executable, "-c", ""], self.root / "nowhere", 1, 1, lambda: False)


@needs_ffmpeg
class Cut(Case):
    """Where a file begins, by the key frames of a recording that lies in the archive."""

    def setUp(self):
        super().setUp()
        # What is made in the system's temporary directory is made here, to be seen.
        self.work = self.root / "work"
        self.work.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.work))
        patch.start()
        self.addCleanup(patch.stop)

    def cut(self, picture, first):
        """The second of the recording at which a file for a stretch from `T0 + first` begins."""
        try:
            return round(building.cut(self.archive, "acme", picture, T0 + first, FFMPEG)
                         - picture["start"], 4)
        finally:
            self.assertEqual(list(self.work.iterdir()), [], "a look leaves something behind")

    def refused(self, code, picture, first):
        with self.assertRaises(BuildError) as caught:
            self.cut(picture, first)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_it_begins_with_the_last_key_frame_at_or_before_the_stretch(self):
        picture = self.picture(T0, seconds=12, keys=(0, 2.3, 5, 9.9))
        self.assertEqual({first: self.cut(picture, first) for first in (0, 2, 3, 4, 5, 6, 9, 10)},
                         {0: 0.0, 2: 0.0, 3: 2.3, 4: 2.3, 5: 5.0, 6: 5.0, 9: 5.0, 10: 9.9})
        self.assertEqual(building.cut(self.archive, "acme", picture, T0 + 6, FFMPEG), T0 + 5)

    def test_a_recording_that_begins_later_is_taken_from_its_first_key_frame(self):
        self.assertEqual(self.cut(self.picture(T0 + 4), 0), 0.0)
        self.assertEqual(self.cut(self.picture(T0 + 40), -600), 0.0)

    def test_a_beginning_that_is_more_than_ten_seconds_from_a_key_frame_is_refused_with_both_places(
            self):
        """The two places are whole seconds, by which a stretch is asked for, and asking from
        either is taken: a key frame between two seconds is before the later one."""
        picture = self.picture(T0, seconds=50, keys=(0, 3.4, 27.2, 33))
        error = self.refused("no_cut", picture, 14)
        self.assertEqual(error.more, {"before": T0 + 4, "after": T0 + 28})
        self.assertEqual(str(error), "the picture cannot be cut within 10 seconds before that "
                                     "moment")
        self.assertEqual((self.cut(picture, 4), self.cut(picture, 28)), (3.4, 27.2))
        self.assertEqual(self.refused("no_cut", picture, 48).more,
                         {"before": T0 + 33, "after": None}, "no key frame follows")

    def test_ten_seconds_before_the_stretch_are_near_enough(self):
        picture = self.picture(T0, seconds=20, keys=(0, 6))
        self.assertEqual(self.cut(picture, 16), 6.0)
        self.refused("no_cut", picture, 17)

    def test_a_recording_that_had_ended_before_the_stretch_holds_nothing_of_it(self):
        """Its computer did not say when it ended, and the file does: the last picture is the one
        of the second 5.9."""
        picture = self.picture(T0, seconds=6, keys=(0, 5))
        self.assertEqual(self.cut(picture, 5), 5.0)
        error = self.refused("nothing", picture, 6)
        self.assertEqual(str(error), "nothing of that time is left to build it from")

    def test_the_seconds_are_counted_from_the_first_picture(self):
        """The times of a file can begin elsewhere than at nothing. The player's file, which a
        piece is, begins with the first picture all the same."""
        picture = self.picture(T0, seconds=8, keys=(0, 4), more=("-output_ts_offset", "2.5"))
        self.assertEqual({first: self.cut(picture, first) for first in (0, 3, 4, 7)},
                         {0: 0.0, 3: 0.0, 4: 4.0, 7: 4.0})
        self.refused("nothing", picture, 8)

    def test_a_recording_that_is_a_playlist_is_read_as_no_other_file(self):
        """A paired computer decides what bytes an archived file holds. One that begins like a
        playlist names another file, which ffprobe opens when it is left to guess."""
        real = self.archive.path("acme", self.one.id, self.picture(T0 + 3000)["name"])
        listed = self.place("v", T0)
        shutil.copy(real, listed.with_name("other.mkv"))
        listed.write_text("ffconcat version 1.0\nfile other.mkv\n", encoding="utf-8")
        row = self.store.segment(self.one.id, listed.name)
        self.refused("nothing", row, 1)
        listed.unlink()
        self.refused("nothing", row, 1)     # and one that has gone

    def test_a_look_has_a_bound_of_its_own(self):
        """A file of many small packets makes ffprobe write without end. Its words are read into
        the memory of the server, so they are few."""
        picture = self.picture(T0)
        with mock.patch.object(building, "LOOK_BYTES", 100):
            self.refused("too_large", picture, 1)
        asked, worked = [], building.worked

        def noted(command, where, seconds, most, gone):
            asked.append((seconds, most, gone()))
            return worked(command, where, seconds, most, gone)

        with mock.patch.object(building, "worked", noted):
            self.cut(picture, 1)
        self.assertEqual(asked, [(play.PROBE_SECONDS, 4_000_000, False)])

    def test_what_a_look_wrote_before_it_failed_is_no_answer(self):
        """As one that the system ended for want of memory: its times stop anywhere."""
        picture = self.picture(T0)

        def fails(command, where, *_):
            (where / "out").write_text("0.000000,K__\n5.900000,___\n", encoding="utf-8")
            return -9

        with mock.patch.object(building, "worked", fails):
            self.refused("nothing", picture, 1)

    def test_a_missing_ffprobe_is_said_plainly(self):
        picture = self.picture(T0)
        with mock.patch.object(building.programs, "ffprobe_for", lambda _: "no-such-ffprobe"):
            self.refused("no_ffmpeg", picture, 1)


class Programs(unittest.TestCase):

    def test_a_program_named_from_the_servers_directory_is_found_from_another_one(self):
        """The programs of a build run in its directory."""
        relative = os.path.join("bin", "ffprobe")
        with mock.patch.object(building.programs, "ffprobe_for", lambda _: relative):
            build = building._Build(None, "acme", Path("somewhere"), "ffmpeg", lambda: False)
        self.assertEqual(build.ffprobe, os.path.join(os.getcwd(), relative))
        with mock.patch.object(building.programs, "ffprobe_for", lambda _: "ffprobe"):
            build = building._Build(None, "acme", Path("somewhere"), "ffmpeg", lambda: False)
        self.assertEqual(build.ffprobe, "ffprobe", "a bare name is looked up on the PATH")


if __name__ == "__main__":
    unittest.main()
