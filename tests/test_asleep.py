"""What is recorded, and what is said of it, where the computer slept while a file was open."""

import json
import math
import os
import shutil
import signal
import struct
import subprocess
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths, ring
from jobos.client import deletions, uploader
from jobos.client.api import Api
from jobos.client.recorder import devices_linux, linux, listening
from jobos.client.uploader import Uploader
from jobos.server import timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests import test_recorder_first_film as films
from tests import test_recorder_linux as recorders

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")


def element(identifier, content, size=None):
    """An element of a Matroska file. Its size is written in eight bytes, as ffmpeg does it, and
    with "unknown" it is the one that stands for a size nobody knows yet."""
    written = b"\x01" + (b"\xff" * 7 if size == "unknown" else len(content).to_bytes(7, "big"))
    return bytes.fromhex(identifier) + written + content


def recording(seconds=None, unit=1_000_000, form=">d", size=None):
    """A file as ffmpeg leaves it: a head, in which a closed one says its length, and one cluster.
    Before its data the head names the places of its parts, by their identifiers."""
    said = b"" if seconds is None else element(
        "4489", struct.pack(form, seconds * 1_000_000_000 / unit))
    return (element("1a45dfa3", element("4282", b"matroska"))
            + element("18538067", b"", size="unknown")
            + element("114d9b74", element("4dbb", element("53ab", bytes.fromhex("1549a966"))))
            + element("1549a966", element("2ad7b1", unit.to_bytes(4, "big")) + said, size=size)
            + ring.CLUSTER + b"pictures")


class Ring(unittest.TestCase):
    """A ring of a paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dirs = paths.Dirs(*(self.tmp / name for name in ("config", "data", "state")))
        self.root = self.dirs.data / "ring"
        self.root.mkdir(parents=True)

    def file(self, track, start, lasts, written, **more):
        """A closed segment of so many seconds that was last written `written` seconds after its
        beginning."""
        path = self.root / ring.segment_name(track, start)
        path.write_bytes(recording(lasts, **more))
        os.utime(path, (start + written, start + written))
        return path


class WhereAFileEnds(Ring):
    def end(self, lasts, written, **more):
        path = self.file("v", T0, lasts, written, **more)
        found = uploader.recording_end(path, T0, path.stat().st_mtime)
        return found - T0

    def test_a_file_that_was_closed_after_the_wake_ends_where_the_computer_fell_asleep(self):
        """The lid was closed after 40 seconds and opened two minutes later. ffmpeg writes the end
        of the file then."""
        self.assertEqual(self.end(39.95, 160.3), 40)
        self.assertEqual(self.end(40.0, 160.3), 40, "whole seconds are not rounded up")
        self.assertEqual(self.end(0.0, 160.3), 0, "asleep with the first picture")

    def test_any_other_file_ends_with_its_last_write(self):
        """A writer closes a file some seconds after the last picture, where it waited for the next
        one. Nothing is moved by that."""
        self.assertEqual(self.end(300.02, 300.4), 300)
        self.assertEqual(self.end(290.5, 300.4), 300)
        self.assertEqual(self.end(290.3, 300.4), 291, "more than ten seconds")

    def test_a_file_that_does_not_say_its_length_ends_with_its_last_write(self):
        """Its writer was killed. What it wrote last is the end then, also with a sleep before the
        kill, of which nobody knows here."""
        self.assertEqual(self.end(None, 160.3), 160)

    def test_the_length_is_read_as_any_writer_can_have_written_it(self):
        self.assertEqual(self.end(40.0, 160.3, unit=100_000), 40)
        self.assertEqual(self.end(40.0, 160.3, form=">f"), 40)

    def test_a_length_that_cannot_be_one_is_not_taken(self):
        for lasts in (math.nan, math.inf, -5.0):
            with self.subTest(lasts):
                self.assertEqual(self.end(lasts, 160.3), 160)

    def test_a_file_that_cannot_be_followed_ends_with_its_last_write(self):
        whole = recording(40.0)
        path = self.root / ring.segment_name("v", T0)
        for what, content in (("no recording", b"\x00" * 200), ("nothing", b""),
                              ("cut off in the length", whole[:whole.index(b"\x44\x89") + 12]),
                              ("a length of three bytes",
                               whole.replace(element("4489", struct.pack(">d", 40_000.0)),
                                             element("4489", b"abc")))):
            with self.subTest(what):
                path.write_bytes(content)
                self.assertEqual(uploader.recording_end(path, T0, T0 + 160.3), T0 + 160)
        path.unlink()
        self.assertEqual(uploader.recording_end(path, T0, T0 + 160.3), T0 + 160)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_what_ffmpeg_writes_is_understood(self):
        """Both kinds of files, with the recorder's own options for one."""
        for track, source, codec in (
                ("v", "testsrc=s=64x48:r=10", ["libx264", "-preset", "ultrafast"]),
                ("a", "sine=r=48000", ["libopus"])):
            with self.subTest(track):
                path = self.root / ring.segment_name(track, T0)
                subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                                source, "-t", "7", f"-c:{track}", *codec, "-flush_packets", "1",
                                "-f", "matroska", "-cluster_time_limit", "1000", str(path)],
                               check=True)
                self.assertAlmostEqual(listening.length(path), 7, delta=0.1)
                self.assertIn(uploader.recording_end(path, T0, T0 + 200.0), (T0 + 7, T0 + 8))


