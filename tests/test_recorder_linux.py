"""Capture on Linux, against a seat, a sound server, a portal and programs that are all faked.

None of these tests looks at this computer's screen or listens to it. logind, the user's service
manager, the sound server, Hyprland and GStreamer are shell scripts in a temporary directory
that answer from files there. The portal is made of mocks. The supervisor's writers are
stand-ins that start no process. Only the last tests run a real ffmpeg, on a generated stream.
"""

import contextlib
import io
import json
import os
import select
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client import recorder
from jobos.client.recorder import (devices_linux, gnome, gnome_extension, linux, monitors, shared,
                                   supervisor)
from jobos.client.recorder.permissions import Permissions

GIVEN = {"waiting": "answer"}
"""What a holder says before it gives the desktop the saved token."""

linux_only = unittest.skipUnless(
    sys.platform == "linux", "capture on Linux is put to work on Linux only")
needs_ffmpeg = unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")

T0 = 1773483300  # 2026-03-14 10:15:00 UTC


class Process:
    """A child process that is only pretended, and remembers what was done to it."""

    def __init__(self, command, **options):
        self.args = list(command)
        self.options = options
        self.returncode = None
        self.signals = []
        self.stdout = None
        self.pid = id(self)

    def poll(self):
        return self.returncode

    def send_signal(self, number):
        self.signals.append(number)

    def terminate(self):
        self.signals.append(signal.SIGTERM)
        self.returncode = -signal.SIGTERM

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class HolderProcess(Process):
    """The holder of the share as the capture module has it: a process that says on its
    standard output how the opening went, one JSON object per line."""

    def __init__(self, command, **options):
        super().__init__(command, **options)
        reading, writing = os.pipe()
        self.stdout = os.fdopen(reading, "rb")
        self.says = os.fdopen(writing, "w")

    def say(self, **answer):
        print(json.dumps(answer), file=self.says, flush=True)


class Writer:
    """What a capture module has of one of the supervisor's writers, with the part of the
    supervisor's work that follows the capture module's answers.

    A writer is an ffmpeg process, fed by a second one where the capture module names a
    feeder. It starts again for each file unless the capture module says that the writer lasts,
    and where the module asks for it.
    """

    def __init__(self, name, cfg):
        self.name = name
        self.cfg = cfg
        self.capture = None
        self.logfh = None
        self.proc = self.feeder = None
        self.encoder = None
        self.encoder_failures = 0
        self.next_start_at = 0.0
        self.started_at = 0.0
        self.segment_started_at = 0.0
        self.renew = False
        self.restarts = self.renewed = 0
        self.reasons = []       # why the module has ended this writer, where it said so
        self.lookout = supervisor.Lookout()     # that of the supervisor

    def alive(self):
        return (self.proc is not None and self.proc.poll() is None
                and (self.feeder is None or self.feeder.poll() is None))

    def start(self):
        env = dict(os.environ, TZ="UTC")
        self.capture.set_environment(env)
        feed = self.capture.feeder_command(self.name)
        self.feeder = Process(feed, env=env) if feed else None
        self.lookout.feeders += [self.feeder] if feed else []
        self.proc = Process(self.ffmpeg_command(), env=env)
        self.started_at = self.segment_started_at = time.time()

    def video_encoder(self):
        """The encoder that the supervisor has settled on, for the picture of an X display."""
        return "libx264"

    def ffmpeg_command(self):
        target = os.path.join(self.cfg["root"], ring.segment_name(self.name[0], time.time()))
        if self.name == "audio":
            far, near = self.capture.audio_maps
            return [self.cfg["ffmpeg"], *self.capture.audio_inputs(),
                    "-map", far, "-map", near, target]
        self.encoder, arguments = self.capture.video_arguments()
        return [self.cfg["ffmpeg"], *arguments, target]

    def stop(self, why="", others=()):
        ended = []
        for writer in (self, *others):
            writer.reasons += [why] if why else []
            ended += writer.proc, writer.feeder
            writer.proc = writer.feeder = None
        self.end(*ended)

    @staticmethod
    def end(*programs):
        """End these in the same time: an encoder and its feeder, and those of the other writer."""
        for process, number in zip(programs, (signal.SIGINT, signal.SIGTERM) * 2):
            if process is not None and process.poll() is None:
                process.send_signal(number)
                process.returncode = -number

    def tick(self, recording):
        if not recording:
            self.stop()
            return
        period = self.cfg["segment_seconds"]
        over = (self.name not in self.capture.lasting
                and time.time() // period != self.segment_started_at // period)
        if self.alive() and (over or self.renew):
            ended = self.proc, self.feeder
            self.renewed += self.renew
            self.renew = False
            self.start()
            self.end(*ended)
        if not self.alive():
            if self.proc is not None and self.feeder is not None:
                self.capture.feeder_exit(self.feeder.poll(), self.name)
            self.stop()
            if time.time() >= self.next_start_at:
                self.start()
                self.restarts += 1


def started_by_a_recorder():
    """Runs in a helper before its program, where a test sends it an interrupt. A recorder
    takes interrupts itself, so what it starts begins with the system's way for them. A test
    run does not always: one in the background of a shell ignores interrupts, and whatever
    it starts would ignore them too."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def runs(pid):
    """Whether a process still runs. One that is dead and not yet collected does not."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


def settings(root, **changes):
    """Recorder settings as a supervisor hands them over, with every path inside `root`."""
    state = root / "state"
    cfg = {
        "profile": "desktop", "capture": "auto", "root": str(root / "ring"),
        "state_dir": str(state), "pause_path": str(state / "paused"),
        "bound_path": str(state / "paired"), "python": sys.executable, "ffmpeg": "ffmpeg",
        "segment_seconds": 300, "fps": 30, "gop_seconds": 2, "video_crf": 28,
        "video_preset": "veryfast",
        # Named, so that no test goes looking for an interpreter with the desktop's bindings
        # and starts a real holder with it. `HolderPython` tests the looking.
        "holder_python": sys.executable,
    }
    cfg.update(changes)
    return cfg


def recorder_of(cfg):
    """A capture module and its two writers, wired as a supervisor wires them."""
    writers = Writer("video", cfg), Writer("audio", cfg)
    capture = linux.Capture(cfg, writers, None)
    for writer in writers:
        writer.capture = capture
    return capture, writers


class OnEverySystem(unittest.TestCase):
    """The module is imported on macOS and Windows as well, where it is never put to work."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.capture, self.writers = recorder_of(settings(Path(directory.name)))

    def test_on_x11_a_feeder_for_each_file_hands_ffmpeg_the_pictures(self):
        self.capture.session = ("5", "x11")
        self.assertEqual(self.capture.lasting, ("audio",))
        self.assertEqual(self.capture.first_picture_seconds, 0)
        encoder, arguments = self.capture.video_arguments()
        self.assertEqual((encoder, arguments[:8]), ("libx264", [
            *linux.shared.SCREEN_COLORS, "-f", "matroska", "-i", "-"]))
        self.assertEqual(self.capture.feeder_command("video"), [
            sys.executable, "-B", "-m", "jobos.client.recorder.linux", "screen",
            str(self.capture.front), "ffmpeg", "bgr0", "30"])
        self.assertEqual(self.capture.front, Path(self.writers[0].cfg["state_dir"], "front"))
        self.assertIsNone(self.capture.feeder_command("audio"))

    def test_what_is_on_the_list_is_left_out_where_the_desktop_tells_its_windows(self):
        """A desktop on Wayland does not tell which windows are open, unless it is GNOME with the
        extension that does. Where nobody is logged in at the screen, nobody knows what the next
        desktop will be."""
        for kind, there, how in (("x11", False, "plain"), ("wayland", False, ""),
                                 ("wayland", True, "plain"), ("none", True, "")):
            with mock.patch.object(linux, "local_session", return_value=("5", kind, False)), \
                    mock.patch.object(linux.front_gnome, "there", return_value=there):
                self.assertEqual(linux.Capture.leaves_out(self.writers[0].cfg), how)

    def test_on_wayland_one_feeder_hands_ffmpeg_the_picture_already_encoded(self):
        self.capture.session = ("5", "wayland")
        self.capture.socket = Path("holder.sock")
        self.assertEqual(self.capture.lasting, ("video", "audio"))
        self.assertEqual(self.capture.first_picture_seconds, 65)
        self.assertEqual(self.capture.video_arguments(), ("x264enc", [
            "-fpsprobesize", "0", "-analyzeduration", "100000", "-fflags", "+genpts",
            "-f", "h264", "-framerate", "30", "-i", "-", "-c", "copy"]))
        self.assertEqual(self.capture.feeder_command("video"), [
            sys.executable, "-B", "-m", "jobos.client.recorder.linux",
            "feed", "holder.sock", "30", "2", "28", "veryfast"])
        self.assertIsNone(self.capture.feeder_command("audio"))

    def test_the_pipeline_carries_the_recorders_settings(self):
        command = " ".join(linux.pipeline(7, linux.Stream(46), "15", "3", "27", "veryfast"))
        for part in ("pipewiresrc fd=7 path=46 do-timestamp=true keepalive-time=100",
                     "max-duplication-time=1000000000 ! video/x-raw,framerate=15/1",
                     "x264enc speed-preset=veryfast tune=zerolatency",
                     "pass=qual quantizer=27 key-int-max=45",
                     "h264parse config-interval=-1",
                     "stream-format=byte-stream",
                     "fdsink fd=1 sync=false"):
            self.assertIn(part, command)

    def test_a_stream_with_a_serial_number_is_named_by_that_and_by_nothing_else(self):
        """The other number can belong to a camera a moment after the stream has ended."""
        for pipeline in (linux.pipeline(7, linux.Stream(46, None, 1234), "15", "3", "27", "fast"),
                         gnome.pipeline(7, linux.Stream(46, None, 1234), "15")):
            self.assertEqual(pipeline[2:5], ["pipewiresrc", "fd=7", "target-object=1234"])
            self.assertFalse([word for word in pipeline if word.startswith("path=")])
            # And PipeWire gives it no other source where that one is not there or ends.
            [properties] = [word for word in pipeline if word.startswith("stream-properties=")]
            self.assertLessEqual({"node.dont-fallback=true", "node.dont-reconnect=true"},
                                 set(properties.split(",")))

    def test_only_on_kde_does_the_pipeline_see_to_an_even_size(self):
        for desktop, even in (("kde", True), ("gnome", False)):
            with self.subTest(desktop), \
                    mock.patch.object(linux, "desktops", return_value=[desktop]):
                command = " ".join(linux.pipeline(7, linux.Stream(46), "15", "3", "27", "veryfast"))
            self.assertIs(f"framerate=15/1 ! videoscale method=0 ! {linux.EVEN} ! videoconvert"
                          in command, even)
            self.assertIs("framerate=15/1 ! videoconvert" in command, not even)

    def test_the_words_that_kwins_times_need(self):
        """A picture has the time of the presentation before it there. Without one of the words the
        film is late by as long as the screen had been still, or ahead by it, or lacks the last
        change before a rest, which only the repeat after a tenth of a second brings."""
        command = " ".join(linux.pipeline(7, linux.Stream(46), "15", "3", "27", "veryfast"))
        self.assertEqual(command.split(" ! video/x-raw,")[0], (
            "gst-launch-1.0 -q pipewiresrc fd=7 path=46 do-timestamp=true keepalive-time=100 "
            "stream-properties=props,stream.is-live=false,node.dont-fallback=true,"
            "node.dont-reconnect=true ! identity drop-buffer-flags=discont "
            "! videorate skip-to-first=true max-duplication-time=1000000000"))
        self.assertTrue(command.endswith(" ! fdsink fd=1 sync=false async=false"))

    def test_the_newest_segment_with_bytes_is_the_last_picture_in_either_form(self):
        self.capture.session = ("5", "x11")
        name = ring.segment_name("v", T0)
        self.assertIsNone(self.capture.report([])["last_picture_at"])
        self.assertIsNone(self.capture.report([(name, 0, 5.0)])["last_picture_at"])
        self.assertEqual(self.capture.report([(name, 7, 5.0)])["last_picture_at"], 5.0)
        listed = ring.Segment(name, "v", T0, 7, 6.0)
        self.assertEqual(self.capture.report([listed])["last_picture_at"], 6.0)

    def test_a_picture_written_since_the_writer_started_settles_an_earlier_fault(self):
        video = self.writers[0]
        self.capture.session = ("5", "wayland")
        self.capture.gate = "recording"
        self.capture.error = "no picture from the Wayland stream"
        video.started_at = 10.0
        name = ring.segment_name("v", T0)
        self.assertNotEqual(self.capture.report([(name, 7, 9.0)])["error"], "")
        self.capture.gate = "paused"
        self.assertNotEqual(self.capture.report([(name, 7, 11.0)])["error"], "")
        self.capture.gate = "recording"
        self.assertEqual(self.capture.report([(name, 7, 11.0)])["error"], "")

    def test_what_an_earlier_run_learned_is_taken_over(self):
        files.write_json(self.capture.status, {
            "consent": "needed", "consent_request": "one", "last_picture_at": 5.0})
        again, _ = recorder_of(self.capture.cfg)
        self.assertEqual((again.consent, again.answered, again.last_picture),
                         ("needed", "one", 5.0))
        # That X11 needed no permission says nothing about a Wayland session to come.
        files.write_json(self.capture.status, {"consent": "not_needed"})
        again, _ = recorder_of(self.capture.cfg)
        self.assertEqual(again.consent, "unknown")

    def test_an_unknown_verb_is_refused(self):
        done = subprocess.run(recorder.helper("linux", "watch"), capture_output=True, text=True,
                              env=recorder.helper_environment(dict(os.environ)))
        self.assertEqual(done.returncode, 1)
        self.assertIn("hold|feed", done.stderr)


@linux_only
class Desktop(unittest.TestCase):
    """A Linux desktop made of files: programs on the PATH that answer from `facts`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin, self.facts, self.sockets = (
            self.root / name for name in ("bin", "facts", "x11"))
        for made in (self.bin, self.facts, self.sockets, self.root / "runtime"):
            made.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.bin), "XDG_RUNTIME_DIR": str(self.root / "runtime"),
            # The session bus of this computer is no part of the test, nor are the extensions of
            # the desktop that its person has.
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.root / 'no-bus'}",
            "XDG_DATA_HOME": str(self.root / "data"),
            # Left over from an earlier login. No process the module starts may be given them.
            "DISPLAY": ":99", "XAUTHORITY": "/stale/cookie", "WAYLAND_DISPLAY": "stale"}))
        # The X servers of this computer are no part of the test, nor is the name of its desktop.
        self.enterContext(mock.patch.object(linux, "X11_SOCKETS", self.sockets))
        self.desktops = self.enterContext(
            mock.patch.object(linux, "desktops", return_value=["gnome"]))
        self.program("loginctl", """
            case "$1" in
                list-sessions) cat sessions ;;
                show-session) cat "session-$2" ;;
                *) exit 1 ;;
            esac""")
        self.program("systemctl", """
            test "$*" = "--user show-environment" || exit 1
            echo asked >> environment.asked
            cat environment""")
        self.program("pactl", """
            case "$1" in
                get-default-sink) cat sink ;;
                get-default-source) cat source ;;
                list) test "$2" = short && cat "$3" ;;
                *) exit 1 ;;
            esac""")
        self.sound("headset", "microphone")
        self.login()

    def program(self, name, text):
        """Put a shell script on the PATH in place of a system program. It runs in `facts`."""
        path = self.bin / name
        path.write_text(f"#!/bin/sh\nPATH=/usr/bin:/bin\ncd {shlex.quote(str(self.facts))} "
                        f"|| exit 1\n{text}\n")
        path.chmod(0o700)

    def fact(self, name, text):
        (self.facts / name).write_text(text)

    def sound(self, output, source, output_number=3, source_number=4):
        """The default devices, "" for none, among others of the sound server."""
        self.fact("sink", output)
        self.fact("source", source)
        for listed, name, number in (("sinks", output, output_number),
                                     ("sources", source, source_number)):
            self.fact(listed, "".join(
                f"{line}\tmodule-alsa-card.c\ts16le 2ch 48000Hz\tRUNNING\n" for line in (
                    "1\tanother", f"2\t{name}.2", *([f"{number}\t{name}"] if name else []))))

    def session(self, sid, **properties):
        """What logind says about one session: a local login of a user on a seat, in front of
        it and not locked, except for `properties`."""
        known = {"Type": "x11", "Remote": "no", "Seat": "seat0", "Class": "user", "Active": "yes"}
        known.update(properties)
        self.fact(f"session-{sid}", "".join(f"{key}={value}\n" for key, value in known.items()))

    def login(self, kind="x11", sid="5", environment="DISPLAY=:2\nXAUTHORITY=$'/cookie file'",
              **properties):
        """The one session of this user, and the display its desktop told the service manager, as
        `systemctl --user show-environment` prints it."""
        self.fact("sessions", f"{sid} {os.getuid()} user seat0\n")
        self.session(sid, Type=kind, **properties)
        self.fact("environment", environment)

    def wayland(self, **properties):
        self.login("wayland", environment="DISPLAY=:1\nWAYLAND_DISPLAY=wayland-3", **properties)

    def remote_desktop(self, display=":7"):
        """No login on a seat, only one over ssh, while the service manager names a display
        that an X server of the user's own draws."""
        self.cookie = str(self.root / "cookie")
        self.fact("sessions", f"9 {os.getuid()} user\n")
        self.session("9", Type="tty", Remote="yes", Seat="")
        self.fact("environment", f"DISPLAY={display}\nXAUTHORITY={self.cookie}\n")

    def x_server(self, number):
        """The socket on which a local X server of this user listens for display `:number`."""
        path = self.sockets / f"X{number}"
        os.mknod(path, stat.S_IFSOCK | 0o600)
        return path


