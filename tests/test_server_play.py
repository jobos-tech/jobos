"""One recording with its sound as a file a browser plays.

The files are made by a real ffmpeg from recordings that the tests generate: a picture that
turns from black to white at a known second, and sound with tones at known seconds. Where a
tone lies in the file against where the picture turns says whether the two are in step.
"""

import array
import http.client
import json
import shutil
import socket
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
from jobos.server import play, retention, running, timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
OWNER = "owner-token-for-tests"
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
Popen = subprocess.Popen        # the class itself, also where a test notes the starts
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")

WIDTH, HEIGHT, RATE = 160, 120, 48000

LIMIT = 60
"""Seconds a test waits at most for what is due at once."""

SLOW = """import os
import sys
import time

with open(sys.argv[-1], "wb") as made:
    made.write(b"a little of a recording")
open(os.path.join(sys.argv[1], str(os.getpid())), "w").close()
parent = os.getppid()
for _ in range(1200):
    if os.getppid() != parent:      # the test run has gone
        break
    time.sleep(0.5)
"""
"""A stand-in for an ffmpeg that is still at work: it writes a little of the file it is to
make, which is its last argument, notes in the directory that is its first that it has
begun, and then goes on for longer than any test waits."""

QUICK = "import sys; open(sys.argv[-1], 'wb').write(bytes.fromhex(sys.argv[1]))"
"""A stand-in for an ffmpeg that makes its file at once: the bytes that it is given."""


