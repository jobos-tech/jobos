import array
import contextlib
import errno
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client.recorder import AlreadyRunning, helper_environment, shared
from jobos.client.recorder import supervisor as S
from jobos.hermes_plugin import tools
from jobos.server import timeline
from tests.zone_case import AFTER, journey, shown

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
TOOLS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FAR_ZONE = "XYZ-13"
"""A time zone thirteen hours ahead of UTC, as the offset that every system's C library reads."""
MARK = b"\xef\xbb\xbf"
"""The byte order mark, as it stands in front of text in UTF-8."""


def put(root, track, start, size=10, mtime=None):
    """A stand-in for a segment: `size` bytes under the name of the segment that starts at
    `start`, last written at `mtime` (at its start if none is given)."""
    path = os.path.join(root, ring.segment_name(track, start))
    with open(path, "wb") as out:
        out.write(b"\0" * size)
    moment = start if mtime is None else mtime
    os.utime(path, (moment, moment))
    return path


def writes_since(writer, moment):
    """Have `writer` be one whose programs have had a file open since that moment."""
    writer.proc = mock.Mock(poll=mock.Mock(return_value=None))
    writer.segment_started_at = moment
    writer.encoders = [(writer.proc, ring.segment_name(writer.prefix, moment))]


def all_written(made):
    """Wait until the thread of the notes has written everything. A pass does so for a quarter of a
    second, and a computer with much else to do can take longer."""
    until = time.monotonic() + 20
    while made.notes.busy():
        if time.monotonic() > until:
            raise AssertionError("the thread of the notes does not end")
        time.sleep(0.005)


def segment_files(root):
    return sorted(name for name in os.listdir(root) if ring.parse_name(name))


