"""The feeders' loops and the gate, as far as any system can run them.

The loops run for real: the sound against a clock that the test moves, the screen against small
programs that stand in for one that grabs the screen.
"""

import array
import calendar
import contextlib
import io
import itertools
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client.recorder import helper_environment, shared, supervisor

FFMPEG = shutil.which("ffmpeg")

SIZE = 64 * 48 * 3 // 2
"""The bytes of one picture in these tests: 64 by 48 pixels as NV12."""


def rows(said):
    """What a feeder has added to the recorder's log, a row each without the time at its beginning.
    None stands for a row that has no time."""
    found = [re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (.*)", row)
             for row in said.getvalue().splitlines()]
    return [row and row[1] for row in found]


class Clock:
    """Time that passes only while the code under test sleeps. `step` runs after each sleep."""

    def __init__(self, step=lambda clock: None):
        self.now, self.step = 0.0, step

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.step(self)


class TwoClocks(Clock):
    """And of which the computer can sleep through some. `running` stands still then."""

    asleep = 0.0

    def running(self):
        return self.now - self.asleep

    def passes(self, held_up, slept):
        """Nobody has a turn for so long, and then the computer sleeps."""
        self.now += held_up + slept
        self.asleep += slept


class Looks:
    """A clock on which one second passes between two looks at it, however long the code
    under test really waits. `moments` are the looks so far."""

    def __init__(self):
        self.moments = []

    def __call__(self):
        self.moments.append(float(len(self.moments)))
        return self.moments[-1]


class Device(shared.Samples):
    """A side of the sound whose device delivers `value`, `rate` times a second."""

    def __init__(self, value, rate=shared.RATE):
        super().__init__()
        self.value, self.rate, self.followed = value, rate, 0

    def deliver(self, seconds):
        self.samples.extend([self.value] * int(seconds * self.rate))

    def follow(self):
        self.followed += 1

    def read(self):
        pass


