"""Which stretches of a job's recording are meetings: the measurement of a sound segment, the
judgment of a period, runs, and the pass that keeps the records in line with them."""

import contextlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths, ring
from jobos.server import meetings, run
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD
QUIET = 45_000    # what the far side of a silent period holds in these tests
LOUD = 600_000
TOOLS = shutil.which("ffmpeg") and shutil.which("ffprobe")


def row(period, far=QUIET, near=QUIET, seconds=300.0, late=0):
    """A measurement as the records hold it, of a segment in the period-th period from T0."""
    start = T0 + period * P + late
    return {"name": ring.segment_name("a", start), "start": start, "sha256": "0" * 64,
            "far": far, "near": near, "seconds": seconds}


def quiet_hours(loud=(), periods=24, **more):
    """Two hours of measurements in which only the periods in `loud` have sound."""
    return [row(period, far=LOUD if period in loud else QUIET, **more)
            for period in range(periods)]


def heard(rows):
    """The periods with sound, counted from T0, on the day after, when every period is over."""
    return [period - T0 // P for period in meetings.sounding(rows, T0 + 86400)]


def sound_file(path, far, near, seconds=20, titles=("far", "near")):
    """A sound segment as a recorder writes it: two mono Opus streams in one Matroska file,
    each titled with its side. A side that is on carries pink noise, which Opus can squeeze
    as little as speech; a side that is off carries silence."""
    def source(on):
        return ("anoisesrc=color=pink:amplitude=0.3:sample_rate=48000" if on
                else "anullsrc=r=48000:cl=mono")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", source(far),
         "-f", "lavfi", "-i", source(near), "-t", str(seconds), "-map", "0:a", "-map", "1:a",
         "-c:a", "libopus", "-b:a", "40k", "-application", "audio", "-ac", "1",
         "-metadata:s:a:0", "title=" + titles[0], "-metadata:s:a:1", "title=" + titles[1],
         "-flush_packets", "1", "-f", "matroska", "-cluster_time_limit", "1000", str(path)],
        check=True, capture_output=True)


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class Measuring(unittest.TestCase):
    """The bytes of each side and the length, counted by ffprobe in files made the way a
    recorder makes them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_a_loud_and_a_silent_stream_are_counted_apart(self):
        path = self.tmp / "a.mkv"
        sound_file(path, far=True, near=False)
        found = meetings.measure(path)
        self.assertGreater(found["far"], 20 * found["near"])
        self.assertGreater(found["near"], 0)
        self.assertAlmostEqual(found["seconds"], 20, delta=0.5)

    def test_a_silent_side_holds_the_same_whoever_talks_on_the_other(self):
        quiet, alone = self.tmp / "quiet.mkv", self.tmp / "alone.mkv"
        sound_file(quiet, far=False, near=False)
        sound_file(alone, far=False, near=True)
        silent, talking = meetings.measure(quiet), meetings.measure(alone)
        # The whole file grows several times over with the microphone ...
        self.assertGreater(alone.stat().st_size, 3 * quiet.stat().st_size)
        # ... and the far side does not move.
        self.assertAlmostEqual(talking["far"], silent["far"], delta=0.1 * silent["far"])
        self.assertGreater(talking["near"], 20 * silent["near"])

    def test_a_side_is_found_by_its_title_not_by_its_place(self):
        path = self.tmp / "a.mkv"
        sound_file(path, far=False, near=True, titles=("near", "far"))
        found = meetings.measure(path)
        self.assertGreater(found["far"], 20 * found["near"])

    def test_the_length_is_what_the_packets_cover(self):
        path = self.tmp / "a.mkv"
        sound_file(path, far=True, near=True, seconds=7)
        self.assertAlmostEqual(meetings.measure(path)["seconds"], 7, delta=0.5)

    def test_a_file_that_cannot_be_measured_is_said_to_be_so(self):
        path = self.tmp / "a.mkv"
        path.write_bytes(b"not a Matroska file")
        self.assertIsNone(meetings.measure(path))
        self.assertIsNone(meetings.measure(self.tmp / "no-such-file.mkv"))
        picture = self.tmp / "v.mkv"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc=size=64x48:rate=5", "-t", "1", str(picture)], check=True)
        self.assertIsNone(meetings.measure(picture), "a file without sound")

    def test_a_file_whose_time_ran_out_is_measured_once_more(self):
        """The time runs out on Windows where the computer sleeps meanwhile, whatever file it is."""
        path, real, tried = self.tmp / "a.mkv", subprocess.run, []
        sound_file(path, far=True, near=True, seconds=2)

        def run(command, **more):
            tried.append(command)
            if len(tried) == 1:
                raise subprocess.TimeoutExpired(command, more["timeout"])
            return real(command, **more)
        with mock.patch.object(meetings.subprocess, "run", run):
            self.assertAlmostEqual(meetings.measure(path)["seconds"], 2, delta=0.5)

    def test_a_file_whose_time_ran_out_twice_is_not_said_to_be_damaged(self):
        with mock.patch.object(meetings.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("ffprobe", 60)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                meetings.measure(self.tmp / "a.mkv")
        self.assertEqual(run.call_count, 2)

    def test_a_file_that_is_a_script_for_ffmpeg_is_not_read_as_one(self):
        """A paired computer decides what bytes its segments hold. Left to find out what a
        file is, ffprobe takes this one for a list of files and measures the recording
        that it names."""
        real = self.tmp / ring.segment_name("a", T0)
        sound_file(real, far=True, near=False, seconds=4)
        script = self.tmp / ring.segment_name("a", T0 + P)
        script.write_text(f"ffconcat version 1.0\nfile '{real.name}'\n", encoding="utf-8")
        self.assertIsNone(meetings.measure(script))
        self.assertGreater(meetings.measure(real)["far"], 1000)

    def test_a_missing_ffprobe_is_not_a_fault_of_the_file(self):
        path = self.tmp / "a.mkv"
        sound_file(path, far=True, near=False, seconds=2)
        with self.assertRaises(meetings.MeetingsError) as caught:
            meetings.measure(path, ffprobe=str(self.tmp / "no-such-program"))
        self.assertEqual(caught.exception.code, "no_ffprobe")



class Judging(unittest.TestCase):
    """Whether a period has sound: its far side against what a silent one of its length
    holds."""

    def test_the_floor_is_the_commonest_size_of_a_whole_silent_period(self):
        rows = quiet_hours(loud=(4, 5, 6))
        self.assertEqual(meetings.floor(rows), QUIET)
        # The mean of the commonest sizes, which lie within one bucket of each other.
        rows = [row(0, far=45_000), row(1, far=45_400), row(2, far=600_000)]
        self.assertEqual(meetings.floor(rows), 45_200)
        # Silent periods differ by some hundred bytes and are one size all the same: three
        # of them are commoner than two periods that happen to hold the same sound.
        rows = [row(0, far=45_000), row(1, far=45_600), row(2, far=46_200),
                row(3, far=600_000), row(4, far=600_000)]
        self.assertEqual(meetings.floor(rows), 45_600)

    def test_of_two_sizes_equally_common_the_smaller_is_the_floor(self):
        rows = [row(0, far=80_000), row(1, far=80_100), row(2), row(3)]
        self.assertEqual(meetings.floor(rows), QUIET)

    def test_a_segment_that_was_cut_short_does_not_count_toward_the_floor(self):
        """A writer that restarts every minute leaves more short files than whole ones."""
        rows = quiet_hours(periods=4)
        rows += [row(10 + n, far=3_000, seconds=60.0) for n in range(6)]
        self.assertEqual(meetings.floor(rows), QUIET)
        # Nine tenths of a period is a whole one; a second less is not.
        whole = meetings.WHOLE_SHARE * P
        nearly = [row(n, far=80_000, seconds=whole - 1) for n in range(3)]
        self.assertEqual(meetings.floor(nearly + quiet_hours(periods=2)), QUIET)
        exactly = [row(n, far=72_000, seconds=whole) for n in range(3)]
        self.assertEqual(meetings.floor(exactly + quiet_hours(periods=2)), 80_000)

    def test_an_empty_stream_is_not_a_measurement_of_silence(self):
        rows = quiet_hours(periods=3) + [row(10 + n, far=0) for n in range(8)]
        rows += [row(20 + n, far=meetings.BUCKET - 1) for n in range(8)]
        self.assertEqual(meetings.floor(rows), QUIET)
        self.assertEqual(meetings.floor([row(n, far=0) for n in range(5)]), meetings.SILENCE)
        # A stream that fills one bucket is the smallest that counts.
        self.assertEqual(meetings.floor([row(n, far=meetings.BUCKET) for n in range(3)]),
                         meetings.BUCKET)

    def test_a_segment_that_could_not_be_measured_is_neither_sound_nor_silence(self):
        unknown = [row(10 + n, far=None, near=None, seconds=None) for n in range(9)]
        rows = quiet_hours(loud=(4,), periods=8) + unknown
        self.assertEqual(meetings.floor(rows), QUIET)
        self.assertEqual(heard(rows), [4])

    def test_a_period_has_sound_above_six_times_the_floor_and_not_at_it(self):
        self.assertEqual(meetings.FACTOR, 6.0)
        for far, expected in ((6 * QUIET - 1, []), (6 * QUIET, []), (6 * QUIET + 1, [9])):
            with self.subTest(far=far):
                rows = quiet_hours(periods=8) + [row(9, far=far)]
                self.assertEqual(heard(rows), expected)

    def test_the_microphone_never_makes_a_period_one_with_sound(self):
        rows = quiet_hours(periods=8) + [row(9, far=QUIET, near=100 * LOUD)]
        self.assertEqual(heard(rows), [])
        self.assertEqual(meetings.found(rows, T0 + 86400), ([], None))

    def test_a_short_segment_is_judged_by_what_silence_of_its_length_holds(self):
        """A recording that began within a period is as long as what is left of the period. One of
        less than three minutes is held against what silence of three minutes holds."""
        for seconds, held in ((200.0, 4 * QUIET), (180.0, 3.6 * QUIET), (100.0, 3.6 * QUIET),
                              (1.0, 3.6 * QUIET)):
            for far, expected in ((held, []), (held + 1, [9])):
                with self.subTest(seconds=seconds, far=far):
                    rows = quiet_hours(periods=8) + [row(9, far=far, seconds=seconds,
                                                         late=int(P - seconds))]
                    self.assertEqual(heard(rows), expected)

    def test_the_segments_of_one_period_are_judged_together(self):
        halves = [row(9, far=QUIET, seconds=100.0), row(9, far=3 * QUIET + 1, seconds=100.0,
                                                         late=150)]
        self.assertEqual(heard(quiet_hours(periods=8) + halves), [9])
        self.assertEqual(heard(quiet_hours(periods=8) + halves[:1]), [])
        halves[1]["far"] -= 1
        self.assertEqual(heard(quiet_hours(periods=8) + halves), [])

    def test_beside_empty_files_alone_sound_is_known_all_the_same(self):
        self.assertEqual(heard([row(n, far=0) for n in range(4)] + [row(5, far=LOUD,
                                                                       seconds=100.0)]), [5])


class Runs(unittest.TestCase):
    """Periods with sound that follow each other, and the meeting each run becomes."""

    def found(self, loud, now=T0 + 86400, **more):
        return meetings.found(quiet_hours(loud=loud, **more), now)

    def spans(self, loud, **more):
        return [((m["start"] - T0) // P, (m["end"] - T0) // P)
                for m in self.found(loud, **more)[0]]

    def test_one_quiet_period_within_a_run_is_a_pause_and_two_end_it(self):
        self.assertEqual(meetings.runs([4, 5, 6]), [(4, 6)])
        self.assertEqual(meetings.runs([4, 6]), [(4, 6)])
        self.assertEqual(meetings.runs([4, 7]), [(4, 4), (7, 7)])
        self.assertEqual(meetings.runs([]), [])
        self.assertEqual(meetings.runs([4, 6, 8, 11, 12]), [(4, 8), (11, 12)])

    def test_a_meeting_is_its_run_widened_by_a_period_at_each_end(self):
        self.assertEqual(self.spans((4, 5, 6)), [(3, 8)])
        self.assertEqual(self.spans((4,)), [(3, 6)])

    def test_a_period_that_was_not_recorded_is_a_quiet_one(self):
        rows = [r for r in quiet_hours(loud=(4, 6, 9)) if r["start"] not in
                (T0 + 5 * P, T0 + 7 * P, T0 + 8 * P)]
        found, _ = meetings.found(rows, T0 + 86400)
        self.assertEqual([((m["start"] - T0) // P, (m["end"] - T0) // P) for m in found],
                         [(3, 8), (8, 11)])

    def test_two_runs_two_quiet_periods_apart_touch_and_do_not_overlap(self):
        self.assertEqual(self.spans((4, 7)), [(3, 6), (6, 9)])

    def test_a_very_long_run_stays_one_meeting(self):
        loud = tuple(range(2, 22))    # an hour and forty minutes
        [meeting] = self.found(loud, periods=72)[0]
        self.assertEqual((meeting["start"], meeting["end"]), (T0 + P, T0 + 23 * P))
        self.assertEqual(meetings.LONG, 90 * 60)
        for seconds, long in ((meetings.LONG, False), (meetings.LONG + P, True)):
            shown = meetings.shown({"id": "x", "client": "c", "start": T0, "end": T0 + 9 * P,
                                    "began": T0 + 60, "ended": T0 + 60 + seconds,
                                    "state": "waiting", "reason": None, "sound": "s"})
            self.assertEqual(shown["long"], long)

    def test_a_run_that_is_still_going_is_marked_as_open_until_it_has_ended(self):
        """No sound arrives after it, so the clock says when the two periods that end it are
        over."""
        over = T0 + 9 * P + meetings.DELIVERY
        for now, going in ((T0 + 7 * P, True), (over - 1, True), (over, False)):
            [meeting], hold = self.found((4, 5, 6), periods=7, now=now)
            self.assertEqual((meeting["start"], meeting["end"]), (T0 + 3 * P, T0 + 8 * P))
            self.assertEqual((meeting["open"], hold), (going, T0 + 3 * P if going else None))
        # What is found before a run that is still going is over already.
        found, hold = self.found((4, 12, 13), periods=14, now=T0 + 14 * P + 60)
        self.assertEqual([(m["start"], m["open"]) for m in found],
                         [(T0 + 3 * P, False), (T0 + 11 * P, True)])
        self.assertEqual(hold, T0 + 11 * P)

    def test_the_digest_of_a_meetings_sound_follows_its_segments(self):
        [before] = self.found((4, 5))[0]
        [same] = self.found((4, 5))[0]
        self.assertEqual(before, same)
        self.assertRegex(before["sound"], "^[0-9a-f]{64}$")
        rows = quiet_hours(loud=(4, 5))
        rows[4]["sha256"] = "1" * 64
        [other] = meetings.found(rows, T0 + 86400)[0]
        self.assertNotEqual(other["sound"], before["sound"])
        rows = quiet_hours(loud=(4, 5))
        rows[20]["sha256"] = "1" * 64      # outside the meeting
        self.assertEqual(meetings.found(rows, T0 + 86400)[0], [before])


class PassCase(unittest.TestCase):
    """Records and an archive in a temporary place, and a pass whose measurements are what
    the test says they are."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = T0 + 86400
        self.store = Store(self.root / "server.db", clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root)
        self.store.add_job("acme", "Acme Ltd")
        self.one = self.pair("laptop")
        self.sizes, self.calls, self.probe = {}, [], None
        patch = mock.patch.object(meetings, "measure", self.measure)
        patch.start()
        self.addCleanup(patch.stop)
        self.watch = meetings.Pass(self.store, self.archive, clock=lambda: self.now)

    def pair(self, name, job="acme", system="linux"):
        return self.store.pair(self.store.invite(job), name, system)[0]

    def measure(self, path, ffprobe="ffprobe"):
        """The stand-in for the measurement: what the test noted for this file."""
        if self.probe is not None:
            raise self.probe
        self.calls.append(path.name)
        size = self.sizes[path.parent.parent.name, path.name]
        if isinstance(size, Exception):
            raise size
        return size

    def segment(self, client, period, far=QUIET, near=QUIET, seconds=300.0, sha="0" * 64,
                late=0):
        start = T0 + period * P + late
        name = ring.segment_name("a", start)
        self.store.record_segment(client.id, client.job, name, "a", start, 1000, sha)
        self.sizes[client.id, name] = (None if far is None else
                                       {"far": far, "near": near, "seconds": seconds})
        return name

    def hours(self, client, loud=(), periods=24, without=()):
        for period in range(periods):
            if period not in without:
                self.segment(client, period, far=LOUD if period in loud else QUIET)

    def spans(self, job="acme"):
        return [((m["start"] - T0) // P, (m["end"] - T0) // P)
                for m in self.store.meetings(job)]


class Passing(PassCase):
    def test_a_stretch_with_sound_on_the_far_side_becomes_a_meeting(self):
        self.hours(self.one, loud=(4, 5, 6))
        done = self.watch.once()
        self.assertEqual(done["measured"], 24)
        [meeting] = self.store.meetings("acme")
        self.assertEqual((meeting["start"], meeting["end"]), (T0 + 3 * P, T0 + 8 * P))
        self.assertEqual((meeting["client"], meeting["state"]), (self.one.id, "waiting"))
        self.assertEqual(meeting["id"], "20260314T1030-" + self.one.id[2:6])
        self.assertEqual(done["added"], [meeting["id"]])

    def test_a_person_talking_with_nothing_playing_makes_no_meeting(self):
        self.hours(self.one)
        for period in (4, 5, 6):
            self.segment(self.one, period, far=QUIET, near=50 * LOUD)
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), [])

    def test_the_pass_repeated_changes_nothing_and_measures_nothing_again(self):
        self.hours(self.one, loud=(4, 5, 6))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.store.mark_meeting("acme", meeting["id"], "ready")
        [ready] = self.store.meetings("acme")
        for _ in range(3):
            self.now += 60
            done = self.watch.once()
            self.assertEqual(done, {"measured": 0, "added": [], "changed": [], "removed": []})
        self.assertEqual(self.store.meetings("acme"), [ready])
        self.assertEqual(len(self.calls), 24, "each segment was measured once")

    def test_a_late_segment_extends_a_meeting_and_its_transcript_is_due_again(self):
        """A computer that was offline delivers what it recorded when it is back."""
        self.hours(self.one, loud=(4, 5), without=(6, 7))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(3, 7)])
        self.store.mark_meeting("acme", meeting["id"], "ready")
        self.now += 30 * 86400
        self.segment(self.one, 6, far=LOUD)
        done = self.watch.once()
        self.assertEqual(done["changed"], [meeting["id"]])
        [extended] = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(3, 8)])
        self.assertEqual((extended["id"], extended["state"]), (meeting["id"], "waiting"))
        self.assertEqual(extended["changed_at"], self.now)

    def test_a_late_segment_joins_two_meetings_into_one(self):
        self.hours(self.one, loud=(2, 3, 6, 7), without=(4,))
        self.watch.once()
        first, second = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(1, 5), (5, 9)])
        self.now += 3600
        self.segment(self.one, 4, far=LOUD)
        done = self.watch.once()
        self.assertEqual(self.spans(), [(1, 9)])
        self.assertEqual((done["changed"], done["removed"]), ([first["id"]], [second["id"]]))

    def test_a_late_segment_before_a_meeting_gives_it_an_earlier_start(self):
        self.hours(self.one, loud=(5, 6), without=(4,))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.now += 3600
        self.segment(self.one, 4, far=LOUD)
        done = self.watch.once()
        [earlier] = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(3, 8)])
        self.assertEqual(earlier["id"], meeting["id"], "it is the same meeting")
        self.assertEqual((done["added"], done["changed"], done["removed"]),
                         ([], [meeting["id"]], []))

    def test_a_late_segment_after_a_pause_extends_the_meeting_before_it(self):
        """The file of a period is named a few seconds after the period began."""
        self.hours(self.one, loud=(4, 5), without=(7,))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(3, 7)])
        self.now += 30 * 86400
        self.segment(self.one, 7, far=LOUD, late=3)
        done = self.watch.once()
        self.assertEqual(self.spans(), [(3, 9)])
        self.assertEqual((done["added"], done["changed"]), ([], [meeting["id"]]))

    def test_a_late_segment_within_a_meeting_makes_its_transcript_due_again(self):
        self.hours(self.one, loud=(4, 6), without=(5,))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.store.mark_meeting("acme", meeting["id"], "failed", "it failed")
        self.now += 3600
        self.segment(self.one, 5)
        self.watch.once()
        [again] = self.store.meetings("acme")
        self.assertEqual((again["start"], again["end"]), (meeting["start"], meeting["end"]))
        self.assertNotEqual(again["sound"], meeting["sound"])
        self.assertEqual((again["state"], again["reason"]), ("waiting", None))

    def test_a_segment_that_arrives_elsewhere_leaves_a_meeting_as_it_is(self):
        self.hours(self.one, loud=(4, 5, 6), periods=20)
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.store.mark_meeting("acme", meeting["id"], "ready")
        [ready] = self.store.meetings("acme")
        self.now += 3600
        self.segment(self.one, 22)
        self.segment(self.one, 23)
        self.assertEqual(self.watch.once()["measured"], 2)
        self.assertEqual(self.store.meetings("acme"), [ready])

    def test_two_computers_of_one_job_have_their_own_meetings_at_the_same_minute(self):
        two = self.pair("tower", system="windows")
        self.hours(self.one, loud=(4, 5))
        self.hours(two, loud=(4, 5, 6))
        self.watch.once()
        first, second = sorted(self.store.meetings("acme"), key=lambda m: m["end"])
        self.assertEqual((first["client"], second["client"]), (self.one.id, two.id))
        self.assertEqual(first["start"], second["start"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(sorted(self.spans()), [(3, 7), (3, 8)])

    def test_a_computer_of_another_job_makes_no_meeting_of_this_one(self):
        self.store.add_job("globex")
        other = self.pair("other", job="globex")
        self.hours(other, loud=(4, 5))
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), [])
        self.assertEqual(self.spans("globex"), [(3, 7)])

    def test_identifiers_take_more_of_the_client_where_two_would_be_the_same(self):
        with mock.patch("jobos.server.store.secrets.token_hex",
                        side_effect=["abcd11111111", "abcd22222222"]):
            twins = [self.pair("left"), self.pair("right")]
        for twin in twins:
            self.hours(twin, loud=(4, 5))
        self.watch.once()
        self.assertEqual(sorted(m["id"] for m in self.store.meetings("acme")),
                         ["20260314T1030-abcd", "20260314T1030-abcd22"])
        self.assertEqual(self.store.meeting("acme", "20260314T1030-abcd")["client"],
                         twins[0].id)

    def test_a_run_that_is_still_going_becomes_a_meeting_when_it_has_ended(self):
        """Until then the records hold it with its mark, and whoever does not ask for meetings that
        may still be going on is not given it."""
        self.hours(self.one, loud=(21, 22, 23))
        # A minute after the last period was delivered, and as long as the clock leaves it open.
        for self.now in (T0 + 24 * P + 60, T0 + 26 * P + meetings.DELIVERY - 1):
            self.watch.once()
            self.assertEqual(self.store.meetings("acme"), [])
            self.assertEqual([m["open"] for m in self.store.meetings("acme", open=True)], [1])
        self.now += 1
        self.watch.once()
        self.assertEqual(self.spans(), [(20, 25)])

    def test_a_run_left_open_is_found_however_long_the_computer_stays_away(self):
        self.hours(self.one, loud=(21, 22, 23))
        self.now = T0 + 24 * P + 60
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), [])
        self.now += 30 * 86400
        self.assertEqual(self.watch.once()["measured"], 0)
        self.assertEqual(self.spans(), [(20, 25)])

    def test_a_meeting_older_than_what_the_pass_looks_at_again_is_left_alone(self):
        self.hours(self.one, loud=(4, 5, 6))
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        # Weeks later the computer plays sound around the clock: against that, the old
        # meeting would not stand out. Nothing new arrived for its time, so it stays.
        self.now += 40 * 86400
        late = (self.now - T0) // P - 30
        for period in range(late, late + meetings.COMMON):
            self.segment(self.one, period, far=LOUD)
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), [meeting])

    def test_what_is_older_than_the_pass_looks_at_is_not_judged_again(self):
        """Ten days on, the far side of this computer is quieter when silent than it was.
        Against the new floor two old periods would have sound. No segment arrived for
        their time, so they are not made a meeting after the fact."""
        self.hours(self.one)
        for period in (4, 5):
            self.segment(self.one, period, far=200_000)
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), [])
        self.now += 10 * 86400
        late = (self.now - T0) // P - 40
        for period in range(late, late + 30):
            self.segment(self.one, period, far=30_000)
        self.assertEqual(self.watch.once()["measured"], 30)
        self.assertEqual(self.store.meetings("acme"), [])

    def test_a_first_recording_that_begins_with_a_meeting_is_found_before_quiet_follows(self):
        """The computer has delivered no silence yet that the meeting could be held against. It is
        the same meeting once there is some."""
        for period in range(12):
            self.segment(self.one, period, far=400_000 + 20_000 * period)
        self.now = T0 + 14 * P + meetings.DELIVERY
        self.watch.once()
        found = self.store.meetings("acme")
        self.assertEqual(self.spans(), [(-1, 13)])
        for period in range(20, 32):
            self.segment(self.one, period)
        self.now = T0 + 33 * P
        self.watch.once()
        self.assertEqual(self.store.meetings("acme"), found)

    def test_a_segment_that_cannot_be_measured_is_noted_and_not_tried_again(self):
        self.hours(self.one, loud=(4, 6))
        self.segment(self.one, 5, far=None)
        self.watch.once()
        self.now += 60
        self.watch.once()
        self.assertEqual(self.calls.count(ring.segment_name("a", T0 + 5 * P)), 1)
        [noted] = [r for r in self.store.sound(self.one.id, 0) if r["start"] == T0 + 5 * P]
        self.assertEqual((noted["far"], noted["near"], noted["seconds"]), (None, None, None))
        self.assertEqual(self.spans(), [(3, 8)], "a period that is not known is a pause")
        self.assertEqual(self.store.unmeasured(10), [])

    def test_a_segment_whose_time_ran_out_is_not_noted_and_tried_again_after_an_hour(self):
        self.hours(self.one, periods=3)
        newest = ring.segment_name("a", T0 + 2 * P)
        size = self.sizes[self.one.id, newest]
        self.sizes[self.one.id, newest] = subprocess.TimeoutExpired("ffprobe", 60)
        with self.assertLogs("jobos.server", "WARNING"):
            self.assertEqual(self.watch.once()["measured"], 2, "the others do not wait for it")
        self.now += 3590
        self.watch.once()
        self.assertEqual(self.calls.count(newest), 1, "it does not hold up every pass")
        self.assertEqual([row["name"] for row in self.store.unmeasured(9)], [newest])
        self.sizes[self.one.id, newest] = size
        self.now += 10
        self.assertEqual(self.watch.once()["measured"], 1)
        self.assertEqual(self.store.unmeasured(9), [])

    def test_a_segment_delivered_again_with_other_bytes_is_measured_again(self):
        self.hours(self.one, loud=(4, 5))
        self.watch.once()
        self.assertEqual(self.spans(), [(3, 7)])
        self.now += 30 * 86400
        name = self.segment(self.one, 6, far=LOUD, sha="1" * 64)
        self.watch.once()
        self.assertEqual(self.calls.count(name), 2)
        self.assertEqual(self.spans(), [(3, 8)])

    def test_without_ffprobe_nothing_is_noted_and_it_is_said_once(self):
        self.hours(self.one, loud=(4, 5))
        self.probe = meetings.MeetingsError("no_ffprobe", "ffprobe was not found")
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.watch.once()["measured"], 0)
            self.assertEqual(self.watch.once()["measured"], 0)
        self.assertEqual(len(logged.records), 1)
        self.assertIn("ffprobe", logged.output[0])
        self.assertEqual(len(self.store.unmeasured(100)), 24)
        self.assertEqual(self.store.sound(self.one.id, 0), [])
        self.probe = None
        self.assertEqual(self.watch.once()["measured"], 24)
        self.assertEqual(self.spans(), [(3, 7)])

    def test_sound_is_measured_with_the_ffprobe_that_was_found(self):
        """On Windows that need not be one the system finds by its name, and it is the one
        beside the ffmpeg that the settings name."""
        found = {"ffmpeg": "/found/ffmpeg", "ffprobe": "/found/ffprobe"}
        with mock.patch.object(meetings.programs, "find", found.get):
            self.assertEqual(meetings.Pass(self.store, self.archive).ffprobe, "/found/ffprobe")
        beside = self.root / "ffprobe"
        beside.touch()
        watch = meetings.Pass(self.store, self.archive, {"ffmpeg": str(self.root / "ffmpeg")})
        self.assertEqual(watch.ffprobe, str(beside))

    def test_a_backlog_is_measured_newest_first_over_several_passes(self):
        self.hours(self.one, periods=3)
        with mock.patch.object(meetings, "MEASURE_SECONDS", 0):
            self.assertEqual(self.watch.once()["measured"], 1)
            self.assertEqual(self.calls, [ring.segment_name("a", T0 + 2 * P)])
            self.assertEqual(self.watch.once()["measured"], 1)
            self.assertEqual(self.watch.once()["measured"], 1)
            self.assertEqual(self.watch.once()["measured"], 0)
        self.assertEqual(self.calls, [ring.segment_name("a", T0 + n * P) for n in (2, 1, 0)])

    def test_a_pass_that_is_told_to_stop_measures_no_further(self):
        self.hours(self.one, periods=3)
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.watch.once(stop)["measured"], 0)

    def test_video_segments_are_not_measured(self):
        name = ring.segment_name("v", T0)
        self.store.record_segment(self.one.id, "acme", name, "v", T0, 1000, "0" * 64)
        self.assertEqual(self.watch.once()["measured"], 0)
        self.assertEqual(self.calls, [])


@unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")
class RealSound(unittest.TestCase):
    """The whole way with files as a recorder writes them: only the period in which the
    computer played sound becomes a meeting."""

    def test_the_far_side_makes_a_meeting_and_the_microphone_does_not(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        store = Store(root / "server.db")
        self.addCleanup(store.close)
        archive = Archive(root)
        store.add_job("acme")
        client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        made = {}
        for period, (far, near) in enumerate([(False, False), (False, False), (False, True),
                                              (False, False), (False, False), (True, True),
                                              (False, False), (False, False)]):
            name = ring.segment_name("a", T0 + period * P)
            path = archive.path("acme", client.id, name)
            if (far, near) in made:
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(made[far, near], path)
            else:
                sound_file(path, far, near, seconds=P)
                made[far, near] = path
            store.record_segment(client.id, "acme", name, "a", T0 + period * P,
                                 path.stat().st_size, "0" * 64)
        watch = meetings.Pass(store, archive, clock=lambda: T0 + 86400)
        self.assertEqual(watch.once()["measured"], 8)
        self.assertEqual([(m["start"], m["end"]) for m in store.meetings("acme")],
                         [(T0 + 4 * P, T0 + 7 * P)])
        silent = store.sound(client.id, 0)[0]
        self.assertAlmostEqual(silent["seconds"], P, delta=1)
        self.assertLess(silent["far"], 60_000)


class Home(unittest.TestCase):
    """A server's directories in a temporary place, with a job, a computer and meetings."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        # A recognizer is set, so that what is said of a waiting meeting does not depend
        # on what is installed where the tests run. It is never started here.
        self.settings = {"transcribe": {"engine": "command", "command": [sys.executable]}}
        files.write_json(self.dirs.config / "server.json", self.settings)

    def meeting(self, start, periods=3, client=None, sound="0" * 16):
        """A meeting put into the records as a pass would, or given other sound."""
        client = client or self.laptop
        done = self.store.set_meetings(client.job, client.id, start, [
            {"start": start, "end": start + periods * P, "sound": sound}])
        return (done["added"] + done["changed"])[0]

    def an_ffprobe(self):
        """A computer on which every program is found, whatever is installed where the
        tests run: unmeasured sound is then no reason to refuse the list of meetings."""
        return mock.patch.object(meetings.programs, "find", lambda name: f"/found/{name}")

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()


def local(seconds, form="%Y-%m-%d %H:%M"):
    return datetime.fromtimestamp(seconds).strftime(form)


class Commands(Home):
    def test_a_job_without_meetings_is_said_to_have_none(self):
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, out.strip(), err), (0, "No meetings are found for acme yet.", ""))

    def test_sound_that_no_server_has_looked_at_is_mentioned(self):
        name = ring.segment_name("a", T0)
        self.store.record_segment(self.laptop.id, "acme", name, "a", T0, 1000, "0" * 64)
        with self.an_ffprobe():
            code, out, _ = self.run_command("server", "meetings", "acme")
        self.assertEqual(code, 0)
        self.assertIn("No meetings are found for acme yet.", out)
        self.assertTrue(out.endswith(" about once a minute: jobos server run\n"), out)
        with self.an_ffprobe(), mock.patch.object(autostart, "has_entry", {"server": True}.get):
            _, out, _ = self.run_command("server", "meetings", "acme")
        self.assertTrue(out.endswith(" about once a minute: jobos server autostart on\n"), out)

    def test_the_meetings_are_listed_oldest_first_with_time_computer_and_length(self):
        tower, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        late = self.meeting(T0 + 40 * P, periods=20, client=tower)
        early = self.meeting(T0)
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        first, second = out.splitlines()
        self.assertTrue(first.startswith(early), first)
        self.assertIn(f"{local(T0)} to {local(T0 + 3 * P, '%H:%M')}", first)
        self.assertIn("15 min", first)
        self.assertIn("laptop", first)
        self.assertIn("waiting for its transcript", first)
        self.assertTrue(second.startswith(late), second)
        self.assertIn("100 min", second)
        self.assertIn("tower", second)
        self.assertIn("longer than 90 minutes", second)
        self.assertNotIn("longer than", first)

    def test_where_a_transcript_stands_is_said_for_each_meeting(self):
        ready, failed, running = (self.meeting(T0 + n * 10 * P) for n in range(3))
        self.store.mark_meeting("acme", ready, "ready")
        self.store.mark_meeting("acme", failed, "failed", "The recognizer ended with status 3.")
        self.store.mark_meeting("acme", running, "running")
        _, out, _ = self.run_command("server", "meetings", "acme")
        lines = out.splitlines()
        self.assertIn("transcript ready", lines[0])
        self.assertIn("no transcript: The recognizer ended with status 3.", lines[1])
        self.assertIn("jobos server transcribe acme " + failed, lines[1])
        self.assertIn("its transcript is being made", lines[2])

    def test_json_lists_the_meetings_as_the_owners_address_does(self):
        identifier = self.meeting(T0)
        code, out, _ = self.run_command("server", "meetings", "acme", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [{
            "id": identifier, "client": self.laptop.id, "start": T0, "end": T0 + 3 * P,
            "began": T0, "ended": T0 + 3 * P, "until": T0 + 3 * P, "minutes": 15,
            "long": False, "transcript": "waiting", "reason": None, "input": "0" * 16,
            "wording": None, "record": "none", "note": None}])

    def test_a_meeting_whose_record_the_person_removed_is_listed_so(self):
        meeting = self.meeting(T0, sound="3f" * 32)
        self.store.mark_meeting("acme", meeting, "ready")
        note, _ = self.store.notes.write("acme", {
            "kind": "meeting", "title": "What was said", "text": "Little.", "meeting": meeting,
            "input": "3f" * 32})
        self.store.notes.remove("acme", note["id"])
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("transcript ready  record removed\n"), out)

    def test_a_meeting_is_listed_with_the_record_that_the_notes_hold_of_it(self):
        """A record names the sound it was written from. Where the meeting is made of other
        sound by now, the list says that the record is of the meeting as it was."""
        then, now = "3f" * 32, "9a" * 32
        without = self.meeting(T0)
        current = self.meeting(T0 + 10 * P, sound=then)
        older = self.meeting(T0 + 20 * P, sound=then)
        for meeting in (current, older):
            self.store.mark_meeting("acme", meeting, "ready")
        notes = {meeting: self.store.notes.write("acme", {
            "kind": "meeting", "title": "What was said", "text": "Little.",
            "meeting": meeting, "input": then})[0]["id"] for meeting in (current, older)}
        self.assertEqual(self.meeting(T0 + 20 * P, sound=now), older)
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        first, second, third = out.splitlines()
        self.assertTrue(first.endswith("waiting for its transcript"), first)
        self.assertNotIn("record", first)
        self.assertTrue(second.startswith(current), second)
        self.assertTrue(second.endswith(f"transcript ready  record {notes[current]}"), second)
        self.assertTrue(third.startswith(older), third)
        self.assertTrue(third.endswith(f"waiting for its transcript  record {notes[older]}, "
                                       "written before the meeting's words changed"), third)
        # The record of a long meeting follows what is said of its length.
        long = self.meeting(T0 + 40 * P, periods=20, sound=then)
        self.store.mark_meeting("acme", long, "ready")
        self.store.notes.write("acme", {"kind": "meeting", "title": "A long one",
                                        "text": "Much.", "meeting": long, "input": then})
        _, out, _ = self.run_command("server", "meetings", "acme")
        self.assertRegex(out.splitlines()[3], r"it may be more than one meeting\)  record n_\w+$")

        _, out, _ = self.run_command("server", "meetings", "acme", "--json")
        self.assertEqual([(meeting["id"], meeting["record"], meeting["note"])
                          for meeting in json.loads(out)[:3]],
                         [(without, "none", None), (current, "current", notes[current]),
                          (older, "older", notes[older])])

    def test_a_missing_ffprobe_is_said_instead_of_no_meetings(self):
        name = ring.segment_name("a", T0)
        self.store.record_segment(self.laptop.id, "acme", name, "a", T0, 1000, "0" * 64)
        nothing = self.home / "no-programs"
        nothing.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(nothing)}):
            code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.strip(), "jobos: ffprobe was not found on the server; meetings "
                                      "are found with it")
        # A job whose sound is all measured is listed, whatever is installed.
        self.store.note_sound(self.laptop.id, "acme", name, T0, "0" * 64,
                              {"far": 1, "near": 1, "seconds": 300.0})
        with mock.patch.dict(os.environ, {"PATH": str(nothing)}):
            code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No meetings are found", out)

    def test_days_narrows_the_list_to_the_newest(self):
        now = int(time.time())
        old = self.meeting(now - 3 * 86400 - 3600)
        new = self.meeting(now - 2 * P)
        _, out, _ = self.run_command("server", "meetings", "acme", "--days", "1")
        self.assertEqual([line.split()[0] for line in out.splitlines()], [new])
        _, out, _ = self.run_command("server", "meetings", "acme", "--days", "3")
        self.assertEqual([line.split()[0] for line in out.splitlines()], [new])
        _, out, _ = self.run_command("server", "meetings", "acme", "--days", "4")
        self.assertEqual([line.split()[0] for line in out.splitlines()], [old, new])
        code, _, err = self.run_command("server", "meetings", "acme", "--days", "0")
        self.assertEqual(code, 1)
        self.assertIn("--days", err)

    def test_a_job_that_does_not_exist_is_one_line_and_a_failure(self):
        code, out, err = self.run_command("server", "meetings", "nowhere")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("nowhere", err)


class OwnerAddresses(Home):
    def setUp(self):
        super().setUp()
        service = Service(self.store, Archive(self.dirs.data), "owner")
        service.settings = self.settings
        self.server = make_server(service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def get(self, path, token="owner"):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_the_owner_gets_the_meetings_of_a_job_and_of_a_stretch_of_time(self):
        first, second = self.meeting(T0), self.meeting(T0 + 20 * P)
        status, answer = self.get("/v1/owner/jobs/acme/meetings")
        self.assertEqual(status, 200)
        self.assertEqual([m["id"] for m in answer["meetings"]], [first, second])
        self.assertEqual(answer["meetings"][0], {
            "id": first, "client": self.laptop.id, "start": T0, "end": T0 + 3 * P,
            "began": T0, "ended": T0 + 3 * P, "until": T0 + 3 * P, "minutes": 15,
            "long": False, "transcript": "waiting", "reason": None, "input": "0" * 16,
            "wording": None, "record": "none", "note": None, "statements": "none",
            "to_read": False})
        # As for the timeline: those that begin at or after `start` and before `end`.
        for query, expected in ((f"start={T0 + 1}", [second]), (f"end={T0 + 20 * P}", [first]),
                                (f"start={T0}&end={T0 + 20 * P + 1}", [first, second]),
                                (f"start={T0 + 21 * P}", [])):
            status, answer = self.get("/v1/owner/jobs/acme/meetings?" + query)
            self.assertEqual([m["id"] for m in answer["meetings"]], expected, query)

    def test_what_cannot_be_answered_is_refused_with_a_word_and_a_sentence(self):
        self.meeting(T0)
        for path, expected in (
                ("/v1/owner/jobs/nowhere/meetings", (404, "no_job")),
                ("/v1/owner/jobs/acme/meetings?start=soon", (400, "bad_query")),
                ("/v1/owner/jobs/acme/meetings?end=soon", (400, "bad_query"))):
            status, answer = self.get(path)
            self.assertEqual((status, answer["error"]), expected, path)
            self.assertTrue(answer["message"])
        status, _ = self.get("/v1/owner/jobs/acme/meetings", token="wrong")
        self.assertEqual(status, 401)

    def test_a_missing_ffprobe_is_said_to_the_owner_instead_of_no_meetings(self):
        name = ring.segment_name("a", T0)
        self.store.record_segment(self.laptop.id, "acme", name, "a", T0, 1000, "0" * 64)
        nothing = self.home / "no-programs"
        nothing.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(nothing)}):
            status, answer = self.get("/v1/owner/jobs/acme/meetings")
        self.assertEqual((status, answer["error"]), (503, "no_ffprobe"))
        self.assertIn("ffprobe was not found on the server", answer["message"])
        with self.an_ffprobe():
            status, answer = self.get("/v1/owner/jobs/acme/meetings")
        self.assertEqual((status, answer), (200, {"meetings": [], "reading": False}))

    def test_an_ffprobe_that_only_winget_links_is_not_a_missing_one(self):
        """Right after ffmpeg was installed on Windows, the `PATH` of a server started in
        that terminal does not have it."""
        name = ring.segment_name("a", T0)
        self.store.record_segment(self.laptop.id, "acme", name, "a", T0, 1000, "0" * 64)
        nothing = self.home / "no-programs"
        links = self.home / "Local" / "Microsoft" / "WinGet" / "Links"
        for made in (nothing, links):
            made.mkdir(parents=True)
        link = links / "ffprobe.exe"
        link.write_bytes(b"")
        link.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(nothing),
                                          "LOCALAPPDATA": str(self.home / "Local")}), \
                mock.patch.object(meetings.programs, "sys", mock.Mock(platform="win32")):
            status, answer = self.get("/v1/owner/jobs/acme/meetings")
        self.assertEqual((status, answer), (200, {"meetings": [], "reading": False}))

    def test_another_jobs_meeting_is_not_this_jobs(self):
        self.store.add_job("globex")
        other, _ = self.store.pair(self.store.invite("globex"), "other", "windows")
        theirs = self.meeting(T0, client=other)
        status, answer = self.get("/v1/owner/jobs/acme/meetings")
        self.assertEqual(answer["meetings"], [])
        status, answer = self.get("/v1/owner/jobs/globex/meetings")
        self.assertEqual([m["id"] for m in answer["meetings"]], [theirs])


class Serving(Home):
    def test_the_running_server_finds_meetings_and_its_pass_ends_with_it(self):
        sizes = {}
        for period in range(12):
            name = ring.segment_name("a", T0 + period * P)
            self.store.record_segment(self.laptop.id, "acme", name, "a", T0 + period * P,
                                      1000, "0" * 64)
            sizes[name] = {"far": LOUD if period in (4, 5) else QUIET, "near": QUIET,
                           "seconds": 300.0}
        before = set(threading.enumerate())
        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(meetings, "measure", lambda path, ffprobe: sizes[path.name]):
            thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
                "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
            thread.start()
            try:
                self.assertTrue(ready.wait(10))
                deadline = time.monotonic() + 20
                while not self.store.meetings("acme") and time.monotonic() < deadline:
                    time.sleep(0.05)
            finally:
                stop.set()
                thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual([(m["start"], m["end"]) for m in self.store.meetings("acme")],
                         [(T0 + 3 * P, T0 + 7 * P)])
        self.assertEqual([thread.name for thread in threading.enumerate()
                          if thread not in before and thread.name == "jobos-meetings"], [])

    def test_a_pass_that_fails_is_logged_and_the_next_one_runs(self):
        watch = meetings.Pass(self.store, Archive(self.dirs.data))
        stop = threading.Event()
        calls = []

        def once(_stop=None):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("a fault")
            stop.set()
            return {}

        with mock.patch.object(watch, "once", once), \
                self.assertLogs("jobos.server", "ERROR") as logged:
            watch.run(stop, every=0.01)
        self.assertEqual(len(calls), 2)
        self.assertIn("a fault", logged.output[0])


if __name__ == "__main__":
    unittest.main()