@unittest.skipUnless(sys.platform == "linux", "the holder is a Linux program")
class HolderPython(unittest.TestCase):
    """Which interpreter runs the holder, the one program that needs `dbus` and `gi`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.asked = self.root / "asked"

    def interpreter(self, name, has_bindings):
        """A stand-in interpreter: it notes that it was tried and says whether it can import."""
        path = self.root / name
        path.write_text(f"#!/bin/sh\necho {name} >> '{self.asked}'\n"
                        f"exit {0 if has_bindings else 1}\n")
        path.chmod(0o755)
        return str(path)

    def chosen(self, own, system, named=None):
        capture, _ = recorder_of(settings(self.root, python=own, holder_python=named))
        self.addCleanup(capture.close)
        with mock.patch.object(linux, "SYSTEM_PYTHON", system):
            first = capture.holder_python()
            self.assertEqual(capture.holder_python(), first)
        return first

    def tried(self):
        return self.asked.read_text().split() if self.asked.exists() else []

    def test_the_recorders_own_interpreter_is_taken_when_it_has_the_bindings(self):
        own, system = self.interpreter("own", True), self.interpreter("system", True)
        self.assertEqual(self.chosen(own, system), own)
        self.assertEqual(self.tried(), ["own"], "asked once, and the system's not at all")

    def test_the_systems_interpreter_is_taken_when_the_recorders_own_lacks_them(self):
        own, system = self.interpreter("own", False), self.interpreter("system", True)
        self.assertEqual(self.chosen(own, system), system)
        self.assertEqual(self.tried(), ["own", "system"])

    def test_without_the_bindings_anywhere_the_recorders_own_is_kept(self):
        own, system = self.interpreter("own", False), str(self.root / "no-such-python")
        self.assertEqual(self.chosen(own, system), own)

    def test_a_named_interpreter_is_taken_unasked(self):
        own, system = self.interpreter("own", True), self.interpreter("system", True)
        named = self.interpreter("named", False)
        self.assertEqual(self.chosen(own, system, named), named)
        self.assertEqual(self.tried(), [])

    def test_the_holder_is_started_with_the_chosen_interpreter(self):
        own, system = self.interpreter("own", False), self.interpreter("system", True)
        cfg = settings(self.root, python=own, holder_python=None)
        capture, _ = recorder_of(cfg)
        self.addCleanup(capture.close)
        with mock.patch.object(linux, "SYSTEM_PYTHON", system):
            command = capture._program("hold", "socket")
            feeder = capture._program("feed", "socket")
        self.assertEqual(command[:4], [system, "-B", "-m", "jobos.client.recorder.linux"])
        self.assertEqual(feeder[0], own, "a feeder needs no bindings and keeps the recorder's own")


class Sessions(Desktop):
    def test_the_local_graphical_login_in_front_of_its_seat_is_chosen(self):
        # One login for each reason not to be chosen, the seventh being another user's, and
        # last the one that is.
        unfit = ({"Remote": "yes"}, {"Seat": ""}, {"Class": "greeter"}, {"Type": "tty"},
                 {"State": "closing"}, {"Active": "no"}, {"Type": "wayland"}, {})
        listed = ""
        for sid, properties in enumerate(unfit):
            listed += f"{sid} {os.getuid() + (sid == 6)} user seat0\n"
            self.session(str(sid), **properties)
        self.fact("sessions", listed)
        self.assertEqual(linux.local_session(), ("7", "x11", False))
        self.session("7", LockedHint="yes")
        self.assertEqual(linux.local_session(), ("7", "x11", True))
        # With no login in front, the first local one counts, and as locked: nothing of the
        # person's work is on the screen.
        (self.facts / "session-7").unlink()
        self.assertEqual(linux.local_session(), ("5", "x11", True))
        (self.facts / "session-5").unlink()
        self.assertEqual(linux.local_session(), ("", "none", False))

    def test_a_display_of_the_users_own_x_server_counts_without_a_login(self):
        self.remote_desktop(":7")
        # No server is running for the display.
        self.assertEqual(linux.local_session(), ("", "none", False))
        server = self.x_server(7)
        self.assertEqual(linux.local_session(), ("display:7", "x11", False))
        self.assertEqual(linux.own_display({"DISPLAY": ":7.0"}), ":7.0")
        # Forwarded over ssh; the server of another account; a file that is no socket.
        self.assertEqual(linux.own_display({"DISPLAY": "localhost:10.0"}), "")
        with mock.patch.object(linux.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(linux.own_display({"DISPLAY": ":7"}), "")
        server.unlink()
        server.write_text("")
        self.assertEqual(linux.local_session(), ("", "none", False))
        # A login on a seat comes first even when it is not in front: its lock must stop the
        # recording.
        self.x_server(3)
        self.login(environment="DISPLAY=:3", Active="no")
        self.assertEqual(linux.local_session(), ("5", "x11", True))


class Recording(Desktop):
    """The capture module through the passes of a supervisor."""

    def setUp(self):
        super().setUp()
        self.cfg = settings(self.root)
        Path(self.cfg["root"]).mkdir()
        self.paired = Path(self.cfg["bound_path"])
        self.holders, self.waiting = [], []
        self.display_answers = True
        popen = subprocess.Popen
        hold, locked = (recorder.helper("linux", verb, python=self.cfg["python"])
                        for verb in ("hold", "locked"))

        def launch(command, **options):
            if list(command) == locked:
                self.waiting.append(Process(command, **options))
                return self.waiting[-1]
            if list(command[:len(hold)]) != hold:
                return popen(command, **options)
            holder = HolderProcess(command, **options)
            self.addCleanup(holder.says.close)
            self.holders.append(holder)
            return holder

        self.enterContext(mock.patch.object(subprocess, "Popen", launch))
        # Nobody listens to the sound server here.
        self.enterContext(mock.patch.object(devices_linux.Devices, "changed", return_value=False))
        self.start_recorder()
        self.paired.touch()

    def start_recorder(self):
        """A recorder starts and finds what an earlier one left in the state directory."""
        self.capture, self.writers = recorder_of(self.cfg)
        self.video, self.audio = self.writers
        self.addCleanup(self.capture.close)

    def desktop_signal(self, cfg):
        """The supervisor's check of the X display: its name while it answers."""
        return cfg["display"] if self.display_answers else ""

    def pictures(self):
        return [(segment.name, segment.size, segment.mtime)
                for segment in ring.list_segments(self.cfg["root"]) if segment.track == "v"]

    def tick(self):
        """One pass of a supervisor. Returns the state of capture that it wrote."""
        display = self.capture.signal(self.desktop_signal)
        for writer in self.writers:
            writer.tick(bool(display))
        report = self.capture.report(self.pictures())
        self.capture.write_status(report)
        written = files.read_json(self.capture.status)
        self.assertEqual(written, report)
        return written

    def recording(self):
        return self.video.alive() and self.audio.alive()

    def stopped(self):
        return not self.video.alive() and not self.audio.alive()

    def ask(self, ident="one"):
        """A program asks for the screen-sharing dialog on the person's behalf."""
        files.write_json(self.capture.request, {"id": ident, "at": time.time()})

    def answer(self, **answer):
        self.capture.holder.say(**answer)
        return self.tick()

    def share(self):
        """A Wayland recording whose share was opened from a saved token."""
        self.wayland()
        self.capture.token.write_text("saved")
        self.tick()
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        return self.capture.holder

    def test_on_x11_the_picture_starts_again_for_each_file_and_the_sound_goes_on(self):
        self.tick()
        self.assertIsNone(self.audio.feeder)
        picture, sound, feeder = self.video.proc, self.audio.proc, self.video.feeder
        for writer in self.writers:
            writer.segment_started_at -= 301
        self.tick()
        self.assertIsNot(self.video.proc, picture)
        self.assertEqual(picture.signals, [signal.SIGINT])
        self.assertIsNot(self.video.feeder, feeder)
        self.assertEqual(feeder.signals, [signal.SIGTERM])
        self.assertIs(self.audio.proc, sound)
        self.assertEqual(sound.signals, [])
        self.assertTrue(self.recording())

    def test_an_x11_login_behind_another_session_stops_both_writers_until_it_is_in_front(self):
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertTrue(self.recording())
        # A display manager locks by showing its greeter on another virtual terminal: the
        # login stays, is no longer in front, and nobody sets LockedHint.
        self.session("5", Active="no", State="online")
        status = self.tick()
        self.assertEqual((status["gate"], status["consent"]), ("locked", "not_needed"))
        self.assertTrue(self.stopped())
        self.assertFalse(self.capture.pause.exists())
        self.session("5")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertTrue(self.recording())
        # A locker inside the session sets the hint and leaves the session in front.
        self.session("5", LockedHint="yes")
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertTrue(self.stopped())

    def sees_a_lock(self):
        """The feeder of the X display has seen that a program locks the screen. Returns the program
        that waits for the end of that."""
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertFalse(self.capture.changed() or self.capture.is_locked())
        self.video.feeder.returncode = shared.LOCKED
        for _ in range(2):
            self.assertTrue(self.capture.changed(), "the next pass has yet to see it")
            self.assertTrue(self.capture.is_locked())
        self.assertEqual((self.tick()["gate"], self.stopped()), ("locked", True))
        self.assertFalse(self.capture.changed())
        return self.waiting[-1]

    def test_a_lock_that_the_feeder_sees_ends_both_writers_at_once(self):
        """logind hears of it a second or two later, or never."""
        waits = self.sees_a_lock()
        self.assertEqual(waits.options["env"]["DISPLAY"], ":2")
        for _ in range(3):
            self.assertEqual((self.tick()["gate"], self.stopped()), ("locked", True))
        self.assertEqual(self.waiting, [waits])
        waits.returncode = 0
        for _ in range(2):
            self.assertTrue(self.capture.changed(), "the next pass has yet to see the end")
        self.assertEqual((self.tick()["gate"], self.recording()), ("recording", True))
        self.assertFalse(self.capture.changed())
        # A display manager still shows its greeter on another virtual terminal for a moment.
        self.sees_a_lock().returncode = 0
        self.session("5", Active="no", State="online")
        self.assertEqual(self.tick()["gate"], "locked")

    def test_a_feeder_that_ends_behind_the_same_lock_says_nothing_new(self):
        """At a change of files there are two. The other one can end with the word once the program
        that waits for the end of the lock runs already, or even once the screen is back."""
        for late in (False, True):
            with self.subTest(late=late):
                other = Process(["the next feeder"])
                self.video.lookout.feeders.append(other)
                waits, runs = self.sees_a_lock(), len(self.waiting)
                other.returncode = None if late else shared.LOCKED
                self.assertEqual((self.tick()["gate"], len(self.waiting)), ("locked", runs))
                waits.returncode = 0
                self.assertEqual((self.tick()["gate"], self.recording()), ("recording", True))
                other.returncode = shared.LOCKED
                self.assertEqual((self.capture.changed(), len(self.waiting)), (False, runs))

    def test_the_word_of_a_feeder_does_not_outlast_its_login(self):
        """The next one can come before any pass has seen that word."""
        self.tick()
        self.video.feeder.returncode = shared.LOCKED
        self.login(sid="6")
        self.assertEqual((self.tick()["gate"], self.waiting), ("recording", []))
        self.assertFalse(self.capture.changed())

    def test_both_writers_end_in_the_same_time(self):
        """An encoder can take a while to close its film, and the sound does not go on meanwhile."""
        def ended(enter):
            """Which writers the pass after `enter` ends in one go."""
            ended = []
            enter()
            with mock.patch.object(Writer, "end",
                                   staticmethod(lambda *programs: ended.append(programs))):
                both = {id(self.video.proc): "video", id(self.audio.proc): "audio"}
                self.tick()
            return [[both[id(one)] for one in programs if id(one) in both]
                    for programs in ended if any(programs)]
        self.tick()
        self.assertEqual(ended(self.capture.pause.touch), [["video", "audio"]])
        self.capture.pause.unlink()
        self.tick()
        self.assertEqual(ended(lambda: self.session("5", LockedHint="yes")), [["video", "audio"]])
        self.share()
        self.assertEqual(ended(lambda: self.capture.holder.say(closed=True, why="dark")),
                         [["video", "audio"]])

    def test_the_end_of_such_a_lock_is_seen_in_a_pause_as_well(self):
        """The recorder would make one pass after the other otherwise."""
        waits = self.sees_a_lock()
        self.capture.pause.touch()
        self.assertEqual(self.tick()["gate"], "paused")
        waits.returncode = 0
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertFalse(self.capture.changed())

    def test_a_program_that_cannot_tell_the_end_brings_no_pass_at_once(self):
        self.sees_a_lock().returncode = linux.NO_PICTURE
        self.assertFalse(self.capture.changed())
        self.assertEqual(self.tick()["gate"], "recording")

    def test_the_program_that_waits_for_the_end_goes_with_the_login_and_with_the_recorder(self):
        waits = self.sees_a_lock()
        self.login(sid="6")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(waits.returncode, -9)
        waits = self.sees_a_lock()
        self.capture.close()
        self.assertEqual(waits.returncode, -9)
        self.assertFalse(self.capture.changed())

    def test_pairing_a_login_and_the_pause_file_each_gate_both_writers(self):
        self.paired.unlink()
        self.ask()
        status = self.tick()
        # X11 has nothing to grant, so the request is answered at once, paired or not.
        self.assertEqual((status["gate"], status["consent"], status["consent_request"]),
                         ("unbound", "not_needed", "one"))
        self.assertFalse(self.capture.request.exists())
        self.assertIsNone(status["last_picture_at"])
        self.assertEqual((self.video.restarts, self.audio.restarts), (0, 0))
        self.paired.touch()
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertTrue(self.recording())
        picture = Path(self.cfg["root"]) / ring.segment_name("v", time.time())
        picture.write_bytes(b"picture")
        self.assertEqual(self.tick()["last_picture_at"], picture.stat().st_mtime)
        self.capture.pause.touch()
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertTrue(self.stopped())
        self.capture.pause.unlink()
        self.tick()
        self.paired.unlink()
        self.assertEqual(self.tick()["gate"], "unbound")
        self.assertTrue(self.stopped())
        # Settings that name no flag file ask for no pairing.
        del self.cfg["bound_path"]
        self.assertEqual(self.tick()["gate"], "recording")
        self.fact("sessions", "")
        self.assertEqual(self.tick()["gate"], "no_session")
        self.assertTrue(self.stopped())

    def test_a_remote_desktop_is_recorded_from_its_own_display_until_its_server_exits(self):
        self.remote_desktop(":7")
        server = self.x_server(7)
        status = self.tick()
        self.assertEqual(
            (status["gate"], status["session_type"], status["seat"], status["consent"]),
            ("recording", "x11", False, "not_needed"))
        self.assertTrue(self.recording())
        env = self.video.feeder.options["env"]
        self.assertEqual((env["DISPLAY"], env["XAUTHORITY"]), (":7", self.cookie))
        # The pause file stops it as it does on a seat.
        self.capture.pause.touch()
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertTrue(self.stopped())
        self.capture.pause.unlink()
        self.assertEqual(self.tick()["gate"], "recording")
        server.unlink()
        status = self.tick()
        self.assertEqual((status["gate"], status["seat"]), ("no_session", None))
        self.assertTrue(self.stopped())
        # A login on a seat says that it has one.
        self.login()
        self.assertIs(self.tick()["seat"], True)

    def test_the_right_to_the_display_is_found_in_the_home_of_a_person_with_any_name(self):
        """systemd puts a value with a blank or an apostrophe into the quotation of a shell."""
        cookie = "/seat=1/José O'Neill/back\\slash"
        self.login(environment="DISPLAY=:2\n"
                               r"XAUTHORITY=$'/seat=1/José O\'Neill/back\\slash'" "\n")
        self.assertEqual(self.tick()["gate"], "recording")
        for writer in (self.video, self.audio):
            env = writer.proc.options["env"]
            self.assertEqual((env["DISPLAY"], env["XAUTHORITY"]), (":2", cookie))

    def test_a_change_of_session_reads_the_display_again_and_restarts_both_writers(self):
        # The service manager outlives a login, so it can still name an earlier one's
        # Wayland display.
        self.login(environment="DISPLAY=:2\nXAUTHORITY=$'/cookie file'\nWAYLAND_DISPLAY=before")
        self.tick()
        env = self.video.feeder.options["env"]
        self.assertEqual((env["DISPLAY"], env["XAUTHORITY"]), (":2", "/cookie file"))
        self.assertNotIn("WAYLAND_DISPLAY", env)
        self.tick()
        # The service manager was asked once, not on every pass.
        self.assertEqual((self.facts / "environment.asked").read_text(), "asked\n")
        self.login(sid="6", environment="DISPLAY=:4")
        self.video.reasons, self.audio.reasons = [], []
        self.tick()
        self.assertEqual((self.video.restarts, self.audio.restarts), (2, 2))
        for writer in (self.video, self.audio):
            self.assertEqual(writer.reasons, ["another session at the screen"])
        env = self.video.feeder.options["env"]
        self.assertEqual(env["DISPLAY"], ":4")
        self.assertNotIn("XAUTHORITY", env)
        self.login("wayland", sid="6", environment="WAYLAND_DISPLAY=wayland-1")
        status = self.tick()
        # Without a saved token a first share needs a person, and nobody is asked unbidden.
        self.assertEqual((status["gate"], status["consent"]), ("consent_needed", "needed"))
        self.assertEqual(self.holders, [])
        self.assertTrue(self.stopped())

    def test_an_x_display_that_does_not_answer_is_no_session_and_is_looked_up_again(self):
        self.display_answers = False
        self.assertEqual(self.tick()["gate"], "no_session")
        self.assertTrue(self.stopped())
        self.display_answers = True
        self.fact("environment", "DISPLAY=:4")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.video.feeder.options["env"]["DISPLAY"], ":4")

    def test_sound_follows_the_default_devices_and_a_missing_one_is_paced_silence(self):
        with mock.patch.object(shared, "sees_an_interrupt", lambda ffmpeg: ("-soon", ffmpeg)):
            self.tick()
        command = self.audio.proc.args
        self.assertEqual(command[command.index("-soon"):][1:3], [self.cfg["ffmpeg"], "-copyts"])
        self.assertIn("@DEFAULT_MONITOR@", command)
        self.assertIn("@DEFAULT_SOURCE@", command)
        self.assertLess(command.index("@DEFAULT_MONITOR@"), command.index("@DEFAULT_SOURCE@"))
        self.assertEqual(command[-5:-1], ["-map", "[far]", "-map", "[near]"])
        self.assertEqual([(one[:5], one[one.rindex("["):]) for one in command
                          if "atrim" in one], [("[0:a]", "[far]"), ("[1:a]", "[near]")])
        self.sound("speakers", "microphone")
        # At the end of a period they are, so no five minutes of the real clock may end here.
        self.capture.check_at = time.monotonic() + 30
        self.tick()
        self.assertEqual(self.audio.renewed, 0, "the devices are not compared on every pass")
        self.look()
        self.assertEqual(self.audio.renewed, 1)
        self.look()
        self.assertEqual(self.audio.renewed, 1)
        # The default input is the monitor of the output: there is no microphone.
        self.sound("speakers", "speakers.monitor")
        self.look()
        self.assertEqual(self.audio.renewed, 2)
        command = self.audio.proc.args
        self.assertNotIn("@DEFAULT_SOURCE@", command)
        self.assertNotIn("-re", command, "the other side has the clock for both")
        self.assertEqual([one[:len("[0:a]volume=0,")] == "[0:a]volume=0," for one in command
                          if "atrim" in one], [False, True])
        self.sound("", "")
        self.look()
        self.assertEqual([writer.restarts for writer in self.writers], [1, 1])
        self.assertEqual((self.video.renewed, self.audio.renewed), (0, 3))
        command = self.audio.proc.args
        self.assertEqual(command.count("anullsrc=r=48000:cl=mono"), 1)
        self.assertEqual(command.count("-re"), 1)

    def look(self):
        """A pass in which the capture module looks at the default devices."""
        self.capture.check_at = 0
        self.tick()

    def test_a_device_that_was_away_and_has_its_name_back_is_read_anew(self):
        """What read from it was moved to another device meanwhile, or has lost its sound."""
        self.tick()
        for changed in ({"output_number": 9}, {"output_number": 9, "source_number": 10}):
            self.sound("headset", "microphone", **changed)
            before = self.audio.renewed
            self.look()
            self.assertEqual(self.audio.renewed, before + 1, changed)
            self.look()
            self.assertEqual(self.audio.renewed, before + 1, "the same devices again")

    def test_the_devices_are_looked_at_every_thirty_seconds_and_when_a_period_ends(self):
        """At the end of a period too, where the sound had a new writer for its next file once:
        whoever puts on a headset in a call loses no more of it than then."""
        clock = [T0 + 0.0]
        self.enterContext(mock.patch.object(linux, "time", types.SimpleNamespace(
            **{**vars(time), "time": lambda: clock[0], "monotonic": lambda: clock[0] - T0})))
        looks, defaults = [], linux.defaults
        self.enterContext(mock.patch.object(
            linux, "defaults", lambda: looks.append(clock[0] - T0) or defaults()))
        self.capture.signal(self.desktop_signal)
        self.audio.start()
        for passed in range(5, 620, 5):
            clock[0] = T0 + passed
            self.capture.signal(self.desktop_signal)
        self.assertEqual(looks[:11], [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300])
        self.assertEqual(self.audio.renew, False)
        # A look between two others, as at the start of a writer, moves those after it.
        clock[0] = T0 + 885
        self.capture.audio_inputs()
        looks.clear()
        for passed in range(890, 945, 5):
            clock[0] = T0 + passed
            self.capture.signal(self.desktop_signal)
        self.assertEqual(looks, [900, 930])

    def test_a_person_who_says_no_is_not_asked_again_even_after_a_restart(self):
        self.wayland()
        self.capture.token.write_text("expired")
        self.tick()
        self.assertEqual(self.capture.holder.args[-1], "restore")
        status = self.answer(consent="denied")
        self.assertEqual((status["gate"], status["consent"]), ("consent_needed", "denied"))
        self.tick()
        self.start_recorder()
        self.tick()
        self.assertEqual(len(self.holders), 1)
        self.ask()
        self.tick()
        self.assertEqual(self.capture.holder.args[-1], "ask")
        self.assertTrue(self.capture.request.exists())
        self.assertEqual(self.tick()["consent_request"], "")
        status = self.answer(consent="denied")
        self.assertEqual((status["consent"], status["consent_request"]), ("denied", "one"))
        self.assertFalse(self.capture.request.exists())
        self.tick()
        self.assertEqual(len(self.holders), 2)
        self.assertTrue(self.stopped())

    def test_a_login_opens_the_share_only_once_its_desktop_has_a_display(self):
        # logind lists a login before its compositor runs, and a portal started that early
        # offers no screen sharing until the next login.
        self.capture.token.write_text("saved")
        self.login("wayland", environment="DISPLAY=:1")
        for _ in range(3):
            self.assertEqual(self.tick()["gate"], "no_session")
        self.assertEqual(self.holders, [])
        self.wayland()
        self.assertEqual(self.tick()["gate"], "opening")
        [holder] = self.holders
        self.assertEqual(holder.args[-1], "restore")
        self.assertEqual(holder.options["env"]["WAYLAND_DISPLAY"], "wayland-3")
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")

    def test_a_request_before_the_login_is_known_leaves_the_permission_in_use(self):
        """As where the recorder starts and logind has not answered yet."""
        for consent in ("granted", "unknown"):
            with self.subTest(consent):
                self.setUp()
                self.capture.token.write_text("saved")
                self.capture.consent = consent
                self.fact("sessions", "")
                self.ask()
                status = self.tick()
                self.assertEqual((status["consent_request"], status["consent"], status["error"]),
                                 ("one", consent, "no local graphical session"))
                self.wayland()
                self.tick()
                self.assertEqual([one.args[-1] for one in self.holders], ["restore"])
                self.assertEqual(self.answer(consent="granted")["error"], "")

    def test_the_persons_own_request_does_not_wait_for_the_display(self):
        self.login("wayland", environment="")
        self.ask()
        self.tick()
        self.assertEqual(self.holders[0].args[-1], "ask")
        self.assertEqual([self.answer(consent="granted")["gate"], self.tick()["gate"]],
                         ["recording", "recording"])

    def test_a_grant_before_pairing_is_kept_and_leaves_no_share_open(self):
        self.wayland()
        self.paired.unlink()
        self.ask()
        self.tick()
        holder = self.capture.holder
        self.assertEqual(holder.args[-1], "ask")
        status = self.answer(consent="granted")
        self.assertEqual((status["consent_request"], status["consent"]), ("one", "granted"))
        self.assertEqual((status["gate"], status["portal"]), ("unbound", "closed"))
        self.assertFalse(self.capture.request.exists())
        self.assertEqual(holder.signals, [signal.SIGTERM])
        self.assertEqual(len(self.holders), 1)

    def test_a_withdrawn_request_takes_its_dialog_away(self):
        self.wayland()
        self.ask()
        self.tick()
        holder = self.capture.holder
        self.capture.request.unlink()
        status = self.tick()
        self.assertEqual(holder.signals, [signal.SIGTERM])
        self.assertEqual((status["gate"], status["consent_request"]), ("consent_needed", ""))
        self.assertIsNone(self.capture.holder)

    def test_a_portal_that_fails_answers_the_request_and_nothing_is_recorded(self):
        self.wayland()
        self.ask()
        self.tick()
        status = self.answer(error="portal unavailable")
        self.assertEqual((status["consent_request"], status["consent"]), ("one", "needed"))
        self.assertEqual((status["portal"], status["error"]), ("error", "portal unavailable"))
        self.assertTrue(self.stopped())
        self.tick()
        self.assertEqual(len(self.holders), 1)

    def test_on_kde_another_screen_can_be_chosen_while_one_is_recorded(self):
        for desktop, anew in (("gnome", False), ("kde", True)):
            with self.subTest(desktop), \
                    mock.patch.object(linux, "desktops", return_value=[desktop]):
                before = self.share()
                self.ask(desktop)
                status = self.tick()
                self.assertIs(self.capture.holder is not before, anew)
                self.assertEqual(status["consent_request"], "" if anew else desktop)
                if anew:
                    self.assertEqual(before.signals, [signal.SIGTERM])
                    self.assertEqual(self.capture.holder.args[-1], "ask")
                    status = self.answer(consent="granted")
                    self.assertEqual((status["gate"], status["consent_request"]),
                                     ("recording", desktop))
                self.capture.close()
                self.capture.answered = ""

    def test_after_a_choice_that_is_no_screen_nothing_is_tried_before_the_person_asks(self):
        self.wayland()
        self.ask()
        self.tick()
        self.answer(error=linux.NOT_THEIRS)
        self.capture.again_at = 0
        status = self.tick()
        self.assertEqual((status["gate"], status["consent"], status["error"]),
                         ("consent_needed", "needed", linux.NOT_THEIRS))
        self.assertEqual(len(self.holders), 1)
        self.ask("two")
        self.tick()
        self.assertEqual([holder.args[-1] for holder in self.holders], ["ask", "ask"])

    def test_an_error_is_no_refusal_so_a_saved_permission_is_used_again_after_it(self):
        self.wayland()
        self.capture.token.write_text("saved")
        self.ask()
        self.tick()
        self.answer(error="portal unavailable")
        self.tick()
        self.assertEqual(len(self.holders), 1)
        self.capture.again_at = 0
        self.tick()
        self.assertEqual([holder.args[-1] for holder in self.holders], ["ask", "restore"])

    def test_a_holder_that_ends_without_a_word_answers_the_request_and_is_not_tried_again(self):
        # As when it is killed before it can answer.
        self.wayland()
        self.ask()
        self.tick()
        self.capture.holder.says.close()
        status = self.tick()
        self.assertEqual((status["consent_request"], status["consent"]), ("one", "needed"))
        self.assertEqual((status["portal"], status["error"]),
                         ("error", "the portal holder gave no answer"))
        self.assertFalse(self.capture.request.exists())
        self.assertTrue(self.stopped())
        self.tick()
        self.assertEqual(len(self.holders), 1)

    def test_one_feeder_serves_a_wayland_share_across_files_and_a_pause_ends_both(self):
        self.wayland()
        self.ask()
        self.tick()
        holder = self.capture.holder
        env = holder.options["env"]
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-3")
        # The holder is this module run as a program, so it must find the package.
        self.assertEqual(recorder.helper_environment(dict(env)), env)
        self.assertEqual(holder.args, recorder.helper(
            "linux", "hold", self.capture.socket, self.capture.token, self.capture.pause, "ask",
            python=sys.executable))
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        feeder = self.video.feeder
        self.assertEqual(feeder.args, recorder.helper(
            "linux", "feed", self.capture.socket, 30, 2, 28, "veryfast", python=sys.executable))
        self.assertEqual(self.video.encoder, "x264enc")
        self.assertIsNone(self.audio.feeder)
        sound = self.audio.proc
        for writer in self.writers:
            writer.segment_started_at -= 301
        self.tick()
        # A feeder of its own for the next file would have no picture until the screen changes.
        self.assertIs(self.video.feeder, feeder)
        self.assertEqual(feeder.signals, [])
        self.assertIs(self.audio.proc, sound)
        self.assertIs(self.capture.holder, holder)
        self.assertEqual(holder.signals, [])
        self.capture.pause.touch()
        holder.returncode = 0    # the share ended as well, at the system's sharing indicator
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"], status["error"]),
                         ("paused", "closed", ""))
        self.assertTrue(self.stopped())
        self.assertEqual(holder.signals, [signal.SIGTERM])
        self.assertIsNone(self.capture.holder)

    def test_a_request_while_the_share_is_open_is_answered_without_a_dialog(self):
        holder = self.share()
        self.ask("two")
        status = self.tick()
        self.assertEqual((status["consent_request"], status["consent"]), ("two", "granted"))
        self.assertFalse(self.capture.request.exists())
        self.assertEqual(self.holders, [holder])
        self.assertTrue(self.recording())

    def test_a_holder_that_dies_stops_the_recording_and_is_replaced_from_the_token(self):
        holder = self.share()
        holder.returncode = 1
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"], status["error"]),
                         ("share_ended", "closed", "the portal holder exited"))
        self.assertTrue(self.stopped())
        self.tick()
        self.assertEqual(len(self.holders), 1, "the login can be over, which is looked at first")
        self.capture.closed_at = time.monotonic() - 1
        self.tick()
        self.assertEqual(len(self.holders), 2)
        self.assertEqual(self.capture.holder.args[-1], "restore")
        status = self.answer(consent="granted")
        self.assertEqual((status["gate"], status["error"]), ("recording", ""))

    def test_a_lock_ends_the_share_without_a_pause_and_the_unlock_restores_it(self):
        holder = self.share()
        self.wayland(LockedHint="yes")
        holder.say(closed=True)
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"]), ("locked", "closed"))
        self.assertEqual(holder.signals, [signal.SIGTERM])
        self.assertTrue(self.stopped())
        # The moment at which a share that the desktop ended is judged.
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertFalse(self.capture.pause.exists())
        self.assertEqual(len(self.holders), 1)
        self.wayland()
        self.tick()
        again = self.capture.holder
        self.assertIsNot(again, holder)
        self.assertEqual(again.args[-1], "restore")
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        self.assertTrue(self.recording())

    def test_a_lock_screen_on_hyprland_stops_both_writers_though_logind_is_not_told(self):
        # Hyprland answers only for the instance that the session names.
        self.program("hyprctl", """
            test "$*" = "-j monitors" || exit 1
            test "$HYPRLAND_INSTANCE_SIGNATURE" = instance_1 || exit 1
            cat monitors.json""")

        def monitors(locked):
            reasons = ["LOCK"] * locked + ["WINDOWED", "CANDIDATE"]
            self.fact("monitors.json", json.dumps(
                [{"name": "Virtual-1", "dpmsStatus": True, "solitaryBlockedBy": reasons}]))

        self.login("wayland", environment="WAYLAND_DISPLAY=wayland-1\n"
                                          "HYPRLAND_INSTANCE_SIGNATURE=instance_1")
        monitors(False)
        self.capture.token.write_text("saved")
        self.tick()
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        holder = self.capture.holder
        self.assertTrue(self.recording())
        monitors(True)
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"]), ("locked", "closed"))
        self.assertEqual(holder.signals, [signal.SIGTERM])
        self.assertTrue(self.stopped())
        monitors(False)
        self.tick()
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        self.assertTrue(self.recording())

    def test_the_persons_stop_at_the_sharing_indicator_becomes_a_pause_after_a_moment(self):
        holder = self.share()
        holder.say(closed=True)
        before = time.monotonic()
        status = self.tick()
        after = time.monotonic()
        self.assertEqual((status["gate"], status["portal"]), ("share_ended", "closed"))
        self.assertFalse(self.capture.pause.exists())
        self.assertIsNone(self.capture.holder)
        # Three seconds after a moment within this pass, however long the pass took.
        self.assertGreaterEqual(self.capture.closed_at, before + 3)
        self.assertLessEqual(self.capture.closed_at, after + 3)
        # Three seconds on, logind shows neither a lock nor the end of the login.
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertTrue(self.capture.pause.exists())
        self.assertEqual(len(self.holders), 1)

    def test_a_share_that_ended_with_a_change_of_the_screens_is_opened_again_at_once(self):
        """As at a dock, where a call can be going on. Nothing is left to be found out: who ends a
        share by hand does not take a screen away."""
        holder = self.share()
        holder.say(closed=True, why="displays")
        status = self.tick()
        self.assertEqual((status["gate"], status["share_ended"]), ("opening", False))
        self.assertTrue(self.stopped())
        self.assertIsNot(self.capture.holder, holder)
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.assertEqual(self.answer(consent="granted")["gate"], "recording")
        self.assertTrue(self.recording())
        self.assertFalse(self.capture.pause.exists())

    def test_what_the_holder_says_brings_the_next_pass_at_once(self):
        """How the opening of the share went, and that the share is over. The sound does not go on
        for long behind a lock then."""
        self.wayland()
        self.capture.token.write_text("saved")
        self.tick()
        self.assertFalse(self.capture.changed())
        self.capture.holder.say(consent="granted")
        self.assertTrue(self.capture.changed(), "it has just been opened")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertFalse(self.capture.changed())
        self.capture.holder.say(closed=True, why="dark")
        for _ in range(2):
            self.assertTrue(self.capture.changed(), "the next pass has yet to read it")
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.assertTrue(self.stopped())
        self.assertFalse(self.capture.changed())

    def test_what_else_brings_the_next_pass_is_no_lock(self):
        """A pass that waits for a program ends the sound at a lock, and it is in no file until the
        next one. For other devices and headphones that would be a loss: their pass begins the new
        file of the sound before it ends the present one."""
        holder = self.share()

        def said():
            return self.capture.changed(), self.capture.is_locked()
        self.assertEqual(said(), (False, False))
        with mock.patch.object(self.capture.hears, "changed", return_value=True):
            self.assertEqual(said(), (True, False))
        with mock.patch.object(self.capture, "_headset_turns", return_value=True):
            self.assertEqual(said(), (True, False))
        with mock.patch.object(self.capture, "slept_from", 1.0):
            self.assertEqual(said(), (True, False))
        holder.say(screens=2)
        self.assertEqual(said(), (True, False))
        # The holder ends once the share is over.
        holder.returncode = 0
        self.assertEqual(said(), (True, True))

    def test_after_a_sleep_nobody_knows_yet_whether_an_x_display_is_locked(self):
        """Its feeder tells of a lock, and none has looked since. On Wayland the desktop ends the
        share for one."""
        def said():
            return self.capture.is_locked(), self.capture.awaits_a_look()
        asleep, awake = 0.0, linux.awake
        for begins, x11 in ((self.tick, True), (self.share, False)):
            with self.subTest(x11=x11):
                begins()
                self.assertEqual(said(), (False, False))
                asleep += 3600.0
                with mock.patch.object(linux, "awake", lambda: awake() + asleep):
                    self.assertEqual(said(), (x11, False))
                    self.tick()
                    self.assertEqual(said(), (False, x11), "the pass after the wake")
                    self.tick()
                    self.assertEqual(said(), (False, False), "every other one")

    def test_a_share_whose_holder_has_ended_is_over(self):
        holder = self.share()
        self.assertFalse(self.capture.changed())
        holder.says.close()
        self.assertTrue(self.capture.changed())

    def test_a_feeder_without_a_picture_has_the_share_opened_again(self):
        holder = self.share()
        # A second reader of the same share would have no picture either until the screen
        # changes.
        self.video.feeder.returncode = linux.NO_PICTURE
        status = self.tick()
        self.assertEqual(status["error"], "no picture from the Wayland stream")
        self.assertEqual(holder.signals, [signal.SIGHUP])
        self.assertFalse(self.video.alive())
        self.video.next_start_at = 0
        status = self.answer(consent="granted")
        self.assertEqual((status["gate"], status["error"]), ("recording", ""))
        self.assertTrue(self.video.alive())
        self.assertIs(self.capture.holder, holder)

    def test_a_share_that_the_desktop_ends_while_it_is_opened_again_is_ended_and_no_fault(self):
        holder = self.share()
        self.video.feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(holder.signals, [signal.SIGHUP])
        # The desktop ended the session in that moment. The holder then says so, and not
        # how a new opening went: there was none.
        holder.say(closed=True)
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"], status["consent"], status["error"]),
                         ("share_ended", "closed", "granted", ""))
        self.assertIsNone(self.capture.holder)
        self.assertTrue(self.stopped())
        # It is judged as a share that ended while it was open: the person's own stop is a
        # pause.
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(len(self.holders), 1)

    def test_a_feeder_that_needs_a_new_file_has_the_share_opened_again(self):
        holder = self.share()
        self.video.feeder.returncode = linux.NEW_FILE
        before = time.time()
        status = self.tick()
        after = time.time()
        self.assertEqual(status["error"], "")
        self.assertEqual(holder.signals, [signal.SIGHUP])
        self.assertFalse(self.video.alive())
        # The writer is held back for a second, in which the holder opens its new session.
        # The second begins when the feeder's end is noted, which is within this pass, and
        # the pass lasts as long as the encoder takes to end.
        self.assertGreaterEqual(self.video.next_start_at, before + 1)
        self.assertLessEqual(self.video.next_start_at, after + 1)
        self.video.next_start_at = 0
        self.answer(consent="granted")
        self.assertTrue(self.video.alive())


