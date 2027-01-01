"""The macOS capture module, as far as any system can run it.

What only macOS answers (the session, the screen, what the person has allowed) is replaced. The
test plays the supervisor's side of the seam, and a shell script stands in for the helper
application. The last class asks a real Mac.
"""

from __future__ import annotations

import array
import contextlib
import io
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.client import recorder
from jobos.client.recorder import macos, shared, supervisor

HELPER = Path(__file__).resolve().parents[1] / "jobos" / "client" / "recorder" / "macos_app"

with_a_shell = unittest.skipUnless(os.name == "posix",
                                   "a shell script stands in for the application")


class Process:
    """A process that the supervisor started. It runs until the test gives it an exit code."""

    def __init__(self, command):
        self.args, self.code = command, None

    def poll(self):
        return self.code


class Writer:
    """What a capture module uses of one of the supervisor's writers: its name, its two
    processes, when it was started, and stop() with the reason for it."""

    def __init__(self, name):
        self.name, self.proc, self.feeder, self.started_at = name, None, None, 0.0
        self.encoder = None

    def stop(self, why="", others=()):
        for writer in (self, *others):
            writer.proc = writer.feeder = None
            writer.ended = why


class Until(io.BytesIO):
    """A reader that goes away after `limit` bytes."""

    def __init__(self, limit):
        super().__init__()
        self.limit = limit

    def write(self, data):
        if self.tell() >= self.limit:
            raise BrokenPipeError
        return super().write(data)


MAIN_SCREEN = macos.main_screen


