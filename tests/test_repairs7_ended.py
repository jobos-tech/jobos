"""Where a recording ends whose file was never closed, as after a loss of power."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, programs, ring
from jobos.client import pairing, uploader
from jobos.client import run as client_run
from jobos.client.api import Refused
from jobos.client.recorder import supervisor
from jobos.client.uploader import Uploader
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import test_repairs5_unanswered as shared

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")

LIMIT = uploader.PROBE_SECONDS
"""How long the read of a file may take. The tests have a longer one in its place, so that a
busy computer, on which a program takes seconds to start, gets to the answer."""

STAND_IN = '''"""A stand-in for ffprobe. It notes that it was started and with what, and gives the
answer that the test wrote beside it."""
import json
import sys
import time
from pathlib import Path

here = Path(__file__).parent
with open(here / "asked.txt", "a", encoding="utf-8") as asked:
    asked.write(json.dumps(sys.argv[1:]) + "\\n")
answer = json.loads((here / "answer.json").read_text(encoding="utf-8"))
# A complaint, with bytes that are text neither in UTF-8 nor in the usual encoding of Windows.
# One about a file can have such bytes, because it names the path of the file.
sys.stderr.buffer.write(bytes([0x81, 0x8D, 0xFF]))
time.sleep(answer["seconds"])
print(answer["text"])
sys.exit(answer["status"])
'''


class Probe:
    """A stand-in for ffprobe that stands beside an ffmpeg, in a directory of its own."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir()
        self.path = self.program("ffprobe", STAND_IN)
        self.ffmpeg = self.program("ffmpeg", "raise SystemExit('nothing here starts it')\n")
        self.answers(packets=[])

    def program(self, name, code):
        """A file that the system starts as a program, and that runs `code` in Python."""
        script = self.directory / f"{name}.py"
        script.write_text(code, encoding="utf-8")
        if os.name == "nt":
            path = self.directory / f"{name}.bat"
            path.write_text(f'@"{sys.executable}" -B "{script}" %*\n', encoding="utf-8")
        else:
            path = self.directory / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{script}" "$@"\n',
                            encoding="utf-8")
            path.chmod(0o755)
        return str(path)

    def answers(self, packets=(), text=None, status=0, seconds=0):
        """What it prints from now on, `packets` as ffprobe writes them unless a `text` is
        given, its status, and how many seconds it takes."""
        if text is None:
            text = json.dumps({"packets": [
                {"pts_time": f"{begins:.6f}", "duration_time": f"{lasts:.6f}"}
                for begins, lasts in packets]})
        files.write_json(self.directory / "answer.json",
                         {"text": text, "status": status, "seconds": seconds})

    def asked(self):
        """The arguments of every start so far."""
        try:
            said = (self.directory / "asked.txt").read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        return [json.loads(line) for line in said.splitlines()]


class Taking:
    """A server that takes every recording at the first question, and what it was told."""

    def __init__(self):
        self.told = []

    def upload_stands(self, name, digest, total, ended):
        self.told.append((name, ended))
        return {"complete": True, "received": total}