class PortalSession(Desktop):
    """The holder against a portal made of mocks, its signals delivered by a stub main loop."""

    def setUp(self):
        super().setUp()
        self.token = self.root / "state" / "portal-token"
        self.token.parent.mkdir()
        self.dbus = mock.Mock(DBusException=RuntimeError, ObjectPath=str, UInt32=int)
        self.dbus.Dictionary.side_effect = lambda values, signature: values
        self.bus = self.dbus.SessionBus.return_value
        self.bus.get_unique_name.return_value = ":1.23"
        # The kernel tells of no monitor, whatever this computer has: on Plasma a dark one is waited
        # for.
        self.enterContext(mock.patch.object(monitors, "CONNECTORS", self.root / "none"))
        # GNOME's answer about the screens that are on: one, at the left end of the desktop.
        self.bus.call_blocking.return_value = 1, [], [
            (0, 0, 1.0, 0, True, [("DP-1", "maker", "model", "0x01")], {})], {}
        self.glib = mock.Mock()
        self.loop = self.glib.MainLoop.return_value
        # The `GLibUnix` of a newer binding, for the tests that give it to the holder.
        self.unix = mock.Mock(spec=["signal_add"])
        self.portal = linux.Portal(self.dbus, self.glib)
        # This one listens for an interrupt by now. A test counts what it does itself.
        self.glib.unix_signal_add.reset_mock()
        self.cast = self.portal.cast
        self.server = mock.Mock()
        self.address = self.root / "runtime" / "holder.sock"

    def happening(self, events, holder):
        """Call `holder`. Each time it enters the main loop, the next of `events` happens: a
        response of the portal as `(code, results)`, "timeout", "closed" for the desktop ending
        the session, or the number of a signal sent to the holder. When the holder waits to
        hear whether the screen is dark, nobody knows, and no event is used up. Returns what
        `holder` returned and what it said on its standard output.
        """
        coming = iter(events)
        ask = self.bus.send_message_with_reply

        def happen():
            if ask.called:
                asked = [call.args[1] for call in ask.call_args_list]
                ask.reset_mock()
                for answered in asked:
                    answered(mock.Mock(get_args_list=list))
                return
            event = next(coming)
            if isinstance(event, tuple):
                self.bus.add_signal_receiver.call_args.args[0](*event)
            elif event == "timeout":
                self.glib.timeout_add.call_args.args[1]()
            elif event == "closed":
                self.bus.add_signal_receiver.call_args.args[0]({})
            else:
                asked = (self.glib.unix_signal_add, self.unix.signal_add)
                handlers = [call.args[2] for source in asked for call in source.call_args_list
                            if call.args[1] == event]
                handlers[-1]()

        self.loop.run.side_effect = happen
        said = io.StringIO()
        with redirect_stdout(said):
            result = holder()
        said = [json.loads(line) for line in said.getvalue().splitlines()]
        for line in said:
            if "closed" in line:
                self.assertIsInstance(line.pop("at"), float, "when the share ended")
        return result, [line for line in said if line != GIVEN]

    def hold(self, *events, interactive=False):
        return self.happening(events, lambda: linux.hold(
            self.portal, self.server, self.token, interactive))[1]

    def hold_program(self, mode, *events, unix=None, more=()):
        """The program `hold` run in this process, with the mocks as its D-Bus and GLib
        bindings: a binding without a `GLibUnix`, unless `unix` is one. `more` are words that
        follow the `mode`. Returns its exit code and what it said."""
        namespaces = {"GLib": self.glib} | ({} if unix is None else {"GLibUnix": unix})
        bindings = {"dbus": self.dbus, "dbus.lowlevel": self.dbus.lowlevel,
                    "dbus.mainloop": self.dbus.mainloop,
                    "dbus.mainloop.glib": self.dbus.mainloop.glib, "gi": mock.Mock(),
                    "gi.repository": mock.Mock(spec=list(namespaces), **namespaces)}
        with mock.patch.dict(sys.modules, bindings):
            return self.happening(events, lambda: linux.run_holder(
                str(self.address), str(self.token), str(self.root / "paused"), mode, *more))

    @staticmethod
    def opening(token):
        """The portal's responses to the three calls that open a session."""
        return [(0, {"session_handle": "/session"}), (0, {}),
                (0, {"streams": [(46, {})], "restore_token": token})]

    def test_every_token_is_saved_before_serving_and_used_for_the_next_opening(self):
        self.token.write_text("old")
        saved = []
        self.glib.io_add_watch.side_effect = lambda *_: saved.append(self.token.read_text())
        said = self.hold(*self.opening("first"), signal.SIGHUP,
                         *self.opening("second"), signal.SIGTERM)
        self.assertEqual(said, [{"consent": "granted"}, {"consent": "granted"}])
        self.assertEqual(saved, ["first", "second"])
        self.assertEqual(stat.S_IMODE(self.token.stat().st_mode), 0o600)
        self.assertEqual([path.name for path in self.token.parent.iterdir()], ["portal-token"])
        # Each session is closed: the first before its replacement opens, the second at the end.
        self.assertEqual(self.dbus.Interface.return_value.Close.call_count, 2)
        chosen = [call.args[1] for call in self.cast.SelectSources.call_args_list]
        self.assertEqual([options["restore_token"] for options in chosen], ["old", "first"])
        for options in chosen:
            self.assertEqual(
                (options["types"], options["cursor_mode"], options["persist_mode"]), (1, 1, 2))
            self.assertIs(options["multiple"], False)

    def test_a_new_choice_that_the_desktop_is_not_to_remember_takes_the_earlier_one_away(self):
        """A person takes the tick away in the dialog, and the portal gives no token. The next start
        would bring back what they had chosen before, which can be more than now."""
        self.token.write_text("old")
        self.assertEqual(self.hold(*self.opening(""), signal.SIGTERM, interactive=True),
                         [{"consent": "granted"}])
        self.assertEqual(list(self.token.parent.iterdir()), [])

    def test_a_portal_that_gives_no_new_token_for_the_saved_one_leaves_that(self):
        self.token.write_text("old")
        self.assertEqual(self.hold(*self.opening(""), signal.SIGTERM), [{"consent": "granted"}])
        self.assertEqual(self.token.read_text(), "old")

    def test_a_share_that_the_desktop_does_not_remember_is_not_opened_again_by_itself(self):
        """That would show a dialog for which nobody has asked."""
        self.assertEqual(self.hold(*self.opening(""), signal.SIGHUP, interactive=True),
                         [{"consent": "granted"}, {"consent": "needed"}])
        self.assertEqual(self.cast.CreateSession.call_count, 1)

    def test_a_restore_whose_dialog_nobody_answers_is_withdrawn_after_two_minutes(self):
        said = self.hold(*self.opening("unused")[:2], "timeout")
        self.assertEqual(said, [{"consent": "needed"}])
        self.assertEqual({call.args[0] for call in self.glib.timeout_add.call_args_list}, {120000})
        # The binding has a time of its own for a call, which would be shorter.
        self.assertEqual(self.cast.Start.call_args.kwargs["timeout"], 120)
        # Each call had its timer. Those of the two that were answered are taken back; the
        # one that fired is gone by itself.
        self.assertEqual(self.glib.timeout_add.call_count, 3)
        self.assertEqual(self.glib.source_remove.call_count, 2)
        handle = self.cast.Start.call_args.args[-1]["handle_token"]
        self.bus.get_object.assert_any_call(
            linux.BUS, f"{linux.DESKTOP}/request/1_23/{handle}", introspect=False)
        self.assertIn(linux.REQUEST, [call.args[1] for call in self.dbus.Interface.call_args_list])
        # The request that got no answer, and the session.
        self.assertEqual(self.dbus.Interface.return_value.Close.call_count, 2)
        self.assertEqual(list(self.token.parent.iterdir()), [])

    def test_the_desktop_ending_the_share_is_reported_and_a_dialog_has_no_deadline(self):
        # The holder only reports the close. A lock ends a share as well, and only the
        # supervisor can tell the two apart.
        said = self.hold(*self.opening("new"), "closed", interactive=True)
        self.assertEqual(said, [{"consent": "granted"}, {"closed": True, "why": ""}])
        # The one time measured is the second until the holder looks again at why it ended.
        self.assertEqual([call.args[0] for call in self.glib.timeout_add.call_args_list], [1000])
        self.assertEqual([path.name for path in self.token.parent.iterdir()], ["portal-token"])

    def test_a_portal_that_is_gone_is_not_called_for_the_share_that_it_had_open(self):
        """A logout stops the portal. A call would start it anew, where no desktop is."""
        self.bus.name_has_owner.side_effect = lambda name: name != linux.BUS
        for end, last in (("closed", [{"closed": True, "why": ""}]), (signal.SIGTERM, [])):
            with self.subTest(end):
                self.bus.get_object.reset_mock()
                self.assertEqual(self.hold(*self.opening("new"), end),
                                 [{"consent": "granted"}, *last])
                self.assertEqual(self.bus.get_object.call_args_list, [])
                self.assertEqual(self.dbus.Interface.return_value.Close.call_count, 0)

    def test_nor_for_a_dialog_that_went_with_it(self):
        self.bus.name_has_owner.return_value = False
        self.assertEqual(self.hold(*self.opening("unused")[:2], "timeout"),
                         [{"consent": "needed"}])
        self.assertEqual(self.dbus.Interface.return_value.Close.call_count, 0)

    def test_a_share_opened_again_does_not_wait_for_a_person(self):
        said = self.hold(*self.opening("first"), signal.SIGHUP,
                         *self.opening("second"), signal.SIGTERM, interactive=True)
        self.assertEqual(said, [{"consent": "granted"}, {"consent": "granted"}])
        # No deadline for the dialog the person asked for; one for each call after it.
        self.assertEqual(self.glib.timeout_add.call_count, 3)

    def test_canceling_the_dialog_is_a_denial(self):
        said = self.hold(*self.opening("unused")[:2], (1, {}), interactive=True)
        self.assertEqual(said, [{"consent": "denied"}])
        self.assertEqual(list(self.token.parent.iterdir()), [])

    def choosing(self, *types):
        """The portal's responses to an opening in which screens of these types were chosen."""
        begun = self.opening("theirs")
        begun[2] = 0, {"streams": [(46 + number, {"size": (1920, 1080), "source_type": kind})
                                   for number, kind in enumerate(types)],
                       "restore_token": "theirs"}
        return begun

    def test_a_screen_that_the_portal_has_made_is_refused_and_its_permission_not_kept(self):
        """The portal's interface has the type 4 for it. KDE's dialog has it as its first entry. A
        permission for it that an earlier JobOS has saved goes too, because the desktop shows its
        dialog to nobody who has one."""
        for interactive, before in ((True, None), (True, "old"), (False, "old")):
            with self.subTest(interactive=interactive, before=before):
                if before:
                    self.token.write_text(before)
                self.dbus.Interface.return_value.Close.reset_mock()
                said = self.hold(*self.choosing(4), interactive=interactive)
                self.assertEqual(said, [{"error": linux.NOT_THEIRS}])
                self.assertEqual(list(self.token.parent.iterdir()), [])
                # The desktop takes that screen away with the session.
                self.assertEqual(self.dbus.Interface.return_value.Close.call_count, 1)
        self.assertEqual(self.hold(*self.choosing(1, 4), interactive=True),
                         [{"error": linux.NOT_THEIRS}])

    def test_a_monitor_is_shared(self):
        self.assertEqual(self.hold(*self.choosing(1), signal.SIGTERM, interactive=True),
                         [{"consent": "granted"}])
        self.assertEqual(self.token.read_text(), "theirs")

    def several(self, there, *events, mode="ask", more=()):
        """The holder of a GNOME that `there` says has the extension that tells its windows. Returns
        what it said, and the options with which each session was asked for."""
        self.cast.SelectSources.reset_mock()
        with mock.patch.object(gnome_extension, "records_all", return_value=there):
            _, said = self.hold_program(mode, *events, signal.SIGTERM, more=more)
        return said, [call.args[1] for call in self.cast.SelectSources.call_args_list]

    def test_several_screens_can_be_chosen_where_they_are_recorded(self):
        for there, more, several in ((True, (), True), (False, (), False),
                                     (True, ("main",), False), (True, ("all",), True)):
            with self.subTest(there=there, more=more):
                _, [options] = self.several(there, *self.opening("next"), more=more)
                self.assertIs(options["multiple"], several)

    def test_the_pointer_is_in_the_picture_except_on_gnome(self):
        """There a screen that goes would end the login with every open program."""
        for names, pointer in ((["ubuntu", "gnome"], 1), (["gnome"], 1), (["kde"], 2),
                               (["sway"], 2), ([], 2)):
            self.desktops.return_value = names
            for saved in (False, True):
                with self.subTest(names, saved=saved):
                    self.cast.SelectSources.reset_mock()
                    self.token.unlink(missing_ok=True)
                    if saved:
                        self.token.write_text("old")
                    self.hold(*self.opening("next"), signal.SIGTERM, interactive=not saved)
                    [chosen] = self.cast.SelectSources.call_args_list
                    self.assertEqual(chosen.args[1].get("restore_token"), "old" if saved else None)
                    self.assertEqual(chosen.args[1]["cursor_mode"], pointer)

    def test_on_gnome_one_screen_and_several_are_shared_without_the_pointer(self):
        for there, mode in ((False, "ask"), (True, "ask"), (True, "restore")):
            with self.subTest(there=there, mode=mode):
                self.token.write_text("old")
                _, [options] = self.several(there, *self.opening("next"), mode=mode)
                self.assertEqual((options["multiple"], options["cursor_mode"]), (there, 1))

    def test_whoever_asks_for_the_dialog_there_chooses_anew(self):
        """With the saved permission the portal would show none."""
        for there, mode, given in ((True, "ask", None), (True, "restore", "old"),
                                   (False, "ask", "old")):
            with self.subTest(there=there, mode=mode):
                Permissions(self.token, True).forget()
                self.token.write_text("old")
                said, [options] = self.several(there, *self.opening("next"), mode=mode)
                self.assertEqual(options.get("restore_token"), given)
                self.assertEqual([answer["consent"] for answer in said], ["granted"])
                self.assertEqual(self.token.read_text(), "next")
                # The desktop has not said which screen that is, so the permission has no name.
                self.assertEqual(Permissions(self.token, there).kept(), [(None, "next")])

    def test_a_no_in_that_dialog_ends_the_earlier_permission(self):
        for there, kept in ((True, False), (False, True)):
            self.token.write_text("old")
            said, _ = self.several(there, *self.opening("unused")[:2], (1, {}))
            self.assertEqual((said, self.token.exists()), ([{"consent": "denied"}], kept))

    def test_every_stream_of_a_session_is_handed_on(self):
        streams = [(46, {"position": (0, 0), "size": (1920, 1080)}),
                   (47, {"position": (1920, 0), "size": (1280, 1024)})]
        begun = self.opening("next")
        begun[2] = (0, {"streams": streams, "restore_token": "next"})
        with mock.patch.object(linux.Portal, "serve", return_value="stopped") as serves:
            self.several(True, *begun)
        self.assertEqual(serves.call_args.args[1], [
            linux.Stream(46, (0, 0, 1920, 1080)), linux.Stream(47, (1920, 0, 1280, 1024))])

    def test_the_program_serves_on_a_socket_only_its_user_can_reach_and_removes_it(self):
        served = []
        self.glib.io_add_watch.side_effect = lambda *_: served.append(self.address.stat().st_mode)
        code, said = self.hold_program("ask", *self.opening("first"), signal.SIGTERM)
        self.assertEqual((code, said), (0, [{"consent": "granted"}]))
        [mode] = served
        self.assertTrue(stat.S_ISSOCK(mode))
        self.assertEqual(stat.S_IMODE(mode), 0o600)
        self.assertFalse(self.address.exists())
        self.assertEqual(self.token.read_text(), "first")
        self.assertFalse((self.root / "paused").exists())
        # The signals of the bus arrive through the main loop that `serve` runs.
        self.dbus.mainloop.glib.DBusGMainLoop.assert_called_once_with(set_as_default=True)
        # "ask" shows the dialog, which has no deadline; "restore" has one for each call.
        self.glib.timeout_add.assert_not_called()
        self.hold_program("restore", *self.opening("second"), signal.SIGTERM)
        self.assertEqual(self.glib.timeout_add.call_count, 3)

    def test_whoever_asks_for_the_dialog_of_kde_chooses_anew_and_one_screen(self):
        """It offers a part of the screen as well. Opened from the permission for that, the share
        would be that part again."""
        self.desktops.return_value = ["kde"]
        for mode, given in (("ask", None), ("restore", "old")):
            with self.subTest(mode):
                self.token.write_text("old")
                said, [options] = self.several(False, *self.opening("next"), mode=mode)
                self.assertEqual((options.get("restore_token"), options["multiple"]),
                                 (given, False))
                self.assertEqual(said, [{"consent": "granted"}])
                self.assertEqual(self.token.read_text(), "next")
        said, _ = self.several(False, *self.opening("unused")[:2], (1, {}))
        self.assertEqual((said, self.token.exists()), ([{"consent": "denied"}], False))

    def test_the_program_tells_its_supervisor_why_it_failed(self):
        self.dbus.SessionBus.side_effect = RuntimeError("no session bus")
        code, said = self.hold_program("restore")
        self.assertEqual((code, said), (1, [{"error": "no session bus"}]))
        self.assertFalse(self.address.exists())

    def test_a_permission_that_the_disk_does_not_take_is_told_and_is_no_refusal(self):
        """The answer of the file system, and the permissions from before are there still."""
        with mock.patch.object(gnome_extension, "records_all", return_value=True):
            self.hold_program("ask", *self.opening("first"), signal.SIGTERM)
            kept = {file.name: file.read_text() for file in self.token.parent.iterdir()}
            refused = PermissionError(13, "Permission denied", str(self.token))
            with mock.patch.object(linux.files, "write_atomic", side_effect=refused):
                code, said = self.hold_program("ask", *self.opening("second"))
        self.assertEqual((code, said), (1, [{"error": str(refused)}]))
        self.assertIn(str(self.token), said[0]["error"])
        self.assertEqual({file.name: file.read_text() for file in self.token.parent.iterdir()},
                         kept)
        self.assertTrue(kept)

    def test_the_program_says_which_binding_its_interpreter_lacks(self):
        """The holder runs with the interpreter that was found for it. One without the
        desktop's bindings holds no share, and its answer is what the status then reports."""
        there = {"dbus": self.dbus, "dbus.lowlevel": self.dbus.lowlevel,
                 "dbus.mainloop": self.dbus.mainloop,
                 "dbus.mainloop.glib": self.dbus.mainloop.glib}
        for lacking, modules in (("dbus", {"dbus": None}),
                                 ("gi.repository", dict(there, **{"gi.repository": None}))):
            with self.subTest(lacking), mock.patch.dict(sys.modules, modules):
                code, said = self.happening((), lambda: linux.run_holder(
                    str(self.address), str(self.token), str(self.root / "paused"), "ask"))
                self.assertEqual(code, 1)
                [answer] = said
                self.assertEqual(list(answer), ["error"])
                self.assertIn(f"the interpreter {sys.executable} lacks", answer["error"])
                self.assertIn(f"import of {lacking} halted", answer["error"])
                self.assertIn("apt install python3-dbus python3-gi", answer["error"])
                self.assertIn('"holder_python"', answer["error"])
                self.assertFalse(self.address.exists())

    def test_a_newer_binding_gives_the_signals_under_the_name_it_does_not_warn_about(self):
        """PyGObject 3.56 has the source for a Unix signal as `GLibUnix.signal_add`. Each time
        the older name in `GLib` is as much as looked up there, the binding warns that it is
        deprecated, on the standard error of a holder and so in the recorder's log."""
        glib = mock.Mock(spec=["MainLoop", "io_add_watch", "source_remove", "PRIORITY_DEFAULT",
                               "IO_IN"])
        glib.io_add_watch.return_value = 10
        self.unix.signal_add.side_effect = [9, 11, 12]
        portal = linux.Portal(self.dbus, glib, self.unix)
        portal.session = "/session"

        def hang_up():
            [handler] = [call.args[2] for call in self.unix.signal_add.call_args_list
                         if call.args[1] == signal.SIGHUP]
            handler()

        glib.MainLoop.return_value.run.side_effect = hang_up
        self.assertEqual(portal.serve(self.server, 46), "reopen")
        self.assertEqual([call.args[:2] for call in self.unix.signal_add.call_args_list],
                         [(glib.PRIORITY_DEFAULT, signal.SIGINT),
                          (glib.PRIORITY_DEFAULT, signal.SIGHUP),
                          (glib.PRIORITY_DEFAULT, signal.SIGTERM)])
        # The one for the interrupt stays for as long as the holder lives.
        self.assertEqual([call.args for call in glib.source_remove.call_args_list],
                         [(10,), (11,), (12,)])

    def test_a_binding_whose_unix_namespace_lacks_that_name_keeps_the_older_one(self):
        """PyGObject 3.50 has a `GLibUnix` too, and in it the source for a signal under a
        third name only."""
        unix = mock.Mock(spec=["signal_add_full"])
        portal = linux.Portal(self.dbus, self.glib, unix)
        portal.session = "/session"
        self.assertEqual(portal.serve(self.server, 46), "stop")
        self.assertEqual([call.args[1] for call in self.glib.unix_signal_add.call_args_list],
                         [signal.SIGINT, signal.SIGHUP, signal.SIGTERM])
        unix.signal_add_full.assert_not_called()

    def test_the_program_gives_the_portal_the_unix_namespace_of_its_binding(self):
        code, said = self.hold_program("restore", *self.opening("first"), signal.SIGTERM,
                                       unix=self.unix)
        self.assertEqual((code, said), (0, [{"consent": "granted"}]))
        self.assertEqual(self.unix.signal_add.call_count, 3)
        self.glib.unix_signal_add.assert_not_called()

    def test_the_unix_namespace_is_asked_for_by_its_version_before_it_is_imported(self):
        """A namespace that is imported without a version makes the binding warn as well. A
        binding without the namespace says so at either step, and then has none."""
        unix, steps = self.unix, []

        class Repository:
            @property
            def GLibUnix(self):
                steps.append("imported")
                return unix

        gi = mock.Mock()
        gi.require_version.side_effect = lambda *asked: steps.append(asked)
        with mock.patch.dict(sys.modules, {"gi": gi, "gi.repository": Repository()}):
            self.assertIs(linux.glib_unix(), unix)
        self.assertEqual(steps, [("GLibUnix", "2.0"), "imported"])
        without = {"gi": mock.Mock(), "gi.repository": mock.Mock(spec=["GLib"])}
        with mock.patch.dict(sys.modules, without):
            self.assertIsNone(linux.glib_unix())
        gi.require_version.side_effect = ValueError("Namespace GLibUnix not available")
        with mock.patch.dict(sys.modules, {"gi": gi, "gi.repository": Repository()}):
            self.assertIsNone(linux.glib_unix())
        with mock.patch.dict(sys.modules, {"gi": None}):
            self.assertIsNone(linux.glib_unix())

    def test_every_feeder_gets_a_connection_of_its_own_and_the_portal_is_asked_for_none(self):
        """The portal can stand still over that question for minutes, and with it every program
        that asks the portal for something. A socket of this test stands for PipeWire's."""
        self.portal.session = "/session"
        self.pipewire_tells("Stream/Output/Video")
        received = []

        def two_feeders_connect():
            for content in (b"one", b"two"):
                ours, theirs = socket.socketpair()
                with ours, theirs:
                    self.server.accept.return_value = (ours, None)
                    self.glib.io_add_watch.call_args.args[3]()
                    fd, stream = linux.receive_remote(theirs)
                    with os.fdopen(fd, "rb") as connection:
                        # As the one that the portal gives. PipeWire's library reads it so.
                        self.assertFalse(os.get_blocking(connection.fileno()))
                        with pipewire.accept()[0] as end:
                            end.sendall(content)
                        received.append((stream, connection.read()))

        self.loop.run.side_effect = two_feeders_connect
        with self.pipewire() as pipewire:
            self.assertEqual(self.portal.serve(self.server, [linux.Stream(46)]), "stop")
        # The other programs of the person are on that connection too, with their cameras, and one
        # of them can have the number 46 as soon as this stream has ended.
        there = linux.Stream(46, None, 1234)
        self.assertEqual(received, [(there, b"one"), (there, b"two")])
        self.assertEqual((self.facts / "asked").read_text(), "46\n", "one look for all of them")
        self.assertEqual(self.cast.OpenPipeWireRemote.call_count, 0)

    def pipewire(self):
        """A socket of this test in PipeWire's usual place."""
        there = socket.socket(socket.AF_UNIX)
        there.bind(str(self.root / "runtime" / "pipewire-0"))
        there.listen()
        return there

    def pipewire_tells(self, kind):
        """What PipeWire says of the object with the number 46, and that it was asked."""
        self.fact("stream", json.dumps([{"id": 46, "info": {"props": {
            "media.class": kind, "object.serial": 1234}}}]))
        self.program("pw-dump", 'echo "$*" >> asked; cat stream')

    def test_without_a_socket_of_pipewire_there_the_portal_gives_the_connection(self):
        self.pipewire_tells("Stream/Output/Video")
        self.connected_by_the_portal()

    def test_and_so_it_does_where_the_stream_has_no_number_that_is_given_once(self):
        """Nothing else is on the connection of the portal, so its number is enough there."""
        for tells in ("", "Video/Source"):
            with self.subTest(tells), self.pipewire():
                if tells:
                    self.pipewire_tells(tells)
                self.connected_by_the_portal()
            (self.root / "runtime" / "pipewire-0").unlink()

    def connected_by_the_portal(self):
        # File descriptors really cross a socket here; there is no listener and no PipeWire.
        self.portal.session = "/session"
        self.cast.OpenPipeWireRemote.reset_mock()
        received = []

        def two_feeders_connect():
            for content in (b"one", b"two"):
                ours, theirs = socket.socketpair()
                with ours, theirs:
                    self.server.accept.return_value = (ours, None)
                    reading, writing = os.pipe()
                    os.write(writing, content)
                    os.close(writing)
                    self.cast.OpenPipeWireRemote.return_value.take.return_value = reading
                    self.glib.io_add_watch.call_args.args[3]()
                    # The holder keeps no copy of a connection it has given away.
                    with self.assertRaises(OSError):
                        os.fstat(reading)
                    fd, stream = linux.receive_remote(theirs)
                    with os.fdopen(fd, "rb") as connection:
                        received.append((stream, connection.read()))

        self.loop.run.side_effect = two_feeders_connect
        self.assertEqual(self.portal.serve(self.server, [linux.Stream(46)]), "stop")
        self.assertEqual(received, [(linux.Stream(46), b"one"), (linux.Stream(46), b"two")])
        self.assertEqual(self.cast.OpenPipeWireRemote.call_count, 2)


