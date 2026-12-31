"""The feeder of the screen with a judge: which pictures it writes, which it holds back, and when it
starts the grabbing program anew.

`Desk` is a screen in made-up time. A window of the list comes and goes on it, a program grabs it
and hands its pictures over late, and time passes only while the feeder waits, so that each test
knows to the hundredth of a second what was on the screen when a picture was taken. `Programs` runs
small real programs in the place of the one that grabs, and `Recording` has ffmpeg encode what the
feeder writes.
"""

import contextlib
import io
import json
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import front, shared
from jobos.server import text_engines

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
PLAIN = b"plain"
VAULT = front.Window("vault.exe", "Vault", "", (0, 0, 100, 100), True, True)


class Written:
    """One picture that the feeder wrote: when, whether it was a plain one, when it was taken, and
    whether it shows the window."""

    def __init__(self, at, data):
        self.at, self.plain = at, data == PLAIN
        self.shows, self.taken = (False, None) if self.plain else struct.unpack(">?d", data)


class Desk:
    """A screen, the program that grabs it and the encoder, in made-up time.

    `windows` are the times from which until which a window of the list is there. The screen still
    draws it for `fade` seconds after that. The program has its first picture after `startup` and
    then one every tenth of a second, and each arrives after `late(taken)` seconds, in their order.
    With `changes`, it hands over only what differs from the picture before, as Desktop Duplication
    does. The screen loses the program at each moment of `ends`. The system takes `begins(number)`
    seconds to start the program for the first time, the second and so on, and the program runs by
    then. The encoder takes `slow(at)` seconds for a picture and is gone at `until`. `gone` is what
    the judge goes by, and `asked` has the times at which a single picture was asked for.
    """

    def __init__(self, *windows, until=20.0, fade=0.3, startup=0.5, late=lambda taken: 0.15,
                 slow=lambda at: 0.0, changes=False, ends=(), begins=lambda number: 0.0,
                 apps=("vault.exe",), gone=0.5):
        self.windows, self.until, self.fade, self.startup = windows, until, fade, startup
        self.late, self.slow, self.changes, self.ends = late, slow, changes, ends
        self.begins = begins
        self.apps, self.now, self.next_look, self.judge = apps, 0.0, 0.0, None
        self.starts, self.waits, self.written, self.events = [], [], [], []
        self.gone, self.asked = gone, []
        self.failing = ()       # from when until when no look succeeds
        self.listed = {}        # what else the list has
        self.held_up = 0.0, 0.0     # from when until when this process has no turn

    # The windows.

    def there(self, moment):
        return any(come <= moment < go for come, go in self.windows)

    def shows(self, moment):
        return any(come <= moment < go + self.fade for come, go in self.windows)

    def look(self):
        self.events.append(("look", self.now))
        if self.failing and self.failing[0] <= self.now < self.failing[1]:
            raise OSError(5, "Access is denied")
        return [VAULT] if self.there(self.now) else []

    # Time.

    def clock(self):
        return self.now

    def go(self, moment):
        """Let time pass until `moment`, with the looks of the judge's own thread."""
        if moment > self.until + 60:
            raise AssertionError("nothing is written any more")
        while self.judge and self.next_look <= moment:
            self.now = max(self.now, self.next_look)
            if not self.held_up[0] < self.now < self.held_up[1]:
                self.judge.see()
            self.next_look += front.LOOK_SECONDS
        self.now = max(self.now, moment)

    def sleep(self, seconds):
        self.go(self.now + seconds)

    # The program that grabs the screen, the one that takes a single picture, and the encoder.

    def picture(self, taken):
        return struct.pack(">?d", self.shows(taken), taken)

    def program(self, _command, _size):
        self.starts.append(self.now)
        if len(self.starts) > 100:
            raise AssertionError("one program after the other is started")
        made = Program(self)
        self.sleep(self.begins(len(self.starts)))
        return made

    def one_picture(self, _command, _size):
        self.asked.append(self.now)
        self.go(self.now + 0.3)
        picture = self.picture(self.now)
        self.go(self.now + 0.2)
        return picture

    def write(self, data):
        self.events.append(("write", self.now))
        self.written.append(Written(self.now, data))
        self.go(self.now + self.slow(self.now))
        if self.now >= self.until:
            raise BrokenPipeError

    def flush(self):
        pass

    def feed(self, judged=True, **options):
        """Run the feeder on this desk to its end. Returns its exit code."""
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(shared, "Grabber", self.program), \
                mock.patch.object(shared, "one_picture", self.one_picture), \
                contextlib.redirect_stderr(io.StringIO()):
            Path(directory, "list.json").write_text(json.dumps(
                {"apps": self.apps, "titles": [], **self.listed}), encoding="utf-8")
            if judged:
                with mock.patch.object(front.threading, "Thread"):
                    self.judge = front.Judge(self.look, [(0, 0, 640, 480)], Path(directory),
                                             self.clock, gone_seconds=self.gone)
                options |= {"judge": self.judge, "plain": PLAIN}
            return shared.feed_screen(["grab"], 9, self, clock=self.clock, sleep=self.sleep,
                                      running=lambda: self.now, wall=lambda: self.now, **options)

    def pictures(self):
        return [one for one in self.written if not one.plain]

    def grays(self):
        return [one.at for one in self.written if one.plain]