class NeverClosed(unittest.TestCase):
    """A ring with recordings whose last write is as old as the second in their names. On
    Windows the time of the last write is written when a file is closed, so a file that lost
    its writer with the power has the time at which it was made."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.ring = self.tmp / "ring"
        self.ring.mkdir()
        self.probe = Probe(self.tmp / "tools")
        self.server = Taking()
        self.enterContext(mock.patch.object(uploader, "PROBE_SECONDS", 300))

    def recording(self, track="v", start=T0, written=0.0, content=ring.CLUSTER + b"pictures"):
        """A segment that began at `start` and was last written `written` seconds later."""
        name = ring.segment_name(track, start)
        (self.ring / name).write_bytes(content)
        moment = start * 10 ** 9 + int(written * 10 ** 9)
        os.utime(self.ring / name, ns=(moment, moment))
        return name

    def deliver(self, ffprobe=None):
        """One pass over the ring. Returns what the server was told, and holds that nothing
        was said on this computer."""
        sending = Uploader(self.server, self.ring, self.tmp / "uploaded.json",
                           clock=lambda: T0 + 3600.0, ffprobe=lambda: ffprobe or self.probe.path)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.assertNoLogs():
            sending.run_once()
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        return self.server.told

    def test_the_end_is_the_latest_moment_that_a_packet_reaches(self):
        """Of whichever stream it is, wherever in the file it stands, with its length, and
        rounded up to a whole second."""
        name = self.recording()
        self.probe.answers(packets=[(0, 0.1), (207.95, 0.1), (206.0, 0.02)])
        self.assertEqual(self.deliver(), [(name, T0 + 209)])
        [asked] = self.probe.asked()
        self.assertEqual(asked[-1], str(self.ring / name))

    def test_a_length_of_whole_seconds_is_not_rounded_up_to_the_next(self):
        name = self.recording()
        self.probe.answers(packets=[(0, 0.1), (206.9, 0.1)])
        self.assertEqual(self.deliver(), [(name, T0 + 207)])

    def test_a_packet_without_a_time_or_a_length_is_read_for_what_it_has(self):
        name = self.recording()
        self.probe.answers(text=json.dumps({"packets": [
            {"duration_time": "9.000000"}, {"pts_time": "3.500000"},
            {"pts_time": "2.000000", "duration_time": "0.100000"}]}))
        self.assertEqual(self.deliver(), [(name, T0 + 4)])
        # One packet at the very beginning, and nothing after it.
        self.probe.answers(text=json.dumps({"packets": [{"pts_time": "0.000000"}]}))
        name = self.recording("a", written=1.0)
        self.assertEqual(self.deliver()[-1], (name, T0))

    def test_a_file_written_a_second_after_its_name_is_read_and_a_later_one_is_not(self):
        """The time of a file that was closed is where its recording ends, and no program is
        started to find that out."""
        self.probe.answers(packets=[(30, 0.1)])
        for index, (written, ended) in enumerate(((-3.0, 31), (0.0, 31), (0.9, 31), (1.0, 31),
                                                  (1.01, 1), (1.9, 1), (2.0, 2), (240.7, 240))):
            with self.subTest(written=written):
                start, before = T0 + index * ring.PERIOD, len(self.probe.asked())
                name = self.recording(start=start, written=written)
                self.assertEqual(self.deliver()[-1], (name, start + ended))
                self.assertEqual(len(self.probe.asked()) - before, 1 if ended == 31 else 0)

    def test_where_the_length_cannot_be_read_no_end_is_told(self):
        """Nobody knows it then, and nothing is said about it here. The server counts the
        recording to the end of its period."""
        packets = json.dumps({"packets": [{"pts_time": "30.000000", "duration_time": "0.1"}]})
        for what, answer in (("the program fails", {"text": packets, "status": 1}),
                             ("it finds no packet", {"packets": []}),
                             ("it finds nothing at all", {"text": "{}"}),
                             ("no packet has a time", {"text": '{"packets": [{}]}'}),
                             ("a time is no number",
                              {"text": '{"packets": [{"pts_time": "N/A"}]}'}),
                             ("its answer is cut off", {"text": packets[:-2]})):
            with self.subTest(what):
                self.probe.answers(**answer)
                (self.tmp / "uploaded.json").unlink(missing_ok=True)
                before = len(self.probe.asked())
                name = self.recording(written=1.0)
                self.assertEqual(self.deliver()[-1], (name, None))
                self.assertEqual(len(self.probe.asked()) - before, 1)

    def test_without_an_ffprobe_no_end_is_told(self):
        name = self.recording(written=1.0)
        self.assertEqual(self.deliver(str(self.tmp / "no-such-program")), [(name, None)])

    def test_an_ffprobe_that_takes_too_long_is_ended_and_no_end_is_told(self):
        """The one here would answer after five seconds."""
        self.assertEqual(LIMIT, 20)
        self.probe.answers(packets=[(30, 0.1)], seconds=5)
        name = self.recording(written=1.0)
        with mock.patch.object(uploader, "PROBE_SECONDS", 0.5):
            self.assertEqual(self.deliver(), [(name, None)])

    def test_no_window_opens_for_it_on_windows(self):
        """A recorder that was started at login has no console, and the system would open
        one for a console program."""
        self.recording()
        starts = []

        def run(command, **options):
            starts.append(options)
            return subprocess.CompletedProcess(command, 0, "{}", "")

        with mock.patch.object(uploader.programs, "quiet", return_value={"creationflags": 7}), \
                mock.patch.object(uploader.subprocess, "run", run):
            self.deliver()
        self.assertEqual([options["creationflags"] for options in starts], [7])

    def test_a_file_is_read_once_in_a_pass_however_often_it_is_sent(self):
        """The server holds other bytes under the file's name, and then gets it whole."""
        name = self.recording()
        self.probe.answers(packets=[(30, 0.5)])
        told = self.server.told

        class Refusing(Taking):
            def __init__(self):
                self.told = told

            def upload_stands(self, *asked):
                super().upload_stands(*asked)
                if len(told) == 1:
                    raise Refused(422, {"error": "checksum", "received": 0})
                return {"complete": False, "received": 0}

            def upload_piece(self, name, digest, total, first, data, ended):
                told.append((name, ended))
                return {"complete": True, "received": total}

        self.server = Refusing()
        self.assertEqual(self.deliver(), [(name, T0 + 31)] * 3)
        self.assertEqual(len(self.probe.asked()), 1)

    def test_each_of_two_files_is_read_for_itself(self):
        self.probe.answers(packets=[(11, 0.1)])
        sound, picture = self.recording("a", T0 + 1), self.recording("v")
        self.assertEqual(self.deliver(), [(sound, T0 + 13), (picture, T0 + 12)])
        self.assertEqual([asked[-1] for asked in self.probe.asked()],
                         [str(self.ring / sound), str(self.ring / picture)])

    def test_a_file_that_holds_nothing_is_not_read(self):
        """Neither one without a byte nor one with a header alone: neither is sent."""
        self.recording("a", content=b"")
        self.recording("v", content=b"\x1a\x45\xdf\xa3" + bytes(582))
        self.assertEqual(self.deliver(), [])
        self.assertEqual(self.probe.asked(), [])

    def test_an_uploader_that_is_given_no_ffprobe_takes_the_last_write_where_it_tells(self):
        sound, picture = self.recording("a", written=1.01), self.recording("v", written=1.0)
        Uploader(self.server, self.ring, self.tmp / "uploaded.json").run_once()
        self.assertEqual(self.server.told, [(sound, T0 + 1), (picture, None)])


