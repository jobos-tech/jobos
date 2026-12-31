"""The picture of an X display: the feeder that has each in hand, and the film, which is the one
that ffmpeg makes where it grabs and encodes by itself.

No display is read. The X server is `x_stand_in`. ffmpeg reads the pictures from it where a test is
about their form (`Pixels`). Elsewhere a program stands in the place of the ffmpeg that would grab,
and hands the words on to the real one, with a generated picture for the display.
"""

import contextlib
import io
import itertools
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import leave_out, recorder
from jobos.client.recorder import front, linux, shared, supervisor
from tests import color_patches, x_stand_in

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
linux_only = unittest.skipUnless(sys.platform == "linux", "the feeder of an X display is for Linux")
QUIET = ("-hide_banner", "-loglevel", "error", "-nostdin")


def reads_displays(test):
    """Skip `test` where the ffmpeg here was built without what reads an X display."""
    told = subprocess.run([FFMPEG, "-hide_banner", "-devices"], capture_output=True, timeout=60)
    if b" x11grab " not in told.stdout:
        test.skipTest("needs an ffmpeg that reads X displays")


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
        and takes the part of it for which it is asked. With `real` the pictures come at their times
        and without an end, as from a display."""
        path = self.root / "ffmpeg"
        path.write_text(f"""#!{sys.executable}