class FakeCapture:
    """A capture module's class as far as the supervisor uses it. It notes what it is asked."""

    lasting = ()
    audio_maps = ("[far]", "[near]")

    def __init__(self, cfg, writers, die_with_parent):
        self.cfg, self.writers, self.die_with_parent = cfg, writers, die_with_parent
        self.answer = "screen 1"
        self.asked, self.exits, self.reports, self.written = [], [], [], []

    def set_environment(self, env):
        env["CAPTURE"] = "set"

    def audio_inputs(self):
        return ["-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "-"]

    def video_arguments(self):
        return "fake264", ["-f", "rawvideo", "-i", "-", "-c:v", "fake264"]

    def feeder_command(self, writer_name):
        return ["feeder", writer_name]

    def feeder_exit(self, code, writer_name):
        self.exits.append((code, writer_name))

    def signal(self, desktop_signal):
        self.asked.append("signal")
        self.given = desktop_signal
        return self.answer

    def report(self, segments):
        self.reports.append(segments)
        return {"gate": "recording" if self.answer else "paused"}

    def write_status(self, report):
        self.written.append(report)

    def close(self):
        self.asked.append("close")


class Process:
    """A child that ends as soon as it is signaled."""

    def __init__(self, events=None):
        self.pid = 2 ** 22 + 7
        self.code = None
        self.signals = []
        self.events = events if events is not None else []

    def poll(self):
        return self.code

    def send_signal(self, number):
        self.signals.append(number)
        self.events.append("stop")
        self.code = 0

    def kill(self):
        self.code = -9


class Case(unittest.TestCase):
    """A ring in a temporary directory. Its settings name a display and two sources, so that
    no capture module is loaded, and fix the encoder, so that no test tries this computer's
    GPU. Nothing here reaches a real display or a real installation."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.home = os.path.join(self.tmp, "home")
        self.root = os.path.join(self.tmp, "ring")
        os.mkdir(self.root)
        self.cfg = self.defaults()
        self.cfg.update(
            root=self.root, status_path=os.path.join(self.root, "status.json"),
            log_path=os.path.join(self.tmp, "recorder.log"),
            state_dir=os.path.join(self.tmp, "state"),
            pause_path=os.path.join(self.tmp, "paused"),
            bound_path=os.path.join(self.tmp, "paired"),
            capture="none", display=":7", far_source="far.monitor", near_source="mic",
            video_encoder="libx264", fps=30,
            # The recorder removes old files where the disk has less room than this. A `/tmp` in
            # the memory of a small computer never has the 2 GiB that a real ring asks for.
            min_free_bytes=0)
        # A pair of processes is ended in one of two ways, by the system; `Stopping` tests
        # both. Everything else here runs with the one that signals the encoder.
        self.enterContext(mock.patch.object(S, "WINDOWS", False))
        # Which programs this computer has is no part of these tests: a name in the settings
        # stays a name, unless a test says where the program was found.
        self.enterContext(mock.patch.object(S.programs, "find", return_value=None))
        # Nor is the ffmpeg of this computer asked for its version (`TheWordForTheRate`).
        self.enterContext(mock.patch.object(S.shared, "version_of", return_value=(59, 39)))

    def defaults(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            return S.defaults()

    def new_ring(self, **settings):
        self.cfg.update(settings)
        made = S.Ring(self.cfg)
        self.addCleanup(made.logfh.close)
        self.addCleanup(lambda: made.listening.close())     # the one that it has by then
        if made.lock:
            self.addCleanup(made.lock.close)
        return made

    def capturing_ring(self, **settings):
        """A ring whose capture module is the fake."""
        module = types.SimpleNamespace(Capture=FakeCapture)
        with mock.patch.object(S, "capture_module", return_value=module):
            return self.new_ring(capture="auto", **settings)

    def log_text(self):
        with open(self.cfg["log_path"], encoding="utf-8") as source:
            return source.read()


class Settings(Case):
    def test_defaults_follow_the_directories_of_this_account(self):
        cfg = self.defaults()
        data, state = os.path.join(self.home, "data"), os.path.join(self.home, "state")
        self.assertEqual(cfg["root"], os.path.join(data, "ring"))
        self.assertEqual(cfg["status_path"], os.path.join(data, "ring", "status.json"))
        self.assertEqual(cfg["log_path"], os.path.join(state, "recorder.log"))
        self.assertEqual(cfg["state_dir"], state)
        self.assertEqual(cfg["pause_path"], os.path.join(state, "paused"))
        self.assertEqual(cfg["bound_path"], os.path.join(state, "paired"))
        self.assertEqual(cfg["note_path"], os.path.join(state, "recorder-ring.json"))
        self.assertEqual((cfg["python"], cfg["ffmpeg"], cfg["capture"]),
                         (sys.executable, "ffmpeg", "auto"))
        self.assertEqual(cfg["segment_seconds"], ring.PERIOD)
        # A hardware encoder is used where it works; the CPU is the fallback.
        self.assertEqual(cfg["video_encoder"], "auto")

    def test_no_default_names_a_display_or_a_sound_device(self):
        cfg = self.defaults()
        for key in ("display", "xauthority", "far_source", "near_source"):
            self.assertFalse(cfg[key], key)

    def test_every_system_takes_ten_pictures_a_second(self):
        for platform in ("linux", "darwin", "win32"):
            with mock.patch.object(S.sys, "platform", platform):
                self.assertEqual(self.defaults()["fps"], 10, platform)

    def test_the_settings_file_is_looked_for_in_the_configuration_directory(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            self.assertEqual(str(S.settings_path()),
                             os.path.join(self.home, "config", "recorder.json"))

    def test_the_settings_file_overrides_defaults_and_a_missing_one_is_fine(self):
        path = os.path.join(self.tmp, "recorder.json")
        with open(path, "w", encoding="utf-8") as out:
            json.dump({"segment_seconds": 60, "profile": "another"}, out)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            cfg = S.load_config(path)
            absent = S.load_config(os.path.join(self.tmp, "absent.json"))
            unnamed = S.load_config()
        self.assertEqual(cfg["segment_seconds"], 60)
        self.assertEqual(cfg["max_bytes"], self.defaults()["max_bytes"])
        # There is one profile, whatever a file says.
        self.assertEqual(cfg["profile"], "desktop")
        self.assertEqual(absent, self.defaults())
        self.assertEqual(unnamed, self.defaults())

    def test_a_settings_file_that_is_not_an_object_is_refused(self):
        path = os.path.join(self.tmp, "recorder.json")
        for text in ("[1, 2]", "{broken"):
            with open(path, "w", encoding="utf-8") as out:
                out.write(text)
            with self.assertRaises(ValueError, msg=text):
                S.load_config(path)

    def test_a_settings_file_with_a_byte_order_mark_in_front_is_read(self):
        """Editors and shells on Windows put the mark in front of text that they write as
        UTF-8. Such a file holds what the person wrote, and is read as the same text
        without the mark is."""
        wrote = json.dumps({"segment_seconds": 60, "max_bytes": 12345}).encode("utf-8")
        marked, plain = os.path.join(self.tmp, "marked.json"), os.path.join(self.tmp, "plain.json")
        Path(marked).write_bytes(MARK + wrote)
        Path(plain).write_bytes(wrote)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            cfg = S.load_config(marked)
            unmarked = S.load_config(plain)
        self.assertEqual((cfg["segment_seconds"], cfg["max_bytes"]), (60, 12345))
        self.assertEqual(cfg["min_free_bytes"], self.defaults()["min_free_bytes"],
                         "a key that the file does not name keeps its default")
        self.assertEqual(cfg, unmarked)
        self.assertEqual(dict(self.defaults(), segment_seconds=60, max_bytes=12345), unmarked,
                         "a file without the mark is read as before")

    def test_a_list_behind_a_byte_order_mark_is_refused_as_one_without_it(self):
        path = os.path.join(self.tmp, "recorder.json")
        said = []
        for front in (b"", MARK):
            Path(path).write_bytes(front + b"[1, 2]")
            with self.assertRaises(ValueError) as refused:
                S.load_config(path)
            said.append(str(refused.exception))
        plain, marked = said
        self.assertIn("does not hold a JSON object", plain)
        self.assertEqual(marked, plain, "the mark changed what the file is refused for")


class Listings(Case):
    def test_one_track_is_listed_oldest_first_and_other_files_are_ignored(self):
        put(self.root, "v", T0, 10)
        put(self.root, "v", T0 + 300, 20)
        put(self.root, "a", T0, 5)
        Path(self.root, "status.json").write_text("{}", encoding="utf-8")
        found = S.segments(self.root, "v")
        self.assertEqual([os.path.basename(path) for path, _size, _mtime in found],
                         [ring.segment_name("v", T0), ring.segment_name("v", T0 + 300)])
        self.assertEqual([size for _path, size, _mtime in found], [10, 20])

    def test_a_listing_groups_each_track_oldest_first(self):
        put(self.root, "v", T0 + 300, 20)
        first = put(self.root, "v", T0, 10)
        put(self.root, "a", T0, 5)
        put(self.root, "m", T0, 3)
        Path(self.root, ring.segment_name("v", T0 + 600) + ".part").write_bytes(b"x")
        Path(self.root, "v-1.mkv").write_bytes(b"x")
        listing = S.Listing(self.root, ["v", "a"])
        self.assertEqual([size for _path, size, _mtime in listing.segments("v")], [10, 20])
        self.assertEqual(listing.segments("a"),
                         [(os.path.join(self.root, ring.segment_name("a", T0)), 5, T0)])
        self.assertEqual(listing.segments("m"), [])      # not asked for
        listing.remove(first)
        self.assertEqual([size for _path, size, _mtime in listing.segments("v")], [20])
        absent = S.Listing(os.path.join(self.root, "absent"), ["v"])
        self.assertEqual(absent.segments("v"), [])

    def test_the_file_written_last_comes_last_whatever_its_name(self):
        put(self.root, "a", T0, 1, mtime=T0 + 900)
        put(self.root, "a", T0 + 300, 2, mtime=T0 + 600)
        self.assertEqual([size for _path, size, _mtime in S.segments(self.root, "a")], [2, 1])

    def test_a_directory_that_cannot_be_read_is_an_empty_ring(self):
        put(self.root, "v", T0, 10)
        with mock.patch.object(os, "listdir", side_effect=PermissionError):
            self.assertEqual(S.Listing(self.root, ["v"]).segments("v"), [])

    def test_a_file_that_cannot_be_examined_is_left_out_alone(self):
        put(self.root, "v", T0, 10)
        unreadable = put(self.root, "v", T0 + 300, 20)
        put(self.root, "a", T0 + 300, 5)
        examine = os.stat

        def stat(path, *args, **kwargs):
            if path == unreadable:
                raise PermissionError(path)
            return examine(path, *args, **kwargs)

        with mock.patch.object(os, "stat", stat):
            listing = S.Listing(self.root, ["v", "a"])
        self.assertEqual([size for _path, size, _mtime in listing.segments("v")], [10])
        self.assertEqual([size for _path, size, _mtime in listing.segments("a")], [5])


class Prune(Case):
    def setUp(self):
        super().setUp()
        self.cfg.update(max_bytes=100, min_free_bytes=0)

    def test_deletes_the_oldest_of_both_tracks_until_within_the_limit(self):
        for index in range(6):
            put(self.root, "v", T0 + 300 * index, 30)
            put(self.root, "a", T0 + 300 * index, 5)
        made = self.new_ring()
        made.prune()
        left = segment_files(self.root)
        self.assertLessEqual(sum(os.path.getsize(os.path.join(self.root, n)) for n in left), 100)
        # The newest of each track is still there, and the oldest went first.
        self.assertIn(ring.segment_name("v", T0 + 1500), left)
        self.assertIn(ring.segment_name("a", T0 + 1500), left)
        self.assertNotIn(ring.segment_name("v", T0), left)
        self.assertNotIn(ring.segment_name("a", T0), left)
        self.assertEqual(made.deleted, 12 - len(left))
        self.assertEqual(made.deleted_bytes, 6 * 35 - 75)

    def test_never_deletes_the_file_each_writer_is_writing(self):
        put(self.root, "v", T0, 500)
        put(self.root, "a", T0, 500)
        self.new_ring().prune()
        self.assertEqual(segment_files(self.root),
                         [ring.segment_name("a", T0), ring.segment_name("v", T0)])

    def test_a_disk_with_little_room_is_no_reason_to_delete(self):
        for index in range(4):
            put(self.root, "v", T0 + 300 * index, 10)
        made = self.new_ring(max_bytes=40, min_free_bytes=1)
        with mock.patch.object(S, "disk_free", return_value=0):
            made.see_to_the_room()
        self.assertTrue(made.disk_full)
        made.prune()
        self.assertEqual((len(segment_files(self.root)), made.deleted), (4, 0))
        self.cfg["max_bytes"] = 1
        made.prune()
        self.assertEqual(len(segment_files(self.root)), 2, "the ring's own limit goes on")

    def test_a_segment_that_cannot_be_deleted_ends_the_pruning_of_this_pass(self):
        for index in range(4):
            put(self.root, "v", T0 + 300 * index, 60)
        made = self.new_ring()
        with mock.patch.object(S.os, "remove", side_effect=PermissionError):
            made.prune()
        self.assertEqual((len(segment_files(self.root)), made.deleted), (4, 0))


class WriterPasses(Case):
    """`Writer.tick` with processes that are not real: growth, a standstill, a restart, the
    wait before it, a new file at the boundary."""

    def setUp(self):
        super().setUp()
        self.cfg.update(stall_seconds=10, idle_retry_seconds=30)
        self.logfh = open(self.cfg["log_path"], "a", encoding="utf-8")
        self.addCleanup(self.logfh.close)
        self.writer = S.Writer("video", "v", self.cfg, self.logfh)
        self.clock = [1000.0]
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: self.clock[0]))
        self.sizes = ["1280x720"]
        self.enterContext(mock.patch.object(S, "display_size",
                                            side_effect=lambda *_a: self.sizes[0]))
        self.events, self.processes = [], []
        self.fake_start(self.writer)

    def fake_start(self, writer):
        def start():
            process = Process(self.events)
            self.processes.append(process)
            self.events.append("start")
            writer.proc, writer.feeder = process, None
            writer.encoders.append((process, ring.segment_name(writer.prefix, S.now())))
            writer.started_at = writer.last_growth_at = writer.segment_started_at = S.now()
            writer.display_size_at_start = S.display_size(self.cfg["display"])
            writer.last_seen_bytes = writer.output_bytes()
            writer.restarts += 1
        self.enterContext(mock.patch.object(writer, "start", side_effect=start))

    def grow(self, size):
        put(self.root, "v", T0, size, mtime=self.clock[0])

    def test_starts_when_not_running_and_runs_while_its_file_grows(self):
        state = self.writer.tick(True)
        self.assertEqual(state["state"], "running")
        self.assertEqual(self.writer.restarts, 1)
        for size in (100, 200):
            self.grow(size)
            self.clock[0] += 5
            state = self.writer.tick(True)
            self.assertEqual(state["state"], "running")
        self.assertIsNone(state["idle_since"])
        self.assertEqual(state, {"state": "running", "alive": True, "restarts": 1,
                                 "started_at": 1000.0, "idle_since": None, "silent_since": None,
                                 "last_growth_at": 1010.0,
                                 "newest_bytes": 200})

    def test_a_file_that_stopped_growing_gets_its_writer_restarted_after_a_wait(self):
        self.writer.tick(True)
        self.grow(100)
        self.clock[0] += 5
        self.writer.tick(True)                  # growth seen at 1005
        self.clock[0] += 11                     # 1016: eleven seconds without growth
        state = self.writer.tick(True)
        self.assertEqual(state["state"], "idle")
        self.assertEqual(self.processes[0].signals, [signal.SIGINT])
        self.assertEqual(state["idle_since"], 1005.0)
        # Within the wait: no new process.
        self.clock[0] += 10
        self.assertEqual(self.writer.tick(True)["state"], "waiting")
        self.assertEqual(len(self.processes), 1)
        # After it: started again, and still called idle until its file grows.
        self.clock[0] += 25
        self.assertEqual(self.writer.tick(True)["state"], "idle")
        self.assertEqual(len(self.processes), 2)
        self.grow(300)
        self.clock[0] += 2
        state = self.writer.tick(True)
        self.assertEqual((state["state"], state["idle_since"]), ("running", None))
        text = self.log_text()
        self.assertIn("video: no output for 10 s; restarting the writer", text)
        self.assertIn("video: output again after 48 s without any", text)

    def test_since_when_nothing_is_written_outlasts_a_new_start(self):
        """The icon goes by it. A start that yields nothing is no sign that the recording goes."""
        def silent(seconds, signal=True):
            self.clock[0] += seconds
            return self.writer.tick(signal)["silent_since"]

        self.assertEqual([silent(0), silent(5)], [1000.0, 1000.0], "since its first start")
        self.grow(100)
        self.assertEqual([silent(1), silent(5), silent(6)], [None, 1011.0, 1011.0])
        self.assertEqual([silent(5), silent(30)], [1011.0, 1011.0])
        self.assertEqual(len(self.processes), 2, "it was started again")
        self.processes[-1].code = 1                 # and ends by itself, again and again
        self.assertEqual([silent(5), silent(40)], [1011.0, 1011.0])
        self.assertIsNone(silent(5, signal=False), "nothing is to be written")
        self.assertEqual(silent(600), 1702.0, "since the signal is back")
        self.grow(200)
        self.assertIsNone(silent(5))

    def test_without_a_signal_the_writer_is_stopped_and_nothing_is_started(self):
        self.writer.tick(True)
        self.grow(100)
        self.clock[0] += 5
        state = self.writer.tick(False)
        self.assertEqual((state["state"], state["alive"]), ("no_signal", False))
        self.assertEqual(self.processes[0].signals, [signal.SIGINT])
        self.assertEqual(state["idle_since"], 1005.0)
        self.clock[0] += 3600
        self.assertEqual(self.writer.tick(False)["state"], "no_signal")
        self.assertEqual(len(self.processes), 1)        # nothing was started for an hour
        # The signal is back: started at once, and running again with the first growth.
        self.writer.tick(True)
        self.assertEqual(len(self.processes), 2)
        self.grow(300)
        self.clock[0] += 2
        state = self.writer.tick(True)
        self.assertEqual((state["state"], state["idle_since"]), ("running", None))
        text = self.log_text()
        self.assertIn("video: no signal; stopping the writer", text)
        self.assertIn("after 3600 s without a signal or output", text)

    def test_without_a_capture_module_a_pause_keeps_the_writer_from_nothing(self):
        """Such a recorder ends no writer for a pause (`Ring.run`), so none may be missing
        either."""
        Path(self.cfg["pause_path"]).touch()
        self.assertEqual(self.writer.tick(True)["state"], "running")
        self.assertEqual(len(self.processes), 1)

    def test_a_process_that_ended_is_replaced_on_the_next_pass(self):
        self.writer.tick(True)
        self.processes[0].code = 1
        self.clock[0] += 1
        state = self.writer.tick(True)
        self.assertEqual(len(self.processes), 2)
        self.assertEqual((state["state"], state["restarts"]), ("running", 2))

    def test_at_a_boundary_the_next_file_is_opened_before_this_one_is_closed(self):
        self.writer.tick(True)                  # 1000; the period ends at 1200
        self.clock[0] = 1199.0
        self.grow(100)
        self.writer.tick(True)
        self.assertEqual(self.events, ["start"])
        self.clock[0] = 1201.0
        with mock.patch.object(S, "process_cpu_seconds", return_value=20.1):
            state = self.writer.tick(True)
        self.assertEqual(self.events, ["start", "start", "stop"])
        self.assertEqual(self.processes[0].signals, [signal.SIGINT])
        self.assertIsNone(self.processes[1].code)
        # A new file is not a restart, and the closed one says what its writer cost.
        self.assertEqual((state["state"], state["restarts"]), ("running", 1))
        self.assertEqual(self.writer.report()["last_segment"],
                         {"cpu_seconds": 20.1, "wall_seconds": 201.0, "cores": 0.1,
                          "encoder": None})

    def test_both_writers_get_a_new_file_at_the_boundary(self):
        for name, prefix in (("video", "v"), ("audio", "a")):
            writer = S.Writer(name, prefix, self.cfg, self.logfh)
            writes_since(writer, S.now() - 2 * self.cfg["segment_seconds"])
            self.assertTrue(writer.roll_due(), name)
            writes_since(writer, S.now())
            self.assertFalse(writer.roll_due(), name)
            writes_since(writer, S.now() - 2 * self.cfg["segment_seconds"])
            writer.proc.poll.return_value = 0       # a writer that ended has no file to end
            self.assertFalse(writer.roll_due(), name)

    def test_a_display_that_changed_its_size_gets_a_new_grab(self):
        self.writer.tick(True)
        self.grow(100)
        self.clock[0] += 31
        self.assertEqual(len(self.processes), 1)
        self.sizes[0] = "1920x1080"
        state = self.writer.tick(True)
        self.assertEqual(self.events, ["start", "stop", "start"])
        self.assertEqual((state["state"], state["alive"], state["restarts"]),
                         ("running", True, 1))
        self.assertIn("video: the display changed from 1280x720 to 1920x1080", self.log_text())
        # A size that cannot be read, and the same size again, change nothing.
        for size in ("", "1920x1080"):
            self.grow(200 + len(size))
            self.clock[0] += 31
            self.sizes[0] = size
            self.assertEqual(self.writer.tick(True)["state"], "running")
        self.assertEqual(len(self.processes), 2)

    def test_the_sign_of_life_is_the_size_of_the_two_newest_files_together(self):
        self.assertEqual(self.writer.output_bytes(), -1)
        put(self.root, "v", T0, 30)
        put(self.root, "v", T0 + 300, 12)
        put(self.root, "v", T0 + 600, 5)
        put(self.root, "a", T0 + 900, 1000)
        self.assertEqual(self.writer.output_bytes(), 17)
        self.assertEqual(self.writer.output_bytes(S.Listing(self.root, ["v"])), 17)

    def test_the_sound_writer_does_not_look_at_the_display(self):
        writer = S.Writer("audio", "a", self.cfg, self.logfh)
        self.fake_start(writer)
        writer.tick(True)
        put(self.root, "a", T0, 50, mtime=self.clock[0])
        self.clock[0] += 31
        self.sizes[0] = "1920x1080"
        self.assertEqual(writer.tick(True)["state"], "running")
        self.assertEqual(self.events, ["start"])


class Status(Case):
    def test_the_status_file_is_replaced_whole_and_parses(self):
        put(self.root, "v", T0, 10, mtime=100)
        put(self.root, "a", T0, 2, mtime=100)
        put(self.root, "a", T0 + 300, 2, mtime=200)
        made = self.new_ring()
        made.write_status(made.status([{"state": "running"}, {"state": "idle"}]))
        with open(self.cfg["status_path"], encoding="utf-8") as source:
            status = json.load(source)
        self.assertEqual(status["segments"], {"video": 1, "audio": 2, "video_bytes": 10,
                                              "audio_bytes": 4, "oldest": 100, "newest": 200})
        self.assertEqual((status["video"]["state"], status["audio"]["state"]), ("running", "idle"))
        self.assertEqual(status["max_bytes"], self.cfg["max_bytes"])
        self.assertEqual(status["pruned"], {"files": 0, "bytes": 0})
        # No temporary file stays behind. The lock file is the running recorder's claim.
        self.assertEqual(sorted(os.listdir(self.root)),
                         sorted(segment_files(self.root) + ["status.json"]
                                + ([S.LOCK] if made.lock else [])))

    def test_the_status_names_the_profile_and_the_display(self):
        made = self.new_ring()
        status = made.status([{}, {}])
        self.assertEqual((status["profile"], status["display"]), ("desktop", ":7"))
        self.assertEqual((status["version"], status["pid"]), (S.VERSION, os.getpid()))
        self.assertEqual(status["started"], S.process_start(os.getpid()))
        self.assertIsNone(status["signal"])
        # No pass has been made, so there is no signal yet, and the status says so in a word.
        self.assertEqual(status["capture"], {"gate": "no_session"})

    def test_named_devices_load_no_capture_module(self):
        with mock.patch.object(S, "capture_module") as load:
            made = self.new_ring()
        load.assert_not_called()
        self.assertIsNone(made.capture)
        video, audio = made.writers
        self.assertEqual((video.capture, audio.capture), (None, None))
        self.assertIsNone(video.feeder_command())
        self.assertIn("x11grab", video.video_command())
        self.assertIn("pulse", audio.audio_command("a.mkv"))

    def test_a_status_that_cannot_be_written_does_not_end_the_recorder(self):
        made = self.new_ring()
        with mock.patch.object(S.files, "write_json", side_effect=PermissionError):
            made.write_status(made.status([{}, {}]))
        self.assertFalse(os.path.exists(self.cfg["status_path"]))

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_directories_made_by_the_recorder_are_closed_to_other_accounts(self):
        root = os.path.join(self.tmp, "new", "ring")
        state = os.path.join(self.tmp, "new", "state")
        self.new_ring(root=root, log_path=os.path.join(state, "recorder.log"))
        for directory in (root, state):
            self.assertEqual(stat.S_IMODE(os.stat(directory).st_mode), 0o700, directory)

    def test_on_windows_a_new_directory_takes_its_rights_from_the_one_around_it(self):
        root = os.path.join(self.tmp, "new", "ring")
        state = os.path.join(self.tmp, "new", "state")
        with mock.patch.object(S, "WINDOWS", True), \
                mock.patch.object(os, "makedirs", wraps=os.makedirs) as make:
            self.new_ring(root=root, log_path=os.path.join(state, "recorder.log"))
        made = [call.args[0] for call in make.call_args_list]
        self.assertTrue({root, state} <= set(made), made)
        for call in make.call_args_list:
            # No mode, by position or by name.
            self.assertEqual((len(call.args), "mode" in call.kwargs), (1, False), call)


@unittest.skipUnless(os.name == "posix", "the ring is claimed by a file lock; on Windows the "
                                         "capture module claims a name of the login session")
class OneRecorderPerRing(Case):
    """Two recorders for one ring would write the same segments and the same status file, so
    a recorder that starts while another one runs is refused."""

    def test_a_second_recorder_for_the_ring_is_refused_and_the_first_is_unharmed(self):
        first = self.new_ring()
        Path(self.cfg["status_path"]).write_text("the first one's", encoding="utf-8")
        second = dict(self.cfg, capture="auto", log_path=os.path.join(self.tmp, "second.log"))
        with mock.patch.object(S, "capture_module") as load, \
                self.assertRaises(AlreadyRunning) as refused:
            S.Ring(second)
        self.assertEqual(str(refused.exception), "a recorder already runs on this computer. "
                                                 "`jobos client stop` ends it.")
        # It ended before it opened a log or loaded a capture module, and the status is still
        # what the running recorder wrote.
        load.assert_not_called()
        self.assertFalse(os.path.exists(second["log_path"]))
        self.assertEqual(Path(self.cfg["status_path"]).read_text(encoding="utf-8"),
                         "the first one's")
        # The first one still has the ring, and no program it starts is given the claim.
        with self.assertRaises(AlreadyRunning):
            S.Ring(dict(self.cfg))
        self.assertFalse(os.get_inheritable(first.lock.fileno()))
        # Once it has ended, the ring is free. The lock file stays and means nothing.
        first.lock.close()
        self.assertTrue(os.path.exists(os.path.join(self.root, S.LOCK)))
        self.new_ring()

    def test_another_ring_is_recorded_beside_the_first(self):
        """The claim is on the ring, not on the account: a second copy of JobOS with
        directories of its own records while the first one does."""
        self.new_ring()
        other = os.path.join(self.tmp, "other")
        beside = S.Ring(dict(self.cfg, root=os.path.join(other, "ring"),
                             log_path=os.path.join(other, "recorder.log")))
        self.addCleanup(beside.logfh.close)
        self.addCleanup(beside.lock.close)
        self.assertTrue(os.path.exists(os.path.join(other, "ring", S.LOCK)))

    def test_a_ring_that_cannot_be_locked_is_not_recorded_into(self):
        """Only a lock that another recorder holds is taken for another recorder."""
        import fcntl
        with mock.patch.object(fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")), \
                self.assertRaises(OSError) as failed:
            S.claim(self.root)
        self.assertNotIsInstance(failed.exception, AlreadyRunning)
        S.claim(self.root).close()


class Failures(Case):
    def test_a_failure_is_told_in_one_line_and_its_traceback_is_in_the_log(self):
        try:
            raise ValueError("two\nlines")
        except ValueError as error:
            said = S.failure(self.cfg, "the recorder failed", error)
        self.assertEqual(said, "the recorder failed: ValueError: two lines. Its log has the "
                               f"traceback: {self.cfg['log_path']}")
        text = self.log_text()
        self.assertRegex(text, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ the recorder failed\n"
                               r"Traceback \(most recent call last\):\n")
        self.assertTrue(text.endswith("ValueError: two\nlines\n"), text)

    def test_without_a_log_the_line_is_all_there_is(self):
        self.cfg["log_path"] = os.path.join(self.tmp, "missing", "recorder.log")
        said = S.failure(self.cfg, "the recorder could not start", OSError(28, "No space left"))
        self.assertEqual(said, "the recorder could not start: OSError: [Errno 28] No space left")


class OneListingPerPass(Case):
    """The supervisor reads the ring's directory once in a pass and shares what it read."""

    def setUp(self):
        super().setUp()
        self.cfg.update(max_bytes=100, min_free_bytes=0)

    def running_ring(self):
        made = self.new_ring()
        for writer in made.writers:
            writer.proc = mock.Mock()
            writer.proc.poll.return_value = None
            writer.started_at = writer.segment_started_at = S.now()
        return made

    def test_one_pass_reads_the_directory_once(self):
        for index in range(6):
            put(self.root, "v", T0 + 300 * index, 30)
            put(self.root, "a", T0 + 300 * index, 5)
        made, reads, listdir = self.running_ring(), [], os.listdir

        def lists(directory="."):       # by its path, or by its descriptor (`files.names`)
            reads.append(os.path.samestat(os.stat(directory), os.stat(self.root)))
            return listdir(directory)

        # A pass may give a writer a new file or restart it; nothing here may start one.
        with mock.patch.object(S.Writer, "start"), \
                mock.patch.object(S.Writer, "_stop_pair"), \
                mock.patch.object(os, "listdir", lists):
            listing = made.listing()
            per = [writer.tick(True, listing) for writer in made.writers]
            made.prune(listing)
            status = made.status(per, listing)
        self.assertEqual(sum(reads), 1)
        # Pruning keeps the shared listing true, so the status counts what is left on disk.
        on_disk = segment_files(self.root)
        self.assertEqual(status["segments"]["video"] + status["segments"]["audio"], len(on_disk))
        self.assertEqual(status["pruned"]["files"], 12 - len(on_disk))

    def test_the_loop_reads_the_directory_once_per_pass(self):
        for index in range(3):
            put(self.root, "v", T0 + 300 * index, 10)
            put(self.root, "a", T0 + 300 * index, 5)
        made = self.running_ring()
        listings = []
        real_init = S.Listing.__init__

        def counting(listing, root, prefixes):
            listings.append(root)
            real_init(listing, root, prefixes)

        def end_after_one_pass(_seconds):
            made.stop_flag = True

        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S.Listing, "__init__", counting), \
                    mock.patch.object(S, "desktop_signal", return_value=":7"), \
                    mock.patch.object(S.Writer, "start"), \
                    mock.patch.object(S.Writer, "stop"), \
                    mock.patch.object(S.Writer, "_stop_pair"), \
                    mock.patch.object(S.time, "sleep", side_effect=end_after_one_pass):
                self.assertEqual(made.run(), 0)
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        # One listing for the pass and one for the status written on the way out.
        self.assertEqual(listings, [self.root, self.root])
        with open(self.cfg["status_path"], encoding="utf-8") as source:
            status = json.load(source)
        self.assertEqual((status["signal"], status["video"]["state"]), (":7", "stopped"))
        text = self.log_text()
        self.assertIn("signal: :7", text)
        self.assertIn("recorder stopped", text)

    def test_without_a_listing_each_step_reads_for_itself(self):
        put(self.root, "v", T0, 10)
        put(self.root, "a", T0, 2)
        made = self.new_ring()
        status = made.status([{"state": "running"}, {"state": "idle"}])
        self.assertEqual((status["segments"]["video"], status["segments"]["audio"]), (1, 1))
        made.prune()
        self.assertEqual(len(segment_files(self.root)), 2)
        self.assertEqual(made.writers[0].output_bytes(), 10)


