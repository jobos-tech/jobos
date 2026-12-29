"""The feeders' loops and the gate, as far as any system can run them.

The loops run for real: the sound against a clock that the test moves, the screen against small
programs that stand in for one that grabs the screen.
"""

import array
import contextlib
import io
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import shared

FFMPEG = shutil.which("ffmpeg")

SIZE = 64 * 48 * 3 // 2
"""The bytes of one picture in these tests: 64 by 48 pixels as NV12."""


class Clock:
    """Time that passes only while the code under test sleeps. `step` runs after each sleep."""

    def __init__(self, step=lambda clock: None):
        self.now, self.step = 0.0, step

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.step(self)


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

    def test_it_ends_when_the_computer_slept(self):
        def sleep_through(clock):
            self.assertLess(clock.now, 4000, "the stream went on after the sleep")
            if 2 < clock.now < 3:
                clock.now += 3600
        clock = Clock(sleep_through)
        out = io.BytesIO()
        shared.interleave([Device(1), Device(2)], out, clock, clock.sleep)
        self.assertLess(len(out.getvalue()), 3 * shared.RATE * 4)

    def test_it_follows_the_default_device_every_two_seconds(self):
        far, near = Device(1), Device(2)
        self.mix(far, near, 10)
        self.assertIn(far.followed, (5, 6))
        self.assertEqual(far.followed, near.followed)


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

    def test_a_picture_in_hand_is_not_written_over_by_the_next(self):
        """The feeder can still be writing it to an encoder that is slow to take it."""
        grabber = shared.Grabber(GRAYS, SIZE)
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
        self.assertEqual(self.said.getvalue(), "stopped by the person\n")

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
        self.assertEqual(self.said.getvalue(),
                         "the screen is out of reach: no device for this screen\n")

    def test_a_strict_feeder_ends_at_once_when_its_grabber_cannot_begin(self):
        clock, out = Clock(), io.BytesIO()
        with mock.patch.object(shared, "Grabber", wraps=shared.Grabber) as made:
            code = self.feed(NO_DEVICE, SIZE, out, strict=True, clock=clock, sleep=clock.sleep)
        self.assertEqual(code, shared.CANNOT_GRAB)
        # A status of its own, which no feeder ends with for another reason.
        self.assertNotIn(shared.CANNOT_GRAB, (0, 1, 2, shared.NO_PICTURE))
        # At once: the program was not started again, and nothing was waited for.
        self.assertEqual((made.call_count, clock.now, out.getvalue()), (1, 0.0, b""))
        self.assertEqual(self.said.getvalue(),
                         "the screen is out of reach: no device for this screen\n")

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
        self.assertEqual(self.said.getvalue(), "the screen is out of reach: lost the screen\n")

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


class Writer:
    """What a capture module uses of one of the supervisor's writers."""

    def __init__(self, name):
        self.name = name
        self.proc = self.feeder = None
        self.stopped = 0

    def start(self):
        self.proc, self.feeder = object(), object()

    def stop(self):
        self.stopped += 1
        self.proc = self.feeder = None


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

    def test_nobody_at_the_screen_is_no_session(self):
        self.look()
        self.capture.at_screen = False
        self.assertEqual((self.look(), self.capture.gate, self.running()),
                         ("", "no_session", [False, False]))
        self.assertEqual(self.capture.report([])["session_type"], "none")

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
