"""Capture on Windows, as far as another system can run it.

What only Windows answers (the session, the screen, the microphone switch, the sound devices,
its kernel) is replaced, and writers stand in for the supervisor's. The tests at the end run on
Windows alone and use the real kernel; none of them reads the screen or the sound.
"""

import array
import contextlib
import ctypes
import functools
import hashlib
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import uuid
from ctypes import POINTER, c_int, c_int64, c_uint32, c_uint64, c_void_p
from pathlib import Path
from unittest import mock

from jobos.client import recorder
from jobos.client.recorder import front, front_windows, shared
from jobos.client.recorder import windows as W
from tests.test_recorder_shared import rows

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
ENCODES = W.Capture.encodes


class Process:
    """A started program as the capture module looks at one: whether it has ended, and how."""

    def __init__(self):
        self.code = None        # its exit code, once the test has ended it

    def poll(self):
        return self.code


class Writer:
    """What the capture module uses of one of the supervisor's writers."""

    def __init__(self, name):
        self.name = name
        self.proc = self.feeder = None
        self.started_at = 0.0
        # What the capture module gave for the last start.
        self.encoder, self.arguments, self.command = "", [], []
        self.encoders = []      # the programs that encode, each with the name of its file
        self.reasons = []       # why the module has ended this writer, where it said so

    def start(self):
        self.proc, self.feeder, self.started_at = Process(), Process(), time.time()

    def stop(self, why="", others=()):
        for writer in (self, *others):
            writer.reasons += [why] if why else []
            writer.proc = writer.feeder = None


class System:
    """Stands in for `function`: each call into Windows by its name, answered as the test says
    and with 1 otherwise."""

    def __init__(self):
        self.answers, self.calls = {}, []

    def __call__(self, library, name, result, *arguments):
        def call(*given):
            self.calls.append((name, given))
            answer = self.answers.get(name, 1)
            return answer(*given) if callable(answer) else answer
        return call

    def called(self, name):
        return [given for called, given in self.calls if called == name]