class Commands(Case):
    def writers(self):
        return S.ring_writers(self.cfg, io.StringIO())

    def test_the_commands_for_a_named_display_and_named_sources(self):
        self.cfg["video_encoder"] = "auto"
        video, audio = self.writers()
        base = "ffmpeg -hide_banner -loglevel error -nostdin -y".split()
        grab = ("-f x11grab -framerate 30 -draw_mouse 1 "
                "-use_wallclock_as_timestamps 1 -i :7").split()
        out = "-flush_packets 1 -f matroska -cluster_time_limit 1000".split()
        film = ("-fps_mode vfr -f segment -segment_time 1000000 -avoid_negative_ts disabled "
                "-strftime 1 -segment_format_options "
                "flush_packets=1:cluster_time_limit=1000").split()
        with mock.patch.object(S, "vaapi_usable", return_value=True):
            self.assertEqual(
                video.video_command("v.mkv"),
                base + ["-vaapi_device", "/dev/dri/renderD128"] + grab
                + ["-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,hwupload,"
                          "scale_vaapi=format=nv12:out_range=tv:out_color_matrix=bt709:"
                          "out_color_primaries=bt709:out_color_transfer=bt709"]
                + "-c:v h264_vaapi -rc_mode CQP -qp 26 -bf 0 -g 150".split() + film + ["v.mkv"])
        video.encoder = "libx264"
        self.assertEqual(
            video.video_command("v.mkv"),
            base + "-color_primaries bt709 -color_trc bt709".split() + grab
            + ("-c:v libx264 -preset veryfast -crf 28 -g 150 -keyint_min 150 -pix_fmt yuv420p "
               "-vf scale=trunc(iw/2)*2:trunc(ih/2)*2:out_color_matrix=bt709:out_range=tv "
               "-colorspace bt709 -color_range tv -color_primaries bt709 -color_trc bt709").split()
            + film + ["v.mkv"])
        self.assertEqual(
            audio.audio_command("a.mkv"),
            base + ("-copyts -f pulse -use_wallclock_as_timestamps 1 -i far.monitor "
                    "-f pulse -use_wallclock_as_timestamps 1 -i mic -avoid_negative_ts make_zero "
                    "-map 0:a -map 1:a -c:a libopus -b:a 40k -application audio -ac 1 "
                    "-metadata:s:a:0 title=far -metadata:s:a:1 title=near "
                    "-thread_queue_size 6000").split()
            + out + ["a.mkv"])

    def test_names_and_period_are_the_rings(self):
        writers = self.writers()
        self.assertEqual([(w.name, w.prefix) for w in writers],
                         [("video", ring.VIDEO), ("audio", ring.AUDIO)])
        self.assertEqual(self.cfg["segment_seconds"], ring.PERIOD)
        for writer in writers:
            name = ring.segment_name(writer.prefix, T0)
            # The pattern is for ffmpeg, which names the films and the files that it cuts; the
            # supervisor names the others. Both give the ring's names.
            self.assertEqual(time.strftime(writer.pattern(), time.gmtime(T0)),
                             os.path.join(self.root, name))
            with mock.patch.object(S, "now", return_value=T0 + 0.9):
                self.assertEqual(writer.target(), os.path.join(self.root, name))

    def test_a_percent_sign_in_the_directory_stays_one(self):
        # `%d` would become the day of the month if the pattern took the directory as it is.
        self.cfg["root"] = os.path.join(self.tmp, "50%done 100%")
        writer = S.Writer("video", "v", self.cfg, io.StringIO())
        self.assertEqual(time.strftime(writer.pattern(), time.gmtime(T0)),
                         os.path.join(self.cfg["root"], ring.segment_name("v", T0)))

    def test_video_is_full_motion_with_keyframes_to_seek_to(self):
        video, _audio = self.writers()
        command = video.video_command()
        self.assertIn("x11grab", command)
        self.assertEqual(command[command.index("-i") + 1], ":7")
        fps = float(command[command.index("-framerate") + 1])
        self.assertEqual(fps, 30)
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")
        self.assertEqual(int(command[command.index("-g") + 1]), fps * 5)
        # One file, which the supervisor replaces on the clock, flushed with every packet so
        # that its growth shows.
        self.assertNotIn("-segment_atclocktime", command)
        self.assertIn("flush_packets=1:cluster_time_limit=1000", command)
        self.assertEqual(command[-1], video.pattern())
        self.assertIsNone(video.feeder_command())

    def test_sound_is_two_titled_opus_streams_in_one_file(self):
        _video, audio = self.writers()
        command = audio.audio_command("a.mkv")
        inputs = [command[index + 1] for index, word in enumerate(command) if word == "-i"]
        self.assertEqual(inputs, ["far.monitor", "mic"])
        self.assertEqual(command.count("-map"), 2)
        self.assertIn("libopus", command)
        # Each stream says which side it is.
        self.assertLess(command.index("title=far"), command.index("title=near"))
        self.assertIsNone(audio.feeder_command())

    def test_the_writers_clock_is_utc_whatever_this_computers_zone(self):
        video, audio = self.writers()
        with mock.patch.dict(os.environ, {"TZ": FAR_ZONE}):
            self.assertEqual((video._env()["TZ"], audio._env()["TZ"]), ("UTC", "UTC"))

    def test_a_child_finds_the_package_from_any_directory(self):
        video, _audio = self.writers()
        checkout = str(Path(S.__file__).resolve().parents[3])
        self.assertIn(checkout, video._env()["PYTHONPATH"].split(os.pathsep))

    def test_the_display_is_read_with_its_access_cookie(self):
        cookie = os.path.join(self.tmp, "cookie")
        self.cfg["xauthority"] = cookie
        video, _audio = self.writers()
        env = video._env()
        self.assertEqual((env["DISPLAY"], env["XAUTHORITY"]), (":7", cookie))
        with mock.patch.object(S.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="")
            self.assertTrue(S.display_alive(":7", cookie))
            S.display_size(":7", cookie)
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ["xdpyinfo"])
            self.assertEqual((call.kwargs["env"]["DISPLAY"], call.kwargs["env"]["XAUTHORITY"]),
                             (":7", cookie))

    def test_the_size_of_a_display_is_read_and_a_silent_display_has_none(self):
        told = ("name of display:    :7\n"
                "  dimensions:    1920x1080 pixels (508x285 millimeters)\n")
        with mock.patch.object(S.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=told)
            self.assertEqual(S.display_size(":7"), "1920x1080")
            run.return_value = mock.Mock(returncode=1, stdout="")
            self.assertEqual(S.display_size(":7"), "")
            self.assertFalse(S.display_alive(":7"))
            run.side_effect = FileNotFoundError("xdpyinfo")
            self.assertEqual(S.display_size(":7"), "")
            self.assertFalse(S.display_alive(":7"))
            run.side_effect = subprocess.TimeoutExpired("xdpyinfo", 5)
            self.assertFalse(S.display_alive(":7"))


class Gate(Case):
    def test_recording_needs_the_display_the_pairing_and_no_pause(self):
        paired, paused = Path(self.cfg["bound_path"]), Path(self.cfg["pause_path"])
        paired.touch()
        with mock.patch.object(S, "display_alive", return_value=True) as alive:
            self.assertEqual(S.desktop_signal(self.cfg), ":7")
            alive.assert_called_once_with(":7", None)
            paused.touch()
            self.assertEqual(S.desktop_signal(self.cfg), "")
            paused.unlink()
            paired.unlink()
            self.assertEqual(S.desktop_signal(self.cfg), "")
            # Settings that name no such file ask for no pairing.
            self.assertEqual(S.desktop_signal(dict(self.cfg, bound_path="")), ":7")
        paired.touch()
        with mock.patch.object(S, "display_alive", return_value=False):
            self.assertEqual(S.desktop_signal(self.cfg), "")


class WithoutAModule(Case):
    """A recorder whose settings name its sources by hand has no capture module that says why it
    records or does not. It says so itself, as the part `capture` of its status with the word
    `gate` alone. The server makes its word for a computer from that part (`timeline.state`), and
    for a report without it the page and the agent's tool say that no recorder runs there."""

    def passed(self, made, sig):
        """The status after a pass with the signal `sig`, read from the file as the client reads
        it for its report. No writer starts anything in that pass."""
        with mock.patch.object(S.Writer, "tick", return_value={"state": "running"}):
            made.write_status(made.status(made.turns(sig, made.listing())))
        return S.files.read_json(os.path.join(made.at, "status.json"))

    def word(self, status):
        """What the server says of a computer whose recorder reported `status` five seconds ago.
        The agent's plugin has the same rule and has to say the same."""
        report = {"paused": False, "recorder": status}
        self.assertEqual(tools.state(report, 5), timeline.state(report, 5))
        return timeline.state(report, 5)

    def test_no_module_is_there_to_report(self):
        made = self.new_ring()
        self.assertIsNone(made.capture)
        self.assertEqual(self.word({key: value for key, value in self.passed(made, ":7").items()
                                    if key != "capture"}), None)

    def test_with_a_signal_it_says_that_it_records(self):
        status = self.passed(self.new_ring(), ":7")
        self.assertEqual(status["capture"], {"gate": "recording"})
        self.assertEqual(self.word(status), "recording")

    def test_without_a_signal_it_says_that_nobody_is_logged_in(self):
        made = self.new_ring()
        self.passed(made, ":7")
        status = self.passed(made, "")
        self.assertEqual(status["capture"], {"gate": "no_session"})
        self.assertEqual(self.word(status), "no_session")
        self.assertEqual(self.passed(made, ":7")["capture"], {"gate": "recording"})

    def test_while_it_waits_for_its_ring_it_says_that_the_ring_is_away(self):
        made = self.new_ring(root=os.path.join(self.tmp, "volume", "ring"),
                             default_root=self.root,
                             settings_path=os.path.join(self.tmp, "recorder.json"))
        self.assertTrue(made.away())
        status = self.passed(made, "")
        self.assertEqual(status["capture"], {"gate": "ring_away"})
        self.assertEqual(self.word(status), "ring_away")
        self.assertIn("is not there", status["ring_away"])

    def test_a_recorder_that_has_ended_is_said_to_have_stopped(self):
        made = self.new_ring()
        self.passed(made, ":7")
        status = made.status([writer._state("stopped", alive=False) for writer in made.writers])
        self.assertEqual(self.word(status), "stopped")

    def test_a_module_reports_for_itself(self):
        made = self.capturing_ring()
        made.capture.answer = "screen"
        self.assertEqual(self.passed(made, "screen")["capture"], {"gate": "recording"})
        made.capture.answer = ""
        self.assertEqual(self.passed(made, "")["capture"], {"gate": "paused"})


