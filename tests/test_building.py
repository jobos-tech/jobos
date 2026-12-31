"""One video file of a stretch of a recorded day.

A file is built from the pieces that the player plays, so what the player starts is held here
too, and each piece of a file is held against what the player makes of the same recording. The
programs of a build are run by a function that ends them: it is shown with programs of the tests'
own, which stop writing, write without end or fill their error output.
"""

import array
import contextlib
import itertools
import json
import math
import os
import re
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
from tests import color_patches
from tests.test_server_play import stated

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")

RATE = 48000

LIMIT = 60
"""Seconds a test waits at most for what is due at once."""


def packets(path, kind, *entries):
    """What ffprobe says of each packet of a file's picture (`v`) or sound (`a`)."""
    said = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", f"{kind}:0", "-show_entries",
         f"packet={','.join(entries)}", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout
    return [line.split(",")[:len(entries)] for line in said.split()]


def pictures(path):
    """Every picture of a file: the second at which it is shown, and a digest of what it shows. The
    times are those in the file. ffmpeg has been seen to guess others for the last pictures before
    a border."""
    said = subprocess.run(
        [FFMPEG, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-fps_mode",
         "passthrough", "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout
    shown = [line.split(",")[5].strip() for line in said.splitlines() if not line.startswith("#")]
    times = sorted(float(time) for time, in packets(path, "v", "pts_time"))
    return list(zip(times, shown, strict=True))


def samples(path):
    """The sound of a file as a player hears it that plays one frame of it behind the other."""
    said = subprocess.run(
        [FFMPEG, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    found = array.array("h")
    found.frombytes(said)
    if sys.byteorder == "big":
        found.byteswap()
    return found


def steps(path):
    """The samples from each frame of a file's sound to the next one."""
    times = [int(time) for time, in packets(path, "a", "pts")]
    return {after - before for before, after in itertools.pairwise(times)}


class Case(unittest.TestCase):
    """Records and an archive in a temporary place, with one paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        # Windows can refuse for a moment to remove what a program that has ended had open.
        self.addCleanup(files.patiently, tmp.cleanup)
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

    def pieces(self):
        """What a build is given for every picture recording that the archive has."""
        return [building.Piece(row, play._sounds(self.store, "acme", row))
                for row in self.rows("v")]


PROBE = ("/programs/ffprobe -v error -show_entries stream=index,codec_type,start_time -of json "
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
    "[3:a:1]aresample=48000,aformat=channel_layouts=mono,adelay=422400S:all=1[s3x1];"
    "[silence][s1x0][s1x1][s2x0][s3x0][s3x1]"
    "amix=inputs=6:duration=first:normalize=0:dropout_transition=0[sound] "
    "-map 0:v:0 -map [sound] -c:v copy -c:a aac -b:a 96k -ac 1 -shortest "
    "-map_metadata -1 -map_chapters -1 -movflags +faststart -f mp4 TARGET")
"""How it has a file made of a picture, a sound file that began a second before it, one with a
single stream two seconds after it, one that cannot be read, and one seven seconds after it, whose
second stream begins 1.8 seconds after its first."""


class Player(Case):
    """What `play` starts, and the part of it that a build uses too. Nothing is started here."""

    def test_what_the_player_starts_is_what_it_started_before(self):
        """The words of every program for one recording, against texts that were kept from before
        the building of a file took a function out of the making."""
        streams = {-1: ["0.0", "0.0"], 2: ["0.0"], 4: [], 7: ["0.0", "1.8"]}
        names = {str(self.place("v", T0)): "VIDEO"}
        for at in streams:
            names[str(self.place("a", T0 + at))] = f"SOUND{at:+d}"
        started = []

        def asked(command, **_):
            started.append([names.get(word, word) for word in command])
            starts = streams[int(started[-1][-1].removeprefix("SOUND"))]
            return mock.Mock(returncode=0, stdout=json.dumps({"streams": [
                {"index": index, "codec_type": "audio", "start_time": start}
                for index, start in enumerate(starts)]}))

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
        asked = []

        def streams(path):
            asked.append(path)
            return {-3: [0, 1.8], 0: [], 5: [0]}[next(at for at in paths if paths[at] == path)]

        found = play.laid(self.archive, "acme", self.rows("v")[0], self.rows("a"), streams)
        self.assertEqual(found, [(paths[-3], -3, [0, 1.8]), (paths[5], 5, [0])])
        self.assertEqual(asked, list(paths.values()), "each file is asked once, in its order")
        self.assertEqual(play.laid(self.archive, "acme", self.rows("v")[0], [], streams), [])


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
                with contextlib.suppress(OSError):      # it has ended since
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
            if not files.WINDOWS:       # which can refuse for a moment, and then the times stay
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


@needs_ffmpeg
class Files(Case):
    """Files that a real ffmpeg builds of recordings that the tests make: a counter runs in the
    picture, in which no two are alike, and the tone is another one in every second."""

    def setUp(self):
        super().setUp()
        # In an address, what follows the # would be no part of the file's name.
        self.where = self.root / "acme's #1.part"
        self.where.mkdir()
        patch = mock.patch.object(play, "_where", self.root / "play")
        patch.start()
        self.addCleanup(patch.stop)

    def sound(self, start, seconds):
        """An archived sound recording: a tone on the far side, and silence on the near one."""
        path = self.place("a", start)
        subprocess.run(
            [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
             f"aevalsrc='0.3*sin(2*PI*t*(200+10*({start - T0}+floor(t))))':s={RATE}:d={seconds}",
             "-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=mono:d={seconds}", "-map", "0:a",
             "-map", "1:a", "-c:a", "libopus", "-b:a", "40k", "-ac", "1", "-f", "matroska",
             str(path)], check=True, stdin=subprocess.DEVNULL)

    def build(self, first, last, **more):
        given = {"most": 10 ** 9, "ffmpeg": FFMPEG, "gone": lambda: False,
                 "spare": lambda count: None, "done": lambda count: None}
        return building.build(self.archive, "acme", self.pieces(), T0 + first, T0 + last,
                              self.where, **{**given, **more})

    def hold(self, made, last=math.inf):
        """Hold every piece of a finished file against what the player makes of its recording: the
        same pictures, each at its time, and the same sound under them. `last` is the moment, from
        `T0` on, at which the file ends before its last recording does. No picture from after it
        is in the file, and the last ones before it can be lacking: those that are stored behind
        one from after it."""
        shown, heard = pictures(made.path), samples(made.path)
        self.assertLessEqual(steps(made.path), {1023, 1024, 1025}, "a frame of sound is missing")
        self.assertEqual((made.pieces[0][0], made.pieces[0][1]), (0.0, made.begins))
        self.assertAlmostEqual(shown[0][0], 0.0, delta=0.001, msg="it begins with a picture")
        edges = [second for second, _ in made.pieces[1:]] + [math.inf]
        for (second, moment), edge in zip(made.pieces, edges, strict=True):
            played = play.recording(self.store, self.archive, "acme", int(moment), ffmpeg=FFMPEG)
            skipped = moment - played.start
            end = T0 + last - played.start if edge == math.inf else math.inf
            want = [(at - skipped, digest) for at, digest in pictures(played.path)
                    if skipped - 0.001 < at < end - 0.001]
            found = [(at - second, digest) for at, digest in shown
                     if second - 0.002 < at < edge - 0.002]
            lost = len(want) - len(found) if end < math.inf else 0
            self.assertIn(lost, range(4))
            self.assertEqual([digest for _, digest in found],
                             [digest for _, digest in want[:len(want) - lost]])
            for (at, _), (due, _) in zip(found, want):
                self.assertAlmostEqual(at, due, delta=0.002, msg="a picture is not at its time")
            alone, late = samples(played.path), round(skipped * RATE)
            most = min(len(alone) - late, len(heard) - round(second * RATE))
            # Behind a cut a decoder needs some frames to give the sound back, and what an encoder
            # took for noise is made up anew each time. The tone has an amplitude of 9800.
            far = max(abs(heard[round(second * RATE) + at] - alone[late + at])
                      for at in range(4096, most - 2048, 97))
            self.assertLess(far, 1000, "the sound does not lie under its picture")

    def test_a_file_holds_what_the_player_plays_piece_after_piece(self):
        """The second recording began a second before the first had ended."""
        for start, seconds in ((0, 6), (5, 7), (12, 5)):
            self.picture(T0 + start, seconds=seconds)
        self.sound(T0 - 1, 9)
        self.sound(T0 + 8, 12)
        made, = self.build(0, 100)
        self.assertEqual([moment - T0 for _, moment in made.pieces], [0, 5, 12])
        self.assertEqual((made.path, made.begins), (self.where / "1.mp4", T0))
        # A piece takes the time of whole frames of its sound, a little longer than its picture.
        for (second, _), due in zip(made.pieces, (0, 6, 13)):
            self.assertTrue(due <= second < due + 0.05, made.pieces)
        self.assertAlmostEqual(made.ends, T0 + 17, delta=0.05)
        self.hold(made)

    def test_a_break_is_a_cut_and_the_text_names_the_moment_behind_it(self):
        self.picture(T0, seconds=4)
        self.picture(T0 + 3600, seconds=4)
        made, = self.build(0, 7200)
        self.assertEqual([moment - T0 for _, moment in made.pieces], [0, 3600])
        self.assertAlmostEqual(made.pieces[1][0], 4, delta=0.05)
        self.assertAlmostEqual(play.length(made.path), 8, delta=0.1)
        self.assertAlmostEqual(made.ends, T0 + 3604, delta=0.05)
        self.hold(made)

    def test_it_begins_with_the_key_frame_before_the_stretch_and_ends_with_the_stretch(self):
        self.picture(T0, seconds=12, keys=(0, 2.3, 10))
        self.picture(T0 + 12, seconds=8, keys=(0, 5))
        self.sound(T0, 20)
        made, = self.build(4, 18)
        self.assertAlmostEqual(made.begins, T0 + 2.3, delta=0.001)
        self.assertEqual(made.pieces[0], (0.0, made.begins))
        self.assertAlmostEqual(made.pieces[1][0], 9.7, delta=0.05)
        self.assertEqual(made.ends, T0 + 18)
        self.hold(made, last=18)

    def test_every_picture_up_to_the_end_is_there_where_none_is_stored_ahead_of_its_time(self):
        """The recorder asks every encoder but x264 for such recordings."""
        self.picture(T0, seconds=8, keys=(0, 5), more=("-bf", "0"))
        made, = self.build(0, 7)
        times = [at for at, _ in pictures(made.path)]
        self.assertEqual((len(times), round(times[-1], 2)), (70, 6.9))
        self.hold(made, last=7)

    def test_a_file_says_of_its_colors_what_its_recordings_say(self):
        """An encoder says it in the description that the copying keeps. A recording that says
        nothing has another description, and so it begins a file of its own."""
        marked = ("-vf", "format=yuv420p,setparams=range=tv:colorspace=bt709:"
                         "color_primaries=bt709:color_trc=bt709")
        self.picture(T0, keys=(0, 3), more=marked)
        self.picture(T0 + 6, more=marked)
        self.picture(T0 + 12)
        joined, alone = self.build(4, 18)
        self.assertEqual([moment - T0 for _, moment in joined.pieces], [3, 6])
        self.assertEqual(color_patches.marks(joined.path), color_patches.MARKS)
        self.assertNotIn("color_space", color_patches.marks(alone.path))

    def test_no_moment_after_the_end_is_shown_where_it_lies_in_two_recordings(self):
        """The first goes on until a second after the end, and the second one has begun before."""
        self.picture(T0, seconds=8)
        self.picture(T0 + 6, seconds=6)
        self.sound(T0, 12)
        made, = self.build(0, 7)
        self.assertEqual((made.pieces, made.ends), ([(0.0, T0)], T0 + 7))
        self.hold(made, last=7)

    def test_a_stretch_inside_one_recording_is_cut_at_both_ends(self):
        self.picture(T0, seconds=12, keys=(0, 5, 10))
        self.sound(T0, 12)
        made, = self.build(6, 9)
        self.assertEqual((made.begins, len(made.pieces)), (T0 + 5, 1))
        self.assertAlmostEqual(play.length(made.path), 4, delta=0.05)
        self.hold(made, last=9)

    def test_a_change_of_the_pictures_size_makes_a_second_file(self):
        """And the size that comes back a third one: the pieces stay in their order."""
        for number, size in enumerate(("160x120", "160x120", "128x96", "160x120")):
            self.picture(T0 + 4 * number, seconds=4, keys=(0, 2), size=size)
        self.sound(T0, 16)
        files = self.build(3, 15)
        self.assertEqual([made.path.name for made in files], ["1.mp4", "2.mp4", "3.mp4"])
        self.assertEqual([[moment - T0 for _, moment in made.pieces] for made in files],
                         [[2, 4], [8], [12]])
        self.assertEqual([round(made.ends - T0) for made in files], [8, 12, 15])
        for made in files:
            self.hold(made, last=15 if made is files[-1] else math.inf)

    def test_a_recording_that_is_a_playlist_is_read_as_no_other_file(self):
        """Neither a picture nor a sound under one. The build goes on with what is left."""
        self.picture(T0, seconds=4)
        self.picture(T0 + 8, seconds=4)
        self.sound(T0, 6)
        for track in "va":
            real = self.archive.path("acme", self.one.id, self.rows(track)[0]["name"])
            listed = self.place(track, T0 + 4)
            shutil.copy(real, listed.with_name(f"{track}.mkv"))
            listed.write_text(f"ffconcat version 1.0\nfile {track}.mkv\n", encoding="utf-8")
        made, = self.build(0, 100)
        self.assertEqual([moment - T0 for _, moment in made.pieces], [0, 8])
        self.hold(made)

    def test_where_nothing_comes_of_the_first_recording_the_next_one_begins_the_file(self):
        """It is cut at its own key frame then, as a recording that began while another ran."""
        self.place("v", T0).write_bytes(b"not a recording")
        self.picture(T0 + 1, seconds=9, keys=(0, 4))
        made, = self.build(6, 100)
        self.assertEqual(made.begins, T0 + 5)
        self.hold(made)

    def test_a_build_has_its_bound_and_leaves_nothing_outside_its_directory(self):
        self.picture(T0, seconds=6)
        before = {path for path in self.root.rglob("*") if self.where not in path.parents}
        with self.assertRaises(BuildError) as caught:
            self.build(0, 100, most=1000)
        self.assertEqual(caught.exception.code, "too_large")
        self.assertEqual({path for path in self.root.rglob("*")
                          if self.where not in path.parents}, before)


LIST = """ffconcat version 1.0
file 'p0000.mp4'
duration 293.361333
inpoint 6.500000
file 'p0001.mp4'
duration 299.861333
"""
"""The list for a stretch that begins inside its first recording. Each piece has 14056 frames of
1024 samples."""

JOIN = ("-v error -nostdin -y "
        "-f concat -protocol_whitelist file -i picture.txt "
        "-f concat -protocol_whitelist file -i sound.txt "
        "-map 0:v:0 -map 1:a:0 -c copy -copyts -map_metadata -1 -map_chapters -1 "
        "-movflags +faststart -f mp4 1.mp4")

FORM = {"codec_name": "h264", "profile": "High", "level": 40, "width": 1920, "height": 1080,
        "pix_fmt": "yuv420p", "time_base": "1/16000", "extradata_hash": "SHA256:0f"}


class Steps(Case):
    """What a build starts, asks and tells, in its order. A stand-in does the work of the programs,
    so ffmpeg is not needed."""

    def setUp(self):
        super().setUp()
        self.where = self.root / "1.part"
        self.where.mkdir()
        self.did, self.lists = [], []
        self.gone = lambda: False
        self.fails = {}         # what a program does not do, by its step
        self.keys = {}          # what is said of a picture's packets, by its start
        self.forms = {}         # what is other than usual in the form of a piece, by its file
        self.stored = "0.000000,0.000000\n299.700000,299.700000\n"
        self.streams = json.dumps({"streams": [     # what is said of the streams of a sound
            {"index": 0, "codec_type": "audio", "start_time": "0.000000"},
            {"index": 1, "codec_type": "audio", "start_time": "1.800000"}]})
        self.commands = []      # with what the pieces were made
        for module, name, stand_in in (
                (building, "worked", self.worked),
                (building.programs, "find", lambda name: f"/programs/{name}"),
                (building.programs, "ffprobe_for", lambda _: "/programs/ffprobe")):
            patch = mock.patch.object(module, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def worked(self, command, where, seconds, most, gone):
        """Does what each program of a build would do, and notes what it was given."""
        self.assertEqual((where, gone), (self.where, self.gone))
        program = "ffprobe" if "-show_entries" in command else "ffmpeg"
        self.assertEqual(command[0], os.path.abspath(f"/programs/{program}"))
        words = " ".join(command[1:])
        name = Path(command[-1]).name
        if "-f concat" in words:
            step = "join"
            self.lists.append((words, *((where / f"{kind}.txt").read_text(encoding="utf-8")
                                        for kind in ("picture", "sound"))))
            (where / name).write_bytes(stated(self.fails.get("length", 400)) + bytes(100))
        elif program == "ffmpeg":
            step = "piece"
            self.commands.append(words)
            (where / name).write_bytes(stated(self.fails.get(name, 299.84)) + bytes(500))
        elif "-show_data_hash" in words:
            step, name = "form", command[command.index("-i") + 1]
            (where / "out").write_text(json.dumps({"streams": [
                {"codec_type": "audio", "nb_frames": "14056", "sample_rate": "48000"},
                {"codec_type": "video", "nb_frames": "3000", **FORM, **self.forms.get(name, {})},
            ]}), encoding="utf-8")
        elif "packet=pts_time,dts_time" in words:
            step, name = "stored", command[command.index("-i") + 1]
            (where / "out").write_text(self.stored, encoding="utf-8")
        else:
            step = "look" if "packet=pts_time,flags" in words else "streams"
            name = Path(command[command.index("-i") + 1]).name
            start = ring.parse_name(name)[1] - T0
            (where / "out").write_text(self.keys.get(start, "0.000000,K__\n299.900000,___\n")
                                       if step == "look" else self.streams,
                                       encoding="utf-8")
        self.did.append((step, name, seconds, most))
        return 1 if name in self.fails.get(step, ()) else 0

    def build(self, first, last, starts=None, spare=None, **more):
        """Build a stretch of the recordings that begin at these seconds from `T0` on."""
        for start in starts or ():
            self.place("v", T0 + start)
        return building.build(
            self.archive, "acme", self.pieces(), T0 + first, T0 + last, self.where, 10 ** 9,
            "ffmpeg", self.gone, spare or (lambda count: self.did.append(("spare", count))),
            lambda count: self.did.append(("done", count)), **more)

    def refused(self, code, *arguments, **more):
        with self.assertRaises(BuildError) as caught:
            self.build(*arguments, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_what_a_build_does_in_its_order_with_the_time_the_room_and_the_count_of_each_step(self):
        """The first recording ended after 200 seconds, and of the second nobody said when it
        ended, so it counts to the end of its period."""
        self.place("v", T0, ended=T0 + 200)
        second = self.place("v", T0 + 310)
        sound = self.place("a", T0 + 312)
        self.build(0, 10_000)
        piece = len(stated(1)) + 500
        most = 10 ** 9
        names = [row["name"] for row in self.rows("v")]
        self.assertEqual(names[1], second.name)
        look = (play.PROBE_SECONDS, building.LOOK_BYTES)
        self.assertEqual([(step[0], step[1], *([step[2], step[3] - look[1] < 2000]
                                               if step[2:3] == look[:1] else step[2:]))
                          for step in self.did], [
            ("look", names[0], look[0], True),
            ("spare", 100 + 12_000 * 200),
            ("piece", "p0000.mp4", building.PIECE_SECONDS, most),
            ("form", "p0000.mp4", look[0], True),
            ("done", 1),
            ("spare", 100 + 12_000 * 290),
            ("streams", sound.name, look[0], True),
            ("piece", "p0001.mp4", building.PIECE_SECONDS, most),
            ("form", "p0001.mp4", look[0], True),
            ("done", 2),
            ("spare", 2 * piece),
            ("join", "1.mp4", building.JOIN_SECONDS, most)])

    def test_each_side_of_the_sound_is_laid_where_it_begins(self):
        for streams, laid in ((self.streams, ["adelay=48000S:all=1", "adelay=134400S:all=1"]),
                              ("", []), (self.streams[:40], [])):
            with self.subTest(streams):
                self.setUp()
                self.streams = streams
                self.place("a", T0 + 1)
                self.build(0, 10_000, [0])
                self.assertEqual(re.findall(r"adelay=[^\[]*", self.commands[0]), laid)

    def test_the_lists_of_a_join_have_the_length_of_every_piece_and_the_two_cuts(self):
        """The stretch ends with the second 143 of its last recording. A picture from after it is
        stored for 142.7 there, ahead of one from before it."""
        self.keys = {0: "0.000000,K__\n6.500000,K__\n299.900000,___\n"}
        self.stored = ("0.000000,-0.200000\n142.800000,142.600000\n143.200000,142.700000\n"
                       "142.900000,142.800000\n143.100000,142.900000\n143.300000,143.000000\n")
        made, = self.build(7, 443, [0, 300])
        self.assertEqual(self.lists, [(JOIN, LIST + "outpoint 142.700000\n",
                                       LIST + "outpoint 143.000000\n")])
        self.assertEqual(made.path, self.where / "1.mp4")
        self.assertEqual(made.pieces[0], (0.0, T0 + 6.5))
        self.assertAlmostEqual(made.pieces[1][0], 14056 * 1024 / 48000 - 6.5, places=9)
        self.assertEqual(made.pieces[1][1], T0 + 300)
        self.assertEqual(made.begins, T0 + 6.5)
        self.assertEqual(made.ends, T0 + 443)

    def test_a_stretch_of_whole_recordings_is_cut_nowhere(self):
        """The last one ends with its picture, at the same moment as the stretch."""
        self.fails["p0001.mp4"] = 300
        self.build(0, 600, [0, 300])
        for listed in self.lists[0][1:]:
            self.assertEqual([line.split()[0] for line in listed.splitlines()],
                             ["ffconcat", *["file", "duration"] * 2])
        self.assertNotIn("stored", [step[0] for step in self.did])

    def test_a_file_ends_with_its_recording_where_that_ends_before_the_stretch(self):
        """Also where the recording is cut at its beginning, from which nothing is counted."""
        self.keys = {0: "0.000000,K__\n6.500000,K__\n299.900000,___\n"}
        made, = self.build(7, 303, [0])
        self.assertAlmostEqual(made.ends, T0 + 299.84, places=6)
        self.assertNotIn("outpoint", "".join(self.lists[0][1:]))

    def test_what_begins_after_a_recording_that_reaches_the_end_is_not_made(self):
        self.fails["p0000.mp4"] = 300
        made, = self.build(0, 300, [0, 298, 299])
        self.assertEqual(made.pieces, [(0.0, T0)])
        self.assertEqual([step[1] for step in self.did if step[0] in ("piece", "done")],
                         ["p0000.mp4", 1, 2, 3], "and it counts as one that is behind")

    def test_a_stretch_that_ends_while_the_last_picture_stands_has_all_pictures(self):
        """The last one was taken 0.3 seconds before the end, and the file goes on after it."""
        self.fails["p0000.mp4"] = 300.02
        self.build(0, 300, [0])
        for listed in self.lists[0][1:]:
            self.assertEqual(listed.splitlines()[-1], "outpoint 300.000000")

    def test_a_new_file_begins_where_a_field_of_the_form_differs_and_nowhere_else(self):
        """By what ffprobe says of the pieces. Each field decides by itself."""
        self.assertEqual(len(self.build(0, 1200, [0, 300, 600])), 1)
        for field in FORM:
            with self.subTest(field):
                self.lists.clear()
                self.forms = {"p0001.mp4": {field: "other"}}
                files = self.build(1, 700)
                self.assertEqual([[moment - T0 for _, moment in made.pieces] for made in files],
                                 [[0], [300], [600]])
                self.assertEqual([[listed.count("file") for listed in lists]
                                  for _, *lists in self.lists], [[1, 1]] * 3)
                self.assertEqual([["outpoint" in listed for listed in lists]
                                  for _, *lists in self.lists], [[False] * 2] * 2 + [[True] * 2],
                                 "the stretch ends in the last file alone")

    def test_what_nothing_can_be_made_of_is_left_out_and_counted(self):
        """The look at the first recording fails, and ffmpeg fails at the third and makes a file
        without a length of the fourth."""
        names = [ring.segment_name("v", T0 + start) for start in (0, 300, 600, 900, 1200)]
        self.fails = {"look": names[:1], "piece": ["p0002.mp4"], "p0003.mp4": 0}
        made, = self.build(0, 1500, [0, 300, 600, 900, 1200])
        self.assertEqual([moment - T0 for _, moment in made.pieces], [300, 1200])
        self.assertEqual([step[1] for step in self.did if step[0] == "done"], [1, 2, 3, 4, 5])
        self.assertEqual([step[1] for step in self.did if step[0] == "look"], names[:2],
                         "the look goes on until a file has begun")
        self.assertEqual([step[1] for step in self.did if step[0] == "form"],
                         ["p0001.mp4", "p0004.mp4"])

    def test_a_build_of_which_no_piece_is_left_fails(self):
        self.fails = {"piece": ["p0000.mp4", "p0001.mp4"]}
        error = self.refused("nothing", 0, 600, [0, 300])
        self.assertEqual(str(error), "nothing of that time is left to build it from")
        self.assertEqual(self.lists, [])
        self.assertEqual([step[0] for step in self.did if step[0] == "look"], ["look"] * 2)

    def test_a_stretch_that_cannot_be_cut_is_refused_before_a_piece_is_made(self):
        self.refused("no_cut", 100, 600, [0, 300])
        self.assertEqual([step[0] for step in self.did], ["look"])

    def test_a_build_ends_with_the_error_of_whoever_keeps_the_room(self):
        """Before the first piece, before the second and before the join. Nothing is started after
        it."""
        class Full(Exception):
            pass

        for before, count in ((1, 1), (2, 4), (3, 7)):
            with self.subTest(before):
                self.did.clear()
                asked = itertools.count(1)

                def spare(_):
                    if next(asked) == before:
                        raise Full

                with self.assertRaises(Full):
                    self.build(0, 600, [0, 300], spare=spare)
                self.assertEqual(len(self.did), count, self.did)

    def test_a_piece_that_failed_for_want_of_room_is_not_left_out(self):
        """The room was there before it was begun. A file with a hole would be the end of it."""
        class Full(Exception):
            pass

        self.fails = {"piece": ["p0001.mp4"]}

        def spare(count):
            if [step[1] for step in self.did if step[0] == "piece"][1:]:
                raise Full

        with self.assertRaises(Full):
            self.build(0, 900, [0, 300, 600], spare=spare)
        self.assertEqual(self.did[-1][:2], ("piece", "p0001.mp4"), "nothing is started after it")

    def test_a_join_that_fails_or_has_no_length_is_said_with_a_line_in_the_log(self):
        for fails in ({"join": ["1.mp4"]}, {"length": 0}):
            with self.subTest(fails):
                self.fails = fails
                (self.where / "said").write_text("first\nthe last line\n", encoding="utf-8")
                with self.assertLogs("jobos.server", "INFO") if "length" in fails \
                        else contextlib.nullcontext() as logs:
                    error = self.refused("failed", 0, 300, [0])
                self.assertEqual(str(error), "ffmpeg could not build it: the server's log says "
                                             "more")
                if logs:
                    self.assertIn("the last line", logs.output[0])

    def test_a_piece_that_ffprobe_cannot_read_ends_the_build(self):
        """ffmpeg has made it a moment before, so something is wrong with the programs."""
        for step, name in (("form", "p0000.mp4"), ("stored", "p0001.mp4")):
            with self.subTest(step):
                self.did.clear()
                self.fails = {step: [name]}
                self.assertEqual(str(self.refused("failed", 0, 500, [0, 300])),
                                 "ffmpeg could not build it: the server's log says more")
                self.assertEqual(self.did[-1][:2], (step, name))


class Programs(unittest.TestCase):

    def test_a_program_named_from_the_servers_directory_is_found_from_another_one(self):
        """The programs of a build run in its directory. A bare name is what is left where a
        program was not found, and it is looked up on the `PATH` again."""
        def started(found, beside):
            with mock.patch.object(building.programs, "find", lambda _: found), \
                    mock.patch.object(building.programs, "ffprobe_for", lambda _: beside):
                build = building._Build(None, "acme", Path("somewhere"), "ffmpeg", lambda: False)
            return build.ffmpeg, build.ffprobe

        names = [os.path.join("bin", name) for name in ("ffmpeg", "ffprobe")]
        self.assertEqual(started(*names), tuple(os.path.join(os.getcwd(), name)
                                                for name in names))
        self.assertEqual(started(None, "ffprobe"), ("ffmpeg", "ffprobe"))


if __name__ == "__main__":
    unittest.main()