class Program:
    """What `shared.Grabber` is to the feeder, for the program that grabs a `Desk`."""

    def __init__(self, desk):
        self.desk, self.arrivals, before = desk, [], None
        self.end = min((end for end in desk.ends if end > desk.now), default=float("inf"))
        begun, moment, number = desk.now + desk.startup, 0.0, 0
        while begun + number / 10 < min(desk.until + 1, self.end):
            taken = begun + number / 10
            number += 1
            shown = desk.shows(taken)
            if desk.changes and before in (None, shown):
                before = shown
                continue
            before = shown
            moment = max(moment, taken + desk.late(taken))
            if moment < self.end:
                self.arrivals.append((moment, desk.picture(taken)))
        self.process = mock.Mock(returncode=1)

    @property
    def ended(self):
        return self.desk.now >= self.end

    def newest(self, seen, wait):
        desk = self.desk
        desk.waits.append(wait)
        until = desk.now + wait
        while True:
            count = sum(moment <= desk.now for moment, _ in self.arrivals)
            if count != seen or self.ended or desk.now >= until:
                break
            desk.go(min([moment for moment, _ in self.arrivals if moment > desk.now]
                        + [until, self.end]))
        if count != seen:
            desk.events.append(("picture", desk.now))
        return self.arrivals[count - 1][1] if count else None, count

    def why(self):
        return "lost the screen"

    def close(self):
        pass


def troubles(draw, last, gone):
    """Late pictures, stalled programs and a slow encoder for a `Desk` whose last window goes at
    `last`, at times that are drawn."""
    stalls = [(draw.uniform(0, last), draw.uniform(0.5, 4)) for _ in range(3)]
    busy = [(draw.uniform(0, last), draw.uniform(0.2, 1.5)) for _ in range(3)]

    def late(taken):
        """What was taken in a stall arrives at its end."""
        return draw.uniform(0.05, 0.4) + max([begun + lasts - taken for begun, lasts in stalls
                                              if begun <= taken < begun + lasts], default=0)

    def slow(now):
        return max([begun + lasts - now for begun, lasts in busy
                    if begun <= now < begun + lasts], default=0.0)
    ends = [draw.uniform(0.5, last)] if draw.random() < 0.3 else []
    return {"until": last + 12, "fade": draw.uniform(0, gone - 0.1), "late": late, "slow": slow,
            "startup": draw.uniform(0.1, 1.2), "changes": draw.random() < 0.4, "ends": ends}


class BehindALock(unittest.TestCase):
    """The screen is locked in the sixth second. The page of a day opens at the last picture, so
    that has to be one of what the person had in front of them."""

    LOCKED = 5.0

    def feed(self, desk, **options):
        """Run the feeder on `desk`, and hold it to what is asked before each picture."""
        def locked():
            desk.events.append(("asked", desk.now))
            return desk.now >= self.LOCKED
        code = desk.feed(ended=lambda: shared.LOCKED if locked() else 0, **options)
        for number, (event, at) in enumerate(desk.events):
            if event == "write":
                self.assertIn(("asked", at), desk.events[:number])
                self.assertLess(at, self.LOCKED)
        self.assertEqual(code, shared.LOCKED)
        self.assertGreaterEqual(desk.now, self.LOCKED)
        return desk

    def test_the_film_ends_with_a_picture_from_before_it(self):
        for judged in (True, False):
            with self.subTest(judged=judged):
                desk = self.feed(Desk(), judged=judged)
                self.assertLess(desk.now, self.LOCKED + 0.2)
                self.assertGreater(desk.pictures()[-1].taken, self.LOCKED - 0.4)

    def test_a_picture_from_before_it_that_arrives_late_is_not_written_any_more(self):
        """What it shows cannot be told: the lock screen can be in it as well."""
        desk = self.feed(Desk(late=lambda taken: 0.6))
        self.assertLess(desk.now, self.LOCKED + 0.2)

    def test_the_picture_of_a_screen_at_rest_is_not_written_again(self):
        desk = self.feed(Desk(changes=True), still=["still"])
        self.assertEqual(len({one.taken for one in desk.written}), 1)
        self.assertLessEqual(desk.now, self.LOCKED + shared.REPEAT_SECONDS)

    def test_neither_is_a_plain_one(self):
        desk = self.feed(Desk((3.0, 9.0)))
        self.assertTrue(desk.grays())
        self.assertLessEqual(desk.now, self.LOCKED + shared.REPEAT_SECONDS)

    def test_a_program_that_loses_the_screen_with_the_lock_is_not_waited_for(self):
        """As ffmpeg does on Windows, where another desktop is in front with the lock."""
        desk = self.feed(Desk(ends=(self.LOCKED,)))
        self.assertLessEqual(desk.now, self.LOCKED + 2 * shared.REPEAT_SECONDS)

    def test_whatever_it_has_to_end_for_is_its_exit_code(self):
        desk = Desk()
        self.assertEqual(desk.feed(ended=lambda: shared.PAUSED if desk.now >= 5 else 0),
                         shared.PAUSED)
        self.assertLess(desk.now, 5.2)

    def test_a_feeder_that_begins_behind_the_lock_writes_nothing(self):
        with mock.patch.object(self, "LOCKED", 0.0, create=True):
            self.assertEqual(self.feed(Desk()).written, [])


