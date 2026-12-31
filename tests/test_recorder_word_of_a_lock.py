"""What a feeder says of a lock or a pause, whatever the recorder is doing at that moment.

A feeder ends with a word of its own once the screen has been locked (`shared.LOCKED`) or recording
has been paused (`shared.PAUSED`). The recorder is the real one here with its loop, and on X11 so is
the capture module of Linux, over stand-ins for the programs and a clock that goes on while the
recorder waits.
"""

import itertools
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import calls_linux, devices_linux, linux, shared
from jobos.client.recorder import supervisor as S
from tests import test_recorder_first_picture as pictures

NEVER = pictures.NEVER
CHANGE = pictures.T0 + 300.0
"""The end of the first period. In its first pass after that the recorder goes over to the next
film."""


class Feeder(pictures.Feeder):
    """One that looks before each picture whether it has to end, so not before its first one."""

    def poll(self):
        if super().poll() is None:
            for word, since in self.world.ends.items():
                if max(self.first, since) <= self.world.t:
                    self.code, self.ended = word, max(self.first, since)
        return self.code


class Film(pictures.Film):
    """An ffmpeg that closes its film `closes` seconds after its end was told."""

    over = NEVER

    def poll(self):
        code = super().poll()
        if code is not None:
            self.over = min(self.over, self.world.t + self.world.closes)
        return code if self.world.t >= self.over else None


class Sound(pictures.Sound):
    ended = NEVER

    def send_signal(self, number):
        super().send_signal(number)
        self.ended = min(self.ended, self.world.t)


class Locked:
    """The program that waits for the end of a lock. Its exit code is `code` then."""

    def __init__(self, world):
        self.world, self.killed = world, False

    def poll(self):
        if self.killed or self.world.ends.get(shared.LOCKED, NEVER) == NEVER:
            return self.world.answer
        return None

    def kill(self):
        self.killed = True

    def wait(self):
        return self.poll()


class World(pictures.World):
    """A recorder whose feeders end with a word from the moment on that `ends` has for it."""

    def setUp(self):
        self.ends, self.closes, self.answer, self.starts = {}, 0.0, 0, []
        super().setUp()
        self.t = CHANGE - 10

    def launch(self, command, env=None, **_options):
        what, made = (
            ("locked", Locked(self)) if "locked" in command else
            ("screen", Feeder(self, self.t + self.takes(self.t), env)) if "screen" in command else
            ("sound", Sound(self)) if "libopus" in command else
            ("film", Film(self, command[-1], self.feeder)))
        self.starts.append((self.t, what))
        self.assertLess(len(self.starts), 50, "one program is started after the other")
        if what == "screen":
            self.feeder = made
        elif what in ("film", "sound"):
            (self.films if what == "film" else self.sounds).append(made)
        return made

    def started(self, since, until=NEVER):
        """What was started from the moment `since` on, in this order, and before `until`."""
        return [what for at, what in self.starts if since <= at < until]