class EveryPlaceThatSends(shared.Computers):
    """Whatever delivers the ring reads such a file with the `ffprobe` that stands beside
    the ffmpeg of the recorder's settings."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(uploader, "PROBE_SECONDS", 300))
        self.probe = Probe(self.client_home / "tools")
        self.probe.answers(packets=[(207.2, 0.1)])
        self.settings({"ffmpeg": self.probe.ffmpeg})

    def settings(self, value):
        (self.client_dirs.config / "recorder.json").write_text(json.dumps(value),
                                                               encoding="utf-8")

    def cut_off(self):
        """A recording in the ring that was never closed."""
        name = self.record("v", T0)
        os.utime(pairing.ring_dir(self.client_dirs) / name, (T0, T0))
        return name

    def assertEnds(self, name, seconds):
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        self.assertEqual([(found["name"], found["ended"]) for found in store.segments("acme")],
                         [(name, T0 + seconds)])

    def test_one_pass_by_hand(self):
        name = self.cut_off()
        self.assertEqual(self.client("upload", "--once")[0], 0)
        self.assertEnds(name, 208)

    def test_the_pass_after_the_recorders_end(self):
        name = self.cut_off()
        with self.at(self.client_home):
            self.assertEqual(client_run.deliver_the_rest(self.client_dirs).sent, [name])
        self.assertEnds(name, 208)

    def test_the_loop_beside_the_recorder(self):
        name = self.cut_off()
        stop = threading.Event()
        # The loop waits between two passes, and here it ends in the place of its first wait.
        with mock.patch.object(stop, "wait", lambda _seconds: stop.set()), \
                self.at(self.client_home), self.assertLogs("jobos.client", level="INFO"):
            client_run.upload_until(stop, self.client_dirs)
        self.assertEnds(name, 208)

    def with_the_tools_on_the_path(self, settings):
        """`jobos client upload --once` beside these settings of the recorder, on a computer
        that finds the stand-in on its `PATH`."""
        name = self.cut_off()
        self.settings(settings)
        with mock.patch.dict(os.environ, {"PATH": str(self.probe.directory) + os.pathsep
                                          + os.environ["PATH"]}):
            code, _, err = self.client("upload", "--once")
        self.assertEqual((code, err), (0, ""))
        self.assertEnds(name, 208)

    def test_a_settings_file_that_the_recorder_refuses_keeps_nothing_from_being_sent(self):
        """The recorder does not start with such a file. What it recorded before is sent, and
        read with the ffprobe that belongs to the ffmpeg it takes without a setting."""
        self.with_the_tools_on_the_path([1, 2])

    def test_nor_does_a_setting_that_names_no_program(self):
        self.with_the_tools_on_the_path({"ffmpeg": 5})


@unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
class WritersThatWereKilled(unittest.TestCase):
    """Both writers as real ffmpeg processes with the recorder's own options for a file,
    ended outright as a loss of power ends them.

    They are given their pictures and samples by the test, counted and at the speed of the
    clock. So it is known up to which moment they recorded, however late this computer lets
    them read it. They are ended once they have written that, but for the last cluster: a
    writer holds back about a second at most.
    """

    SECONDS = 4.3
    RATE = 48000
    PICTURE = 64 * 48 * 3 // 2

    def holds(self, path):
        """The start of the last packet in the file, read apart from the uploader."""
        said = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "packet=pts_time",
                               "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
        return max((float(line.strip(",")) for line in said.split() if line[0].isdigit()),
                   default=0.0)

    def cut_off(self, writer):
        """End a writer outright, with all that it started. On Windows the ffmpeg that a
        package manager installed can be a small program that starts the real one and waits
        for it, as Chocolatey's is. Ending that alone leaves the real one with its file
        open."""
        if os.name == "nt":
            subprocess.run([programs.of_windows("taskkill"), "/PID", str(writer.pid), "/T",
                            "/F"], stdin=subprocess.DEVNULL, capture_output=True)
        writer.kill()       # `terminate` on Windows, SIGKILL elsewhere
        writer.wait()

    def test_their_recordings_end_within_two_seconds_of_them(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "ring"
        root.mkdir()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(tmp.name) / "home")}):
            cfg = dict(supervisor.defaults(), root=str(root), ffmpeg=FFMPEG)
        capture = types.SimpleNamespace(
            lasting=(), audio_maps=("0:a", "0:a"),
            audio_inputs=lambda: ["-f", "s16le", "-ar", str(self.RATE), "-ac", "1", "-i", "-"],
            video_arguments=lambda: ("libx264", [
                "-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", "64x48", "-framerate",
                "10", "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-tune",
                "zerolatency", "-g", "20"]))
        video, audio = supervisor.ring_writers(cfg, io.StringIO())
        video.capture = audio.capture = capture

        began = time.time()
        paths = [root / ring.segment_name(track, began) for track in "va"]
        writers = [subprocess.Popen(command, stdin=subprocess.PIPE)
                   for command in (video.video_command(str(paths[0])),
                                   audio.audio_command(str(paths[1])))]
        for writer in writers:
            self.addCleanup(writer.stdin.close)
            self.addCleanup(writer.wait)
            self.addCleanup(writer.kill)
        # Bytes of one picture and of one sample, and how many of either make a second.
        given, units = [0, 0], ((self.PICTURE, 10), (2, self.RATE))
        gone = 0.0
        while gone < self.SECONDS:
            time.sleep(0.05)
            gone = min(self.SECONDS, time.time() - began)
            for index, (size, rate) in enumerate(units):
                due = int(gone * rate) - given[index]
                writers[index].stdin.write(bytes(due * size))
                writers[index].stdin.flush()
                given[index] += due
        ended = began + self.SECONDS
        # Five minutes, which only a writer that hangs uses up.
        patience = time.monotonic() + 300
        for path in paths:
            while self.holds(path) < self.SECONDS - 1.3:
                self.assertLess(time.monotonic(), patience, f"{path.name} did not fill")
                time.sleep(0.1)
        for writer in writers:
            self.cut_off(writer)

        for path in paths:
            os.utime(path, (int(began), int(began)))
        server = Taking()
        # The limit of the read has its test above. This one is about what is read.
        with mock.patch.object(uploader, "PROBE_SECONDS", 300):
            Uploader(server, root, Path(tmp.name) / "uploaded.json",
                     ffprobe=lambda: FFPROBE).run_once(quiet=0.0)
        self.assertEqual(sorted(name for name, _ in server.told),
                         sorted(path.name for path in paths))
        for name, told in server.told:
            self.assertLessEqual(abs(told - ended), 2, name)


if __name__ == "__main__":
    unittest.main()