class Film(unittest.TestCase):
    def shows_nothing(self, desk):
        self.assertEqual([one.taken for one in desk.written if one.shows], [])

    def test_a_picture_that_arrives_while_a_window_of_the_list_can_be_seen_is_never_written(self):
        desk = Desk((5.0, 9.0))
        self.assertEqual(desk.feed(), 0)
        self.shows_nothing(desk)
        # The window is not on the film because no picture of its time is.
        self.assertEqual([one for one in desk.pictures() if 5.0 <= one.at < 9.5], [])
        self.assertTrue(any(one.shows for one in map(
            lambda picture: Written(0, picture[1]), Program(desk).arrivals)) or desk.now > 9)

    def test_the_look_is_made_after_the_picture_has_arrived(self):
        desk = Desk((5.0, 6.0), until=8.0)
        desk.feed()
        desk.judge = None       # no more looks by the clock among the events that are read
        for number, (what, _) in enumerate(desk.events):
            if what == "write":
                before = [name for name, _ in desk.events[:number]]
                arrived = max(at for at, name in enumerate(before) if name == "picture")
                self.assertIn("look", before[arrived:])

    def test_the_picture_before_the_window_came_up_is_written(self):
        desk = Desk((5.02, 9.0))
        desk.feed()
        self.assertGreater(max(one.taken for one in desk.pictures() if one.at < 9), 4.75)
        # What is lost before the window is what was still on its way when it came.
        first_gray = desk.grays()[0]
        self.assertLess(first_gray, 5.02 + 0.1 + 0.05)

    def test_a_plain_picture_is_written_at_once_and_again_every_second(self):
        desk = Desk((5.0, 12.0))
        desk.feed()
        grays = [at for at in desk.grays() if at < 12]
        self.assertEqual(len(grays), 7)
        for one, other in zip(grays, grays[1:]):
            self.assertGreaterEqual(other - one, 1.0 - 1e-9)
            self.assertLess(other - one, 1.11)

    def test_the_file_grows_from_the_window_to_the_next_picture(self):
        """Also while the new program has no picture yet."""
        desk = Desk((5.0, 7.0), startup=4.0, until=20.0)
        desk.feed()
        times = [one.at for one in desk.written if one.at >= 4.5]
        self.assertGreater(len([at for at in desk.grays() if at > 7.5]), 2)
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), 2.0)

    def test_no_picture_that_was_taken_before_the_window_had_gone_is_written_however_late(self):
        """The program holds every picture back for five seconds."""
        desk = Desk((8.0, 9.0), late=lambda taken: 5.0, until=25.0)
        desk.feed()
        self.shows_nothing(desk)
        again = [one for one in desk.pictures() if one.at > 9]
        self.assertGreater(len(again), 20)
        self.assertGreaterEqual(min(one.taken for one in again), 9.5)

    def test_the_program_is_started_anew_once_after_each_window_and_not_before_half_a_second(self):
        """Also on a screen that stands still, where no picture arrives to tell the time."""
        for changes in (False, True):
            desk = Desk((5.0, 6.0), (10.0, 10.5), (15.0, 17.0), until=22.0, changes=changes)
            desk.feed(still=["look"] if changes else None)
            self.assertEqual(len(desk.starts), 4)
            for start, gone in zip(desk.starts[1:], (6.0, 10.5, 17.0)):
                # The first look that did not see it was at most a tenth of a second behind its end.
                self.assertGreaterEqual(start, gone + 0.5 - 1e-9)
                self.assertLess(start, gone + 0.1 + 0.5 + 0.11)

    def test_the_film_comes_back_as_soon_as_the_new_program_has_a_picture(self):
        desk = Desk((5.0, 6.0))
        desk.feed()
        back = min(one.at for one in desk.pictures() if one.at > 6)
        self.assertAlmostEqual(back, desk.starts[1] + 0.5 + 0.15, places=6)

    def test_a_screen_that_stands_still_after_the_window_has_gone_comes_back_by_itself(self):
        """The new program says nothing then, and the picture of the screen as it is takes the place
        of its first."""
        desk = Desk((5.0, 6.0), changes=True, until=30.0)
        self.assertEqual(desk.feed(still=["look"]), 0)
        self.shows_nothing(desk)
        back = [one for one in desk.pictures() if one.at > 6]
        self.assertLess(back[0].at, desk.starts[1] + shared.FIRST_SECONDS + 0.7)
        self.assertGreater(back[0].taken, 6.5)
        self.assertEqual(len(desk.starts), 2)
        # And it stands there until the end, written once a second.
        self.assertGreater(len(back), 20)

    def test_each_program_has_the_same_time_for_its_first_picture_before_one_is_asked_for(self):
        """On a screen on which nothing else changes, the last picture is as old as the window when
        that has gone: the one without the window is still on its way."""
        desk = Desk((5.0, 15.0), changes=True, late=lambda taken: 2.0, until=30.0)
        self.assertEqual(desk.feed(still=["look"]), 0)
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        for start in desk.starts:
            first = min(at for at in desk.asked if at >= start)
            self.assertGreaterEqual(first, start + shared.FIRST_SECONDS - 1e-9)

    def test_a_single_picture_counts_as_old_as_the_program_that_says_nothing(self):
        """A window came and went after the program was started and before the picture was taken. If
        that picture counted as younger, it would be written, and the program would be started anew
        at the next change of the screen, so that the change itself would be lost."""
        desk = Desk((0.2, 0.4), changes=True, fade=0.0, startup=0.6, until=12.0)
        self.assertEqual(desk.feed(still=["look"]), 0)
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        self.assertLess(desk.starts[1], 2.0)
        self.assertGreater(min(one.taken for one in desk.pictures()), desk.starts[1])
        self.assertGreater(len(desk.pictures()), 5)

    def test_a_window_that_comes_back_meanwhile_is_left_out_again(self):
        # Within the half second, before the new program has a picture, and right after it had.
        for again in (6.3, 6.8, 7.3):
            desk = Desk((5.0, 6.0), (again, 9.0), until=14.0)
            desk.feed()
            self.shows_nothing(desk)
            self.assertEqual([one.at for one in desk.pictures() if again + 0.1 < one.at < 9.5], [])
            self.assertGreater(len([one for one in desk.pictures() if one.at > 10.5]), 20)

    def test_a_window_that_came_and_went_between_two_pictures_is_known(self):
        """No picture arrives from 4.9 to 8.0, and the one that then does shows it."""
        def late(taken):
            return 0.15 if taken < 4.75 else max(0.15, 8.0 - taken)
        desk = Desk((5.0, 6.4), late=late, fade=0.0, until=12.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 8.5]), 20)

    def test_the_first_picture_of_a_feeder_beside_no_window_of_the_list_is_written(self):
        desk = Desk(until=3.0)
        desk.feed()
        self.assertAlmostEqual(desk.written[0].taken, desk.startup)
        self.assertEqual((desk.grays(), desk.starts), ([], [0.0]))

    def test_a_feeder_that_begins_beside_a_window_of_the_list_begins_with_a_plain_picture(self):
        desk = Desk((0.0, 4.0), until=8.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertTrue(desk.written[0].plain)
        # In the place of the first picture that the program had, and not before it.
        self.assertAlmostEqual(desk.written[0].at, desk.startup + 0.15)

    def test_a_window_that_went_before_the_first_picture_costs_no_second_wait_for_one(self):
        """The program that was started beside it is too old before it has said anything."""
        desk = Desk((0.0, 0.5), startup=3.0, until=8.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        self.assertLess(desk.starts[1], 1.2)

    def test_a_look_that_fails_leaves_the_film_plain(self):
        desk = Desk(until=14.0)
        desk.failing = 4.0, 8.0
        desk.feed()
        self.assertEqual([one.at for one in desk.pictures() if 4.0 <= one.at < 8.5], [])
        self.assertGreaterEqual(len([at for at in desk.grays() if 4 <= at < 8]), 4)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 9.5]), 20)

    def test_a_program_that_lost_the_screen_meanwhile_is_not_started_twice(self):
        """It ended by itself after the window had gone, and the one that takes its place is young
        enough. The picture in hand is still one of the first."""
        desk = Desk((5.0, 6.0), ends=(6.15,), until=12.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        self.assertAlmostEqual(desk.starts[1], 6.15 + 0.5, places=6)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 7.5]), 20)

    def test_the_last_picture_of_a_program_that_lost_the_screen_goes_by_that_program(self):
        """The new program was started after the window had gone, and says nothing yet. What is
        still in hand was taken before."""
        desk = Desk((5.0, 6.0), ends=(5.5,), startup=0.5, late=lambda taken: 0.15, until=14.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertEqual([one.taken for one in desk.pictures() if one.at > 5.1 and one.taken < 6.4],
                         [])

    def test_a_still_screen_comes_back_also_where_the_program_lost_it_meanwhile(self):
        """The program was started again by itself after the window had gone. It says nothing while
        nothing changes, and what is in hand is from before."""
        desk = Desk((5.0, 6.0), changes=True, ends=(6.05,), until=15.0)
        self.assertEqual(desk.feed(still=["look"]), 0)
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 6]), 5)

    def test_a_screen_that_is_lost_after_the_window_is_no_program_without_a_picture(self):
        """The feeder ends as it does for any screen that is out of reach after pictures had come,
        and the next one reads it in the same way."""
        desk = Desk((5.0, 6.0), until=90.0, ends=[6.7 + n / 10 for n in range(1000)])
        self.assertEqual(desk.feed(), 0)
        self.assertGreater(desk.now, 6.5 + shared.LOST_SECONDS)
        self.assertLess(desk.now, 6.5 + shared.LOST_SECONDS + 4)
        self.shows_nothing(desk)

    def test_a_picture_that_was_taken_while_its_program_was_being_started_is_no_later_one(self):
        """The computer takes a second to say that the program runs. By then the program has read
        a screen on which the window was there once more, for a moment."""
        desk = Desk((5.0, 6.0), (6.62, 7.0), startup=0.1, fade=0.4, until=14.0,
                    begins=lambda number: 1.0 if number == 2 else 0.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 3)
        self.assertLess(desk.starts[1], 6.62)

    def test_a_program_that_takes_long_to_start_is_no_computer_that_slept(self):
        desk = Desk((5.0, 6.0), until=20.0,
                    begins=lambda number: shared.SLEPT_SECONDS + 1 if number == 2 else 0.0)
        desk.feed()
        self.assertGreater(desk.now, 19)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 13]), 20)

    def held(self, *windows, until, held_up=(7.0, 15.0), **options):
        """A desk whose feeder has no turn from when until when, and gets no picture that was taken
        meanwhile before it has one again."""
        desk = Desk(*windows, until=until, late=lambda taken: (
            held_up[1] - taken if held_up[0] < taken < held_up[1] else 0.15), slow=lambda at: (
                held_up[1] - at if held_up[0] <= at < held_up[1] else 0.0), **options)
        desk.held_up = held_up
        if not options.get("apps", True):
            desk.listed = {"private": {}}       # nothing at all is left out
        return desk

    def test_what_was_on_the_screen_while_nobody_had_a_turn_is_never_written(self):
        """A window came and went, no look saw it, and it stands in the pictures that waited. The
        film goes on, from a program that was started after all that."""
        desk = self.held((9.0, 14.98), until=24.0)
        desk.feed()
        self.shows_nothing(desk)
        self.assertEqual(len(desk.starts), 2)
        self.assertGreaterEqual(min(one.taken for one in desk.pictures() if one.at > 15), 15)
        self.assertLess(min(one.at for one in desk.pictures() if one.at > 15), 16)
        self.assertGreater(len([one for one in desk.pictures() if one.at > 15]), 60)
        self.assertEqual(desk.grays(), [])

    def test_a_single_picture_of_a_time_without_a_look_is_not_written(self):
        """Another program takes it, which has its turns, while a window comes and goes that this
        process sees nothing of."""
        desk = self.held((1.5, 8.5), until=20.0, held_up=(1.05, 9.0), startup=2.0)

        def one_picture(command, size):
            if desk.asked:
                return Desk.one_picture(desk, command, size)
            desk.asked.append(desk.now)
            desk.go(9.0)
            return desk.picture(5.0)
        desk.one_picture = one_picture
        desk.feed(still=["look"])
        self.assertLess(desk.asked[0], 1.5)
        self.shows_nothing(desk)
        self.assertEqual((len(desk.starts), desk.grays()), (2, []))
        self.assertGreater(len(desk.pictures()), 60)

    def test_the_program_goes_on_where_looks_were_made_or_nothing_is_left_out(self):
        for held_up, apps in (((7.0, 8.9), ("vault.exe",)), ((7.0, 15.0), ())):
            with self.subTest(held_up=held_up, apps=apps):
                desk = self.held(until=24.0, held_up=held_up, apps=apps)
                desk.feed()
                self.assertEqual(len(desk.starts), 1)
                self.assertLess(min(one.at for one in desk.pictures() if one.at > held_up[1]),
                                held_up[1] + 0.2)

    def test_a_program_that_ended_while_nobody_had_a_turn_is_started_again(self):
        """Its screen was not out of reach for the time in which nobody could look for it."""
        desk = self.held(until=60.0, held_up=(7.0, 37.0), ends=(7.12,), apps=())
        self.assertEqual(desk.feed(), 0)
        self.assertGreater(desk.now, 59)
        self.assertEqual(len(desk.starts), 2)

    def test_a_program_that_is_started_anew_has_the_time_of_a_first_one(self):
        """Twenty seconds for its first picture, counted from its own start."""
        desk = Desk((5.0, 6.0), until=60.0)
        program, silent = desk.program, []

        def second_is_silent(command, size):
            made = program(command, size)
            if len(desk.starts) > 1:
                made.arrivals.clear()
                silent.append(desk.now)
            return made
        desk.program = second_is_silent
        self.assertEqual(desk.feed(), shared.NO_PICTURE)
        self.assertGreater(desk.now, silent[0] + shared.LOST_SECONDS)
        self.assertLess(desk.now, silent[0] + shared.LOST_SECONDS + 1.2)
        self.shows_nothing(desk)

    def test_whatever_the_times_are_no_picture_shows_the_window_and_the_film_comes_back(self):
        """Four hundred desks with windows, late pictures, stalled programs and a slow encoder at
        times that are drawn. A window is there for longer than two looks are apart, and the screen
        draws it nearly as long as the judge has been told: a look can be a tenth of a second old
        when it goes."""
        for seed in range(400):
            draw, gone = random.Random(seed), (0.5, 1.2)[seed % 2]
            windows, at = [], draw.uniform(0, 4)
            for _ in range(draw.randint(1, 6)):
                there = draw.choice((draw.uniform(0.11, 0.5), draw.uniform(0.5, 3)))
                windows.append((at, at + there))
                at += there + draw.choice((draw.uniform(0.02, 0.6), draw.uniform(0.6, 5)))
            last = windows[-1][1]
            desk = Desk(*windows, gone=gone, **troubles(draw, last, gone))
            with self.subTest(seed=seed):
                self.assertEqual(desk.feed(still=["look"] if desk.changes else None), 0)
                self.shows_nothing(desk)
                self.assertGreater(len([one for one in desk.pictures() if one.at > last + 6]), 3)
                # One start for each window at the most, beside the first and those after a loss.
                self.assertLessEqual(len(desk.starts), 1 + len(windows) + 2 * len(desk.ends))