class WithCapture(unittest.TestCase):
    """A recorder's capture on a computer that the test describes."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paired, self.paused = self.root / "paired", self.root / "paused"
        self.paired.touch()
        self.cfg = {
            "root": str(self.root / "ring"),
            "state_dir": str(self.root / "state"), "pause_path": str(self.paused),
            "bound_path": str(self.paired), "python": "python.exe", "ffmpeg": "ffmpeg.exe",
            "fps": 15, "gop_seconds": 2, "video_crf": 28, "video_preset": "veryfast",
            "video_encoder": "auto",
        }
        self.video, self.audio = self.writers = Writer("video"), Writer("audio")
        self.session = (True, False)        # at the screen, and the screen is open
        self.mode = (1920, 1080, 0)
        self.microphone = True
        self.encoding = {"h264_qsv"}
        self.system = System()
        self.windowed = threading.Event()
        self.own_job, self.in_turns = mock.Mock(), mock.Mock()
        self.hidden_window = mock.Mock(side_effect=lambda answer: self.windowed.set())
        for name, stand_in in (
                ("function", self.system), ("own_job", self.own_job), ("in_turns", self.in_turns),
                ("hidden_window", self.hidden_window),
                ("session_state", lambda: self.session), ("display_mode", lambda: self.mode),
                ("microphone_allowed", lambda: self.microphone)):
            self.enterContext(mock.patch.object(W, name, stand_in))
        self.enterContext(mock.patch.object(
            W.Capture, "encodes", lambda _, name: name in self.encoding))
        with mock.patch.object(W.Capture, "claim") as self.claimed:
            self.capture = W.Capture(self.cfg, self.writers, None)

    def tick(self):
        """One pass as the supervisor makes it: the gate, then for each writer what ended,
        what starts, and the report."""
        screen = self.capture.signal(None)
        for writer in self.writers if screen else ():
            if writer.proc and (writer.proc.poll(), writer.feeder.poll()) != (None, None):
                self.capture.feeder_exit(writer.feeder.poll(), writer.name)
                writer.stop()
            if writer.proc is None:
                if writer.name == "video":
                    writer.encoder, writer.arguments = self.capture.video_arguments()
                writer.command = self.capture.feeder_command(writer.name)
                writer.start()
        report = self.capture.report([])
        self.capture.write_status(report)
        return report


class Recording(WithCapture):
    def test_each_writer_has_a_feeder_and_the_sound_two_sides(self):
        report = self.tick()
        program = ["python.exe", "-B", "-m", "jobos.client.recorder.windows"]
        self.assertEqual(self.video.command, [
            *program, "screen", os.path.join(self.cfg["state_dir"], "front"), "ffmpeg.exe", "1920",
            "1080", "0", "15", "ddagrab", "first"])
        self.assertEqual(self.audio.command, [*program, "sound"])
        arguments = " ".join(self.video.arguments)
        self.assertIn("-f matroska -i - -fps_mode passthrough -enc_time_base 1:1000 "
                      "-c:v h264_qsv -global_quality 28", arguments)
        self.assertIn("expr:gte(t,n_forced*2)", arguments)
        self.assertEqual((self.video.encoder, self.capture.audio_maps),
                         ("h264_qsv", ("[far]", "[near]")))
        self.assertEqual(
            (report["gate"], report["session_type"], report["consent"], report["grabber"]),
            ("recording", "windows", "not_needed", "ddagrab"))
        self.assertEqual(shared.read(self.capture.status), report)

    def test_the_sounds_feeder_goes_on_from_file_to_file_and_the_pictures_does_not(self):
        """Not every encoder of the picture marks the key frames that it is asked for, and ffmpeg
        can cut a file only at a marked one."""
        self.assertEqual(self.capture.lasting, ("audio",))
        self.assertEqual(self.capture.audio_inputs()[:len(shared.UNSTUDIED)],
                         list(shared.UNSTUDIED))

    def test_another_shape_of_the_screen_is_in_the_next_feeders_command(self):
        self.assertEqual(self.capture.signal(None), "1920x1080")
        self.tick()
        self.mode = (1081, 1921, 1)
        self.video.feeder.code = 0          # as the screen feeder ends when the shape changes
        self.tick()
        self.assertEqual(self.video.command[-6:-1], ["ffmpeg.exe", "1081", "1921", "1", "15"])
        self.assertEqual(self.capture.signal(None), "1081x1921")

    def test_lock_pause_and_unpairing_stop_both_writers(self):
        for gate, enter, leave in (
                ("locked", lambda: setattr(self, "session", (True, True)),
                 lambda: setattr(self, "session", (True, False))),
                ("paused", self.paused.touch, self.paused.unlink),
                ("unbound", self.paired.unlink, self.paired.touch)):
            with self.subTest(gate):
                self.assertEqual(self.tick()["gate"], "recording")
                enter()
                self.assertEqual(
                    (self.tick()["gate"], self.video.proc, self.video.feeder, self.audio.proc),
                    (gate, None, None, None))
                leave()

    def test_the_next_pass_comes_at_once_when_the_screen_is_locked(self):
        """What is said in front of a locked computer is not recorded for five seconds more."""
        self.assertFalse(self.capture.changed(), "nothing is recorded yet")
        self.tick()
        self.assertFalse(self.capture.changed() or self.capture.is_locked())
        self.session = (True, True)
        for _ in range(2):
            self.assertTrue(self.capture.changed(), "the next pass has yet to see it")
            self.assertTrue(self.capture.is_locked())
        self.assertEqual((self.tick()["gate"], self.video.proc, self.audio.proc),
                         ("locked", None, None))
        self.assertFalse(self.capture.changed(), "both writers have ended")

    def test_it_comes_at_once_when_the_screen_is_unlocked(self):
        """What the person does and says next is recorded, and not only after five seconds."""
        self.session = (True, True)
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertFalse(self.capture.changed())
        self.assertTrue(self.capture.is_locked())
        self.session = (True, False)
        for _ in range(2):
            self.assertTrue(self.capture.changed(), "the next pass has yet to see it")
            self.assertFalse(self.capture.is_locked(), "a yes would end the sound")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertFalse(self.capture.changed())

    def test_a_lock_is_not_asked_for_where_nothing_is_recorded(self):
        for gate, enter in ("paused", self.paused.touch), ("unbound", self.paired.unlink):
            with self.subTest(gate):
                enter()
                self.assertEqual(self.tick()["gate"], gate)
                with mock.patch.object(self.capture, "login", side_effect=AssertionError):
                    self.assertFalse(self.capture.changed())

    def test_a_screen_without_a_mode_is_no_session(self):
        self.mode = (0, 0, 0)
        self.assertEqual((self.tick()["gate"], self.video.proc), ("no_session", None))

    def test_without_an_encoder_in_the_graphics_chip_the_processor_encodes(self):
        self.encoding = set()
        self.tick()
        self.assertIn("-c:v libx264 -preset veryfast -crf 28", " ".join(self.video.arguments))

    def test_the_first_encoder_that_passes_its_test_is_taken(self):
        self.encoding = {"h264_nvenc", "h264_amf"}
        self.tick()
        self.assertIn("-c:v h264_nvenc -rc constqp -qp 28", " ".join(self.video.arguments))

    def test_an_encoder_that_the_settings_name_is_used_untested(self):
        self.cfg["video_encoder"] = "h264_amf"
        self.encoding = set()
        self.tick()
        self.assertEqual(self.video.encoder, "h264_amf")
        self.assertIn("-c:v h264_amf -rc cqp -qp_i 28 -qp_p 28", " ".join(self.video.arguments))

    def test_a_writer_that_ended_at_a_lock_or_a_pause_has_not_failed(self):
        """The log names it where the next one starts, as after a pass that has seen it."""
        self.tick()
        for writer in self.writers:
            with self.subTest(writer.name):
                self.capture.feeder_exit(1, writer.name)
                self.assertEqual(writer.reasons, [])
                self.capture.feeder_exit(shared.LOCKED, writer.name)
                self.capture.feeder_exit(shared.PAUSED, writer.name)
                self.assertEqual(writer.reasons, ["recording was not allowed (locked)",
                                                  "recording was not allowed (paused)"])

    def test_the_feeder_is_told_where_the_flag_of_a_pause_is(self):
        env = {}
        self.capture.set_environment(env)
        self.assertEqual(env[shared.PAUSE_FLAG], self.cfg["pause_path"])

    def test_an_encoder_that_fails_at_once_three_times_gives_way_to_the_processors(self):
        for _ in range(3):
            self.tick()
            self.assertEqual(self.video.encoder, "h264_qsv")
            self.video.proc.code = 1
        self.tick()
        self.assertEqual((self.capture.encoder, self.video.encoder), ("libx264", "libx264"))

    def test_only_failures_at_once_and_in_a_row_count_against_an_encoder(self):
        def end(encoder=1, feeder=None, after=0.0):
            """The video writer starts, runs for `after` seconds and ends with these codes."""
            self.tick()
            self.video.started_at -= after
            self.video.proc.code, self.video.feeder.code = encoder, feeder
        end(), end(), end(after=21)                     # the third had run for a while
        end(), end(), end(encoder=None, feeder=0)       # the third time the feeder ended
        end(), end()
        self.tick()
        self.assertEqual(self.capture.encoder, "h264_qsv")
        self.video.proc.code = 1
        self.tick()
        self.assertEqual(self.capture.encoder, "libx264")

    def test_a_screen_without_a_picture_is_read_the_other_way(self):
        for _ in range(2):
            self.assertEqual(self.tick()["grabber"], "ddagrab")
            self.video.feeder.code = W.NO_PICTURE
        report = self.tick()
        self.assertEqual((self.video.command[-1], report["grabber"], report["error"]),
                         ("gdigrab", "gdigrab", "Windows gave no picture of the screen."))
        self.assertEqual(self.tick()["error"], "")
        for _ in range(2):
            self.video.feeder.code = W.NO_PICTURE
            self.tick()
        self.assertEqual(self.video.command[-1], "ddagrab")

    def test_one_start_without_a_picture_does_not_change_the_way(self):
        self.tick()
        self.video.feeder.code = W.NO_PICTURE
        self.tick()
        self.video.feeder.code = 0
        self.tick()
        self.video.feeder.code = W.NO_PICTURE
        self.assertEqual((self.tick()["grabber"], self.video.command[-1]),
                         ("ddagrab", "ddagrab"))

    def test_a_feeder_that_ended_for_another_reason_says_nothing_about_the_way(self):
        # Each of these ends comes between two feeders without a picture, so that no two
        # of those follow each other.
        for code in (0, 1, 2):
            self.tick()
            self.video.feeder.code = W.NO_PICTURE
            self.tick()
            self.video.feeder.code = code
        self.tick()
        self.video.feeder.code = W.NO_PICTURE
        self.assertEqual((self.tick()["grabber"], self.video.command[-1]),
                         ("ddagrab", "ddagrab"))

    def test_a_grabbing_program_that_could_not_begin_changes_the_way_at_the_first_exit(self):
        self.assertEqual(self.tick()["grabber"], "ddagrab")
        self.video.feeder.code = W.CANNOT_GRAB
        report = self.tick()
        # Nothing is reported as wrong: the next feeder is already reading the other way.
        self.assertEqual((self.video.command[-1], report["grabber"], report["error"]),
                         ("gdigrab", "gdigrab", ""))
        # The capture goes by the status alone, whichever way the feeder read.
        self.video.feeder.code = W.CANNOT_GRAB
        self.assertEqual((self.tick()["grabber"], self.video.command[-1]),
                         ("ddagrab", "ddagrab"))

    def test_only_the_first_screen_feeder_of_a_run_is_told_to_give_up_at_once(self):
        """A later feeder starts a grabbing program that ended before its first picture
        again, as every feeder did before. Where Desktop Duplication works, such an end
        means that another desktop is in front for a moment, and reading through GDI for
        the rest of the run would be the wrong answer to it."""
        self.tick()
        self.assertEqual((self.video.command[-2:], self.audio.command[-1]),
                         (["ddagrab", "first"], "sound"))
        for code, way in ((W.CANNOT_GRAB, "gdigrab"), (0, "gdigrab"), (W.NO_PICTURE, "gdigrab"),
                          (W.CANNOT_GRAB, "ddagrab"), (0, "ddagrab")):
            self.video.feeder.code = code
            self.tick()
            self.assertEqual(self.video.command[-2:], ["15", way])

    def test_a_feeder_of_the_sound_is_not_the_first_of_the_screen(self):
        self.assertEqual(self.capture.feeder_command("audio")[-1], "sound")
        self.assertEqual(self.capture.feeder_command("video")[-1], "first")
        self.assertEqual(self.capture.feeder_command("video")[-1], "ddagrab")

    def test_a_change_of_the_way_begins_the_count_of_feeders_without_a_picture_anew(self):
        self.tick()
        for way in ("ddagrab", "gdigrab", "gdigrab", "ddagrab", "ddagrab", "gdigrab"):
            self.video.feeder.code = W.NO_PICTURE
            self.assertEqual(self.tick()["grabber"], way)

    def test_a_way_that_could_not_begin_is_not_taken_again_where_no_picture_comes(self):
        """A slow laptop without Desktop Duplication, all of whose processors were taken, had a good
        film of five minutes between two feeders that got no picture in time. The recorder went over
        to Desktop Duplication then, and recorded single pictures only for more than two minutes."""
        began = time.time()
        for refused, other in (("ddagrab", "gdigrab"), ("gdigrab", "ddagrab")):
            with self.subTest(refused=refused):
                self.capture.grabber, self.capture.barred, self.capture.misses = refused, "", 0
                for at, code in ((0, W.CANNOT_GRAB), (1366, W.NO_PICTURE), (1955, W.NO_PICTURE),
                                 (1990, W.NO_PICTURE), (2025, W.NO_PICTURE)):
                    with mock.patch.object(W.time, "time", return_value=began + at):
                        self.tick()
                        self.video.feeder.code = code
                        self.assertEqual(self.tick()["grabber"], other, at)

    def test_where_neither_way_can_begin_each_is_tried_in_turn(self):
        self.tick()
        for way in ("gdigrab", "ddagrab", "gdigrab", "ddagrab"):
            self.video.feeder.code = W.CANNOT_GRAB
            self.assertEqual(self.tick()["grabber"], way)

    def test_two_feeders_without_a_picture_count_within_ten_minutes(self):
        """Two in the many weeks of a run would change the way of reading the screen for good."""
        for between, way in ((599, "gdigrab"), (601, "ddagrab")):
            with self.subTest(between=between):
                self.capture.grabber, self.capture.misses = "ddagrab", 0
                began = time.time()
                for at in (began, began + between):
                    with mock.patch.object(W.time, "time", return_value=at):
                        self.tick()
                        self.video.feeder.code = W.NO_PICTURE
                        found = self.tick()["grabber"]
                self.assertEqual(found, way)

    def test_a_grabbing_program_that_could_not_begin_says_nothing_against_the_encoder(self):
        for _ in range(3):
            self.tick()
            self.video.proc.code, self.video.feeder.code = 1, W.CANNOT_GRAB
        self.tick()
        self.assertEqual((self.capture.encoder, self.capture.failures), ("h264_qsv", 0))

    def test_the_sound_feeders_end_teaches_nothing(self):
        self.tick()
        self.audio.feeder.code = W.NO_PICTURE
        self.audio.proc.code = 1
        self.assertEqual((self.tick()["grabber"], self.capture.misses, self.capture.failures),
                         ("ddagrab", 0, 0))

    def test_a_blocked_microphone_is_said_and_the_recording_goes_on(self):
        self.microphone = False
        report = self.tick()
        self.assertEqual(report["gate"], "recording")
        self.assertIn("Microphone", report["error"])
        self.assertEqual(report["allowed"], {"microphone": "denied"})
        self.microphone = True
        report = self.tick()
        self.assertEqual((report["error"], report["allowed"]), ("", {"microphone": "granted"}))

    def test_the_files_are_closed_before_windows_ends_the_session(self):
        order = []

        def stop():
            order.append("stop")
            threading.Timer(0.1, lambda: (order.append("closed"), self.capture.close())).start()
        with mock.patch.object(self.capture, "stop", stop):
            self.assertEqual(self.capture.session_message(0x11, 0), 1)      # may it end? yes
            self.assertEqual(self.capture.session_message(0x16, 0), 0)      # it does not after all
            self.assertEqual(order, [])
            self.assertEqual(self.capture.session_message(0x16, 1), 0)
            order.append("answered")
        self.assertEqual(order, ["stop", "closed", "answered"])
        self.assertIsNone(self.capture.session_message(0x0F, 0))            # any other message

    def test_stopping_is_the_signal_the_supervisor_ends_on(self):
        with mock.patch.object(W.signal, "raise_signal") as raised:
            W.Capture.stop()
        raised.assert_called_once_with(signal.SIGTERM)

    def test_the_grabbed_picture_has_the_asked_size_whatever_the_panel_gives(self):
        command = W.grab_command("ffmpeg", 1081, 1921, 1, 15, "ddagrab")
        source = command[command.index("-i") + 1]
        self.assertIn("transpose=clock,scale=1080:1920:", source)
        self.assertIn("dup_frames=0", source)
        self.assertNotIn("-frames:v", command)
        command = W.grab_command("ffmpeg", 1920, 1080, 0, 15, "gdigrab", once=True)
        self.assertEqual(command[command.index("-framerate") + 1], "10")
        self.assertIn("scale=1920:1080:", command[command.index("-vf") + 1])
        self.assertEqual(command[command.index("-frames:v") + 1], "1")

    def test_an_encoder_is_tested_by_encoding(self):
        self.cfg["ffmpeg"] = str(self.root / "absent")
        self.assertFalse(ENCODES(self.capture, "libx264"))
        if FFMPEG:
            self.cfg["ffmpeg"] = FFMPEG
            self.assertTrue(ENCODES(self.capture, "libx264"))
            with mock.patch.dict(W.ENCODERS, {"none": ("-c:v", "no_such_encoder")}):
                self.assertFalse(ENCODES(self.capture, "none"))
            with mock.patch.object(W, "QUALITY", ("-g", "600")):
                self.assertFalse(ENCODES(self.capture, "libx264"),
                                 "its first picture alone is a key frame")

    def test_an_encoder_that_marks_no_second_key_frame_gives_way(self):
        """The status of ffmpeg is 0 where the encoder lacks the option that asks for the mark and
        another encoder of the same ffmpeg has it."""
        key = b"0,          0,          0,        1,    17315, 0x34181eb0\n"
        other = b"0,          1,          1,        1,    10182, 0xe725a31e, F=0x0\n"
        for written, status, can in ((key + other + key + other, 0, True),
                                     (key + other + other + other, 0, False),
                                     (key + other + key + other, 1, False)):
            ran = mock.Mock(stdout=b"#software: Lavf\n#tb 0: 1/15\n" + written, returncode=status)
            for name in W.ENCODERS:
                with mock.patch.object(W.subprocess, "run", return_value=ran):
                    self.assertIs(ENCODES(self.capture, name), can)

    def test_an_encoder_of_the_graphics_chip_is_told_to_mark_the_key_frames(self):
        for name, arguments in W.ENCODERS.items():
            if name != "libx264":
                word = next(word for word in arguments if word in ("-forced_idr", "-forced-idr"))
                self.assertEqual(arguments[arguments.index(word) + 1], "1", name)

    def test_an_encoder_is_tested_with_all_that_the_writer_tells_it(self):
        """So one that cannot do with it is not chosen, and is not found out by the film."""
        with mock.patch.object(W.subprocess, "run") as run:
            ENCODES(self.capture, "h264_qsv")
        self.tick()
        self.assertEqual(self.video.encoder, "h264_qsv")
        words = " ".join(self.video.arguments).partition(" -i - ")[2]
        # But for the key frames, of which the test asks for one after half a second.
        words = words.replace("n_forced*2)", "n_forced*0.5)")
        self.assertIn(f" {words} -f framecrc -", " ".join(run.call_args.args[0]))

    def film(self, pictures, times):
        """The file that the video writer's ffmpeg makes of NV12 pictures of 64 by 48 pixels, which
        the program of the screen feeder writes at `times`. The screen has 65 by 49."""
        self.mode, self.encoding = (65, 49, 0), set()
        self.tick()
        path = self.root / "v.mkv"
        run = subprocess.Popen(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *self.video.arguments,
             "-f", "matroska", str(path)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        def feeds(command, size, out, *_, **__):
            for picture, moment in zip(pictures, times, strict=True):
                self.assertEqual(len(picture), size)
                out.clock = lambda: 1000.0 + moment
                out.write(picture)
            return 0
        with mock.patch.object(W, "feed_screen", feeds), mock.patch.object(front, "Judge"), \
                mock.patch.object(W, "in_turns"), \
                mock.patch.object(W.sys, "stdout", mock.Mock(buffer=run.stdin)):
            command = self.video.command
            self.assertEqual(W.main(command[command.index("screen"):]), 0)
        _, said = run.communicate(timeout=120)
        self.assertEqual((run.returncode, said), (0, b""))
        return path

    @unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
    def test_a_picture_keeps_its_time_also_in_the_middle_of_a_tick(self):
        """At 15 pictures a second a tick lasts 67 milliseconds. ffmpeg would move each picture to
        the nearest one: two that were taken around the middle of a tick would have the same
        time, and none the next."""
        times = [0.0, 0.099, 0.168, 0.235, 0.301, 0.366, 1.367, 2.402]
        path = self.film([bytes([25 * n]) * (64 * 48 * 3 // 2) for n in range(1, 9)], times)
        found = json.loads(subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "packet=pts_time,flags:stream=r_frame_rate",
             "-of", "json", str(path)], capture_output=True, check=True, timeout=120).stdout)
        self.assertEqual(sorted(float(one["pts_time"]) for one in found["packets"]), times)
        # A key frame begins every two seconds here, by the time and not by the number.
        self.assertEqual([float(one["pts_time"]) for one in found["packets"]
                          if "K" in one["flags"]], [0.0, 2.402])
        self.assertEqual(found["streams"], [{"r_frame_rate": "15/1"}])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_ffmpeg_takes_the_feeders_pictures_with_the_writers_arguments(self):
        # Blue, then red. The two parts of color of a dot stand beside each other in NV12.
        light = 64 * 48
        colors = (200, 110), (90, 210)
        given = [bytes([100]) * light + bytes(color) * (light // 4) for color in colors]
        back = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-i",
             str(self.film(given, [0.0, 0.1])),
             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
            capture_output=True, timeout=120)
        self.assertEqual((back.returncode, len(back.stdout)), (0, len(b"".join(given))))
        for start, color in zip((light, light + len(given[0])), colors, strict=True):
            for part, value in enumerate(color):
                found = back.stdout[start + part:start + light // 2:2]
                self.assertLess(max(found) - min(found), 5)     # one color in the whole picture
                self.assertEqual(found[0] > 128, value > 128)

    def test_a_person_who_sets_a_finer_film_gets_it_at_rest_as_well(self):
        for crf, finest in ((28, "23"), (22.5, "17"), (3, "0")):
            self.cfg["video_crf"] = crf
            words = self.capture.encoder_arguments("libx264")
            self.assertEqual(words[words.index("-crf") + 1:words.index("-crf") + 4],
                             [str(crf), "-qmin", finest])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_still_screen_takes_no_more_room_for_being_written_once_a_second(self):
        """x264 makes a picture finer and larger the longer it stands. The measure is a film that
        has ten equal pictures a second and no bound."""
        self.mode, self.encoding = (640, 360, 0), set()
        self.tick()
        picture = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "lavfi", "-i",
             "testsrc2=size=640x360", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
            capture_output=True, check=True, timeout=60).stdout

        def film(rate, words):
            """The size of twenty seconds, and how far their last picture is from the screen."""
            given = io.BytesIO()
            fed = shared.Dated(given, 640, 360, b"NV12", rate,
                               (n / rate for n in range(20 * rate)).__next__)
            for _ in range(20 * rate):
                fed.write(picture)
            made = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", *words, "-f", "matroska", "-"],
                input=given.getvalue(), capture_output=True, check=True, timeout=120).stdout
            shown = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", "-", "-fps_mode",
                 "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
                input=made, capture_output=True, check=True, timeout=120).stdout
            return len(made), sum(abs(a - b) for a, b in zip(shown[-len(picture):], picture))

        words = list(self.video.arguments)
        bound = words.index("-qmin")
        room, off = film(1, words)
        usual_room, usual_off = film(10, words[:bound] + words[bound + 2:])
        self.assertLess(room, 1.15 * usual_room)
        self.assertLess(off, 1.25 * usual_off)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_x264_does_not_hold_back_more_pictures_where_there_are_more_processors(self):
        """Of a still screen it is given one a second. With whole pictures side by side the first
        one would come out with the 22nd on a computer with 4 processors."""
        self.mode, self.encoding = (640, 360, 0), set()
        self.tick()
        out = []
        with subprocess.Popen(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", *self.video.arguments,
                 "-flush_packets", "1", "-f", "h264", "-"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE) as encoder:
            reader = threading.Thread(target=lambda: out.append(encoder.stdout.read(1)))
            reader.start()
            try:
                fed = shared.Dated(encoder.stdin, 640, 360, b"NV12", 10, iter(range(16)).__next__)
                for _ in range(16):
                    fed.write(bytes(640 * 360 * 3 // 2))
                fed.flush()     # and no end: ffmpeg would give all that it holds
                reader.join(30)
                self.assertEqual([len(first) for first in out], [1])
            finally:
                encoder.kill()
                reader.join()


class OneRecorder(WithCapture):
    """The names a recorder takes, with the kernel replaced."""

    def setUp(self):
        super().setUp()
        self.started = list(self.system.calls)
        self.system.calls.clear()

    def test_a_recorder_is_told_first_of_the_sessions_end(self):
        self.claimed.assert_called_once_with()
        self.own_job.assert_called_once_with()
        self.assertTrue(self.windowed.wait(30))
        self.hidden_window.assert_called_once_with(self.capture.session_message)
        self.assertIn(("SetProcessShutdownParameters", (0x3FF, 0)), self.started)

    def test_it_runs_at_normal_priority_and_its_encoders_of_the_picture_take_turns(self):
        """It is to see a lock also where other programs take every processor."""
        self.assertEqual([given for name, given in self.started if name == "SetPriorityClass"],
                         [(1, 0x20)])
        [programs] = self.in_turns.call_args.args
        self.assertEqual(programs(), [])
        self.video.encoders = [("the one that closes its film", "v-1"), ("the next one", "v-2")]
        self.audio.encoders = [("that of the sound", "a-1")]
        self.assertEqual(programs(), ["the one that closes its film", "the next one"])

    def test_each_ring_has_names_of_its_own(self):
        """A second copy of JobOS in one login session has a ring of its own. Its recorder
        runs beside the first one's, and a stop of one does not reach the other."""
        one, other = str(self.root / "one" / "ring"), str(self.root / "other" / "ring")
        self.assertEqual(len({*W.names(one), *W.names(other)}), 4)
        # The first eight hexadecimal digits of the SHA-256 of the directory's absolute path.
        digits = hashlib.sha256(os.path.abspath(one).encode()).hexdigest()[:8]
        self.assertRegex(digits, "^[0-9a-f]{8}$")
        self.assertEqual(W.names(one), (f"Local\\JobOS-recorder-{digits}",
                                        f"Local\\JobOS-recorder-stop-{digits}"))
        # However the directory is named: by a relative path, an absolute one or a `Path`.
        with contextlib.chdir(self.root):
            absolute = os.path.join(os.getcwd(), "one", "ring")
            for named in (os.path.join("one", "ring"), Path("one") / "ring",
                          os.path.join("one", "..", "one", "ring"), Path(absolute)):
                self.assertEqual(W.names(named), W.names(absolute), named)

    def test_a_recorder_takes_the_names_of_its_ring_and_stops_when_asked(self):
        asked, stopped = threading.Event(), threading.Event()
        # A watcher that nobody asks waits for good, as it does in a recorder.
        self.system.answers["WaitForSingleObject"] = lambda event, how_long: asked.wait()
        self.system.answers["CreateEventW"] = 55
        with mock.patch.object(W, "last_error", return_value=0), \
                mock.patch.object(self.capture, "stop", stopped.set):
            self.capture.claim()
            running, stop = W.names(self.cfg["root"])
            self.assertEqual(self.system.called("CreateMutexW"), [(None, 1, running)])
            self.assertEqual(self.system.called("CreateEventW"), [(None, 1, 0, stop)])
            self.assertFalse(stopped.wait(0.05))
            asked.set()
            self.assertTrue(stopped.wait(30))
        self.assertEqual(self.system.called("WaitForSingleObject"), [(55, 0xFFFFFFFF)])

    def test_a_second_recorder_in_the_session_does_not_start(self):
        # The refusal is the one a second recorder for a ring gets on the other systems, so
        # whatever starts a recorder says it in the same words.
        never = threading.Event()
        # A recorder that went on would wait to be asked to stop, for as long as it runs.
        self.system.answers["WaitForSingleObject"] = lambda event, how_long: never.wait()
        with mock.patch.object(W, "last_error", return_value=183), \
                self.assertRaises(recorder.AlreadyRunning) as refused:
            self.capture.claim()
        self.assertIn("a recorder already runs on this computer", str(refused.exception))
        self.assertEqual(self.system.called("CreateEventW"), [])

    def test_asking_a_recorder_to_stop_sets_the_event_of_its_ring(self):
        self.system.answers["OpenEventW"] = 77
        with mock.patch.object(W, "WINDOWS", True):
            self.assertTrue(W.request_stop(self.cfg["root"]))
        self.assertEqual(self.system.calls, [
            ("OpenEventW", (0x0002, 0, W.names(self.cfg["root"])[1])),
            ("SetEvent", (77,)), ("CloseHandle", (77,))])
        # The recorder of another ring waits on another event.
        self.system.calls.clear()
        with mock.patch.object(W, "WINDOWS", True):
            W.request_stop(self.root / "other" / "ring")
        self.assertNotEqual(self.system.called("OpenEventW")[0][2], W.names(self.cfg["root"])[1])

    def test_there_is_nobody_to_ask_where_no_recorder_runs(self):
        self.system.answers["OpenEventW"] = None
        with mock.patch.object(W, "WINDOWS", True):
            self.assertFalse(W.request_stop(self.cfg["root"]))
        self.assertEqual([name for name, _ in self.system.calls], ["OpenEventW"])
        with mock.patch.object(W, "WINDOWS", False):
            self.assertFalse(W.request_stop(self.cfg["root"]))
        self.assertEqual(len(self.system.calls), 1)

    def test_the_names_are_those_of_the_session_and_need_no_privilege(self):
        for name in (W.RUNNING, W.STOP, *W.names(self.cfg["root"])):
            self.assertTrue(name.startswith("Local\\"), name)
        self.assertNotEqual(W.RUNNING, W.STOP)