class Feeder(Desktop):
    """The feeder's copying, with a shell script in place of GStreamer."""

    def encode(self, patience, out=None):
        """Feed from a file that stands for the PipeWire connection. Returns the exit code and
        what was written for ffmpeg. The process that stood for GStreamer is kept as
        `self.gstreamer`, as the feeder left it, and the seconds that the feeder was ready
        to wait for the stream, one wait after the other, as `self.waits`."""
        (self.facts / "connection").write_bytes(b"encoded")
        self.fd = os.open(self.facts / "connection", os.O_RDONLY)
        out = io.BytesIO() if out is None else out
        started, popen = [], subprocess.Popen
        self.waits, select = [], linux.select.select

        def launch(*arguments, **options):
            started.append(popen(*arguments, **options))
            return started[-1]

        def wait(readers, writers, others, seconds):
            self.waits.append(seconds)
            return select(readers, writers, others, seconds)

        with mock.patch.object(subprocess, "Popen", launch), \
                mock.patch.object(linux.select, "select", wait):
            code = linux.encode(self.fd, linux.Stream(46), "15", "3", "27", "veryfast",
                                time.monotonic() + patience, out)
        [self.gstreamer] = started
        return code, out.getvalue()

    @staticmethod
    def key_frame(description):
        """A key frame as the byte stream carries it: the description of the pictures, which
        holds their size, then the parameters of the picture and the picture."""
        return b"\0\0\1\x67" + description + b"\0\0\1\x68parameters\0\0\1\x65picture"

    def test_gstreamer_gets_the_connection_and_the_pipeline(self):
        self.program("gst-launch-1.0", """
            echo "$@" > started
            for argument; do
                case "$argument" in fd=*) exec cat "/proc/self/fd/${argument#fd=}" ;; esac
            done""")
        self.assertEqual(self.encode(30), (0, b"encoded"))
        started = (self.facts / "started").read_text().split()
        self.assertEqual(
            started, linux.pipeline(self.fd, linux.Stream(46), "15", "3", "27", "veryfast")[1:])

    def test_a_stream_without_a_first_byte_has_a_deadline_and_an_exit_code_of_its_own(self):
        self.assertEqual(linux.FIRST_PICTURE_SECONDS, 20)
        # A stream that stays open for half a minute and brings nothing.
        self.program("gst-launch-1.0", "exec sleep 30")
        self.assertEqual(self.encode(0.1), (linux.NO_PICTURE, b""))
        # GStreamer does not stay behind, waiting for a source that never comes: the feeder
        # interrupted it and saw it end. That was while its stream was open, so the feeder
        # gave up at its deadline and not at the end of the stream, whatever time this
        # computer took to start the script and to end it.
        self.assertEqual(self.gstreamer.returncode, -signal.SIGINT)
        # The one wait of the feeder was for what was left of its tenth of a second.
        [wait] = self.waits
        self.assertLessEqual(wait, 0.1)
        # A stream that ends without a byte is no picture either. This one ends by itself,
        # long before the deadline.
        self.program("gst-launch-1.0", "exit 0")
        self.assertEqual(self.encode(30), (linux.NO_PICTURE, b""))
        self.assertEqual(self.gstreamer.returncode, 0)

    def test_a_holder_that_hangs_up_without_a_connection_is_a_fault_the_feeder_can_report(self):
        ours, theirs = socket.socketpair()
        with theirs:
            ours.close()
            with self.assertRaises(OSError):
                linux.receive_remote(theirs)

    def test_pictures_of_another_size_end_the_feeder_before_they_reach_ffmpeg(self):
        large, small = self.key_frame(b"large"), self.key_frame(b"small")
        (self.facts / "large").write_bytes(large)
        (self.facts / "small").write_bytes(small)
        self.program("gst-launch-1.0", """
            cat large; sleep 0.2; cat large; sleep 0.2; cat small
            exec sleep 10""")
        self.assertEqual(self.encode(5), (linux.NEW_FILE, large + large))

    def test_a_stream_that_falls_silent_ends_the_feeder(self):
        # The stream repeats the last picture while nothing changes, so silence is a fault.
        self.assertEqual(linux.SLEPT_SECONDS, 5)
        self.program("gst-launch-1.0", "echo before; exec sleep 30")
        with mock.patch.object(linux, "SLEPT_SECONDS", 0.3):
            self.assertEqual(self.encode(30), (linux.NEW_FILE, b"before\n"))
        # After its first picture the feeder gave the stream that long for the next, once,
        # and ended GStreamer while the stream was open: it did not wait for the end.
        self.assertEqual(self.waits[1:], [0.3])
        self.assertEqual(self.gstreamer.returncode, -signal.SIGINT)

    def passes(self, held_up=0.0, slept=0.0, said=1000.0, sets=0.0):
        """The feeder's exit code and what it wrote where that passes between two pictures. The
        wall clock says `said` at first, and is set forward by `sets` seconds with that."""
        # The second picture comes when the feeder has passed the first one on, however long
        # this computer lets the feeder wait for its turn.
        self.program("gst-launch-1.0", """
            echo before
            until [ -e passed-on ]; do sleep 0.05; done
            echo after""")
        passed_on = self.facts / "passed-on"
        passed_on.unlink(missing_ok=True)

        class Out(io.BytesIO):
            def flush(self):
                passed_on.touch()

        out, monotonic = Out(), time.monotonic

        def after(seconds):
            return seconds if out.getvalue() else 0.0
        with mock.patch.object(linux, "awake", lambda: 50.0 + after(held_up + slept)), \
                mock.patch.object(linux.time, "monotonic", lambda: monotonic() + after(held_up)), \
                mock.patch.object(linux.time, "time",
                                  lambda: said + after(held_up + slept + sets)):
            return self.encode(30, out)

    def test_a_sleep_of_the_computer_ends_the_feeder(self):
        for held_up, slept in ((0, 8), (0, 3600), (8, 8), (61, 0)):
            with self.subTest(held_up=held_up, slept=slept):
                self.assertEqual(self.passes(held_up, slept), (linux.NEW_FILE, b"before\n"))

    def test_a_clock_that_was_set_ends_the_feeder(self):
        for sets in (-3600.0, -360.0, -5.1, 5.1, 3600.0):
            with self.subTest(sets=sets), contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(self.passes(sets=sets), (linux.NEW_FILE, b"before\n"))
                self.assertIn("the clock was set", said.getvalue())

    def test_a_feeder_that_had_no_turn_goes_on_unless_a_file_was_to_begin_meanwhile(self):
        """And so it does where the clock made a small step."""
        for passed, ends in (({"held_up": 8}, False), ({"held_up": 30}, False),
                             ({"slept": 4}, False), ({"sets": 4.9}, False),
                             ({"sets": -4.9}, False), ({"held_up": 8, "said": 1195.0}, True),
                             ({"held_up": 1, "said": 1199.5}, False)):
            with self.subTest(**passed):
                self.assertEqual(self.passes(**passed), (
                    linux.NEW_FILE, b"before\n") if ends else (0, b"before\nafter\n"))