FOX = {"fox.exe": {"ends": ["Fox (Private)"], "first": ["", "Fox"]}}
ORDINARY, PRIVATE = "Shelves - Fox", "Shelves - Fox (Private)"
NEVER = 99.0


class Browser(Desk):
    """A desk on which a browser opens windows, each `(come, go, says, title)`. A window has the
    title of every new one at first, and its own `says` seconds after it came."""

    def __init__(self, *opened, box=(0, 0, 100, 100), **options):
        super().__init__(*(one[:2] for one in opened), **options)
        self.opened, self.box, self.listed = opened, box, {"private": FOX}

    def look(self):
        super().look()
        return [front.Window("fox.exe", "Fox", title if self.now >= come + says else "Fox",
                             self.box, False, False, number=number,
                             new=self.now < come + front.HOLD_SECONDS)
                for number, (come, go, says, title) in enumerate(self.opened, 1)
                if come <= self.now < go]

    def showing(self, come, go, *_):
        """The pictures of the film that show this window, by the moments when they were taken."""
        return [one.taken for one in self.pictures() if come <= one.taken < go + self.fade]

    def longest_stop(self):
        """The longest time in which nothing was written, between two pictures."""
        at = [one.at for one in self.written]
        return max(other - one for one, other in zip(at, at[1:]))