class InTurns(unittest.TestCase):
    """The programs that grab and encode the picture, by a clock that the test moves."""

    def priorities(self, programs, begins=1000.0, until=1030.0):
        """At which moments each program is given normal priority, and at which the one below. They
        are told by their handles. `programs` says for a moment which ones run then."""
        now, given, self.waits = [begins], {}, []

        def set_class(handle, priority):
            given.setdefault(handle, {0x20: [], 0x4000: []})[priority].append(now[0])
            return 1

        def wait(seconds):
            self.waits.append(seconds)
            now[0] += seconds
            return now[0] >= until

        system = System()
        system.answers["SetPriorityClass"] = set_class
        with mock.patch.object(W, "function", system), \
                mock.patch.object(W, "clock", lambda: now[0]):
            W.take_turns(lambda: programs(now[0]), mock.Mock(wait=wait))
        return given

    def test_a_program_has_one_second_of_every_five(self):
        encoder = mock.Mock(_handle=7)
        given = self.priorities(lambda _now: [encoder], until=1010.0)
        self.assertEqual(given, {7: {0x20: [1000, 1005],
                                     0x4000: [*range(1001, 1005), *range(1006, 1010)]}})

    def test_all_have_their_turn_in_the_same_second_whenever_they_began(self):
        """The recorder does it for one of the two and a feeder for the other, and a picture goes
        from this to that."""
        first, next_one = mock.Mock(_handle=1), mock.Mock(_handle=2)
        given = self.priorities(
            lambda now: [first] if now < 1013 else [first, next_one], begins=1003.25)
        self.assertEqual(self.waits[:3], [0.75, 1.0, 1.0])
        self.assertEqual(given[1][0x20], [1005, 1010, 1015, 1020, 1025])
        self.assertEqual(given[2][0x20], [1015, 1020, 1025])

    def test_it_goes_on_beside_the_program_that_asks_for_it(self):
        asked = threading.Event()

        def programs():
            asked.set()
            return []

        with mock.patch.object(W, "function", System()):
            over = W.in_turns(programs)
            self.addCleanup(over.set)
            self.assertTrue(asked.wait(30))
        self.assertFalse(over.is_set())


