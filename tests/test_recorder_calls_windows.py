"""Which programs use the sound on Windows (`jobos.client.recorder.calls_windows`), and how the
feeder of the sound tells the recorder (`jobos.client.recorder.calls.Handed`). No real device is
asked."""

import array
import contextlib
import ctypes
import io
import json
import os
import tempfile
import threading
import unittest
from ctypes import POINTER, c_int, c_uint32, c_void_p
from pathlib import Path
from unittest import mock

from jobos import uninstall
from jobos.client.recorder import calls, calls_windows, shared, supervisor
from jobos.client.recorder import windows as W
from tests import test_recorder_windows as stands

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TEAMS = r"C:\Program Files\WindowsApps\MSTeams_1.2_x64__8wekyb3d8bbwe"
PYTHON = r"C:\Users\user\AppData\Roaming\uv\python\cpython-3.13\python.exe"
HOME = r"C:\WINDOWS"
OWN, SYSTEM = 700, 0


def setUpModule():
    """A thread reads for the recorder what a feeder has written. The recorder waits for it for a
    quarter of a second, and these tests for as long as their computer needs."""
    unittest.enterModuleContext(mock.patch.object(calls, "WAIT_SECONDS", 60))


class Counted(stands.Com):
    """An object that counts how often it was handed out."""

    given = 0

    def into(self, out):
        self.given += 1
        return super().into(out)


class Sessions:
    """Stands in for the devices of a computer and for the sessions on each: rows of the process and
    of whether something runs in it (1), nothing does (0), or the session is over (2)."""

    def __init__(self, recording, playing):
        self.devices = {W.RECORD: recording, W.RENDER: playing}
        self.objects, self.failing, self.asked = [], None, []
        self.enumerator = self.com({3: ((c_int, c_uint32, POINTER(c_void_p)), self.active)})

    def com(self, methods):
        self.objects.append(Counted(methods))
        return self.objects[-1]

    def listed(self, make, rows):
        """A collection, whose objects are made when they are asked for."""
        def count(out):
            out[0] = len(rows)
            return 0

        return self.com({3: ((POINTER(c_uint32),), count),
                         4: ((c_uint32, POINTER(c_void_p)),
                             lambda number, out: make(rows[number]).into(out))})

    def active(self, flow, state, out):
        self.asked.append((flow, state))
        if self.failing == "devices":
            return stands.FAILED
        return self.listed(self.device, self.devices[flow]).into(out)

    def device(self, rows):
        def activate(interface, context, parameters, out):
            if self.failing == rows:
                return stands.FAILED
            self.asked.append((ctypes.string_at(interface, 16), context))
            return manager.into(out)

        manager = self.com({5: ((POINTER(c_void_p),), self.listed(self.session, rows).into)})
        return self.com({3: ((c_void_p, c_uint32, c_void_p, POINTER(c_void_p)), activate)})

    def session(self, row):
        process, running = row

        def number(value):
            def give(out):
                out[0] = value
                return 0
            return (POINTER(c_uint32),), give

        def other(interface, out):
            self.asked.append(ctypes.string_at(interface, 16))
            return control.into(out)

        control = self.com({14: number(process)})
        return self.com({0: ((c_void_p, POINTER(c_void_p)), other), 3: number(running)})