class WithoutAWord(unittest.TestCase):
    """A browser's new window that is closed before anybody knows whether it is a private one."""

    def test_it_is_in_no_picture_and_no_plain_one_takes_its_place(self):
        for lives in (0.12, 0.4, 0.9):
            for late in (0.05, 0.4):
                for changes in (False, True):
                    with self.subTest(lives=lives, late=late, changes=changes):
                        desk = Browser((5.0, 5.0 + lives, NEVER, ""), changes=changes,
                                       late=lambda taken: late)
                        self.assertEqual(desk.feed(still=["look"] if changes else None), 0)
                        self.assertEqual((desk.showing(*desk.opened[0]), desk.grays()), ([], []))
                        # The last look that had it was a tenth of a second before the end of it.
                        _, anew = desk.starts
                        self.assertGreater(anew, 5.0 + lives + 0.5 - 0.11)
                        self.assertLess(anew, 5.0 + lives + 0.5 + 0.11)
                        self.assertGreater(max(one.at for one in desk.pictures()), 19)

    def test_the_film_stands_still_for_no_longer_than_after_a_window_of_the_list(self):
        """From the first look with it until the first picture of the new program."""
        desk = Browser((5.0, 5.2, NEVER, ""))
        desk.feed()
        self.assertLess(desk.longest_stop(), 0.2 + 0.5 + desk.startup + 0.15 + 0.2)

    def test_another_one_that_stays_brings_no_picture_of_it(self):
        """Whichever of the two came first, and although that one says that it is an ordinary one
        while the pictures of both are still in hand."""
        goes, stays = (5.0, 5.2, NEVER, ""), (5.05, 12.0, 0.3, ORDINARY)
        for opened in ((goes, stays), (stays, goes)):
            with self.subTest(opened):
                desk = Browser(*opened)
                desk.feed()
                self.assertEqual((desk.showing(*goes), desk.grays()), ([], []))
                self.assertEqual(len(desk.starts), 2)
                self.assertGreater(len(desk.showing(*stays)), 50)

    def test_an_ordinary_one_costs_the_time_until_it_says_so_and_no_program(self):
        desk = Browser((5.0, 12.0, 0.2, ORDINARY))
        desk.feed()
        self.assertEqual((len(desk.starts), desk.grays()), (1, []))
        self.assertLess(desk.longest_stop(), 0.2 + 0.11 + 0.11)
        self.assertLess(desk.showing(*desk.opened[0])[0], 5.2, "a picture that waited is written")

    def test_one_on_a_screen_that_is_not_recorded_stops_nothing(self):
        desk = Browser((5.0, 5.2, NEVER, ""), box=(700, 0, 100, 100))
        desk.feed()
        self.assertEqual((len(desk.starts), desk.grays()), (1, []))
        self.assertLess(desk.longest_stop(), 0.11)

    def test_a_private_one_has_the_program_started_anew_once_it_has_gone(self):
        """And not while it is there, where the film is plain and a new program is of no use."""
        desk = Browser((5.0, 9.0, 0.2, PRIVATE))
        desk.feed()
        self.assertEqual(desk.showing(*desk.opened[0]), [])
        self.assertEqual(len(desk.starts), 2)
        self.assertGreater(desk.starts[1], 9.0)

    def test_whatever_the_times_are_none_is_in_a_picture_and_the_film_comes_back(self):
        """Three hundred desks with windows that say what they are, or that go before they do, also
        two and three at a time. Each is there for longer than two looks are apart."""
        without = 0
        for seed in range(300):
            draw, gone = random.Random(seed), (0.5, 1.2)[seed % 2]
            opened, at = [], draw.uniform(0, 4)
            for _ in range(draw.randint(1, 5)):
                there = draw.choice((draw.uniform(0.11, 0.5), draw.uniform(0.5, 3)))
                opened.append((at, at + there, draw.choice((NEVER, draw.uniform(0, 0.9))),
                               draw.choice((ORDINARY, PRIVATE))))
                at += draw.choice((draw.uniform(0, 0.4), draw.uniform(0.5, 4)))
            last = max(go for _, go, *_ in opened)
            desk = Browser(*opened, gone=gone, **troubles(draw, last, gone))
            with self.subTest(seed=seed):
                self.assertEqual(desk.feed(still=["look"] if desk.changes else None), 0)
                for come, go, says, title in opened:
                    # One that says nothing for a second counts as an ordinary one from then on.
                    silent = go - come <= min(says, front.HOLD_SECONDS)
                    without += silent
                    if silent or title == PRIVATE and says < front.HOLD_SECONDS:
                        self.assertEqual(desk.showing(come, go), [], (come, go, says, title))
                self.assertGreater(len([one for one in desk.pictures() if one.at > last + 6]), 3)
                # One start for each window at the most, beside the first and those after a loss.
                self.assertLessEqual(len(desk.starts), 1 + len(opened) + 2 * len(desk.ends))
        self.assertGreater(without, 200)