class Encoder(Case):
    """H.264 on the GPU through VA-API where that works, libx264 where it does not."""

    def setUp(self):
        super().setUp()
        self.log = io.StringIO()

    def writer(self, encoder):
        self.cfg["video_encoder"] = encoder
        return S.Writer("video", "v", self.cfg, self.log)

    def test_vaapi_keeps_the_cadence_and_converts_the_colors_on_the_gpu(self):
        command = self.writer("vaapi").video_command("v.mkv")
        # ffmpeg wants the device opened before the input.
        self.assertLess(command.index("-vaapi_device"), command.index("-i"))
        self.assertEqual(command[command.index("-vaapi_device") + 1], "/dev/dri/renderD128")
        self.assertEqual(command[command.index("-i") + 1], ":7")
        self.assertEqual(command[command.index("-framerate") + 1], "30")
        self.assertEqual(command[command.index("-c:v") + 1], "h264_vaapi")
        self.assertEqual(command[command.index("-qp") + 1], "26")
        self.assertEqual(command[command.index("-g") + 1], "150")
        self.assertEqual(command[command.index("-bf") + 1], "0")
        filters = command[command.index("-vf") + 1]
        self.assertEqual(filters, S.VAAPI_FILTERS)
        # Converted on the GPU and tagged, never left with the grab's RGB tag.
        self.assertIn("hwupload,scale_vaapi=format=nv12", filters)
        self.assertIn("out_color_matrix=bt709", filters)
        self.assertNotIn("libx264", command)
        self.assertEqual(command[-3:], ["-segment_format_options",
                                        "flush_packets=1:cluster_time_limit=1000", "v.mkv"])

    def test_auto_tests_once_and_keeps_what_works(self):
        writer = self.writer("auto")
        with mock.patch.object(S, "vaapi_usable", return_value=True) as test:
            self.assertIn("h264_vaapi", writer.video_command("a.mkv"))
            self.assertIn("h264_vaapi", writer.video_command("b.mkv"))
        self.assertEqual(test.call_count, 1)
        self.assertEqual(writer.encoder, "vaapi")
        self.assertIn("video: encoder vaapi\n", self.log.getvalue())

    def test_auto_falls_back_to_libx264_and_says_why(self):
        writer = self.writer("auto")
        with mock.patch.object(S, "vaapi_usable", return_value=False):
            command = writer.video_command("a.mkv")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")
        self.assertNotIn("-vaapi_device", command)
        self.assertIn("video: encoder libx264 (VA-API did not encode on /dev/dri/renderD128)",
                      self.log.getvalue())

    def test_a_fixed_encoder_is_not_tested(self):
        with mock.patch.object(S, "vaapi_usable") as test:
            self.assertEqual(self.writer("libx264").video_encoder(), "libx264")
            self.assertEqual(self.writer("vaapi").video_encoder(), "vaapi")
        test.assert_not_called()

    def test_the_test_encode_goes_through_the_writers_own_filters(self):
        self.cfg["vaapi_device"] = os.path.join(self.tmp, "renderD128")
        with mock.patch.object(S.subprocess, "run") as run:
            self.assertFalse(S.vaapi_usable(self.cfg))      # no such device: nothing is run
            run.assert_not_called()
            Path(self.cfg["vaapi_device"]).touch()
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(S.vaapi_usable(self.cfg))
            command = run.call_args.args[0]
            run.return_value = mock.Mock(returncode=1)
            self.assertFalse(S.vaapi_usable(self.cfg))
            run.side_effect = subprocess.TimeoutExpired("ffmpeg", 30)
            self.assertFalse(S.vaapi_usable(self.cfg))
        self.assertIn("h264_vaapi", command)
        self.assertIn("format=bgr0," + S.VAAPI_FILTERS, command)
        self.assertEqual(command[command.index("-vaapi_device") + 1], self.cfg["vaapi_device"])
        self.assertEqual(command[command.index("-qp") + 1], "26")
        self.assertEqual(command[-3:], ["-f", "null", "-"])

    def test_the_test_picture_is_one_that_an_encoder_with_a_smallest_size_takes(self):
        """The encoder of a graphics chip has a smallest picture, counted in whole macroblocks
        of 16 pixels. One common family takes nothing under 128 in either direction, so a
        test picture of 72 rows, which it counts as 80, failed there for a reason that no
        screen has."""
        self.cfg["vaapi_device"] = os.path.join(self.tmp, "renderD128")
        Path(self.cfg["vaapi_device"]).touch()
        sizes = []

        def encoder(command, **options):
            size = [int(n) for n in re.search(r"size=(\d+)x(\d+)", " ".join(command)).groups()]
            sizes.append(size)
            counted = [-(-n // 16) * 16 for n in size]
            return mock.Mock(returncode=0 if min(counted) >= 128 else 234)

        with mock.patch.object(S.subprocess, "run", encoder):
            self.assertTrue(S.vaapi_usable(self.cfg))
        [(width, height)] = sizes
        # Whole macroblocks, so that no encoder counts another size than the one given, and
        # in the shape of a screen.
        self.assertEqual((width % 16, height % 16), (0, 0))
        self.assertGreaterEqual(min(width, height), 144)
        self.assertEqual(width * 9, height * 16)

    def sizes_tried(self, widest, recorded):
        """Whether an encoder that takes no picture wider than `widest` is used for a picture of
        the size that `recorded` names, and the sizes that it was tried with."""
        self.cfg["vaapi_device"] = os.path.join(self.tmp, "renderD128")
        Path(self.cfg["vaapi_device"]).touch()
        sizes = []

        def encoder(command, **options):
            sizes.append(re.search(r"size=(\d+x\d+)", " ".join(command))[1])
            return mock.Mock(returncode=0 if int(sizes[-1].split("x")[0]) <= widest else 234)

        with mock.patch.object(S.subprocess, "run", encoder):
            return S.vaapi_usable(self.cfg, recorded), sizes

    def test_a_picture_of_the_recorded_size_is_tried_behind_the_small_one(self):
        """An encoder has a largest picture as well, and a display of two screens can be wider."""
        for widest, size, usable in ((4096, "7680x2161", False), (8192, "7680x2161", True)):
            self.assertEqual(self.sizes_tried(widest, lambda: size),
                             (usable, ["256x144", size]))

    def test_nobody_is_asked_for_the_size_where_the_small_picture_fails(self):
        self.assertEqual(self.sizes_tried(0, mock.Mock(side_effect=AssertionError)),
                         (False, ["256x144"]))

    def test_without_a_known_size_the_small_picture_decides(self):
        self.assertEqual(self.sizes_tried(4096, lambda: ""), (True, ["256x144"]))

    def test_the_recorded_size_is_the_displays_or_what_the_module_says(self):
        self.cfg["xauthority"] = "/a/cookie"
        for capture, size in ((None, "7680x2160"), (types.SimpleNamespace(
                x11_size=lambda: "3840x2160"), "3840x2160"), (object(), "")):
            writer = self.writer("auto")
            writer.capture = capture
            with self.subTest(size=size), \
                    mock.patch.object(S, "display_size", return_value="7680x2160") as display, \
                    mock.patch.object(S, "vaapi_usable",
                                      side_effect=lambda cfg, recorded: recorded() == size):
                self.assertEqual(writer.video_encoder(), "vaapi")
                self.assertEqual(display.mock_calls,
                                 [] if capture else [mock.call(":7", "/a/cookie")])

    def test_three_early_ends_of_vaapi_switch_the_run_to_libx264(self):
        writer = self.writer("vaapi")
        writer.video_encoder()
        with mock.patch.object(S, "now", return_value=1000.0):
            writer.started_at = 700.0           # a long run forgets earlier ends
            writer.encoder_failures = 2
            writer._note_exit()
            self.assertEqual((writer.encoder, writer.encoder_failures), ("vaapi", 0))
            for expected in (1, 2):
                writer.started_at = 999.0
                writer._note_exit()
                self.assertEqual((writer.encoder, writer.encoder_failures), ("vaapi", expected))
            writer.started_at = 980.5           # 19.5 s: still early
            writer._note_exit()
        self.assertEqual((writer.encoder, writer.encoder_failures), ("libx264", 0))
        self.assertIn("using libx264 for the rest of this run", self.log.getvalue())
        command = writer.video_command("a.mkv")
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")

    def test_an_early_end_of_libx264_changes_nothing(self):
        writer = self.writer("libx264")
        writer.video_encoder()
        with mock.patch.object(S, "now", return_value=1000.0):
            for _ in range(5):
                writer.started_at = 999.0
                writer._note_exit()
        self.assertEqual((writer.encoder, writer.encoder_failures), ("libx264", 0))

    def test_a_closed_segment_says_what_its_writer_cost(self):
        writer = self.writer("vaapi")
        writer.video_encoder()
        writer.segment_started_at = 1000.0
        with mock.patch.object(S, "now", return_value=1300.0), \
                mock.patch.object(S, "process_cpu_seconds", return_value=27.0) as cost:
            writer._account_segment(mock.Mock(pid=4321))
            writer._account_segment(None)
        cost.assert_called_once_with(4321)
        self.assertEqual(writer.report(), {
            "encoder": "vaapi",
            "last_segment": {"cpu_seconds": 27.0, "wall_seconds": 300.0, "cores": 0.09,
                             "encoder": "vaapi"}})
        # The sound writer says its cost as well, and has no encoder to name.
        audio = S.Writer("audio", "a", self.cfg, self.log)
        self.assertEqual(audio.report(), {"last_segment": None})
        # Where the system does not tell a process's CPU time, the last answer stays.
        with mock.patch.object(S, "now", return_value=1600.0), \
                mock.patch.object(S, "process_cpu_seconds", return_value=None):
            writer._account_segment(mock.Mock(pid=4321))
        self.assertEqual(writer.report()["last_segment"]["cpu_seconds"], 27.0)

    @unittest.skipUnless(os.path.exists("/proc/self/stat"), "needs /proc")
    def test_cpu_time_is_read_for_this_process(self):
        used = S.process_cpu_seconds(os.getpid())
        self.assertIsNotNone(used)
        self.assertGreaterEqual(used, 0.0)

    def test_a_process_that_is_not_there_has_no_cpu_time(self):
        self.assertIsNone(S.process_cpu_seconds(2 ** 22 + 7))

    def test_the_start_is_read_from_ps_in_one_language(self):
        """Where there is no `/proc`. `ps` writes the start in the language of its
        environment, and a recorder that a service started has another environment than the
        terminal that `jobos client stop` is typed into."""
        asked = []

        def ps(command, **more):
            asked.append((command, more))
            return mock.Mock(stdout=answers.pop(0))

        answers = ["S    Thu Dec 24 11:06:40 2026\n", "Ss+  Thu Dec 24 11:06:40 2026\n",
                   "Z    Thu Dec 24 11:06:40 2026\n", "", "S\n"]
        with mock.patch.object(S.sys, "platform", "darwin"), \
                mock.patch.object(S.subprocess, "run", side_effect=ps), \
                mock.patch.dict(os.environ, {"LC_ALL": "another", "LANG": "another"}):
            found = [S.process_start(4321) for _ in range(5)]
        self.assertEqual(found, ["Thu Dec 24 11:06:40 2026"] * 2 + [None] * 3)
        command, more = asked[0]
        self.assertEqual(command, ["ps", "-p", "4321", "-o", "stat=,lstart="])
        self.assertEqual(more["env"]["LC_ALL"], "C")
        self.assertEqual(more["env"]["PATH"], os.environ["PATH"])

    def test_windows_is_not_asked_for_a_start(self):
        """There the recorder is found through a named event, and there is no `ps`."""
        with mock.patch.object(S.sys, "platform", "win32"), \
                mock.patch.object(S.subprocess, "run", side_effect=AssertionError):
            self.assertIsNone(S.process_start(os.getpid()))

    @unittest.skipIf(os.name == "nt", "on Windows the recorder is stopped through a named event")
    def test_a_process_is_known_by_its_number_and_its_start(self):
        for platform in dict.fromkeys((sys.platform, "darwin")):
            # On Linux the second turn takes the way of a system without `/proc`.
            with self.subTest(platform), mock.patch.object(S.sys, "platform", platform):
                self.known_by_number_and_start()

    def known_by_number_and_start(self):
        """A number is given to another program once its process has ended. The start that
        the system notes for a process stays the same for as long as it runs."""
        mine = S.process_start(os.getpid())
        self.assertIsInstance(mine, str)
        self.assertTrue(mine)
        self.assertEqual(S.process_start(os.getpid()), mine)
        self.assertIsNone(S.process_start(2 ** 22 + 7), "no such process")

        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(child.kill)
        first = S.process_start(child.pid)
        self.assertTrue(first)
        time.sleep(1.1)
        self.assertEqual(S.process_start(child.pid), first, "the same a second later")
        later = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(later.wait, 5)
        self.addCleanup(later.kill)
        self.assertNotEqual(S.process_start(later.pid), first, "another start, another text")
        # A process that has ended and whose parent has not asked for its end yet still has
        # its number. It is not running.
        child.kill()
        deadline = time.monotonic() + 5
        while S.process_start(child.pid) is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(S.process_start(child.pid))
        self.assertIsNone(child.returncode, "its end had not been asked for")
        child.wait(5)
        self.assertIsNone(S.process_start(child.pid))


class CaptureSeam(Case):
    """What the supervisor asks of a capture module, with a fake in the module's place."""

    def launcher(self):
        """Replaces `Popen`: children that end when they are signaled."""
        children = []

        def launch(command, **kwargs):
            child = mock.Mock(args=command, pid=2 ** 22 + 7, kwargs=kwargs)
            child.poll.return_value = None
            child.send_signal.side_effect = lambda number: setattr(child.poll, "return_value",
                                                                   -number)
            children.append(child)
            return child

        self.enterContext(mock.patch.object(S.subprocess, "Popen", side_effect=launch))
        # They begin no file, so nothing is to be waited for (`Writer.await_file`).
        self.enterContext(mock.patch.object(S, "BEGINS_SECONDS", 0))
        self.enterContext(mock.patch.object(S, "display_size", side_effect=AssertionError))
        # A recorder asks when its own process started, on macOS through `ps`, which is a
        # child that this stand-in cannot be.
        self.enterContext(mock.patch.object(S, "process_start", return_value="a start"))
        return children

    def test_the_module_is_chosen_by_the_system(self):
        for platform, name in (("win32", "windows"), ("darwin", "macos"), ("linux", "linux"),
                               ("freebsd14", "linux")):
            with mock.patch.object(S.sys, "platform", platform), \
                    mock.patch.object(S.importlib, "import_module") as load:
                self.assertIs(S.capture_module(), load.return_value)
            load.assert_called_once_with("jobos.client.recorder." + name)

    def test_auto_builds_the_capture_with_the_settings_and_both_writers(self):
        made = self.capturing_ring()
        capture = made.capture
        self.assertIsInstance(capture, FakeCapture)
        self.assertIs(capture.cfg, made.cfg)
        self.assertIs(capture.writers, made.writers)
        self.assertIs(capture.die_with_parent, S._die_with_parent)
        video, audio = made.writers
        self.assertEqual((video.name, audio.name), ("video", "audio"))
        self.assertIs(video.capture, capture)
        self.assertIs(audio.capture, capture)

    def test_the_capture_supplies_inputs_maps_feeders_and_the_environment(self):
        made = self.capturing_ring()
        video, audio = made.writers
        base = "ffmpeg -hide_banner -loglevel error -nostdin -y".split()
        out = "-flush_packets 1 -f matroska -cluster_time_limit 1000".split()
        self.assertEqual(video.video_command("v.mkv"), base + (
            "-f rawvideo -i - -c:v fake264 -fps_mode vfr -f segment -segment_time 1000000 "
            "-avoid_negative_ts disabled -strftime 1 -segment_format_options "
            "flush_packets=1:cluster_time_limit=1000 v.mkv").split())
        self.assertEqual(video.encoder, "fake264")
        self.assertEqual(
            audio.audio_command("a.mkv"),
            base + ("-f s16le -ar 48000 -ac 2 -i - -map [far] -map [near] "
                    "-c:a libopus -b:a 40k -application audio -ac 1 "
                    "-metadata:s:a:0 title=far -metadata:s:a:1 title=near "
                    "-thread_queue_size 6000").split()
            + out + ["a.mkv"])
        self.assertEqual((video.feeder_command(), audio.feeder_command()),
                         (["feeder", "video"], ["feeder", "audio"]))
        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}):
            env = video._env()
        # The display is the capture module's matter; the settings' display is not put in.
        self.assertEqual((env["CAPTURE"], env["TZ"], env["DISPLAY"]), ("set", "UTC", ":99"))

    def test_a_feeder_that_lasts_lets_ffmpeg_cut_the_files(self):
        made = self.capturing_ring()
        made.capture.lasting = ("video",)
        video, audio = made.writers
        self.assertEqual((video.cut_by_ffmpeg(), audio.cut_by_ffmpeg()), (True, False))
        command = video.video_command("ignored.mkv")
        self.assertEqual(
            command[command.index("fake264") + 1:],
            ["-f", "segment", "-segment_time", "300", "-segment_atclocktime", "1",
             "-segment_clocktime_offset", "0.05", "-reset_timestamps", "1", "-strftime", "1",
             "-segment_format_options", "flush_packets=1:cluster_time_limit=1000",
             video.pattern()])
        # The supervisor leaves such a writer alone at a boundary, and still cuts the other.
        for writer in made.writers:
            writer.proc = mock.Mock(poll=mock.Mock(return_value=None))
            writer.segment_started_at = S.now() - 2 * self.cfg["segment_seconds"]
        self.assertEqual((video.roll_due(), audio.roll_due()), (False, True))

    def test_the_feeder_of_the_sound_can_last_as_well(self):
        made = self.capturing_ring()
        video, audio = made.writers
        single = audio.audio_command("a.mkv")
        made.capture.lasting = ("audio",)
        self.assertEqual((video.cut_by_ffmpeg(), audio.cut_by_ffmpeg()), (False, True))
        command = audio.audio_command("ignored.mkv")
        encoded = command.index("-thread_queue_size") + 2
        self.assertEqual(
            command[encoded:],
            ["-f", "segment", "-segment_time", "300", "-segment_atclocktime", "1",
             "-segment_clocktime_offset", "0.05", "-reset_timestamps", "1", "-strftime", "1",
             "-segment_format_options", "flush_packets=1:cluster_time_limit=1000",
             audio.pattern()])
        self.assertEqual(audio.pattern(), os.path.join(self.root, "a-%Y%m%dT%H%M%S.mkv"))
        # What is encoded, and how, is the same whoever cuts the files.
        self.assertEqual(command[:encoded], single[:encoded])
        self.assertEqual(single[encoded:],
                         ["-flush_packets", "1", "-f", "matroska", "-cluster_time_limit", "1000",
                          "a.mkv"])
        # The picture's writer still writes the one file that it is given.
        self.assertEqual(video.video_command("v.mkv")[-1], "v.mkv")
        # The supervisor leaves the sound's writer alone at a boundary, and cuts the other.
        for writer in made.writers:
            writer.proc = mock.Mock(poll=mock.Mock(return_value=None))
            writer.segment_started_at = S.now() - 2 * self.cfg["segment_seconds"]
        writes_since(video, S.now() - 2 * self.cfg["segment_seconds"])
        self.assertEqual((video.roll_due(), audio.roll_due()), (True, False))
        made.capture.lasting = ("video", "audio")
        self.assertEqual((video.roll_due(), audio.roll_due()), (False, False))

    def test_a_sound_that_lasts_gets_no_new_programs_at_a_boundary(self):
        """ffmpeg begins the next file there. The sign of life is the growth of the two newest
        files together, so it is seen across the cut, and a writer whose files stand still is
        started again like any other."""
        children = self.launcher()
        made = self.capturing_ring(stall_seconds=10, idle_retry_seconds=30)
        made.capture.lasting = ("audio",)
        audio = made.writers[1]
        clock = [T0 + 290.0]
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: clock[0]))
        self.assertEqual(audio.tick(True)["state"], "running")
        put(self.root, "a", T0 + 290, 100, mtime=clock[0])
        clock[0] += 5
        self.assertEqual(audio.tick(True)["state"], "running")
        # The boundary has passed, and ffmpeg has begun the next file.
        clock[0] = T0 + 305.0
        put(self.root, "a", T0 + 300, 40, mtime=clock[0])
        state = audio.tick(True)
        self.assertEqual((state["state"], state["last_growth_at"], state["newest_bytes"]),
                         ("running", T0 + 305.0, 140))
        self.assertEqual((len(children), state["restarts"]), (2, 1))
        for child in children:
            child.send_signal.assert_not_called()
        # No program has ended with the file, so the status has no cost of a closed one, as
        # for a picture that lasts.
        self.assertEqual(audio.report(), {"last_segment": None})
        # Nothing grows any more.
        clock[0] += 11
        self.assertEqual(audio.tick(True)["state"], "idle")
        feeder, encoder = children
        encoder.send_signal.assert_called_once_with(signal.SIGINT)
        feeder.send_signal.assert_called_once_with(signal.SIGTERM)
        clock[0] += 30
        self.assertEqual((audio.tick(True)["restarts"], len(children)), (2, 4))

    def writing_sound(self, second, lasting=("audio",)):
        """A sound writer that was started at this second of a period and has begun its file.
        Returns the writer, a clock that it reads, and what it does from now on: `start` for new
        programs and `end` for the end of the old ones."""
        self.launcher()
        made = self.capturing_ring()
        made.capture.lasting = lasting
        audio, clock, done = made.writers[1], [float(T0 + second)], []
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: clock[0]))
        audio.tick(True)
        put(self.root, "a", T0 + second, 100, mtime=clock[0])
        start, end = audio.start, audio._stop_pair
        self.enterContext(mock.patch.object(audio, "start", lambda *feeder: (
            done.append("start"), start(*feeder))))
        self.enterContext(mock.patch.object(audio, "_stop_pair", lambda *pair, **more: (
            done.append("end"), end(*pair, **more))))
        return audio, clock, done

    def test_new_programs_that_are_asked_for_begin_before_the_old_ones_end(self):
        audio, clock, done = self.writing_sound(100)
        clock[0] += 5
        self.assertEqual((audio.tick(True)["state"], done), ("running", []))
        old = audio.feeder, audio.proc
        audio.renew = True
        clock[0] += 5
        state = audio.tick(True)
        self.assertEqual(done, ["start", "end"])
        self.assertNotIn(audio.proc, old)
        for child in old:
            child.send_signal.assert_called_once()
        self.assertEqual((state["state"], state["alive"], state["restarts"]),
                         ("running", True, 1), "a new file is no restart")
        self.assertIn("audio: a new file with new programs, because they are asked for",
                      self.log_text())
        clock[0] += 5
        audio.tick(True)
        self.assertEqual(done, ["start", "end"], "it was asked for once")

    def test_the_old_programs_go_on_until_the_next_file_is_there(self):
        """For three seconds at the most, and no longer than the next encoder runs."""
        for there_after, ended_after, waits in ((3, None, 3), (None, None, 60), (None, 5, 5)):
            with self.subTest(there_after=there_after, ended_after=ended_after):
                audio, clock, done = self.writing_sound(100, lasting=())
                clock[0], waited = T0 + 302.0, []

                def sleep(seconds):
                    waited.append(seconds)
                    self.assertEqual(done, ["start"])
                    if len(waited) == there_after:
                        put(self.root, "a", T0 + 302, 100)
                    if len(waited) == ended_after:
                        audio.proc.poll.return_value = 1

                with mock.patch.object(S, "BEGINS_SECONDS", 3), mock.patch.object(
                        S, "time", types.SimpleNamespace(**{**vars(time), "sleep": sleep})):
                    audio.tick(True)
                self.assertEqual((waited, done[:2]), ([0.05] * waits, ["start", "end"]))
                self.doCleanups()
                self.setUp()

    def test_two_encoders_that_name_their_files_never_begin_one_in_the_same_second(self):
        """So the old one ends first where it can make its cut meanwhile, and where it has just
        begun a file. `begun` is when it began the newest of its files."""
        audio, clock, done = self.writing_sound(100)
        for second, begun, first in ((287.9, 100, "start"), (288.0, 100, "end"),
                                     (299.9, 100, "end"), (300.1, 100, "end"),
                                     (300.9, 300, "end"), (301.0, 300, "start")):
            with self.subTest(second=second, begun=begun):
                for name in segment_files(self.root):
                    os.remove(os.path.join(self.root, name))
                put(self.root, "a", T0 + begun, 100)
                audio.encoders = [(audio.proc, ring.segment_name("a", T0 + 100))]
                clock[0] = T0 + second
                done.clear()
                audio.renew = True
                audio.tick(True)
                self.assertEqual(done, ["start", "end"] if first == "start" else ["end", "start"])
                self.assertTrue(audio.alive())

    def test_an_encoder_that_has_begun_no_file_so_far_ends_before_the_next_one_starts(self):
        audio, clock, done = self.writing_sound(100)
        os.remove(os.path.join(self.root, ring.segment_name("a", T0 + 100)))
        clock[0] += 5
        audio.renew = True
        audio.tick(True)
        self.assertEqual(done, ["end", "start"])

    def test_a_writer_of_one_file_gets_new_programs_at_any_moment(self):
        """The recorder names its file."""
        audio, clock, done = self.writing_sound(100, lasting=())
        clock[0] = T0 + 299.5
        audio.renew = True
        audio.tick(True)
        self.assertEqual(done, ["start", "end"])
        self.assertEqual(os.path.basename(audio.proc.args[-1]), ring.segment_name("a", T0 + 299))

    def test_a_file_that_is_to_be_closed_early_is_closed_by_the_next_one(self):
        """With new programs, as at the end of a period, where the module's writer does not last,
        and on Windows, where an encoder ends with its feeder alone. Elsewhere a feeder that lasts
        goes on, but not where new programs are asked for as well."""
        for lasting, windows, renew, goes_on in (((), False, False, False),
                                                 (("audio",), True, False, False),
                                                 (("audio",), False, True, False),
                                                 (("audio",), False, False, True)):
            with self.subTest(lasting=lasting, windows=windows, renew=renew), \
                    mock.patch.object(S, "WINDOWS", windows):
                audio, clock, done = self.writing_sound(100, lasting=lasting)
                feeder, encoder = audio.feeder, audio.proc
                audio.cut, audio.renew = True, renew
                clock[0] += 50
                state = audio.tick(True)
                self.assertEqual((state["state"], state["restarts"]), ("running", 1))
                self.assertEqual(done, ["end", "start"] if goes_on else ["start", "end"])
                self.assertIsNot(audio.proc, encoder)
                self.assertEqual(audio.feeder is feeder, goes_on)
                self.assertEqual(feeder.send_signal.called, not goes_on)
                self.assertIs(audio.proc.kwargs["stdin"], audio.feeder.stdout)
                clock[0] += 5
                audio.tick(True)
                self.assertEqual(len(done), 2, "it was asked for once")
                self.doCleanups()
                self.setUp()

    def test_a_cut_of_the_sound_that_ffmpeg_does_not_make_is_made_with_new_programs(self):
        """It cuts by the packets of its first input, and none come where that has ended. And
        where the computer slept from one period into a later part of another, it sees no
        boundary."""
        audio, clock, done = self.writing_sound(100)
        clock[0] = T0 + 312.0
        self.assertEqual((audio.tick(True)["state"], done), ("running", []))
        clock[0] = T0 + 312.1
        self.assertEqual(audio.tick(True)["state"], "running")
        self.assertEqual(done, ["end", "start"])
        self.assertIn("because ffmpeg has not begun one for this period", self.log_text())
        # The next writer has begun no file so far, and is left to it.
        clock[0] += 5
        audio.tick(True)
        self.assertEqual(done, ["end", "start"])

    def test_a_cut_of_the_sound_that_came_behind_the_passs_look_is_not_made_again(self):
        """A pass reads the ring once, before the film's turn, and on a slow computer that turn can
        take longer than the cut of the sound may."""
        audio, clock, done = self.writing_sound(100)
        clock[0] = T0 + 299.9
        before = S.Listing(self.root, ["a"])
        put(self.root, "a", T0 + 300, 100)
        clock[0] = T0 + 318
        self.assertEqual((audio.tick(True, before)["state"], done), ("running", []))
        self.assertNotIn("a new file with new programs", self.log_text())

    def test_a_cut_of_the_picture_is_waited_for(self):
        """It comes with a key frame, and how far those are apart is a setting."""
        self.launcher()
        made = self.capturing_ring()
        made.capture.lasting = ("video",)
        video, clock = made.writers[0], [T0 + 100.0]
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: clock[0]))
        video.tick(True)
        put(self.root, "v", T0 + 100, 100, mtime=clock[0])
        encoder, clock[0] = video.proc, T0 + 340.0
        video.tick(True)
        self.assertIs(video.proc, encoder)

    def test_a_feeder_is_started_first_and_its_output_given_to_the_encoder(self):
        children = self.launcher()
        made = self.capturing_ring()
        video = made.writers[0]
        with mock.patch.object(S, "now", return_value=float(T0)):
            video.start()
        feeder, encoder = children
        self.assertEqual(feeder.args, ["feeder", "video"])
        self.assertEqual(feeder.kwargs["stdout"], subprocess.PIPE)
        self.assertIs(feeder.kwargs["stderr"], made.logfh)
        self.assertEqual(encoder.args[0], "ffmpeg")
        self.assertEqual(encoder.args[-1], video.pattern(), "ffmpeg names the film")
        self.assertIs(encoder.kwargs["stdin"], feeder.stdout)
        # The supervisor keeps no end of the pipe.
        feeder.stdout.close.assert_called_once_with()
        for child in children:
            self.assertEqual(child.kwargs["env"]["TZ"], "UTC")
            self.assertEqual(child.kwargs["env"]["CAPTURE"], "set")
            for key, value in S.CHILD.items():
                self.assertEqual(child.kwargs[key], value)
        self.assertIs(video.feeder, feeder)
        self.assertIs(video.proc, encoder)
        self.assertEqual((video.restarts, video.started_at, video.segment_started_at),
                         (1, float(T0), float(T0)))
        self.assertTrue(video.alive())

    def test_on_windows_the_programs_of_the_sound_run_at_normal_priority(self):
        """The recorder runs below it there, and what it starts does so too unless it asks for
        another one. The programs of the picture ask for none."""
        children = self.launcher()
        made = self.capturing_ring()
        with mock.patch.object(S, "now", return_value=float(T0)), \
                mock.patch.object(S, "WINDOWS", True), \
                mock.patch.object(S, "CHILD", {"creationflags": 0x08000000}):
            for writer in made.writers:
                writer.start()
        self.assertEqual([(child.args[0], child.kwargs["creationflags"]) for child in children],
                         [("feeder", 0x08000000), ("ffmpeg", 0x08000000),
                          ("feeder", 0x08000020), ("ffmpeg", 0x08000020)])

    def test_an_encoder_that_cannot_be_started_leaves_no_open_pipe(self):
        children = self.launcher()
        made = self.capturing_ring()
        video = made.writers[0]
        launch = S.subprocess.Popen.side_effect

        def only_the_feeder(command, **kwargs):
            if command[0] == "ffmpeg":
                raise FileNotFoundError("ffmpeg")
            return launch(command, **kwargs)

        S.subprocess.Popen.side_effect = only_the_feeder
        with self.assertRaises(FileNotFoundError):
            video.start()
        [feeder] = children
        feeder.stdout.close.assert_called_once_with()
        # The feeder is still the writer's, so that stopping the writer ends it.
        video.stop()
        feeder.send_signal.assert_called_once_with(signal.SIGTERM)

    def test_a_feeder_that_ended_is_told_to_the_capture_and_both_are_replaced(self):
        children = self.launcher()
        made = self.capturing_ring()
        video = made.writers[0]
        self.assertEqual(video.tick(True)["state"], "running")
        feeder, encoder = children
        feeder.poll.return_value = 3
        self.assertFalse(video.alive())
        state = video.tick(True)
        self.assertEqual(made.capture.exits, [(3, "video")])
        # The half that still ran was closed properly, then a new pair started.
        encoder.send_signal.assert_called_once_with(signal.SIGINT)
        feeder.send_signal.assert_not_called()
        self.assertEqual(len(children), 4)
        self.assertEqual((state["state"], state["restarts"], state["alive"]), ("running", 2, True))

    def test_a_feeder_that_ended_by_itself_is_replaced_without_the_wait_of_a_standstill(self):
        """A writer that stood still is started again only after `idle_retry_seconds`. A
        feeder that ended by itself has said why with its exit code, which the capture
        module is told: the pair is replaced on the pass that finds it ended."""
        children = self.launcher()
        made = self.capturing_ring(stall_seconds=10, idle_retry_seconds=30)
        video = made.writers[0]
        clock = [1000.0]
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: clock[0]))
        video.tick(True)
        clock[0] += 11                          # a standstill: stopped, and due again at 1041
        self.assertEqual(video.tick(True)["state"], "idle")
        clock[0] += 29
        self.assertEqual((video.tick(True)["state"], len(children)), ("waiting", 2))
        clock[0] += 1
        video.tick(True)
        self.assertEqual(len(children), 4)
        children[2].poll.return_value = 7       # the new feeder ends, with a status of its own
        clock[0] += 5
        state = video.tick(True)
        self.assertEqual(made.capture.exits, [(7, "video")])
        self.assertEqual((len(children), state["restarts"], state["alive"]), (6, 3, True))
        self.assertIn("video: started (start 3)", self.log_text())

    def test_without_a_signal_no_child_is_started(self):
        children = self.launcher()
        made = self.capturing_ring()
        for writer in made.writers:
            self.assertEqual(writer.tick(False)["state"], "no_signal")
        self.assertEqual(children, [])

    def run_one_pass(self, made):
        def end_after_one_pass(_seconds):
            made.stop_flag = True

        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S.time, "sleep", side_effect=end_after_one_pass):
                self.assertEqual(made.run(), 0)
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        with open(self.cfg["status_path"], encoding="utf-8") as source:
            return json.load(source)

    def test_each_pass_goes_by_the_time_zone_that_the_computer_has_by_then(self):
        self.launcher()
        made = self.capturing_ring()
        with journey() as travels:
            seen, answers = [], made.capture.signal
            made.capture.signal = lambda desktop: (seen.append(shown()), answers(desktop))[1]
            travels()
            self.run_one_pass(made)
        self.assertEqual(seen, [AFTER])

    def test_each_pass_asks_the_capture_and_the_end_closes_it(self):
        children = self.launcher()
        Path(self.cfg["bound_path"]).touch()
        newest = put(self.root, "v", T0, 7)
        made = self.capturing_ring()
        status = self.run_one_pass(made)
        capture = made.capture
        self.assertEqual(capture.asked, ["signal", "close"])
        self.assertIs(capture.given, S.desktop_signal)
        # It is shown the video segments, and what it reports goes into both status files.
        self.assertEqual(capture.reports, [[(newest, 7, T0)]] * 2)
        self.assertEqual(capture.written, [{"gate": "recording"}] * 2)
        self.assertEqual(status["capture"], {"gate": "recording"})
        self.assertEqual((status["signal"], status["video"]["state"], status["audio"]["state"]),
                         ("screen 1", "stopped", "stopped"))
        self.assertEqual(made.writers[0].encoder, "fake264")
        # Two pairs were started, and each process was told once to end.
        self.assertEqual([child.args[0] for child in children],
                         ["feeder", "ffmpeg", "feeder", "ffmpeg"])
        for child in children:
            child.send_signal.assert_called_once()
        self.assertIn("signal: screen 1", self.log_text())

    def test_a_capture_that_says_no_keeps_the_writers_off(self):
        children = self.launcher()
        made = self.capturing_ring()
        made.capture.answer = ""
        status = self.run_one_pass(made)
        self.assertEqual(children, [])
        self.assertEqual(status["signal"], "")
        self.assertEqual(status["capture"], {"gate": "paused"})
        self.assertIn("signal: none", self.log_text())