class FeederProgram(Desktop):
    """The program `feed`, started the way a supervisor starts it."""

    def setUp(self):
        super().setUp()
        self.address = self.root / "runtime" / "holder.sock"
        self.program("gst-launch-1.0", """
            for argument; do
                case "$argument" in fd=*) exec cat "/proc/self/fd/${argument#fd=}" ;; esac
            done""")

    def feeder(self):
        started = subprocess.Popen(
            recorder.helper("linux", "feed", self.address, 30, 2, 28, "veryfast"),
            cwd=self.root, env=recorder.helper_environment(dict(os.environ)),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            preexec_fn=started_by_a_recorder)
        self.addCleanup(started.kill)
        return started

    def fed(self, stream, read=True):
        """A feeder that a holder gave a connection carrying `stream`. With `read` false,
        nobody reads what the feeder writes."""
        (self.facts / "connection").write_bytes(stream)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as holder:
            holder.bind(str(self.address))
            holder.listen()
            holder.settimeout(20)
            feeder = self.feeder()
            if not read:
                feeder.stdout.close()
            with holder.accept()[0] as client:
                linux.send_remote(client, os.open(self.facts / "connection", os.O_RDONLY), 46)
        return feeder

    def test_it_takes_a_connection_from_the_holder_and_writes_the_stream(self):
        feeder = self.fed(b"encoded")
        written, complaints = feeder.communicate(timeout=60)
        self.assertEqual((feeder.returncode, written, complaints), (0, b"encoded", b""))

    def test_without_a_holder_it_asks_for_a_new_session(self):
        feeder = self.feeder()
        written, complaints = feeder.communicate(timeout=60)
        self.assertEqual((feeder.returncode, written), (linux.NO_PICTURE, b""))
        self.assertIn(b"Wayland feeder:", complaints)

    def test_gstreamer_does_not_outlive_a_feeder_that_is_killed(self):
        self.program("gst-launch-1.0", "echo $$ > gstreamer; echo started; exec sleep 30")
        feeder = self.fed(b"")
        with feeder.stdout, feeder.stderr:
            self.assertEqual(feeder.stdout.readline(), b"started\n")
            gstreamer = int((self.facts / "gstreamer").read_text())
            feeder.kill()
            feeder.wait(timeout=60)
        patience = time.monotonic() + 10
        while runs(gstreamer) and time.monotonic() < patience:
            time.sleep(0.05)
        self.assertFalse(runs(gstreamer))

    def test_an_interrupt_from_the_terminal_ends_the_feeder_without_a_traceback(self):
        """Ctrl-C in the terminal that started the recorder reaches every process of it at
        once: the recorder, which stops its feeder anyway, and the feeder itself."""
        self.program("gst-launch-1.0", "echo $$ > gstreamer; echo started; exec sleep 30")
        feeder = self.fed(b"")
        with feeder.stdout, feeder.stderr:
            self.assertEqual(feeder.stdout.readline(), b"started\n")
            gstreamer = int((self.facts / "gstreamer").read_text())
            feeder.send_signal(signal.SIGINT)
            code, complaints = feeder.wait(timeout=60), feeder.stderr.read()
        self.assertEqual((code, complaints), (0, b""))
        # Its end is the end of ffmpeg's input, and GStreamer went with it.
        patience = time.monotonic() + 10
        while runs(gstreamer) and time.monotonic() < patience:
            time.sleep(0.05)
        self.assertFalse(runs(gstreamer))

    def test_a_reader_that_went_away_is_no_reason_for_a_new_session(self):
        feeder = self.fed(bytes(200_000), read=False)
        with feeder.stderr:
            code, complaints = feeder.wait(timeout=60), feeder.stderr.read()
        # It fails, but with neither of the exit codes that have the share opened again.
        self.assertNotIn(code, (0, linux.NO_PICTURE, linux.NEW_FILE))
        self.assertNotIn(b"Wayland feeder:", complaints)