class AsBefore(unittest.TestCase):
    """Who has nothing of the list running pays nothing."""

    DESKS = ({}, {"changes": True}, {"ends": (3.0, 7.0)}, {"late": lambda taken: taken % 1.7})

    def run_on(self, judged, options):
        desk = Desk(until=12.0, **options)
        code = desk.feed(judged, still=["look"] if options.get("changes") else None)
        written = [(one.at, one.plain, one.taken) for one in desk.written]
        return code, written, desk.starts, desk.waits

    def test_the_film_the_programs_and_the_waits_are_the_same_with_a_judge(self):
        for options in self.DESKS:
            before = self.run_on(False, options)
            self.assertGreater(len(before[1]), 5)
            self.assertEqual(set(before[3]), {shared.REPEAT_SECONDS})
            for apps in ((), ("vault.exe",)):
                with self.subTest(options=options, apps=apps):
                    self.assertEqual(self.run_on(True, {**options, "apps": apps}), before)

    def test_a_feeder_without_a_judge_asks_its_clock_as_often_as_before(self):
        """Once at the start and once after each wait. A caller's clock can go on with each
        question."""
        desk = Desk(until=8.0, ends=(3.0,))
        with mock.patch.object(desk, "clock", side_effect=desk.clock) as clock:
            desk.feed(judged=False)
        self.assertEqual(len(desk.starts), 2)
        self.assertEqual(clock.call_count, 1 + len(desk.waits))

    def test_a_feeder_without_a_judge_writes_what_it_wrote_before(self):
        """A window that would be left out is on the film where nobody asks for it."""
        desk = Desk((3.0, 5.0), until=8.0)
        self.assertEqual(desk.feed(judged=False), 0)
        self.assertTrue(any(one.shows for one in desk.written))
        self.assertEqual((desk.grays(), desk.starts), ([], [0.0]))
        self.assertNotIn("look", [what for what, _ in desk.events])