class Tenths:
    """The supervisor's clock and its sleep in a test of `_stop_pair`. Time passes only while
    the code under test sleeps, and is counted in tenths of a second, so that it adds up
    exactly. A wait that goes on for a minute fails the test instead of holding it up.

    `suspended` says in which of these tenths the computer is suspended, and for how many
    seconds. The clock goes on in that time, and no program does."""

    def __init__(self, suspended=()):
        self.passed, self.suspended = 0, dict(suspended)

    def now(self):
        return 100 + self.passed / 10 + sum(
            seconds for tenth, seconds in self.suspended.items() if tenth < self.passed)

    def sleep(self, seconds):
        self.passed += round(seconds * 10)
        if self.passed > 600:
            raise AssertionError("the wait for a process goes on without an end")


class Held:
    """The supervisor's clock in a test with real writers. It stands still at the moment it
    was given, so that no period ends while this computer takes its time over a real program.
    A moment that was held for a minute is let go and runs on from there. The time that a
    writer has to end is not read from this clock (`patient`)."""

    def __init__(self, moment):
        self.hold(moment)

    def hold(self, moment):
        self.moment, self.let_go = moment, time.monotonic() + 60

    def now(self):
        return self.moment + max(0.0, time.monotonic() - self.let_go)


def patient():
    """Give a real program a minute in the place of five seconds to end, on a computer that takes
    its time over it."""
    return mock.patch.object(S, "STOP_SECONDS", 60)