class OnX11(World):
    """A recorder of an X display. A program locks its screen, of which logind never hears."""

    def setUp(self):
        self.slept = 0.0
        for name, stand_in in (
                ("session_and_idleness", lambda _known: (self.login, "x11", False, False)),
                ("display_environment", lambda: {"DISPLAY": ":2"}),
                ("defaults", lambda: (("", ""), ("", ""))),
                ("awake", lambda: linux.time.monotonic() + self.slept)):
            self.enterContext(mock.patch.object(linux, name, stand_in))
        self.login = "5"
        self.enterContext(mock.patch.object(S, "display_alive", return_value=True))
        self.enterContext(mock.patch.object(shared, "sees_an_interrupt", return_value=()))
        # Nobody asks the sound server of this computer.
        for owner, name in ((devices_linux.Devices, "changed"), (devices_linux, "changes_over"),
                            (calls_linux.Users, "now")):
            self.enterContext(mock.patch.object(owner, name, return_value=None))
        super().setUp()

    def capturing_ring(self, **settings):
        class Capture(linux.Capture):
            lasting = ("audio",)

        with mock.patch.object(S, "capture_module",
                               return_value=types.SimpleNamespace(Capture=Capture)):
            return self.new_ring(capture="auto", **settings)

    def lock(self):
        self.ends[shared.LOCKED] = self.t

    def unlock(self):
        self.ends.clear()

    def locks(self, after, back=10.0, first=0.25, closes=0.0):
        """Record over a change of files. The screen is locked `after` seconds behind it and
        unlocked `back` seconds later. The next feeder has its first picture after `first` seconds,
        and an encoder takes `closes` to close its film. Holds that the sound has ended with the
        lock, that until the unlock nothing is started but the program that waits for it, and that
        both writers begin again then."""
        self.takes, self.closes = lambda began: 0.25 if began < CHANGE - 5 else first, closes
        lock, unlock = CHANGE + after, CHANGE + after + back
        self.records(unlock + 6 - self.t, (lock - self.t, self.lock),
                     (unlock - self.t, self.unlock))
        self.assertEqual([one for one in self.sounds if one.began < lock], self.sounds[:1])
        self.assertLessEqual(self.sounds[0].ended - lock, 0.375, "the sound goes on")
        self.assertEqual(self.started(lock, unlock), ["locked"])
        self.assertEqual(self.started(unlock, unlock + 2), ["screen", "film", "sound"])
        begun = [one.pictures[0] for one in self.films if one.name]
        self.assertEqual([at for at in begun if lock <= at < unlock], [], "a film of the lock")

    def afresh(self):
        self.doCleanups()
        self.setUp()


class ALockAtAChangeOfFiles(OnX11):
    def test_the_sound_ends_with_the_lock_and_nothing_begins_before_the_unlock(self):
        """Whenever the lock comes: before the next programs are started, while the recorder waits
        for their first picture, while the film before is being closed, or after all that."""
        for (first, closes), eighths in itertools.product(
                ((0.25, 0.0), (0.25, 2.0), (1.0, 2.0), (20.0, 0.0)), range(-2, 44, 3)):
            with self.subTest(first=first, closes=closes, after=eighths / 8):
                self.locks(eighths / 8, first=first, closes=closes)
            self.afresh()

    def test_the_next_feeder_can_be_the_one_that_sees_it(self):
        """The one that runs waits for its encoder, whose disk is busy, and looks at nothing. The
        next one has its first picture once the recorder has gone on."""
        self.takes = lambda began: 0.25 if began < CHANGE - 5 else 4.0
        self.records(26, (9.5, lambda: setattr(self.feeder, "first", NEVER)), (13.5, self.lock),
                     (23.5, self.unlock))
        self.assertEqual(self.started(CHANGE, CHANGE + 13.5), ["screen", "film", "locked"])
        seen = self.films[1].feeder
        self.assertEqual((seen.code, self.films[0].feeder.code), (shared.LOCKED, 0))
        self.assertLessEqual(self.sounds[0].ended - seen.ended, 0.375)


class ALockAndASleep(OnX11):
    def test_what_the_feeder_has_said_before_a_sleep_counts_after_it(self):
        """The computer goes to sleep with the lock, so the recorder has no turn in between. After
        the wake it ends both writers for that, and begins none in front of the locked screen."""
        def locks_and_sleeps():
            self.lock()
            self.feeder.poll()
            self.slept = 3600.0
            self.t += self.slept

        lock = CHANGE - 5
        self.records(3625, (5, locks_and_sleeps), (3615, self.unlock))
        self.assertEqual(self.started(lock, lock + 3610), ["locked"])
        self.assertEqual(self.started(lock + 3610), ["screen", "film", "sound"])


class ALockWhoseEndNobodyTells(OnX11):
    def test_the_recording_goes_on_once_the_program_that_waits_for_it_has_failed(self):
        """A word stops the recording for no longer than somebody can answer it. The next feeder
        looks for itself."""
        def fails():
            self.answer = linux.NO_PICTURE
            self.unlock()

        self.records(25, (5, self.lock), (5.5, fails))
        self.assertEqual(self.started(CHANGE - 5), ["locked", "screen", "film", "sound"])


if __name__ == "__main__":
    unittest.main()
