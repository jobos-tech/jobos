"""The picture of an X display: the feeder that has each in hand, and the film, which is the one
that ffmpeg makes where it grabs and encodes by itself.

No display is read. The X server is `x_stand_in`, and in the place of the ffmpeg that would grab
stands a program that hands the words on to the real one, with a generated picture for the display.
"""

import contextlib
import io
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import leave_out, recorder
from jobos.client.recorder import linux, shared, supervisor
from tests import x_stand_in

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
linux_only = unittest.skipUnless(sys.platform == "linux", "the feeder of an X display is for Linux")
QUIET = ("-hide_banner", "-loglevel", "error", "-nostdin")


def until(true, seconds=60):
    """Wait for `true()`, for as long as a slow computer may take."""
    over = time.monotonic() + seconds
    while time.monotonic() < over:
        if true():
            return True
        time.sleep(0.02)
    return False


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cfg = dict(supervisor.defaults(), root=str(self.root / "ring"), display=":7",
                        xauthority=None, state_dir=str(self.root / "state"),
                        pause_path=str(self.root / "paused"), bound_path=None,
                        ffmpeg=FFMPEG or "ffmpeg", video_encoder="libx264")
        Path(self.cfg["root"]).mkdir()

    def writers(self):
        """The supervisor's writers of a recorder on X11, with the module for Linux."""
        log = open(self.root / "recorder.log", "a", encoding="utf-8")
        self.addCleanup(log.close)
        writers = supervisor.ring_writers(self.cfg, log)
        capture = linux.Capture(self.cfg, writers, None)
        capture.session = ("5", "x11")
        capture.env = {"DISPLAY": self.cfg["display"]}
        for writer in writers:
            writer.capture = capture
        return writers

    def screen(self, source, real=False):
        """A program in the place of ffmpeg that has the generated picture `source` for the display,
        or what the picture file `source` holds at each moment. With `real` the pictures come at
        their times and without an end, as from a display."""
        path = self.root / "ffmpeg"
        path.write_text(f"""#!{sys.executable}
import os, sys
words = sys.argv[1:]
if "x11grab" in words:
    rate = words[words.index("-framerate") + 1]
    words[words.index("x11grab") - 1:words.index("-i") + 2] = [
        "-threads", "1", "-analyzeduration", "1", "-fpsprobesize", "0", "-re", "-f", "image2",
        "-loop", "1", "-framerate", rate, "-i", {source!r}
        ] if {source.endswith(".ppm")} else [
        *{['-re'] if real else []!r}, "-f", "lavfi", "-i",
        {source!r} + ("" if "rate=" in {source!r} else ":rate=" + rate) + ",format=bgr0"]
os.execv({FFMPEG!r}, [{FFMPEG!r}, *words])
""", encoding="utf-8")
        path.chmod(0o700)
        self.cfg["ffmpeg"] = str(path)

    def probed(self, path):
        done = subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries",
             "packet=pts_time,flags:format=duration:stream=codec_name,width,height,pix_fmt,"
             "color_range,color_space,color_primaries,color_transfer,r_frame_rate,avg_frame_rate",
             "-of", "json", str(path)], capture_output=True, timeout=120)
        self.assertEqual(done.stderr, b"")
        said = json.loads(done.stdout)
        return said["streams"][0], said["packets"], float(said["format"]["duration"])

    def pictures(self, path, size):
        """Every picture of a film, in its own form."""
        done = subprocess.run([FFMPEG, *QUIET, "-i", str(path), "-fps_mode", "passthrough",
                               "-enc_time_base", "1:1000", "-f", "rawvideo", "-"],
                              capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(len(done.stdout) % size, 0)
        return [done.stdout[at:at + size] for at in range(0, len(done.stdout), size)]


class Words(Case):
    """What the two programs are told, on every system."""

    LASTS = ["-enc_time_base", "1:1000", "-g", "600",
             "-force_key_frames", "expr:gte(t,n_forced*5)"]

    def test_x264_shares_each_picture_among_four_threads_and_holds_none_back_for_them(self):
        video, audio = self.writers()
        self.assertEqual(video.capture.video_arguments(), ("libx264", [
            *shared.COLORS, "-f", "matroska", "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-qmin", "23",
            "-threads", "4", "-thread_type", "slice", *shared.COLORS, *self.LASTS]))
        self.assertEqual(video.feeder_command(), recorder.helper(
            "linux", "screen", self.root / "state" / "front", self.cfg["ffmpeg"], "libx264", 10,
            python=self.cfg["python"]))
        self.assertIsNone(audio.feeder_command())
        # Each file of the picture has a feeder of its own, and its name is the second in which it
        # began.
        self.assertEqual(video.capture.lasting, ("audio",))

    def test_a_person_who_sets_a_finer_film_gets_it_at_rest_as_well(self):
        for crf, finest in ((18, "13"), (22.5, "17"), (3, "0")):
            self.cfg["video_crf"] = crf
            _encoder, words = self.writers()[0].capture.video_arguments()
            self.assertEqual(words[words.index("-crf") + 1:words.index("-crf") + 4],
                             [str(crf), "-qmin", finest])

    def test_the_graphics_chip_gets_pictures_that_are_converted_and_say_how(self):
        self.cfg |= {"video_encoder": "vaapi", "vaapi_device": "/dev/dri/chip", "video_qp": 24}
        video, _audio = self.writers()
        self.assertEqual(video.capture.video_arguments(), ("vaapi", [
            "-vaapi_device", "/dev/dri/chip", "-f", "matroska", "-i", "-",
            "-vf", "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709,"
                   "hwupload",
            "-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", "24", "-bf", "0", *self.LASTS]))
        self.assertEqual(video.feeder_command()[-3:], [self.cfg["ffmpeg"], "vaapi", "10"])
        with mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
            words = linux.grab_command("ffmpeg", "vaapi", 1367, 769, "10")
        self.assertIn("scale=out_color_matrix=bt709:out_range=tv,format=nv12,", " ".join(words))

    def test_the_display_of_the_session_is_grabbed_as_the_supervisor_would_grab_it(self):
        with mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
            words = linux.grab_command("ffmpeg", "libx264", 1367, 769, "10")
        alone = supervisor.Writer("video", "v", self.cfg, io.StringIO()).video_command("v.mkv")
        for word in ("-f", "-framerate", "-draw_mouse", "-i"):
            self.assertEqual(words[words.index(word) + 1], alone[alone.index(word) + 1])
        self.assertEqual(words[words.index("-video_size") + 1], "1367x769")
        # ffmpeg has that word only since its release 5.1. The supervisor adds the one that the
        # ffmpeg here knows.
        for told in (words, self.writers()[0].capture.video_arguments()[1]):
            self.assertNotIn("-fps_mode", told)

    def test_one_thread_writes_the_pictures_of_the_display(self):
        """By itself ffmpeg takes a thread for each processor. On a computer with a single one it
        keeps nothing back, so the words are held here as well."""
        for encoder in linux.ENCODERS:
            with self.subTest(encoder):
                words = linux.grab_command("ffmpeg", encoder, 1367, 769, "10")
                self.assertEqual(words.count("-threads"), 1)
                at = words.index("-threads")
                self.assertEqual(words[at + 1], "1")
                # Behind the input: in front of it the words are for what reads the display.
                self.assertGreater(at, words.index("-i"))

    def test_an_encoder_that_fails_gives_way_in_both_programs(self):
        self.cfg["video_encoder"] = "auto"
        video, _audio = self.writers()
        with mock.patch.object(supervisor, "vaapi_usable", return_value=True) as usable:
            for _ in range(3):
                self.assertIn("h264_vaapi", video.video_command("v.mkv"))
                self.assertIn("vaapi", video.feeder_command())
                video.started_at = supervisor.now()
                video._note_exit()
            self.assertIn("libx264", video.video_command("v.mkv"))
        self.assertIn("libx264", video.feeder_command())
        self.assertEqual((usable.call_count, video.encoder), (1, "libx264"))

    def test_an_encoder_whose_feeder_ended_has_not_failed(self):
        """The feeder ends when the display changes its size, which can happen three times in a
        row, as while a person sets up a second screen."""
        self.cfg["video_encoder"] = "vaapi"
        video, _audio = self.writers()
        for code, encoder in ((0, "vaapi"), (1, "libx264")):
            for _ in range(3):
                video.video_command("v.mkv")
                video.started_at = supervisor.now()
                video.proc, video.feeder = mock.Mock(), mock.Mock()
                video.proc.poll.return_value, video.feeder.poll.return_value = code, 0
                video._note_exit()
            self.assertEqual(video.encoder, encoder)

    def test_a_feeder_without_a_picture_is_said_in_the_status_and_starts_no_share(self):
        video, _audio = self.writers()
        capture = video.capture
        capture.feeder_exit(0, "video")
        self.assertEqual(capture.error, "")
        capture.feeder_exit(linux.NO_PICTURE, "video")
        self.assertEqual(capture.report([])["error"], "no picture from the X display")
        self.assertEqual((capture.holder, video.next_start_at), (None, 0.0))

    @linux_only
    def test_the_feeders_clock_goes_on_while_the_computer_sleeps(self):
        with mock.patch.object(linux.time, "clock_gettime", return_value=5.0) as asked:
            self.assertEqual(linux.awake(), 5.0)
        asked.assert_called_once_with(time.CLOCK_BOOTTIME)


class Films(Case):
    """What the writer's ffmpeg makes of the pictures of a feeder."""

    SIZE = 160 * 90 * 3 // 2

    def encoded(self, pictures, times, shape=(160, 90)):
        """The film of pictures that are written at `times`."""
        self.now = 1000.0
        _encoder, words = self.writers()[0].capture.video_arguments()
        path = self.root / "fed.mkv"
        run = subprocess.Popen([FFMPEG, *QUIET, "-y", *words, *supervisor.FLUSHED, str(path)],
                               stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        out = shared.Dated(run.stdin, *shape, b"I420", 10, clock=lambda: self.now)
        for picture, moment in zip(pictures, times, strict=True):
            self.now = 1000.0 + moment
            out.write(picture)
        out.flush()
        self.assertEqual(run.communicate(timeout=120)[1], b"")
        self.assertEqual(run.returncode, 0)
        return path


@linux_only
@needs_ffmpeg
class TheFilm(Films):
    """The film of the feeder beside the one of a single ffmpeg, picture by picture."""

    WIDE, HIGH, COUNT = 161, 91, 57
    MOVES = f"testsrc2=size={WIDE}x{HIGH}:duration=5.7"

    def alone(self):
        """The command by which the supervisor has one ffmpeg grab and encode. The generated
        pictures come faster than those of a display, so the times are their own and not the
        clock's."""
        words = supervisor.Writer("video", "v", self.cfg, io.StringIO()).video_command(
            str(self.root / "alone.mkv"))
        at = words.index("-use_wallclock_as_timestamps")
        return words[:at] + words[at + 2:]

    def grabbed(self):
        """What the program that grabs hands over, picture by picture."""
        with mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
            command = linux.grab_command(self.cfg["ffmpeg"], "libx264", self.WIDE, self.HIGH, "10")
        done = subprocess.run(command, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return [done.stdout[at:at + self.SIZE] for at in range(0, len(done.stdout), self.SIZE)]

    def test_the_encoder_gets_the_very_pictures_of_the_single_program(self):
        self.screen(self.MOVES)
        alone = self.alone()
        given = [*alone[:alone.index("-c:v")], "-pix_fmt", alone[alone.index("-pix_fmt") + 1],
                 "-vf", alone[alone.index("-vf") + 1], "-f", "rawvideo", "-"]
        done = subprocess.run(given, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        grabbed = self.grabbed()
        self.assertEqual(len(grabbed), self.COUNT)
        self.assertEqual(len(set(grabbed)), self.COUNT)
        self.assertEqual(b"".join(grabbed), done.stdout)

    def test_the_film_has_the_size_the_rate_the_length_and_the_pictures_of_the_single_one(self):
        self.screen(self.MOVES)
        subprocess.run(self.alone(), check=True, timeout=120)
        before = self.root / "alone.mkv"
        after = self.encoded(self.grabbed(), [number / 10 for number in range(self.COUNT)])
        [(stream, packets, lasts), (its, theirs_, theirs_last)] = map(self.probed, (after, before))
        self.assertEqual(stream, its)
        self.assertEqual((stream["width"], stream["height"], stream["r_frame_rate"]),
                         (160, 90, "10/1"))
        self.assertEqual(sorted(float(one["pts_time"]) for one in packets),
                         sorted(float(one["pts_time"]) for one in theirs_))
        self.assertEqual(lasts, theirs_last)
        for one, other in zip(self.pictures(after, self.SIZE), self.pictures(before, self.SIZE),
                              strict=True):
            apart = sum(abs(a - b) for a, b in zip(one[::7], other[::7])) / len(one[::7])
            self.assertLess(apart, 6)

    def test_a_still_screen_takes_the_room_and_has_the_sharpness_of_the_single_film(self):
        """The single program encodes ten equal pictures a second, and the feeder hands over one.
        x264 makes a picture finer the longer it stands."""
        self.WIDE, self.HIGH, self.SIZE = 640, 360, 640 * 360 * 3 // 2
        self.screen(f"testsrc2=size={self.WIDE}x{self.HIGH}:rate=10,"
                    "loop=loop=199:size=1:start=0,trim=end_frame=200")
        subprocess.run(self.alone(), check=True, timeout=120)
        before, picture = self.root / "alone.mkv", self.grabbed()[0]
        after = self.encoded([picture] * 20, range(20), (self.WIDE, self.HIGH))
        self.assertLess(after.stat().st_size, 1.15 * before.stat().st_size)
        off, was_off = (sum(abs(a - b) for a, b in zip(self.pictures(film, self.SIZE)[-1], picture))
                        for film in (after, before))
        self.assertLess(off, 1.25 * was_off)

    def test_a_picture_is_handed_over_before_there_is_another_one(self):
        """The film gives a picture the time at which it comes. This display has one, and the next
        after a thousand seconds."""
        self.screen(f"testsrc2=size={self.WIDE}x{self.HIGH}:rate=1/1000,realtime=limit=2000")
        for encoder in linux.ENCODERS:
            with self.subTest(encoder), mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
                grabber = shared.Steady(linux.grab_command(
                    self.cfg["ffmpeg"], encoder, self.WIDE, self.HIGH, "10"), self.SIZE)
                self.addCleanup(grabber.close)
                self.assertTrue(until(lambda: grabber.count == 1, 30),
                                "a picture is kept back until there is another one")

    def test_a_display_whose_pictures_come_unevenly_hands_each_over_once(self):
        """As one does on a busy computer. ffmpeg would keep to the rate and write some twice."""
        uneven = self.MOVES + ":rate=10,setpts=N/(10*TB)+gte(N\\,20)*0.55/TB+mod(N\\,3)*0.04/TB"
        self.screen(uneven)
        grabbed = self.grabbed()
        self.assertEqual((len(grabbed), len(set(grabbed))), (self.COUNT, self.COUNT))


@needs_ffmpeg
class InTheFile(Films):
    def test_a_picture_keeps_its_time_also_in_the_middle_of_a_tenth(self):
        times = [0.0, 0.149, 0.251, 0.349, 0.451, 0.549, 1.549, 2.551]
        grays = [bytes([20 + 10 * number]) * self.SIZE for number in range(len(times))]
        _stream, packets, _lasts = self.probed(self.encoded(grays, times))
        self.assertEqual(sorted(float(one["pts_time"]) for one in packets), times)

    def test_a_key_frame_comes_every_five_seconds_however_few_pictures_there_are(self):
        # A screen at rest: one picture a second, and none in the middle.
        times = [*range(12), *(12 + number / 10 for number in range(30))]
        path = self.encoded([bytes([90]) * self.SIZE] * len(times), times)
        _stream, packets, _lasts = self.probed(path)
        keys = [float(one["pts_time"]) for one in packets if "K" in one["flags"]]
        self.assertEqual(keys, [0.0, 5.0, 10.0])

    def test_a_file_of_a_screen_at_rest_grows_with_the_thirteenth_picture(self):
        """Whatever number of processors the computer has. The supervisor takes a file that does not
        grow for one that nobody writes."""
        _encoder, words = self.writers()[0].capture.video_arguments()
        path = self.root / "rest.mkv"
        run = subprocess.Popen([FFMPEG, *QUIET, "-y", *words, *supervisor.FLUSHED, str(path)],
                               stdin=subprocess.PIPE)
        # It ends with its input. On Windows `ffmpeg` can be a program that starts the real one, and
        # that would go on with the file open if the first were killed.
        self.addCleanup(run.wait, 60)
        self.addCleanup(run.stdin.close)
        moment = iter(range(100))
        out = shared.Dated(run.stdin, 160, 90, b"I420", 10, clock=lambda: next(moment))
        picture = os.urandom(self.SIZE)
        for _ in range(13):
            out.write(picture)
        out.flush()
        self.assertTrue(until(lambda: path.exists() and path.stat().st_size > 2000))


@linux_only
@needs_ffmpeg
@x_stand_in.needs_xcb
class Recorder(Case):
    """The writer of the picture with its feeder, all of them real programs."""

    def setUp(self):
        super().setUp()
        self.server = x_stand_in.Server(161, 91)
        self.addCleanup(self.server.close)
        self.cfg["display"] = self.server.name
        self.list()

    def list(self, *apps):
        files.write_json(Path(self.cfg["state_dir"], "front", "list.json"),
                         {"apps": apps, "titles": []})

    def start(self, source="testsrc2=size=161x91"):
        self.screen(source, real=True)
        self.video, _audio = self.writers()
        self.addCleanup(self.video.stop)
        self.video.start()

    def log(self):
        return (self.root / "recorder.log").read_text(encoding="utf-8")

    def files(self):
        return sorted(Path(self.cfg["root"]).glob("v-*.mkv"))


class Recording(Recorder):
    def test_a_display_is_recorded_and_the_file_closed(self):
        began = time.time()
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 5000))
        self.assertTrue(self.video.alive())
        self.video.stop()
        [path] = self.files()
        stream, packets, lasts = self.probed(path)
        self.assertEqual((stream["width"], stream["height"]), (160, 90))
        self.assertLessEqual(lasts, time.time() - began)
        self.assertGreater(len(packets), 10)
        self.assertEqual((self.video.encoder, self.log()), ("libx264", ""))

    def test_a_still_screen_gives_one_picture_a_second(self):
        self.start("color=gray:size=161x91")
        began = time.monotonic()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        time.sleep(3.5)
        self.video.stop()
        took = time.monotonic() - began
        _stream, packets, _lasts = self.probed(self.files()[0])
        self.assertLessEqual(len(packets), took + 1)
        self.assertGreaterEqual(len(packets), 3)

    def test_a_display_that_changes_its_size_ends_the_feeder_for_a_new_file(self):
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        self.server.size = (321, 181)
        self.assertTrue(until(lambda: self.video.feeder.poll() is not None))
        self.assertEqual(self.video.feeder.poll(), 0)
        self.assertFalse(self.video.alive())

    def test_a_server_that_goes_away_ends_the_feeder_and_is_no_fault_of_the_picture(self):
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        self.server.close()
        self.assertTrue(until(lambda: self.video.feeder.poll() is not None))
        self.assertEqual(self.video.feeder.poll(), 0)

    def test_what_comes_after_a_sleep_of_the_computer_goes_into_a_new_file(self):
        self.screen("testsrc2=size=161x91", real=True)
        slept = iter([5.0, 5.0, 5.1, 5.2, 5.3])
        out = io.TextIOWrapper(io.BytesIO())
        ends = threading.Timer(60, self.server.close)       # a feeder that does not notice it
        ends.start()
        with mock.patch.dict(os.environ, {"DISPLAY": self.server.name}), \
                mock.patch.object(linux, "awake", side_effect=lambda: next(slept, 3600.0)), \
                mock.patch.object(sys, "stdout", out):
            self.assertEqual(linux.screen(Path(self.cfg["state_dir"], "front"),
                                          self.cfg["ffmpeg"], "libx264", "10"), 0)
        self.assertTrue(ends.is_alive(), "it ended with the X server alone")
        ends.cancel()
        ends.join()

    def test_without_a_server_the_feeder_says_so(self):
        with x_stand_in.nobody() as name:
            self.cfg["display"] = name
            self.start()
            self.assertTrue(until(lambda: self.video.feeder.poll() is not None))
        self.assertEqual(self.video.feeder.poll(), linux.NO_PICTURE)
        self.assertEqual(self.log(), f"X11 feeder: the X display {name} does not answer\n")

    def grabbers(self):
        """The numbers of the programs that the feeder has started."""
        found = []
        for thread in Path(f"/proc/{self.video.feeder.pid}/task").iterdir():
            # One that has ended since it was listed has started nothing that is still here.
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):
                found += map(int, (thread / "children").read_text().split())
        return found

    def test_the_program_that_grabs_ends_with_a_feeder_that_is_killed(self):
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        [grabber] = self.grabbers()
        self.video.feeder.kill()

        def gone():
            try:
                return Path(f"/proc/{grabber}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                return True
        self.assertTrue(until(gone))
        self.assertFalse(self.video.alive())

    def test_a_program_that_ends_is_started_again(self):
        self.start("color=gray:size=161x91")
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        [first] = self.grabbers()
        os.kill(first, signal.SIGKILL)
        self.assertTrue(until(lambda: self.grabbers() not in ([], [first])))
        self.assertTrue(self.video.alive())
        self.assertIn("the screen is out of reach: ", self.log())


class LeftOut(Recorder):
    WIDE, HIGH = 160, 90
    VAULT = 40, 30, 80, 40
    """Where the password manager stands, a window of one color."""
    FADES = 0.4
    """For how many seconds the display still shows a window that the server has taken away."""

    def paint(self):
        """Draw the display anew twenty times a second: a bar that moves, and the window while
        `painted` is set."""
        left, top, wide, high = self.VAULT
        for number in itertools.count():
            if self.over.wait(0.05):
                return
            row = bytearray(b"\x40\x60\x80" * self.WIDE)
            bar = 3 * (number % self.WIDE)
            row[bar:bar + 3] = b"\xff\xff\xff"
            rows = [row] * self.HIGH
            if self.painted.is_set():
                with_it = row[:3 * left] + b"\xff\0\0" * wide + row[3 * (left + wide):]
                rows[top:top + high] = [with_it] * high
            new = self.display.with_suffix(".new")
            new.write_bytes(b"P6 %d %d 255\n" % (self.WIDE, self.HIGH) + b"".join(rows))
            os.replace(new, self.display)

    def setUp(self):
        super().setUp()
        self.display = self.root / "display.ppm"
        self.server.size = self.WIDE, self.HIGH
        self.painted, self.over = threading.Event(), threading.Event()
        painter = threading.Thread(target=self.paint)
        painter.start()
        self.addCleanup(painter.join)
        self.addCleanup(self.over.set)
        self.assertTrue(until(self.display.exists))
        self.editor = self.server.add("editor", "Editor", box=(0, 0, self.WIDE, self.HIGH))
        self.vault = self.server.add("vault", "Vault", box=self.VAULT, drawn=False)
        self.server.manage(self.editor, self.vault)

    def grows(self, by=1):
        """Wait until the file has got that many further clusters."""
        size = self.video.output_bytes() + by
        self.assertTrue(until(lambda: self.video.output_bytes() > size))

    def kinds(self, path):
        """What each picture of a file shows: the display, the display with the window, or nothing,
        which is one gray."""
        size, found = self.WIDE * self.HIGH, []
        for one in self.pictures(path, size * 3 // 2):
            left, top, wide, high = (side // 2 for side in self.VAULT)
            reds = one[size + size // 4:]           # one byte for four pixels
            place = [reds[(top + row) * self.WIDE // 2 + left + column]
                     for row in range(high) for column in range(wide)]
            found.append("window" if max(place) > 170 else
                         "plain" if max(one[:size]) - min(one[:size]) < 8 else "display")
        return found

    def record(self, *listed):
        """What the pictures of a file show, one after the other, for a display on which the window
        opens and closes twice."""
        self.list(*listed)
        self.start(str(self.display))
        self.grows()
        for _ in range(2):
            self.server.windows[self.vault].drawn = True
            self.painted.set()
            time.sleep(1.2)
            seen = leave_out.seen_now(Path(self.cfg["state_dir"]), time.time())
            self.assertEqual(seen["left_out"], ["Vault"] if listed else [])
            self.server.windows[self.vault].drawn = False
            time.sleep(self.FADES)
            self.painted.clear()
            time.sleep(2)
        self.video.stop()
        [path] = self.files()
        return [kind for kind, _ in itertools.groupby(self.kinds(path))]

    def test_a_password_manager_is_in_no_picture_of_the_file(self):
        self.assertEqual(self.record("vault"), ["display", "plain", "display", "plain", "display"])
        self.assertEqual(self.log(), "")

    def test_a_window_that_nobody_has_put_on_the_list_is_recorded(self):
        """So the other test sees what it looks for."""
        self.assertEqual(self.record(), ["display", "window", "display", "window", "display"])


if __name__ == "__main__":
    unittest.main()