PORTAL = {
    "dbus/lowlevel.py": '''class MethodCallMessage:
    """A question to a service. The stand-in for the bus gives it back as its own answer,
    which says nothing."""

    def __init__(self, *to):
        pass

    def set_auto_start(self, start):
        pass

    def append(self, *arguments):
        pass

    def get_args_list(self):
        return []
''',
    "dbus/mainloop/__init__.py": "",
    "dbus/mainloop/glib.py": "def DBusGMainLoop(set_as_default=False):\n    pass\n",
    "dbus/__init__.py": '''\"\"\"A stand-in for the D-Bus binding, on a real GLib main loop.

Its portal answers every call of an opening at once, as a desktop does that restores a
share. With a file named in PORTAL_ASKS it answers none, as while its dialog is open, and
makes that file when it is asked.
\"\"\"
import os
from pathlib import Path

from gi.repository import GLib

ObjectPath, UInt32 = str, int
ANSWERS = {"CreateSession": {"session_handle": "/session"}, "SelectSources": {},
           "Start": {"streams": [(46, {})], "restore_token": "new"}}


class DBusException(Exception):
    pass


def Dictionary(values, signature=None):
    return values


class SessionBus:
    def __init__(self):
        self.receivers = []

    def get_unique_name(self):
        return ":1.23"

    def get_object(self, name, path, introspect=True):
        return self

    def name_has_owner(self, name):
        return True

    def add_signal_receiver(self, receiver, **match):
        self.receivers.append(receiver)
        return self

    def call_blocking(self, *question, timeout):
        raise DBusException("the desktop does not tell its screens")

    def send_message_with_reply(self, message, answered, timeout_s=-1, require_main_loop=False):
        GLib.idle_add(lambda: answered(message))

    def remove(self):
        pass


class Remote:
    \"\"\"A connection to the session's stream, as the portal hands one over.\"\"\"

    def take(self):
        reading, writing = os.pipe()
        os.write(writing, b"stream")
        os.close(writing)
        return reading


class Interface:
    def __init__(self, bus, name):
        self.bus = bus

    def Close(self, timeout=None):
        pass

    def OpenPipeWireRemote(self, session, options, timeout=None):
        return Remote()

    def __getattr__(self, method):
        def call(*arguments, reply_handler=None, error_handler=None, timeout=None):
            asks = os.environ.get("PORTAL_ASKS")
            if asks:
                Path(asks).touch()
                return
            receiver = self.bus.receivers[-1]
            GLib.idle_add(lambda: receiver(0, ANSWERS[method]) and False)
        return call
''',
}
"""The files of a stand-in for the D-Bus binding, by their names under an import path."""