class Supervised(unittest.TestCase):
    """The module's Capture, with the supervisor's writers and one pass of its loop played here."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paired = self.root / "paired"
        self.paired.touch()
        # The program of the helper application, where the settings say it is.
        self.app = str(self.root / "JobOS")
        Path(self.app).touch()
        self.cfg = {"state_dir": str(self.root / "state"), "pause_path": str(self.root / "paused"),
                    "bound_path": str(self.paired), "python": "python3", "app": self.app,
                    "fps": 15, "gop_seconds": 2}
        self.video, self.audio = self.writers = Writer("video"), Writer("audio")
        self.capture = macos.Capture(self.cfg, self.writers, None)
        self.session = (True, False)
        self.display = (1, 1920, 1080, 1.0)
        self.allows = {"screen": True, "microphone": "granted"}
        self.now, self.wall, self.asked = 1000.0, 5000.0, 0
        self.started, self.segments = [], []

        def state(command, **_):
            self.assertEqual(command, [self.app, "state"])
            self.asked += 1
            return types.SimpleNamespace(stdout=json.dumps(self.allows).encode())

        self.enterContext(mock.patch.object(macos, "session_state", lambda: self.session))
        self.enterContext(mock.patch.object(macos, "main_screen", lambda: self.display))
        self.enterContext(mock.patch.object(macos, "clock", lambda: self.now))
        self.enterContext(mock.patch.object(macos.subprocess, "run", state))

    def tick(self):
        """One pass of a supervisor, as far as the capture module has a part in it."""
        screen = self.capture.signal(None)
        for writer in self.writers:
            if writer.feeder is not None and writer.feeder.poll() is not None:
                self.capture.feeder_exit(writer.feeder.poll(), writer.name)
                writer.stop()
            if screen and writer.proc is None:
                self.start(writer)
        report = self.capture.report(self.segments)
        self.capture.write_status(report)
        self.assertEqual(shared.read(self.capture.status), report)
        return report

    def start(self, writer):
        if writer.name == "video":
            writer.encoder, arguments = self.capture.video_arguments()
        else:
            arguments = self.capture.audio_inputs()
            for side in self.capture.audio_maps:
                arguments += ["-map", side]
        writer.feeder = Process(self.capture.feeder_command(writer.name))
        writer.proc = Process(arguments)
        writer.started_at = self.wall
        self.started += [writer.feeder, writer.proc]

    def test_the_application_gives_the_pictures_and_the_sound(self):
        self.display = (1, 1512, 982, 2.0)
        report = self.tick()
        screen, picture, sound, tracks = (process.args for process in self.started)
        feeder = ["python3", "-B", "-m", "jobos.client.recorder.macos"]
        self.assertEqual(screen, feeder + ["screen", self.app, "2560", "1662", "15"])
        picture = " ".join(picture)
        self.assertIn("-pix_fmt nv12 -video_size 2560x1662 -framerate 15", picture)
        self.assertIn("-c:v h264_videotoolbox -allow_sw 1", picture)
        self.assertIn("expr:gte(t,n_forced*2)", picture)
        self.assertEqual(sound, feeder + ["sound", self.app])
        self.assertIn("-ac 2 -i -", " ".join(tracks))
        self.assertEqual(tracks[-4:], ["-map", "[far]", "-map", "[near]"])
        self.assertEqual(
            (report["gate"], report["session_type"], report["consent"], report["grabber"]),
            ("recording", "macos", "granted", "screencapturekit"))
        self.assertEqual(self.video.encoder, "h264_videotoolbox")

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
        pause = Path(self.cfg["pause_path"])
        for gate, enter in ("paused", pause.touch), ("unbound", self.paired.unlink):
            with self.subTest(gate):
                enter()
                self.assertEqual(self.tick()["gate"], gate)
                with mock.patch.object(self.capture, "login", side_effect=AssertionError):
                    self.assertFalse(self.capture.changed())

    def test_both_streams_last_and_ffmpeg_studies_neither_before_it_names_their_files(self):
        self.tick()
        self.assertEqual(self.capture.lasting, ("video", "audio"))
        self.assertEqual(self.capture.video_arguments()[1][:6],
                         ["-analyzeduration", "0", "-probesize", "32", "-f", "rawvideo"])
        self.assertEqual(self.capture.audio_inputs()[:6],
                         ["-analyzeduration", "0", "-probesize", "32", "-f", "s16le"])

    def test_a_recording_has_a_pixel_per_point_and_fits_the_encoder(self):
        for screen, size in (((1920, 1080, 1.0), (1920, 1080)), ((2560, 1440, 2.0), (2560, 1440)),
                             ((1710, 1107, 2.0), (2560, 1656)), ((5120, 1440, 1.0), (4096, 1152)),
                             ((1440, 2560, 1.0), (1296, 2304))):
            self.assertEqual(macos.recorded_size(*screen), size)

    def test_a_screen_that_was_plugged_in_later_is_recorded_once_it_is_the_main_one(self):
        """The monitor on a desk, beside a MacBook whose lid is closed. macOS does not tell the
        recorder the mode of a screen that was not there when the recorder first asked for one, and
        tells it to a new process (seen on macOS 27.2)."""
        main, wide, high = 1, 1920, 1080
        answers = {"CGMainDisplayID": lambda: main,
                   "CGDisplayPixelsWide": lambda screen: wide,
                   "CGDisplayPixelsHigh": lambda screen: high,
                   "CGDisplayCopyDisplayMode": lambda screen: 100 if screen == 1 else None,
                   "CGDisplayModeGetWidth": lambda mode: 1920,
                   "CGDisplayModeGetPixelWidth": lambda mode: 1920,
                   "CGDisplayModeRelease": lambda mode: None}

        def core_graphics(library, name, *types_):
            if name not in answers:
                raise OSError(f"{library} is asked for {name}")
            return answers[name]

        state = macos.subprocess.run

        def new_process(command, **how):
            return state(command, **how) if command[0] == self.app else types.SimpleNamespace(
                stdout=b"2.0\n")

        with mock.patch.object(macos, "main_screen", MAIN_SCREEN), \
                mock.patch.object(macos, "function", core_graphics), \
                mock.patch.object(macos.subprocess, "run", new_process):
            self.assertEqual(self.tick()["gate"], "recording")
            self.assertEqual(self.capture.screen(), "1920x1080")
            main, wide, high = 7, 1512, 982
            self.assertEqual(self.tick()["gate"], "recording")
            self.assertEqual(self.capture.screen(), "2560x1662")

    def test_without_a_setting_the_application_is_the_one_that_is_found(self):
        del self.cfg["app"]
        own, of_the_mac = self.root / "home" / "Applications", self.root / "Applications"
        program = of_the_mac / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.touch()
        with mock.patch.object(macos, "app_dirs", lambda: (own, of_the_mac)):
            capture = macos.Capture(self.cfg, self.writers, None)
        self.assertEqual(capture.feeder_command("audio")[-2:], ["sound", str(program)])

    def test_nothing_is_recorded_until_macos_allows_the_screen(self):
        self.allows["screen"] = False
        report = self.tick()
        self.assertEqual((report["gate"], report["consent"], self.started),
                         ("consent_needed", "needed", []))
        self.allows["screen"] = True
        self.assertEqual(self.tick()["gate"], "consent_needed")     # asked every five seconds
        self.now += 5
        self.assertEqual(self.tick()["gate"], "recording")

    def test_a_computer_that_is_not_paired_says_whether_the_screen_is_allowed(self):
        self.paired.unlink()
        report = self.tick()
        self.assertEqual((report["gate"], report["consent"]), ("unbound", "granted"))

    def test_a_mac_that_is_locked_says_whether_the_screen_is_allowed(self):
        self.session = (True, True)
        for allows, consent in ((False, "needed"), (True, "granted")):
            self.allows["screen"] = allows
            self.now += 5
            report = self.tick()
            self.assertEqual((report["gate"], report["consent"]), ("locked", consent))

    def test_without_the_microphone_the_rest_is_recorded_and_the_status_says_so(self):
        self.allows["microphone"] = "denied"
        report = self.tick()
        self.assertEqual(report["gate"], "recording")
        self.assertIn("Microphone", report["error"])
        self.assertEqual(report["allowed"], {"microphone": "denied"})
        self.allows["microphone"] = "granted"
        self.now += 5
        report = self.tick()
        self.assertEqual((report["error"], report["allowed"]), ("", {"microphone": "granted"}))

    def test_a_writer_that_ended_at_a_lock_or_a_pause_has_not_failed(self):
        """The log names it where the next one starts, as after a pass that has seen it."""
        for code, why in ((shared.LOCKED, "recording was not allowed (locked)"),
                          (shared.PAUSED, "recording was not allowed (paused)"), (1, None)):
            for writer in self.writers:
                with self.subTest(code=code, writer=writer.name):
                    writer.ended = None
                    self.capture.feeder_exit(code, writer.name)
                    self.assertEqual(writer.ended, why)

    def test_the_feeder_is_told_where_the_flag_of_a_pause_is(self):
        env = {}
        self.capture.set_environment(env)
        self.assertEqual(env[shared.PAUSE_FLAG], self.cfg["pause_path"])

    def test_a_stop_in_the_menu_bar_is_a_pause_but_a_lock_is_not(self):
        paused = self.root / "paused"
        for session, pause in (((True, True), False), ((True, False), True)):
            self.tick()
            self.video.feeder.code = macos.STOPPED
            self.session = session
            self.tick()
            self.assertEqual(paused.exists(), pause)
            self.session = (True, False)
        self.assertEqual(self.tick()["gate"], "paused")
        # The stream can also end between the supervisor's look at the lock and its look at
        # the feeder.
        paused.unlink()
        self.session = (True, True)
        self.capture.feeder_exit(macos.STOPPED, "video")
        self.assertFalse(paused.exists())

    def test_a_permission_that_was_taken_back_is_noticed_when_the_stream_ends(self):
        self.tick()
        self.assertEqual(self.asked, 1)
        self.allows["screen"] = False
        self.now += 1
        self.assertEqual(self.tick()["gate"], "recording")          # asked once a minute
        self.video.feeder.code = macos.REFUSED
        self.tick()
        self.assertEqual(self.tick()["gate"], "consent_needed")

    def test_another_size_of_the_screen_starts_another_file(self):
        self.tick()
        self.display = (1, 1280, 720, 1.0)
        self.assertEqual(self.capture.signal(None), "1280x720")
        self.assertIn("-video_size 1280x720", " ".join(self.capture.video_arguments()[1]))
        self.assertEqual(self.capture.feeder_command("video")[-3:], ["1280", "720", "15"])

    def test_a_stream_without_a_picture_is_an_error_until_the_next_one_writes(self):
        self.tick()
        self.video.feeder.code = shared.NO_PICTURE
        self.segments = [("v-old.mkv", 10, self.wall - 60)]
        self.wall += 5
        self.assertIn("no picture", self.tick()["error"])           # and the writer starts again
        self.assertEqual(self.video.started_at, self.wall)
        self.assertIn("no picture", self.tick()["error"])
        self.segments.append(("v-new.mkv", 10, self.wall + 1))
        self.assertEqual(self.tick()["error"], "")


APP_DIRS = macos.app_dirs


class WhereTheApplicationIs(unittest.TestCase):
    """The program of the helper application: where the settings say, in the Applications
    directory of the account, or in that of the Mac. Both directories are the test's here."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.own = self.root / "home" / "Applications"
        self.of_the_mac = self.root / "Applications"
        self.enterContext(mock.patch.object(macos, "app_dirs",
                                            lambda: (self.own, self.of_the_mac)))
        self.named = self.root / "elsewhere" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.cfg = {"app": str(self.named)}

    def program(self, directory):
        return directory / "JobOS.app" / "Contents" / "MacOS" / "JobOS"

    def build(self, *programs):
        for program in programs:
            program.parent.mkdir(parents=True)
            program.touch()

    def test_the_program_that_the_settings_name_comes_first(self):
        self.build(self.named, self.program(self.own), self.program(self.of_the_mac))
        self.assertEqual(macos.app_program(self.cfg), str(self.named))

    def test_the_accounts_own_directory_comes_before_the_macs(self):
        self.build(self.program(self.own), self.program(self.of_the_mac))
        self.assertEqual(macos.app_program({}), str(self.program(self.own)))
        self.assertEqual(macos.app_program(self.cfg), str(self.program(self.own)),
                         "a setting that names nothing that is there is passed over")

    def test_the_macs_directory_is_looked_into_last(self):
        self.build(self.program(self.of_the_mac))
        for cfg in ({}, {"app": ""}, {"app": None}, self.cfg):
            with self.subTest(cfg):
                self.assertEqual(macos.app_program(cfg), str(self.program(self.of_the_mac)))

    def test_where_there_is_none_the_place_in_the_accounts_own_directory_is_named(self):
        for cfg in ({}, self.cfg):
            with self.subTest(cfg):
                self.assertEqual(macos.app_program(cfg), str(self.program(self.own)))

    def test_the_two_directories_are_the_accounts_own_and_the_macs(self):
        home = self.root / "home"
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
            self.assertEqual(APP_DIRS(), (home / "Applications", Path("/Applications")))

    def test_the_bundle_and_its_program_are_named_as_the_build_names_them(self):
        self.assertEqual(self.program(self.own),
                         self.own / macos.BUNDLE / macos.PROGRAM)