import os, sys
words = sys.argv[1:]
if "x11grab" in words:
    rate = words[words.index("-framerate") + 1]
    part = words[words.index("-video_size") + 1].split("x") if "-video_size" in words else ()
    cut = "," + ":".join(["crop=" + part[0], part[1], "0", "0"]) if part else ""
    words[words.index("x11grab") - 1:words.index("-i") + 2] = [
        *{['-re'] if real else []!r}, "-f", "lavfi", "-i",
        {source!r} + ("" if "rate=" in {source!r} else ":rate=" + rate) + ",format=bgr0" + cut]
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
            *shared.SCREEN_COLORS, "-f", "matroska", "-i", "-",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-qmin", "23",
            "-threads", "4", "-thread_type", "slice", *shared.COLORS, *self.LASTS]))
        self.assertEqual(video.feeder_command(), recorder.helper(
            "linux", "screen", self.root / "state" / "front", self.cfg["ffmpeg"], "bgr0", 10,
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

    def test_the_graphics_chip_converts_the_pictures_as_for_a_single_program(self):
        self.cfg |= {"video_encoder": "vaapi", "vaapi_device": "/dev/dri/chip", "video_qp": 24}
        video, _audio = self.writers()
        with mock.patch.object(supervisor, "vaapi_usable", return_value=True):
            alone = video.__class__("video", "v", self.cfg, io.StringIO()).video_command("v.mkv")
        cut, filters = alone[alone.index("-vf") + 1].split(",", 1)
        self.assertEqual((cut, filters[:21]), ("crop=trunc(iw/2)*2:trunc(ih/2)*2",
                                               "hwupload,scale_vaapi="))
        self.assertEqual(video.capture.video_arguments(), ("vaapi", [
            "-vaapi_device", "/dev/dri/chip", "-f", "matroska", "-i", "-", "-vf", filters,
            "-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", "24", "-bf", "0", *self.LASTS]))
        self.assertEqual(video.feeder_command()[-3:], [self.cfg["ffmpeg"], "bgr0", "10"])

    def test_the_display_of_the_session_is_grabbed_as_the_supervisor_would_grab_it(self):
        with mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
            words = linux.grab_command("ffmpeg", "bgr0", 1367, 769, "10")
        alone = supervisor.Writer("video", "v", self.cfg, io.StringIO()).video_command("v.mkv")
        for word in ("-f", "-framerate", "-draw_mouse", "-i"):
            self.assertEqual(words[words.index(word) + 1], alone[alone.index(word) + 1])
        # The film has even sides alone, so the program is asked for no others.
        self.assertEqual(words[words.index("-video_size") + 1], "1366x768")
        # ffmpeg has that word only since its release 5.1. The supervisor adds the one that the
        # ffmpeg here knows.
        for told in (words, self.writers()[0].capture.video_arguments()[1]):
            self.assertNotIn("-fps_mode", told)

    def test_one_thread_writes_the_pictures_that_are_converted(self):
        """By itself ffmpeg takes a thread for each processor. On a computer with a single one it
        keeps nothing back, so the words are held here as well."""
        for form in linux.FORMS:
            with self.subTest(form):
                words = linux.grab_command("ffmpeg", form, 1367, 769, "10")
                self.assertEqual(words.count("-threads"), 1)
                at = words.index("-threads")
                self.assertEqual(words[at + 1], "1")
                # Behind the input: in front of it the words are for what reads the display.
                self.assertGreater(at, words.index("-i"))

    def test_pictures_that_are_passed_on_go_through_no_filter_and_no_encoder(self):
        words = linux.grab_command("ffmpeg", "bgr0", 1366, 768, "10", copies=True)
        self.assertEqual(words[words.index("-i") + 2:], ["-c:v", "copy", "-f", "rawvideo", "-"])
        other = linux.grab_command("ffmpeg", "bgr0", 1366, 768, "10")
        self.assertEqual(words[:words.index("-i") + 2], other[:other.index("-i") + 2])

    def test_an_encoder_that_fails_gives_way_to_x264(self):
        self.cfg["video_encoder"] = "auto"
        video, _audio = self.writers()
        with mock.patch.object(supervisor, "vaapi_usable", return_value=True) as usable:
            for _ in range(3):
                self.assertIn("h264_vaapi", video.video_command("v.mkv"))
                fed = video.feeder_command()
                video.started_at = supervisor.now()
                video._note_exit()
            self.assertIn("libx264", video.video_command("v.mkv"))
        self.assertEqual(video.feeder_command(), fed, "either takes the same pictures")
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

    def test_a_system_without_that_clock_has_the_ordinary_one(self):
        with mock.patch.object(linux, "time", types.SimpleNamespace(monotonic=lambda: 7.0)):
            self.assertEqual(linux.awake(), 7.0)


class Films(Case):
    """What the writer's ffmpeg makes of the pictures of a feeder."""

    SHOWN, SIZE = 160 * 90 * 4, 160 * 90 * 3 // 2
    """The bytes of a picture of the display, and of one of the film."""

    def encoded(self, pictures, times, shape=(160, 90)):
        """The film of pictures that are written at `times`."""
        self.now = 1000.0
        _encoder, words = self.writers()[0].capture.video_arguments()
        path = self.root / "fed.mkv"
        run = subprocess.Popen([FFMPEG, *QUIET, "-y", *words, *supervisor.FLUSHED, str(path)],
                               stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        out = shared.Dated(run.stdin, *shape, b"BGR\0", 10, clock=lambda: self.now)
        for picture, moment in zip(pictures, times, strict=True):
            self.now = 1000.0 + moment
            out.write(picture)
        out.flush()
        self.assertEqual(run.communicate(timeout=120)[1], b"")
        self.assertEqual(run.returncode, 0)
        return path

    def coded(self, pictures, shape=(160, 90)):
        """What the writer's ffmpeg makes of them for its encoder."""
        _encoder, words = self.writers()[0].capture.video_arguments()
        given, moment = io.BytesIO(), itertools.count()
        out = shared.Dated(given, *shape, b"BGR\0", 10, clock=lambda: next(moment) / 10)
        for picture in pictures:
            out.write(picture)
        done = subprocess.run([FFMPEG, *QUIET, *words[:words.index("-c:v")], "-f", "rawvideo", "-"],
                              input=given.getvalue(), capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return done.stdout


@linux_only
@needs_ffmpeg
class TheFilm(Films):
    """The film of the feeder beside the one of a single ffmpeg, picture by picture. The display has
    even sides. Of an odd one x264's single program makes the whole picture smaller by one pixel,
    and the feeder leaves out the last column and the last row (`Pixels`)."""

    WIDE, HIGH, COUNT = 160, 90, 57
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
            command = linux.grab_command(self.cfg["ffmpeg"], "bgr0", self.WIDE, self.HIGH, "10")
        done = subprocess.run(command, capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return [done.stdout[at:at + self.SHOWN] for at in range(0, len(done.stdout), self.SHOWN)]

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
        self.assertEqual(self.coded(grabbed), done.stdout)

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
        self.WIDE, self.HIGH = shape = 640, 360
        self.SHOWN, self.SIZE = 640 * 360 * 4, 640 * 360 * 3 // 2
        self.screen(f"testsrc2=size={self.WIDE}x{self.HIGH}:rate=10,"
                    "loop=loop=199:size=1:start=0,trim=end_frame=200")
        subprocess.run(self.alone(), check=True, timeout=120)
        before, picture = self.root / "alone.mkv", self.grabbed()[0]
        after, wanted = self.encoded([picture] * 20, range(20), shape), self.coded([picture], shape)
        self.assertLess(after.stat().st_size, 1.15 * before.stat().st_size)
        off, was_off = (sum(abs(a - b) for a, b in zip(self.pictures(film, self.SIZE)[-1], wanted))
                        for film in (after, before))
        self.assertLess(off, 1.25 * was_off)

    def test_a_picture_is_handed_over_before_there_is_another_one(self):
        """The film gives a picture the time at which it comes. This display has one, and the next
        after a thousand seconds."""
        self.screen(f"testsrc2=size={self.WIDE}x{self.HIGH}:rate=1/1000,realtime=limit=2000")
        for form, (_letters, each, _filters) in linux.FORMS.items():
            with self.subTest(form), mock.patch.dict(os.environ, {"DISPLAY": ":7"}):
                grabber = shared.Steady(linux.grab_command(
                    self.cfg["ffmpeg"], form, self.WIDE, self.HIGH, "10"), int(160 * 90 * each))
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
        grays = [bytes([20 + 10 * number]) * self.SHOWN for number in range(len(times))]
        _stream, packets, _lasts = self.probed(self.encoded(grays, times))
        self.assertEqual(sorted(float(one["pts_time"]) for one in packets), times)

    def test_a_key_frame_comes_every_five_seconds_however_few_pictures_there_are(self):
        # A screen at rest: one picture a second, and none in the middle.
        times = [*range(12), *(12 + number / 10 for number in range(30))]
        path = self.encoded([bytes([90]) * self.SHOWN] * len(times), times)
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
        out = shared.Dated(run.stdin, 160, 90, b"BGR\0", 10, clock=lambda: next(moment))
        picture = os.urandom(self.SHOWN)
        for _ in range(13):
            out.write(picture)
        out.flush()
        self.assertTrue(until(lambda: path.exists() and path.stat().st_size > 2000))


@linux_only
@needs_ffmpeg
@x_stand_in.needs_xcb
class Pixels(Case):
    """The form of the pictures. ffmpeg reads them from the X server, whatever pixels that has."""

    BLUE_FIRST = {}, lambda red, green, blue: bytes((blue, green, red, 90))
    AS_THEY_ARE = BLUE_FIRST, ({"depth": 32}, BLUE_FIRST[1])
    CONVERTED = (
        ({"depth": 16, "bits": 16},
         lambda red, green, blue: struct.pack("<H", red >> 3 << 11 | green >> 2 << 5 | blue >> 3)),
        ({"bits": 24}, lambda red, green, blue: bytes((blue, green, red))),
        ({"highest_first": True}, lambda red, green, blue: bytes((90, red, green, blue))))
    """The kinds of a display (`x_stand_in.Shows`), and the bytes that each has for a color."""

    def setUp(self):
        super().setUp()
        reads_displays(self)
        self.server = x_stand_in.Server(161, 91)
        self.addCleanup(self.server.close)
        # No two pixels beside each other have the same color, and 16 bits have room for each.
        self.colors = [[(8 * (column % 32), 4 * (row % 64), 8 * ((column + row) % 32))
                        for column in range(161)] for row in range(91)]

    def show(self, how, pixel):
        self.server.shows = x_stand_in.Shows(
            [b"".join(pixel(*color) for color in row) for row in self.colors], **how)

    def handed(self, form="bgr0"):
        """What the feeder is told of its pictures, and one that its program hands over."""
        with mock.patch.dict(os.environ, {"DISPLAY": self.server.name}), \
                mock.patch.object(shared, "feed_screen", return_value=0) as feeds, \
                mock.patch.object(shared, "tell"), \
                mock.patch.object(linux.sys, "stdout", mock.Mock()):
            self.assertEqual(linux.screen(str(self.root), FFMPEG, form, "10"), 0)
            command, size, out = feeds.call_args.args
            with contextlib.closing(shared.Steady(command, size)) as grabber:
                picture, count = grabber.newest(0, 60)
        self.assertEqual(count, 1, grabber.why() if grabber.ended else "no picture")
        return command, out.head, feeds.call_args.kwargs["plain"], picture

    def test_the_picture_is_the_display_cut_to_even_sides(self):
        """The last column and the last row of an odd one are missing, and nothing has moved."""
        wanted = [color for row in self.colors[:90] for color in row[:160]]
        for how, pixel in (*self.AS_THEY_ARE, *self.CONVERTED):
            with self.subTest(**how):
                self.show(how, pixel)
                _command, head, plain, picture = self.handed()
                self.assertIn(b"BGR\0", head)
                self.assertEqual(plain, front.plain(160, 90, bgr0=True))
                self.assertEqual((len(picture), len(plain)), (160 * 90 * 4, 160 * 90 * 4))
                off = max(abs(found - color) for channel in range(3) for found, color in zip(
                    picture[2 - channel::4], (one[channel] for one in wanted)))
                # Five bits of a color are made into eight.
                self.assertLessEqual(off, 7 if how.get("bits") == 16 else 0)

    def test_only_what_has_the_form_already_is_passed_on_as_it_is(self):
        for kinds, copies in ((self.AS_THEY_ARE, True), (self.CONVERTED, False)):
            for how, pixel in kinds:
                with self.subTest(**how):
                    self.show(how, pixel)
                    command, _head, _plain, picture = self.handed()
                    self.assertEqual("copy" in command, copies)
                    if copies:
                        self.assertEqual(set(picture[3::4]), {90}, "the byte that nobody uses")

    def test_a_recorder_from_before_an_update_gets_the_pictures_that_it_asks_for(self):
        """It goes on with its own code until it is started again, starts the feeder of the new one,
        and asks by the name of its encoder. Its ffmpeg takes pictures of which the colors are coded
        already."""
        wanted = [color_patches.coded(color)[0] for row in self.colors[:90] for color in row[:160]]
        for form, letters in (("libx264", b"I420"), ("vaapi", b"NV12")):
            for how, pixel in (self.BLUE_FIRST, self.CONVERTED[0]):
                with self.subTest(form, **how):
                    self.show(how, pixel)
                    command, head, plain, picture = self.handed(form)
                    self.assertNotIn("copy", command)
                    self.assertIn(letters, head)
                    self.assertEqual((plain, len(picture)), (front.plain(160, 90), len(plain)))
                    self.assertLess(max(abs(found - light) for found, light in zip(
                        picture, wanted)), 9 if how else 2)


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

    def test_a_display_that_ffmpeg_reads_has_its_colors_on_the_film(self):
        reads_displays(self)
        self.server.size = wide, high = 160, 90
        picture = color_patches.tiled([bytes((blue, green, red, 0)) for red, green, blue
                                       in color_patches.PATCHES], wide, high)
        self.server.shows = x_stand_in.Shows(
            [picture[at:at + 4 * wide] for at in range(0, len(picture), 4 * wide)])
        self.video, _audio = self.writers()
        self.addCleanup(self.video.stop)
        self.video.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        time.sleep(1.5)
        self.video.stop()
        self.assertEqual(self.log(), "")
        [path] = self.files()
        self.assertEqual(color_patches.marks(path), color_patches.MARKS)
        film = self.pictures(path, wide * high * 3 // 2)[0]
        for patch, (across, down) in zip(color_patches.PATCHES, color_patches.middles(wide, high)):
            blue = wide * high + down // 2 * (wide // 2) + across // 2
            found = film[down * wide + across], film[blue], film[blue + wide * high // 4]
            with self.subTest(patch):
                for value, wanted in zip(found, color_patches.coded(patch)):
                    self.assertAlmostEqual(value, wanted, delta=3)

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

    def test_a_lock_ends_the_feeder_with_a_word_of_its_own_and_the_film_with_it(self):
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 5000))
        self.server.add("light-locker", "Light-locker", box=(0, 0, 161, 91), popup=True)
        self.assertTrue(until(lambda: self.video.proc.poll() is not None))
        self.assertEqual((self.video.feeder.wait(20), self.video.proc.poll()), (shared.LOCKED, 0))
        self.assertGreater(len(self.probed(self.files()[0])[1]), 1)
        self.assertEqual(self.log(), "")

    def test_a_program_waits_for_the_end_of_the_lock(self):
        window = self.server.add("light-locker", "Light-locker", popup=True)
        ends = threading.Timer(60, self.server.close)       # a program that does not notice it
        ends.start()
        self.addCleanup(ends.cancel)
        waits, greeter = [], 5

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                self.server.end(window)

        def local_session():
            """The greeter of a display manager is in front for a moment after that."""
            self.assertGreaterEqual(len(waits), 3, "logind is asked while the window is there")
            return "5", "x11", len(waits) < greeter
        with mock.patch.dict(os.environ, {"DISPLAY": self.server.name}), \
                mock.patch.object(linux, "local_session", local_session), \
                mock.patch.object(linux.time, "sleep", sleep):
            self.assertEqual(linux.locked(), 0)
            self.assertEqual(waits, [linux.LOCKED_SECONDS] * 5)
            self.assertTrue(self.server.left())
            greeter = 100       # it stays in front, and the recorder's passes see to the rest
            self.assertEqual(linux.locked(), 0)
            self.assertAlmostEqual(sum(waits[5:]), 5.0)
            self.server.close()
            self.assertEqual(linux.locked(), linux.NO_PICTURE)

    def test_a_server_that_goes_away_ends_the_feeder_and_is_no_fault_of_the_picture(self):
        self.start()
        self.assertTrue(until(lambda: self.video.output_bytes() > 0))
        self.server.close()
        self.assertTrue(until(lambda: self.video.feeder.poll() is not None))
        self.assertEqual(self.video.feeder.poll(), 0)

    def test_what_comes_after_a_sleep_of_the_computer_goes_into_a_new_file(self):
        """The computer sleeps for an hour behind the first picture. The loop that writes it reads
        the clock before that and after it, whatever other threads read meanwhile. Then the clock
        goes on, by which a feeder that has not noticed the sleep finds its X server gone."""
        self.screen("testsrc2=size=161x91", real=True)
        awake, slept = linux.awake, [0.0]

        class Film(io.BytesIO):
            def write(self, some):
                slept[0] = 3600.0
                return super().write(some)
        out = io.TextIOWrapper(Film())
        ends = threading.Timer(60, self.server.close)       # a feeder that does not notice it
        ends.start()
        with mock.patch.dict(os.environ, {"DISPLAY": self.server.name}), \
                mock.patch.object(linux, "awake", lambda: awake() + slept[0]), \
                mock.patch.object(shared, "tell"), \
                mock.patch.object(sys, "stdout", out):
            self.assertEqual(linux.screen(Path(self.cfg["state_dir"], "front"),
                                          self.cfg["ffmpeg"], "bgr0", "10"), 0)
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

    def screen(self, source, real=True):
        """A program in the place of ffmpeg for which the file `source` is the display. That says
        until when the window is on it, and each picture shows what is so at the moment at which it
        is taken. Nothing draws the display meanwhile: on a busy computer that would have its turn
        late, and the window would stay there for longer than on any real one. A bar moves, so no
        two pictures are the same."""
        path = self.root / "ffmpeg"
        path.write_text(f"""#!{sys.executable}
import os, sys, time

WIDE, HIGH, (LEFT, TOP, ACROSS, DOWN) = {self.WIDE}, {self.HIGH}, {self.VAULT}
words = sys.argv[1:]


def pictures(rate):
    number = 0
    while True:
        with open({source!r}) as told:
            there = time.monotonic() < float(told.read())
        row = bytearray([64, 96, 128] * WIDE)
        row[3 * number:3 * number + 3] = [255] * 3
        rows = [bytes(row)] * HIGH
        if there:
            row[3 * LEFT:3 * (LEFT + ACROSS)] = [255, 0, 0] * ACROSS
            rows[TOP:TOP + DOWN] = [bytes(row)] * DOWN
        yield b"".join(rows)
        number = (number + 1) % WIDE
        time.sleep(1 / rate)


if "x11grab" in words:
    rate = words[words.index("-framerate") + 1]
    words[words.index("x11grab") - 1:words.index("-i") + 2] = [
        "-threads", "1", "-analyzeduration", "1", "-fpsprobesize", "0", "-f", "rawvideo",
        "-pixel_format", "rgb24", "-video_size", f"{{WIDE}}x{{HIGH}}", "-framerate", rate,
        "-i", "pipe:0"]
    reads, writes = os.pipe()
    if not os.fork():
        os.closerange(0, 3)
        os.close(reads)
        try:
            for picture in pictures(float(rate)):
                os.write(writes, picture)
        finally:
            os._exit(0)     # nobody reads them any more, or the display has gone
    os.dup2(reads, 0)
    os.close(writes)
os.execv({FFMPEG!r}, [{FFMPEG!r}, *words])
""", encoding="utf-8")
        path.chmod(0o700)
        self.cfg["ffmpeg"] = str(path)

    def shows_it(self, until):
        """The display shows the window until that moment of `time.monotonic`."""
        new = self.display.with_suffix(".new")
        new.write_text(str(until), encoding="utf-8")
        os.replace(new, self.display)

    def setUp(self):
        super().setUp()
        self.display = self.root / "display"
        self.shows_it(0)
        self.server.size = self.WIDE, self.HIGH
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
            self.shows_it(float("inf"))
            time.sleep(1.2)
            seen = leave_out.seen_now(Path(self.cfg["state_dir"]), time.time())
            self.assertEqual(seen["left_out"], ["Vault"] if listed else [])
            self.shows_it(time.monotonic() + self.FADES)
            self.server.windows[self.vault].drawn = False
            time.sleep(self.FADES + 2)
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
