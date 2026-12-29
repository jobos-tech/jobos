"""Which programs use the sound on Windows (`jobos.client.recorder.calls_windows`), and how the
feeder of the sound tells the recorder (`jobos.client.recorder.calls.Handed`). No real device is
asked."""

import array
import ctypes
import io
import json
import os
import tempfile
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


class TheFeeder(unittest.TestCase):
    """The feeder of the sound, with a stand-in for its devices."""

    setUp = stands.Sound.setUp

    def fed(self, env):
        """What `feed_sound` gives to the loop of the feeder for its look."""
        with mock.patch.object(W.shared, "interleave") as interleave, \
                mock.patch.dict(os.environ, env):
            self.assertEqual(0, W.feed_sound(io.BytesIO()))
        return interleave.call_args.kwargs.get("look")

    def test_a_look_of_the_feeder_reaches_the_module_and_one_that_fails_leaves_the_last(self):
        with tempfile.TemporaryDirectory() as state:
            recorder, env = calls.Handed.of_recorder(state), {}
            recorder.give(env)
            look = self.fed(env)
            for found, known in (((set(), {"vlc"}), 1), (OSError, 1), ((set(), set()), 0)):
                with self.subTest(found=found), mock.patch.object(
                        calls_windows, "users", side_effect=[found]):
                    look()
                    self.assertEqual(known, len(recorder.read()[1]))

    def test_without_a_recorder_the_feeder_does_not_look(self):
        self.assertIsNone(self.fed({}))


class TheModule(stands.WithCapture):
    def test_the_recorder_reads_what_its_feeders_write(self):
        env = {}
        self.assertIsNone(self.capture.sound_users())
        self.capture.set_environment(env)
        calls.Handed.of_feeder(env).write({"chrome"}, set())
        listening, playing = self.capture.sound_users()
        self.assertEqual((1, 0), (len(listening), len(playing)))


class TheLoopOfTheFeeder(unittest.TestCase):
    def test_it_looks_every_two_seconds(self):
        clock, looks = [100.0], []

        def sleep(seconds):
            clock[0] += seconds
            if clock[0] > 107:
                raise KeyboardInterrupt

        side = mock.Mock(take=lambda count: array.array("h"))
        with self.assertRaises(KeyboardInterrupt):
            shared.interleave([side, side], io.BytesIO(), lambda: clock[0], sleep,
                              look=lambda: looks.append(round(clock[0] - 100)))
        self.assertEqual([0, 2, 4, 6], looks)


if __name__ == "__main__":
    unittest.main()
