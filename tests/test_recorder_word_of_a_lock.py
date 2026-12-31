"""What a feeder says of a lock or a pause, whatever the recorder is doing at that moment.

A feeder ends with a word of its own once the screen has been locked (`shared.LOCKED`) or recording
has been paused (`shared.PAUSED`). The recorder is the real one here with its loop, and on X11 so is
the capture module of Linux, over stand-ins for the programs and a clock that goes on while the
recorder waits.
"""

import itertools
import select
import signal
import subprocess
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client.recorder import calls_linux, devices_linux, linux, shared
from jobos.client.recorder import supervisor as S
from tests import test_recorder_first_picture as pictures
from tests import test_recorder_x11 as x11
from tests import x_stand_in

NEVER = pictures.NEVER
CHANGE = pictures.T0 + 300.0
"""The end of the first period. In its first pass after that the recorder goes over to the next
film."""


class Feeder(pictures.Feeder):
    """One that looks before each picture whether it has to end, so not before its first one. It
    says so at once (`says`), and has ended `world.files` seconds later, once it has written its
    files."""

    word = None

    def poll(self):
        if super().poll() is None:
            for word, since in self.world.ends.items() if self.word is None else ():
                if max(self.first, since) <= self.world.t:
                    self.word, self.ended = word, max(self.first, since)
            if self.word is not None and self.world.t >= self.ended + self.world.files:
                self.code = self.word
        return self.code

    def says(self):
        """What `shared.said` reads of it."""
        return self.word if self.poll() is None else self.code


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
        self.ends, self.closes, self.files, self.answer, self.starts = {}, 0.0, 0.0, 0, []
        self.enterContext(mock.patch.object(shared, "said", lambda program: (
            program.says() if isinstance(program, Feeder) else program.poll())))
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


@x11.linux_only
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

    def locks(self, after, back=10.0, first=0.25, closes=0.0, files=0.0):
        """Record over a change of files. The screen is locked `after` seconds behind it and
        unlocked `back` seconds later. The next feeder has its first picture after `first` seconds,
        an encoder takes `closes` to close its film, and a feeder `files` to write its files. Holds
        that the sound has ended with the lock, that until the unlock nothing is started but the
        program that waits for it, and that both writers begin again then."""
        self.takes = lambda began: 0.25 if began < CHANGE - 5 else first
        self.closes, self.files = closes, files
        lock, unlock = CHANGE + after, CHANGE + after + back
        self.records(unlock + 6 - self.t, (lock - self.t, self.lock),
                     (unlock - self.t, self.unlock))
        self.assertEqual([one for one in self.sounds if one.began < lock], self.sounds[:1])
        self.assertLessEqual(self.sounds[0].ended - lock, 0.375, "the sound goes on")
        self.assertEqual(self.started(lock, unlock), ["locked"])
        self.assertEqual(self.started(unlock, unlock + 2), ["screen", "film", "sound"])
        self.assertEqual(self.started(unlock + 2), [], "something has ended")
        begun = [one.pictures[0] for one in self.films if one.name]
        self.assertEqual([at for at in begun if lock <= at < unlock], [], "a film of the lock")

    def afresh(self):
        self.doCleanups()
        self.setUp()


class ALockAtAChangeOfFiles(OnX11):
    def test_the_sound_ends_with_the_lock_and_nothing_begins_before_the_unlock(self):
        """Whenever the lock comes: before the next programs are started, while the recorder waits
        for their first picture, while the film before is being closed, or after all that."""
        for (first, closes, files), eighths in itertools.product(
                ((0.25, 0.0, 0.0), (0.25, 2.0, 1.5), (1.0, 2.0, 7.0), (20.0, 0.0, 0.0)),
                range(-2, 44, 3)):
            with self.subTest(first=first, closes=closes, files=files, after=eighths / 8):
                self.locks(eighths / 8, first=first, closes=closes, files=files)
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


class ALockWhileTheDiskIsBusy(OnX11):
    def test_nobody_waits_for_the_files_of_the_feeder_and_no_signal_breaks_them_off(self):
        """It has said the word by then. It can still be at its files once the screen is back, or
        for good on a disk that never answers, and the next film begins all the same."""
        for files in (1.5, 6.0, 14.0, NEVER):
            with self.subTest(files=files):
                self.locks(-4.0, files=files)
                feeder = self.films[0].feeder
                self.assertEqual((feeder.poll(), feeder.signals),
                                 (None if files == NEVER else shared.LOCKED, []))
                self.assertGreater(self.films[-1].pictures[1], CHANGE + 11)
            self.afresh()

    def test_a_feeder_that_has_said_nothing_gets_its_signal(self):
        """Here the person pauses the recording."""
        self.files = NEVER
        self.records(10, (5, Path(self.cfg["pause_path"]).touch))
        self.assertTrue(S.person_paused(self.cfg))
        self.assertEqual([one.signals for one in (self.feeder, self.films[0], self.sounds[0])],
                         [[signal.SIGTERM], [signal.SIGINT], [signal.SIGINT]])
        self.assertLessEqual(self.sounds[0].ended - (CHANGE - 5), 0.375)
        self.assertEqual(self.started(CHANGE - 5), [])