class Feeders(unittest.TestCase):
    def run_main(self, *argv):
        """`main` with its feeders and its judge replaced; what the feeders were given."""
        out = mock.Mock()
        with mock.patch.object(W, "own_job") as own_job, mock.patch.object(front, "Judge"), \
                mock.patch.object(W, "in_turns") as self.in_turns, \
                mock.patch.object(W, "feed_screen", return_value=0) as screen, \
                mock.patch.object(W, "feed_sound", return_value=0) as sound, \
                mock.patch.object(W.sys, "stdout", mock.Mock(buffer=out)), \
                mock.patch.object(W.sys, "stderr", mock.Mock()):
            code = W.main(argv)
        return code, own_job, screen, sound, out

    def test_the_screen_feeder_grabs_changes_and_takes_the_first_picture_from_gdi(self):
        code, own_job, screen, _, out = self.run_main(
            "screen", "front", "ffmpeg.exe", "1081", "1921", "1", "15", "ddagrab")
        self.assertEqual(code, 0)
        own_job.assert_called_once_with()
        command, size, to, still, same_screen = screen.call_args.args
        self.assertEqual(command, W.grab_command("ffmpeg.exe", 1081, 1921, 1, 15, "ddagrab"))
        self.assertEqual(still,
                         W.grab_command("ffmpeg.exe", 1081, 1921, 1, 15, "gdigrab", once=True))
        self.assertEqual((size, to.out.out), (1080 * 1920 * 3 // 2, out))
        self.assertIs(to.clock, time.perf_counter)
        self.assertIs(screen.call_args.kwargs["running"], W.running)
        self.assertIsNone(screen.call_args.kwargs["until"])
        with mock.patch.dict(os.environ, {shared.FILM_ENDS: "1009.0"}):
            _, _, told, _, _ = self.run_main(
                "screen", "front", "ffmpeg.exe", "1081", "1921", "1", "15", "ddagrab")
        self.assertEqual(told.call_args.kwargs["until"], 1009)
        for locked, code in ((False, 0), (True, shared.LOCKED)):
            with mock.patch.object(W, "session_state", return_value=(True, locked)):
                self.assertEqual(screen.call_args.kwargs["ended"](), code)
        with mock.patch.object(W, "display_mode", return_value=(1081, 1921, 1)):
            self.assertTrue(same_screen())
        with mock.patch.object(W, "display_mode", return_value=(1921, 1081, 0)):
            self.assertFalse(same_screen())

    def test_what_grabs_the_screen_takes_turns_while_its_feeder_runs(self):
        for screen in (("screen", "front", "ffmpeg.exe", "1920", "1080", "0", "15", "ddagrab"),
                       ("screens", "front", "ffmpeg.exe", "15", "gdigrab", "0,0,1920,1080,0",
                        "1920,0,1920,1080,0")):
            with self.subTest(screen[0]):
                self.run_main(*screen)
                [programs] = self.in_turns.call_args.args
                self.assertIs(programs(), shared.GRABBING)
                self.in_turns.return_value.set.assert_called_once_with()
        self.run_main("sound")
        self.in_turns.assert_not_called()

    def test_gdi_as_the_grabber_needs_no_second_look(self):
        _, _, screen, _, _ = self.run_main(
            "screen", "front", "ffmpeg.exe", "1920", "1080", "0", "15", "gdigrab")
        command, _, _, still, _ = screen.call_args.args
        self.assertEqual(command, W.grab_command("ffmpeg.exe", 1920, 1080, 0, 15, "gdigrab"))
        self.assertIsNone(still)

    def test_the_sound_feeder_writes_to_the_standard_output(self):
        code, own_job, screen, sound, out = self.run_main("sound")
        self.assertEqual(code, 0)
        own_job.assert_called_once_with()
        sound.assert_called_once_with(out)
        screen.assert_not_called()

    def test_an_interrupt_ends_a_feeder_without_a_traceback(self):
        """Ctrl-C that reaches a feeder is raised in its loop. The feeder then ends as when
        the supervisor ends it, which closes its output; the encoder that reads it closes
        the file. The program still ends by the exit that takes its code from here."""
        screen = ("screen", "front", "ffmpeg.exe", "1920", "1080", "0", "15", "gdigrab")
        for argv, loop in ((("sound",), "feed_sound"), (screen, "feed_screen")):
            with self.subTest(loop), mock.patch.object(W, "own_job"), \
                    mock.patch.object(front, "Judge"), mock.patch.object(W, "in_turns"), \
                    mock.patch.object(W, loop, side_effect=KeyboardInterrupt), \
                    mock.patch.object(W.sys, "stdout", mock.Mock()), \
                    mock.patch.object(W.sys, "stderr", mock.Mock()):
                try:
                    code = W.main(argv)
                except KeyboardInterrupt:
                    self.fail("the interrupt went on through the feeder, to end it with a "
                              "traceback in the recorder's log")
                self.assertEqual(code, 0)

    def test_other_arguments_are_refused_before_anything_is_done(self):
        shape = ("1920", "1080", "0", "15", "ddagrab")
        for argv in ((), ("paint",), ("sound", "loud"), ("screen", "front", "ffmpeg.exe"),
                     ("screen", "ffmpeg.exe", *shape),      # no directory with a list
                     ("screen", "ffmpeg.exe", *shape, "first"),
                     ("screen", "front", "ffmpeg.exe", "wide", *shape[1:]),
                     ("screen", "front", "ffmpeg.exe", *shape, "second"),
                     ("screen", "front", "ffmpeg.exe", *shape, "first", "first")):
            code, own_job, screen, sound, _ = self.run_main(*argv)
            self.assertEqual(code, 2, argv)
            for done in (own_job, screen, sound):
                done.assert_not_called()

    def test_the_module_runs_as_the_program_that_the_feeders_command_names(self):
        env = recorder.helper_environment(dict(os.environ))
        with tempfile.TemporaryDirectory() as elsewhere:
            done = subprocess.run(recorder.helper("windows", "paint"), cwd=elsewhere, env=env,
                                  capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("screen FRONT FFMPEG WIDTH HEIGHT TURN FPS GRABBER [first]", done.stderr)

    def test_the_structures_have_the_layout_windows_reads(self):
        form = W.WaveFormat(1, 1, W.RATE, W.RATE * 2, 2, 16, 0)
        self.assertEqual(bytes(form), struct.pack("<HHIIHHH", 1, 1, 48000, 96000, 2, 16, 0))
        self.assertEqual(bytes(W.GUID(W.AUDIO_CLIENT)), uuid.UUID(W.AUDIO_CLIENT).bytes_le)
        self.assertEqual(ctypes.sizeof(W.GUID), 16)


SIZE = 64 * 48 * 3 // 2
"""The bytes of one picture in the screen feeder's tests: 64 by 48 pixels as NV12."""


def picture(value):
    return bytes([value]) * SIZE


def grabbing(body, *arguments):
    """The command of a Python program that stands in for ffmpeg while it grabs the screen.
    Its body finds `out`, the binary standard output, and `SIZE`."""
    head = f"import os, sys, time\nout = sys.stdout.buffer\nSIZE = {SIZE}\n"
    return [sys.executable, "-B", "-c", head + textwrap.dedent(body), *map(str, arguments)]


DELIVERS = grabbing("""
    out.write(bytes([7]) * SIZE)
    out.flush()
    time.sleep(600)
""")
SILENT = grabbing("time.sleep(600)")
AS_IT_IS = grabbing("out.write(bytes([5]) * SIZE)")
FAILS = grabbing("raise SystemExit(1)")
NO_DEVICE_BODY = """
    with open(sys.argv[1], "a") as starts:      # one letter for each start of this program
        starts.write("x")
    print("no device for this screen", file=sys.stderr)
    raise SystemExit(1)
"""
NO_DEVICE = grabbing(NO_DEVICE_BODY, os.devnull)
LOSES_THE_SCREEN = """
    with open(sys.argv[1], "a") as starts:      # one letter for each start of this program
        starts.write("x")
    out.write(bytes([os.path.getsize(sys.argv[1])]) * SIZE)
    out.flush()
    print("lost the screen", file=sys.stderr)
    raise SystemExit(1)
"""


class Pipe:
    """The encoder's end of the screen feeder's pipe. It keeps the pictures it is given without
    what the stream says of them, and is gone once `count` of them were `wanted`."""

    def __init__(self, wanted=None, count=1):
        self.wanted, self.left, self.pictures = wanted, count, []

    def write(self, data):
        if len(data) == SIZE:
            self.pictures.append(bytes(data))
        self.left -= data == self.wanted
        if not self.left:
            raise BrokenPipeError

    def flush(self):
        pass


class ScreenFeeder(unittest.TestCase):
    """The screen feeder as the supervisor starts it, with small programs where ffmpeg grabs
    the screen: on a computer where Desktop Duplication works, and before a screen that is
    still. Each test waits for what it is about, however long this computer takes for it."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.said = io.StringIO()
        # Nothing is left out of the recording.
        (self.root / "list.json").write_text('{"apps": [], "titles": []}', encoding="utf-8")
        self.enterContext(mock.patch.object(front_windows, "look", return_value=[]))
        # A test that this computer held up for a while is not a computer that slept.
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 3600.0))
        self.enterContext(mock.patch.object(W, "running", time.monotonic))
        self.locked = False
        self.enterContext(mock.patch.object(W, "session_state", lambda: (True, self.locked)))

    def feed(self, grabbing, pipe, still=None, way="ddagrab", first=False):
        """Run the screen feeder for one way of reading the screen until it ends, with the
        program `grabbing` as its grabber and `still` as the one that takes one picture.
        `first` makes it the first screen feeder of a run. Returns its exit code."""
        programs = {False: grabbing, True: still}
        with mock.patch.object(W, "own_job"), mock.patch.object(W, "in_turns"), \
                mock.patch.object(W, "display_mode", return_value=(64, 48, 0)), \
                mock.patch.object(W, "grab_command",
                                  lambda *shape, once=False: programs[once]), \
                mock.patch.object(W.sys, "stdout", mock.Mock(buffer=pipe)), \
                contextlib.redirect_stderr(self.said):
            return W.main(["screen", str(self.root), "ffmpeg.exe", "64", "48", "0", "15", way,
                           *(["first"] if first else [])])

    def test_the_pictures_of_desktop_duplication_are_written_and_repeated(self):
        pipe = Pipe(picture(7), count=3)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05):
            self.assertEqual(self.feed(DELIVERS, pipe, AS_IT_IS), 0)
        # Where the grabbing program took its time, GDI supplied a picture meanwhile. Once
        # the program delivers, only its pictures are written.
        first = pipe.pictures.index(picture(7))
        self.assertEqual((set(pipe.pictures[:first]) - {picture(5)}, pipe.pictures[first:]),
                         (set(), [picture(7)] * 3))
        self.assertEqual(self.said.getvalue(), "")

    def test_no_picture_of_a_locked_screen_is_written(self):
        self.locked = True
        pipe = Pipe(picture(7), count=3)
        self.assertEqual(self.feed(DELIVERS, pipe, AS_IT_IS), shared.LOCKED)
        self.assertEqual(pipe.pictures, [])

    def test_no_picture_is_written_once_recording_is_paused(self):
        """The recorder can hang meanwhile, as where a busy computer opens a file for it."""
        flag = self.root / "paused"
        self.enterContext(mock.patch.dict(os.environ, {shared.PAUSE_FLAG: str(flag)}))
        pipe = Pipe(picture(7), count=3)
        writes, pipe.write = pipe.write, lambda data: (flag.touch(), writes(data))[1]
        self.assertEqual(self.feed(DELIVERS, pipe), shared.PAUSED)
        self.assertEqual(pipe.pictures, [picture(7)])
        pipe.pictures.clear()
        self.assertEqual(self.feed(DELIVERS, pipe), shared.PAUSED)
        self.assertEqual(pipe.pictures, [], "nor by a feeder that begins behind the pause")

    def test_a_grabbing_program_that_ends_after_its_pictures_is_started_again(self):
        """Another desktop is in front for a while, or the graphics driver restarted."""
        pipe = Pipe(picture(2))             # the picture of the program's second start
        loses = grabbing(LOSES_THE_SCREEN, self.root / "starts")
        with mock.patch.object(shared, "LOST_SECONDS", 3600.0):
            self.assertEqual(self.feed(loses, pipe, AS_IT_IS), 0)
        self.assertEqual(pipe.pictures[-1], picture(2))
        self.assertEqual(rows(self.said), ["the screen is out of reach: lost the screen"])

    def test_a_grabbing_program_that_cannot_begin_ends_the_feeder_with_a_status_of_its_own(self):
        """As ffmpeg does where the computer has no Desktop Duplication. The first feeder
        of a run does not start it again, and does not wait for a picture as it does before
        a still screen."""
        real, started = shared.Grabber, []

        def once(command, size):
            self.assertEqual(started, [], "the grabbing program was started again")
            started.append(command)
            return real(command, size)
        for way, still in (("ddagrab", AS_IT_IS), ("gdigrab", None)):
            started.clear()
            self.said = io.StringIO()
            with self.subTest(way), mock.patch.object(shared, "Grabber", side_effect=once), \
                    mock.patch.object(shared, "LOST_SECONDS", 3600.0), \
                    mock.patch.object(shared, "UNABLE_SECONDS", 3600.0):
                self.assertEqual(self.feed(NO_DEVICE, Pipe(), still, way, first=True),
                                 W.CANNOT_GRAB)
                self.assertEqual(rows(self.said),
                                 ["the screen is out of reach: no device for this screen"])

    def test_a_feeder_that_is_not_the_first_starts_such_a_program_again(self):
        """Until the time is over that a screen may stay out of reach. How long a real program takes
        to start is the computer's to say, so that time is over here once it was started twice."""
        starts, began = self.root / "starts", time.monotonic()

        def clock():
            twice = starts.exists() and starts.stat().st_size > 1
            return began + 4 * twice        # a longer step is a computer that was asleep

        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "LOST_SECONDS", 3.0), \
                mock.patch.object(W, "feed_screen",
                                  functools.partial(shared.feed_screen, clock=clock)):
            code = self.feed(grabbing(NO_DEVICE_BODY, starts), Pipe(), FAILS)
        self.assertEqual(code, W.NO_PICTURE)
        self.assertEqual(starts.stat().st_size, 2)
        self.assertEqual(rows(self.said), ["the screen is out of reach: no device for this screen"])

    def test_a_screen_that_is_still_from_the_start_begins_with_the_picture_from_gdi(self):
        pipe = Pipe(picture(5), count=3)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.1):
            self.assertEqual(self.feed(SILENT, pipe, AS_IT_IS), 0)
        self.assertEqual((pipe.pictures, self.said.getvalue()), ([picture(5)] * 3, ""))

    def test_desktop_duplication_that_misses_a_change_of_the_screen_is_found_out(self):
        # The grabbing program stays silent while GDI shows another screen at its third look.
        looks = iter([picture(0), picture(0), picture(200)])
        pipe = Pipe()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.1), \
                mock.patch.object(shared, "AGAIN_SECONDS", 0.2), \
                mock.patch.object(shared, "one_picture", side_effect=lambda *_: next(looks)):
            self.assertEqual(self.feed(SILENT, pipe, ["look"]), W.NO_PICTURE)
        self.assertEqual(set(pipe.pictures), {picture(0)})

    def test_a_screen_of_which_no_picture_comes_in_time_ends_the_feeder_with_its_status(self):
        pipe = Pipe()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.1), \
                mock.patch.object(shared, "LOST_SECONDS", 0.3):
            self.assertEqual(self.feed(SILENT, pipe, FAILS), W.NO_PICTURE)
        self.assertEqual((pipe.pictures, self.said.getvalue()), ([], ""))


PROTOTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
FAILED = -2147023728
"""A failure as a COM method returns one: 0x80070490, "element not found"."""


class Result(ctypes._SimpleCData):
    """Stands in for ctypes.HRESULT on a system whose ctypes has none: a failure raises."""

    _type_ = "l"

    @staticmethod
    def _check_retval_(value):
        if value < 0:
            raise OSError(value, "the call failed")
        return value


class Com:
    """A COM object whose methods are Python functions, by their place in its table."""

    def __init__(self, methods):
        self.released, self.kept = 0, []
        self.table = (c_void_p * 16)()
        self.method(2, ctypes.c_ulong, (), self.release)
        for index, (types, function) in methods.items():
            self.method(index, ctypes.c_long, types, function)
        self.object = c_void_p(ctypes.addressof(self.table))
        self.address = ctypes.addressof(self.object)

    def method(self, index, result, types, function):
        entry = PROTOTYPE(result, c_void_p, *types)(lambda this, *given: function(*given))
        self.kept.append(entry)
        self.table[index] = ctypes.cast(entry, c_void_p).value

    def release(self):
        self.released += 1
        return 0

    def into(self, out):
        out[0] = self.address
        return 0


def samples(*values):
    return array.array("h", values).tobytes()


FOUND_BY = uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le + struct.pack("<I", 24)
CONTAINER = uuid.UUID("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c").bytes_le + struct.pack("<I", 2)