@linux_only
class HolderProgram(unittest.TestCase):
    """The program `hold`, started the way a supervisor starts it, with stand-ins for the
    desktop's bindings first on its import path. Nothing here reaches a bus or a portal."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.address = self.root / "holder.sock"

    def with_glib(self):
        """An interpreter that has the GLib bindings, as the one that runs a holder has."""
        for python in (sys.executable, linux.SYSTEM_PYTHON):
            try:
                tried = subprocess.run([python, "-c", "from gi.repository import GLib"],
                                       capture_output=True)
            except OSError:
                continue
            if tried.returncode == 0:
                return python
        self.skipTest("needs an interpreter with the GLib bindings (gi)")

    def holder(self, bindings, mode="restore", python=sys.executable, **environment):
        """A holder whose interpreter finds the files of `bindings`, by name, before any
        binding of its own."""
        for name, text in bindings.items():
            module = self.root / "bindings" / name
            module.parent.mkdir(parents=True, exist_ok=True)
            module.write_text(text)
        # No PipeWire of the computer that runs the tests is found there.
        env = recorder.helper_environment(
            {**os.environ, "XDG_RUNTIME_DIR": str(self.root), **environment})
        env["PYTHONPATH"] = os.pathsep.join([str(self.root / "bindings"), env["PYTHONPATH"]])
        started = subprocess.Popen(
            recorder.helper("linux", "hold", self.address, self.root / "portal-token",
                            self.root / "paused", mode, python=python),
            cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, bufsize=0, preexec_fn=started_by_a_recorder)
        for cleanup in (started.stderr.close, started.stdout.close, started.wait, started.kill):
            self.addCleanup(cleanup)
        return started

    def serving(self):
        """A holder that has opened its session and serves it."""
        saved = (self.root / "portal-token").exists()
        holder = self.holder(PORTAL, python=self.with_glib())
        for expected in (*[GIVEN] * saved, {"consent": "granted"}):
            ready = select.select([holder.stdout], [], [], 20)[0]
            said = holder.stdout.readline() if ready else b""
            if said == json.dumps(expected).encode() + b"\n":
                continue
            holder.kill()
            self.fail(f"the holder does not serve: {said!r} {holder.stderr.read()!r}")
        # It says so before it serves. A feeder that got its connection was served from
        # inside the loop, where the holder listens for signals as well.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as feeder:
            feeder.settimeout(20)
            feeder.connect(str(self.address))
            fd, stream = linux.receive_remote(feeder)
        with os.fdopen(fd, "rb") as connection:
            self.assertEqual((stream, connection.read()), (linux.Stream(46), b"stream"))
        return holder

    def test_an_interrupt_from_the_terminal_ends_a_serving_holder_as_a_request_to_stop_does(self):
        """Ctrl-C in the terminal that started the recorder reaches the holder as well. It
        ends as when the supervisor ends it: the session closed, the socket gone, no word."""
        for asked in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(asked.name):
                holder = self.serving()
                holder.send_signal(asked)
                said, complaints = holder.communicate(timeout=60)
                self.assertEqual((holder.returncode, said, complaints), (0, b"", b""))
                self.assertFalse(self.address.exists())

    def test_an_interrupt_while_the_dialog_is_open_ends_the_holder_without_a_traceback(self):
        asked = self.root / "asked"
        holder = self.holder(PORTAL, mode="ask", python=self.with_glib(), PORTAL_ASKS=str(asked))
        patience = time.monotonic() + 20
        while not asked.exists() and time.monotonic() < patience:
            time.sleep(0.02)
        self.assertTrue(asked.exists(), "the holder asked the portal for a session")
        time.sleep(0.2)     # by now it waits for the answer
        holder.send_signal(signal.SIGINT)
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((holder.returncode, said, complaints), (0, b"", b""))
        self.assertFalse(self.address.exists())

    def test_an_interpreter_without_a_binding_answers_in_one_line_and_no_traceback(self):
        holder = self.holder({"dbus.py": "raise ModuleNotFoundError(\"No module named 'dbus'\", "
                                         "name='dbus')\n"})
        said, complaints = holder.communicate(timeout=60)
        self.assertEqual((holder.returncode, complaints), (1, b""))
        [answer] = [json.loads(line) for line in said.splitlines()]
        self.assertIn("(No module named 'dbus')", answer["error"])
        self.assertFalse(self.address.exists())


HOLDER_LOOP = """
import os, signal, socket, sys
from unittest import mock
from gi.repository import GLib
from jobos.client.recorder import linux