class Stopping(unittest.TestCase):
    """How a pair of processes is ended so that the encoder can close its file."""

    CHILD = ("import signal, sys, time\n"
             "signal.signal(signal.SIGINT, lambda *_: sys.exit(21))\n"
             "signal.signal(signal.SIGTERM, lambda *_: sys.exit(22))\n"
             "print('ready', flush=True)\n"
             "time.sleep(60)\n")

    def setUp(self):
        self.clock = Tenths()

    def child(self):
        process = subprocess.Popen([sys.executable, "-c", self.CHILD], stdout=subprocess.PIPE)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), b"ready")
        return process

    def process(self, ends_after=None, code=0):
        """A stand-in for a process that ends this many tenths of a second into the test, or
        never, whatever it is told."""
        child = mock.Mock()
        child.poll.side_effect = lambda: (
            None if ends_after is None or self.clock.passed < ends_after else code)
        return child

    def stop(self, *programs, windows=False):
        """`_stop_pair` on the test's clock, which every clock of the system follows. Returns the
        tenths of a second that it took."""
        began = self.clock.passed
        clocks = types.SimpleNamespace(**{**vars(time), "sleep": self.clock.sleep, **dict.fromkeys(
            ("time", "monotonic", "perf_counter"), self.clock.now)})
        with mock.patch.object(S, "WINDOWS", windows), mock.patch.object(S, "time", clocks):
            S.Writer._stop_pair(*programs)
        return self.clock.passed - began

    @unittest.skipUnless(os.name == "posix", "needs signals that a process can answer")
    def test_the_encoder_is_interrupted_and_the_feeder_terminated(self):
        encoder, feeder = self.child(), self.child()
        with patient():
            S.Writer._stop_pair(encoder, feeder)
        self.assertEqual((encoder.poll(), feeder.poll()), (21, 22))

    def test_on_windows_only_the_feeder_is_told_to_end(self):
        encoder, feeder = mock.Mock(), mock.Mock()
        encoder.poll.side_effect = [None, 0, 0, 0]
        feeder.poll.side_effect = [None, 1, 1, 1]
        with mock.patch.object(S, "WINDOWS", True), mock.patch.object(S.time, "sleep"):
            S.Writer._stop_pair(encoder, feeder)
        encoder.send_signal.assert_not_called()
        encoder.kill.assert_not_called()
        feeder.send_signal.assert_called_once_with(signal.SIGTERM)

    def test_what_still_runs_after_five_seconds_is_killed_and_waited_for(self):
        encoder, feeder = self.process(), self.process()
        both = mock.Mock()
        both.attach_mock(encoder, "encoder")
        both.attach_mock(feeder, "feeder")
        self.assertEqual(self.stop(encoder, feeder), 50)
        # The encoder is told first, and each in its own way.
        self.assertEqual([told for told in both.mock_calls if "send_signal" in told[0]],
                         [mock.call.encoder.send_signal(signal.SIGINT),
                          mock.call.feeder.send_signal(signal.SIGTERM)])
        for child in (encoder, feeder):
            child.kill.assert_called_once_with()
            # A killed process is not gone in that moment, so its end is waited for.
            self.assertEqual(child.mock_calls[-2:],
                             [mock.call.kill(), mock.call.wait(timeout=3)])

    def test_a_feeder_that_has_said_that_it_ends_is_left_to_finish_its_files(self):
        """Nobody waits for it either."""
        encoder, feeder = self.process(4), self.process()
        with mock.patch.object(shared, "said", lambda program: (
                shared.LOCKED if program is feeder else program.poll())):
            self.assertEqual(self.stop(encoder, feeder), 4)
        encoder.send_signal.assert_called_once_with(signal.SIGINT)
        feeder.send_signal.assert_not_called()
        feeder.kill.assert_not_called()

    def test_an_encoder_has_its_five_seconds_also_where_the_computer_sleeps_meanwhile(self):
        """It goes on with the end of its file when the computer has woken. A screen that locks
        right before the computer sleeps has the encoders ended at that moment."""
        for windows in (False, True):
            for asleep in (7, 60, 8 * 3600):
                for ends in (4, 11, 50):
                    with self.subTest(windows=windows, asleep=asleep, ends=ends):
                        self.clock = Tenths({3: asleep})
                        encoder, feeder = self.process(ends), self.process(1)
                        self.assertEqual(self.stop(encoder, feeder, windows=windows), ends)
                        encoder.kill.assert_not_called()

    def test_the_programs_of_both_writers_end_in_the_same_time(self):
        """The sound does not go on while a busy disk holds up the end of the film."""
        encoders = [(0, "film", signal.SIGINT), (0, "sound", signal.SIGINT)]
        feeders = [(0, "screen", signal.SIGTERM), (0, "ear", signal.SIGTERM)]
        for windows, wanted in ((False, encoders + feeders), (True, feeders)):
            with self.subTest(windows=windows):
                self.clock, told, all_four = Tenths(), [], {}
                for name, ends_after in (("film", 30), ("screen", 1), ("sound", 2), ("ear", 1)):
                    one = all_four[name] = self.process(ends_after)
                    one.stdout.closed = False
                    one.send_signal.side_effect = lambda number, name=name: told.append(
                        (self.clock.passed, name, number))
                self.assertEqual(self.stop(*all_four.values(), windows=windows), 30)
                self.assertEqual(told, wanted, "each is told once, before one is waited for")
                for name in ("screen", "ear"):
                    all_four[name].stdout.close.assert_called_once_with()

    def test_they_have_the_five_seconds_together(self):
        film, sound = self.process(), self.process()
        self.assertEqual(self.stop(film, None, sound, None), 50)
        for one in (film, sound):
            one.kill.assert_called_once_with()
            one.wait.assert_called_once_with(timeout=3)

    def test_it_has_no_more_than_those_however_often_the_computer_sleeps(self):
        for suspended in ({}, {0: 7}, {49: 60}, {0: 600, 20: 600, 49: 600}):
            with self.subTest(suspended):
                self.clock = Tenths(suspended)
                encoder = self.process(ends_after=51)
                self.assertEqual(self.stop(encoder, self.process(1)), 50)
                encoder.kill.assert_called_once_with()
                encoder.wait.assert_called_once_with(timeout=3)

    def test_a_process_that_answered_its_signal_is_not_killed(self):
        encoder, feeder = self.process(ends_after=10), self.process()
        self.assertEqual(self.stop(encoder, feeder), 50)
        encoder.kill.assert_not_called()
        encoder.wait.assert_not_called()
        feeder.kill.assert_called_once_with()
        feeder.wait.assert_called_once_with(timeout=3)

    def test_nothing_is_waited_for_once_both_have_ended(self):
        for encoder_ends, feeder_ends in ((10, 3), (3, 10)):
            with self.subTest(encoder=encoder_ends, feeder=feeder_ends):
                encoder, feeder = self.process(encoder_ends), self.process(feeder_ends)
                self.assertEqual(self.stop(encoder, feeder), 10)
                for child in (encoder, feeder):
                    child.kill.assert_not_called()
                    child.wait.assert_not_called()
                self.clock = Tenths()

    def test_a_killed_process_that_does_not_end_is_waited_for_no_longer(self):
        """One that the system cannot end must not hold up the recorder."""
        feeder = self.process()
        feeder.wait.side_effect = subprocess.TimeoutExpired("feeder", 3)
        self.assertEqual(self.stop(None, feeder), 50)
        feeder.wait.assert_called_once_with(timeout=3)

    def test_a_process_that_is_gone_is_left_alone(self):
        encoder = self.process(ends_after=0)
        self.assertEqual(self.stop(encoder, None), 0)
        self.assertEqual(self.stop(None, None), 0)
        encoder.send_signal.assert_not_called()
        encoder.kill.assert_not_called()