class Devices:
    """Stands in for the sound devices of a computer, and for the library that finds them:
    one default device per direction, or none, and another one for calls where `for_calls` has
    it. `found_by` has what found a device, by its name, and `container` the container it is in:
    each None where Windows does not say, the code of an error, or a number, as its kind and
    itself. `bluetooth` has the containers of the devices that Windows knows by Bluetooth, by what
    found them and by their names."""

    def __init__(self):
        self.default = {W.RENDER: "speakers", W.RECORD: "microphone"}
        self.for_calls = {}
        self.packets = {"speakers": [], "microphone": [], "headset": []}
        self.refusing, self.failing, self.no_enumerator = set(), set(), False
        self.starting = lambda name: None       # what happens while a device starts
        self.found_by, self.container, self.asked, self.cleared = {}, {}, [], 0
        self.bluetooth, self.stores, self.no_store = {}, [], False
        self.created, self.opened, self.objects, self.freed = [], [], [], []
        self.threads = []       # the calls that begin and end COM, each with its thread
        self.enumerator = Com({4: ((c_int, c_int, POINTER(c_void_p)), self.default_device)})

    def default_device(self, flow, role, out):
        name = self.default[flow]
        if role == W.COMMUNICATIONS:
            name = self.for_calls.get(flow, name)
        if name is None:
            return FAILED
        text, waiting, held = ctypes.create_unicode_buffer(name), self.packets[name], []

        def identity(out):
            out[0] = ctypes.addressof(text)
            return 0

        def initialize(mode, flags, duration, period, layout, session):
            self.opened.append((name, role, mode, flags, duration, ctypes.string_at(layout, 18)))
            return FAILED if name in self.refusing else 0

        def start():
            self.starting(name)
            if [one[0] for one in self.opened].count(name) == 1:
                waiting.clear()     # nothing is there from before it was opened
            return 0

        def size(out):
            out[0] = len(waiting[0][0]) // 2 if waiting else 0
            return FAILED if name in self.failing else 0

        def take(data, frames, flags, position, counter):
            packet, flag, *heard_at = waiting[0]        # the last in seconds, where a test has it
            ctypes.cast(counter, POINTER(c_uint64))[0] = round(sum(heard_at) * 10_000_000)
            held[:] = [ctypes.create_string_buffer(packet, len(packet))]
            data[0], frames[0], flags[0] = ctypes.addressof(held[0]), len(packet) // 2, flag
            return 0

        def give_back(frames):
            del waiting[0]
            return 0

        capture = Com({5: ((POINTER(c_uint32),), size), 4: ((c_uint32,), give_back),
                       3: ((POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), c_void_p,
                            c_void_p), take)})
        client = Com({3: ((c_int, c_uint32, c_int64, c_int64, c_void_p, c_void_p), initialize),
                      14: ((c_void_p, POINTER(c_void_p)), lambda iid, out: capture.into(out)),
                      10: ((), start)})

        def property_of(key, value):
            key = ctypes.string_at(key, 20)
            self.asked.append((name, key))
            said = {FOUND_BY: self.found_by.get(name, "HDAUDIO"),
                    CONTAINER: self.container.get(name)}[key]
            if isinstance(said, int):
                return said
            value = ctypes.cast(value, POINTER(W.PropVariant)).contents
            if isinstance(said, tuple):
                value.kind, value.at = said
            elif said is not None:
                text = isinstance(said, str)
                held[:] = [ctypes.create_unicode_buffer(said) if text
                           else ctypes.create_string_buffer(said, 16)]
                value.kind, value.at = 31 if text else 72, ctypes.addressof(held[0])
            return 0

        store = Com({5: ((c_void_p, c_void_p), property_of)})
        device = Com({5: ((POINTER(c_void_p),), identity),
                      4: ((c_uint32, POINTER(c_void_p)),
                          lambda way, out: FAILED if self.no_store else store.into(out)),
                      3: ((c_void_p, c_uint32, c_void_p, POINTER(c_void_p)),
                          lambda iid, context, parameters, out: client.into(out))})
        self.objects.append((text, device, client, capture))
        self.stores.append(store)
        return device.into(out)

    def given_up(self, number):
        """How often the device, the client and the capture client of one look were released."""
        return [one.released for one in self.objects[number][1:]]

    # The library that makes the enumerator and frees what it handed out.

    def CoInitializeEx(self, reserved, threads):
        self.threads.append(("begun", threading.get_ident()))
        return 0

    def CoUninitialize(self):
        self.threads.append(("ended", threading.get_ident()))

    def CoCreateInstance(self, kind, outer, context, interface, out):
        self.created.append((bytes(kind._obj), context, bytes(interface._obj)))
        if self.no_enumerator:
            return FAILED
        out._obj.value = self.enumerator.address
        return 0

    def CoTaskMemFree(self, memory):
        self.freed.append(memory.value)

    def PropVariantClear(self, value):
        self.cleared += 1
        return 0

    # The library that knows every device, and those too that are not connected at the moment.

    def CM_Get_Device_ID_List_SizeW(self, size, bus, by_bus):
        if by_bus != 1 or bus not in self.bluetooth:
            return FAILED
        size._obj.value = len("\0".join([*self.bluetooth[bus], "", ""]))
        return 0

    def CM_Get_Device_ID_ListW(self, bus, names, size, by_bus):
        names[:] = "\0".join([*self.bluetooth[bus], "", ""])
        return 0

    def CM_Locate_DevNodeW(self, node, name, also_away):
        every = [*self.bluetooth.get("BTHENUM", ()), *self.bluetooth.get("BTHLE", ())]
        node._obj.value = every.index(name)
        return 0 if also_away == 1 else FAILED

    def CM_Get_DevNode_PropertyW(self, node, key, kind, value, size, flags):
        container = [*self.bluetooth.get("BTHENUM", {}).values(),
                     *self.bluetooth.get("BTHLE", {}).values()][node.value]
        if bytes(key._obj) != CONTAINER or size._obj.value != 16 or container is None:
            return FAILED
        value.raw = container
        return 0


class Playing(list):
    """The packets of a device that plays all the time. Each is 10 ms long, is there once it is over
    by `clock`, and holds the number of its hundredth of a second, counted from one. Whoever asks
    for them has no turn for `seconds` once, just before question `at`."""

    def __init__(self, clock, seconds=0.0, at=0):
        super().__init__()
        self.clock, self.seconds, self.at = clock, seconds, at
        self.began, self.heard = clock(), 0

    def __bool__(self):
        self.at -= 1
        if not self.at:
            self.clock.sleep(self.seconds)
        while self.began + (self.heard + 1) / 100 <= self.clock():
            self.append((samples(*[self.heard + 1] * 480), 0, self.began + self.heard / 100))
            self.heard += 1
        return len(self) > 0