class WhoUsesTheSound(unittest.TestCase):
    PATHS = {501: CHROME, 502: CHROME, 503: CHROME.upper(), 600: rf"{TEAMS}\ms-teams.exe",
             601: rf"{TEAMS}\ms-teams_modulehost.exe", OWN: PYTHON, 701: PYTHON,
             800: r"C:\Windows\System32\svchost.exe", 801: r"C:\Windows\System32\rundll32.exe",
             900: ""}

    def setUp(self):
        if not hasattr(ctypes, "WINFUNCTYPE"):
            for name, stand_in in (("WINFUNCTYPE", ctypes.CFUNCTYPE), ("HRESULT", stands.Result)):
                self.enterContext(mock.patch.object(ctypes, name, stand_in, create=True))
        self.enterContext(mock.patch.object(calls_windows, "file_of", self.PATHS.__getitem__))
        self.enterContext(mock.patch.object(calls_windows.os, "getpid", return_value=OWN))
        self.enterContext(mock.patch.dict(os.environ, {"SystemRoot": HOME}))

    def users(self, recording, playing, failing=None):
        self.sessions = Sessions(recording, playing)
        self.sessions.failing = failing
        try:
            return calls_windows.users(c_void_p(self.sessions.enumerator.address))
        finally:
            # Also where something fails, what was handed out is given back.
            for one in self.sessions.objects:
                self.assertEqual(one.given, one.released)

    def named(self, *files):
        return {calls_windows.program(file, HOME) for file in files}

    def test_the_processes_of_a_browser_are_one_program_on_whatever_device(self):
        found = self.users([[(501, 1)], [(600, 0)]], [[], [(503, 1), (800, 0)]])
        self.assertEqual((self.named(CHROME), self.named(CHROME)), found)
        self.assertEqual(1, len(self.named(CHROME)))

    def test_a_session_in_which_nothing_runs_is_no_use(self):
        self.assertEqual((set(), set()), self.users([[(501, 0)]], [[(501, 2)]]))

    def test_a_calling_program_can_listen_and_play_in_two_processes(self):
        listening, playing = self.users([[(601, 1)]], [[(600, 1)]])
        self.assertEqual(listening, playing)
        self.assertEqual(1, len(listening))

    def test_each_program_of_windows_itself_is_one(self):
        listening, playing = self.users([[(800, 1)]], [[(801, 1)]])
        self.assertEqual(set(), listening & playing)
        self.assertEqual((1, 1), (len(listening), len(playing)))

    def test_jobos_and_the_sounds_of_windows_do_not_count(self):
        """Another recorder of JobOS on this computer reads the same devices without an end."""
        rows = [[(OWN, 1), (701, 1), (SYSTEM, 1)]]
        self.assertEqual((set(), set()), self.users(rows, rows))

    def test_a_program_that_cannot_be_looked_at_does_not_count(self):
        self.assertEqual((set(), self.named(CHROME)), self.users([[(900, 1)]], [[(501, 1)]]))

    def test_a_device_that_does_not_answer_is_passed_over(self):
        gone = [(600, 1)]
        self.assertEqual((self.named(CHROME), set()),
                         self.users([gone, [(501, 1)]], [], failing=gone))

    def test_without_the_list_of_devices_nothing_is_known(self):
        with self.assertRaises(OSError):
            self.users([], [], failing="devices")

    def test_windows_is_asked_for_what_runs_through_the_right_interfaces(self):
        self.users([[(501, 1)]], [])
        manager, control = (bytes(W.GUID(text)) for text in (
            "77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f", "bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"))
        self.assertEqual([(1, 1), (manager, 23), control, (0, 1)], self.sessions.asked)