class WhatADeletionTakes(Ring):
    def held(self, *stretch):
        return [one.path for one in deletions.held(self.dirs, *stretch, closed=True)]

    def test_the_time_after_the_wake_is_not_in_the_file_from_before_the_sleep(self):
        before = self.file("a", T0, 40.0, 160.3)
        after = self.file("a", T0 + 160, 140.0, 140.2)
        self.assertEqual(self.held(T0 + 40, T0 + 60), [before])
        self.assertEqual(self.held(T0 + 41, T0 + 160), [])
        self.assertEqual(self.held(T0 + 160, T0 + 170), [after])

    def test_a_file_that_was_last_written_before_the_stretch_is_not_opened(self):
        """A ring can hold thousands, and a deletion that waits for its server looks at them again
        in every pass."""
        for number in range(5):
            self.file("v", T0 + 300 * number, 299.0, 300.0)
        with mock.patch.object(listening, "length", return_value=None) as read:
            self.assertEqual(len(self.held(T0 + 1000, T0 + 1300)), 2)
        self.assertEqual(read.call_count, 2)


class WhatTheTimelineShows(Ring):
    """The ring on one side, a server with its records on the other."""

    def setUp(self):
        super().setUp()
        self.store = Store(self.tmp / "server" / "server.db")
        self.addCleanup(self.store.close)
        self.server = make_server(Service(self.store, Archive(self.tmp / "server"), "owner"))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.store.add_job("acme")
        _client, token = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.api = Api("http://%s:%s" % self.server.server_address[:2], token)
        self.addCleanup(self.api.close)

    def stretches(self):
        Uploader(self.api, self.root, self.tmp / "uploaded.json",
                 clock=lambda: T0 + 3600.0).run_once()
        return [(found["start"] - T0, found["end"] - T0)
                for found in timeline.stretches(self.store, "acme")]

    def test_a_sleep_within_a_period_is_a_gap(self):
        for track in "va":
            self.file(track, T0, 40.0, 160.3)
            self.file(track, T0 + 161, 138.9, 139.2)
        self.assertEqual(self.stretches(), [(0, 40), (161, 300)])

    def test_a_sleep_over_the_end_of_a_period_is_a_gap(self):
        """The last write lies past what a segment of that name can reach, so the server would take
        the recording for one to the end of its period."""
        for track in "va":
            self.file(track, T0, 250.0, 1450.3)
            self.file(track, T0 + 1451, 48.9, 49.2)
        self.assertEqual(self.stretches(), [(0, 250), (1451, 1500)])


