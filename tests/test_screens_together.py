"""Several grabbing programs whose pictures are put into one (`shared.Together`), and the screen
feeder that reads it. No screen is read: the programs are the test's."""

import functools
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from unittest import mock

from jobos.client.recorder import front, shared, windows
from jobos.client.recorder.shared import Part, Together
from tests.test_recorder_shared import rows

BLACK, WHOLE = 16, (8, 4)
LEFT, RIGHT = Part(["left"], (0, 0, 4, 4)), Part(["right"], (4, 0, 4, 2))
"""Two screens beside each other in a picture of 8 by 4. The second one is lower, so 4 by 2 pixels
of the whole are left over."""


def picture(value, part=LEFT, color=128):
    """The picture that a program writes of one screen: one light and one color."""
    _, _, width, height = part.place
    return bytes([value]) * (width * height) + bytes([color]) * (width * height // 2)


def whole(left, right=None, colors=(128, 128)):
    """The picture of both, as rows of light and rows of color. Without a second one its place is
    black."""
    a, b = left, BLACK if right is None else right
    rows = [[a] * 4 + [b] * 4] * 2 + [[a] * 4 + [BLACK] * 4] * 2
    c, d = colors
    return bytes(sum(rows, []) + [c] * 4 + [d] * 4 + [c] * 4 + [128] * 4)


class Program:
    """Stands in for `Grabber`: a program that writes and ends when the test says so."""

    made = []

    def __init__(self, command, size, changed=None):
        self.command, self.size, self.changed = command, size, changed
        self.picture, self.count, self.ended, self.closed = None, 0, False, False
        Program.made.append(self)

    def writes(self, picture):
        assert len(picture) == self.size, (len(picture), self.size)
        with self.changed:
            self.picture, self.count = picture, self.count + 1
            self.changed.notify()

    def ends(self):
        with self.changed:
            self.ended = True
            self.changed.notify()

    def why(self):
        return f"{self.command[0]} has no device"

    def close(self):
        self.closed = True


class Case(unittest.TestCase):
    def setUp(self):
        self.now, self.still = 100.0, None
        Program.made = []
        self.enterContext(mock.patch.object(shared, "Grabber", Program))
        self.said = io.StringIO()
        self.enterContext(redirect_stderr(self.said))

    def begin(self, *parts, still=False, pause=0.0, **more):
        """With `still`, the program that takes one picture of all screens writes `self.still`. Its
        thread is not started: `asks` does what that does."""
        with mock.patch.object(shared.threading, "Thread"):
            self.both = Together(parts or (LEFT, RIGHT), WHOLE, ["still"] if still else None,
                                 pause, lambda: self.now, **more)
        self.addCleanup(self.both.close)
        return Program.made[-2:]

    def newest(self, seen=None):
        """What is handed over now, without a wait: the picture as it is at this moment, and
        its number."""
        found, count = self.both.newest(self.both.count if seen is None else seen, 0)
        return found and bytes(found), count

    def asks(self):
        with mock.patch.object(shared, "one_picture", return_value=self.still) as asked:
            self.both.ask()
        return asked.call_count


class Putting(Case):
    def test_each_screen_is_in_its_place_and_the_rest_is_black(self):
        left, right = self.begin()
        left.writes(picture(50, color=90)), right.writes(picture(200, RIGHT, color=160))
        self.assertEqual(self.newest(), (whole(50, 200, (90, 160)), 1))

    def test_one_below_the_other(self):
        above, below = Part(["a"], (0, 0, 8, 2)), Part(["b"], (0, 2, 4, 2))
        first, second = self.begin(above, below)
        first.writes(picture(50, above, 90)), second.writes(picture(200, below, 160))
        found, _ = self.newest()
        self.assertEqual(found, bytes([50] * 16 + ([200] * 4 + [BLACK] * 4) * 2
                                      + [90] * 8 + [160] * 4 + [128] * 4))

    def test_nothing_is_handed_over_until_both_have_a_picture(self):
        left, right = self.begin()
        self.assertEqual(self.newest(), (None, 0))
        left.writes(picture(50))
        self.assertEqual(self.newest(), (None, 0))
        right.writes(picture(200, RIGHT))
        self.assertEqual(self.newest(), (whole(50, 200), 1))

    def test_a_new_picture_of_one_makes_a_new_whole(self):
        left, right = self.begin()
        left.writes(picture(50)), right.writes(picture(200, RIGHT)), self.newest()
        self.assertEqual(self.newest(), (whole(50, 200), 1), "nothing is new")
        right.writes(picture(201, RIGHT))
        self.assertEqual(self.newest(), (whole(50, 201), 2))
        left.writes(picture(51)), left.writes(picture(52)), right.writes(picture(202, RIGHT))
        self.assertEqual(self.newest(), (whole(52, 202), 3), "the newest of each")

    def test_it_waits_until_one_of_them_writes(self):
        left, right = self.begin()
        left.writes(picture(50)), right.writes(picture(200, RIGHT)), self.newest()
        later = threading.Timer(0.05, right.writes, [picture(9, RIGHT)])
        later.start()
        began = time.monotonic()
        found, count = self.both.newest(1, 60)
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual((bytes(found), count), (whole(50, 9), 2))
        later.join()

    def test_what_two_screens_write_within_a_moment_is_one_picture(self):
        """Otherwise two screens that both change would make twice the pictures of one."""
        left, right = self.begin(pause=0.2)
        left.writes(picture(50)), right.writes(picture(200, RIGHT)), self.newest()
        right.writes(picture(201, RIGHT))
        later = threading.Timer(0.02, left.writes, [picture(51)])
        later.start()
        self.assertEqual(self.newest(), (whole(51, 201), 2))
        later.join()
        self.now += 0.2
        right.writes(picture(202, RIGHT))
        later = threading.Timer(0.1, left.writes, [picture(52)])
        later.start()
        self.assertEqual(self.newest(), (whole(51, 202), 3), "nothing waits after the moment")
        later.join()

    def test_the_place_of_a_screen_without_a_picture_is_black_after_a_while(self):
        left, right = self.begin()
        left.writes(picture(50))
        self.now += shared.WHOLE_SECONDS - 0.1
        self.assertEqual(self.newest(), (None, 0))
        self.now += 0.1
        self.assertEqual(self.newest(), (whole(50), 1))
        self.assertEqual(self.newest(), (whole(50), 1))
        right.writes(picture(200, RIGHT))
        self.assertEqual(self.newest(), (whole(50, 200), 2))

    def test_how_long_the_first_picture_waits_can_be_said(self):
        left, _ = self.begin(patience=65)
        left.writes(picture(50))
        self.now += 64.9
        self.assertEqual(self.newest(), (None, 0))
        self.now += 0.1
        self.assertEqual(self.newest(), (whole(50), 1))

    def test_without_any_picture_there_is_none_however_long_it_takes(self):
        self.begin()
        self.now += 99
        self.assertEqual(self.newest(), (None, 0))


class Silent(Case):
    """A program that hands over changes alone says nothing before a still screen. The picture of
    that comes from the program that takes one of all screens."""

    def test_its_place_comes_from_the_picture_of_all_screens(self):
        left, right = self.begin(still=True)
        left.writes(picture(50)), self.newest()
        self.still = whole(49, 200, (90, 160))
        self.now += shared.FIRST_SECONDS - 0.1
        self.assertEqual(self.asks(), 0)
        self.now += 0.1
        self.assertEqual(self.asks(), 1)
        with mock.patch.object(self.both.changed, "wait", side_effect=AssertionError):
            self.assertEqual(self.newest(), (whole(50, 200, (128, 160)), 1),
                             "the other one has its own")
        right.writes(picture(201, RIGHT))
        self.assertEqual(self.newest(), (whole(50, 201), 2))
        self.now += 999
        self.assertEqual(self.asks(), 0, "nobody is silent")

    def test_a_picture_of_its_own_that_comes_meanwhile_counts(self):
        left, right = self.begin(still=True)
        self.now += shared.FIRST_SECONDS

        def one_picture(*_):
            right.writes(picture(201, RIGHT))
            return whole(49, 200)
        with mock.patch.object(shared, "one_picture", one_picture):
            self.both.ask()
        self.assertEqual(self.newest(), (whole(49, 201), 1))

    def test_a_picture_of_its_own_that_comes_after_the_look_counts(self):
        left, right = self.begin(still=True)
        left.writes(picture(50))
        self.now += shared.FIRST_SECONDS
        self.still = whole(49, 200)
        self.asks()
        right.writes(picture(201, RIGHT))
        self.assertEqual(self.newest(), (whole(50, 201), 1))
        self.assertEqual(self.newest(), (whole(50, 201), 1), "the look does not come after it")

    def test_a_program_that_writes_during_a_look_has_missed_nothing(self):
        _, right = self.begin(still=True)
        self.now += shared.FIRST_SECONDS
        self.still = whole(49, 200)
        self.asks()
        self.now += shared.AGAIN_SECONDS

        def one_picture(*_):
            right.writes(picture(90, RIGHT))
            return whole(49, 90)
        with mock.patch.object(shared, "one_picture", one_picture):
            self.both.ask()
        self.assertIsNone(self.both.over)

    def test_it_is_asked_again_ever_more_seldom(self):
        self.begin(still=True)
        self.still, asked = whole(49, 200), []
        for second in range(200):
            if self.asks():
                asked.append(second)
            self.now += 1
        first, again = int(shared.FIRST_SECONDS), int(shared.AGAIN_SECONDS)
        self.assertEqual(asked, [first, first + again, first + 3 * again, first + 7 * again,
                                 first + 15 * again])

    def test_a_program_that_misses_a_change_is_found_out(self):
        left, right = self.begin(still=True)
        for value, over in ((200, None), (200, None), (90, shared.NO_PICTURE)):
            left.writes(picture(value))     # that one may change
            self.still = whole(49, value)
            self.now += 40
            self.assertEqual(self.asks(), 1)
            self.assertEqual(self.both.over, over)

    def test_a_program_that_has_ended_is_not_silent(self):
        """Otherwise a computer without Desktop Duplication would be recorded that way, one picture
        in ten seconds."""
        _, right = self.begin(still=True)
        right.ends()
        self.newest()
        self.now += shared.FIRST_SECONDS
        self.still = whole(49, 200)
        self.asks()
        self.assertIsNone(self.newest()[0])

    def test_no_picture_of_all_screens_changes_nothing(self):
        left, _ = self.begin(still=True)
        left.writes(picture(50))
        self.now += shared.FIRST_SECONDS
        self.assertEqual((self.asks(), self.newest()), (1, (None, 0)))

    def test_the_looks_have_a_thread_that_ends(self):
        with mock.patch.object(shared, "FIRST_SECONDS", 0.0), \
                mock.patch.object(shared, "one_picture", return_value=whole(49, 200)):
            both = Together((LEFT, RIGHT), WHOLE, ["still"])
            found, count = both.newest(0, 30)
            self.assertEqual((bytes(found), count), (whole(49, 200), 1))
            both.close()
        self.assertFalse(both.asker.is_alive())


class Ending(Case):
    def running(self):
        left, right = self.begin()
        left.writes(picture(50)), right.writes(picture(200, RIGHT)), self.newest()
        return left, right

    def test_one_that_ends_is_started_again_while_the_other_goes_on(self):
        left, right = self.running()
        right.ends()
        left.writes(picture(51))
        self.assertEqual(self.newest(), (whole(51, 200), 2), "its last picture stays")
        self.assertEqual((self.both.ended, len(Program.made)), (False, 2))
        self.now += 0.5
        self.newest()
        self.assertTrue(right.closed)
        *_, again = Program.made
        self.assertEqual((again.command, again.size, len(Program.made)), (["right"], 12, 3))
        again.writes(picture(210, RIGHT))
        self.assertEqual(self.newest(), (whole(51, 210), 3))
        self.now += 99
        self.newest()
        self.assertEqual((self.both.over, len(Program.made)), (None, 3))
        self.assertEqual(rows(self.said), ["a screen is out of reach: right has no device"])

    def fails(self, seconds, running=()):
        """Let the second screen's program end a tenth of a second after each start, for so many
        seconds."""
        starts, last = 0, Program.made[-1]
        for _ in range(int(seconds * 10)):
            if Program.made[-1] is last and not last.ended:
                last.ends()
                starts += 1
            last = Program.made[-1]
            for one in running:
                one.writes(picture(60))
            self.newest()
            self.now += 0.1
        return starts

    def test_one_that_cannot_go_on_ends_the_feeder_after_a_while(self):
        left, right = self.running()
        starts = self.fails(shared.UNABLE_SECONDS, [left])
        self.assertTrue(4 <= starts <= 8, starts)
        self.assertIsNone(self.both.over)
        self.now += 0.1
        self.newest()
        self.assertEqual((self.both.over, self.both.ended), (shared.CANNOT_GRAB, False))
        self.assertEqual(self.both.why(), "right has no device")
        self.assertEqual(self.said.getvalue().count("out of reach"), 1)

    def test_one_that_runs_again_has_all_the_time_anew(self):
        """Also where its screen is still, so that no picture comes."""
        left, right = self.running()
        self.fails(shared.UNABLE_SECONDS - 3)
        self.now += 2.5
        self.newest()                               # it is started, and goes on this time
        self.assertFalse(Program.made[-1].ended)
        self.now += shared.RUNS_SECONDS
        self.newest()
        self.now += 60
        self.newest()
        self.assertIsNone(self.both.over)
        self.fails(shared.UNABLE_SECONDS - 1)
        self.assertIsNone(self.both.over)

    def test_all_that_end_are_one_program_that_has_ended(self):
        """Another desktop is in front. The feeder begins both anew, as it does with one."""
        left, right = self.running()
        right.ends()
        self.newest()
        self.now += 0.5
        self.newest()                               # the right one is started again, in vain
        Program.made[-1].ends(), left.ends()
        self.newest()
        self.assertTrue(self.both.ended)
        self.now += shared.UNABLE_SECONDS + 5
        self.newest()
        self.assertEqual((self.both.over, len(Program.made)), (None, 3))
        self.assertIn(self.both.why(), ("left has no device", "right has no device"))

    def test_the_end_closes_every_program(self):
        programs = self.running()
        self.both.close()
        self.assertEqual([one.closed for one in programs], [True, True])


class Pictures:
    """The encoder's end of the pipe: what is written, until `count` pictures are there or the one
    that is `awaited`."""

    def __init__(self, count, awaited=None):
        self.got, self.count, self.awaited = [], count, awaited

    def write(self, data):
        self.got.append(bytes(data))

    def flush(self):
        if len(self.got) >= self.count or self.got[-1] == self.awaited:
            raise BrokenPipeError


class Judge:
    """A window that is left out is seen by some of the judge's looks."""

    def __init__(self, seen):
        self.seen, self.seen_at, self.looks = list(seen), float("-inf"), 0

    def allows(self, taken):
        self.looks += 1
        if self.seen and self.seen.pop(0):
            self.seen_at = time.monotonic()
        return taken >= self.seen_at

    def gone(self):
        return not any(self.seen)

    def missed(self, _since):
        return False

    def holds(self):
        return False

    def wait(self):
        return 0.01


class Fed(Case):
    """The feeder with several programs in the place of one."""

    def feed(self, out, write, **options):
        """Run the feeder. `write` gets the programs of each start as soon as there are two new
        ones, in a thread of the test."""
        done = threading.Event()

        def writes():
            served = 0
            while not done.wait(0.005):
                if len(Program.made) >= served + 2:
                    write(*Program.made[served:served + 2], served // 2)
                    served += 2
        thread, limit = threading.Thread(target=writes), time.monotonic() + 20
        thread.start()
        try:
            return shared.feed_screen(lambda: Together((LEFT, RIGHT), WHOLE), 48, out,
                                      same_screen=lambda: time.monotonic() < limit,
                                      sleep=lambda _seconds: None, **options)
        finally:
            done.set()
            thread.join()

    def test_the_pictures_of_both_reach_the_encoder_as_one(self):
        out = Pictures(1)

        def write(left, right, _start):
            left.writes(picture(50)), right.writes(picture(200, RIGHT))
        self.assertEqual(self.feed(out, write), 0)
        self.assertEqual(out.got, [whole(50, 200)])
        self.assertTrue(all(one.closed for one in Program.made))

    def test_a_first_feeder_gives_up_at_once_where_none_can_begin(self):
        code = self.feed(Pictures(1), lambda left, right, _start: (left.ends(), right.ends()),
                         strict=True)
        self.assertEqual((code, len(Program.made)), (shared.CANNOT_GRAB, 2))
        self.assertIn("has no device", self.said.getvalue())

    def test_also_where_a_still_screen_was_shown_from_the_other_way(self):
        """On a slow computer the programs take longer to fail than the look at all screens."""
        def write(left, right, _start):
            left.ends(), right.ends()
        both = []

        def begin():
            both.append(Together((LEFT, RIGHT), WHOLE, ["still"]))
            return both[-1]
        out, limit = Pictures(99), time.monotonic() + 20
        out.flush = lambda: write(*Program.made[-2:], 0)        # once a picture was written
        with mock.patch.object(shared, "FIRST_SECONDS", 0.0), \
                mock.patch.object(shared, "one_picture", return_value=whole(49, 200)):
            code = shared.feed_screen(begin, 48, out, sleep=lambda _seconds: None, strict=True,
                                      same_screen=lambda: time.monotonic() < limit)
        self.assertEqual((code, len(both)), (shared.CANNOT_GRAB, 1))
        self.assertEqual(set(out.got), {whole(49, 200)})

    def test_a_screen_that_cannot_go_on_ends_it_although_the_other_does(self):
        def write(left, right, _start):
            left.writes(picture(50)), right.writes(picture(200, RIGHT)), right.ends()
        with mock.patch.object(shared, "UNABLE_SECONDS", 0.0):
            self.assertEqual(self.feed(Pictures(10 ** 6), write), shared.CANNOT_GRAB)
        self.assertEqual(rows(self.said)[-1], "the screen is out of reach: right has no device")

    def test_no_picture_is_written_once_the_screens_stand_elsewhere(self):
        """The judge would look for its windows at the places of before, and see none of a screen
        that has another now. One screen is asked for its shape once a second, as ever."""
        moved, out = threading.Event(), Pictures(10 ** 6)

        def write(left, right, _start):
            left.writes(picture(50)), right.writes(picture(200, RIGHT))
            while whole(50, 200) not in out.got:
                time.sleep(0.001)
            moved.set()
            left.writes(picture(51))
        programs = threading.Thread(target=lambda: write(*self.both(), 0))
        programs.start()
        self.addCleanup(programs.join)
        self.assertEqual(shared.feed_screen(lambda: Together((LEFT, RIGHT), WHOLE), 48, out,
                                            same_screen=lambda: not moved.is_set()), 0)
        self.assertEqual(set(out.got), {whole(50, 200)})

    @staticmethod
    def both():
        """The two programs, once they are started."""
        while len(Program.made) < 2:
            time.sleep(0.001)
        return Program.made[:2]

    def test_nothing_of_before_is_shown_once_a_window_that_is_left_out_has_gone(self):
        """It was on the second screen, which is still ever since: its new program says nothing. The
        old picture of that screen can show the window, so it is not put beside a new one of the
        first."""
        plain = front.plain(*WHOLE)
        out = Pictures(2000, awaited=whole(51))         # the place of the second one is black

        def write(left, right, start):
            left.writes(picture(50 + start))
            if not start:
                right.writes(picture(200, RIGHT))
        with mock.patch.object(shared, "WHOLE_SECONDS", 0.05), \
                mock.patch.object(shared, "REPEAT_SECONDS", 0.02):
            self.assertEqual(self.feed(out, write, judge=Judge([False] * 3 + [True] * 3),
                                       plain=plain), 0)
        self.assertEqual(set(out.got), {whole(50, 200), plain, whole(51)})


class WithPrograms(unittest.TestCase):
    """The same with real processes."""

    WRITES = ("import sys, time; out = sys.stdout.buffer; value, size, pause = map(float, "
              "sys.argv[1:]); size = int(size)\n"
              "for step in range(3):\n"
              "    out.write(bytes([int(value) + step]) * size); out.flush(); time.sleep(pause)\n"
              "time.sleep(600)")

    def test_two_programs_are_read_side_by_side_and_end(self):
        parts = [Part([sys.executable, "-c", self.WRITES, str(value), str(size), pause], one.place)
                 for one, value, size, pause in ((LEFT, 50, 24, "0.02"), (RIGHT, 200, 12, "0.05"))]
        both = Together(parts, WHOLE)
        try:
            seen, found, limit = 0, None, time.monotonic() + 60
            last = whole(52, 202, (52, 202))
            while found != last and time.monotonic() < limit:
                shown, seen = both.newest(seen, 1.0)
                found = shown and bytes(shown)
            self.assertEqual(found, last)
        finally:
            both.close()
        for one in both.parts:
            self.assertIsNotNone(one.grabber.process.poll())
            self.assertFalse(one.grabber.reader.is_alive() or one.grabber.listener.is_alive())

    def test_a_program_notifies_whoever_it_is_told_to(self):
        condition = threading.Condition()
        for given, wanted in ((condition, condition), (None, mock.ANY)):
            one = shared.Grabber([sys.executable, "-c", "pass"], 4, given)
            try:
                self.assertEqual(one.changed, wanted)
            finally:
                one.close()


@unittest.skipUnless(hasattr(os, "mkfifo"), "has pipes of POSIX in the place of those of Windows")
class OneProgramForBoth(unittest.TestCase):
    """The same with one process that writes the pictures of both, each into a pipe of its own."""

    WRITES = ("import sys, time\n"
              "left, right = (open(one, 'wb', buffering=0) for one in sys.argv[1:3])\n"
              "for step in range(int(sys.argv[3])):\n"
              "    left.write(bytes([50 + step]) * 24)\n"
              "    if step < 2: right.write(bytes([200 + step]) * 12)\n"
              "    time.sleep(0.02)\n"
              "print('the screens are gone', file=sys.stderr, flush=True)\n"
              "time.sleep(float(sys.argv[4]))\n"
              "sys.exit(3)")

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.made, self.said = [], io.StringIO()
        self.enterContext(redirect_stderr(self.said))

    def pipe(self):
        """What `windows.pipe` does, with a pipe that has a name on POSIX."""
        name = os.path.join(self.tmp, str(len(self.made)))
        os.mkfifo(name)
        self.made.append(name)

        return name, lambda: open(name, "rb", buffering=0)

    def both(self, *how, program=None):
        """Two parts of one program, which writes so many pictures and lives so long after them."""
        one = shared.OneForSeveral(
            lambda pipes: [sys.executable, "-c", program or self.WRITES, *pipes, *how],
            [24, 12], self.pipe)
        parts = [part._replace(command=functools.partial(one.grabber, number))
                 for number, part in enumerate((LEFT, RIGHT))]
        both = Together(parts, WHOLE)
        self.addCleanup(both.close)
        return one, both

    def reaches(self, both, last):
        """Read until the whole picture is `last`."""
        seen, found, limit = 0, None, time.monotonic() + 60
        while found != last:
            self.assertLess(time.monotonic(), limit, found)
            shown, seen = both.newest(seen, 0.1)
            found = shown and bytes(shown)

    def test_both_are_read_and_a_silent_one_holds_up_no_other(self):
        one, both = self.both("9", "600")
        self.reaches(both, whole(58, 201, (58, 201)))
        self.assertEqual(len(self.made), 2)
        self.assertIs(both.parts[0].grabber.process, both.parts[1].grabber.process)
        both.close()
        self.assertIsNotNone(one.process.poll())
        for part in both.parts:
            self.assertFalse(part.grabber.reader.is_alive() or part.grabber.listener.is_alive())
            self.assertTrue(part.grabber.out.closed)
        self.assertTrue(one.process.stderr.closed)
        self.assertIsNone(both.parts[1].grabber.err, "the first one reads what the program says")

    def test_its_end_is_that_of_both_and_says_why(self):
        _one, both = self.both("2", "0")
        limit = time.monotonic() + 60
        while not both.ended:
            self.assertLess(time.monotonic(), limit)
            both.newest(both.count, 0.05)
        self.assertEqual([part.grabber.why() for part in both.parts], ["the screens are gone"] * 2)
        self.assertEqual(self.said.getvalue().count("out of reach: the screens are gone"), 2)

    def test_whoever_asks_again_gets_a_new_program_and_the_other_one_finds_its_own_there(self):
        one, both = self.both("9", "600")
        first, condition = one.process, both.changed
        for part in both.parts:
            part.grabber.close()
        again = [one.grabber(number, condition) for number in (1, 0)]
        self.addCleanup(lambda: [grabber.close() for grabber in again])
        self.assertIsNot(one.process, first)
        self.assertEqual({grabber.process for grabber in again}, {one.process})
        self.assertEqual(len(self.made), 4, "two pipes for each program")

    def test_what_nobody_has_taken_ends_with_its_program(self):
        """And the screen that it was for gets its pictures from the next one."""
        one, both = self.both("9", "600")
        both.parts[0].grabber.close()
        one.grabber(0, both.changed)
        left, second, limit = one.untaken[1], one.process, time.monotonic() + 60
        while not left.count:
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.01)
        second.kill(), second.wait()
        again = one.grabber(1, both.changed)
        self.assertTrue(left.out.closed)
        self.assertIsNot(one.process, second)
        self.assertIs(again.process, one.process)
        for grabber in (again, *one.untaken.values()):
            grabber.close()

    def test_a_program_that_ends_before_it_has_opened_them_is_one_that_could_not_begin(self):
        _one, both = self.both(program="import sys; sys.exit('Too many sessions')")
        limit = time.monotonic() + 60
        while not both.ended:
            self.assertLess(time.monotonic(), limit)
            both.newest(both.count, 0.05)
        self.assertEqual((both.delivered, both.count), (False, 0))
        self.assertEqual(both.why(), "Too many sessions")


@unittest.skipUnless(shutil.which("ffmpeg") and hasattr(os, "mkfifo"), "needs ffmpeg and FIFOs")
class OneFfmpegForBoth(OneProgramForBoth):
    """ffmpeg itself, with a graph of filters and an output for each: a screen that stands still
    holds up none of the others."""

    def test_both_are_read_and_a_silent_one_holds_up_no_other(self):
        def command(pipes):
            words = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
            for number, (size, rate) in enumerate((("64x48", 10), ("32x24", 0.1))):
                words += ["-filter_complex",
                          f"testsrc2=size={size}:rate={rate},realtime=limit=100,"
                          f"format=nv12[s{number}]"]
            for number, pipe in enumerate(pipes):
                words += ["-map", f"[s{number}]", *windows.RAW[False][:-1], pipe]
            return words

        library = shared.library("ffmpeg")
        if library and library < windows.ONE_FOR_ALL:
            self.skipTest("this ffmpeg runs all graphs in one thread")
        sizes = [64 * 48 * 3 // 2, 32 * 24 * 3 // 2]
        one, changed = shared.OneForSeveral(command, sizes, self.pipe), threading.Condition()
        busy, still = (one.grabber(number, changed) for number in range(2))
        try:
            limit = time.monotonic() + 60
            while busy.count < 20 or not still.count:
                self.assertLess(time.monotonic(), limit, (busy.count, still.count))
                time.sleep(0.02)
            self.assertLess(still.count, 3)
        finally:
            busy.close(), still.close()


for _name in dir(OneProgramForBoth):        # which are run in their own class
    if _name.startswith("test_") and _name not in vars(OneFfmpegForBoth):
        setattr(OneFfmpegForBoth, _name, None)


if __name__ == "__main__":
    unittest.main()
