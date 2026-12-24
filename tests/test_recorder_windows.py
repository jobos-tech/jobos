"""Capture on Windows, as far as another system can run it.

What only Windows answers (the session, the screen, the microphone switch, its kernel) is
replaced, and writers stand in for the supervisor's. The tests at the end run on Windows alone
and use the real kernel; none of them reads the screen or the sound.
"""

import ctypes
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from jobos.client import recorder
from jobos.client.recorder import shared
from jobos.client.recorder import windows as W

FFMPEG = shutil.which("ffmpeg")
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

    def start(self):
        self.proc, self.feeder, self.started_at = Process(), Process(), time.time()

    def stop(self):
        self.proc = self.feeder = None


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
        self.own_job = mock.Mock()
        self.hidden_window = mock.Mock(side_effect=lambda answer: self.windowed.set())
        for name, stand_in in (
                ("function", self.system), ("own_job", self.own_job),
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
        self.assertEqual(self.video.command,
                         [*program, "screen", "ffmpeg.exe", "1920", "1080", "0", "15", "ddagrab"])
        self.assertEqual(self.audio.command, [*program, "sound"])
        arguments = " ".join(self.video.arguments)
        self.assertIn("-f rawvideo -pix_fmt nv12 -video_size 1920x1080 -framerate 15", arguments)
        self.assertIn("-c:v h264_qsv -global_quality 28", arguments)
        self.assertIn("expr:gte(t,n_forced*2)", arguments)
        self.assertEqual((self.video.encoder, self.capture.audio_maps),
                         ("h264_qsv", ("[far]", "[near]")))
        self.assertEqual(
            (report["gate"], report["session_type"], report["consent"], report["grabber"]),
            ("recording", "windows", "not_needed", "ddagrab"))
        self.assertEqual(shared.read(self.capture.status), report)

    def test_every_segment_has_feeders_of_its_own(self):
        self.assertEqual(self.capture.lasting, ())

    def test_another_shape_of_the_screen_is_in_the_next_feeders_command(self):
        self.assertEqual(self.capture.signal(None), "1920x1080")
        self.tick()
        self.mode = (1081, 1921, 1)
        self.video.feeder.code = 0          # as the screen feeder ends when the shape changes
        self.tick()
        self.assertEqual(self.video.command[-6:-1], ["ffmpeg.exe", "1081", "1921", "1", "15"])
        self.assertIn("-video_size 1080x1920", " ".join(self.video.arguments))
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
        self.microphone = True
        self.assertEqual(self.tick()["error"], "")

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

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_ffmpeg_takes_the_feeders_pictures_with_the_writers_arguments(self):
        self.mode, self.encoding = (65, 49, 0), set()
        self.tick()
        luma, chroma = 64 * 48, 64 * 48 // 2
        pictures = b"".join(bytes([40 * n]) * luma + bytes([128]) * chroma for n in range(1, 6))
        target = self.root / "v.mkv"
        made = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
             *self.video.arguments, "-f", "matroska", str(target)],
            input=pictures, capture_output=True, timeout=120)
        self.assertEqual((made.returncode, made.stderr), (0, b""))
        back = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(target),
             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "nv12", "-"],
            capture_output=True, timeout=120)
        self.assertEqual((back.returncode, len(back.stdout)), (0, len(pictures)))