class Sound(unittest.TestCase):
    """The reader of WASAPI against devices that the test makes. No real device is opened."""

    def setUp(self):
        if not hasattr(ctypes, "WINFUNCTYPE"):
            for name, stand_in in (("WINFUNCTYPE", ctypes.CFUNCTYPE), ("HRESULT", Result),
                                   ("WinError", lambda code: OSError(code, "the call failed"))):
                self.enterContext(mock.patch.object(ctypes, name, stand_in, create=True))
        self.devices, self.locked = Devices(), False
        self.enterContext(mock.patch.object(W, "dll", lambda name: self.devices))
        self.enterContext(mock.patch.object(W, "running", time.monotonic))
        self.enterContext(mock.patch.object(W, "session_state", lambda: (True, self.locked)))
        enumerator = c_void_p(self.devices.enumerator.address)
        self.far = W.Side(enumerator, W.RENDER, W.CONSOLE)
        self.near = W.Side(enumerator, W.RECORD, W.COMMUNICATIONS)
        self.both = W.Outputs(enumerator)

    def test_each_side_reads_its_default_device_as_mono_at_the_recorders_rate(self):
        self.far.follow()
        self.near.follow()
        form = struct.pack("<HHIIHHH", 1, 1, 48000, 96000, 2, 16, 0)
        self.assertEqual(self.devices.opened, [
            ("speakers", W.CONSOLE, 0, 0x88020000, 50_000_000, form),       # with the loopback
            ("microphone", W.COMMUNICATIONS, 0, 0x88000000, 50_000_000, form)])
        self.devices.packets["speakers"] += [(samples(1, 2, 3), 0), (samples(4, 5), 0)]
        self.devices.packets["microphone"] += [(samples(-6), 0)]
        for side in (self.far, self.near):
            side.read()
        self.assertEqual((list(self.far.take(9)), list(self.near.take(9))),
                         ([1, 2, 3, 4, 5], [-6]))
        self.assertEqual(self.devices.packets["speakers"], [])
        self.assertEqual(len(self.devices.freed), 2)

    def test_a_packet_that_is_flagged_silent_is_silence(self):
        self.far.follow()
        self.devices.packets["speakers"] += [(samples(7, 7), 2), (samples(8), 0)]
        self.far.read()
        self.assertEqual(list(self.far.take(9)), [0, 0, 8])

    def test_a_sound_that_begins_while_nobody_reads_stands_where_it_began(self):
        """An output that plays nothing delivers nothing, not even silence. So the packets that are
        found after a hold-up need not follow each other. Windows says when it heard each."""
        def heard(*packets, until=103.0):
            """Where sound begins and how long it is, in seconds after the last look, for packets
            that are 10 ms long: when Windows heard each, and with which flag."""
            with mock.patch.object(W, "clock", lambda: 100.0):
                self.far.read()
            self.devices.packets["speakers"] += [(samples(*[5] * 480), flag, at)
                                                 for at, flag in packets]
            with mock.patch.object(W, "clock", lambda: until):
                self.far.read()
            found = [bool(value) for value in self.far.take(5 * W.RATE)]
            begins = [at for at, (before, now) in enumerate(zip([False, *found], found))
                      if now and not before]
            return [(at / W.RATE, (found[at:] + [False]).index(False) / W.RATE) for at in begins]

        self.far.follow()
        for name, packets, stands in (
                ("in the middle", [(101.0, 0), (101.01, 0), (102.5, 0)],
                 [(1.0, 0.02), (2.5, 0.01)]),
                ("all the time", [(99.99 + number / 100, 0) for number in range(300)],
                 [(0.0, 3.0)]),
                ("Windows had room for a second", [(102 + number / 100, 0)
                                                   for number in range(100)], [(2.0, 1.0)]),
                ("after a tenth", [(100.09, 0)], [(0.0, 0.01)]),
                ("when Windows is not sure", [(101.0, 4)], [(0.0, 0.01)]),
                ("later than now", [(999.0, 0)], [(3.0, 0.01)])):
            with self.subTest(name):
                self.assertEqual(heard(*packets), stands)

    def test_a_packet_whose_moment_windows_does_not_know_follows_on_the_one_before_it(self):
        """That moment can be 0. Counted from there, the silence before the next packet would be as
        long as the computer has been on for, which is gigabytes after a day."""
        self.far.follow()
        for name, packets, seconds in (
                ("the first one", [(0.0, 4), (101.0, 0)], 1.01),
                ("between two", [(100.0, 0), (0.0, 4), (100.02, 0)], 0.03),
                ("several of them", [(0.0, 4), (0.0, 4), (100.02, 0)], 0.03)):
            with self.subTest(name), mock.patch.object(W, "clock", lambda: 100.0):
                self.far.read()
                self.far.samples = array.array("h")
                self.devices.packets["speakers"] += [(samples(*[5] * 480), flag, at)
                                                     for at, flag in packets]
                with mock.patch.object(W, "clock", lambda: 102.0):
                    self.far.read()
                self.assertEqual(len(self.far.samples) / W.RATE, seconds)
                self.assertEqual(self.far.samples.count(5), 480 * len(packets))

    def test_a_hold_up_at_any_place_of_a_read_costs_no_sound(self):
        """What the devices heard meanwhile is read then, and both sides stay in their place."""
        class Clock:
            now = 100.0

            def __call__(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds

        class Until(io.BytesIO):
            def write(self, data):
                if clock() > 110:
                    raise BrokenPipeError
                return super().write(data)
        for held_up in (0.3, 0.9, 4.5):
            for at in (300, 302, 304):          # two rounds, after some two seconds
                for name in ("speakers", "microphone", "headset"):
                    clock, out = Clock(), Until()
                    with self.subTest(held_up=held_up, at=at, name=name), \
                            mock.patch.object(W, "clock", clock):
                        # The headset is there for calls alone, and nothing else plays then.
                        plays = "headset" if name == "headset" else "speakers"
                        self.devices.for_calls = {W.RENDER: plays}
                        self.devices.packets["speakers"] = []
                        for each in (plays, "microphone"):
                            self.devices.packets[each] = Playing(clock, held_up,
                                                                 at if each == name else 0)
                        self.devices.opened.clear()
                        enumerator = c_void_p(self.devices.enumerator.address)
                        W.shared.interleave(
                            [W.Outputs(enumerator), W.Side(enumerator, W.RECORD, W.COMMUNICATIONS)],
                            out, clock, clock.sleep, W.FOLLOW_SECONDS, clock, clock)
                        both = array.array("h", out.getvalue())
                        for side in (both[::2], both[1::2]):
                            hundredths = list(side[::480])
                            self.assertGreater(len(hundredths), 950)
                            self.assertEqual(hundredths, list(range(1, len(hundredths) + 1)))

    def test_another_default_device_is_followed_and_the_old_one_given_up(self):
        self.far.follow()
        self.far.follow()       # still the same device: only the second look at it is given up
        self.assertEqual((self.devices.given_up(0), self.devices.given_up(1)),
                         ([0, 0, 0], [1, 0, 0]))
        self.devices.default[W.RENDER] = "headset"
        self.far.follow()
        self.assertEqual(self.devices.given_up(0), [1, 1, 1])
        self.assertEqual([name for name, *_ in self.devices.opened], ["speakers", "headset"])
        self.devices.packets["headset"].append((samples(9), 0))
        self.far.read()
        self.assertEqual(list(self.far.take(9)), [9])

    def test_what_a_device_has_delivered_is_read_before_it_is_left(self):
        for goes_to in ("headset", None):
            with self.subTest(goes_to=goes_to):
                self.devices.default[W.RENDER] = "speakers"
                self.far.follow()
                self.devices.packets["speakers"].append((samples(7, 8), 0))
                self.devices.default[W.RENDER] = goes_to
                self.far.follow()
                self.assertEqual(list(self.far.take(9)), [7, 8])
        self.devices.default[W.RENDER], self.devices.for_calls[W.RENDER] = "speakers", "headset"
        self.both.follow()
        self.devices.packets["headset"].append((samples(5, 6), 0))
        self.devices.default[W.RENDER] = "headset"      # which the other side reads from now on
        self.both.follow()
        self.assertEqual(list(self.both.take(9)), [5, 6])

    def test_a_device_that_went_away_is_silence_until_there_is_one_again(self):
        self.near.follow()
        self.devices.default[W.RECORD] = None
        self.near.follow()
        self.assertEqual((self.near.held, self.devices.given_up(0)), ([], [1, 1, 1]))
        self.near.read()
        self.assertEqual(len(self.near.take(9)), 0)
        self.devices.default[W.RECORD] = "microphone"
        self.near.follow()
        self.assertEqual(len(self.devices.opened), 2)

    def test_a_device_that_fails_while_it_is_read_is_closed_and_opened_again(self):
        self.far.follow()
        self.devices.failing.add("speakers")
        self.far.read()
        self.assertEqual((self.far.held, self.devices.given_up(0)), ([], [1, 1, 1]))
        self.devices.failing.clear()
        self.far.follow()
        self.assertEqual(len(self.devices.opened), 2)

    def test_a_device_that_cannot_be_opened_is_named_and_tried_again(self):
        self.devices.refusing.add("speakers")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.far.follow()
        self.assertTrue(said.getvalue().startswith("sound device speakers: "), said.getvalue())
        self.assertEqual((self.far.held, self.devices.given_up(0)), ([], [1, 1, 0]))
        self.devices.refusing.clear()
        self.asked_for_two_seconds()
        self.assertEqual((len(self.far.held), len(self.devices.opened)), (3, 2))

    def asked_for_two_seconds(self):
        for _ in range(round(2 / W.FOLLOW_SECONDS)):
            self.far.follow()

    def test_a_device_that_was_refused_is_opened_no_more_often_than_every_two_seconds(self):
        """The loop of the sound waits while a device is opened, and a refusal can take a while."""
        self.devices.refusing.add("speakers")
        with contextlib.redirect_stderr(io.StringIO()):
            self.far.follow()
            for _ in range(3):
                self.asked_for_two_seconds()
        self.assertEqual(len(self.devices.opened), 1 + 3)
        self.devices.default[W.RENDER] = "headset"
        self.far.follow()
        self.assertEqual((self.devices.opened[-1][0], len(self.far.held)), ("headset", 3))
        self.devices.refusing.clear()
        self.devices.default[W.RENDER] = "speakers"
        self.far.follow()
        self.assertEqual((self.devices.opened[-1][0], len(self.far.held)), ("speakers", 3),
                         "the refusal was before another device")

    def test_the_log_has_the_same_fault_of_a_device_once(self):
        self.devices.refusing.add("speakers")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            for _ in range(3):
                self.asked_for_two_seconds()
            self.devices.refusing.clear()
            self.asked_for_two_seconds()
            self.assertEqual((said.getvalue().count("\n"), len(self.far.held)), (1, 3))
            self.devices.default[W.RENDER] = None
            self.far.follow()
            self.devices.default[W.RENDER] = "speakers"
            self.devices.refusing.add("speakers")
            self.far.follow()
        self.assertEqual(said.getvalue().count("\n"), 2, "it was opened in between")

    def played(self, **packets):
        """What the far side has of these packets of the devices."""
        for name, values in packets.items():
            self.devices.packets[name].append((samples(*values), 0))
        self.both.read()
        return list(self.both.take(9))

    def test_a_call_that_plays_on_the_output_for_calls_is_on_the_far_side(self):
        """It is another device where the person has chosen one for calls alone."""
        self.devices.for_calls[W.RENDER] = "headset"
        self.both.follow()
        self.assertEqual([one[:2] for one in self.devices.opened],
                         [("speakers", W.CONSOLE), ("headset", W.COMMUNICATIONS)])
        self.assertEqual(self.played(headset=[5, 6]), [5, 6])
        self.assertEqual(self.played(speakers=[7]), [7])
        self.assertEqual(self.played(speakers=[1, 2, 3], headset=[10, 0]), [11, 2, 3])
        self.assertEqual(self.played(speakers=[1, 2], headset=[10, 20, 30]), [11, 22, 30])

    def test_two_devices_that_play_loudly_together_do_not_run_over(self):
        self.devices.for_calls[W.RENDER] = "headset"
        self.both.follow()
        self.assertEqual(self.played(speakers=[30000, -30000, 4], headset=[30000, -30000, 5]),
                         [32767, -32768, 9])
        self.assertEqual(self.played(speakers=[-30000, 1], headset=[-30000, 1]), [-32768, 2])

    def test_an_output_that_is_the_default_for_both_is_read_once(self):
        self.both.follow()
        self.both.follow()
        self.assertEqual([one[:2] for one in self.devices.opened], [("speakers", W.CONSOLE)])
        self.assertEqual(self.played(speakers=[3, 4]), [3, 4])

    def test_the_output_for_calls_is_followed_too(self):
        self.devices.for_calls[W.RENDER] = "headset"
        self.both.follow()
        self.devices.default[W.RENDER] = "headset"
        self.both.follow()          # the headset is the default for everything now
        self.assertEqual([one[:2] for one in self.devices.opened[2:]], [("headset", W.CONSOLE)])
        self.assertEqual((self.both.calls.held, self.played(headset=[8])), ([], [8]))
        self.devices.default[W.RENDER] = "speakers"
        self.both.follow()
        self.assertEqual([one[:2] for one in self.devices.opened[3:]],
                         [("speakers", W.CONSOLE), ("headset", W.COMMUNICATIONS)])
        self.assertEqual(self.played(speakers=[1], headset=[2]), [3])

    def test_an_output_that_cannot_be_opened_is_tried_once_for_both(self):
        self.devices.refusing.add("speakers")
        with contextlib.redirect_stderr(io.StringIO()):
            self.both.follow()
        self.assertEqual([one[:2] for one in self.devices.opened], [("speakers", W.CONSOLE)])

    def test_the_far_side_is_what_plays_and_the_near_side_the_microphone_for_calls(self):
        out = io.BytesIO()
        with mock.patch.object(W.shared, "interleave") as interleave:
            self.assertEqual(W.feed_sound(out), 0)
        (far, near), to = interleave.call_args.args
        self.assertIs(interleave.call_args.kwargs["running"], W.running)
        # What another device plays or hears until then is lost, and that is to be a second at most.
        self.assertLessEqual(interleave.call_args.kwargs["follow_every"], 0.5)
        self.assertIs(to, out)
        self.assertIsInstance(near, W.Microphone)
        self.assertEqual([(side.flow, side.role) for side in (far.plays, far.calls, near)],
                         [(W.RENDER, W.CONSOLE), (W.RENDER, W.COMMUNICATIONS),
                          (W.RECORD, W.COMMUNICATIONS)])
        kind, interface = (uuid.UUID(text).bytes_le for text in W.ENUMERATOR)
        self.assertEqual(self.devices.created, [(kind, 1, interface)])
        near.follow()
        self.assertEqual(self.devices.opened[0][:2], ("microphone", W.COMMUNICATIONS))

    def feeds(self, happens, asks=0.01):
        """The exit code of a feeder for which that `happens` with its third write, and whether its
        reader was gone by then, which it is after sixty. It `asks` every so many seconds."""
        written = []

        def write(data):
            written.append(data)
            if len(written) == 3:
                happens()
            if len(written) == 60:
                raise BrokenPipeError
        with mock.patch.object(shared, "ASK_SECONDS", asks), \
                mock.patch.object(W, "running", time.monotonic):
            return W.feed_sound(mock.Mock(write=write)), len(written) == 60

    def flag(self):
        """Where the flag of a pause would be, of which the feeder is told."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        flag = Path(directory.name, "paused")
        self.enterContext(mock.patch.dict(os.environ, {shared.PAUSE_FLAG: str(flag)}))
        return flag

    def test_it_ends_by_itself_once_the_screen_is_locked(self):
        """The recorder can hang meanwhile, as where a busy computer opens a file for it."""
        self.assertEqual(self.feeds(lambda: setattr(self, "locked", True)),
                         (shared.LOCKED, False))

    def test_it_does_so_once_recording_is_paused(self):
        """Whatever the flag says: the recorder judges that, and starts no feeder before it has
        removed the flag of a pause that is over."""
        for says in ("", "a deletion"):
            with self.subTest(says):
                flag = self.flag()
                self.assertEqual(self.feeds(lambda: flag.write_text(says, encoding="utf-8")),
                                 (shared.PAUSED, False))

    def test_behind_a_lock_or_a_pause_it_opens_no_device(self):
        """A pass of the recorder that has looked before either came starts one."""
        self.locked, flag = True, self.flag()
        self.assertEqual(self.feeds(self.fail, asks=3600), (shared.LOCKED, False))
        self.locked = False
        flag.touch()
        self.assertEqual(self.feeds(self.fail, asks=3600), (shared.PAUSED, False))
        self.assertEqual(self.devices.opened, [])

    def test_without_the_word_of_a_recorder_it_asks_for_the_lock_alone(self):
        flag = self.flag()
        del os.environ[shared.PAUSE_FLAG]
        self.assertEqual(self.feeds(flag.touch), (0, True))

    def test_without_the_list_of_devices_the_sound_feeder_fails(self):
        self.devices.no_enumerator = True
        with self.assertRaises(OSError):
            W.feed_sound(io.BytesIO())


class AHeadset(unittest.TestCase):
    """A microphone that comes over Bluetooth is open only while another program listens
    (`calls.Headset`), because headphones play music like a telephone while it is open."""

    def setUp(self):
        Sound.setUp(self)
        self.devices.found_by["microphone"] = "BTHHFENUM"
        self.t = 100.0
        self.enterContext(mock.patch.object(W, "running", lambda: self.t))
        self.near = self.microphone()

    def microphone(self, asked=True):
        return W.Microphone(c_void_p(self.devices.enumerator.address), asked)

    def after(self, seconds, *listening):
        """Whether the microphone is open so many seconds later, where the last look finds these
        programs then. Without any the last one found nobody, and with None none was made."""
        self.t += seconds
        if listening != (None,):
            self.near.others = set(listening), self.t
        self.near.follow()
        return bool(self.near.held)

    def wireless(self):
        """Whether the default microphone comes over Bluetooth."""
        device, _ = self.near.default()
        self.addCleanup(W.release, device)
        return W.over_bluetooth(device)

    def test_a_device_that_bluetooth_has_found_comes_over_bluetooth(self):
        for found_by, wireless in (("BTHHFENUM", True), ("BTHENUM", True), ("bthledevice", True),
                                   ("HDAUDIO", False), ("USB", False), ("", False), (None, False),
                                   ((19, 5), False), (FAILED, False)):
            with self.subTest(found_by=found_by):
                self.devices.found_by["microphone"] = found_by
                self.assertIs(self.wireless(), wireless)
        for given_back in (self.devices.cleared,
                           sum(store.released for store in self.devices.stores)):
            self.assertEqual(given_back, len(self.devices.asked), "all that Windows hands out")
        self.devices.no_store = True
        self.assertFalse(self.wireless())

    def test_so_does_one_that_belongs_to_a_bluetooth_device(self):
        """Where the computer's own sound chip speaks with the headphones, the driver of that chip
        has found their microphone. The container says that it is a part of them."""
        headphones, buds, camera = (bytes([number] * 16) for number in (1, 2, 3))
        computer = uuid.UUID("00000000-0000-0000-ffff-ffffffffffff").bytes_le
        self.devices.found_by["microphone"] = "INTELAUDIO"
        self.devices.container["microphone"] = headphones
        self.assertFalse(self.wireless(), "this computer knows no Bluetooth device")
        self.devices.bluetooth = {
            "BTHENUM": {"BTHENUM\\DEV_1": None, "BTHENUM\\DEV_2": headphones,
                        "BTHENUM\\RADIO": computer, "BTHENUM\\NONE": bytes(16)},
            "BTHLE": {"BTHLE\\DEV_3": buds}}
        for container, wireless in ((headphones, True), (buds, True), (camera, False),
                                    (computer, False), (bytes(16), False), (None, False),
                                    (FAILED, False)):
            with self.subTest(container=container):
                self.devices.container["microphone"] = container
                self.assertIs(self.wireless(), wireless)

    def test_it_is_open_while_another_program_listens_and_for_ten_seconds_more(self):
        self.assertEqual([self.after(0), self.after(3600)], [False, False])
        self.assertEqual([self.after(2, "teams"), self.after(60, "teams")], [True, True])
        self.assertEqual([self.after(9.5), self.after(0.5)], [True, False])
        self.assertEqual(self.near.id, "")
        self.assertEqual([self.after(2, "zoom"), self.after(2, "zoom")], [True, True])
        self.assertEqual(len(self.devices.opened), 2)
        self.assertEqual(len(self.devices.asked), 1, "Windows is asked once for each device")

    def test_what_it_has_delivered_is_read_before_it_is_closed(self):
        self.after(0, "teams")
        self.devices.packets["microphone"].append((samples(5, 6), 0))
        self.assertFalse(self.after(10))
        self.assertEqual(list(self.near.take(9)), [5, 6])

    def test_it_is_open_where_nobody_can_tell_who_listens(self):
        """No look was made for twenty seconds, or nobody looks at all. Before the first look it is
        closed, or the headphones would change over at the beginning of each recording."""
        self.assertEqual([self.after(0, None), self.after(19.5, None), self.after(0.5, None)],
                         [False, False, True])
        self.assertFalse(self.near.for_calls)
        self.near = self.microphone(asked=False)
        self.assertTrue(self.after(0, None))

    def test_any_other_microphone_is_open_all_the_time(self):
        for found_by in ("HDAUDIO", "USB", None, FAILED):
            with self.subTest(found_by=found_by):
                self.devices.found_by["microphone"] = found_by
                self.near = self.microphone()
                self.assertEqual([self.after(0), self.after(3600)], [True, True])
                self.assertFalse(self.near.for_calls)

    def test_it_says_that_it_is_open_for_calls_alone_whether_it_is_open_or_not(self):
        self.after(0)
        self.assertTrue(self.near.for_calls)
        self.after(0, "teams")
        self.assertTrue(self.near.for_calls)
        for default in ("headset", None):       # another one with a cable, and none
            with self.subTest(default=default):
                self.devices.default[W.RECORD] = "microphone"
                self.after(0)
                self.assertTrue(self.near.for_calls)
                self.devices.default[W.RECORD] = default
                self.after(0)
                self.assertFalse(self.near.for_calls)

    def test_only_the_microphone_is_closed(self):
        """What the headphones play is read all the time: that changes nothing in them."""
        self.devices.found_by["speakers"] = "BTHENUM"
        self.both.follow()
        self.assertEqual(len(self.both.plays.held), 3)


RECORDER = r"""
import signal, subprocess, sys, time
from jobos.client.recorder import windows


class Writer:
    proc = feeder = None
    encoders = []

    def stop(self):
        pass

ring, state = sys.argv[1:3]
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
capture = windows.Capture({"root": ring, "state_dir": state, "pause_path": state + "/paused"},
                          (Writer(), Writer()), None)
if len(sys.argv) > 3:
    beat = ("import sys, time\nfor _ in range(600):\n"
            "    open(sys.argv[1], 'a').write('x')\n    time.sleep(0.05)\n")
    subprocess.Popen([sys.executable, "-B", "-c", beat, sys.argv[3]])
print("ready", flush=True)
while True:
    time.sleep(0.1)
"""


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class OnWindows(unittest.TestCase):
    """The real kernel, under the names of rings of the test's own, so that a recorder which
    runs in this session is neither found nor stopped."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.ring = self.root / "ring"

    def test_the_seconds_in_which_the_computer_has_run_go_on_with_the_clock(self):
        """How they stand still in a sleep no test can tell."""
        ran, began = W.running(), time.perf_counter()
        time.sleep(0.3)
        self.assertAlmostEqual(W.running() - ran, time.perf_counter() - began, delta=0.05)
        self.assertLess(ran, 86400 * 365)

    def test_a_program_goes_from_one_priority_to_the_other_and_back(self):
        """By the word of the kernel, here within a second."""
        program = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(60)"])
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        ask, seen = W.function("kernel32", "GetPriorityClass", c_uint32, c_void_p), []
        for name, value in (("TURN_SECONDS", 0.25), ("EVERY_SECONDS", 1.0)):
            self.enterContext(mock.patch.object(W, name, value))
        over = W.in_turns(lambda: [program])
        self.addCleanup(over.set)
        for _ in range(1000):
            found = ask(program._handle)
            if seen[-1:] != [found]:
                seen.append(found)
            if len(seen) > 4:
                break
            time.sleep(0.01)
        self.assertEqual(set(seen[-4:]), {W.NORMAL, W.BELOW_NORMAL})

    def start(self, *more, ready=True, ring=None):
        """A process that is the recorder of `ring` as far as Windows can tell. It records
        nothing."""
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", RECORDER, str(ring or self.ring), str(self.root),
             *more],
            env=recorder.helper_environment(dict(os.environ)), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)

        def end():
            if child.poll() is None:
                child.kill()
            return child.communicate()[1]
        self.addCleanup(end)
        if ready and child.stdout.readline().strip() != "ready":
            self.fail(f"the recorder did not start: {end()}")
        return child

    def test_one_recorder_runs_for_a_ring_and_stops_when_asked(self):
        self.assertFalse(W.request_stop(self.ring))
        first = self.start()
        second = self.start(ready=False)
        self.assertEqual(second.wait(60), 1)
        self.assertIn("a recorder already runs on this computer", second.stderr.read())
        self.assertIsNone(first.poll())
        self.assertTrue(W.request_stop(self.ring))
        self.assertEqual(first.wait(60), 0)
        for _ in range(100):
            if not W.request_stop(self.ring):
                break
            time.sleep(0.1)
        self.assertFalse(W.request_stop(self.ring))
        self.start()

    def test_the_recorder_of_another_ring_runs_beside_it_and_is_not_stopped_with_it(self):
        other = self.root / "other" / "ring"
        first, second = self.start(), self.start(ring=other)
        self.assertTrue(W.request_stop(self.ring))
        self.assertEqual(first.wait(60), 0)
        time.sleep(1)
        self.assertIsNone(second.poll(), "the recorder of the other ring still runs")
        self.assertTrue(W.request_stop(other))
        self.assertEqual(second.wait(60), 0)

    def test_the_programs_a_recorder_started_end_with_it(self):
        beat = self.root / "beat"
        child = self.start(str(beat))

        def grows():
            before = beat.stat().st_size if beat.exists() else 0
            time.sleep(1)
            return beat.exists() and beat.stat().st_size > before
        for _ in range(30):
            if grows():
                break
        self.assertTrue(grows(), "the started program never ran")
        child.kill()
        child.wait(60)
        time.sleep(1)
        self.assertFalse(grows())

    def test_windows_answers_about_the_session_the_screen_and_the_microphone(self):
        present, locked = W.session_state()
        self.assertIs(present, True)
        self.assertIsInstance(locked, bool)
        mode = W.display_mode()
        self.assertEqual([type(number) for number in mode], [int, int, int])
        self.assertIn(mode[2], (0, 1, 2, 3))
        self.assertIsInstance(W.microphone_allowed(), bool)


if __name__ == "__main__":
    unittest.main()
