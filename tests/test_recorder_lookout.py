"""A lock of the screen while a pass of the recorder waits for a program (`supervisor.Lookout`)."""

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
    """The person locks the screen `locks` seconds into the test."""

    def setUp(self):
        super().setUp()
        self.passed, self.locks, self.asked, self.programs = 0.0, None, [], []
        clocks = types.SimpleNamespace(**{**vars(time), "sleep": self.sleep, **dict.fromkeys(
            ("time", "monotonic", "perf_counter"), self.now)})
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

    def now(self):
        return T0 + 100 + self.passed

    def sleep(self, seconds):
        self.passed = round(self.passed + seconds, 3)
        if self.passed > 60:
            raise AssertionError("the pass goes on without an end")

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
        programs end, and those of the file before. The module does not hear of a feeder that has
        ended: it would take that for a fault."""
        for windows in (False, True):
            with self.subTest(windows=windows), mock.patch.object(S, "WINDOWS", windows):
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
        self.assertEqual(self.asked, [0.1, 0.6, 1.1])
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

    def test_what_a_feeder_still_has_gets_a_file(self):
        """One that goes on from file to file is told to end as well. A new encoder takes what it
        delivers until then, and no other feeder begins."""
        feeder, encoder = self.first[2:]
        feeder.closes, encoder.closes, self.sound.cut, self.locks = 5.0, 3.0, True, 1.0
        with mock.patch.object(self.sound, "feeder_goes_on", return_value=True):
            self.record()
        self.assertEqual([one.feeder for one in self.programs[4:]], [feeder])
        self.ended_soon([feeder])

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

    def test_it_asks_twice_a_second_and_only_while_it_waits(self):
        self.record()
        self.assertEqual(self.asked, [])
        self.first[1].closes, self.first[0].ended = 4.0, (0.0, shared.LOCKED)
        self.assertEqual(self.record(), ["running", "running"])
        self.assertEqual(self.asked, [0.1, 0.6, 1.1, 1.6, 2.1, 2.6, 3.1, 3.6])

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