class Asleep(recorders.Recording):
    """The capture module of Linux on a computer whose two clocks the test moves."""

    def setUp(self):
        super().setUp()
        self.ran, self.slept, self.root = 1000.0, 0.0, Path(self.cfg["root"])
        self.enterContext(mock.patch.object(linux, "awake", lambda: self.ran + self.slept))
        self.enterContext(mock.patch.object(devices_linux.Devices, "changed", return_value=False))
        self.enterContext(mock.patch.object(linux, "time", types.SimpleNamespace(**{
            **vars(time), "monotonic": lambda: self.ran, "time": self.now})))
        self.start_recorder()

    def now(self):
        return T0 + self.ran + self.slept

    def sleeps(self, seconds, ran=0.2):
        """The computer sleeps, and the recorder had its last look so long before the present one."""
        self.slept += seconds
        self.ran += ran

    def programs(self):
        return [writer.proc for writer in self.writers]

    def put(self, track, start, lasts=300.0):
        """A file of the ring that was begun then, with its last write so many seconds later."""
        path = self.root / ring.segment_name(track, start)
        path.write_bytes(ring.CLUSTER)
        os.utime(path, (start + lasts, start + lasts))
        return path


for _name in dir(recorders.Recording):      # which are run in their own class
    if _name.startswith("test_"):
        setattr(Asleep, _name, None)


class AfterTheWake(Asleep):
    def test_both_writers_begin_new_files_in_the_first_pass(self):
        self.tick()
        before = self.programs()
        self.sleeps(120)
        self.tick()
        self.assertTrue(self.recording())
        for old, new, writer in zip(before, self.programs(), self.writers):
            self.assertIsNot(new, old)
            self.assertEqual((old.signals, writer.reasons[-1]),
                             ([signal.SIGINT], "the computer slept"))
        self.tick()
        self.assertEqual([writer.restarts for writer in self.writers], [2, 2], "once for a sleep")

    def test_a_computer_that_was_only_busy_or_nodded_goes_on(self):
        self.tick()
        before = self.programs()
        self.sleeps(0, ran=100)
        self.tick()
        self.sleeps(5)
        self.tick()
        self.assertEqual(self.programs(), before)
        self.sleeps(5.1)
        self.tick()
        self.assertNotEqual(self.programs(), before)

    def test_the_next_pass_comes_at_once(self):
        self.tick()
        self.assertFalse(self.capture.changed())
        self.sleeps(120)
        self.assertTrue(self.capture.changed())
        self.assertTrue(self.capture.changed(), "until a pass has seen to it")
        self.tick()
        self.assertFalse(self.capture.changed())

    def test_what_was_cut_at_the_wake_from_the_rest_of_before_is_removed(self):
        """ffmpeg cuts the sound by the clock. Where the end of a period passed asleep, it puts the
        last packets of before the sleep into a file that has the second of the wake in its name."""
        self.tick()
        asleep_at = int(self.now())
        old, late = self.put("a", asleep_at - 100), self.put("a", asleep_at)
        self.sleeps(120, ran=0.5)
        rest, picture = (self.put(track, int(self.now()), 0.7) for track in "av")
        self.tick()
        self.assertEqual([path.exists() for path in (old, late, rest, picture)],
                         [True, True, False, False])

    def test_a_clock_that_was_set_back_before_the_sleep_costs_no_recordings(self):
        """The ring has files then whose names are later than the sleep, and later than now."""
        self.tick()
        kept = [self.put(track, int(self.now()) + later) for track in "va"
                for later in (10, 40, 900, 1200)]
        self.sleeps(120)
        cut = [self.put(track, int(self.now()), 0.7) for track in "va"]
        self.tick()
        self.assertEqual([path.exists() for path in cut + kept], [False] * 2 + [True] * 8)

    def test_it_is_removed_where_its_program_has_ended_by_itself(self):
        """The filters of the sound end it at the leap of the clock (`linux.ENDS_AT_A_LEAP`)."""
        self.tick()
        self.sleeps(120)
        rest = self.put("a", int(self.now()), 0.2)
        self.audio.proc.returncode = 0
        self.tick()
        self.assertFalse(rest.exists())

    def test_no_recording_of_a_writer_goes_that_did_not_run_when_the_computer_fell_asleep(self):
        """After a clock that was set back the ring can have recordings within the time asleep. None
        was cut at the wake where nothing was being recorded, also not one that is as short."""
        self.tick()
        self.video.stop()
        self.video.next_start_at = math.inf     # it waits, and the sound is recorded
        there = {track: [self.put(track, int(self.now()) + later, lasts)
                         for later, lasts in ((40, 300), (60, 1.5))] for track in "va"}
        self.sleeps(120)
        self.tick()
        self.assertEqual([path.exists() for path in there["v"] + there["a"]],
                         [True, True, True, False])
        self.capture.pause.touch()
        self.tick()
        there = [self.put(track, int(self.now()) + later, lasts) for track in "va"
                 for later, lasts in ((40, 300), (60, 1.5))]
        self.sleeps(120)
        self.tick()
        self.assertTrue(all(path.exists() for path in there))

    def test_a_recording_stays_where_nothing_was_cut_at_the_wake(self):
        """Its last write tells it from what is cut there. That of a recording which was under way
        while the clock was set back can be earlier than its name says it was begun."""
        for lasts in (300, 2.5, -100):
            with self.subTest(lasts=lasts):
                self.tick()
                there = [self.put(track, int(self.now()) + 40, lasts) for track in "va"]
                self.sleeps(120)
                self.tick()
                self.assertTrue(all(path.exists() for path in there))

    def test_the_sound_is_ended_beside_the_film(self):
        """A film can take seconds to be closed. The last write of the sound would wait for it."""
        self.tick()
        before = self.programs()
        self.sleeps(120)
        with mock.patch.object(recorders.Writer, "end", side_effect=recorders.Writer.end) as end:
            self.tick()
        self.assertEqual(list(end.call_args_list[0].args[::2]), before)

    def test_no_file_from_before_a_short_sleep_goes_however_late_it_is_noticed(self):
        self.tick()
        late = self.put("a", int(self.now()) + 3, 0.7)
        self.sleeps(6, ran=8)
        self.tick()
        self.assertTrue(late.exists())

    def test_nothing_is_begun_where_the_desktop_has_locked_for_the_sleep(self):
        self.tick()
        self.session("5", LockedHint="yes")
        self.sleeps(120)
        self.assertEqual(self.tick()["gate"], "locked")
        self.assertTrue(self.stopped())