@x11.linux_only
@x_stand_in.needs_xcb
class ThePrograms(x11.Recorder):
    """The feeder of an X display and the encoder as they are. No file of the feeder comes to its
    disk while the file `busy` is there, and `waits` is there once one of them has to wait."""

    def setUp(self):
        super().setUp()
        self.busy, self.waits = self.root / "busy", self.root / "waits"
        python = self.root / "python"
        python.write_text(f"""#!{sys.executable} -B
import os, pathlib, runpy, sys, time
comes_to_the_disk = os.fsync

def waits(handle):
    while pathlib.Path({str(self.busy)!r}).exists():
        pathlib.Path({str(self.waits)!r}).touch()
        time.sleep(0.02)
    comes_to_the_disk(handle)

os.fsync = waits
sys.argv = sys.argv[sys.argv.index("-m") + 1:]
runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)
""", encoding="utf-8")
        python.chmod(0o700)
        self.cfg["python"] = str(python)

    def locks(self):
        """Lock the screen. Holds that the word is there soon and the feeder has not ended."""
        feeder = self.video.lookout.feeders[0]
        self.server.add("light-locker", "Light-locker", box=(0, 0, *self.server.size), popup=True)
        self.assertTrue(x11.until(lambda: self.video.lookout.heard(), 5), "the word is late")
        self.assertEqual((self.video.lookout.words, feeder.poll()), ({shared.LOCKED}, None))
        return feeder

    def test_the_word_comes_before_the_feeder_waits_for_its_files(self):
        """The film is closed at once. The next one begins while that feeder still waits, and the
        file that it was writing is whole in the end."""
        self.start()
        self.assertTrue(x11.until(lambda: self.video.output_bytes() > 5000))
        window = self.server.add("editor", "Editor", box=(0, 0, 40, 30))
        self.busy.touch()
        self.server.manage(window, _NET_ACTIVE_WINDOW=(window,))
        self.assertTrue(x11.until(self.waits.exists))
        film, feeder = self.video.proc, self.locks()
        began = time.monotonic()
        self.video.stop()
        self.assertLess(time.monotonic() - began, S.STOP_SECONDS)
        self.assertEqual((film.poll() in (0, 255), feeder.poll()), (True, None))
        [path] = self.files()
        self.assertGreater(self.probed(path)[2], 0)
        self.server.end(next(reversed(self.server.windows)))
        self.video.lookout.forget()
        self.cfg["python"] = None       # the disk takes the files of the next feeder
        self.video.start()
        self.assertTrue(x11.until(lambda: self.files()[-1] != path
                                  and self.files()[-1].stat().st_size > 5000))
        self.assertEqual((self.video.lookout.heard(), feeder.poll()), (set(), None))
        self.video.stop()
        self.busy.unlink()
        self.assertEqual(feeder.wait(20), shared.LOCKED)
        self.assertEqual(self.log(), "")
        told = Path(self.cfg["state_dir"], "front")
        self.assertEqual([one.name for one in told.iterdir() if one.suffix == ".tmp"], [])
        self.assertEqual(files.read_json(told / "now.json")["front"]["name"], "Editor")

    def test_it_comes_while_the_feeder_waits_for_its_first_file(self):
        self.busy.touch()
        self.start()
        self.assertTrue(x11.until(self.waits.exists))
        feeder = self.locks()
        self.busy.unlink()
        self.assertEqual(feeder.wait(20), shared.LOCKED)

    def test_it_comes_while_the_encoder_takes_no_picture(self):
        """The film is on the busy disk as well. The feeder is in the middle of a picture then, and
        its loop looks for nothing."""
        self.server.size = 321, 181
        self.screen("testsrc2=size=321x181", real=True)
        self.video, _sound = self.writers()
        with open(self.root / "recorder.log", "a", encoding="utf-8") as log:
            feeder = subprocess.Popen(self.video.feeder_command(), env=self.video._env(),
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log)
        for end in (feeder.wait, feeder.stdout.close, feeder.kill):
            self.addCleanup(end)
        self.video.lookout.feeders.append(feeder)
        import fcntl
        fcntl.fcntl(feeder.stdout, fcntl.F_SETPIPE_SZ, 4096)        # less than a picture needs
        self.assertTrue(select.select([feeder.stdout], [], [], 60)[0])
        self.locks()
        ends = threading.Timer(30, feeder.kill)     # one that goes on for ever
        ends.start()
        self.addCleanup(ends.cancel)
        rest = feeder.stdout.read()
        self.assertLess(len(rest), 2 * 320 * 180 * 4, "a picture from behind the lock")
        self.assertEqual(feeder.wait(20), shared.LOCKED)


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