class Session(unittest.TestCase):
    def state(self, session, asleep=False):
        """session_state() for the session dictionary that macOS would give, or for none."""
        def function(library, name, *signature):
            return {"CGSessionCopyCurrentDictionary": lambda: session,
                    "CFRelease": lambda released: None}[name]

        with mock.patch.object(macos, "function", function), \
                mock.patch.object(macos, "flag", lambda found, name: bool(found.get(name))), \
                mock.patch.object(macos, "screen_sleeps", lambda: asleep):
            return macos.session_state()

    def test_a_screen_that_is_locked_switched_away_or_asleep_counts_as_locked(self):
        at_the_screen = {"kCGSSessionOnConsoleKey": True}
        self.assertEqual(self.state(None), (False, False))
        self.assertEqual(self.state(at_the_screen), (True, False))
        self.assertEqual(self.state(dict(at_the_screen, CGSSessionScreenIsLocked=True)),
                         (True, True))
        self.assertEqual(self.state({"kCGSSessionOnConsoleKey": False}), (True, True))
        self.assertEqual(self.state(at_the_screen, asleep=True), (True, True))


@with_a_shell
class Feeders(unittest.TestCase):
    """The module as the program that feeds a writer, with a script in the application's place."""

    WIDTH, HEIGHT = 64, 48
    SIZE = 64 * 48 * 3 // 2

    def feeder(self, *words):
        """The command of a feeder before a screen that is open, wherever the test runs."""
        return [sys.executable, "-c", "import sys\n"
                "from jobos.client.recorder import macos\n"
                "macos.main_screen = lambda: (1, 64, 48, 1.0)\n"
                "macos.session_state = lambda: (True, False)\n"
                "macos.end(macos.main(sys.argv[1:]))", *words]

    def program(self, script, data):
        """A program that stands in for the application, and the data it writes."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        program = Path(directory.name, "JobOS")
        program.write_text(script)
        program.chmod(0o755)
        Path(directory.name, "JobOS.data").write_bytes(data)
        return str(program)

    def sound(self):
        """Packets as the application writes them: the side, the count, the samples. The last
        one is cut off, as when the program ends in the middle of it."""
        def packet(side, value, count):
            samples = array.array("h", [value] * count)
            return bytes([side]) + count.to_bytes(4, "little") + samples.tobytes()

        return packet(0, 7, 3) + packet(1, 9, 2) + packet(0, 8, 1) + packet(1, 9, 5)[:-1]

    def test_the_packets_of_both_sides_come_out_in_order(self):
        sound = macos.Sound(self.program('#!/bin/sh\ncat "$0.data"\nexec sleep 30\n',
                                         self.sound()))
        far, near = sound.sides
        far.read()
        self.addCleanup(sound.process.wait)
        self.addCleanup(sound.process.kill)
        for _ in range(500):
            far.read()
            if len(near.samples) == 2 and len(far.samples) == 4:
                break
            threading.Event().wait(0.02)
        self.assertEqual((list(far.take(9)), list(near.take(9))), ([7, 7, 7, 8], [9, 9]))

    def test_the_sound_feeder_learns_of_the_applications_end_in_its_next_turn(self):
        """A turn takes 40 ms. The picture is recorded until the stop has been told."""
        for code, ends in ((macos.STOPPED, True), (macos.REFUSED, True), (0, False), (1, False)):
            with self.subTest(code):
                sound = macos.Sound(self.program(f"#!/bin/sh\nexit {code}\n", b""))
                with mock.patch.object(sound, "end", side_effect=SystemExit) as end:
                    for side in sound.sides:
                        side.read()
                    sound.process.wait()
                    with self.assertRaises(SystemExit) if ends else contextlib.nullcontext():
                        sound.sides[0].read()
                self.assertEqual(end.mock_calls, [mock.call(code)] * ends)

    def test_the_sound_feeder_is_a_program_that_ends_as_the_application_did(self):
        # The feeder runs a tenth of a second behind, and ends with the application at once. So the
        # application goes on until everything has been heard.
        program = self.program('#!/bin/sh\n[ "$*" = sound ] || exit 9\ncat "$0.data"\n'
                               'until [ -e "$0.heard" ]; do sleep 0.1; done\nexit 5\n',
                               self.sound())
        stereo = array.array("h")
        with tempfile.TemporaryDirectory() as elsewhere, \
                subprocess.Popen(self.feeder("sound", program), cwd=elsewhere,
                                 env=recorder.helper_environment(dict(os.environ)),
                                 stdout=subprocess.PIPE) as feeder:
            self.addCleanup(feeder.kill)
            heard = 0
            for _ in range(1000):               # twenty seconds of the stream
                block = array.array("h", feeder.stdout.read(4096))
                stereo.extend(block)
                heard += sum(map(bool, block))
                if heard == 6:
                    break
            Path(f"{program}.heard").touch()
            rest = feeder.stdout.read()
        self.assertEqual(feeder.returncode, macos.STOPPED)
        self.assertEqual(len(rest) % 4, 0)
        stereo.frombytes(rest)
        # Silence around them, on the clock: what the application sent is all there is to hear.
        self.assertEqual(([s for s in stereo[0::2] if s], [s for s in stereo[1::2] if s]),
                         ([7, 7, 7, 8], [9, 9]))

    def test_another_microphone_is_heard_in_the_same_stream(self):
        """The application ends by itself then, and the feeder starts it again, at the earliest two
        seconds after its last start. The recorder notices nothing: the stream goes on, with silence
        until the other microphone is heard."""
        program = self.program('#!/bin/sh\necho >> "$0.turns"\ncat "$0.data"\n'
                               '[ "$(wc -l < "$0.turns")" -gt 1 ] || exit 0\n'
                               'until [ -e "$0.heard" ]; do sleep 0.1; done\nexit 5\n',
                               self.sound())
        heard, far = [], 0
        with tempfile.TemporaryDirectory() as elsewhere:
            feeder = subprocess.Popen(self.feeder("sound", program), cwd=elsewhere,
                                      env=recorder.helper_environment(dict(os.environ)),
                                      stdout=subprocess.PIPE, start_new_session=True)
            try:
                while len(heard) < 8 and far < 30 * shared.RATE:
                    block = array.array("h", feeder.stdout.read(4096))[0::2]
                    if not block:
                        break
                    heard += [(far + at, sample) for at, sample in enumerate(block) if sample]
                    far += len(block)
                self.assertEqual([sample for _at, sample in heard], [7, 7, 7, 8] * 2)
                self.assertGreater(heard[4][0], heard[3][0] + 1)
                Path(f"{program}.heard").touch()
                feeder.communicate(timeout=60)
            finally:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(feeder.pid, signal.SIGKILL)
                feeder.wait()
                feeder.stdout.close()
        self.assertEqual(feeder.returncode, macos.STOPPED)

    def feeds_sound(self, happens, asks=0.01, ends="exit 0"):
        """The exit code of a sound feeder for which that `happens` with its third write, and
        whether its reader was gone by then, which it is after sixty. It `asks` every so many
        seconds, and its application `ends` so."""
        self.application, written = self.program(f'#!/bin/sh\n: > "$0.ran"\n{ends}\n', b""), []

        def write(data):
            written.append(data)
            if len(written) == 3:
                happens()
            if len(written) == 60:
                raise BrokenPipeError
        with mock.patch.object(macos.signal, "signal"), \
                mock.patch.object(macos, "session_state", lambda: (True, self.locked)), \
                mock.patch.object(shared, "ASK_SECONDS", asks), \
                mock.patch.object(macos.sys, "stdout",
                                  types.SimpleNamespace(buffer=mock.Mock(write=write))):
            return macos.main(["sound", self.application]), len(written) == 60

    def flag(self):
        """Where the flag of a pause would be, of which the feeder is told."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        flag = Path(directory.name, "paused")
        self.enterContext(mock.patch.dict(os.environ, {shared.PAUSE_FLAG: str(flag)}))
        return flag

    def test_the_sound_feeder_ends_by_itself_at_a_lock_and_at_a_pause(self):
        """The recorder can be waiting for something else at that moment."""
        self.locked, flag = False, self.flag()
        self.assertEqual(self.feeds_sound(flag.touch), (shared.PAUSED, False))
        flag.unlink()
        self.assertEqual(self.feeds_sound(lambda: setattr(self, "locked", True)),
                         (shared.LOCKED, False))

    def test_behind_either_it_starts_no_application(self):
        self.locked, flag = True, self.flag()
        self.assertEqual(self.feeds_sound(self.fail, asks=3600), (shared.LOCKED, False))
        self.assertFalse(Path(f"{self.application}.ran").exists())
        self.locked = False
        flag.touch()
        self.assertEqual(self.feeds_sound(self.fail, asks=3600), (shared.PAUSED, False))
        self.assertFalse(Path(f"{self.application}.ran").exists())

    def test_a_stop_of_the_person_is_told_also_at_the_pause_of_a_deletion(self):
        """It outlasts that one, and nobody else knows of it. At a lock macOS can have ended the
        stream."""
        flag = self.flag()
        for self.locked, code in ((False, macos.STOPPED), (True, shared.LOCKED)):
            with self.subTest(code), mock.patch.object(macos.Sound, "keep"), \
                    mock.patch.object(macos.Sound, "stopped", return_value=True):
                flag.touch()
                self.assertEqual(self.feeds_sound(self.fail, asks=3600), (code, False))

    def test_a_sound_feeder_that_is_told_to_stop_tells_that_the_person_had_stopped_it(self):
        """It looks at the application in each of its turns, and the stream can have ended since."""
        self.assertFalse(macos.Sound("one that it has not started yet").stopped())
        for ends, code in (("exit 5", macos.STOPPED), ("exit 1", 0), ("exec sleep 30", 0)):
            program = self.program(f'#!/bin/sh\necho $$ > "$0.pid"\n{ends}\n', b"")
            with self.subTest(ends), tempfile.TemporaryDirectory() as elsewhere:
                feeder = subprocess.Popen(self.feeder("sound", program), cwd=elsewhere,
                                          env=recorder.helper_environment(dict(os.environ)),
                                          stdout=subprocess.DEVNULL, start_new_session=True)
                try:
                    self.wait_for(lambda: self.number(program).endswith("\n"))
                    if ends.startswith("exit"):
                        pid = int(self.number(program))
                        self.wait_for(lambda: supervisor.process_start(pid) is None)
                    feeder.send_signal(signal.SIGTERM)
                    self.assertEqual(feeder.wait(timeout=20), code)
                finally:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(feeder.pid, signal.SIGKILL)
                    feeder.wait()

    def test_nobody_waits_for_an_application_that_still_ends_its_stream(self):
        """macOS gets time for that. The recorder closes its file meanwhile, nothing that the
        application still writes reaches it, and the next file begins beside it."""
        for kind, data in (("sound", self.sound()[:20]), ("screen", bytes(self.SIZE))):
            with self.subTest(kind):
                program = self.program('#!/bin/sh\ntrap "" PIPE\nuntil [ -e "$0.over" ]; do\n'
                                       'cat "$0.data"; echo >> "$0.turns.$$"; sleep 0.02\n'
                                       'done 2>&-\nrm "$0.turns.$$"\n', data)
                size = ["64", "48", "9"] if kind == "screen" else []
                command = self.feeder(kind, program, *size)
                there = Path(program).parent
                self.addCleanup(self.wait_for, lambda at=there: not list(at.glob("*.turns.*")))
                self.addCleanup(Path(f"{program}.over").touch)
                file, encoder, feeder = self.pair(command, there / "one")
                self.wait_for(lambda: file.stat().st_size and list(there.glob("*.turns.*")))
                [turns] = there.glob("*.turns.*")
                before = time.monotonic()
                supervisor.Writer._stop_pair(encoder, feeder)
                self.assertLess(time.monotonic() - before, supervisor.STOP_SECONDS)
                self.assertEqual((encoder.returncode, feeder.returncode), (0, 0))
                size, count = file.stat().st_size, turns.stat().st_size
                after, *_ = self.pair(command, there / "two")
                self.wait_for(lambda: after.stat().st_size and turns.stat().st_size > count + 2)
                self.assertEqual(file.stat().st_size, size)

    def pair(self, command, file):
        """This feeder and a stand-in for the encoder, which closes its file as ffmpeg does: not
        at the interrupt itself, but when it has written what came."""
        with file.open("wb") as out:
            feeder = subprocess.Popen(command, env=recorder.helper_environment(dict(os.environ)),
                                      stdout=subprocess.PIPE)
            encoder = subprocess.Popen(["sh", "-c", 'trap "" INT; exec cat'],
                                       stdin=feeder.stdout, stdout=out)
        feeder.stdout.close()
        for process in (encoder, feeder):
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
        return file, encoder, feeder

    def number(self, program):
        """What the script has written of its process so far."""
        path = Path(f"{program}.pid")
        return path.read_text() if path.exists() else ""

    def wait_for(self, holds):
        until = time.monotonic() + 60
        while not holds():
            self.assertLess(time.monotonic(), until, "waited for a minute")
            time.sleep(0.01)

    def test_an_interrupt_from_the_terminal_ends_the_feeder_without_a_traceback(self):
        """Ctrl-C in the terminal that started the recorder reaches every process of it at
        once: the recorder, which stops its feeders anyway, and the feeders themselves."""
        program = self.program('#!/bin/sh\nexec sleep 30\n', b"")
        with tempfile.TemporaryDirectory() as elsewhere, tempfile.TemporaryFile() as said:
            # A group of its own, so that the script can be ended with it: unlike the
            # application, the script does not watch the feeder and end when it does.
            feeder = subprocess.Popen(self.feeder("sound", program), cwd=elsewhere,
                                      env=recorder.helper_environment(dict(os.environ)),
                                      stdout=subprocess.PIPE, stderr=said,
                                      start_new_session=True)
            try:
                # It writes silence on the clock, so the first samples say that it runs.
                self.assertEqual(len(feeder.stdout.read(4)), 4)
                feeder.send_signal(signal.SIGINT)
                code = feeder.wait(timeout=20)
            finally:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(feeder.pid, signal.SIGKILL)
                feeder.wait()
                feeder.stdout.close()
            said.seek(0)
            self.assertEqual(said.read(), b"")
        self.assertEqual(code, 0)

    def feed(self, script, display=(1, 64, 48, 1.0), pictures=50, locked=False, words=()):
        """Run the screen feeder until it ends or its reader goes away after so many pictures:
        its exit code, the pictures and the bytes it wrote, and what it said.

        Its clock moves one second with every turn of its loop, so that it looks at the screen's
        size in each turn. A turn takes a hundredth of a second, and the time it allows for a
        picture is stretched to five seconds of those turns, for a script that is slow to start.
        """
        picture = bytes(range(256)) * (self.SIZE // 256)
        out, said = Until(pictures * self.SIZE), io.StringIO()
        seconds = iter(range(1, 10 ** 6))
        with mock.patch.object(macos.signal, "signal"), \
                mock.patch.object(macos, "main_screen", lambda: display), \
                mock.patch.object(macos, "displays", lambda: []), \
                mock.patch.object(macos, "session_state", lambda: (True, locked)), \
                mock.patch.object(macos, "clock", lambda: float(next(seconds))), \
                mock.patch.object(shared, "REPEAT_SECONDS", 0.01), \
                mock.patch.object(shared, "LOST_SECONDS", 500.0), \
                mock.patch.object(macos.sys, "stdout", types.SimpleNamespace(buffer=out)), \
                contextlib.redirect_stderr(said):
            code = macos.main(["screen", self.program(script, picture), "64", "48", "10", *words])
        return code, out.getvalue().count(picture), len(out.getvalue()), said.getvalue()

    def test_the_screen_feeder_ends_as_the_application_did_and_says_why(self):
        script = ('#!/bin/sh\n[ "$*" = "screen 64 48 10" ] || exit 9\ncat "$0.data"\n'
                  'echo "Stopped in the menu bar" >&2\nexit 5\n')
        code, pictures, size, said = self.feed(script)
        self.assertEqual(code, macos.STOPPED)
        self.assertGreaterEqual(pictures, 1)
        self.assertEqual(size, pictures * self.SIZE)
        self.assertIn("Stopped in the menu bar", said)

    def test_what_the_application_before_left_unfinished_goes_before_the_next_one_starts(self):
        """The file has names of applications in it. A recorder can run for weeks, and its
        application starts anew after every lock. One that still runs keeps its file."""
        front = Path(self.enterContext(tempfile.TemporaryDirectory()))
        left = front / "now.json.00005164.tmp.sb-f974af26-5r6w3E"
        (front / "now.json.00005170.tmp").touch()
        for words in (["front", str(front)], ["1:0,0,64,48", "front", str(front)]):
            with self.subTest(words):
                left.touch()
                os.utime(left, (time.time() - 120,) * 2)
                (front / "now.json").write_text("{}")
                code, *_ = self.feed(f'#!/bin/sh\n[ -e "{left}" ] && exit 9\nexit 5\n', words=words)
                self.assertEqual((code, sorted(os.listdir(front))), (
                    macos.STOPPED, ["now.json", "now.json.00005170.tmp"]))

    def test_no_picture_of_a_locked_screen_is_written(self):
        code, _, size, _ = self.feed('#!/bin/sh\ncat "$0.data"\nexec sleep 30\n', locked=True)
        self.assertEqual((code, size), (shared.LOCKED, 0))

    def test_nor_is_one_once_recording_is_paused(self):
        self.flag().touch()
        code, _, size, _ = self.feed('#!/bin/sh\ncat "$0.data"\nexec sleep 30\n')
        self.assertEqual((code, size), (shared.PAUSED, 0))

    def test_the_screen_feeder_goes_on_only_while_the_screen_keeps_its_size(self):
        script = '#!/bin/sh\ncat "$0.data"\nexec sleep 30\n'
        for display, pictures in (((1, 64, 48, 1.0), 3), ((1, 1280, 720, 1.0), 0),
                                  ((0, 0, 0, 1.0), 3)):         # for a moment without a screen
            with self.subTest(display):
                code, written, size, _ = self.feed(script, display, pictures=3)
                self.assertEqual((code, written, size), (0, pictures, pictures * self.SIZE))


class HelperApplication(unittest.TestCase):
    """The application's files, which only a Mac can build."""

    def test_the_bundle_names_its_program_and_says_why_it_wants_the_microphone(self):
        info = plistlib.loads((HELPER / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], "tech.jobos.recorder")
        self.assertEqual(f"Contents/MacOS/{info['CFBundleExecutable']}", macos.PROGRAM)
        self.assertTrue(info["NSMicrophoneUsageDescription"])
        entitlements = plistlib.loads((HELPER / "JobOS.entitlements").read_bytes())
        self.assertEqual(entitlements, {"com.apple.security.automation.apple-events": True,
                                        "com.apple.security.device.audio-input": True})

    def test_the_application_and_the_module_agree_on_the_exit_codes(self):
        source = (HELPER / "main.swift").read_text(encoding="utf-8")
        self.assertIn(f"let stoppedByPerson: Int32 = {macos.STOPPED}\n", source)
        self.assertIn(f"let notAllowed: Int32 = {macos.REFUSED}\n", source)

    def test_the_picture_is_asked_for_in_the_colors_that_the_film_says_it_has(self):
        """By itself macOS gives the values of the display, and that of a MacBook has a wider range
        of colors than a film."""
        source = (HELPER / "main.swift").read_text(encoding="utf-8")
        screen = source[source.index("func screen("):]
        self.assertIn("    c.colorSpaceName = CGColorSpace.sRGB\n", screen)
        self.assertIn("    c.colorMatrix = CGDisplayStream.yCbCrMatrix_ITU_R_709_2\n", screen)

    def test_the_sound_begins_anew_with_the_sound_service_of_macos(self):
        """The stream goes on without what the Mac plays once that service was started again."""
        source = (HELPER / "main.swift").read_text(encoding="utf-8")
        sound = source[source.index("func sound("):source.index("// MARK: - the permissions")]
        heard = sound[:sound.index("    everySecond {")]
        self.assertIn("mSelector: kAudioHardwarePropertyServiceRestarted,\n", heard)
        self.assertRegex(heard, r"AudioObjectAddPropertyListenerBlock\("
                                r"AudioObjectID\(kAudioObjectSystemObject\), &begunAnew,\s+"
                                r"\.main\) \{ _, _ in leave\(\) \}\n")

    @with_a_shell
    def test_the_build_script_is_whole_and_builds_on_a_mac_only(self):
        script = str(HELPER / "build.sh")
        self.assertEqual(subprocess.run(["sh", "-n", script]).returncode, 0)
        if sys.platform != "darwin":
            before = sorted(path.name for path in HELPER.iterdir())
            done = subprocess.run(["sh", script], capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (2, ""))
            self.assertIn("macOS", done.stderr)
            self.assertEqual(sorted(path.name for path in HELPER.iterdir()), before)


@unittest.skipUnless(sys.platform == "darwin", "asks macOS itself")
class OnAMac(unittest.TestCase):
    def test_macos_answers_for_the_session_and_the_screen(self):
        present, locked = macos.session_state()
        self.assertIsInstance(present, bool)
        self.assertIsInstance(locked, bool)
        _, wide, high, scale = macos.main_screen()
        if wide and high:               # a Mac can be without a screen
            width, height = macos.recorded_size(wide, high, scale)
            self.assertTrue(0 < width <= macos.MOST[0] and 0 < height <= macos.MOST[1])
            self.assertEqual((width % 2, height % 2), (0, 0))

    def test_the_built_application_says_what_macos_allows(self):
        program = HELPER / "build/JobOS.app/Contents/MacOS/JobOS"
        if not program.exists():
            self.skipTest("build.sh has not built the application beside itself")
        answer = json.loads(subprocess.run([str(program), "state"], capture_output=True,
                                           timeout=20, check=True).stdout)
        self.assertIsInstance(answer["screen"], bool)
        self.assertIn(answer["microphone"], ("granted", "denied", "unknown"))


if __name__ == "__main__":
    unittest.main()