class AfterTheWakeOnWayland(Asleep):
    def test_the_share_is_opened_again_and_both_writers_begin_with_its_answer(self):
        """A second reader of the old stream would wait for the screen to change."""
        holder = self.share()
        self.sleeps(120)
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertEqual(holder.signals, [signal.SIGHUP])
        self.assertTrue(self.stopped())
        self.assertEqual(self.video.next_start_at, 0, "it waits for the answer alone")
        self.assertFalse(self.capture.changed(), "the desktop has not answered")
        self.ran += 0.3
        holder.say(consent="granted")
        self.assertTrue(self.capture.changed())
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertTrue(self.recording())
        self.assertFalse(self.capture.changed())
        self.assertEqual(len(self.holders), 1, "the same holder, and no question")

    def test_a_share_that_is_not_open_is_left_as_it_is(self):
        self.wayland()
        self.capture.token.write_text("saved")
        self.tick()
        self.sleeps(120)
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertEqual(self.capture.holder.signals, [])


class BetweenTwoPasses(films.Asked):
    def test_the_wait_ends_as_soon_as_the_module_says_so(self):
        self.one_pass()
        self.assertEqual(self.one_wait(), 5.0, "a module that has no such word")
        said = iter([False, False, True])
        self.made.capture.changed = lambda: next(said)
        self.assertEqual(self.one_wait(), 0.5)


CLOCK = 1_800_000_000
"""A moment by the clock of a computer, in January 2027."""


@unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
class TheSoundAroundASleep(unittest.TestCase):
    """What a real ffmpeg makes of samples whose clock leaps, with the module's own arguments."""

    def heard(self, *leaps, begins=(CLOCK, CLOCK), devices=("out", "in")):
        """The stretches of the file in which each side has packets, where its clock leaps by so
        many seconds after three seconds of it, and nine seconds of it follow. `begins` is what the
        clock of each side shows at first, and `devices` are the default output and input.
        `self.loudest` is the highest sample of each side then, and `self.lasts` how many seconds
        of sound it has, whatever their times are."""
        with tempfile.TemporaryDirectory() as tmp:
            capture, _ = recorders.recorder_of(recorders.settings(Path(tmp)))
            with mock.patch.object(linux, "defaults", return_value=[(one, "1") for one in devices]):
                inputs = capture.audio_inputs()
            for name, leap, first in zip(("@DEFAULT_MONITOR@", "@DEFAULT_SOURCE@"), leaps, begins):
                if name not in inputs:
                    continue
                at = inputs.index(name)
                inputs[at - 7:at + 1] = [
                    "-f", "lavfi", "-i",
                    f"sine=r=48000:d=12,asetpts='PTS+({first}+gte(T,3)*{leap})/TB'"]
            path = Path(tmp, "sound.mkv")
            far, near = capture.audio_maps
            subprocess.run([FFMPEG, "-v", "error", "-nostdin", *inputs, "-map", far, "-map", near,
                            "-c:a", "libopus", str(path)], check=True, timeout=60)
            packets = json.loads(subprocess.check_output([
                FFPROBE, "-v", "error", "-show_entries", "packet=stream_index,pts_time", "-of",
                "json", str(path)]))["packets"]
            self.loudest = [max(memoryview(subprocess.check_output([
                FFMPEG, "-v", "error", "-nostdin", "-i", str(path), "-map", f"0:{side}", "-f",
                "s16le", "-"])).cast("h")) for side in (0, 1)]
        self.lasts = [round(sum(packet["stream_index"] == side for packet in packets) * 0.02)
                      for side in (0, 1)]
        sides = [], []
        for side, at in sorted((packet["stream_index"], float(packet["pts_time"]))
                               for packet in packets):
            if sides[side] and at - sides[side][-1][1] < 0.1:
                sides[side][-1][1] = at
            else:
                sides[side].append([at, at])
        return tuple([[round(at) for at in stretch] for stretch in side] for side in sides)

    def test_nothing_that_comes_after_a_sleep_is_put_into_the_file_from_before_it(self):
        self.assertEqual(self.heard(120, 120), ([[0, 3]], [[0, 3]]))

    def test_nothing_that_comes_after_the_clock_was_set_back_is_put_into_the_file(self):
        """By twenty seconds, or by an hour as on a computer that also runs Windows, which keeps the
        local time in its clock: Linux begins hours ahead there until it has asked the network."""
        for back in (-3600, -20):
            with self.subTest(back=back):
                self.assertEqual(self.heard(back, back), ([[0, 3]], [[0, 3]]))
                self.assertEqual(self.lasts, [3, 3], "the rest stands at the end of the file")

    def test_an_ordinary_correction_of_the_clock_ends_nothing(self):
        for by in (-0.4, 0.4):
            with self.subTest(by=by):
                far, near = self.heard(by, by)
                self.assertEqual((far[0][0], far[-1][1]), (0, 12))
                self.assertEqual((near[0][0], near[-1][1]), (0, 12))
                self.assertEqual(self.lasts, [12, 12])

    def test_a_side_goes_on_where_the_other_has_ended(self):
        self.assertEqual(self.heard(120, 0), ([[0, 3]], [[0, 12]]))

    def test_the_sound_goes_on_where_the_computer_did_not_sleep(self):
        self.assertEqual(self.heard(4, 4), ([[0, 3], [7, 16]], [[0, 3], [7, 16]]))
        self.assertEqual(self.heard(0, 0), ([[0, 12]], [[0, 12]]))

    def test_a_side_that_begins_later_stands_later_in_the_file(self):
        """A microphone can take two seconds to give its first sound. Set to zero there, it would
        seem to be that far behind the other side for as long as this ffmpeg runs."""
        self.assertEqual(self.heard(0, 0, begins=(CLOCK, CLOCK + 2)), ([[0, 12]], [[2, 14]]))
        self.assertEqual(self.heard(120, 120, begins=(CLOCK + 1, CLOCK)), ([[1, 4]], [[0, 3]]))

    def test_a_side_without_a_device_is_silent_for_as_long_as_the_other_one_lasts(self):
        for silent, devices in ((1, ("out", "out.monitor")), (1, ("out", "")), (0, ("", "in"))):
            with self.subTest(devices):
                self.assertEqual(self.heard(0, 0, devices=devices), ([[0, 12]], [[0, 12]]))
                self.assertEqual(self.loudest[silent], 0)
                self.assertGreater(self.loudest[1 - silent], 1000)


if __name__ == "__main__":
    unittest.main()