class WhatTheFeederHandsOn(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.recorder = calls.Handed.of_recorder(self.state)
        self.t = 1_767_000_000.0
        self.enterContext(mock.patch.object(calls.time, "time", lambda: self.t))

    def feeder(self):
        env = {}
        self.recorder.give(env)
        return calls.Handed.of_feeder(env)

    def test_the_recorder_knows_a_program_again_also_from_the_next_feeder(self):
        self.feeder().write({"chrome"}, {"chrome", "vlc"})
        listening, playing = self.recorder.read()
        self.assertTrue(listening < playing)
        self.assertEqual((1, 2), (len(listening), len(playing)))
        self.feeder().write({"chrome"}, set())
        self.assertEqual((listening, set()), self.recorder.read())

    def test_the_file_names_no_program_and_cannot_be_tried_with_names_afterward(self):
        self.feeder().write({"chrome"}, {"chrome"})
        text = (self.state / "front" / "sound.json").read_text(encoding="utf-8")
        self.assertNotIn("chrome", text)
        self.assertNotIn(self.recorder.key, text)
        first = self.recorder.read()
        calls.Handed.of_feeder({"JOBOS_SOUND_USERS": str(self.recorder.path),
                                "JOBOS_SOUND_KEY": calls.Handed.of_recorder(self.state).key}
                               ).write({"chrome"}, {"chrome"})
        self.assertNotEqual(first, self.recorder.read(), "each recorder has a key of its own")

    def test_it_says_nothing_of_the_present_when_it_is_old(self):
        self.assertIsNone(self.recorder.read(), "there is none yet")
        self.feeder().write({"chrome"}, set())
        for age, known in ((19.9, True), (20, False), (-19.9, True), (-20, False)):
            with self.subTest(age=age):
                self.t = 1_767_000_000.0 + age
                self.assertIs(known, self.recorder.read() is not None)

    def test_it_is_written_when_something_has_changed_and_else_every_ten_seconds(self):
        feeder, at = self.feeder(), []
        for listening in (["a"],) * 7 + (["a", "b"], ["b", "a"]):
            feeder.write(listening, [])
            at.append(shared.read(self.recorder.path)["at"] - 1_767_000_000)
            self.t += 2
        self.assertEqual([0, 0, 0, 0, 0, 10, 10, 14, 14], at)
        self.t -= 3600
        feeder.write(["a", "b"], [])
        self.assertEqual(self.t, shared.read(self.recorder.path)["at"], "the clock was set back")

    def test_it_tells_whether_the_microphone_is_open_for_calls_alone(self):
        self.assertFalse(self.recorder.headset(), "nothing was written yet")
        feeder = self.feeder()
        for headset in (False, True, False, True):
            feeder.write({"chrome"}, set(), headset)
            self.assertIs(self.recorder.headset(), headset, "a change is written at once")
        self.t += 20
        self.assertFalse(self.recorder.headset(), "that is old")
        feeder.write({"chrome"}, set())
        self.assertFalse(self.recorder.headset())
        shared.save(self.recorder.path, {"at": self.t, "listening": [], "playing": []})
        self.assertFalse(self.recorder.headset(), "by a feeder that does not know of it")

    def test_the_recorder_goes_on_while_the_file_takes_long_to_open(self):
        """That was up to 23 seconds on a Windows computer whose processors other programs took. The
        recorder goes by what it has read before, for as long as that says something of the
        present, and one thread at a time waits for the file."""
        feeder, there, read, opens = self.feeder(), threading.Event(), shared.read, []
        feeder.write({"chrome"}, set(), True)
        before = self.recorder.read()
        self.assertEqual(len(before[0]), 1)
        feeder.write(set(), set())

        def takes_long(path):
            opens.append(path)
            there.wait(5)
            return read(path)
        with mock.patch.object(shared, "read", takes_long), \
                mock.patch.object(calls, "WAIT_SECONDS", 0.01):
            self.assertEqual((self.recorder.read(), self.recorder.headset()), (before, True))
            self.t += 20
            self.assertIsNone(self.recorder.read(), "that is old")
            self.t -= 20
            there.set()
            self.recorder.reads.join(60)
            self.assertEqual(len(opens), 1)
        self.assertEqual((self.recorder.read(), self.recorder.headset()), ((set(), set()), False))

    def test_the_recorder_makes_nothing_and_the_feeder_the_directory_where_it_can(self):
        """What stands in the way there ends neither of them."""
        self.assertEqual([], list(self.state.iterdir()))
        front = self.recorder.path.parent
        front.write_text("a file in the place of the directory")
        self.feeder().write({"chrome"}, set())
        self.assertIsNone(self.recorder.read())
        front.unlink()
        self.feeder().write({"chrome"}, set())
        self.assertIsNotNone(self.recorder.read())

    def test_what_could_not_be_written_is_written_by_the_next_look(self):
        feeder = self.feeder()
        with mock.patch.object(shared, "save", side_effect=PermissionError):
            feeder.write(["a"], [])
        self.assertIsNone(self.recorder.read())
        feeder.write(["a"], [])
        self.assertIsNotNone(self.recorder.read())

    def test_a_damaged_file_says_nothing(self):
        self.recorder.path.parent.mkdir()
        for text in ("", "[]", "{}", '{"at": "now", "listening": [], "playing": []}',
                     json.dumps({"at": self.t, "listening": []}),
                     json.dumps({"at": self.t, "listening": 5, "playing": []})):
            with self.subTest(text=text):
                self.recorder.path.write_text(text, encoding="utf-8")
                self.assertIsNone(self.recorder.read())

    def test_what_a_feeder_left_unfinished_goes_and_so_does_the_file_with_jobos(self):
        """Windows ends a feeder without a warning, also in the middle of a write."""
        left = self.recorder.path.with_name("sound.json.ab_9xy01.tmp")
        left.parent.mkdir()
        left.touch()
        supervisor.remove_leftovers({
            "root": str(self.state), "state_dir": str(self.state),
            "status_path": str(self.state / "status.json")})
        self.assertFalse(left.exists())
        self.assertIn(self.recorder.path.name, uninstall.FRONT_FILES)

    def test_a_feeder_that_somebody_runs_by_hand_tells_nobody(self):
        env = {}
        self.recorder.give(env)
        for known in env:
            self.assertIsNone(calls.Handed.of_feeder({known: env[known]}))


class Told(unittest.TestCase):
    """A recorder that waits for what the feeder of the sound finds, and stand-ins for the
    devices."""

    def setUp(self):
        stands.Sound.setUp(self)
        self.recorder, self.env = calls.Handed.of_recorder(
            self.enterContext(tempfile.TemporaryDirectory())), {}
        self.recorder.give(self.env)
        self.near = mock.Mock(others=None, for_calls=False)


class TheLooks(Told):
    def looks(self, *found):
        """Let the feeder's thread make these looks. Returns how many programs the recorder knows to
        play after each, and for how long the thread rested then."""
        known, rested = [], []

        def wait(seconds):
            rested.append(seconds)
            known.append(len((self.recorder.read() or ((), ()))[1]))
            return len(known) == len(found)

        with mock.patch.object(calls_windows, "users", side_effect=found) as self.asked:
            W.tell_users(calls.Handed.of_feeder(self.env), mock.Mock(wait=wait), self.near)
        return known, rested

    def test_a_look_reaches_the_module_and_one_that_fails_leaves_the_last(self):
        with contextlib.redirect_stderr(io.StringIO()):
            known, rested = self.looks((set(), {"vlc"}), OSError(5, "refused"), (set(), set()))
        self.assertEqual((known, rested), ([1, 1, 0], [2, 2, 2]))

    def test_a_look_reaches_the_microphone_before_it_is_written(self):
        """The disk can take a while, and a call goes on meanwhile."""
        self.near.for_calls = True
        with mock.patch.object(W, "running", lambda: 7.0), \
                mock.patch.object(shared, "save", side_effect=lambda path, what: (
                    self.assertEqual(self.near.others, ({"teams"}, 7.0)),
                    self.assertTrue(what["headset"]))) as save:
            self.looks(({"teams"}, set()))
        save.assert_called_once()
        with contextlib.redirect_stderr(io.StringIO()):
            self.looks(OSError(5, "refused"))
        self.assertEqual(self.near.others, ({"teams"}, 7.0), "one that fails leaves the last")

    def test_a_look_that_fails_ends_nothing_and_is_in_the_log_once(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            known, _ = self.looks(OSError(5, "refused"), OSError(5, "refused"), ValueError("odd"),
                                  (set(), {"vlc"}))
        self.assertEqual(known, [0, 0, 0, 1])
        self.assertEqual(said.getvalue().splitlines(), [
            "who uses the sound is not known: OSError: [Errno 5] refused",
            "who uses the sound is not known: ValueError: odd"])

    def test_the_thread_begins_and_ends_com_for_itself(self):
        """Windows keeps that by the thread, and an object of another one is not its own."""
        self.looks((set(), set()), (set(), set()))
        self.assertEqual(self.devices.threads, [("begun", threading.get_ident()),
                                                ("ended", threading.get_ident())])
        self.assertEqual((len(self.devices.created), self.devices.enumerator.released), (1, 1))
        self.assertEqual([one.args[0].value for one in self.asked.call_args_list],
                         [self.devices.enumerator.address] * 2)


class TheFeeder(Told):
    """The feeder of the sound with both of its threads. Time passes in the loop that reads the
    devices, and wherever that one waits. The devices deliver with it and keep what they were asked
    to, the last five seconds."""

    def setUp(self):
        super().setUp()
        self.changed, self.hundredths, self.longest = threading.Condition(), 0, 20_000
        # The seconds that a look takes, how many were made, when the present one is over, and the
        # thread that makes it.
        self.lasts, self.looked, self.ends, self.looker = 0.0, 0, None, None
        self.over = False       # whether a look that goes on is to be over at once
        self.looks, self.listens = 2, lambda: {"teams"}     # how many to wait for, and who listens
        interleave, self.loop = shared.interleave, threading.current_thread()
        for module, name, stand_in in (
                (W, "running", self.now), (W, "clock", self.now), (calls, "LOOK_SECONDS", 0),
                (W, "session_state", lambda: (True, False)),
                (calls_windows, "users", self.users),
                (W.shared, "interleave", lambda sides, out, **more: interleave(
                    sides, out, self.now, self.passes, wall=self.now, **more))):
            self.enterContext(mock.patch.object(module, name, stand_in))

    def now(self):
        return self.hundredths / 100

    def passes(self, seconds):
        self.assertLess(self.hundredths, 30_000, "the feeder writes nothing")
        with self.changed:
            for _ in range(round(seconds * 100)):
                self.hundredths += 1
                for name, sign in ("speakers", 1), ("microphone", -1):
                    waiting = self.devices.packets[name]
                    waiting.append((stands.samples(*[sign * self.hundredths] * 480), 0,
                                    self.now() - 0.01))
                    del waiting[:-100 * W.BUFFER_SECONDS]
            self.changed.notify_all()
            if self.looker not in (None, self.loop):
                # The other thread has its turn where its look is over by now.
                self.changed.wait_for(lambda: self.now() < self.ends, 60)
            elif self.expected:         # and so has it at the beginning
                self.expected = False
                self.changed.wait_for(lambda: self.looker, 30)

    def users(self, _enumerator):
        with self.changed:
            self.looker, self.ends = threading.current_thread(), self.now() + self.lasts
            self.changed.notify_all()
            if self.looker is self.loop:
                self.passes(self.lasts)
            self.changed.wait_for(lambda: self.over or self.now() >= self.ends, 60)
            self.looked += 1
            if self.looked > self.looks + 1:
                raise SystemExit        # of a thread that should have ended before
            return self.listens(), {f"player {number}" for number in range(self.looked)}

    def write(self, data):
        """The other end of the feeder's pipe. It is gone in the middle of the third look."""
        with self.changed:
            if (self.looked == self.looks and self.now() < self.ends or self.looked > self.looks
                    or self.hundredths >= self.longest):
                raise BrokenPipeError
        self.written.extend(array.array("h", data))

    def feeds(self, env):
        """Both sides of what the feeder writes."""
        self.written, self.expected = array.array("h"), bool(env)
        with mock.patch.dict(os.environ, env):
            self.assertEqual(W.feed_sound(mock.Mock(write=self.write)), 0)
        return self.written[::2], self.written[1::2]

    def last_look(self):
        """Let the look that goes on be over, and see its thread end."""
        with self.changed:
            self.over = True
            self.changed.notify_all()
        if self.looker is not self.loop:
            self.looker.join(60)
        return self.looker.is_alive(), self.looked

    def test_no_sound_is_lost_however_long_a_look_takes(self):
        """Windows can take seconds for the answer, and the disk for what is written of it."""
        for self.lasts in (0.5, 1.0, 2.5, 60):
            self.looked, self.looker, self.over, self.hundredths = 0, None, False, 0
            far, near = self.feeds(self.env)
            waited_for, known = not self.looker.is_alive(), self.recorder.read()
            last = self.last_look()
            with self.subTest(self.lasts):
                for side, sign in (far, 1), (near, -1):
                    heard = [0, *(sign * value for value in side[::480])]
                    self.assertEqual([(one, other) for one, other in zip(heard, heard[1:])
                                      if other != one + 1], [], "from where to where it is lost")
                self.assertGreater(len(far) / shared.RATE, 2 * self.lasts - 0.2)
                self.assertEqual(list(map(len, known)), [1, 2], "what the second look has found")
                self.assertEqual((waited_for, last), (False, (False, 3)),
                                 "the feeder waits for no look at its end, and none follows it")
                self.assertTrue(self.looker.daemon, "nor does its process wait")

    def test_a_hold_up_of_seconds_silences_only_what_windows_had_no_room_for(self):
        """As where the process has no turn, or the pipe to ffmpeg is full. Each side is in its
        place, before the hold-up and behind it."""
        self.longest, write = 2_000, self.write
        for held_up, lost in ((3, 0), (4.9, 0), (6.7, 1.7)):
            with self.subTest(held_up=held_up):
                self.hundredths, waits = 0, [held_up]

                def slow(data):
                    if waits and self.now() > 4:
                        self.passes(waits.pop())
                    write(data)
                self.write = slow
                for side, sign in zip(self.feeds({}), (1, -1)):
                    said = [sign * value for value in side[::480]]
                    self.assertGreater(len(said), 1950)
                    self.assertEqual({at - value for at, value in enumerate(said, 1) if value}, {0})
                    self.assertAlmostEqual(said.count(0) / 100, lost, delta=0.05)

    def test_the_microphone_of_bluetooth_headphones_is_open_for_a_call(self):
        """From 10 to 20 seconds another program listens. The own voice is there from the look that
        finds it, which takes a second here, and for ten seconds more. The headphones take 1.5
        seconds to change over. The far side goes on meanwhile, and each side is in its place."""
        self.devices.found_by["microphone"] = "BTHHFENUM"
        self.devices.starting = lambda name: name == "microphone" and self.passes(1.5)
        self.lasts, self.looks, self.longest = 1.0, 60, 4_500
        self.listens = lambda: {"teams"} if 10 <= self.now() < 20 else set()
        far, near = self.feeds(self.env)
        self.last_look()
        self.assertEqual(len(far), len(near))
        heard = [0, *far[::480]]
        self.assertEqual(heard, list(range(len(heard))))
        spoken = [(at, -value) for at, value in enumerate(near[::480], 1) if value]
        self.assertLessEqual(max(abs(at - value) for at, value in spoken), 10)
        self.assertTrue(1150 < spoken[0][0] < 1400, spoken[0])
        self.assertTrue(3000 < spoken[-1][0] < 3250, spoken[-1])
        self.assertEqual(len(spoken), spoken[-1][0] - spoken[0][0] + 1, "without a gap")
        self.assertTrue(self.recorder.headset())

    def test_without_a_recorder_the_feeder_does_not_look(self):
        self.longest = 300
        far, _ = self.feeds({})
        self.assertEqual((self.looked, self.looker), (0, None))
        self.assertEqual(self.devices.threads, [("begun", threading.get_ident())],
                         "it has no other thread that uses Windows' objects")
        self.assertGreater(len(far), 2 * shared.RATE)


class TheModule(stands.WithCapture):
    def test_the_recorder_reads_what_its_feeders_write(self):
        env = {}
        self.assertIsNone(self.capture.sound_users())
        self.capture.set_environment(env)
        calls.Handed.of_feeder(env).write({"chrome"}, set())
        listening, playing = self.capture.sound_users()
        self.assertEqual((1, 0), (len(listening), len(playing)))

    def test_the_report_says_that_the_microphone_is_open_for_calls_alone(self):
        env = {}
        self.capture.set_environment(env)
        self.assertNotIn("headset", self.capture.report([]))
        for headset in (True, False):
            calls.Handed.of_feeder(env).write({"chrome"}, set(), headset)
            self.assertEqual(self.capture.report([]).get("headset"), headset or None)


if __name__ == "__main__":
    unittest.main()