def stated(seconds):
    """The bytes of an MP4 file that is a header alone, which states this length."""
    def box(kind, content):
        return struct.pack(">I4s", 8 + len(content), kind) + content

    header = struct.pack(">B3xIIII", 0, 1, 2, 1000, int(seconds * 1000)) + bytes(80)
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", header))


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
        patch = mock.patch.object(play, "_where", self.work)
        patch.start()
        self.addCleanup(patch.stop)
        # What `play` knows that it started and made is this test's alone.
        for known in ("_programs", "_files"):
            patch = mock.patch.object(play, known, set())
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

    def sound(self, start, far=None, near=None, seconds=5, sides=("far", "near"), begins=(0, 0),
              **more):
        """An archived sound segment of `seconds` with a stream for each of `sides`. A side
        is silent, or holds one tone that is given as `(begin, length)` in seconds. `begins` says
        when each side has its first packet, from which on its tone is counted."""
        path = self.place("a", start, **more)
        tones = {"far": far, "near": near}
        command = [FFMPEG, "-v", "error", "-y"]
        for side, first in zip(sides, begins):
            if tones[side] is None:
                source = f"anullsrc=r={RATE}:cl=mono:d={seconds}"
            else:
                begin, length = tones[side]
                source = (f"sine=frequency=440:sample_rate={RATE}:duration={length},"
                          f"adelay={int(begin * 1000)},apad=whole_dur={seconds}")
            command += ["-itsoffset", str(first), "-f", "lavfi", "-i", source]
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

    def until(self, holds, seconds=10):
        deadline = time.monotonic() + seconds
        while not holds() and time.monotonic() < deadline:
            time.sleep(0.02)
        return holds()

    def started(self):
        """Has every program that `play` starts noted here. One that a test leaves running
        is ended with the test."""
        started, real = [], subprocess.Popen

        def start(*arguments, **more):
            started.append(real(*arguments, **more))
            return started[-1]

        def end():
            for process in started:
                if process.poll() is None:
                    process.kill()
                process.wait(LIMIT)

        patch = mock.patch.object(play.subprocess, "Popen", start)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(end)
        return started

    def slow(self):
        """Put a program in the place of ffmpeg that begins a file and does not finish it.
        Returns the programs that are started; each notes in `self.began` that it runs."""
        script = self.root / "slow.py"
        script.write_text(SLOW, encoding="utf-8")
        self.began = self.root / "began"
        self.began.mkdir()
        patch = mock.patch.object(play, "command", lambda ffmpeg, picture, sounds, target: [
            sys.executable, str(script), str(self.began), str(target)])
        patch.start()
        self.addCleanup(patch.stop)
        return self.started()

    def quick(self, seconds=4.0):
        """Put a program in the place of ffmpeg that makes a file of this length at once."""
        patch = mock.patch.object(play, "command", lambda ffmpeg, picture, sounds, target: [
            sys.executable, "-c", QUICK, stated(seconds).hex(), str(target)])
        patch.start()
        self.addCleanup(patch.stop)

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

    def test_a_side_that_begins_later_in_its_file_is_laid_that_much_later(self):
        self.picture(T0)
        self.sound(T0, far=(0.5, 0.3), near=(0.5, 0.5), begins=(0, 1.8))
        self.assertNear(heard(self.play(T0).path), [(0.5, 0.8), (2.3, 2.8)])
        self.picture(T0 + 600)
        self.sound(T0 + 599, far=(0.5, 0.5), begins=(1.8, 0))
        self.assertNear(heard(self.play(T0 + 600).path), [(1.3, 1.8)])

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

    def test_a_computer_that_had_stopped_before_the_moment_does_not_have_to_be_told_apart(self):
        """As for a picture: one computer stopped a minute before the moment and said so,
        and the other was recording, so there is one recording to play."""
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.picture(T0, turns=1, ended=T0 + 4)
        self.picture(T0 + 62, turns=3, client=other, ended=T0 + 66)
        made = self.play(T0 + 64)
        self.assertEqual((made.start, made.at), (T0 + 62, 2.0))
        self.assertAlmostEqual(turns_white(made.path), 3.0, delta=0.01)
        self.assertEqual(self.play(T0 + 64, clients=[other.id]).start, T0 + 62)
        self.assertIn("stopped", str(self.refused("no_picture", T0 + 64, clients=[self.one.id])))

    def test_nothing_is_made_of_a_recording_that_had_stopped_before_the_moment(self):
        """Where the computer said when its file was last written, a moment after that
        costs no run of ffmpeg."""
        self.picture(T0, ended=T0 + 4)
        with mock.patch.object(play, "_made", return_value=None) as made:
            self.assertIn("stopped", str(self.refused("no_picture", T0 + 5)))
            self.assertIn("stopped", str(self.refused("no_picture", T0 + 64)))
            made.assert_not_called()
            # The second in which the file was last written may be in the file still.
            self.refused("no_picture", T0 + 4)
            self.assertEqual(made.call_count, 1)
        self.assertEqual(self.play(T0 + 3).start, T0)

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
        for sounds in ([], [(Path("a.mkv"), -1, [0, 0])], [(Path("a.mkv"), 2, [0]),
                                                            (Path("b.mkv"), -3, [0, 0])]):
            command = self.command(sounds)
            inputs = [index for index, word in enumerate(command) if word == "-i"]
            self.assertEqual(len(inputs), 1 + len(sounds))
            for index in inputs:
                self.assertEqual(command[index - 4:index],
                                 ["-f", "matroska", "-protocol_whitelist", "file"])
            self.assertEqual(command[inputs[0] + 1], "v.mkv")

    def test_the_silence_under_the_sound_has_an_end_past_the_longest_picture(self):
        """Left to `-shortest` alone, an ffmpeg has gone on encoding silence without an end
        after the picture had ended. So the silence has a length, and one that no picture
        segment reaches: a segment ends at most `LATE_SECONDS` after its period."""
        for sounds in ([], [(Path("a.mkv"), -1, [0, 0])]):
            graph = self.command(sounds)[self.command(sounds).index("-filter_complex") + 1]
            self.assertEqual(graph.split(";")[0],
                             f"anullsrc=r={play.RATE}:cl=mono:d={play.SILENCE_SECONDS}[silence]")
            self.assertEqual(graph.count("anullsrc"), 1)
        self.assertIsInstance(play.SILENCE_SECONDS, int)
        self.assertGreater(play.SILENCE_SECONDS, ring.PERIOD + timeline.LATE_SECONDS)

    def test_no_list_of_files_is_given_to_ffmpeg(self):
        command = self.command([(Path("a.mkv"), -1, [0, 0]), (Path("b.mkv"), 2, [0, 0])])
        self.assertNotIn("concat", " ".join(command))
        self.assertEqual([word for word in command if word.endswith((".txt", ".ffconcat"))], [])

    def test_the_picture_is_copied_and_the_sound_is_one_aac_stream(self):
        command = self.command([(Path("a.mkv"), 0, [0, 0])])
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


