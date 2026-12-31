"""A lock of the screen that comes once a pass of the recorder has asked (`supervisor.Lookout`)."""

import itertools
import signal
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import shared
from jobos.client.recorder import supervisor as S
from tests.test_recorder_supervisor import T0, Case


class Program:
    """A program that a writer has started. An encoder ends `closes` seconds after it was told to,
    or after its feeder has ended, and a feeder at once."""

    def __init__(self, test, command, stdin):
        self.test, self.args, self.closes = test, command, 0.0
        self.pid, self.told, self.ended = 2 ** 22 + 7, [], None
        self.stdout = mock.Mock(program=self, closed=False)
        self.feeder = getattr(stdin, "program", None)

    @property
    def sound(self):
        return "libopus" in self.args or self.args[-1] == "audio"

    def poll(self):
        if self.ended is None and self.feeder and self.feeder.poll() is not None:
            self.ended = self.feeder.ended[0] + self.closes, 0
        return self.ended[1] if self.ended and self.test.passed >= self.ended[0] else None

    def send_signal(self, number):
        self.told.append((self.test.passed, number))
        self.ended = self.ended or (self.test.passed + self.closes, -number)

    def kill(self):
        raise AssertionError(f"{self.args[:2]} was killed")


class WhileAPassWaits(Case):
    """The person locks the screen `locks` seconds into the test, by the wall clock. The other
    clocks stand still while the computer sleeps, as they do on Linux and on macOS."""

    def setUp(self):
        super().setUp()
        self.passed, self.locks, self.asked, self.programs = 0.0, None, [], []
        self.slept, self.sleeps_at = 0.0, None
        clocks = types.SimpleNamespace(**{
            **vars(time), "sleep": self.sleep, "time": self.now,
            **dict.fromkeys(("monotonic", "perf_counter"), lambda: self.now() - self.slept)})
        for name, stand_in in (("time", clocks), ("now", self.now), ("display_size", None),
                               ("process_start", lambda *_: "a start")):
            self.enterContext(mock.patch.object(S, name, stand_in))
        self.enterContext(mock.patch.object(
            S.subprocess, "Popen", side_effect=lambda command, stdin=None, **_: (
                self.programs.append(Program(self, command, stdin)), self.programs[-1])[1]))
        self.ring = self.capturing_ring()
        self.film, self.sound = self.ring.writers
        self.ring.capture.is_locked = self.is_locked
        self.record()
        self.first = list(self.programs)
        self.assertEqual([one.sound for one in self.first], [False, False, True, True])
        self.asked.clear()

    def now(self):
        return T0 + 100 + self.passed

    def sleep(self, seconds):
        self.passed = round(self.passed + seconds, 3)
        if self.passed == self.sleeps_at:
            self.computer_sleeps()
        if self.passed > 60:
            raise AssertionError("the pass goes on without an end")

    def computer_sleeps(self):
        """For 40 seconds, and the screen is locked after the wake."""
        self.passed += 40
        self.slept += 40
        self.locks = self.passed

    def is_locked(self):
        self.asked.append(self.passed)
        return self.locks is not None and self.passed >= self.locks

    def record(self, screen="a screen"):
        """The part of a pass in which the writers have their turns. Returns their states."""
        self.ring.lookout.begin(bool(screen))
        return [one["state"] for one in self.ring.turns(screen, self.ring.listing())]

    def ended_soon(self, programs):
        """That each of these was told to end once, half a second after the lock at the latest."""
        for one in programs:
            with self.subTest(program=one.args[:2]):
                [(at, _number)] = one.told
                self.assertGreaterEqual(at, self.locks)
                self.assertLessEqual(at, self.locks + S.LOOK_OUT_SECONDS + 0.1)

    def test_the_sound_ends_while_its_next_file_begins(self):
        """The recorder waits three seconds for a new file, which nothing begins here. The new
        programs end, and those of the file before, which are at work until then. They do not wait
        for a look into the ring, which can take seconds on a busy disk. The module does not hear of
        a feeder that has ended: it would take that for a fault."""
        begun = self.sound.begun

        def look_into_the_ring(seconds):
            self.passed += seconds if self.ring.lookout.locked else 0
            return begun()

        for windows, takes in itertools.product((False, True), (0, 4)):
            with self.subTest(windows=windows, takes=takes), \
                    mock.patch.object(S, "WINDOWS", windows), \
                    mock.patch.object(self.sound, "begun", lambda: look_into_the_ring(takes)):
                self.programs.clear()
                self.ring.lookout.begin(False)
                self.film.stop()
                self.sound.stop()
                self.record()
                before = [one for one in self.programs if one.sound]
                self.sound.cut, self.locks = True, self.passed + 1
                self.assertEqual(self.record()[1], "waiting")
                there = [one for one in self.programs if one.sound]
                self.assertEqual((len(there), len(self.programs)), (4, 6))
                self.assertEqual(there[:2], before)
                self.ended_soon(one for one in there if one.feeder is None or not windows)
                for one in there:
                    self.assertIsNotNone(one.poll())
                self.assertEqual(self.ring.capture.exits, [])
                self.locks = None

    def test_the_sound_ends_while_the_film_is_closed(self):
        """The feeder of the film ends by itself behind a lock, and a slow computer needs seconds
        to close the film. No program is started in this pass any more, and nobody asks again."""
        feeder, encoder, *sound = self.first
        encoder.closes, feeder.ended, self.locks = 4.0, (0.0, shared.LOCKED), 1.0
        self.assertEqual(self.record(), ["waiting", "waiting"])
        self.assertEqual((self.passed, self.programs), (4.0, self.first))
        self.assertEqual(self.asked, [0.0, 0.5, 1.0])
        self.ended_soon(sound)

    def closes_first(self):
        """The next file of the sound may not begin beside the present one, as close to the end of a
        period, so the programs of that end first. The lock falls into the wait for them."""
        self.first[3].closes, self.sound.cut, self.locks = 3.0, True, 1.0
        with mock.patch.object(self.sound, "may_overlap", return_value=False):
            self.assertEqual(self.record(), ["running", "waiting"])
        self.assertEqual((self.passed, self.programs), (3.0, self.first))

    def test_no_feeder_begins_after_the_lock_was_seen(self):
        self.closes_first()
        self.assertEqual(self.ring.capture.exits, [])

    def test_the_persons_stop_is_heard_there_as_well(self):
        """Without it the recording would go on after the unlock."""
        self.ring.capture.stop_codes = (-signal.SIGTERM,)
        self.closes_first()
        self.assertEqual(self.ring.capture.exits, [(-signal.SIGTERM, "audio")])

    def test_what_a_feeder_still_has_gets_no_file(self):
        """One that goes on from file to file is told to end as well. A new encoder would take what
        it delivers until then into a file whose name is a moment behind the lock."""
        feeder, encoder = self.first[2:]
        feeder.closes, encoder.closes, self.sound.cut, self.locks = 5.0, 3.0, True, 1.0
        with mock.patch.object(self.sound, "feeder_goes_on", return_value=True):
            self.assertEqual(self.record()[1], "waiting")
        self.assertEqual(self.programs, self.first)
        self.ended_soon([feeder])

    def test_nor_does_what_it_has_after_a_pause(self):
        """The person pauses the recording while the encoder closes the present file."""
        self.first[3].closes, self.sound.cut = 3.0, True
        with mock.patch.object(self.sound, "feeder_goes_on", return_value=True), \
                mock.patch.object(S, "person_paused", lambda _cfg: self.passed >= 1.0):
            self.assertEqual(self.record()[1], "waiting")
        self.assertEqual((self.passed, self.programs), (3.0, self.first))

    def told_once(self, ends):
        """That each program of the sound is told once where `ends` ends both writers after a pass
        that has seen the lock. A second interrupt has ffmpeg break off, and the file would lack its
        end."""
        self.first[1].closes, self.first[0].ended, self.locks = 4.0, (0.0, shared.LOCKED), 1.0
        for one in self.first[2:]:
            one.closes = 6.0
        self.record()
        self.assertEqual([one.poll() for one in self.first[2:]], [None, None])
        ends()
        self.assertEqual([one.told for one in self.first[2:]],
                         [[(mock.ANY, signal.SIGTERM)], [(mock.ANY, signal.SIGINT)]])
        self.assertNotIn(None, [one.poll() for one in self.first])

    def test_the_next_pass_tells_no_program_again(self):
        self.told_once(lambda: self.record(""))

    def test_the_end_of_both_writers_tells_no_program_again(self):
        """As a pause has it, and the end of the recorder."""
        self.told_once(self.ring.stop_writers)

    def locked_between_two_passes(self, after):
        """The screen is locked so long `after` the beginning of a pass, while the recorder waits
        for the next one. That reads from the disk before it asks for the gate, and the disk is
        busy, so this takes it four seconds."""
        Path(self.cfg["bound_path"]).touch()        # this computer is paired
        passes, self.passed, self.locks = [], 10.0, 10.0 + after

        def gate(_desktop_signal):
            passes.append(self.passed)
            self.ring.stop_flag = len(passes) == 2
            return "" if self.ring.stop_flag else "a screen"

        def see_to_the_room():
            self.passed += 4 if passes else 0

        with mock.patch.object(self.ring.capture, "signal", gate), \
                mock.patch.object(self.ring, "see_to_the_room", see_to_the_room), \
                mock.patch.object(S.signal, "signal"):
            self.ring.run()
        self.assertEqual(passes, [10.0, 14.0 + after], "it comes at once")
        self.assertEqual(self.programs, self.first)
        self.ended_soon(self.first[2:])

    def test_a_lock_that_the_module_tells_ends_the_sound_before_the_next_pass(self):
        """However short a time ago the pass before has asked."""
        self.ring.capture.changed = lambda: self.passed >= self.locks
        self.locked_between_two_passes(after=0.25)

    def test_so_does_one_that_the_feeder_of_the_film_has_seen(self):
        """It ends then, which brings the next pass as well."""
        self.first[0].ended = 12.0, shared.LOCKED
        self.locked_between_two_passes(after=2.0)

    def test_a_pass_that_slept_after_its_question_begins_nothing(self):
        """The module has said what may be recorded, and then the computer goes to sleep. After the
        wake both writers would begin in front of the locked screen."""
        Path(self.cfg["bound_path"]).touch()        # this computer is paired
        self.ring.stop_writers()
        self.programs.clear()
        began = []

        def gate(_desktop_signal):
            began.append((self.passed, len(self.programs)))
            if len(began) == 1:
                self.computer_sleeps()
                return "a screen"
            self.ring.stop_flag = True
            return ""

        with mock.patch.object(self.ring.capture, "signal", gate), \
                mock.patch.object(S.signal, "signal"):
            self.ring.run()
        self.assertEqual(began, [(0.0, 0), (40.0, 0)], "the next pass comes at once")

    def test_an_answer_from_before_a_sleep_is_old(self):
        """The pass waits for the end of the film and has asked a tenth of a second before."""
        self.first[1].closes, self.first[0].ended = 4.0, (0.0, shared.LOCKED)
        self.sleeps_at = 0.6
        self.assertEqual(self.record(), ["waiting", "waiting"])
        self.assertEqual((self.asked[-2:], self.programs), ([0.5, 40.6], self.first))
        self.ended_soon(self.first[2:])

    def test_an_answer_is_old_as_well_once_the_clock_was_set_back(self):
        self.ring.lookout.begin(True)
        for self.passed in (1.0, 1.2, -3600.0, -3599.8):
            self.ring.lookout.look()
        self.assertEqual(self.asked, [1.0, -3600.0])

    def test_it_asks_before_a_turn_and_twice_a_second_while_the_pass_waits(self):
        """One answer serves both turns, as long as it is no older than that. Where a feeder has
        ended with a word, it is asked once more at that moment."""
        self.passed = 10.0
        self.record()
        self.assertEqual(self.asked, [10.0])
        self.first[1].closes, self.first[0].ended = 2.0, (10.0, shared.LOCKED)
        self.assertEqual(self.record(), ["running", "running"])
        self.assertEqual(self.asked, [10.0, 10.0, 10.5, 11.0, 11.5, 12.0])

    def test_nothing_begins_on_an_answer_from_before_the_word_of_a_feeder(self):
        """However young that answer is. The programs of the film have ended with the lock, so the
        recorder waits for none of them either."""
        self.record()
        self.assertEqual(self.asked, [], "the last pass has just asked")
        self.first[0].ended, self.locks = (0.0, shared.LOCKED), 0.0
        self.assertEqual(self.record(), ["waiting", "waiting"])
        self.assertEqual((self.asked, self.programs), ([0.0], self.first))
        self.ended_soon(self.first[2:])

    def test_an_end_without_a_word_is_a_reason_for_no_question(self):
        """The writer begins again as ever."""
        self.record()
        for code in (0, shared.NO_PICTURE, -signal.SIGTERM):
            with self.subTest(code=code):
                self.programs[-2 if code else 0].ended = 0.0, code
                started = len(self.programs)
                self.assertEqual(self.record(), ["running", "running"])
                self.assertEqual((self.asked, len(self.programs)), ([], started + 2))

    def test_a_feeder_that_the_recorder_ends_can_have_seen_the_lock(self):
        """It ends with the word instead of the signal then, and the next one would begin."""
        self.record()
        self.first[0].ended, self.locks, self.film.renew = (0.1, shared.LOCKED), 0.1, True
        self.first[1].closes = 0.0
        with mock.patch.object(self.film, "may_overlap", return_value=False):
            self.assertEqual(self.record(), ["waiting", "waiting"])
        self.assertEqual((self.passed, self.programs), (0.1, self.first))
        self.ended_soon(self.first[2:])

    def test_a_lock_while_the_next_programs_are_given_up_keeps_others_from_beginning(self):
        """Others were asked for while those had no picture yet, and their encoder needs a while."""
        feeder = Program(self, ["feeder", "video"], None)
        encoder = Program(self, ["ffmpeg", "a film"], feeder.stdout)
        self.film.ahead, encoder.closes = (encoder, feeder), 3.0
        self.film.renew, self.locks = True, 1.0
        with mock.patch.object(self.film, "goes_over", return_value=False), \
                mock.patch.object(self.film, "may_overlap", return_value=True), \
                mock.patch.object(self.film, "goes_on_until", S.now() + 60):
            self.assertEqual(self.record(), ["waiting", "waiting"])
        self.assertEqual((self.passed, self.programs), (3.0, self.first))

    def test_the_word_of_a_pause_counts_while_its_flag_is_there(self):
        """Here it is the pause of a deletion, for which no writer asks by itself. The next pass
        comes at once and hears of it, and the sound does not wait for that."""
        flag, runs = self.cfg["pause_path"], ["running", "running"]
        for named, there, word, states, programs in (
                (flag, False, shared.PAUSED, runs, 6), (None, False, shared.PAUSED, runs, 6),
                (flag, True, 0, runs, 6), (flag, True, shared.PAUSED, ["waiting", "waiting"], 4)):
            with self.subTest(named=bool(named), there=there, word=word):
                self.cfg["pause_path"] = named
                Path(flag).unlink(missing_ok=True)
                self.ring.stop_writers()
                self.programs.clear()
                self.record()
                self.passed += 1        # so the last answer is old
                film, _encoder, *sound = self.programs
                film.ended = self.passed, word
                if there:
                    Path(flag).write_text("a deletion", encoding="utf-8")
                self.assertFalse(S.person_paused(self.cfg))
                self.assertEqual((self.record(), len(self.programs)), (states, programs))
                ends = states != runs
                self.assertEqual(self.ring.lookout.locked, ends)
                self.assertEqual([len(one.told) for one in sound], [ends, ends])

    def test_a_word_that_is_over_is_forgotten(self):
        """So it brings no further question, and stops no recording for good. The lookout keeps no
        feeder that has ended either."""
        for word in (shared.LOCKED, shared.PAUSED):
            with self.subTest(word=word):
                feeder = next(one for one in reversed(self.programs) if one.args[-1] == "video")
                feeder.ended = self.passed, word
                self.assertEqual(self.record(), ["running", "running"])
                self.asked.clear()
                self.assertEqual(self.record(), ["running", "running"])
                self.assertEqual(self.asked, [])
                self.assertEqual(self.ring.lookout.feeders, [
                    one for one in self.programs if one.feeder is None and one.poll() is None])

    def test_it_does_not_ask_where_nothing_is_recorded(self):
        self.first[1].closes, self.locks = 4.0, 1.0
        self.record("")
        self.assertEqual((self.passed, self.asked), (4.0, []))

    def test_nothing_else_that_has_happened_ends_the_sound(self):
        """The next pass is to come at once, as for headphones that were plugged in. It gives the
        sound new programs, and those of now go on until then."""
        self.ring.capture.changed = lambda: True
        self.first[1].closes, self.first[0].ended = 4.0, (0.0, shared.LOCKED)
        self.assertEqual(self.record(), ["running", "running"])
        self.assertEqual([one.told for one in self.first[2:]], [[], []])

    def test_a_module_that_does_not_tell_of_it_goes_without(self):
        """`is_locked` is one of the things that a module of a package need not have."""
        del self.ring.capture.is_locked
        self.first[1].closes, self.first[0].ended = 4.0, (0.0, shared.LOCKED)
        self.assertEqual(self.record(), ["running", "running"])
        self.assertEqual([one.told for one in self.first[2:]], [[], []])

    def test_the_next_pass_comes_at_once_and_asks_for_the_gate(self):
        """Also where the module does not ask for it. That pass starts what may be recorded then."""
        Path(self.cfg["bound_path"]).touch()        # this computer is paired
        passes = []

        def gate(_desktop_signal):
            passes.append((self.passed, self.ring.lookout.locked))
            if len(passes) == 1:
                self.first[1].closes, self.first[0].ended = 4.0, (0.0, shared.LOCKED)
                self.locks = 1.0
            else:
                self.locks, self.ring.stop_flag = None, len(passes) == 3
            return "a screen"

        with mock.patch.object(self.ring.capture, "signal", gate), \
                mock.patch.object(S.signal, "signal"):
            self.ring.run()
        self.assertEqual(passes[:2], [(0.0, False), (4.0, False)])
        self.assertEqual(len(self.programs), 8, "both writers have started again")


if __name__ == "__main__":
    unittest.main()