class Telling(shared.Samples):
    """A side of the sound whose samples say in which hundredth of a second they were recorded,
    counted from one. Until somebody reads them its device keeps those of a second, the first or the
    last. With `room` it keeps those of so many seconds, and says when it heard them."""

    def __init__(self, clock, keeps, room=None):
        super().__init__()
        self.clock, self.keeps, self.recorded = clock, keeps, 0
        self.room, self.dated = (room or 1) * shared.RATE, room is not None

    def follow(self):
        pass

    def read(self):
        missed = range(self.recorded, int(self.clock.now * shared.RATE))
        self.recorded = missed.stop
        kept = missed[:self.room] if self.keeps == "first" else missed[-self.room:]
        if self.dated and kept:
            self.samples.extend([0] * (kept.start - missed.start))
        self.samples.extend(1 + sample // (shared.RATE // 100) for sample in kept)


class Reader(io.BytesIO):
    """The other end of a feeder's pipe: it takes `limit` bytes and is gone after that."""

    def __init__(self, limit):
        super().__init__()
        self.limit = limit

    def write(self, data):
        if self.tell() >= self.limit:
            raise BrokenPipeError
        return super().write(data)


class Until(io.BytesIO):
    """The other end of a screen feeder's pipe: it is gone once it has been given `picture`."""

    def __init__(self, picture):
        super().__init__()
        self.picture = picture

    def write(self, data):
        super().write(data)
        if data == self.picture:
            raise BrokenPipeError


def elements(stream):
    """What a Matroska stream holds: the identifier of each element and its content. A segment that
    has no known end is there without its content, which comes behind it."""
    at, found = 0, []
    while at < len(stream):
        name = stream[at:at + 9 - stream[at].bit_length()]
        at += len(name) + 8
        length = int.from_bytes(stream[at - 7:at], "big")       # the eighth byte says how many
        if length == (1 << 56) - 1:
            length = 0
        found.append((name.hex(), stream[at:at + length]))
        at += length
    return found


class Dates(unittest.TestCase):
    def test_each_picture_is_written_with_its_time(self):
        moments = iter([50.0, 50.1494, 51.2])
        out = io.BytesIO()
        dated = shared.Dated(out, 64, 48, b"NV12", 10, clock=lambda: next(moments))
        self.assertEqual(out.getvalue(), b"", "nothing is said before the first picture")
        pictures = [bytes([value]) * SIZE for value in (3, 4, 5)]
        for picture in pictures:
            dated.write(picture)
        dated.flush()
        (head, kind), (segment, _), (tracks, track), *clusters = elements(out.getvalue())
        self.assertEqual((head, elements(kind)), ("1a45dfa3", [("4282", b"matroska")]))
        self.assertEqual((segment, tracks), ("18538067", "1654ae6b"))
        [(name, track)] = elements(track)
        said = dict(elements(track))
        shape = dict(elements(said.pop("e0")))
        self.assertEqual((name, said["86"], shape.pop("2eb524")),
                         ("ae", b"V_UNCOMPRESSED", b"NV12"))
        numbers = {name: int.from_bytes(value, "big") for name, value in {**said, **shape}.items()}
        del numbers["86"]
        # The track's two numbers, that it is a video, how long a picture lasts, and its size.
        self.assertEqual(numbers, {"d7": 1, "73c5": 1, "83": 1, "23e383": 100_000_000, "b0": 64,
                                   "ba": 48})
        self.assertEqual([name for name, _ in clusters], ["1f43b675"] * 3)
        for (_, cluster), picture, moment in zip(clusters, pictures, (0, 149, 1200)):
            (stamp, time_), (block, content) = elements(cluster)
            self.assertEqual((stamp, int.from_bytes(time_, "big"), block), ("e7", moment, "a3"))
            self.assertEqual(content, b"\x81\0\0\x80" + picture)


class Sound(unittest.TestCase):
    def mix(self, far, near, seconds):
        """The two sides through `interleave` for `seconds` of the test's clock."""
        clock = Clock(lambda _: [side.deliver(0.04) for side in (far, near)])
        out = Reader(int(seconds * shared.RATE) * 4)
        shared.interleave([far, near], out, clock, clock.sleep)
        samples = array.array("h", out.getvalue())
        return samples[0::2], samples[1::2], clock

    def test_the_far_side_is_left_and_the_near_side_right(self):
        far, near, _ = self.mix(Device(100), Device(-7), 3)
        self.assertEqual((set(far), set(near)), ({100}, {-7}))

    def test_a_device_that_sends_nothing_is_silence_as_long_as_the_other_side(self):
        far, near, _ = self.mix(Device(100, rate=0), Device(-7), 3)
        self.assertEqual(set(far), {0})
        self.assertEqual(len(far), len(near))

    def test_the_stream_keeps_to_the_clock_when_a_device_runs_fast(self):
        fast = Device(100, rate=int(shared.RATE * 1.02))
        far, _, clock = self.mix(fast, Device(-7), 60)
        self.assertAlmostEqual(len(far) / shared.RATE, clock.now, delta=0.3)
        self.assertLess(len(fast.samples), shared.RATE)

    def test_a_backlog_beyond_half_a_second_is_dropped_down_to_a_tenth(self):
        side = shared.Samples()
        side.samples.extend(range(shared.RATE // 2 + 3))
        self.assertEqual(list(side.take(3)), [0, 1, 2])
        self.assertEqual(len(side.samples), shared.RATE // 2)
        side.samples.append(9)
        self.assertEqual(len(side.take(0)), 0)
        self.assertEqual((len(side.samples), side.samples[-1]), (shared.RATE // 10, 9))

    def test_what_came_while_the_devices_were_read_is_no_backlog(self):
        side = shared.Samples()
        side.samples.extend([1] * (shared.RATE // 2 + 3) + [2] * 1000)
        self.assertEqual(list(side.take(3, 1000)), [1, 1, 1])
        self.assertEqual(len(side.samples), shared.RATE // 2 + 1000)
        side.samples.append(2)
        side.take(0, 1000)
        self.assertEqual((len(side.samples), side.samples.count(2)),
                         (shared.RATE // 10 + 1000, 1001))

    def test_it_ends_when_the_computer_slept(self):
        def sleep_through(clock):
            self.assertLess(clock.now, 4000, "the stream went on after the sleep")
            if 2 < clock.now < 3:
                clock.now += 3600
        clock = Clock(sleep_through)
        out = io.BytesIO()
        shared.interleave([Device(1), Device(2)], out, clock, clock.sleep)
        self.assertLess(len(out.getvalue()), 3 * shared.RATE * 4)

    def test_it_ends_when_it_has_to(self):
        clock, out = Clock(), Reader(20 * shared.RATE * 4)
        shared.interleave([Device(1), Device(2)], out, clock, clock.sleep,
                          ended=lambda: clock.now > 2)
        self.assertLess(clock.now, 2.05)
        self.assertLessEqual(len(out.getvalue()), 2 * shared.RATE * 4)

    def goes_through(self, held_up=0.0, slept=0.0, *, keeps="last", ends=20.0, began=0.0, sets=0,
                     stuck=(), opens=0.0, rooms=(None, None), reads=(0, 0), side=0):
        """The files that ffmpeg makes of a stream in which that passes once, after two seconds:
        for each the moment at which it was begun, and what it holds. ffmpeg cuts them by the wall
        clock, which said `began` at the beginning and is set forward by `sets` seconds with that.
        At each moment of `stuck` it has no turn itself for the seconds beside it, and takes what is
        written then only afterward. It is gone when the stream has been written for `ends`
        seconds. After the first second the loop waits for `opens` seconds each time that it follows
        the devices. `rooms` are the two of `Telling`. `reads` are the seconds for which the loop
        has no turn once, after two seconds, just before it reads each of the two sides, of which
        `side` is the one that is returned."""
        clock, files, stuck = TwoClocks(), [], list(stuck)
        due = [None]

        def step(clock):
            if due and clock.now > 2:
                due.pop()
                clock.passes(held_up, slept)

        def wall():
            return began + clock.now + (0 if due else sets)

        class Cut:
            def write(self, data):
                if clock.now >= ends:
                    raise BrokenPipeError
                if stuck and clock.now >= stuck[0][0]:
                    clock.passes(stuck.pop(0)[1], 0)
                if not files or files[-1][0] // ring.PERIOD != wall() // ring.PERIOD:
                    files.append((wall(), bytearray()))
                files[-1][1].extend(data)

            def flush(self):
                pass
        clock.step = step
        far, near = (Telling(clock, keeps, room) for room in rooms)
        far.follow = lambda: clock.passes(opens if clock.now > 1 else 0, 0)

        def held_up_before(read, seconds):
            left = [seconds]

            def reading():
                if left and clock.now > 2:
                    clock.passes(left.pop(), 0)
                read()
            return reading
        for one, seconds in zip((far, near), reads):
            one.read = held_up_before(one.read, seconds)
        shared.interleave([far, near], Cut(), clock, clock.sleep, running=clock.running, wall=wall)
        self.ended = clock.now
        return [(moment, array.array("h", bytes(data))[side::2]) for moment, data in files]

    def holds_its_place(self, moment, samples, began=0.0, within=0.2, apart=0.05):
        """Hold that each sample of a file that was begun at that moment stands at the moment at
        which it was recorded, `within` so many seconds, and all of them equally so, but for what
        they may be `apart`. Returns the seconds of silence."""
        silent, places = 0, []
        for tenth, said in enumerate(samples[::shared.RATE // 10]):
            silent += not said
            if said:
                places.append(moment + tenth / 10 - began - (said - 1) / 100)
        self.assertLess(max(map(abs, places)), within)
        self.assertLess(max(places) - min(places), apart)
        return silent / 10

    def test_it_goes_on_where_the_loop_was_only_held_up(self):
        """What was not read in time is silence, and what comes after it is where it belongs,
        whichever of the sound a device keeps meanwhile."""
        for held_up in (8, 30):
            for keeps in ("first", "last"):
                with self.subTest(held_up=held_up, keeps=keeps):
                    [(moment, samples)] = self.goes_through(held_up, keeps=keeps, ends=40.0)
                    self.assertAlmostEqual(len(samples) / shared.RATE, 39.9, delta=0.1)
                    self.assertAlmostEqual(self.holds_its_place(moment, samples), held_up,
                                           delta=0.3)

    def test_what_is_missing_before_a_new_file_is_not_written_into_it(self):
        """ffmpeg begins the next file with the first samples that come after the boundary. All that
        is behind them would be as late in it as the loop was held up."""
        began = 6_000_000 * ring.PERIOD - 5.0
        first, second = self.goes_through(8, began=began)
        self.assertAlmostEqual(len(first[1]) / shared.RATE, 1.9, delta=0.1)
        self.assertAlmostEqual(second[0], began + 10, delta=0.1)
        for moment, samples in (first, second):
            self.assertLessEqual(self.holds_its_place(moment, samples, began), 0.1)
        self.assertGreater(len(second[1]), 9 * shared.RATE)

    def test_silence_that_ffmpeg_takes_after_a_boundary_is_broken_off(self):
        """Where the feeder had no turn, ffmpeg can have had none either. The silence was written
        before the boundary then, and is read behind it."""
        began = 6_000_000 * ring.PERIOD - 12.0
        first, second = self.goes_through(8, began=began, ends=40.0, stuck=[(10, 15)])
        self.assertAlmostEqual(len(first[1]) / shared.RATE, 1.9, delta=0.1)
        self.assertAlmostEqual(second[0], began + 25, delta=0.1)
        self.assertLessEqual(self.holds_its_place(*second, began, within=0.35), 0.3)
        self.assertGreater(len(second[1]), 14 * shared.RATE)

    def test_sound_that_ffmpeg_takes_after_a_boundary_is_kept(self):
        """The feeder was not held up for longer than the devices keep the sound."""
        began = 6_000_000 * ring.PERIOD - 5.5
        files = self.goes_through(began=began, stuck=[(4, 1), (5, 1)])
        self.assertEqual(len(files), 2)
        self.assertAlmostEqual(sum(len(samples) for _, samples in files) / shared.RATE, 19.9,
                               delta=0.05)
        self.assertEqual(sum(samples.count(0) for _, samples in files), 0)

    def test_what_a_device_has_kept_is_written_after_a_hold_up(self):
        """Where it says when it heard that, only the rest is silent. Where it keeps the first of
        the sound, the stream has caught up with the clock behind that, by a tenth of a second."""
        for held_up, silent in ((1.6, 0), (4.9, 0), (6.0, 1.0), (30, 25)):
            for keeps, apart in (("first", 0.15), ("last", 0.05)):
                with self.subTest(held_up=held_up, keeps=keeps):
                    [(moment, samples)] = self.goes_through(held_up, keeps=keeps, ends=40.0,
                                                            rooms=(5, 5))
                    self.assertAlmostEqual(len(samples) / shared.RATE, 39.9, delta=0.1)
                    self.assertAlmostEqual(
                        self.holds_its_place(moment, samples, apart=apart), silent, delta=0.11)

    def test_a_hold_up_while_the_devices_are_read_costs_no_sound(self):
        """There is more in a device then than is due in that round. The rest is due in the next."""
        for room, held_up in ((None, 0.9), (5, 0.9), (5, 2.0), (5, 4.8)):
            for reads in ((held_up, 0), (0, held_up)):
                for side in (0, 1):
                    with self.subTest(room=room, reads=reads, side=side):
                        [(moment, samples)] = self.goes_through(rooms=(room, room), reads=reads,
                                                                side=side)
                        self.assertAlmostEqual(len(samples) / shared.RATE, 19.9, delta=0.1)
                        self.assertEqual(self.holds_its_place(moment, samples), 0)

    def test_a_side_that_does_not_know_what_is_missing_is_silent_alone(self):
        for rooms, silent in (((5, None), 0), ((None, 5), 3)):
            with self.subTest(rooms=rooms):
                [(moment, samples)] = self.goes_through(3, rooms=rooms)
                self.assertAlmostEqual(self.holds_its_place(moment, samples), silent, delta=0.2)

    def test_sound_from_before_a_boundary_is_not_written_into_the_new_file(self):
        """All that is behind it would be as late in there as the loop was held up."""
        began = 6_000_000 * ring.PERIOD - 5.0
        first, second = self.goes_through(4, began=began, rooms=(5, 5))
        self.assertAlmostEqual(len(first[1]) / shared.RATE, 1.9, delta=0.1)
        self.assertAlmostEqual(second[0], began + 6, delta=0.1)
        for moment, samples in (first, second):
            self.assertLessEqual(self.holds_its_place(moment, samples, began), 0.1)
        self.assertAlmostEqual(len(second[1]) / shared.RATE, 14, delta=0.1)

    def test_sound_that_ffmpeg_takes_after_a_boundary_is_broken_off_after_a_hold_up(self):
        """ffmpeg had no turn either, and reads behind the boundary what was written before it. That
        is the tenth of a second which was in the pipe."""
        began, piece = 6_000_000 * ring.PERIOD - 7.0, shared.RATE // 10
        first, (moment, samples) = self.goes_through(4, began=began, rooms=(5, 5), stuck=[(6, 3)])
        self.assertAlmostEqual(moment, began + 9, delta=0.1)
        self.assertLessEqual(self.holds_its_place(*first, began), 0.1)
        self.assertLessEqual(self.holds_its_place(moment + 0.1, samples[piece:], began,
                                                  within=0.35), 0.3)
        self.assertGreater(len(samples), 10 * shared.RATE)

    def test_it_ends_where_the_computer_slept_or_the_loop_stood_still_for_a_minute(self):
        for held_up, slept in ((0, 8), (0, 3600), (8, 8), (30, 5.5), (61, 0), (1e6, 0)):
            with self.subTest(held_up=held_up, slept=slept):
                [(_, samples)] = self.goes_through(held_up, slept)
                self.assertAlmostEqual(self.ended, 2 + held_up + slept, delta=0.1)
                self.assertLess(len(samples), 2 * shared.RATE)

    def test_it_goes_on_after_a_short_sleep_and_a_small_step_of_the_clock(self):
        for held_up, slept, sets, missing in ((0, 4, 0, 4), (58, 0, 0, 58), (0, 0, 4.9, 0),
                                              (0, 0, -4.9, 0), (58, 0, -4.9, 58), (0.9, 0, 0, 0)):
            with self.subTest(held_up=held_up, slept=slept, sets=sets):
                [(moment, samples)] = self.goes_through(held_up, slept, sets=sets, ends=70.0,
                                                        began=4000)
                self.assertAlmostEqual(len(samples) / shared.RATE, 69.9,
                                       delta=0.15 if held_up or slept else 0.03)
                self.assertAlmostEqual(self.holds_its_place(moment, samples, 4000), missing,
                                       delta=0.3)

    def test_it_ends_where_the_clock_was_set(self):
        """Back or forward. ffmpeg would go on in the file that is open, whose name says when the
        sound of that time was."""
        for sets in (-3600, -360, -5.1, 5.1, 3600):
            with self.subTest(sets=sets), contextlib.redirect_stderr(io.StringIO()) as said:
                [(_, samples)] = self.goes_through(sets=sets, began=4000)
                self.assertAlmostEqual(self.ended, 2, delta=0.1)
                self.assertLess(len(samples), 2 * shared.RATE)
                self.assertIn(f"the clock was set {'back' if sets < 0 else 'forward'} by "
                              f"{abs(round(sets))} s, so a new file begins\n", said.getvalue())

    def test_it_follows_the_default_device_every_two_seconds(self):
        far, near = Device(1), Device(2)
        self.mix(far, near, 10)
        self.assertIn(far.followed, (5, 6))
        self.assertEqual(far.followed, near.followed)

    def test_a_system_can_have_the_devices_followed_more_often(self):
        clock, side = Clock(), Device(1)
        shared.interleave([side, side], Reader(10 * shared.RATE * 4), clock, clock.sleep,
                          follow_every=0.5)
        self.assertIn(side.followed, range(2 * 18, 2 * 22))

    def test_a_device_that_takes_most_of_a_second_to_be_opened_costs_no_sound(self):
        """What the devices deliver meanwhile is there when the loop goes on."""
        [(moment, samples)] = self.goes_through(opens=0.9, ends=40.0)
        self.assertLessEqual(self.holds_its_place(moment, samples), 0.1)

    def test_a_device_that_takes_longer_does_not_silence_the_sound_for_good(self):
        """It is asked for again two seconds after its answer, however long that one took."""
        [(moment, samples)] = self.goes_through(opens=2.5, ends=40.0)
        self.assertLess(self.holds_its_place(moment, samples), 40 * 0.6)


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class SoundInFiles(unittest.TestCase):
    """What counts is what a file holds, so it is read. ffmpeg cuts the files by the words of the
    recorder, here every three seconds. The loop has no turn for eight seconds once, and a file
    that is late by them is told from one that is late by what ffmpeg needs to begin.

    Nobody waits for that time, and the clock by which ffmpeg cuts is that of this computer. It
    stays behind the two of the loop as if somebody had set it, for which a feeder ends."""

    PERIOD, STOP = 3, 8

    def setUp(self):
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 2 * self.STOP))

    def late(self, stops, file=max):
        """By how many seconds the sound is late in the last `file`, or in the first: where that
        says by its name that its newest sample was recorded, against the moment in which it was.
        The name leaves out what is less than a second.

        `stops(place, left, begun)` says at a `place` of the loop, which is "sleep" or "read",
        whether it stops there. It is `left` seconds before the time for a new file then, and a file
        has `begun` or not. That is asked until it has stopped once, and the two clocks of the loop
        go on by that time without a wait."""
        at = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(ring, "PERIOD", self.PERIOD))
        self.ffmpeg = subprocess.Popen(
            [FFMPEG, "-v", "error", *shared.UNSTUDIED, "-f", "s16le", "-ar", str(shared.RATE),
             "-ac", "2", "-i", "-", "-c:a", "pcm_s16le", "-f", "segment", "-segment_time",
             str(self.PERIOD), "-segment_atclocktime", "1", "-segment_clocktime_offset", "0.05",
             "-reset_timestamps", "1", "-strftime", "1", str(at / "%Y%j%H%M%S.wav")],
            stdin=subprocess.PIPE, env={**os.environ, "TZ": "UTC0"})
        self.addCleanup(self.ffmpeg.wait)
        self.addCleanup(self.ffmpeg.kill)
        began, stopped, looks = (time.time(), time.perf_counter()), [], []

        def clock():
            looks.append(time.perf_counter() + self.STOP * len(stopped))
            return looks[-1]
        # How long the stream lasts by the last look of the loop at its clock, until it has written.
        self.waits = lambda: None if self.written else looks[-1] - looks[0]
        self.written = 0

        def asks(place):
            left = self.PERIOD - time.time() % self.PERIOD
            if not stopped and stops(place, left, any(at.iterdir())):
                stopped.append(time.perf_counter())

        def sleep(seconds):
            time.sleep(seconds)
            asks("sleep")

        class Side(shared.Samples):
            """One whose samples say in which hundredth of a second they were read, from one on."""

            count = 0

            def follow(self):
                pass

            def read(self):
                asks("read")
                passed = time.perf_counter() - began[1]
                self.samples.extend([1 + int(100 * passed)]
                                    * (int(passed * shared.RATE) - self.count))
                self.count = int(passed * shared.RATE)

        class Pipe:
            flush = self.ffmpeg.stdin.flush

            def write(_self, data):
                # A loop that has not stopped would go on for good.
                if time.perf_counter() > (stopped[0] + 2 if stopped else began[1] + 30):
                    raise BrokenPipeError
                self.written += self.ffmpeg.stdin.write(data)
        shared.interleave([Side(), Side()], Pipe(), sleep=sleep,
                          clock=clock,
                          running=lambda: time.monotonic() + self.STOP * len(stopped))
        self.assertTrue(stopped, "the loop was to have no turn once")
        self.ffmpeg.stdin.close()
        self.assertEqual(self.ffmpeg.wait(20), 0)
        path = file(at.iterdir())
        with contextlib.closing(wave.open(str(path))) as made:
            samples = array.array("h", made.readframes(made.getnframes()))[::2]
        said = calendar.timegm(time.strptime(path.stem, "%Y%j%H%M%S")) + len(samples) / shared.RATE
        return said - began[0] - samples[-1] / 100

    def test_a_new_file_does_not_begin_with_what_was_written_long_before_it(self):
        """The loop had no turn, and then ffmpeg has none until the time for a new file has come. At
        the head of that is what was in the pipe and in ffmpeg by then, some tenths of a second, and
        what was recorded since."""
        if os.name != "posix":
            self.skipTest("no signal stops a program here")

        def stops(place, left, begun):
            if place == "read" or not begun or not 0.3 < left < 0.6:
                return False
            self.ffmpeg.send_signal(signal.SIGSTOP)
            threading.Timer(left + 0.7, self.ffmpeg.send_signal, [signal.SIGCONT]).start()
            return True
        self.assertLess(abs(self.late(stops)), self.STOP / 2)

    def test_a_file_is_not_late_by_a_stop_before_its_first_block(self):
        """ffmpeg names it when that comes. The loop can stop before the round that writes it, and
        in that round, which is the first one after a tenth of a second. On a busy computer the very
        first round can be that one, so the first two stops come at once."""
        for place, after in (("sleep", -1), ("read", -1), ("read", 0.1)):
            with self.subTest(place=place, after=after):
                def stops(at, _left, _begun, place=place, after=after):
                    waited = self.waits()
                    return at == place and waited is not None and waited > after
                self.assertLess(abs(self.late(stops, file=min)), self.STOP / 2)

    def test_a_new_file_is_not_late_by_a_stop_while_the_devices_are_read(self):
        """The time for it comes meanwhile."""
        def stops(place, left, begun):
            if place == "sleep" or not begun or left > 0.3:
                return False
            time.sleep(left + 0.1)
            return True
        self.assertLess(abs(self.late(stops)), self.STOP / 2)


def program(body):
    """The command of a Python program that stands in for one that grabs the screen. Its body
    finds `out`, the binary standard output, and `SIZE`."""
    head = f"import sys, time\nout = sys.stdout.buffer\nSIZE = {SIZE}\n"
    return [sys.executable, "-B", "-c", head + textwrap.dedent(body)]


ONE_THEN_NOTHING = program("""
    out.write(bytes([7]) * SIZE)
    out.flush()
    time.sleep(60)
""")
CHANGING = program("""
    for value in range(1, 250):
        whole = bytes([value]) * SIZE
        for at in range(0, SIZE, 1000):     # in pieces, as a pipe may hand them over
            out.write(whole[at:at + 1000])
            out.flush()
        time.sleep(0.02)
""")
TWO_THEN_THE_END = program("out.write(bytes([1]) * SIZE + bytes([2]) * SIZE)")
SAYS_WHY = program("""
    print("stopped by the person", file=sys.stderr)
    raise SystemExit(5)
""")
FAILS = program("raise SystemExit(1)")
SILENT = program("time.sleep(60)")
AS_IT_IS = program("out.write(bytes([5]) * SIZE)")
NO_DEVICE = program("""
    print("no device for this screen", file=sys.stderr)
    raise SystemExit(1)
""")
NO_DEVICE_WHEN_TOLD = """
    import os
    while not os.path.exists(sys.argv[1]):
        time.sleep(0.01)
    print("no device for this screen", file=sys.stderr)
    raise SystemExit(1)
"""
LOSES_THE_SCREEN = """
    import os
    with open(sys.argv[1], "a") as starts:      # one letter for each start of this program
        starts.write("x")
    out.write(bytes([os.path.getsize(sys.argv[1])]) * SIZE)
    out.flush()
    print("lost the screen", file=sys.stderr)
    raise SystemExit(1)
"""
SAYS_MUCH = program("""
    for value in range(1, 100):
        print("x" * 1023, file=sys.stderr, flush=True)      # a kilobyte before each picture
        out.write(bytes([value]) * SIZE)
        out.flush()
    time.sleep(60)
""")
STEADY = program("""
    for value in [3] * 40 + [4] * 40 + [3] * 40 + [5] * 10_000:
        out.write(bytes([value]) * SIZE)
        out.flush()
        time.sleep(0.01)
""")
GRAYS = program("""
    for value in range(250):
        out.write(bytes([value]) * SIZE)
        out.flush()
        time.sleep(0.01)
    time.sleep(60)
""")
RESTS_AND_ENDS = """
    with open(sys.argv[1], "a") as starts:      # one letter for each start of this program
        starts.write("x")
    for _ in range(100):
        out.write(bytes([3]) * SIZE)
        out.flush()
        time.sleep(0.01)
"""
FAILS_AT_LENGTH = program("""
    print("no device for this screen", file=sys.stderr)
    print("x" * 100_000, file=sys.stderr)
    raise SystemExit(1)
""")
LOSES_THE_SCREEN_LATER = """
    import os
    def wait_for(name):
        while not os.path.exists(os.path.join(sys.argv[1], name)):
            time.sleep(0.01)
    print("two pictures at one moment", file=sys.stderr, flush=True)
    wait_for("heard")
    out.write(bytes([1]) * SIZE)
    out.flush()
    wait_for("seen")
    print("lost the screen\\nso no picture was written", file=sys.stderr)
    raise SystemExit(1)
"""


class Handed(shared.Steady):
    """Reads `pictures` in the place of what a program writes, at most so many bytes at a time, and
    keeps every one that it hands over."""

    def __init__(self, data, size, most):
        self.handed, self.data, self.most = [], io.BytesIO(data), most
        super().__init__((), size)

    def begin(self, command, **options):
        # Windows is asked for another priority before the end. It refuses one without a handle.
        return mock.Mock(stderr=io.BytesIO(), _handle=None)

    def pictures(self):
        return mock.Mock(readinto=lambda room: self.data.readinto(room[:self.most]))

    @property
    def picture(self):
        return self.handed[-1] if self.handed else None

    @picture.setter
    def picture(self, one):
        if one is not None:
            self.handed.append(one)


class WhatHasChanged(unittest.TestCase):
    """A program that hands over a picture at every tick, and what is taken of that."""

    def handed(self, *pictures, size=1000, most=1000):
        grabber = Handed(b"".join(pictures), size, most)
        self.enterContext(contextlib.closing(grabber))
        grabber.reader.join(20)
        self.assertEqual((grabber.ended, grabber.count), (True, len(grabber.handed)))
        return grabber.handed

    def test_a_change_is_found_wherever_it_is(self):
        before = bytes(number % 251 for number in range(1000))
        with mock.patch.object(shared, "PIECE_BYTES", 64):
            for at, most in itertools.product((0, 1, 63, 64, 500, 959, 960, 999), (1000, 64, 7)):
                with self.subTest(at=at, most=most):
                    after = before[:at] + b"\xff" + before[at + 1:]
                    self.assertEqual(
                        self.handed(before, before, after, after, after, before, most=most),
                        [before, after, before])

    def test_a_picture_that_is_broken_off_is_none(self):
        before, after = bytes([3]) * 1000, bytes([4]) * 1000
        for part in (b"", before[:1], before[:999], after[:1], after[:999]):
            with self.subTest(part=part[:1], bytes=len(part)):
                self.assertEqual(self.handed(before, part), [before])
                self.assertEqual(self.handed(part), [])

    def test_a_screen_at_rest_takes_no_room_for_its_pictures(self):
        """Its pictures are read into the room of one piece, over and over."""
        still = bytes([3]) * 1000
        with mock.patch.object(shared, "PIECE_BYTES", 64), \
                mock.patch.object(shared, "bytearray", create=True, side_effect=bytearray) as made:
            self.assertEqual(self.handed(*[still] * 50), [still])
        self.assertEqual(sorted(call.args[0] for call in made.call_args_list), [64, 1000])


class Screen(unittest.TestCase):
    def feed(self, *arguments, **options):
        """`feed_screen`, with what it says kept in `self.said`."""
        self.said = io.StringIO()
        with contextlib.redirect_stderr(self.said):
            return shared.feed_screen(*arguments, **options)

    def pictures(self, out):
        data = out.getvalue()
        self.assertEqual(len(data) % SIZE, 0)
        return [data[at:at + SIZE] for at in range(0, len(data), SIZE)]

    def test_a_still_screen_repeats_its_picture(self):
        out = Reader(3 * SIZE)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05):
            self.assertEqual(self.feed(ONE_THEN_NOTHING, SIZE, out), 0)
        self.assertEqual(self.pictures(out), [bytes([7]) * SIZE] * 3)

    def test_changed_pictures_come_through_whole(self):
        out = Reader(8 * SIZE)
        self.assertEqual(self.feed(CHANGING, SIZE, out), 0)
        pictures = self.pictures(out)
        self.assertEqual([len(set(picture)) for picture in pictures], [1] * 8)
        self.assertGreater(len(set(pictures)), 4)

    def test_a_grabber_that_ends_is_started_again(self):
        out = Reader(6 * SIZE)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            self.assertEqual(self.feed(TWO_THEN_THE_END, SIZE, out), 0)
        self.assertGreater(made.call_count, 1)
        self.assertIn("the screen is out of reach: exit 0\n", self.said.getvalue())

    def test_a_grabber_that_says_much_goes_on(self):
        """More than any pipe holds, while it gives its pictures."""
        out, over = Until(bytes([99]) * SIZE), time.monotonic() + 20
        self.feed(SAYS_MUCH, SIZE, out, same_screen=lambda: time.monotonic() < over)
        self.assertEqual(self.pictures(out)[-1], bytes([99]) * SIZE)

    def test_a_picture_that_equals_the_one_before_it_is_passed_over(self):
        """From a program that hands one over at every tick of its rate: the changes come at once,
        and between them the last picture once in `REPEAT_SECONDS`."""
        out = Until(bytes([5]) * SIZE)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.3):
            self.assertEqual(self.feed(STEADY, SIZE, out, steady=True), 0)
        values = [picture[0] for picture in self.pictures(out)]
        self.assertEqual([value for value, before in zip(values, [0, *values])
                          if value != before], [3, 4, 3, 5])
        # Some 40 pictures of each came, and a slow computer makes the times between them longer.
        self.assertLess(values.index(4), 20)

    def test_every_picture_of_any_other_grabber_counts(self):
        """The one of a Mac hands a picture over again to say that the screen is there."""
        grabber = shared.Grabber(STEADY, SIZE)
        self.addCleanup(grabber.close)
        self.wait_until(lambda: grabber.count > 20)

    def test_a_program_that_grabs_is_known_until_it_is_closed(self):
        """Whoever sees to its priority finds it so (`windows.take_turns`)."""
        grabber = shared.Grabber(STEADY, SIZE)
        self.addCleanup(grabber.close)
        self.assertIn(grabber.process, shared.GRABBING)
        grabber.close()
        self.assertNotIn(grabber.process, shared.GRABBING)

    def test_a_picture_in_hand_is_not_written_over_by_the_next(self):
        """The feeder can still be writing it to an encoder that is slow to take it."""
        for kind in (shared.Grabber, shared.Steady):
            with self.subTest(kind=kind):
                grabber = kind(GRAYS, SIZE)
                self.addCleanup(grabber.close)
                picture, count = grabber.newest(0, 20)
                value = picture[0]
                self.wait_until(lambda: grabber.count > count + 2)
                self.assertEqual(set(picture), {value})

    def test_a_steady_grabber_without_a_picture_is_found_out_like_any_other(self):
        looks = iter(range(20))         # the screen is another one in the end, for a loop that errs
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "LOST_SECONDS", 0.4):
            self.assertEqual(self.feed(SILENT, SIZE, io.BytesIO(), steady=True,
                                       same_screen=lambda: next(looks, None) is not None),
                             shared.NO_PICTURE)

    def test_a_steady_grabber_that_ends_after_a_long_rest_is_started_again(self):
        """Its last new picture is older than a lost screen may be, and the screen was there until
        now."""
        with tempfile.TemporaryDirectory() as directory:
            starts, out = Path(directory, "starts"), io.BytesIO()
            with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                    mock.patch.object(shared, "LOST_SECONDS", 0.6):
                self.assertEqual(self.feed(
                    [*program(RESTS_AND_ENDS), str(starts)], SIZE, out, steady=True,
                    same_screen=lambda: len(starts.read_text()) < 2), 0)
            self.assertEqual(starts.read_text(), "xx")

    def wait_until(self, so):
        over = time.monotonic() + 20
        while not so():
            self.assertLess(time.monotonic(), over)
            time.sleep(0.01)

    def test_a_grabber_that_fails_at_length_has_said_why(self):
        grabber = shared.Grabber(FAILS_AT_LENGTH, SIZE)
        self.addCleanup(grabber.close)
        self.wait_until(lambda: grabber.ended)
        self.assertEqual((grabber.why(), len(grabber.said)),
                         ("no device for this screen", shared.SAID_BYTES))

    def test_what_a_grabber_said_before_its_last_picture_is_not_why_it_ended(self):
        with tempfile.TemporaryDirectory() as directory:
            grabber = shared.Grabber(program(LOSES_THE_SCREEN_LATER) + [directory], SIZE)
            self.addCleanup(grabber.close)
            self.wait_until(lambda: b"moment" in grabber.said)
            Path(directory, "heard").touch()
            self.wait_until(lambda: grabber.count == 1)
            Path(directory, "seen").touch()
            self.wait_until(lambda: grabber.ended)
            self.assertEqual(grabber.why(), "lost the screen")

    def test_an_exit_code_that_says_why_is_passed_on_at_once(self):
        out = io.BytesIO()
        with mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            self.assertEqual(self.feed(SAYS_WHY, SIZE, out, final=(5, 6)), 5)
        self.assertEqual((made.call_count, out.getvalue()), (1, b""))
        self.assertEqual(rows(self.said), ["stopped by the person"])

    def test_no_picture_at_all_is_its_own_exit_code(self):
        with mock.patch.object(shared, "LOST_SECONDS", 0.3), \
                mock.patch.object(shared, "REPEAT_SECONDS", 0.05):
            for grabber in (FAILS, SILENT):
                self.assertEqual(self.feed(grabber, SIZE, io.BytesIO()), shared.NO_PICTURE)

    def test_a_silent_grabber_has_twenty_seconds_for_its_first_picture(self):
        clock = Looks()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.01):
            code = self.feed(SILENT, SIZE, io.BytesIO(), clock=clock)
        self.assertEqual((code, shared.LOST_SECONDS, clock.moments[-1]),
                         (shared.NO_PICTURE, 20.0, 21.0))

    def test_a_grabber_that_ends_before_a_picture_is_started_again_until_the_time_is_over(self):
        clock = Clock()
        with mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            code = self.feed(NO_DEVICE, SIZE, io.BytesIO(), clock=clock, sleep=clock.sleep)
        self.assertEqual(code, shared.NO_PICTURE)
        self.assertGreater(made.call_count, 2)
        self.assertGreater(clock.now, shared.LOST_SECONDS)
        # What the program said is passed on once, at its first end.
        self.assertEqual(rows(self.said), ["the screen is out of reach: no device for this screen"])

    def test_a_strict_feeder_ends_at_once_when_its_grabber_cannot_begin(self):
        clock, out = Clock(), io.BytesIO()
        with mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            code = self.feed(NO_DEVICE, SIZE, out, strict=True, clock=clock, sleep=clock.sleep)
        self.assertEqual(code, shared.CANNOT_GRAB)
        # A status of its own, which no feeder ends with for another reason.
        self.assertNotIn(shared.CANNOT_GRAB, (0, 1, 2, shared.NO_PICTURE))
        # At once: the program was not started again, and nothing was waited for.
        self.assertEqual((made.call_count, clock.now, out.getvalue()), (1, 0.0, b""))
        self.assertEqual(rows(self.said), ["the screen is out of reach: no device for this screen"])

    def test_a_strict_feeder_gives_a_silent_grabber_the_same_time(self):
        clock = Looks()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.01):
            code = self.feed(SILENT, SIZE, io.BytesIO(), strict=True, clock=clock)
        self.assertEqual((code, clock.moments[-1]), (shared.NO_PICTURE, 21.0))

    def test_a_strict_feeder_starts_a_grabber_again_that_had_delivered(self):
        clock, out = Clock(), Until(bytes([2]) * SIZE)      # the picture of the second start
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            loses = program(LOSES_THE_SCREEN) + [os.path.join(directory, "starts")]
            code = self.feed(loses, SIZE, out, strict=True, clock=clock, sleep=clock.sleep)
        # Half a second after the feeder's start, which is the wait before the second start.
        self.assertEqual((code, made.call_count, clock.now), (0, 2, 0.5))
        self.assertEqual(rows(self.said), ["the screen is out of reach: lost the screen"])

    def test_a_picture_of_the_screen_as_it_is_does_not_stand_for_one_of_the_grabber(self):
        """A grabber that takes longer to fail than the first look at the screen as it is:
        the feeder has a picture by then, and the grabber still could not begin."""
        clock, out = Clock(), io.BytesIO()

        def started_a_second_ago():
            now, clock.now = clock.now, max(clock.now, 1.0)
            return now
        with tempfile.TemporaryDirectory() as directory:
            told = Path(directory, "told")
            waits = program(NO_DEVICE_WHEN_TOLD) + [str(told)]

            def look(*_):
                told.touch()
                return bytes([5]) * SIZE
            with mock.patch.object(shared, "one_picture", side_effect=look):
                code = self.feed(waits, SIZE, out, ["look"], strict=True,
                                 clock=started_a_second_ago, sleep=clock.sleep)
        self.assertEqual(code, shared.CANNOT_GRAB)
        self.assertEqual(set(self.pictures(out)), {bytes([5]) * SIZE})

    def test_a_grabber_that_ends_later_without_a_picture_is_started_again_as_ever(self):
        """It had the screen and has lost it: nothing changed there while it ran."""
        clock = Clock()
        with tempfile.TemporaryDirectory() as directory:
            told = Path(directory, "told")
            waits = program(NO_DEVICE_WHEN_TOLD) + [str(told)]

            def twelve_seconds_pass():
                # Four with each look at the clock. Then the grabber ends, and time passes
                # only while the feeder waits before it starts the grabber again.
                now = clock.now
                if now < 12.0:
                    clock.now += 4.0
                else:
                    told.touch()
                return now
            with mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
                code = self.feed(waits, SIZE, io.BytesIO(), strict=True,
                                 clock=twelve_seconds_pass, sleep=clock.sleep)
        self.assertEqual((shared.UNABLE_SECONDS, code), (10.0, shared.NO_PICTURE))
        self.assertGreater(made.call_count, 2)
        self.assertGreater(clock.now, shared.LOST_SECONDS)

    def test_a_screen_that_never_changed_yet_starts_with_its_present_picture(self):
        out = Reader(3 * SIZE)
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.1):
            self.assertEqual(self.feed(SILENT, SIZE, out, AS_IT_IS), 0)
        self.assertEqual(self.pictures(out), [bytes([5]) * SIZE] * 3)

    def test_a_grabber_that_misses_a_change_is_found_out(self):
        # The grabber stays silent while the screen shows something else at the third look.
        looks = iter([bytes(SIZE), bytes(SIZE), bytes([200]) * SIZE])
        out = io.BytesIO()
        with mock.patch.object(shared, "REPEAT_SECONDS", 0.05), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.1), \
                mock.patch.object(shared, "AGAIN_SECONDS", 0.2), \
                mock.patch.object(shared, "one_picture", side_effect=lambda *_: next(looks)):
            self.assertEqual(self.feed(SILENT, SIZE, out, ["look"]), shared.NO_PICTURE)
        self.assertEqual(set(self.pictures(out)), {bytes(SIZE)})

    def test_one_picture_is_what_a_command_writes_if_it_has_the_size(self):
        self.assertEqual(shared.one_picture(AS_IT_IS, SIZE), bytes([5]) * SIZE)
        self.assertIsNone(shared.one_picture(AS_IT_IS, SIZE + 1))
        self.assertIsNone(shared.one_picture(FAILS, SIZE))
        self.assertIsNone(shared.one_picture([str(Path(__file__).with_name("absent"))], SIZE))

    def test_the_clock_and_the_pointer_are_no_change(self):
        wide, high = 1920, 1080
        before = bytes(wide * high * 3 // 2)
        after = bytearray(before)
        for row in range(1040, 1070):       # a clock in the corner: 150 by 30 pixels
            after[row * wide + 1700:row * wide + 1850] = bytes([255]) * 150
        for row in range(500, 532):         # a pointer: 32 by 32
            after[row * wide + 900:row * wide + 932] = bytes([255]) * 32
        self.assertFalse(shared.differs(before, after))
        for row in range(0, 270):           # an eighth of the screen
            after[row * wide:row * wide + wide // 2] = bytes([255]) * (wide // 2)
        self.assertTrue(shared.differs(before, after))

    def test_it_ends_when_the_screen_takes_another_shape(self):
        same_screen = mock.Mock(return_value=False)
        steps = itertools.count()
        out = Reader(1000 * SIZE)
        code = self.feed(CHANGING, SIZE, out, same_screen=same_screen,
                         clock=lambda: next(steps) * 0.6)
        self.assertEqual(code, 0)
        same_screen.assert_called_once_with()
        self.assertLess(len(out.getvalue()), 1000 * SIZE)

    def test_it_ends_when_the_computer_slept(self):
        same_screen = mock.Mock(return_value=True)
        moments = iter([0.0, 0.5, 3600.0])
        code = self.feed(CHANGING, SIZE, Reader(1000 * SIZE), same_screen=same_screen,
                         clock=lambda: next(moments))
        self.assertEqual(code, 0)
        self.assertEqual(list(moments), [])
        same_screen.assert_not_called()

    def written(self, held_up, slept=0, said=1000.0, sets=0):
        """How many of eight pictures are written where that passes with the third. The wall clock
        says `said` at first, and is set forward by `sets` seconds with that."""
        passed = [0.0, 0.0, 0.0]

        class Out(Reader):
            def flush(self):
                if self.tell() == 3 * SIZE:
                    passed[:] = held_up + slept, held_up, held_up + slept + sets
        out, began = Out(8 * SIZE), time.monotonic()
        self.assertEqual(self.feed(CHANGING, SIZE, out,
                                   clock=lambda: time.monotonic() + passed[0],
                                   running=lambda: time.monotonic() + passed[1],
                                   wall=lambda: said + time.monotonic() - began + passed[2]), 0)
        return len(self.pictures(out))

    def lasts(self, until, each=1.0, said=1000.0, sets=0.0, most=30):
        """For how long the feeder goes on where a picture comes every so many seconds, by its own
        clock, or None where it still does after the `most` of them. The wall clock says `said` at
        first, and is set forward by `sets` seconds with the third picture."""
        class Out(Reader):
            pictures = 0

            def flush(self):
                self.pictures += 1
        out, began = Out(most * SIZE), time.monotonic()
        self.assertEqual(self.feed(
            CHANGING, SIZE, out, clock=lambda: time.monotonic() + each * out.pictures,
            running=lambda: time.monotonic() + each * out.pictures, until=until,
            wall=lambda: said + time.monotonic() - began + each * out.pictures
            + (sets if out.pictures > 2 else 0)), 0)
        return None if out.pictures == most else each * out.pictures

    def test_it_ends_at_the_moment_that_its_recorder_has_named(self):
        """Although nobody ends it. A small step of the clock meanwhile makes it neither longer nor
        shorter: what is told by that clock counts from its start on by the other."""
        for sets in (0, -4, 4):
            with self.subTest(sets=sets):
                self.assertAlmostEqual(self.lasts(1009.0, sets=sets), 9, delta=1)
        self.assertIsNone(self.lasts(None))

    def test_it_ends_where_the_clock_was_set(self):
        """No picture is written after that into the film whose name is by the clock from before."""
        for sets in (-3600, -360, -5.1, 5.1, 3600):
            with self.subTest(sets=sets):
                self.assertEqual(self.written(0, sets=sets), 3)
                self.assertIn(f"the clock was set {'back' if sets < 0 else 'forward'} by "
                              f"{abs(round(sets))} s, so a new file begins\n",
                              self.said.getvalue())

    def test_a_film_that_begins_just_before_a_boundary_goes_on_through_its_period(self):
        """By its own beginning the feeder would take it for one of the period that is over."""
        self.assertIsNone(self.lasts(1509.0, each=4.0, said=1199.0))

    def test_it_ends_where_a_new_film_was_due_while_it_had_no_turn(self):
        """Its own film is over then, and the server finds no picture in it that comes much later.
        A shorter time goes by like a pass of the recorder that was late."""
        for passes, pictures in (((8, 0, 1195.0), 3), ((30, 0, 1195.0), 3), ((5.1, 0, 1199.0), 3),
                                 ((4, 0, 1199.0), 8), ((8, 0, 1185.0), 8)):
            with self.subTest(passes=passes):
                self.assertEqual(self.written(*passes), pictures)

    def test_it_goes_on_where_the_loop_was_only_held_up(self):
        for held_up, slept, sets in ((8, 0, 0), (30, 0, 0), (58, 0, 0), (0, 4, 0), (30, 4, 0),
                                     (30, 0, 4.9), (0, 0, -4.9)):
            with self.subTest(held_up=held_up, slept=slept, sets=sets):
                self.assertEqual(self.written(held_up, slept, sets=sets), 8)
                self.assertNotIn("the clock", self.said.getvalue())

    def test_it_ends_where_the_computer_slept_or_the_loop_stood_still_for_a_minute(self):
        for held_up, slept in ((0, 8), (0, 3600), (8, 8), (61, 0)):
            with self.subTest(held_up=held_up, slept=slept):
                self.assertEqual(self.written(held_up, slept), 3)
                self.assertNotIn("the clock", self.said.getvalue(), "nobody has set it")


class AWordBeforeTheEnd(unittest.TestCase):
    """With which code a feeder is about to end, while it still runs."""

    def ending(self):
        """A look that finds nothing, a lock, a pause, and what each of them has said."""
        with tempfile.NamedTemporaryFile() as flag:
            for locked, paused, code in ((False, False, 0), (True, False, shared.LOCKED),
                                         (False, True, shared.PAUSED)):
                told = []
                with mock.patch.dict(os.environ, {shared.PAUSE_FLAG: flag.name} if paused else {}):
                    yield shared.Ending(lambda: locked, told.append), code, told

    def test_whoever_looks_says_it(self):
        for ending, code, told in self.ending():
            with self.subTest(code=code):
                self.assertEqual((ending.look(), told), (code, [code] if code else []))

    def test_a_thread_that_watches_says_it_once(self):
        with mock.patch.object(shared, "ASK_SECONDS", 0.0):
            for ending, code, told in self.ending():
                if code:
                    with self.subTest(code=code):
                        ending.watch(threading.Event())
                        self.assertEqual(told, [code])

    def child(self, does):
        """A program that has done this. It ends with 4 once its input is closed."""
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", "import pathlib, sys, threading\n"
             "from jobos.client.recorder import shared\n"
             f"{does}\nprint(flush=True)\nsys.stdin.read()\nsys.exit(4)"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env=helper_environment(dict(os.environ)))
        for end in (child.wait, child.stdout.close, child.stdin.close):
            self.addCleanup(end)
        self.assertEqual(child.stdout.readline(), b"\n")
        return child

    @unittest.skipUnless(sys.platform == "linux", "a feeder says it so on Linux alone")
    def test_the_name_of_the_process_says_it_until_the_exit_code_does(self):
        for code in (shared.LOCKED, shared.PAUSED):
            with self.subTest(code=code):
                child = self.child(f"one = threading.Thread(target=shared.tell, args=({code},))\n"
                                   "one.start()\none.join()")
                self.assertEqual((shared.said(child), child.poll()), (code, None))
                # The number of a program that has ended can be that of another one by now.
                for ended in (0, 3):
                    other = mock.Mock(pid=child.pid, **{"poll.return_value": ended})
                    self.assertEqual(shared.said(other), ended)
                with mock.patch.object(shared.sys, "platform", "darwin"):
                    self.assertIsNone(shared.said(child))
                child.stdin.close()
                child.wait(60)
                self.assertEqual(shared.said(child), 4)

    @unittest.skipUnless(sys.platform == "linux", "a feeder says it so on Linux alone")
    def test_a_feeder_that_has_looked_and_goes_on_says_that_too(self):
        child = self.child("")
        self.assertEqual((shared.told(child), shared.said(child)), (None, None))
        child = self.child("shared.tell(0)")
        self.assertEqual((shared.told(child), shared.said(child)), (0, None))

    @unittest.skipUnless(sys.platform == "linux", "a feeder says it so on Linux alone")
    def test_any_other_name_says_nothing(self):
        for name in (b"jobos-locked2", b"a-jobos-locked", b"jobos-lock", b"\xff\xfe", b""):
            with self.subTest(name=name):
                child = self.child(f"pathlib.Path('/proc/self/comm').write_bytes({name!r})")
                self.assertIsNone(shared.said(child))

    def test_without_a_name_the_exit_code_says_it(self):
        for code in (None, 0, shared.LOCKED):
            nobody = mock.Mock(pid=2 ** 22 + 7, **{"poll.return_value": code})
            self.assertEqual(shared.said(nobody), code)
        with mock.patch.object(shared.Path, "write_bytes", side_effect=PermissionError):
            shared.tell(shared.LOCKED)


class TheLog(unittest.TestCase):
    def test_a_row_of_a_feeder_has_the_time_as_one_of_the_supervisor_has_it(self):
        """What a feeder prints goes into the recorder's log as it is."""
        by_a_feeder, by_the_supervisor = io.StringIO(), io.StringIO()
        with mock.patch.object(time, "gmtime", lambda: (2026, 3, 14, 10, 15, 0, 5, 73, 0)), \
                contextlib.redirect_stderr(by_a_feeder):
            shared.say("the screen is out of reach:", "no device")
            supervisor.log(by_the_supervisor, "the screen is out of reach: no device")
        self.assertEqual(by_a_feeder.getvalue(),
                         "2026-03-14T10:15:00Z the screen is out of reach: no device\n")
        self.assertEqual(by_a_feeder.getvalue(), by_the_supervisor.getvalue())


class Writer:
    """What a capture module uses of one of the supervisor's writers."""

    def __init__(self, name):
        self.name = name
        self.proc = self.feeder = None
        self.stopped = 0

    def start(self):
        self.proc, self.feeder = object(), object()

    def stop(self, others=()):
        for writer in (self, *others):
            writer.stopped += 1
            writer.proc = writer.feeder = None


class Simple(shared.Capture):
    """A system that answers what the test tells it to."""

    kind = "simple"
    at_screen, locked, needs = True, False, "recording"

    def login(self):
        return self.at_screen, self.locked

    def ready(self):
        return self.needs

    def screen(self):
        return "640x480"


class WithCapture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paired, self.paused = self.root / "paired", self.root / "paused"
        self.paired.touch()
        self.cfg = {"state_dir": str(self.root / "state"), "pause_path": str(self.paused),
                    "bound_path": str(self.paired)}
        self.video, self.audio = self.writers = Writer("video"), Writer("audio")
        self.capture = Simple(self.cfg, self.writers, None)

    def look(self):
        """One pass of the supervisor: the gate, and writers that run while it is open."""
        screen = self.capture.signal(None)
        if screen:
            for writer in self.writers:
                writer.start()
        return screen

    def running(self):
        return [bool(writer.proc and writer.feeder) for writer in self.writers]


class Gate(WithCapture):
    def test_recording_runs_while_nothing_stands_against_it(self):
        self.assertEqual((self.look(), self.capture.gate), ("640x480", "recording"))
        self.assertEqual((self.look(), self.running()), ("640x480", [True, True]))
        self.assertEqual((self.video.stopped, self.audio.stopped), (0, 0))

    def test_lock_pause_and_unpairing_stop_both_writers(self):
        for gate, enter, leave in (
                ("locked", lambda: setattr(self.capture, "locked", True),
                 lambda: setattr(self.capture, "locked", False)),
                ("paused", self.paused.touch, self.paused.unlink),
                ("unbound", self.paired.unlink, self.paired.touch)):
            with self.subTest(gate):
                self.assertEqual(self.look(), "640x480")
                enter()
                self.assertEqual((self.look(), self.capture.gate, self.running()),
                                 ("", gate, [False, False]))
                leave()
                self.assertEqual((self.look(), self.capture.gate), ("640x480", "recording"))

    def test_they_end_both_in_the_same_time(self):
        """An encoder can take a while to close its film, and the sound does not go on meanwhile."""
        ended = []
        for gate, enter, leave in (
                ("paused", self.paused.touch, self.paused.unlink),
                ("locked", lambda: setattr(self.capture, "locked", True), lambda: None)):
            self.look()
            enter()
            ended.clear()
            with mock.patch.object(Writer, "stop", lambda writer, others=(): ended.append(
                    [one.name for one in (writer, *others)])):
                self.look()
            self.assertEqual((self.capture.gate, ended), (gate, [["video", "audio"]]))
            leave()

    def test_nobody_at_the_screen_is_no_session(self):
        self.look()
        self.capture.at_screen = False
        self.assertEqual((self.look(), self.capture.gate, self.running()),
                         ("", "no_session", [False, False]))
        self.assertEqual(self.capture.report([])["session_type"], "none")

    def test_a_module_that_says_nothing_of_it_has_seen_neither_a_change_nor_a_lock(self):
        """A yes to the second would end the sound at each change of files that takes a moment."""
        self.assertEqual((self.capture.changed(), self.capture.is_locked()), (False, False))

    def test_what_the_system_still_lacks_is_the_gate(self):
        self.capture.needs = "consent_needed"
        self.assertEqual((self.look(), self.capture.gate), ("", "consent_needed"))

    def test_the_gate_names_the_first_thing_that_stands_against_recording(self):
        self.capture.at_screen, self.capture.locked = False, True
        self.paused.touch()
        self.paired.unlink()
        gates = []
        for lift in (self.paired.touch, lambda: setattr(self.capture, "at_screen", True),
                     self.paused.unlink, lambda: setattr(self.capture, "locked", False)):
            self.look()
            gates.append(self.capture.gate)
            lift()
        self.assertEqual(gates, ["unbound", "no_session", "paused", "locked"])
        self.assertEqual(self.look(), "640x480")

    def test_a_writer_with_one_process_left_is_stopped_and_an_idle_one_left_alone(self):
        self.video.feeder = object()
        self.paused.touch()
        self.look()
        self.assertEqual((self.video.stopped, self.video.feeder, self.audio.stopped),
                         (1, None, 0))

    def test_settings_without_a_pairing_file_do_not_ask_for_one(self):
        del self.cfg["bound_path"]
        self.paired.unlink()
        self.assertEqual(self.look(), "640x480")


class Status(WithCapture):
    def test_the_report_names_the_session_and_the_gate(self):
        self.look()
        report = self.capture.report([])
        self.assertLessEqual(abs(report.pop("updated_at") - time.time()), 60)
        self.assertEqual(report, {"session_type": "simple", "seat": True, "gate": "recording",
                                  "consent": "not_needed", "last_picture_at": None,
                                  "error": ""})

    def test_the_last_picture_is_the_newest_video_segment_if_it_holds_any(self):
        segments = [("v-20260314T101500.mkv", 5000, 1000.0)]
        self.assertEqual(self.capture.report(segments)["last_picture_at"], 1000.0)
        segments.append(("v-20260314T102000.mkv", 0, 1300.0))
        self.assertEqual(self.capture.report(segments)["last_picture_at"], 1000.0)
        segments[-1] = ("v-20260314T102000.mkv", 700, 1302.0)
        self.assertEqual(self.capture.report(segments)["last_picture_at"], 1302.0)
        self.assertEqual(self.capture.report([])["last_picture_at"], 1302.0)

    def test_the_status_file_holds_the_report_and_tells_the_next_start_the_last_picture(self):
        self.look()
        report = self.capture.report([("v-20260314T101500.mkv", 5000, 1000.0)])
        self.capture.write_status(report)
        self.assertEqual(shared.read(self.capture.status), report)
        self.assertEqual(sorted(p.name for p in self.capture.status.parent.iterdir()),
                         ["capture.json"])
        again = Simple(self.cfg, self.writers, None)
        self.assertEqual(again.report([])["last_picture_at"], 1000.0)

    def test_a_status_file_that_cannot_be_written_does_not_stop_the_recorder(self):
        in_the_way = self.root / "file"
        in_the_way.touch()
        self.capture.status = in_the_way / "capture.json"
        self.capture.write_status(self.capture.report([]))
        with self.assertRaises(OSError):
            shared.save(self.capture.status, {})

    def test_reading_gives_nothing_for_a_missing_broken_or_other_file(self):
        self.assertEqual(shared.read(self.root / "absent.json"), {})
        for content in (b"{not json", b"[1, 2]", b"\xff\xfe"):
            (self.root / "value.json").write_bytes(content)
            self.assertEqual(shared.read(self.root / "value.json"), {})
        self.assertEqual(shared.read(self.root), {})

    def test_the_sound_is_one_stereo_stream_split_into_the_two_sides(self):
        inputs = self.capture.audio_inputs()
        self.assertEqual(inputs[:8], ["-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "-"])
        for side in self.capture.audio_maps:
            self.assertIn(side, inputs[-1])
        self.assertEqual((self.capture.audio_maps, self.capture.lasting),
                         (("[far]", "[near]"), ()))

    def test_the_input_of_a_sound_that_lasts_is_studied_as_little_as_can_be(self):
        """ffmpeg names the first file of a writer that lasts when it opens it, and an ffmpeg
        that studies its input first opens it seconds after the sound began."""
        self.capture.lasting = ("video", "audio")
        inputs = self.capture.audio_inputs()
        self.assertEqual(inputs[:4], ["-analyzeduration", "0", "-probesize", "32"])
        self.assertEqual(inputs[4:12], ["-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "-"])
        self.assertIn("[far]", inputs[-1])
        self.capture.lasting = ("video",)
        self.assertEqual(self.capture.audio_inputs(), inputs[4:])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_ffmpeg_takes_those_words_and_loses_no_sample_for_them(self):
        frames = shared.RATE // 2
        stereo = array.array("h", range(-frames, frames))
        self.capture.lasting = ("audio",)
        target = self.root / "sound.mkv"
        far, near = self.capture.audio_maps
        quiet = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin"]
        made = subprocess.run(
            [*quiet, "-y", *self.capture.audio_inputs(), "-map", far, "-map", near,
             "-c:a", "pcm_s16le", "-f", "matroska", str(target)],
            input=stereo.tobytes(), capture_output=True, timeout=60)
        self.assertEqual((made.returncode, made.stderr), (0, b""))
        sides = [array.array("h", subprocess.run(
            [*quiet, "-i", str(target), "-map", f"0:a:{stream}", "-f", "s16le", "-"],
            capture_output=True, timeout=60).stdout) for stream in (0, 1)]
        self.assertEqual(sides, [stereo[0::2], stereo[1::2]])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_ffmpeg_puts_the_left_channel_on_the_far_side_and_the_right_on_the_near(self):
        frames = shared.RATE // 2
        stereo = array.array("h", bytes(4 * frames))
        # What the computer plays is a tone; the microphone hears nothing.
        stereo[0::2] = array.array("h", [8000 if n // 24 % 2 else -8000 for n in range(frames)])
        target = self.root / "sound.mkv"
        far, near = self.capture.audio_maps
        quiet = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin"]
        made = subprocess.run(
            [*quiet, "-y", *self.capture.audio_inputs(), "-map", far, "-map", near,
             "-c:a", "pcm_s16le", "-f", "matroska", str(target)],
            input=stereo.tobytes(), capture_output=True, timeout=60)
        self.assertEqual((made.returncode, made.stderr), (0, b""))
        sides = [array.array("h", subprocess.run(
            [*quiet, "-i", str(target), "-map", f"0:a:{stream}", "-f", "s16le", "-"],
            capture_output=True, timeout=60).stdout) for stream in (0, 1)]
        self.assertEqual([len(side) for side in sides], [frames, frames])
        self.assertGreater(max(sides[0]), 7000)
        self.assertEqual(set(sides[1]), {0})


if __name__ == "__main__":
    unittest.main()
