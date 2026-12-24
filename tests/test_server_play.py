"""One recording with its sound as a file a browser plays.

The files are made by a real ffmpeg from recordings that the tests generate: a picture that
turns from black to white at a known second, and sound with tones at known seconds. Where a
tone lies in the file against where the picture turns says whether the two are in step.
"""

import array
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import play, retention, timeline
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")

WIDTH, HEIGHT, RATE = 160, 120, 48000


def probe(path):
    """What ffprobe says of a file's streams and of the file."""
    done = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries",
         "stream=codec_name,codec_type,channels,start_time,duration:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def packets(path):
    """The sizes of a file's picture packets, in the order they are stored."""
    done = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=size",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return done.stdout.split()


def heard(path):
    """The stretches of a file's sound that hold a tone, `(begin, end)` in seconds."""
    done = subprocess.run(
        [FFMPEG, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "s16le",
         "-ar", str(RATE), "-ac", "1", "-"], capture_output=True, check=True)
    samples = array.array("h")
    samples.frombytes(done.stdout[:len(done.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    runs = []
    for index, sample in enumerate(samples):
        if abs(sample) > 1000:
            # A tone crosses zero many times a second; a tenth of a second apart is a pause.
            if runs and index - runs[-1][1] < RATE // 10:
                runs[-1][1] = index
            else:
                runs.append([index, index])
    return [(round(first / RATE, 2), round(last / RATE, 2)) for first, last in runs]


def turns_white(path):
    """The second of a file at which its picture turns from black to white."""
    done = subprocess.run(
        [FFMPEG, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0", "-f", "rawvideo",
         "-pix_fmt", "gray", "-"], capture_output=True, check=True)
    size = WIDTH * HEIGHT
    pictures = [done.stdout[at:at + size] for at in range(0, len(done.stdout), size)]
    first = next(index for index, picture in enumerate(pictures)
                 if sum(picture) / size > 128)
    shown = subprocess.run(
        [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return sorted(float(moment) for moment in shown.stdout.split())[first]


def boxes(path):
    """The kinds of the boxes an MP4 file is made of, in their order."""
    data, found, at = Path(path).read_bytes(), [], 0
    while at + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        if size == 1:
            size = struct.unpack(">Q", data[at + 8:at + 16])[0]
        found.append(kind.decode("ascii"))
        if size < 8:
            break
        at += size
    return found


class PlayCase(unittest.TestCase):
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
        # Whatever is made for playing is made here, so that a test can see what is left.
        self.work = self.root / "work"
        self.work.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.work))
        patch.start()
        self.addCleanup(patch.stop)

    def place(self, track, start, client=None, ended=None):
        """Where an archived segment lies, with its row in the records."""
        client = client or self.one
        name = ring.segment_name(track, start)
        path = self.archive.path("acme", client.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.store.record_segment(client.id, "acme", name, track, start, 100, "0" * 64, ended)
        return path

    def picture(self, start, seconds=4, turns=2, **more):
        """An archived picture segment of ten pictures a second: black, and white from the
        second `turns` on."""
        path = self.place("v", start, **more)
        subprocess.run(
            [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
             f"color=c=black:s={WIDTH}x{HEIGHT}:r=10:d={seconds},"
             f"drawbox=t=fill:c=white:enable='gte(t,{turns})'",
             "-c:v", "libx264", "-preset", "ultrafast", "-g", "10", "-pix_fmt", "yuv420p",
             str(path)], check=True)
        return path

    def sound(self, start, far=None, near=None, seconds=5, sides=("far", "near"), **more):
        """An archived sound segment of `seconds` with a stream for each of `sides`. A side
        is silent, or holds one tone that is given as `(begin, length)` in seconds."""
        path = self.place("a", start, **more)
        tones = {"far": far, "near": near}
        command = [FFMPEG, "-v", "error", "-y"]
        for side in sides:
            if tones[side] is None:
                source = f"anullsrc=r={RATE}:cl=mono:d={seconds}"
            else:
                begin, length = tones[side]
                source = (f"sine=frequency=440:sample_rate={RATE}:duration={length},"
                          f"adelay={int(begin * 1000)},apad=whole_dur={seconds}")
            command += ["-f", "lavfi", "-i", source]
        for index, side in enumerate(sides):
            command += ["-map", f"{index}:a", f"-metadata:s:a:{index}", f"title={side}"]
        subprocess.run([*command, "-c:a", "libopus", "-b:a", "40k", "-ac", "1", str(path)],
                       check=True)
        return path

    def play(self, at, ffmpeg=FFMPEG, **more):
        return play.recording(self.store, self.archive, "acme", at, ffmpeg=ffmpeg, **more)

    def refused(self, code, at, **more):
        with self.assertRaises(timeline.TimelineError) as caught:
            self.play(at, **more)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def left(self):
        """The names of the files that lie where files for playing are made."""
        return sorted(path.name for path in self.work.iterdir())

    def assertNear(self, found, expected, by=0.05):
        self.assertEqual(len(found), len(expected), found)
        for (begin, end), (first, last) in zip(found, expected):
            self.assertAlmostEqual(begin, first, delta=by, msg=found)
            self.assertAlmostEqual(end, last, delta=by, msg=found)


@needs_ffmpeg
class Made(PlayCase):
    def test_the_file_is_mp4_with_the_picture_as_it_was_recorded_and_one_sound_stream(self):
        source = self.picture(T0)
        self.sound(T0, far=(1, 1))
        made = self.play(T0 + 1)
        said = probe(made.path)
        self.assertEqual([(stream["codec_type"], stream["codec_name"])
                          for stream in said["streams"]], [("video", "h264"), ("audio", "aac")])
        self.assertEqual(said["streams"][1]["channels"], 1)
        self.assertEqual(packets(made.path), packets(source), "the picture is not encoded anew")
        self.assertAlmostEqual(float(said["format"]["duration"]), 4.0, delta=0.05)
        # A player that has the whole file finds the index before the pictures and the sound.
        kinds = boxes(made.path)
        self.assertLess(kinds.index("moov"), kinds.index("mdat"))

    def test_it_says_when_the_file_begins_how_long_it_is_and_where_the_moment_lies(self):
        self.picture(T0)
        made = self.play(T0 + 3)
        self.assertEqual((made.start, made.at), (T0, 3.0))
        self.assertAlmostEqual(made.seconds, 4.0, delta=0.05)
        self.assertEqual(self.play(T0).at, 0.0)

    def test_sound_and_picture_are_in_step(self):
        """The sound file began a second before the picture file, as the two do in a ring.
        Its tone begins three seconds in: at the second two of the picture, where it turns."""
        self.picture(T0, turns=2)
        self.sound(T0 - 1, far=(3, 1))
        made = self.play(T0)
        self.assertAlmostEqual(turns_white(made.path), 2.0, delta=0.01)
        self.assertNear(heard(made.path), [(2.0, 3.0)])
        for stream in probe(made.path)["streams"]:
            self.assertAlmostEqual(float(stream["start_time"]), 0.0, delta=0.03)

    def test_a_sound_file_that_began_after_the_picture_is_laid_that_much_later(self):
        self.picture(T0)
        self.sound(T0 + 2, far=(0.5, 0.5))
        self.assertNear(heard(self.play(T0).path), [(2.5, 3.0)])

    def test_two_sound_files_that_overlap_the_recording_and_both_sides_are_one_stream(self):
        self.picture(T0)
        self.sound(T0 - 1, far=(3, 1), near=(1.5, 0.5))
        self.sound(T0 + 3, far=(0.5, 0.5), seconds=3)
        made = self.play(T0)
        self.assertNear(heard(made.path), [(0.5, 1.0), (2.0, 3.0), (3.5, 4.0)])
        self.assertEqual(len(probe(made.path)["streams"]), 2)

    def test_the_sound_is_cut_and_padded_to_the_length_of_the_picture(self):
        self.picture(T0, seconds=4)
        self.sound(T0 + 1, far=(0, 6), seconds=6)        # it goes on after the picture ended
        said = probe(self.play(T0).path)
        picture, sound = (float(stream["duration"]) for stream in said["streams"])
        self.assertAlmostEqual(picture, 4.0, delta=0.01)
        self.assertAlmostEqual(sound, picture, delta=0.05)
        self.sound(T0 + 601, far=(0, 1), seconds=1)      # and one that ends before it does
        self.picture(T0 + 600, seconds=4)
        said = probe(self.play(T0 + 600).path)
        picture, sound = (float(stream["duration"]) for stream in said["streams"])
        self.assertAlmostEqual(sound, picture, delta=0.05)

    def test_a_recording_without_sound_plays_silent(self):
        self.picture(T0)
        made = self.play(T0)
        said = probe(made.path)
        self.assertEqual([stream["codec_type"] for stream in said["streams"]],
                         ["video", "audio"])
        self.assertAlmostEqual(float(said["streams"][1]["duration"]), 4.0, delta=0.05)
        self.assertEqual(heard(made.path), [])

    def test_the_sound_of_another_computer_is_not_laid_under_it(self):
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.picture(T0)
        self.sound(T0, far=(1, 1), client=other)
        self.assertEqual(heard(self.play(T0, clients=[self.one.id]).path), [])

    def test_a_sound_file_with_one_stream_is_laid_under_it_all_the_same(self):
        self.picture(T0)
        self.sound(T0, far=(1, 1), sides=("far",))
        self.assertNear(heard(self.play(T0).path), [(1.0, 2.0)])

    def test_a_sound_file_that_cannot_be_read_is_left_out(self):
        self.picture(T0)
        self.place("a", T0 - 1).write_bytes(b"not a recording at all " * 40)
        self.sound(T0 + 1, far=(1, 1))
        self.assertNear(heard(self.play(T0).path), [(2.0, 3.0)])

    def test_nothing_but_picture_and_sound_goes_from_the_files_into_the_one_played(self):
        """A recorder writes no title and no chapters. A file that holds some is a paired
        computer's doing, and neither reaches the browser."""
        source = self.picture(T0)
        described = self.root / "described.txt"
        described.write_text(";FFMETADATA1\ntitle=a title\n[CHAPTER]\nTIMEBASE=1/1000\n"
                             "START=0\nEND=2000\ntitle=a chapter\n", encoding="utf-8")
        with_more = source.with_name("with-more.mkv")
        subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(source), "-f", "ffmetadata",
                        "-i", str(described), "-map", "0:v", "-map_metadata", "1",
                        "-map_chapters", "1", "-c", "copy", str(with_more)], check=True)
        with_more.replace(source)
        made = self.play(T0)
        done = subprocess.run(
            [FFPROBE, "-v", "error", "-show_chapters", "-show_entries",
             "stream=codec_type:format_tags", "-of", "json", str(made.path)],
            capture_output=True, text=True, check=True)
        said = json.loads(done.stdout)
        self.assertEqual([stream["codec_type"] for stream in said["streams"]],
                         ["video", "audio"])
        self.assertEqual(said["chapters"], [])
        self.assertNotIn("title", said["format"].get("tags") or {})

    def test_a_picture_file_that_is_a_playlist_is_not_followed(self):
        """A paired computer decides what bytes an archived file holds. One that begins like
        a playlist names another file, which ffmpeg opens when it is left to guess."""
        real = self.picture(T0 + 3000)
        listed = self.place("v", T0)
        shutil.copy(real, listed.with_name("other.mkv"))
        listed.write_text("ffconcat version 1.0\nfile other.mkv\n", encoding="utf-8")
        error = self.refused("no_picture", T0 + 1)
        self.assertIn("stopped", str(error))
        self.assertEqual(self.left(), [])

    def test_a_sound_file_that_is_a_playlist_is_not_followed(self):
        self.picture(T0)
        real = self.sound(T0 + 3000, far=(1, 1))
        listed = self.place("a", T0)
        shutil.copy(real, listed.with_name("other.mkv"))
        listed.write_text("ffconcat version 1.0\nfile other.mkv\n", encoding="utf-8")
        self.assertEqual(heard(self.play(T0).path), [], "the tone of the file it names")


@needs_ffmpeg
class Moments(PlayCase):
    def test_a_moment_after_a_file_ended_gets_the_file_that_began_just_after(self):
        """How one recording follows another: whoever played a file to its end asks for the
        moment at which it ended."""
        self.picture(T0, seconds=4, turns=1)
        self.picture(T0 + 6, seconds=4, turns=3)
        made = self.play(T0 + 4)
        self.assertEqual((made.start, made.at), (T0 + 6, 0.0))
        self.assertAlmostEqual(turns_white(made.path), 3.0, delta=0.01)
        self.assertEqual(self.left(), [made.path.name], "the first file was made and removed")
        self.assertEqual(self.play(T0 + 3).start, T0, "a moment within the first")

    def test_a_moment_at_which_the_recording_had_stopped_has_no_file(self):
        self.picture(T0)
        error = self.refused("no_picture", T0 + 100)
        self.assertIn("stopped", str(error))
        error = self.refused("no_picture", T0 - 60)
        self.assertIn("nothing was recorded", str(error))
        self.assertEqual(self.left(), [])

    def test_two_computers_at_one_moment_have_to_be_told_apart(self):
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.picture(T0, turns=1)
        self.picture(T0, turns=3, client=other)
        error = self.refused("several_clients", T0 + 1)
        self.assertEqual(error.more["clients"], sorted([self.one.id, other.id]))
        self.assertAlmostEqual(turns_white(self.play(T0, clients=[other.id]).path), 3.0,
                               delta=0.01)
        self.assertAlmostEqual(turns_white(self.play(T0, clients=[self.one.id]).path), 1.0,
                               delta=0.01)

    def test_a_recording_whose_picture_is_no_longer_kept_is_answered_as_its_frame_is(self):
        self.picture(T0)
        self.sound(T0, far=(1, 1))
        now = T0 + ring.PERIOD + 86400 + 10
        self.assertEqual(retention.prune(self.store, self.archive, 1, now)[0], 1)
        error = self.refused("not_kept", T0 + 1)
        with self.assertRaises(timeline.TimelineError) as caught:
            timeline.frame(self.store, self.archive, "acme", T0 + 1, ffmpeg=FFMPEG)
        self.assertEqual((error.code, str(error)),
                         (caught.exception.code, str(caught.exception)))
        self.assertEqual(self.left(), [])

    def test_a_missing_ffmpeg_is_said_plainly(self):
        self.picture(T0)
        self.refused("no_ffmpeg", T0, ffmpeg=str(self.root / "no-such-program"))
        self.assertEqual(self.left(), [])


class Command(unittest.TestCase):
    """What ffmpeg is asked to do. Nothing is started here."""

    def command(self, sounds):
        return play.command("ffmpeg", Path("v.mkv"), sounds, Path("out.mp4"))

    def test_every_input_is_named_as_matroska_and_as_a_local_file(self):
        for sounds in ([], [(Path("a.mkv"), -1, 2)], [(Path("a.mkv"), 2, 1),
                                                       (Path("b.mkv"), -3, 2)]):
            command = self.command(sounds)
            inputs = [index for index, word in enumerate(command) if word == "-i"]
            self.assertEqual(len(inputs), 1 + len(sounds))
            for index in inputs:
                self.assertEqual(command[index - 4:index],
                                 ["-f", "matroska", "-protocol_whitelist", "file"])
            self.assertEqual(command[inputs[0] + 1], "v.mkv")

    def test_no_list_of_files_is_given_to_ffmpeg(self):
        command = self.command([(Path("a.mkv"), -1, 2), (Path("b.mkv"), 2, 2)])
        self.assertNotIn("concat", " ".join(command))
        self.assertEqual([word for word in command if word.endswith((".txt", ".ffconcat"))], [])

    def test_the_picture_is_copied_and_the_sound_is_one_aac_stream(self):
        command = self.command([(Path("a.mkv"), 0, 2)])
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertEqual(command[command.index("-c:a") + 1], "aac")
        self.assertEqual(command[command.index("-ac") + 1], "1")
        self.assertIn("-shortest", command)
        self.assertEqual(command[command.index("-movflags") + 1], "+faststart")
        self.assertEqual(command[-3:], ["-f", "mp4", "out.mp4"])


class Limits(PlayCase):
    """Which sound is read, how many files are made at a time, and what ends a making.
    ffmpeg is not needed."""

    def test_only_sound_of_the_computer_that_can_overlap_the_picture_is_read(self):
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        last = T0 + ring.PERIOD + timeline.LATE_SECONDS
        self.place("v", T0)
        self.place("a", T0 - 250, ended=T0 - 100)       # it had ended
        self.place("a", T0 - 80, ended=T0)              # it ended as the picture began
        self.place("a", T0 - 299)                       # it may have run into the picture
        self.place("a", T0 - 60, ended=T0 + 1)
        self.place("a", T0 + 2)
        self.place("a", last - 1)                       # the last second the picture can hold
        self.place("a", last)
        self.place("a", T0 + 3, client=other)
        self.place("a", T0 - ring.PERIOD - timeline.LATE_SECONDS - 1)
        segment = self.store.segment(self.one.id, ring.segment_name("v", T0))
        found = play._sounds(self.store, "acme", segment)
        self.assertEqual([(sound["client"], sound["start"] - T0) for sound in found],
                         [(self.one.id, -299), (self.one.id, -60), (self.one.id, 2),
                          (self.one.id, last - 1 - T0)])

    def test_two_are_made_at_a_time_and_a_third_waits(self):
        self.place("v", T0)
        inside, most, lock = [], [0], threading.Lock()
        entered, release = threading.Semaphore(0), threading.Event()

        def made(*arguments, **more):
            with lock:
                inside.append(1)
                most[0] = max(most[0], len(inside))
            entered.release()
            release.wait(10)
            with lock:
                inside.pop()
            return None         # as when ffmpeg made nothing

        def ask():
            with self.assertRaises(timeline.TimelineError):
                self.play(T0)

        with mock.patch.object(play, "_made", made):
            threads = [threading.Thread(target=ask) for _ in range(3)]
            for thread in threads:
                thread.start()
            self.assertTrue(entered.acquire(timeout=10))
            self.assertTrue(entered.acquire(timeout=10))
            self.assertFalse(entered.acquire(timeout=0.5), "a third is made beside two")
            release.set()
            for thread in threads:
                thread.join(10)
        self.assertEqual(most[0], 2)
        self.assertEqual([thread.is_alive() for thread in threads], [False] * 3)

    def test_one_that_waits_for_its_turn_gives_up_when_the_asker_has_gone(self):
        self.place("v", T0)
        release, entered = threading.Event(), threading.Semaphore(0)

        def made(*arguments, **more):
            entered.release()
            release.wait(10)

        with mock.patch.object(play, "_made", made):
            threads = [threading.Thread(target=lambda: self.assertRaises(
                timeline.TimelineError, self.play, T0)) for _ in range(2)]
            for thread in threads:
                thread.start()
            self.assertTrue(entered.acquire(timeout=10))
            self.assertTrue(entered.acquire(timeout=10))
            outcome = []

            def third():
                try:
                    self.play(T0, gone=lambda: True)
                except ConnectionError:
                    outcome.append("gave up")
                except timeline.TimelineError:
                    outcome.append("was made")

            waiting = threading.Thread(target=third)
            waiting.start()
            waiting.join(5)
            try:
                self.assertEqual(outcome, ["gave up"], "it still waits for its turn")
            finally:
                release.set()
                for thread in [*threads, waiting]:
                    thread.join(10)

    def started(self):
        """Has every program that `play` starts noted here."""
        started, real = [], subprocess.Popen

        def start(*arguments, **more):
            started.append(real(*arguments, **more))
            return started[-1]

        patch = mock.patch.object(play.subprocess, "Popen", start)
        patch.start()
        self.addCleanup(patch.stop)
        return started

    def test_the_program_is_ended_when_the_asker_has_gone(self):
        started = self.started()
        asked = []

        def gone():
            asked.append(1)
            return len(asked) > 2

        began = time.monotonic()
        with mock.patch.object(play, "PLAY_SECONDS", 8), self.assertRaises(ConnectionError):
            play.run([sys.executable, "-c", "import time; time.sleep(30)"], gone)
        self.assertLess(time.monotonic() - began, 15, "it was left to end by itself")
        self.assertIsNotNone(started[0].poll(), "the program still runs")

    def test_the_program_is_ended_when_it_takes_too_long(self):
        started = self.started()
        began = time.monotonic()
        with mock.patch.object(play, "PLAY_SECONDS", 0.3), \
                self.assertRaises(timeline.TimelineError) as caught:
            play.run([sys.executable, "-c", "import time; time.sleep(30)"])
        self.assertEqual(caught.exception.code, "timeout")
        self.assertLess(time.monotonic() - began, 15, "it was left to end by itself")
        self.assertIsNotNone(started[0].poll(), "the program still runs")

    def test_a_program_that_ends_by_itself_says_how(self):
        self.assertEqual(play.run([sys.executable, "-c", "raise SystemExit(0)"]), 0)
        self.assertEqual(play.run([sys.executable, "-c", "raise SystemExit(3)"]), 3)


class Length(unittest.TestCase):
    """The length an MP4 file states of itself, read from its header."""

    def file(self, *parts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "file.mp4"
        path.write_bytes(b"".join(parts))
        return path

    @staticmethod
    def box(kind, content):
        return struct.pack(">I4s", 8 + len(content), kind) + content

    def test_the_length_is_the_duration_over_the_time_scale(self):
        short = self.box(b"mvhd", struct.pack(">B3xIIII", 0, 1, 2, 1000, 4500) + bytes(80))
        long = self.box(b"mvhd", struct.pack(">B3xQQIQ", 1, 1, 2, 600, 1800) + bytes(80))
        for header, seconds in ((short, 4.5), (long, 3.0)):
            path = self.file(self.box(b"ftyp", b"isom"), self.box(b"free", bytes(9)),
                             self.box(b"moov", self.box(b"udta", b"") + header),
                             self.box(b"mdat", bytes(100)))
            self.assertEqual(play.length(path), seconds)

    def test_a_file_that_states_none_has_none(self):
        for content in (b"", b"not an MP4 file", self.box(b"ftyp", b"isom"),
                        self.box(b"moov", self.box(b"udta", b"")),
                        self.box(b"moov", self.box(b"mvhd", bytes(8))),
                        struct.pack(">I4s", 3, b"moov"),
                        struct.pack(">I4s", 1000, b"moov") + bytes(4),      # it was cut short
                        self.box(b"moov", self.box(b"mvhd", bytes(100)))):
            self.assertIsNone(play.length(self.file(content)), content)


if __name__ == "__main__":
    unittest.main()