WIDTH, HEIGHT = 64, 48
SIZE = WIDTH * HEIGHT * 3 // 2


def program(body, *arguments):
    """The command of a Python program that stands in for one that grabs the screen."""
    head = f"import os, sys, time\nout = sys.stdout.buffer\nSIZE = {SIZE}\n"
    return [sys.executable, "-B", "-c", head + textwrap.dedent(body), *map(str, arguments)]


GRABS = """
    # A picture is white while the file is there and black otherwise. It is handed over late.
    pictures = []
    while True:
        pictures.append(bytes([200 if os.path.exists(sys.argv[1]) else 20]) * SIZE)
        if len(pictures) > int(sys.argv[2]):
            out.write(pictures.pop(0))
            out.flush()
        time.sleep(0.02)
"""


class Encoder:
    """The end of the feeder's pipe. It keeps what it is given and can be made to wait."""

    def __init__(self):
        self.pictures, self.goes, self.over = [], threading.Event(), False
        self.goes.set()

    def write(self, data):
        self.pictures.append(bytes(data))
        self.goes.wait(60)
        if self.over:
            raise BrokenPipeError

    def flush(self):
        pass


def until(true, seconds=60):
    """Wait for `true()`, for as long as a slow computer may take."""
    for _ in range(int(seconds / 0.02)):
        if true():
            return True
        time.sleep(0.02)
    return False