class OneRecorder(WithCapture):
    """The names a recorder takes, with the kernel replaced."""

    def setUp(self):
        super().setUp()
        self.started = list(self.system.calls)
        self.system.calls.clear()

    def test_a_recorder_is_told_first_of_the_sessions_end_and_gives_way_to_other_work(self):
        self.claimed.assert_called_once_with()
        self.own_job.assert_called_once_with()
        self.assertTrue(self.windowed.wait(30))
        self.hidden_window.assert_called_once_with(self.capture.session_message)
        self.assertIn(("SetProcessShutdownParameters", (0x3FF, 0)), self.started)
        self.assertIn(("SetPriorityClass", (1, 0x4000)), self.started)

    def test_a_recorder_takes_the_name_of_its_session_and_stops_when_asked(self):
        asked, stopped = threading.Event(), threading.Event()
        # A watcher that nobody asks waits for good, as it does in a recorder.
        self.system.answers["WaitForSingleObject"] = lambda event, how_long: asked.wait()
        self.system.answers["CreateEventW"] = 55
        with mock.patch.object(W, "last_error", return_value=0), \
                mock.patch.object(self.capture, "stop", stopped.set):
            self.capture.claim()
            self.assertEqual(self.system.called("CreateMutexW"),
                             [(None, 1, "Local\\JobOS-recorder")])
            self.assertEqual(self.system.called("CreateEventW"),
                             [(None, 1, 0, "Local\\JobOS-recorder-stop")])
            self.assertFalse(stopped.wait(0.05))
            asked.set()
            self.assertTrue(stopped.wait(30))
        self.assertEqual(self.system.called("WaitForSingleObject"), [(55, 0xFFFFFFFF)])

    def test_a_second_recorder_in_the_session_does_not_start(self):
        with mock.patch.object(W, "last_error", return_value=183), \
                self.assertRaises(SystemExit) as refused:
            self.capture.claim()
        self.assertIn("Another JobOS recorder", str(refused.exception))
        self.assertEqual(self.system.called("CreateEventW"), [])

    def test_asking_a_recorder_to_stop_sets_its_event(self):
        self.system.answers["OpenEventW"] = 77
        with mock.patch.object(W, "WINDOWS", True):
            self.assertTrue(W.request_stop())
        self.assertEqual(self.system.calls, [
            ("OpenEventW", (0x0002, 0, "Local\\JobOS-recorder-stop")),
            ("SetEvent", (77,)), ("CloseHandle", (77,))])

    def test_there_is_nobody_to_ask_where_no_recorder_runs(self):
        self.system.answers["OpenEventW"] = None
        with mock.patch.object(W, "WINDOWS", True):
            self.assertFalse(W.request_stop())
        self.assertEqual([name for name, _ in self.system.calls], ["OpenEventW"])
        with mock.patch.object(W, "WINDOWS", False):
            self.assertFalse(W.request_stop())
        self.assertEqual(len(self.system.calls), 1)

    def test_the_names_are_those_of_the_session_and_need_no_privilege(self):
        for name in (W.RUNNING, W.STOP):
            self.assertTrue(name.startswith("Local\\"), name)
        self.assertNotEqual(W.RUNNING, W.STOP)