dbus = mock.Mock(DBusException=RuntimeError)
dbus.Dictionary.side_effect = lambda values, signature: values
dbus.SessionBus.return_value.get_unique_name.return_value = ":1.23"
portal = linux.Portal(dbus, GLib, linux.glib_unix())
portal.session = "/session"
reading, writing = os.pipe()
os.write(writing, b"stream")
os.close(writing)
portal.cast.OpenPipeWireRemote.return_value.take.return_value = reading
# Whoever is asked whether the screen is dark answers without a word about it.
portal.bus.send_message_with_reply.side_effect = lambda message, whom, *_, **__: GLib.idle_add(
    lambda: whom(mock.Mock(get_args_list=list)))
# Said from inside the loop, when the signals are already being listened for.
GLib.idle_add(lambda: print("serving", flush=True))
if "closed" in sys.argv[2:]:
    GLib.idle_add(lambda: portal.bus.add_signal_receiver.call_args.args[0]({}))
if "stopped" in sys.argv[2:]:
    GLib.idle_add(lambda: os.kill(os.getpid(), signal.SIGTERM))
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
    server.bind(sys.argv[1])
    server.listen()
    print(portal.serve(server, [linux.Stream(46)]), flush=True)
"""


@linux_only
class HolderLoop(unittest.TestCase):
    """`Portal.serve` on a real GLib main loop, in a process of its own as the holder is.

    The bus stays a mock, so nothing here reaches a portal. The process is run by an
    interpreter that has the GLib bindings, which need not be the one that runs the tests: a
    recorder in a virtual environment starts its holder the same way.
    """

    @classmethod
    def setUpClass(cls):
        for python in (sys.executable, "/usr/bin/python3"):
            try:
                tried = subprocess.run([python, "-c", "from gi.repository import GLib"],
                                       capture_output=True)
            except OSError:
                continue
            if tried.returncode == 0:
                cls.python = python
                return
        raise unittest.SkipTest("needs an interpreter with the GLib bindings (gi)")

    def serving(self, *arguments):
        """A holder that serves. Returns the process and the address of its socket."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        address = os.path.join(directory.name, "holder.sock")
        holder = subprocess.Popen(
            [self.python, "-B", "-c", HOLDER_LOOP, address, *arguments],
            # No PipeWire of the computer that runs the tests is found there.
            env=recorder.helper_environment(dict(os.environ, XDG_RUNTIME_DIR=directory.name)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        for cleanup in (holder.stderr.close, holder.stdout.close, holder.wait, holder.kill):
            self.addCleanup(cleanup)
        ready = select.select([holder.stdout], [], [], 20)[0]
        said = holder.stdout.readline() if ready else b""
        if said != b"serving\n":
            holder.kill()
            self.fail(f"the holder did not serve: {said!r} {holder.stderr.read()!r}")
        return holder, address

    def outcome(self, holder):
        said, complaints = holder.communicate(timeout=20)
        self.assertEqual((holder.returncode, complaints), (0, b""))
        return said.decode().strip()

    def test_a_feeder_gets_its_connection_and_sighup_asks_for_a_new_session(self):
        holder, address = self.serving()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as feeder:
            feeder.settimeout(20)
            feeder.connect(address)
            fd, stream = linux.receive_remote(feeder)
        with os.fdopen(fd, "rb") as connection:
            self.assertEqual((stream, connection.read()), (linux.Stream(46), b"stream"))
        holder.send_signal(signal.SIGHUP)
        self.assertEqual(self.outcome(holder), "reopen")

    def test_sigterm_ends_the_serving(self):
        holder, _ = self.serving()
        holder.send_signal(signal.SIGTERM)
        self.assertEqual(self.outcome(holder), "stop")

    def test_the_desktop_ending_the_session_is_told_apart(self):
        holder, _ = self.serving("closed")
        self.assertEqual(self.outcome(holder), "closed")

    def test_the_end_of_the_session_is_told_also_where_a_stop_follows_it_at_once(self):
        holder, _ = self.serving("closed", "stopped")
        self.assertEqual(self.outcome(holder), "closed")


def cutting_ffmpeg(capture, directory, period):
    """The ffmpeg of a writer whose feeder lasts: the capture module's arguments for the
    stream, then the supervisor's own for files that ffmpeg cuts on the clock."""
    _, arguments = capture.video_arguments()
    writer = supervisor.Writer("video", ring.VIDEO,
                               {"root": str(directory), "segment_seconds": period}, None)
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *arguments,
            *writer._segment_args()]


def packets(path):
    shown = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "packet=stream_index,size,pts_time,flags",
        "-of", "json", str(path)])
    return json.loads(shown)["packets"]


class Encoders(unittest.TestCase):
    """A ring directory and a capture module on a Wayland session, for real encoders to be
    tried on generated pictures."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ring = Path(directory.name) / "ring"
        self.ring.mkdir()
        self.capture, _ = recorder_of(settings(Path(directory.name)))
        self.capture.session = ("5", "wayland")

    def cut(self, stream):
        """Have ffmpeg cut files from `stream`. Returns the packets of each file in turn."""
        subprocess.run(cutting_ffmpeg(self.capture, self.ring, 300), input=stream, check=True,
                       timeout=60, env=dict(os.environ, TZ="UTC"))
        return [packets(self.ring / segment.name) for segment in ring.list_segments(self.ring)]


@linux_only
@needs_ffmpeg
class SegmentFiles(Encoders):
    """What a real ffmpeg makes of the arguments, fed with a generated stream."""

    def test_a_bare_h264_stream_and_two_absent_devices_make_readable_files(self):
        # A generated stream has no times of its own, like the feeder's output.
        stream = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=30",
            "-frames:v", "30", "-c:v", "libx264", "-tune", "zerolatency", "-f", "h264", "-"])
        self.assertEqual(sum(len(file) for file in self.cut(stream)), 30)

        with mock.patch.object(linux, "defaults", return_value=(("", ""), ("", ""))):
            inputs = self.capture.audio_inputs()
        far, near = self.capture.audio_maps
        sound = self.ring / ring.segment_name("a", T0)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        *inputs, "-map", far, "-map", near, "-c:a", "libopus", "-b:a", "40k",
                        "-ac", "1", "-t", "1", "-f", "matroska", str(sound)],
                       check=True, timeout=30)
        sizes = {}
        for packet in packets(sound):
            index = packet["stream_index"]
            sizes[index] = sizes.get(index, 0) + int(packet["size"])
        self.assertEqual(sorted(sizes), [0, 1])
        self.assertGreater(min(sizes.values()), 0)

    def test_a_live_stream_is_cut_on_the_clock_and_written_without_delay(self):
        """The writer gets half a second of pictures to begin its first file with, and the
        live stream once that file's period is over. A first file that is begun right after
        a boundary ends at the next key frame. Here they come every half second, so the
        file after it could be begun, and named, in the same second."""
        def screen_of(seconds):
            return ["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i",
                    "color=size=128x72:rate=30", "-t", seconds, "-c:v", "libx264", "-tune",
                    "zerolatency", "-g", "15", "-flush_packets", "1", "-f", "h264", "-"]

        reading, writing = os.pipe()
        writer = subprocess.Popen(cutting_ffmpeg(self.capture, self.ring, 2), stdin=reading,
                                  env=dict(os.environ, TZ="UTC"))
        self.addCleanup(writer.kill)
        os.close(reading)
        with os.fdopen(writing, "wb") as stream:
            subprocess.run(screen_of("0.5"), stdout=stream, check=True)
            # A minute, which only a writer that hangs uses up.
            patience = time.monotonic() + 60
            while not (begun := ring.list_segments(self.ring)):
                self.assertLess(time.monotonic(), patience, "the writer began no file")
                time.sleep(0.02)
            boundary = (begun[0].start // 2 + 1) * 2
            time.sleep(max(0.0, boundary + 0.1 - time.time()))
            screen = subprocess.Popen(screen_of("6"), stdout=stream)
        self.addCleanup(screen.kill)
        written, grew_at, waits, seen = 0, None, [], {}
        while screen.poll() is None:
            segments = ring.list_segments(self.ring)
            for segment in segments:
                seen.setdefault(segment.name, time.time())
            # The live stream fills the files after the first one.
            size = sum(segment.size for segment in segments[1:])
            if size > written:
                if grew_at is not None:
                    waits.append(time.monotonic() - grew_at)
                written, grew_at = size, time.monotonic()
            time.sleep(0.05)
        self.assertEqual((screen.wait(20), writer.wait(20)), (0, 0))
        self.assertTrue(waits)
        self.assertLess(max(waits), 1.7, "a still screen stayed in ffmpeg's queue")
        segments = ring.list_segments(self.ring)
        self.assertGreaterEqual(len(segments), 3)
        count = 0
        for segment in segments:
            file = packets(self.ring / segment.name)
            count += len(file)
            # Every file begins with a key frame at time zero.
            self.assertEqual(float(file[0]["pts_time"]), 0)
            self.assertTrue(file[0]["flags"].startswith("K"), file[0])
        self.assertEqual(count, 195)
        # The first file begins when the stream does, and every later one is named by the
        # boundary that ended the file before it. Where this computer was late to begin a
        # file, that is a later second, but none after the one in which the file was seen.
        for earlier, later in zip(segments, segments[1:]):
            self.assertLessEqual((earlier.start // 2 + 1) * 2, later.start, later.name)
            self.assertLessEqual(later.start, seen.get(later.name, time.time()), later.name)


@linux_only
class FeederPipeline(Encoders):
    """The feeder's own GStreamer pipeline, with a generated picture in place of a screen."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("gst-launch-1.0") or not shutil.which("gst-inspect-1.0"):
            raise unittest.SkipTest("needs GStreamer")
        for element in ("videotestsrc", "videorate", "videoconvert", "x264enc", "h264parse"):
            if subprocess.run(["gst-inspect-1.0", "--exists", element]).returncode:
                raise unittest.SkipTest(f"needs GStreamer's {element}")

    @staticmethod
    def stream(width, height):
        """Two seconds of a picture of that size, with a key frame every half second, as the
        pipeline writes them. Everything after the source is the feeder's.

        Sixty pictures go in, and the first one is left out. Fifty-nine come out of GStreamer 1.26
        and sixty out of 1.28.
        """
        after_the_source = linux.pipeline(0, linux.Stream(0), 30, 0.5, 28, "veryfast")
        after_the_source = after_the_source[after_the_source.index("!"):]
        return subprocess.check_output(
            ["gst-launch-1.0", "-q", "videotestsrc", "num-buffers=60", "!",
             f"video/x-raw,width={width},height={height},framerate=30/1", *after_the_source],
            stdin=subprocess.DEVNULL, timeout=120)

    def test_every_key_frame_brings_a_description_which_changes_with_the_size(self):
        small, large = self.stream(128, 72), self.stream(160, 90)
        described = linux.DESCRIPTION.findall(small)
        self.assertEqual(len(described), 4, "one for each key frame")
        self.assertEqual(len(set(described)), 1)
        self.assertNotEqual(linux.DESCRIPTION.search(large)[1], described[0])

    @needs_ffmpeg
    def test_all_screens_of_kde_are_encoded_at_an_odd_size_as_well(self):
        """Two of them, of which one has the scale 1.05, were 3048 to 1029."""
        with mock.patch.object(linux, "desktops", return_value=["kde"]):
            for given, encoded in (((305, 103), "304,102"), ((128, 72), "128,72")):
                with self.subTest(given):
                    film = self.ring / "film.h264"
                    film.write_bytes(self.stream(*given))
                    self.assertEqual(subprocess.check_output(
                        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of",
                         "csv=p=0", str(film)], text=True, timeout=60).strip(), encoded)

    @needs_ffmpeg
    def test_ffmpeg_makes_files_of_the_stream_with_every_picture_dated(self):
        files_cut = self.cut(self.stream(128, 72))
        pictures = [packet for file in files_cut for packet in file]
        self.assertIn(len(pictures), (59, 60))
        # A key frame every fifteen pictures, the first one included.
        self.assertEqual(sum(packet["flags"].startswith("K") for packet in pictures),
                         (len(pictures) + 14) // 15)
        for file in files_cut:
            self.assertEqual(float(file[0]["pts_time"]), 0)
            self.assertTrue(file[0]["flags"].startswith("K"), file[0])
        if len(files_cut) == 1:
            # At thirty pictures a second the last of fifty-nine is dated 58/30 s.
            self.assertAlmostEqual(float(pictures[-1]["pts_time"]),
                                   (len(pictures) - 1) / 30, places=2)


if __name__ == "__main__":
    unittest.main()