class EntryPoint(Case):
    def main(self, *arguments, ffmpeg=True):
        """`main` with the recorder itself replaced: `(exit code, settings it was started with
        or None, what went to stdout, what went to stderr)`. Whether this computer has an
        ffmpeg is the test's to say."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(S, "Ring") as made, \
                mock.patch.object(S.programs, "find", lambda name: name if ffmpeg else None), \
                mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            made.return_value.run.return_value = 0
            code = S.main(list(arguments))
        started = made.call_args.args[0] if made.called else None
        return code, started, out.getvalue(), err.getvalue()

    def test_the_tracks_are_sized_with_the_ffprobe_of_the_configured_ffmpeg(self):
        """Not with whatever is called ffprobe: the two come as a pair, and on Windows the
        system need not find either by its name."""
        with mock.patch.object(S, "track_sizes", return_value={}) as sized, \
                mock.patch.object(S.programs, "ffprobe_for", lambda ffmpeg: f"probe of {ffmpeg}"):
            code, _started, out, _err = self.main("--root", self.root, "--tracks")
        self.assertEqual((code, json.loads(out)), (0, {}))
        self.assertEqual(sized.call_args.kwargs["ffprobe"], "probe of ffmpeg")

    def settings_file(self, value):
        path = os.path.join(self.tmp, "recorder.json")
        with open(path, "w", encoding="utf-8") as out:
            out.write(value if isinstance(value, str) else json.dumps(value))
        return path

    def test_without_a_settings_file_the_defaults_record(self):
        code, started, _out, err = self.main()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(started, self.defaults())
        self.assertIn("note_path", started)

    def test_the_settings_file_of_the_configuration_directory_is_applied(self):
        os.makedirs(os.path.join(self.home, "config"))
        with open(os.path.join(self.home, "config", "recorder.json"), "w", encoding="utf-8") as out:
            json.dump({"max_bytes": 12345}, out)
        code, started, _out, _err = self.main()
        self.assertEqual((code, started["max_bytes"]), (0, 12345))

    def test_a_named_settings_file_that_is_missing_stops_the_start(self):
        missing = os.path.join(self.tmp, "missing.json")
        code, started, _out, err = self.main("--config", missing)
        self.assertEqual((code, started), (1, None))
        self.assertIn(missing, err)

    def test_a_settings_file_that_cannot_be_read_stops_the_start(self):
        path = self.settings_file("{broken")
        code, started, _out, err = self.main("--config", path)
        self.assertEqual((code, started), (1, None))
        self.assertIn(path, err)

    def test_without_a_capture_module_the_devices_must_be_named(self):
        path = self.settings_file({"capture": "none", "display": ":7"})
        code, started, _out, err = self.main("--config", path)
        self.assertEqual((code, started), (1, None))
        self.assertIn("far_source, near_source", err)
        self.assertNotIn("display", err)
        path = self.settings_file({"capture": "none", "display": ":7", "far_source": "far.monitor",
                                   "near_source": "mic"})
        code, started, _out, _err = self.main("--config", path)
        self.assertEqual((code, started["display"]), (0, ":7"))

    def test_a_computer_without_ffmpeg_is_told_so_at_the_start(self):
        code, started, _out, err = self.main(ffmpeg=False)
        self.assertEqual((code, started), (1, None))
        self.assertIn("cannot find ffmpeg (ffmpeg)", err)
        # Reading what is there needs no encoder.
        Path(self.root, "status.json").write_text("{}", encoding="utf-8")
        code, _started, out, _err = self.main("--root", self.root, "--status", ffmpeg=False)
        self.assertEqual((code, out.strip()), (0, "{}"))

    def test_a_recorder_that_is_refused_its_ring_ends_with_one_line(self):
        err = io.StringIO()
        with mock.patch.object(S, "Ring", side_effect=AlreadyRunning()), \
                mock.patch.object(S.programs, "find", lambda name: name), \
                mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                contextlib.redirect_stderr(err):
            code = S.main([])
        self.assertEqual((code, err.getvalue()), (
            1, "a recorder already runs on this computer. `jobos client stop` ends it.\n"))

    def test_one_that_finds_another_in_its_ring_later_ends_with_the_same_line(self):
        """While it waited for the volume that the ring is on, another one was quicker."""
        err, waited = io.StringIO(), mock.Mock()
        waited.run.side_effect = AlreadyRunning()
        with mock.patch.object(S, "Ring", return_value=waited), \
                mock.patch.object(S.programs, "find", lambda name: name), \
                mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                contextlib.redirect_stderr(err):
            code = S.main([])
        self.assertEqual((code, err.getvalue()), (
            1, "a recorder already runs on this computer. `jobos client stop` ends it.\n"))

    def test_the_command_line_overrides_the_settings_file(self):
        path = self.settings_file({"segment_seconds": 60, "max_bytes": 5})
        code, started, _out, _err = self.main("--config", path, "--segment-seconds", "120",
                                              "--max-bytes", "7")
        self.assertEqual((code, started["segment_seconds"], started["max_bytes"]), (0, 120, 7))
        self.assertNotIn("note_path", started, "the commands are not about this run")

    def test_a_named_directory_takes_the_status_and_the_log_with_it(self):
        code, started, _out, _err = self.main("--root", self.root)
        self.assertEqual(code, 0)
        self.assertEqual((started["root"], started["status_path"], started["log_path"]),
                         (self.root, os.path.join(self.root, "status.json"),
                          os.path.join(self.root, "recorder.log")))
        self.assertNotIn("note_path", started, "the commands are not about this run")

    def test_the_status_file_is_printed(self):
        code, started, _out, err = self.main("--root", self.root, "--status")
        self.assertEqual((code, started), (1, None))
        self.assertIn("no status", err)
        Path(self.root, "status.json").write_text('{"signal": ""}', encoding="utf-8")
        code, started, out, _err = self.main("--root", self.root, "--status")
        self.assertEqual((code, started, json.loads(out)), (0, None, {"signal": ""}))

    def test_the_module_runs_as_a_program(self):
        Path(self.root, "status.json").write_text('{"signal": ""}', encoding="utf-8")
        env = helper_environment(dict(os.environ, JOBOS_HOME=self.home))
        done = subprocess.run(
            [sys.executable, "-B", "-m", "jobos.client.recorder.supervisor", "--root", self.root,
             "--status"], capture_output=True, text=True, env=env, cwd=self.tmp, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"signal": ""})

    def test_every_command_line_starts_the_ffmpeg_that_was_found(self):
        """Where the program is not on the `PATH` of this process, as on Windows right
        after it was installed, the system would not find it by its name."""
        device = os.path.join(self.tmp, "renderD128")
        Path(device).touch()
        with mock.patch.object(S.programs, "find", lambda name: f"/found/{name}"):
            made = self.capturing_ring(ffmpeg="ffmpeg", vaapi_device=device)
        video, audio = made.writers
        self.assertEqual(video.video_command("v.mkv")[0], "/found/ffmpeg")
        self.assertEqual(audio.audio_command("a.mkv")[0], "/found/ffmpeg")
        # The capture module has the same settings, for its feeders and its test encodes.
        self.assertEqual(made.capture.cfg["ffmpeg"], "/found/ffmpeg")
        with mock.patch.object(S.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertTrue(S.vaapi_usable(made.cfg))
        self.assertEqual(run.call_args.args[0][0], "/found/ffmpeg")

    def test_an_ffmpeg_that_is_not_found_keeps_the_name_the_settings_gave_it(self):
        with mock.patch.object(S.programs, "find", lambda name: None):
            made = self.new_ring(ffmpeg="ffmpeg")
            self.assertIn("cannot find ffmpeg (ffmpeg)", S.cannot_start(made.cfg))
        self.assertEqual(made.writers[0].video_command("v.mkv")[0], "ffmpeg")


def sound(path, far, near, seconds=20, titles=("far", "near")):
    """An audio segment as the recorder writes it: two mono Opus streams, titled by side. A
    side that is on carries pink noise, which Opus can squeeze as little as speech; a side that
    is off carries silence."""
    def source(on):
        return ("anoisesrc=color=pink:amplitude=0.3:sample_rate=48000" if on
                else "anullsrc=r=48000:cl=mono")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", source(far),
         "-f", "lavfi", "-i", source(near), "-t", str(seconds), "-map", "0:a", "-map", "1:a",
         "-c:a", "libopus", "-b:a", "40k", "-application", "audio", "-ac", "1",
         "-metadata:s:a:0", "title=" + titles[0], "-metadata:s:a:1", "title=" + titles[1],
         "-flush_packets", "1", "-f", "matroska", "-cluster_time_limit", "1000", path],
        check=True, capture_output=True)


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class TrackBytes(unittest.TestCase):
    """The bytes of each side, counted by ffprobe in files made the way the recorder makes
    them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def test_the_microphone_alone_leaves_the_far_side_where_silence_has_it(self):
        quiet = os.path.join(self.tmp, ring.segment_name("a", T0))
        alone = os.path.join(self.tmp, ring.segment_name("a", T0 + 300))
        sound(quiet, far=False, near=False)
        sound(alone, far=False, near=True)
        silent, talking = S.track_bytes(quiet), S.track_bytes(alone)
        # The whole file grows several times over with the microphone ...
        self.assertGreater(os.path.getsize(alone), 3 * os.path.getsize(quiet))
        # ... and the far side does not move.
        self.assertLess(abs(talking["far"] - silent["far"]), 0.1 * silent["far"] + 2000)
        self.assertGreater(talking["near"], 5 * silent["near"])

    def test_a_side_is_found_by_its_title_not_by_its_place(self):
        path = os.path.join(self.tmp, ring.segment_name("a", T0))
        sound(path, far=False, near=True, titles=("near", "far"))
        sizes = S.track_bytes(path)
        self.assertGreater(sizes["far"], 5 * sizes["near"])

    def test_a_file_that_cannot_be_read_is_unknown_not_silent(self):
        path = os.path.join(self.tmp, ring.segment_name("a", T0))
        with open(path, "wb") as out:
            out.write(b"not a Matroska file")
        self.assertIsNone(S.track_bytes(path))
        self.assertIsNone(S.track_bytes(path, ffprobe=os.path.join(self.tmp, "no-such-program")))


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class TrackSizes(unittest.TestCase):
    """Each closed segment is measured once, and the one being written every time."""

    @classmethod
    def setUpClass(cls):
        made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(made.cleanup)
        cls.quiet = os.path.join(made.name, "quiet.mkv")
        cls.playing = os.path.join(made.name, "playing.mkv")
        sound(cls.quiet, far=False, near=False)
        sound(cls.playing, far=True, near=False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.names = [ring.segment_name("a", T0 + 300 * index) for index in range(3)]
        for name, source in zip(self.names, (self.quiet, self.playing, self.quiet)):
            shutil.copyfile(source, os.path.join(self.root, name))
        # The two older files were closed long ago; the newest is the one being written.
        for name in self.names[:-1]:
            self.age(name)
        self.measured = []
        real = S.track_bytes

        def counting(path, ffprobe="ffprobe"):
            self.measured.append(os.path.basename(path))
            return real(path, ffprobe)

        self.enterContext(mock.patch.object(S, "track_bytes", side_effect=counting))

    def age(self, name):
        long_ago = time.time() - 3600
        os.utime(os.path.join(self.root, name), (long_ago, long_ago))

    def cache(self):
        with open(os.path.join(self.root, S.TRACKS_CACHE), encoding="utf-8") as source:
            return json.load(source)

    def test_every_segment_is_answered(self):
        sizes = S.track_sizes(self.root)
        self.assertEqual(sorted(sizes), self.names)
        self.assertEqual(set(sizes[self.names[0]]), {"far", "near"})
        self.assertGreater(sizes[self.names[1]]["far"], 5 * sizes[self.names[0]]["far"])

    def test_closed_segments_are_kept_and_the_open_one_is_not(self):
        first = S.track_sizes(self.root)
        self.assertEqual(sorted(self.cache()), self.names[:-1])
        self.measured.clear()
        self.assertEqual(S.track_sizes(self.root), first)
        self.assertEqual(self.measured, [self.names[-1]],
                         "a second call measures only the segment being written")

    def test_a_segment_whose_size_changed_is_measured_again(self):
        S.track_sizes(self.root)
        shutil.copyfile(self.playing, os.path.join(self.root, self.names[0]))
        self.age(self.names[0])
        self.measured.clear()
        sizes = S.track_sizes(self.root)
        self.assertIn(self.names[0], self.measured)
        self.assertGreater(sizes[self.names[0]]["far"], 5 * sizes[self.names[2]]["far"])

    def test_a_pruned_segment_leaves_the_cache(self):
        S.track_sizes(self.root)
        os.remove(os.path.join(self.root, self.names[0]))
        S.track_sizes(self.root)
        self.assertEqual(sorted(self.cache()), [self.names[1]])

    def test_a_budget_that_ran_out_leaves_the_rest_for_the_next_call(self):
        sizes = S.track_sizes(self.root, budget_seconds=0)
        # Nothing that is closed was measured; the segment being written always is.
        self.assertEqual(sorted(sizes), [self.names[-1]])
        self.assertEqual(sorted(S.track_sizes(self.root)), self.names)

    def test_a_cache_that_cannot_be_read_is_made_again(self):
        Path(self.root, S.TRACKS_CACHE).write_text("[not a cache", encoding="utf-8")
        self.assertEqual(sorted(S.track_sizes(self.root)), self.names)
        self.assertEqual(sorted(self.cache()), self.names[:-1])

    def test_the_command_line_prints_json(self):
        home = os.path.join(self.root, "home")
        done = subprocess.run(
            [sys.executable, "-B", "-m", "jobos.client.recorder.supervisor", "--tracks",
             "--root", self.root],
            capture_output=True, text=True, timeout=120, cwd=self.root,
            env=helper_environment(dict(os.environ, JOBOS_HOME=home)))
        self.assertEqual(done.returncode, 0, done.stderr)
        sizes = json.loads(done.stdout)
        self.assertEqual(sorted(sizes), self.names)
        self.assertEqual(set(sizes[self.names[0]]), {"far", "near"})


class Patterns(FakeCapture):
    """A capture whose picture and sound are ffmpeg's own test sources, played at the speed of
    the clock. The video has a feeder's manner: ffmpeg cuts its files. A key frame comes every
    half second, so that a file is begun in the second of its boundary. The far side is a
    tone, the near side silence."""

    lasting = ("video",)
    audio_maps = ("0:a", "1:a")

    def set_environment(self, env):
        pass

    def audio_inputs(self):
        return ["-re", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                "-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]

    def video_arguments(self):
        return "libx264", ["-re", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=10",
                           "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                           "-g", "5", "-pix_fmt", "yuv420p"]

    def feeder_command(self, writer_name):
        return None


TONE_FROM, TONE_RISES = 500.0, 200.0
"""The pitch of the tone of `TONE` at its beginning, in Hz, and by how much it rises in a
second. So the pitch that is heard says which moment of the tone it is."""

TONE = f"""
import array, math, sys, time
rate, start, done, phase = 48000, time.monotonic(), 0, 0.0
while True:
    due = int((time.monotonic() - start) * rate) - done
    if due <= 0:
        time.sleep(0.01)
        continue
    block = array.array("h", bytes(4 * due))
    for n in range(due):
        phase += 2 * math.pi * ({TONE_FROM} + {TONE_RISES} * (done + n) / rate) / rate
        block[2 * n] = int(12000 * math.sin(phase))
    sys.stdout.buffer.write(block.tobytes())
    sys.stdout.buffer.flush()
    done += due
"""
"""A feeder of the sound: a tone that rises on the far side and silence on the near side, as
16-bit stereo, with as many samples as time has passed."""


def tone_at(samples, begin, end, rate=48000, window=2400):
    """The moment of the tone of `TONE` at which the sound `samples` would have begun, by the
    pitch between two of its samples: the median over windows of a twentieth of a second. The
    pitch of a window is read from the upward crossings of zero, and is that of its middle."""
    found = []
    for at in range(begin, end - window, window):
        part = samples[at:at + window]
        ups = [n - 1 + part[n - 1] / (part[n - 1] - part[n]) for n in range(1, window)
               if part[n - 1] < 0 <= part[n]]
        if len(ups) > 3:
            pitch = (len(ups) - 1) * rate / (ups[-1] - ups[0])
            found.append((pitch - TONE_FROM) / TONE_RISES - (at + (ups[0] + ups[-1]) / 2) / rate)
    found.sort()
    return found[len(found) // 2]


class RisingTone(Patterns):
    """A capture whose sound comes from a feeder, with the arguments that the base class of the
    capture modules has for one. Both writers last."""

    lasting = ("video", "audio")
    audio_maps = shared.Capture.audio_maps
    audio_inputs = shared.Capture.audio_inputs
    program = None
    """The file with the feeder's program, which the test names (`RealWriters.lasting_sound`)."""

    def feeder_command(self, writer_name):
        return [sys.executable, "-B", self.program] if writer_name == "audio" else None


@unittest.skipUnless(TOOLS and os.name == "posix", "needs ffmpeg, ffprobe and POSIX signals")
class RealWriters(unittest.TestCase):
    """Both writers as real ffmpeg processes, for a few periods of two seconds."""

    def lasting_sound(self, feeder):
        """A ring whose sound comes from the Python program `feeder` and lasts."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, program = os.path.join(tmp.name, "ring"), os.path.join(tmp.name, "feeder.py")
        Path(program).write_text(feeder, encoding="utf-8")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": os.path.join(tmp.name, "home")}):
            cfg = S.defaults()
        cfg.update(root=root, status_path=os.path.join(root, "status.json"),
                   log_path=os.path.join(tmp.name, "recorder.log"),
                   state_dir=os.path.join(tmp.name, "state"), segment_seconds=2)
        self.enterContext(mock.patch.object(RisingTone, "program", program))
        with mock.patch.object(S, "capture_module",
                               return_value=types.SimpleNamespace(Capture=RisingTone)):
            made = S.Ring(cfg)
        self.addCleanup(made.logfh.close)
        self.addCleanup(made.lock.close)
        self.addCleanup(made.writers[1].stop)
        return made

    def test_the_first_file_of_a_sound_that_lasts_does_not_wait_for_a_study_of_it(self):
        """ffmpeg names that file when it opens it. One that studied its input first, as ffmpeg
        7.1 does with four seconds of samples, would have none after the one second that this
        feeder writes, however long it is waited for."""
        made = self.lasting_sound(
            "import sys, time\n"
            "sys.stdout.buffer.write(bytes(4 * 48000))\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(600)\n")
        audio = made.writers[1]
        audio.start()
        patience = time.monotonic() + 30
        while not made.listing().segments(ring.AUDIO):
            self.assertLess(time.monotonic(), patience, "waited 30 s for the first file")
            time.sleep(0.05)
        self.assertTrue(audio.alive())

    def test_a_sound_that_lasts_is_cut_on_the_clock_and_nothing_is_missing_at_a_join(self):
        made = self.lasting_sound(TONE)
        root, audio = made.cfg["root"], made.writers[1]
        period = made.cfg["segment_seconds"]
        states = []

        def tick():
            states[:] = [audio.tick(True, made.listing())]

        def sounds():
            return [segment for segment in ring.list_segments(root)
                    if segment.track == ring.AUDIO]

        def until(there, what):
            patience = time.monotonic() + 30
            while not there():
                self.assertLess(time.monotonic(), patience, f"waited 30 s for {what}")
                time.sleep(0.1)
                tick()

        def next_boundary(start):
            return (start // period + 1) * period

        def two_cuts_and_a_file_after_them():
            """Whether ffmpeg has cut the files at two boundaries that follow one another, has
            named the file that it began at each by that boundary, and has begun one more, so
            that the last of the three is whole."""
            starts = [segment.start for segment in sounds()]
            return any(second == next_boundary(first) and third == next_boundary(second)
                       for first, second, third in zip(starts, starts[1:], starts[2:-1]))

        # A zone far from UTC: an ffmpeg that named its files by this computer's clock would
        # be hours out.
        with mock.patch.dict(os.environ, {"TZ": FAR_ZONE}), patient():
            before = time.time()
            tick()
            feeder, encoder = audio.feeder, audio.proc
            until(sounds, "the first file of the sound")
            seen = time.time()
            until(two_cuts_and_a_file_after_them, "files named by two boundaries on end")
            self.assertEqual([state["state"] for state in states], ["running"])
            # No boundary gave the sound other programs.
            self.assertEqual((audio.feeder, audio.proc, audio.restarts), (feeder, encoder, 1))
            audio.stop()

        found = sounds()
        # The first file is named by the second in which ffmpeg opened it, in UTC, which is
        # no earlier than the start of the feeder and no later than the pass that found it.
        self.assertLessEqual(int(before), found[0].start, found[0].name)
        self.assertLessEqual(found[0].start, seen, found[0].name)
        # No later file is named by a second before its boundary. On a busy computer one can
        # be begun late and named by a later second.
        for earlier, later in zip(found, found[1:]):
            self.assertLessEqual(next_boundary(earlier.start), later.start, later.name)

        def far_side(segment):
            heard = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-i", os.path.join(root, segment.name),
                 "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                capture_output=True, check=True, timeout=60).stdout
            return array.array("h", heard)

        # The tone goes on from each file into the next: what the end of the one and the
        # beginning of the other have of it are the same moment, but for what the decoder
        # leaves out at the beginning of a file, some hundredths of a second at most.
        sides = [far_side(segment) for segment in found]
        joins = 0
        for (old, heard), (new, goes_on) in zip(zip(found, sides), zip(found[1:], sides[1:])):
            if min(len(heard), len(goes_on)) < 24000:
                continue        # the first file and the last can be too short to tell
            ends = len(heard) / 48000 + tone_at(heard, len(heard) - 14400, len(heard))
            begins = tone_at(goes_on, 2400, 16800)
            self.assertAlmostEqual(begins, ends, delta=0.03, msg=f"{old.name}, {new.name}")
            joins += 1
        self.assertGreaterEqual(joins, 1, [segment.name for segment in found])
        sizes = S.track_bytes(os.path.join(root, found[1].name))
        self.assertGreater(sizes["far"], sizes["near"])
        self.assertGreater(sizes["near"], 0)

    def test_segments_are_cut_on_the_clock_named_in_utc_and_closed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # A directory whose name `strftime` would rewrite if it were not escaped.
        root = os.path.join(tmp.name, "ring 50%done")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": os.path.join(tmp.name, "home")}):
            cfg = S.defaults()
        cfg.update(root=root, status_path=os.path.join(root, "status.json"),
                   log_path=os.path.join(tmp.name, "recorder.log"),
                   state_dir=os.path.join(tmp.name, "state"), segment_seconds=2)
        with mock.patch.object(S, "capture_module",
                               return_value=types.SimpleNamespace(Capture=Patterns)):
            made = S.Ring(cfg)
        self.addCleanup(made.logfh.close)
        self.addCleanup(made.lock.close)
        self.addCleanup(lambda: [writer.stop() for writer in made.writers])
        video, audio = made.writers
        period = cfg["segment_seconds"]
        states = []

        def tick():
            listing = made.listing()
            states[:] = [writer.tick(True, listing) for writer in made.writers]

        def files(track):
            return [segment for segment in ring.list_segments(root) if segment.track == track]

        def until(there, what):
            """Make passes until `there()` holds. The thirty seconds are for a writer that
            hangs: one that is slow on a busy computer gets there."""
            patience = time.monotonic() + 30
            while not there():
                self.assertLess(time.monotonic(), patience, f"waited 30 s for {what}")
                time.sleep(0.1)
                tick()

        def sound_files(count):
            """Whether the sound's writer has begun this many files and the newest of them
            has sound in it."""
            found = files(ring.AUDIO)
            return (len(found) == count
                    and not ring.holds_nothing(os.path.join(root, found[-1].name)))

        def next_boundary(start):
            return (start // period + 1) * period

        def two_cuts_on_end():
            """Whether ffmpeg has cut the picture's files at two boundaries that follow one
            another, and has named the file that it began at each by that boundary."""
            starts = [segment.start for segment in files(ring.VIDEO)]
            return any(second == next_boundary(first) and third == next_boundary(second)
                       for first, second, third in zip(starts, starts[1:], starts[2:]))

        # A zone far from UTC: a writer that named its files by this computer's clock would
        # be hours out.
        with mock.patch.dict(os.environ, {"TZ": FAR_ZONE}):
            before = time.time()
            tick()
            after = time.time()
            # ffmpeg cuts the picture's files on the clock of this computer, which nothing
            # here holds back. The supervisor cuts the sound's files on its own clock, and
            # that is the test's from here on: it stands still while a file gets its sound,
            # however long this computer takes to start an ffmpeg, and is then moved to the
            # boundary at which the file has to end.
            clock = Held(audio.segment_started_at)
            with mock.patch.object(S, "now", clock.now), patient():
                until(lambda: files(ring.VIDEO), "the first picture file")
                seen = time.time()
                boundaries = []
                for count in (1, 2):
                    writing = audio.proc
                    until(lambda: sound_files(count), f"sound in sound file {count}")
                    # No pass between two boundaries gives the sound another ffmpeg.
                    self.assertIs(audio.proc, writing)
                    boundaries.append(int(clock.moment // period + 1) * period)
                    clock.hold(boundaries[-1])
                    tick()
                until(lambda: sound_files(3), "sound in sound file 3")
                until(two_cuts_on_end, "picture files named by two boundaries on end")
                self.assertEqual([state["state"] for state in states], ["running", "running"])
                for writer in made.writers:
                    writer.stop()

        # A new file is not a restart, and no writer stood still or ended.
        self.assertEqual((video.restarts, audio.restarts), (1, 1))
        pictures, sounds = files(ring.VIDEO), files(ring.AUDIO)
        # The first file of each track is named by the second in which it was begun, in UTC:
        # the sound's within the pass that started its writer, the picture's before the
        # pass that found it.
        for first, found_by in ((sounds[0], after), (pictures[0], seen)):
            self.assertLessEqual(int(before), first.start, first.name)
            self.assertLessEqual(first.start, found_by, first.name)
        # Every later file of the sound is named by the boundary that ended the one before.
        # The picture's later files are named by ffmpeg, two of them by the boundaries waited
        # for above. On a busy computer another one can be begun late and named by a later
        # second, but none is named by one before its boundary.
        self.assertEqual([segment.start for segment in sounds[1:]], boundaries)
        for earlier, later in zip(pictures[1:], pictures[2:]):
            self.assertLessEqual(next_boundary(earlier.start), later.start, later.name)
        for segment in pictures + sounds:
            # Every file was ended so that it has its trailer: it knows how long it is.
            duration = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                 os.path.join(root, segment.name)], text=True).strip()
            self.assertRegex(duration, r"^\d+\.\d+$", segment.name)
            self.assertGreater(float(duration), 0, segment.name)
        sizes = S.track_bytes(os.path.join(root, sounds[0].name))
        self.assertGreater(sizes["far"], sizes["near"])
        self.assertGreater(sizes["near"], 0)


if __name__ == "__main__":
    unittest.main()