class Feeders(unittest.TestCase):
    def run_main(self, *argv):
        """`main` with its feeders replaced; what they were given."""
        out = mock.Mock()
        with mock.patch.object(W, "own_job") as own_job, \
                mock.patch.object(W, "feed_screen", return_value=0) as screen, \
                mock.patch.object(W, "feed_sound", return_value=0) as sound, \
                mock.patch.object(W.sys, "stdout", mock.Mock(buffer=out)), \
                mock.patch.object(W.sys, "stderr", mock.Mock()):
            code = W.main(argv)
        return code, own_job, screen, sound, out

    def test_the_screen_feeder_grabs_changes_and_takes_the_first_picture_from_gdi(self):
        code, own_job, screen, _, out = self.run_main(
            "screen", "ffmpeg.exe", "1081", "1921", "1", "15", "ddagrab")
        self.assertEqual(code, 0)
        own_job.assert_called_once_with()
        command, size, to, still, same_screen = screen.call_args.args
        self.assertEqual(command, W.grab_command("ffmpeg.exe", 1081, 1921, 1, 15, "ddagrab"))
        self.assertEqual(still,
                         W.grab_command("ffmpeg.exe", 1081, 1921, 1, 15, "gdigrab", once=True))
        self.assertEqual((size, to), (1080 * 1920 * 3 // 2, out))
        with mock.patch.object(W, "display_mode", return_value=(1081, 1921, 1)):
            self.assertTrue(same_screen())
        with mock.patch.object(W, "display_mode", return_value=(1921, 1081, 0)):
            self.assertFalse(same_screen())

    def test_gdi_as_the_grabber_needs_no_second_look(self):
        _, _, screen, _, _ = self.run_main(
            "screen", "ffmpeg.exe", "1920", "1080", "0", "15", "gdigrab")
        command, _, _, still, _ = screen.call_args.args
        self.assertEqual(command, W.grab_command("ffmpeg.exe", 1920, 1080, 0, 15, "gdigrab"))
        self.assertIsNone(still)

    def test_the_sound_feeder_writes_to_the_standard_output(self):
        code, own_job, screen, sound, out = self.run_main("sound")
        self.assertEqual(code, 0)
        own_job.assert_called_once_with()
        sound.assert_called_once_with(out)
        screen.assert_not_called()

    def test_other_arguments_are_refused_before_anything_is_done(self):
        for argv in ((), ("paint",), ("sound", "loud"), ("screen", "ffmpeg.exe"),
                     ("screen", "ffmpeg.exe", "wide", "1080", "0", "15", "ddagrab")):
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
        self.assertIn("screen FFMPEG WIDTH HEIGHT TURN FPS GRABBER", done.stderr)

    def test_the_structures_have_the_layout_windows_reads(self):
        form = W.WaveFormat(1, 1, W.RATE, W.RATE * 2, 2, 16, 0)
        self.assertEqual(bytes(form), struct.pack("<HHIIHHH", 1, 1, 48000, 96000, 2, 16, 0))
        self.assertEqual(bytes(W.GUID(W.AUDIO_CLIENT)), uuid.UUID(W.AUDIO_CLIENT).bytes_le)
        self.assertEqual(ctypes.sizeof(W.GUID), 16)


RECORDER = r"""
import signal, subprocess, sys, time
from jobos.client.recorder import windows

class Writer:
    proc = feeder = None

    def stop(self):
        pass

windows.RUNNING, windows.STOP, state = sys.argv[1:4]
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
capture = windows.Capture({"state_dir": state, "pause_path": state + "/paused"},
                          (Writer(), Writer()), None)
if len(sys.argv) > 4:
    beat = ("import sys, time\nfor _ in range(600):\n"
            "    open(sys.argv[1], 'a').write('x')\n    time.sleep(0.05)\n")
    subprocess.Popen([sys.executable, "-B", "-c", beat, sys.argv[4]])
print("ready", flush=True)
while True:
    time.sleep(0.1)
"""


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class OnWindows(unittest.TestCase):
    """The real kernel, under names of the test's own, so that a recorder which runs in this
    session is neither found nor stopped."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        name = f"Local\\JobOS-test-{uuid.uuid4().hex}"
        self.names = (name, name + "-stop")
        self.enterContext(mock.patch.object(W, "RUNNING", self.names[0]))
        self.enterContext(mock.patch.object(W, "STOP", self.names[1]))

    def start(self, *more, ready=True):
        """A process that is a recorder as far as Windows can tell. It records nothing."""
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", RECORDER, *self.names, str(self.root), *more],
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

    def test_one_recorder_runs_in_a_session_and_stops_when_asked(self):
        self.assertFalse(W.request_stop())
        first = self.start()
        second = self.start(ready=False)
        self.assertEqual(second.wait(60), 1)
        self.assertIn("Another JobOS recorder", second.stderr.read())
        self.assertIsNone(first.poll())
        self.assertTrue(W.request_stop())
        self.assertEqual(first.wait(60), 0)
        for _ in range(100):
            if not W.request_stop():
                break
            time.sleep(0.1)
        self.assertFalse(W.request_stop())
        self.start()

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