class Stopping(PlayCase):
    """What `stop` ends and removes, as a server has it do when it ends. No ffmpeg is
    needed: a stand-in is started in its place."""

    def setUp(self):
        super().setUp()
        self.place("v", T0)
        # The threads that ask are waited for last: by then the programs that a test left
        # running are ended, and nothing holds a making any more.
        self.threads = []
        self.addCleanup(lambda: [thread.join(LIMIT) for thread in self.threads])

    def outcome(self, at):
        """What becomes of a request for the recording of a moment: the recording, or the
        error that it ends with."""
        try:
            return play.recording(self.store, self.archive, "acme", at)
        except Exception as error:
            return error

    def made(self, at):
        """The recording of a moment, where a test expects one to be made."""
        found = self.outcome(at)
        self.assertIsInstance(found, play.Recording, "no recording was made")
        return found

    def asked(self, at):
        """Ask for a recording in a thread of its own. Returns the thread, and a list that
        holds what became of the request once the thread has ended."""
        outcome = []
        thread = threading.Thread(target=lambda: outcome.append(self.outcome(at)))
        thread.start()
        self.threads.append(thread)
        return thread, outcome

    def began_by(self, count):
        """Wait until so many stand-ins have begun their files. A request that has ended
        starts none any more."""
        self.until(lambda: len(list(self.began.iterdir())) == count
                   or not any(thread.is_alive() for thread in self.threads), LIMIT)
        self.assertEqual(len(list(self.began.iterdir())), count,
                         "the stand-in for ffmpeg did not begin")

    def abandoned(self):
        """Hold every making where it would wait for its program to be gone and where it
        would remove its file. Returns the event that lets them go on, which the end of
        the test sets at the latest."""
        go, test = threading.Event(), threading.current_thread()
        remove, wait = play.remove, Popen.wait

        def removed(path):
            if threading.current_thread() is not test:
                go.wait(LIMIT)
            remove(path)

        def waited(process, timeout=None):
            if threading.current_thread() is not test:
                go.wait(LIMIT)
            return wait(process, timeout=timeout)

        for patch in (mock.patch.object(play, "remove", removed),
                      mock.patch.object(Popen, "wait", waited)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(go.set)
        return go

    def test_stop_ends_the_program_and_removes_the_file_of_a_making_that_does_neither(self):
        """The thread of a request is abandoned when its server ends: it neither ends the
        program that it waits for nor removes the file. Here the making cannot end the
        program and is held where it would do the rest, so that what is found after `stop`
        is the doing of `stop`."""
        started, go = self.slow(), self.abandoned()
        with mock.patch.object(play, "POLL", 600):
            thread, outcome = self.asked(T0 + 1)
            self.began_by(1)
            pid = started[0].pid
            self.assertTrue(running.alive(pid))
            self.assertEqual([name[:11] for name in self.left()], ["jobos-play-"])
            play.stop()
            self.assertFalse(running.alive(pid), "the program still runs")
            self.assertEqual(self.left(), [], "the file that it was making stays")
            go.set()
            thread.join(LIMIT)
        self.assertEqual([type(found).__name__ for found in outcome],
                         ["ConnectionAbortedError"], "what the making ended with")
        self.assertEqual((play._programs, play._files), (set(), set()))

    def test_stop_removes_a_file_that_was_made_and_not_yet_sent(self):
        self.quick()
        made = self.made(T0 + 1)
        self.assertEqual((made.seconds, self.left()), (4.0, [made.path.name]))
        play.stop()
        self.assertEqual(self.left(), [], "a recording that nobody sends any more stays")
        self.assertEqual(play._files, set())

    def test_a_file_that_cannot_be_removed_does_not_keep_stop_from_the_others(self):
        """Windows removes no file that a program has open, as one that is being sent."""
        self.quick()
        first, second = self.made(T0 + 1), self.made(T0 + 1)
        remove = play.files.remove

        def refused(path):
            if Path(path) == first.path:
                raise PermissionError(13, "another program has the file open", str(path))
            return remove(path)

        with mock.patch.object(play.files, "remove", refused), \
                self.assertLogs("jobos.server", "WARNING") as logs:
            try:
                play.stop()
            except PermissionError:
                self.fail("`stop` gave up at the file that it could not remove")
        self.assertEqual(self.left(), [first.path.name], second.path.name)
        self.assertEqual(play._files, set(), "nobody uses it, and the next start removes it")
        self.assertEqual(len(logs.output), 1)
        self.assertIn(str(first.path), logs.output[0])

    def test_a_making_that_had_begun_starts_no_program_after_stop(self):
        """Between two of its steps a making runs no program that `stop` could end. It
        must not start one afterward: nothing would end that one."""
        started = self.slow()
        reached, go, sounds = threading.Event(), threading.Event(), play._sounds

        def held(*arguments):
            reached.set()
            go.wait(LIMIT)
            return sounds(*arguments)

        with mock.patch.object(play, "_sounds", held):
            thread, outcome = self.asked(T0 + 1)
            self.assertTrue(reached.wait(LIMIT))
            play.stop()
            go.set()
            self.until(lambda: started or not thread.is_alive(), LIMIT)
        self.assertEqual(started, [], "a program was started after `stop`")
        thread.join(LIMIT)
        self.assertEqual([type(found).__name__ for found in outcome],
                         ["ConnectionAbortedError"])
        self.assertEqual((self.left(), play._files), ([], set()))

    def test_a_making_that_stop_ended_does_not_go_on_to_the_recording_that_follows(self):
        """Around some moments two recordings can hold the picture, and the second is
        made where the first turns out not to hold it. After `stop` neither is made."""
        self.place("v", T0 + 6)
        started = self.slow()
        thread, outcome = self.asked(T0 + 4)
        self.began_by(1)
        play.stop()
        self.until(lambda: len(started) > 1 or not thread.is_alive(), LIMIT)
        self.assertEqual(len(started), 1, "the file was made again")
        thread.join(LIMIT)
        self.assertEqual([type(found).__name__ for found in outcome],
                         ["ConnectionAbortedError"])
        self.assertEqual((self.left(), play._files), ([], set()))

    def test_a_making_that_begins_after_stop_is_made(self):
        """`stop` ends what is being made. It does not turn the making off."""
        self.quick()
        play.stop()
        made = self.made(T0 + 1)
        self.assertEqual(self.left(), [made.path.name])

    def test_a_file_that_is_removed_is_none_of_those_that_stop_removes(self):
        self.quick()
        made = self.made(T0 + 1)
        self.assertEqual(play._files, {made.path})
        play.remove(made.path)
        self.assertEqual((self.left(), play._files), ([], set()))
        play.remove(made.path)      # a second time does nothing


class Address(PlayCase):
    """`GET /v1/owner/jobs/<job>/play`, asked of a real listener."""

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, self.archive, OWNER, ffmpeg=FFMPEG or "ffmpeg")
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def get(self, query, token=OWNER, job="acme"):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=60)
        self.addCleanup(connection.close)
        connection.request("GET", f"/v1/owner/jobs/{job}/play?{query}",
                           headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        return response, response.read()

    def refusal(self, query, **more):
        response, body = self.get(query, **more)
        self.assertEqual(response.getheader("Content-Type"), "application/json")
        return response.status, json.loads(body)["error"]

    def raw(self, at):
        """A request sent over a plain socket, which the test closes when it likes."""
        asker = socket.create_connection(self.server.server_address[:2], timeout=10)
        self.addCleanup(asker.close)
        port = self.server.server_address[1]
        asker.sendall(f"GET /v1/owner/jobs/acme/play?at={at} HTTP/1.1\r\n"
                      f"Host: 127.0.0.1:{port}\r\n"
                      f"Authorization: Bearer {OWNER}\r\n\r\n".encode())
        return asker

    @needs_ffmpeg
    def test_the_owner_gets_the_recording_as_a_file_and_where_it_lies_in_time(self):
        self.picture(T0)
        self.sound(T0 - 1, far=(3, 1))
        response, body = self.get(f"at={T0 + 3}")
        self.assertEqual((response.status, response.getheader("Content-Type")),
                         (200, "video/mp4"))
        self.assertEqual(int(response.getheader("Content-Length")), len(body))
        self.assertEqual(response.getheader("X-JobOS-Start"), str(T0))
        self.assertEqual(response.getheader("X-JobOS-At"), "3.000")
        self.assertAlmostEqual(float(response.getheader("X-JobOS-End")), T0 + 4.0, delta=0.05)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(body[4:8], b"ftyp")
        answer = self.root / "answer.mp4"
        answer.write_bytes(body)
        self.assertNear(heard(answer), [(2.0, 3.0)])
        self.assertAlmostEqual(turns_white(answer), 2.0, delta=0.01)
        self.assertTrue(self.until(lambda: self.left() == []), "the file stays when it is sent")

    @needs_ffmpeg
    def test_a_page_key_plays_too_and_a_computer_is_named_as_for_a_picture(self):
        other, _ = self.store.pair(self.store.invite("acme"), "desktop", "windows")
        self.picture(T0, turns=1)
        self.picture(T0, turns=3, client=other)
        key = self.service.page.exchange(self.service.page.ticket())
        response, body = self.get(f"at={T0}&client={other.id}", token=key)
        self.assertEqual((response.status, response.getheader("Content-Type")),
                         (200, "video/mp4"))
        self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
        answer = self.root / "answer.mp4"
        answer.write_bytes(body)
        self.assertAlmostEqual(turns_white(answer), 3.0, delta=0.01)
        both = f"client={self.one.id}&client={other.id}"
        self.assertEqual(self.refusal(f"at={T0}&{both}", token=key), (409, "several_clients"))

    def test_what_cannot_be_played_is_refused_in_the_words_of_a_picture(self):
        self.place("v", T0).write_bytes(b"a picture segment")
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 3 * 86400)[0], 1)
        self.assertEqual(self.refusal(f"at={T0 + 1}"), (410, "not_kept"))
        self.assertEqual(self.refusal(f"at={T0 - 3600}"), (404, "no_picture"))
        self.assertEqual(self.refusal(""), (400, "bad_query"))
        self.assertEqual(self.refusal("at=soon"), (400, "bad_query"))
        self.assertEqual(self.refusal(f"at={T0}", job="nowhere"), (404, "no_job"))
        self.assertEqual(self.refusal(f"at={T0}", token="wrong"), (401, "unauthorized"))
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", f"/v1/owner/jobs/acme/play?at={T0}",
                           headers={"Authorization": f"Bearer {OWNER}"})
        response = connection.getresponse()
        self.assertEqual((response.status, json.loads(response.read())["error"]),
                         (404, "not_found"), "a recording is asked for with GET")
        self.assertEqual(self.left(), [])

    def making(self):
        """Stand in for the making of a file: it goes on until the asker has gone or the
        test says so, and notes which of the two it was."""
        begun, finish, outcome = threading.Event(), threading.Event(), []

        def made(store, archive, job, segment, ffmpeg, gone):
            begun.set()
            while not finish.is_set():
                if gone():
                    outcome.append("the asker has gone")
                    raise ConnectionAbortedError
                time.sleep(0.02)
            outcome.append("the asker was there to the end")

        patch = mock.patch.object(play, "_made", made)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(finish.set)
        return begun, finish, outcome

    def test_a_request_whose_asker_has_gone_ends_the_making(self):
        self.place("v", T0)
        begun, _, outcome = self.making()
        with mock.patch.object(self.server, "handle_error") as failed:
            asker = self.raw(T0)
            self.assertTrue(begun.wait(10))
            time.sleep(0.3)
            self.assertEqual(outcome, [], "an asker who waits is not taken for one who left")
            asker.close()
            self.assertTrue(self.until(lambda: outcome))
        self.assertEqual(outcome, ["the asker has gone"])
        failed.assert_not_called()

    def test_an_asker_who_sends_its_next_request_while_it_waits_has_not_gone(self):
        self.place("v", T0)
        begun, finish, outcome = self.making()
        asker = self.raw(T0)
        answers = asker.makefile("rb")
        self.addCleanup(answers.close)

        def answer():
            status, length = int(answers.readline().split()[1]), 0
            for line in iter(answers.readline, b"\r\n"):
                name, _, value = line.decode("ascii").partition(":")
                if name.lower() == "content-length":
                    length = int(value)
            return status, json.loads(answers.read(length))

        self.assertTrue(begun.wait(10))
        asker.sendall(b"GET /v1/health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        time.sleep(0.5)
        self.assertEqual(outcome, [], "what it sent was taken for its leaving")
        finish.set()
        self.assertEqual(answer()[0], 404, "nothing was made, which is said to the asker")
        self.assertEqual(outcome, ["the asker was there to the end"])
        self.assertEqual(answer(), (200, {"ok": True, "version": mock.ANY}))

    def test_an_asker_who_goes_while_the_file_is_sent_ends_the_sending_and_no_more(self):
        made = self.work / "made.mp4"
        made.write_bytes(bytes(32 * 1024 ** 2))       # more than the system takes at once
        with mock.patch.object(play, "recording",
                               lambda *arguments, **more: play.Recording(made, T0, 4.0, 0.0)), \
                mock.patch.object(self.server, "handle_error") as failed:
            asker = self.raw(T0)
            self.assertIn(b"200", asker.recv(1024))
            asker.close()
            self.assertTrue(self.until(lambda: self.left() == []),
                            "the file stays when nobody took it")
            self.assertEqual(self.refusal(f"at={T0 - 3600}", job="nowhere"), (404, "no_job"))
        failed.assert_not_called()

    def test_a_file_that_was_sent_is_none_of_those_that_stop_removes(self):
        self.place("v", T0)
        self.quick()
        response, body = self.get(f"at={T0 + 1}")
        self.assertEqual((response.status, body), (200, stated(4.0)))
        self.assertTrue(self.until(lambda: self.left() == [], LIMIT),
                        "the file stays when it is sent")
        self.assertTrue(self.until(lambda: not play._files),
                        "a file that was sent and removed is still one for `stop` to remove")

    def test_a_file_that_is_gone_when_it_is_to_be_sent_ends_the_connection_and_no_more(self):
        """`stop` removes a file that was made and not yet sent, and the request that
        was to send it finds none."""
        gone = self.work / "jobos-play-gone.mp4"
        with mock.patch.object(play, "recording",
                               lambda *arguments, **more: play.Recording(gone, T0, 4.0, 0.0)), \
                mock.patch.object(self.server, "handle_error") as failed:
            asker = self.raw(T0)
            asker.settimeout(LIMIT)
            self.assertEqual(asker.recv(1024), b"", "an answer was begun")
            self.assertEqual(self.refusal(f"at={T0 - 3600}", job="nowhere"), (404, "no_job"))
        failed.assert_not_called()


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