class Programs(unittest.TestCase):
    """The feeder with a real program that grabs, and the judge with its own threads."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.shown = self.root / "shown"
        (self.root / "list.json").write_text('{"apps": ["vault.exe"], "titles": []}',
                                             encoding="utf-8")
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 3600.0))
        self.encoder, self.plain = Encoder(), front.plain(WIDTH, HEIGHT)
        self.code = []

    def feed(self, command, **options):
        """Start the feeder in a thread of its own."""
        judge = front.Judge(lambda: [VAULT] if self.shown.exists() else [],
                            [(0, 0, WIDTH, HEIGHT)],
                            self.root, gone_seconds=0.5)
        self.addCleanup(judge.close)

        def run():
            with contextlib.redirect_stderr(io.StringIO()):
                self.code.append(shared.feed_screen(command, SIZE, self.encoder, judge=judge,
                                                    plain=self.plain, **options))
        thread = threading.Thread(target=run)

        def end():
            self.encoder.over = True
            self.encoder.goes.set()
            thread.join(60)
        self.addCleanup(end)
        thread.start()
        return judge

    def test_a_program_that_is_late_brings_no_picture_of_the_window(self):
        self.feed(program(GRABS, self.shown, 30))       # some 0.6 seconds late
        pictures = self.encoder.pictures
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.shown.touch()
        self.assertTrue(until(lambda: self.plain in pictures))
        time.sleep(0.5)
        self.shown.unlink()
        gone = len(pictures)
        self.assertTrue(until(lambda: bytes([20]) * SIZE in pictures[gone:]))
        self.assertEqual(set(pictures), {bytes([20]) * SIZE, self.plain})

    def test_the_looks_go_on_while_the_feeder_waits_for_the_encoder(self):
        self.feed(program(GRABS, self.shown, 0))
        pictures = self.encoder.pictures
        self.assertTrue(until(lambda: len(pictures) > 5))
        self.encoder.goes.clear()
        time.sleep(0.2)
        held = len(pictures)
        self.shown.touch()              # it comes and goes while the encoder takes nothing
        time.sleep(0.5)
        self.shown.unlink()
        time.sleep(0.05)
        self.encoder.goes.set()
        self.assertTrue(until(lambda: len(pictures) > held + 10))
        self.assertNotIn(bytes([200]) * SIZE, pictures)
        self.assertIn(self.plain, pictures[held:])

    def test_the_looks_go_on_while_the_feeder_waits_for_a_program(self):
        """For the one that takes a single picture, which had the window before it. The picture
        comes when the window has gone."""
        takes = program("""
            while not os.path.exists(sys.argv[1]):
                time.sleep(0.01)
            picture = bytes([200]) * SIZE
            while os.path.exists(sys.argv[1]):
                time.sleep(0.01)
            time.sleep(0.05)
            out.write(picture)
        """, self.shown)
        real, asked = shared.one_picture, []

        def one_picture(command, size):
            asked.append(command)
            return real(command, size) if len(asked) == 1 else bytes([20]) * SIZE
        with mock.patch.object(shared, "one_picture", side_effect=one_picture), \
                mock.patch.object(shared, "FIRST_SECONDS", 0.05), \
                mock.patch.object(shared, "REPEAT_SECONDS", 0.05):
            self.feed(program("time.sleep(600)"), still=takes)
            self.assertTrue(until(lambda: asked))
            time.sleep(0.2)
            self.shown.touch()
            time.sleep(0.5)
            self.shown.unlink()
            pictures = self.encoder.pictures
            self.assertTrue(until(lambda: bytes([20]) * SIZE in pictures))
        self.assertEqual(set(pictures), {bytes([20]) * SIZE, self.plain})
        self.assertTrue(pictures[0] == self.plain)

    def test_a_look_that_fails_is_said_in_the_file_of_the_front(self):
        with mock.patch.object(front, "SAY_SECONDS", 0.2), \
                mock.patch.object(front, "LIST_SECONDS", 0.05):
            judge = self.feed(program(GRABS, self.shown, 0))
            judge.look = mock.Mock(side_effect=OSError(5, "Access is denied"))

            def said():
                return shared.read(self.root / "now.json").get("error")
            self.assertTrue(until(lambda: said() == "Access is denied"))
        self.assertEqual(self.encoder.pictures[-1], self.plain)


@unittest.skipUnless(FFMPEG and FFPROBE, "needs ffmpeg and ffprobe")
class Recording(unittest.TestCase):
    """What becomes of a plain picture in the file."""

    QUIET = ("-hide_banner", "-loglevel", "error", "-nostdin")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def run_ffmpeg(self, *arguments, given=None):
        done = subprocess.run([FFMPEG, *self.QUIET, "-y", *arguments], input=given,
                              capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return done.stdout

    def record(self, pictures, width=WIDTH, height=HEIGHT):
        """The pictures, one a second, as the writer of the picture encodes what a feeder hands
        it."""
        target = self.root / "v.mkv"
        quality = [word.format(gop=2) for word in shared.QUALITY]
        self.run_ffmpeg("-f", "rawvideo", "-pix_fmt", "nv12", "-video_size", f"{width}x{height}",
                        "-framerate", "1", "-i", "-", "-fps_mode", "passthrough", "-c:v",
                        "libx264", "-preset", "veryfast", "-crf", "28", *quality, "-flush_packets",
                        "1", "-f", "matroska", str(target), given=b"".join(pictures))
        return target

    def test_the_plain_picture_has_the_size_and_the_form_of_the_others(self):
        plain = front.plain(WIDTH, HEIGHT)
        self.assertEqual(len(plain), SIZE)
        back = self.run_ffmpeg("-i", str(self.record([plain] * 4)), "-fps_mode", "passthrough",
                               "-f", "rawvideo", "-pix_fmt", "nv12", "-")
        self.assertEqual(len(back), 4 * SIZE)
        # One dark gray without a color, as far as the encoder keeps what it is given.
        light, color = back[:WIDTH * HEIGHT], back[WIDTH * HEIGHT:SIZE]
        self.assertLessEqual(max(abs(value - 48) for value in light), 2)
        self.assertLessEqual(max(abs(value - 128) for value in color), 2)

    def test_a_recording_with_plain_pictures_is_cut_and_closed_as_any_other(self):
        plain, other = front.plain(WIDTH, HEIGHT), bytes([180]) * SIZE
        found, forced = [], {f"{second}.000000" for second in range(0, 12, 2)}
        for pictures in ([other] * 12, [other] * 4 + [plain] * 5 + [other] * 3, [plain] * 12):
            done = subprocess.run(
                [FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries",
                 "format=duration:packet=pts_time,flags", "-of", "json",
                 str(self.record(pictures))], capture_output=True, timeout=120)
            said = json.loads(done.stdout)
            keys = {packet["pts_time"] for packet in said["packets"] if "K" in packet["flags"]}
            self.assertLessEqual(forced, keys)
            found.append((done.stderr, said["format"]["duration"], len(said["packets"])))
        self.assertEqual(found, [(b"", "12.000000", 12)] * 3)

    @unittest.skipUnless(shutil.which("tesseract"), "needs Tesseract")
    def test_the_reader_of_the_screens_finds_no_word_on_a_plain_picture(self):
        """As the server reads one: a picture of the recording, in the size of a screen."""
        width, height = 1280, 720
        target = self.record([front.plain(width, height)] * 3, width, height)
        picture = self.root / "001.jpg"
        self.run_ffmpeg("-i", str(target), "-frames:v", "1", str(picture))
        self.assertEqual(text_engines.Tesseract({"ffmpeg": FFMPEG}).read(picture), [])


if __name__ == "__main__":
    unittest.main()
