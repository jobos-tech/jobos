"""A film is named by the second in which its first picture came, however long that took.

The recorder is the real one with its loop, over stand-ins for its programs and a clock that goes on
while the recorder waits. The stand-in for ffmpeg does what the real one does with these arguments:
it opens the film once its feeder has a picture, and names it by that second. `WithTheRealOne` holds
that against ffmpeg itself.
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.client import uploader
from jobos.client.recorder import shared
from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as recorders

T0 = recorders.T0       # the start of a period
NEVER = float("inf")
OPENS = 0.1
"""How long after the first picture the stand-in opens the film."""


class Feeder(recorders.Process):
    """A program that reads the screen from `began` on. Its first picture comes at the moment
    `first`. Without one it gives up after `shared.LOST_SECONDS`, and it ends at the moment
    `until`, which the recorder tells it."""

    def __init__(self, world, first, env):
        super().__init__()
        self.world, self.first, self.stdout = world, first, mock.Mock(closed=False)
        self.began, self.ended = world.t, NEVER
        self.until = shared.film_ends(env) or NEVER

    def poll(self):
        if self.code is None and self.first > self.world.t >= self.began + shared.LOST_SECONDS:
            self.code, self.ended = shared.NO_PICTURE, self.world.t
        if self.code is None and self.world.t >= self.until:
            self.code, self.ended = 0, self.until
        return self.code

    def send_signal(self, number):
        super().send_signal(number)
        self.ended = min(self.ended, self.world.t)


class Film(recorders.Process):
    """An ffmpeg that writes the pictures of its feeder. `pictures` are the first and the last."""

    def __init__(self, world, pattern, feeder):
        super().__init__()
        self.world, self.pattern, self.feeder = world, pattern, feeder
        self.name, self.pictures = None, None

    def goes_on(self):
        """Do what there is to do up to the present moment."""
        self.feeder.poll()
        first, until = self.feeder.first, min(self.world.t, self.feeder.ended)
        if self.code is not None or first + OPENS > until:
            return
        if self.name is None:
            path = time.strftime(self.pattern, time.gmtime(first + OPENS))
            self.name = os.path.basename(path)
            self.world.replaced += os.path.exists(path)
        self.pictures = first, until
        recorders.put(self.world.root, "v", ring.parse_name(self.name)[1],
                      size=int(10 * (until - first)) + 1, mtime=self.world.t)

    def poll(self):
        if self.code is None and self.feeder.poll() is not None:
            self.goes_on()
            self.code = 0
        return self.code

    def send_signal(self, number):
        self.goes_on()
        super().send_signal(number)


class Sound(recorders.Process):
    """The ffmpeg of the sound, which goes on from file to file and is nothing to these tests."""

    def __init__(self, world):
        super().__init__()
        self.world, self.began = world, int(world.t)

    def goes_on(self):
        start = max(self.began, int(self.world.t // ring.PERIOD * ring.PERIOD))
        if self.code is None:
            recorders.put(self.world.root, "a", start, size=int(self.world.t - start) + 1,
                          mtime=self.world.t)


class World(recorders.Case):
    """A recorder in its loop, whose screen gives a new reader its first picture after as many
    seconds as `takes` says of the moment at which it began."""

    def setUp(self):
        super().setUp()
        Path(self.cfg["bound_path"]).touch()
        self.t, self.films, self.sounds, self.replaced = T0 + 100.0, [], [], 0
        self.takes = lambda began: 0.3
        for name, value in (("now", lambda: self.t), ("process_start", lambda _pid: "a start"),
                            ("process_cpu_seconds", lambda _pid: None)):
            self.enterContext(mock.patch.object(S, name, value))
        self.enterContext(mock.patch.object(S.subprocess, "Popen", side_effect=self.launch))
        self.made = self.capturing_ring()
        self.capture, (self.film, self.sound) = self.made.capture, self.made.writers
        self.capture.lasting = ("audio",)       # as on X11 and on Windows

    def launch(self, command, env=None, **_options):
        if command == ["feeder", "video"]:
            self.feeder = Feeder(self, self.t + self.takes(self.t), env)
            return self.feeder
        if command[0] == "feeder":
            self.of_the_sound = Feeder(self, self.t, env)
            return self.of_the_sound
        if "fake264" not in command:
            self.sounds.append(Sound(self))
            return self.sounds[-1]
        self.films.append(Film(self, command[-1], self.feeder))
        return self.films[-1]

    def records(self, seconds, *happens):
        """Let the recorder run for so many seconds. Each of `happens` is a moment after the start
        and what is done then."""
        end = self.t + seconds
        due = sorted(((self.t + after, does) for after, does in happens), key=lambda one: one[0])
        self.made.stop_flag = False

        def sleep(waited):
            self.t += waited
            while due and due[0][0] <= self.t:
                due.pop(0)[1]()
            for program in self.films + self.sounds:
                program.goes_on()
            if self.t >= end:
                self.made.stop_flag = True

        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S, "time", SimpleNamespace(**{**vars(time), "sleep": sleep})):
                self.assertEqual(self.made.run(), 0)
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)

    def recorded(self):
        """The films that have pictures: the seconds after T0 of the name, of the first picture and
        of the last. Holds what is true of all of them."""
        found = []
        for film in self.films:
            if film.name is None:
                continue
            first, last = film.pictures
            named = ring.parse_name(film.name)[1]
            self.assertLess(abs(named - first), 1, film.name)
            self.assertLess(last, ring.period_end(named) + ring.LATE_SECONDS,
                            "the server finds and deletes nothing behind that")
            found.append((named - T0, round(first - T0, 2), round(last - T0, 2)))
        self.assertEqual(self.replaced, 0, "two films had one name")
        self.assertEqual([name for name in recorders.segment_files(self.root) if name[0] == "v"],
                         sorted(film.name for film in self.films if film.name))
        return found

    def holes(self):
        """The stretches without a picture between two films, as seconds."""
        found = self.recorded()
        return [round(begins - before[2], 2) for before, (_, begins, _) in zip(found, found[1:])
                if begins > before[2]]


class AFilm(World):
    def test_it_is_named_by_the_second_of_its_first_picture(self):
        for takes in (0.0, 3.0, 19.0):
            with self.subTest(takes=takes):
                self.takes = lambda began: takes
                self.records(30)
                [(named, first, _last)] = self.recorded()
                self.assertEqual((named, first), (100 + int(takes), 100 + takes))
                self.doCleanups()
                self.setUp()

    def test_the_command_has_ffmpeg_name_it_and_never_cut_it(self):
        command = self.film.video_command()
        out = command[command.index("fake264") + 1:]
        self.assertEqual(out[-1], self.film.pattern())
        said = dict(zip(out[:-1:2], out[1::2]))
        self.assertEqual((said["-f"], said["-strftime"]), ("segment", "1"))
        self.assertGreater(int(said["-segment_time"]), 7 * 86400)
        self.assertNotIn("-segment_atclocktime", said)
        self.assertEqual(said["-segment_format_options"],
                         "flush_packets=1:cluster_time_limit=1000")

    def test_a_source_that_has_no_picture_is_found_out_and_tried_again(self):
        """The module is told of each feeder that gave up, as before, and no file is there."""
        self.takes = lambda began: NEVER if began < T0 + 135 else 0.5
        self.records(60)
        self.assertEqual(self.capture.exits, [(shared.NO_PICTURE, "video")] * 2)
        [(named, first, _last)] = self.recorded()
        self.assertEqual(named, int(first))
        self.assertGreaterEqual(named, 140)
        self.assertTrue(all(film.code is not None for film in self.films))

    def test_the_sound_goes_on_meanwhile(self):
        self.takes = lambda began: NEVER
        self.records(60, (30, lambda: self.assertTrue(self.sound.alive())))
        self.assertEqual(self.sound.restarts, 1)

    def test_the_status_says_what_is_open_and_since_when_nothing_is_written(self):
        """Until the film is there the name stands for the second from which it can begin. Whatever
        began before that is over."""
        self.takes = lambda began: 12.0
        said = []

        def look():
            status = self.made.status([self.film._state("running")] * 2)
            said.append((ring.parse_name(status["writing"]["v"])[1] - T0,
                         status["video"]["silent_since"]))

        self.records(40, (8, look), (30, look))
        self.assertEqual(said, [(100, T0 + 100.0), (112, None)])


class AtAChangeOfFiles(World):
    def test_nothing_is_missing_and_the_next_film_begins_in_the_new_period(self):
        self.records(500)
        self.assertEqual([named for named, *_ in self.recorded()], [100, 300])
        self.assertEqual(self.holes(), [])
        self.assertEqual(self.film.restarts, 1, "a new file is not a restart")

    def test_the_film_goes_on_until_the_next_one_has_a_picture(self):
        for takes in (3.0, 5.0, 8.0):
            with self.subTest(takes=takes):
                self.takes = lambda began: takes if began >= T0 + 300 else 0.3
                self.records(400)
                self.assertEqual(self.holes(), [])
                first, second = self.recorded()
                self.assertEqual(second[0], int(second[1]))
                self.assertLess(first[2] - second[1], 1.5, "and no longer")
                self.assertEqual(self.film.restarts, 1)
                self.doCleanups()
                self.setUp()

    def test_it_goes_on_no_further_than_the_server_looks(self):
        """`recorded` holds that. The next film then has a hole in front of it."""
        self.takes = lambda began: 15.0 if began >= T0 + 300 else 0.3
        self.records(400)
        first, second = self.recorded()
        self.assertGreater(first[2], 308.5)
        self.assertEqual(second[0], int(second[1]))
        self.assertEqual(second[0], 315)

    def test_a_film_ends_in_time_where_the_recorder_has_no_turn(self):
        """Its feeder ends by itself, at the moment that it was told."""
        self.records(400, (198, lambda: setattr(self, "t", self.t + 40)))
        before, after = self.recorded()
        self.assertEqual(before[2], ring.PERIOD + S.GOES_ON_SECONDS)
        self.assertLess(after[1], ring.PERIOD + 50)

    def test_the_next_programs_go_on_where_the_film_before_has_ended_by_itself(self):
        """They would need their time once more. The recorder looks a second late."""
        self.takes = lambda began: 14 if began > T0 + ring.PERIOD else 0.3
        self.records(230, (208, lambda: setattr(self, "t", self.t + 2.5)))
        before, after = self.recorded()
        self.assertEqual(before[2], ring.PERIOD + S.GOES_ON_SECONDS)
        self.assertEqual(len(self.films), 2)
        self.assertLess(after[1], ring.PERIOD + 20)

    def test_the_feeder_is_told_the_end_of_the_period_in_which_its_film_can_begin(self):
        """The first picture can come after a boundary where the programs start before it, and the
        film goes on through the period that begins there."""
        for starts, ends in ((1, 309), (239, 309), (241, 609), (299, 609)):
            with self.subTest(starts=starts):
                self.t = T0 + starts
                self.film.start()
                self.assertEqual(self.feeder.until - T0, ends)
        self.sound.start()
        self.assertEqual(self.of_the_sound.until, NEVER, "ffmpeg cuts its files")

    def test_a_film_goes_on_through_its_period_where_its_programs_start_just_before_that(self):
        self.t = T0 + 298.5
        self.takes = lambda began: 2.0
        self.records(295)
        [(name, _first, last)] = self.recorded()
        self.assertEqual(name, 300)
        self.assertGreater(last, 590)

    def test_a_question_of_the_system_in_between_is_a_hole_and_moves_no_name(self):
        """While Windows shows one, neither the old feeder nor a new one has a picture. The old one
        gives up after a while."""
        for began, stands in ((280, 30), (295, 12), (299, 60)):
            with self.subTest(began=began, stands=stands):
                answered = T0 + began + stands
                self.takes = lambda now, a=answered: (
                    max(a - now, 0) + 0.3 if now >= T0 + began - 1 else 0.3)

                def loses():
                    self.films[0].feeder.ended = min(self.t, self.films[0].feeder.ended)

                def gives_up():
                    if self.films[0].feeder.code is None:
                        self.films[0].feeder.code = 0

                self.records(400, (began - 100, loses), (began - 80, gives_up))
                last = self.recorded()[-1]
                self.assertEqual(last[0], int(last[1]))
                self.assertLess(last[1], began + stands + 6)
                self.doCleanups()
                self.setUp()

    def test_a_film_that_has_no_picture_by_then_needs_no_other_programs(self):
        """It has no name so far, and gets one of the new period."""
        self.t = T0 + 296.0
        self.takes = lambda began: 9.0
        self.records(60)
        self.assertEqual([named for named, *_ in self.recorded()], [305])
        self.assertEqual(len(self.films), 1)

    def test_a_next_source_that_fails_is_told_and_tried_again_while_the_film_goes_on(self):
        """As where a graphics chip takes no second encoder."""
        self.t = T0 + 150.0
        fails = []

        def ask():
            self.film.cut = True
            self.takes = lambda began: NEVER

        def fail():
            fails.append(self.films[-1])
            self.films[-1].code = 1

        def begin():
            self.takes = lambda began: 0.3
            fail()

        def look():
            since.append(int(self.film._state("running")["started_at"] - T0))

        since = []
        self.records(60, (10, ask), (20, fail), (28, look), (29, begin), (40, look))
        self.assertEqual(since[0], 150, "the present programs have not ended")
        self.assertGreaterEqual(since[1], 179)
        self.assertEqual(self.capture.exits, [(None, "video")] * 2)
        self.assertEqual(self.holes(), [])
        self.assertEqual(len(self.recorded()), 2)
        self.assertIn("video: the programs of the next file have ended (by itself, ffmpeg with "
                      "status 1), and are started again", self.log_text())
        self.assertEqual(self.film.restarts, 1)
        self.assertIsNot(fails[0], self.films[-1])

    def test_a_next_source_that_fails_again_and_again_keeps_no_film_open(self):
        """The recorder tries it with each pass, whatever the module says of its next start: the
        film before must not go on for longer than the server looks."""
        heard = self.capture.feeder_exit

        def hears(code, *writer):
            heard(code, *writer)
            self.film.next_start_at = self.t + 25

        def fails(*_signal):
            for film in self.films[1:]:
                if film.name is None and film.code is None:
                    film.code = 1

        self.capture.feeder_exit = hears
        self.takes = lambda began: NEVER if T0 + 299 < began < T0 + 320 else 0.3
        self.records(300, *((200 + at / 4, fails) for at in range(80)))
        self.assertGreaterEqual(self.capture.exits.count((None, "video")), 2)
        first, second = self.recorded()
        self.assertGreater(first[2], 308.5)
        self.assertGreater(second[0], 319)

    def test_a_cut_in_the_middle_of_a_period_waits_as_well(self):
        """It is asked for by the setup, and for an answer about the last minutes."""
        self.takes = lambda began: 14.0 if began > T0 + 110 else 0.3
        self.records(80, (50, lambda: setattr(self.film, "cut", True)))
        self.assertEqual(self.holes(), [])
        self.assertEqual(len(self.recorded()), 2)

    def test_a_wait_of_the_period_before_does_not_shorten_this_one(self):
        waits = {150: 4.0, 302: 14.0}
        self.takes = lambda began: max(
            [takes for at, takes in waits.items() if 0 <= began - T0 - at < 9], default=0.3)
        self.t = T0 + 96.0      # so that a pass comes right after the boundary

        def ask():
            self.film.cut = True

        self.records(250, (54, ask), (206, ask))
        self.assertEqual(self.holes(), [])
        self.assertEqual([named for named, *_ in self.recorded()], [96, 155, 300, 320])

    def test_the_status_tells_since_when_the_present_programs_run(self):
        self.takes = lambda began: 6.0 if began >= T0 + 300 else 0.3
        said = []

        def look():
            said.append(int(self.film._state("running")["started_at"] - T0))

        self.records(400, (204.5, look), (220, look))
        self.assertEqual(said, [100, 300])

    def test_a_stop_that_the_next_source_tells_of_is_the_persons(self):
        """Nothing more is started for this pause, not even for the cut that was asked for."""
        self.t = T0 + 150.0
        self.capture.stop_codes, heard = (5,), self.capture.feeder_exit

        def hears(code, *writer):
            heard(code, *writer)
            if code == 5:
                Path(self.cfg["pause_path"]).touch()

        self.capture.feeder_exit = hears

        def ask():
            self.film.cut = True
            self.takes = lambda began: NEVER

        self.records(40, (10, ask), (20, lambda: setattr(self.films[-1].feeder, "code", 5)))
        self.assertEqual(self.capture.exits, [(5, "video")])
        self.assertEqual(len(self.films), 2)

    def test_after_new_programs_were_asked_for_the_film_goes_on_for_three_seconds(self):
        """What was just taken out of the picture is not recorded for longer."""
        self.takes = lambda began: 14.0 if began > T0 + 110 else 0.3
        asked = []

        def ask():
            self.film.renew = self.film.cut = True
            asked.append(self.t)

        self.records(80, (50, ask))
        first, _second = self.recorded()
        self.assertLess(T0 + first[2] - asked[0], S.PASS_SECONDS + S.BEGINS_SECONDS + 1)
        self.assertGreater(T0 + first[2] - asked[0], S.BEGINS_SECONDS - 0.1)

    def test_no_file_is_called_finished_before_it_is(self):
        """The uploader goes by the status, in every moment of a change of files."""
        self.takes = lambda began: 6.0 if began >= T0 + 300 else 0.3
        wrong = []

        def look():
            finished = ring.closed(ring.list_segments(self.root), self.t,
                                   writing=uploader.being_written(Path(self.root)))
            running = {film.name for film in self.films if film.poll() is None and film.name}
            wrong.extend(running & {one.name for one in finished})

        self.records(400, *((195 + at / 4, look) for at in range(100)))
        self.assertEqual(wrong, [])
        self.assertEqual(len(self.recorded()), 2)


class AnEndOfBoth(World):
    """A stop and a loss of the signal while the next film waits for its first picture."""

    def setUp(self):
        super().setUp()
        self.t, self.waits, self.told = T0 + 150.0, 0, []
        self.film.tick(True, self.made.listing())
        self.t += 10
        self.films[0].goes_on()
        self.film.cut, self.takes = True, lambda began: NEVER
        with self.sleeping():
            self.film.tick(True, self.made.listing())
        self.assertIsNotNone(self.film.ahead)
        self.programs = [self.films[0], self.films[0].feeder, *self.film.ahead]
        self.assertEqual([one.code for one in self.programs], [None] * 4)

    def sleeping(self):
        def sleep(waited):
            self.t += waited
            self.waits += waited
            if self.told and self.waits:
                self.before_a_wait = self.before_a_wait or list(self.told)

        self.before_a_wait = []
        return mock.patch.object(S, "time", SimpleNamespace(**{**vars(time), "sleep": sleep}))

    def hang(self):
        """None of them ends when it is told to. A kill ends each."""
        for one in self.programs:
            one.send_signal = lambda _number, one=one: self.told.append(one)
            one.kill = lambda one=one: setattr(one, "code", -9)
            one.wait = lambda timeout=None: None

    def test_a_stop_tells_all_of_them_before_it_waits_for_one(self):
        self.hang()
        self.waits = 0
        with self.sleeping():
            self.film.stop()
        self.assertCountEqual(self.before_a_wait, self.programs)
        self.assertAlmostEqual(self.waits, S.STOP_SECONDS, delta=2 * S.STOP_LOOK)
        self.assertTrue(all(one.code is not None for one in self.programs), "killed")
        self.assertIsNone(self.film.ahead)

    def test_without_a_signal_what_is_left_of_both_ends(self):
        """Also where one of the programs has ended by itself. The module hears of that once there
        is a signal again."""
        for ended in range(4):
            with self.subTest(ended=ended):
                self.programs[ended].code = 1
                with self.sleeping():
                    state = self.film.tick(False, self.made.listing())
                self.assertEqual(state["state"], "no_signal")
                self.assertTrue(all(one.code is not None for one in self.programs))
                self.assertIsNone(self.film.ahead)
                self.assertEqual(self.capture.exits, [])
                self.takes = lambda began: 0.3
                self.film.tick(True, self.made.listing())
                self.assertEqual(len(self.capture.exits), 1 if ended < 2 else 0)
                self.assertTrue(self.film.alive())
                self.doCleanups()
                self.setUp()


class BeforeItsFirstPicture(World):
    def test_programs_that_are_to_give_way_to_others_end_first(self):
        """They have no film that could go on meanwhile."""
        self.takes = lambda began: 30.0 if began < T0 + 110 else 0.3
        for asked in ("renew", "cut"):
            with self.subTest(asked=asked):
                self.records(30, (7, lambda word=asked: setattr(self.film, word, True)))
                before, after = self.films
                self.assertEqual((before.name, before.code is not None), (None, True))
                self.assertLess(before.feeder.ended, after.feeder.began + 0.01)
                self.assertEqual(self.capture.exits, [])
                self.assertEqual(len(self.recorded()), 1)
                self.doCleanups()
                self.setUp()
                self.takes = lambda began: 30.0 if began < T0 + 110 else 0.3


class InBetween(World):
    """A pause and a screen that is locked look alike to the writers: there is no signal."""

    def test_a_film_that_waits_for_its_first_picture_ends_without_a_file(self):
        self.takes = lambda began: 15.0 if began < T0 + 130 else 0.3
        self.records(90, (6, lambda: setattr(self.capture, "answer", "")),
                     (40, lambda: setattr(self.capture, "answer", "screen 1")))
        [(named, first, _last)] = self.recorded()
        self.assertGreaterEqual(first, 140)
        self.assertEqual(named, int(first))
        self.assertIsNotNone(self.films[0].code)

    def test_at_a_change_of_files_both_films_end(self):
        self.takes = lambda began: 8.0 if T0 + 300 <= began < T0 + 320 else 0.3
        self.records(300, (206, lambda: setattr(self.capture, "answer", "")),
                     (260, lambda: setattr(self.capture, "answer", "screen 1")))
        found = self.recorded()
        self.assertEqual(len(found), 2, "the one in between had no picture")
        self.assertLess(found[0][2], 312)
        self.assertGreaterEqual(found[1][0], 360)
        self.assertTrue(all(film.code is not None for film in self.films))
        self.assertIsNone(self.film.ahead)

    def test_a_film_that_begins_in_the_second_in_which_another_began_waits_for_the_next(self):
        """ffmpeg would write it over the other one."""
        self.t = T0 + 100.05
        self.takes = lambda began: 0.05
        self.records(20, (0.3, lambda: self.films[0].feeder.send_signal(15)),
                     (0.3, lambda: setattr(self.made, "settings", self.cfg["log_path"])))
        self.assertEqual(len(self.recorded()), 2)

    def test_a_film_that_was_removed_since_the_look_at_the_ring_is_not_the_new_one(self):
        """A pass looks once, and the upload loop removes what it has sent when it likes."""
        sent = Path(self.root, recorders.put(self.root, "v", T0 + 50, mtime=T0 + 90))
        listing = self.made.listing()
        self.assertEqual(len(listing.segments("v")), 1)
        sent.unlink()
        self.film.start()
        self.assertNotEqual(self.film.writing(listing), sent.name)
        self.assertFalse(self.film.begun())
        self.t += 1
        self.films[0].goes_on()
        self.assertTrue(self.film.begun())
        self.assertEqual(self.film.writing(listing), self.films[0].name)

    def test_a_clock_that_is_set_back_makes_no_older_file_the_open_one(self):
        """The ring can hold files that are named by the hour that comes again."""
        for ahead in (30, 400, 700, 1000):
            recorders.put(self.root, "v", T0 + ahead, mtime=T0 + 1000)
        known = set(recorders.segment_files(self.root))
        self.takes = lambda began: 0.3
        said = []
        self.records(20, (12, lambda: said.append(self.made.status([{}, {}])["writing"]["v"])))
        [film] = self.films
        self.assertNotIn(film.name, known)
        self.assertEqual(said, [film.name])


class TheWordsForAnInterrupt(unittest.TestCase):
    """ffmpeg does not start with a word that it does not know."""

    def test_an_ffmpeg_that_does_not_know_them_gets_none(self):
        for version, known in (((56, 51), False), ((56, 70), True), ((59, 39), True), (None, True)):
            with self.subTest(version=version), \
                    mock.patch.object(shared, "version_of", return_value=version) as asked:
                self.assertEqual(shared.sees_an_interrupt("/some/ffmpeg"),
                                 ("-stats_period", "0.1") if known else ())
                asked.assert_called_once_with("/some/ffmpeg")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_the_one_here_takes_them(self):
        ffmpeg = shutil.which("ffmpeg")
        self.assertEqual(subprocess.run([
            ffmpeg, "-loglevel", "error", "-nostdin", *shared.sees_an_interrupt(ffmpeg), "-f",
            "lavfi", "-i", "anullsrc", "-t", "0.1", "-f", "null", "-"], timeout=60).returncode, 0)


class TheWordForTheRate(unittest.TestCase):
    """Without one ffmpeg would repeat pictures up to a fixed rate, and no word is known to every
    ffmpeg."""

    VERSION = ("ffmpeg version {}\nbuilt with gcc\n"
               "libavutil      {} / {}\nlibavcodec     59.  1.100 / 59.  1.100\n")

    def word(self, done):
        shared.version_of.cache_clear()
        self.addCleanup(shared.version_of.cache_clear)
        with mock.patch.object(S.subprocess, "run", side_effect=done) as run:
            found = S.as_they_come("/some/ffmpeg")
            self.assertEqual(S.as_they_come("/some/ffmpeg"), found)
        self.assertEqual([one.args[0] for one in run.call_args_list],
                         [["/some/ffmpeg", "-version"]], "asked once")
        return found

    def test_it_is_the_one_that_this_ffmpeg_knows(self):
        for version, library, word in (
                ("4.4.2", " 56. 70.100", "-vsync"), ("5.0.1", " 57. 17.100", "-vsync"),
                ("5.1", " 57. 28.100", "-fps_mode"), ("6.0", " 58.  2.100", "-fps_mode"),
                ("n9.0.1", " 61.  1.101", "-fps_mode")):
            with self.subTest(version=version):
                said = self.VERSION.format(version, library, library)
                self.assertEqual(self.word([SimpleNamespace(stdout=said)]), (word, "vfr"))

    def test_one_that_does_not_say_its_version_is_taken_for_a_newer_one(self):
        for done in ([SimpleNamespace(stdout="")], FileNotFoundError("no ffmpeg"),
                     subprocess.TimeoutExpired("ffmpeg", 30)):
            with self.subTest(done=done):
                self.assertEqual(self.word(done), ("-fps_mode", "vfr"))

    def test_a_module_that_has_said_it_is_not_talked_over(self):
        cfg = dict(S.defaults(), root="/ring", ffmpeg="ffmpeg")
        for said in (["-fps_mode", "passthrough"], ["-vsync", "0"], []):
            with self.subTest(said=said), \
                    mock.patch.object(S, "as_they_come", return_value=("-fps_mode", "vfr")):
                film = S.Writer("video", ring.VIDEO, cfg, None)
                film.capture = SimpleNamespace(lasting=(), video_arguments=lambda s=said: (
                    "fake264", ["-i", "-", *s]))
                words = film.video_command()
                self.assertEqual(words[words.index("-") + 1:words.index("-f")],
                                 said or ["-fps_mode", "vfr"])


@unittest.skipUnless(shutil.which("ffmpeg") and os.name == "posix", "needs ffmpeg and signals")
class WithTheRealOne(unittest.TestCase):
    """The film of a real ffmpeg, from a feeder whose first picture takes a while."""

    FEEDER = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from jobos.client.recorder.shared import Dated\n"
        "time.sleep(float(sys.argv[1]))\n"
        "out = Dated(sys.stdout.buffer, 64, 48, b'I420', 10)\n"
        "Path(sys.argv[2]).write_text(repr(time.time()))\n"
        "while True:\n"
        "    out.write(bytes(64 * 48 * 3 // 2))\n"
        "    out.flush()\n"
        "    time.sleep(0.1)\n")

    def test_it_has_the_name_of_the_second_in_which_the_first_picture_came(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, note = Path(tmp, "ring"), Path(tmp, "first")
            root.mkdir()
            with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp}):
                cfg = dict(S.defaults(), root=str(root), pause_path=str(Path(tmp, "paused")))
            capture = types.SimpleNamespace(
                lasting=(), set_environment=lambda env: None,
                feeder_command=lambda _writer: [sys.executable, "-B", "-c", self.FEEDER, "2.3",
                                                str(note)],
                video_arguments=lambda: ("libx264", [
                    "-f", "matroska", "-i", "-", "-c:v", "libx264", "-preset", "ultrafast",
                    "-tune", "zerolatency"]))
            with open(os.devnull, "w") as log:
                film = S.Writer("video", ring.VIDEO, cfg, log)
                film.capture = capture
                began = time.time()
                film.start()
                try:
                    self.assertFalse(film.begun())
                    patience = time.monotonic() + 60
                    while not film.begun():
                        self.assertLess(time.monotonic(), patience, "waited 60 s for the film")
                        time.sleep(0.02)
                    there = time.time()
                    time.sleep(0.5)
                finally:
                    film.stop()
            [one] = ring.list_segments(root)
            first = float(note.read_text())
            self.assertGreater(first - began, 2.3)
            self.assertLess(int(first) - 1, one.start)
            self.assertLessEqual(one.start, there)
            said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=pts_time",
                                   "-of", "csv=p=0", root / one.name], capture_output=True,
                                  text=True, check=True, timeout=60).stdout.split()
            self.assertEqual(float(said[0].strip(",")), 0)
            self.assertLess(len(said), 30, "each picture is written once")


if __name__ == "__main__":
    unittest.main()
