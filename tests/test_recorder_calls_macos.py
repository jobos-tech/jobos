"""Which programs use the sound on a Mac (`jobos.client.recorder.calls_macos`): what stands for a
program, and the way of an answer from the helper application to the recorder."""

import array
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import calls, calls_macos, macos, shared
from tests import test_leave_out_mac as left_out
from tests import test_recorder_macos as stands

CHROME = "/Applications/Google Chrome.app"
HELPER = (f"{CHROME}/Contents/Frameworks/Google Chrome Framework.framework/Versions/140/Helpers/"
          "Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper")
CALLS = left_out.HELPER / "Calls.swift"


def said(*rows):
    """What the application says: rows of a path, whether it listens, and whether it plays. Each
    is a process of its own."""
    return json.dumps([{"path": path, "process": number, "listens": listens, "plays": plays}
                       for number, (path, listens, plays) in enumerate(rows, 1)]).encode()


def setUpModule():
    """As in `test_recorder_calls_windows`."""
    unittest.enterModuleContext(mock.patch.object(calls, "WAIT_SECONDS", 60))


class WhatStandsForAProgram(unittest.TestCase):
    def test_it_is_the_outermost_application_or_the_file_itself(self):
        for path, program in (
                (HELPER, CHROME),
                (f"{CHROME}/Contents/MacOS/Google Chrome", CHROME),
                ("/Applications/Firefox.app/Contents/MacOS/plugin-container.app/Contents/MacOS/"
                 "plugin-container", "/Applications/Firefox.app"),
                ("/Users/user/Applications/Talk.APP/Contents/MacOS/Talk",
                 "/Users/user/Applications/Talk.APP"),
                ("/usr/libexec/avconferenced", "/usr/libexec/avconferenced 7"),
                ("/Users/user/my.apps/talk", "/Users/user/my.apps/talk 7")):
            with self.subTest(path=path):
                self.assertEqual(program, calls_macos.program(path, 7))

    def test_who_listens_and_who_plays(self):
        listening, playing = calls_macos.users(said(
            (HELPER, True, True), (f"{CHROME}/Contents/MacOS/Google Chrome", False, True),
            ("/usr/bin/afplay", False, True), ("/usr/libexec/corespeechd", True, False)))
        self.assertEqual({CHROME, "/usr/libexec/corespeechd 4"}, listening)
        self.assertEqual({CHROME, "/usr/bin/afplay 3"}, playing)

    def test_two_programs_that_play_through_one_file_of_macos_are_two(self):
        """So a call in one of them is over although the other plays on."""
        webkit = "/System/Volumes/Preboot/Cryptexes/OS/WebKit.framework/com.apple.WebKit.GPU"
        listening, playing = calls_macos.users(said((webkit, True, True), (webkit, False, True)))
        self.assertEqual((listening, len(playing)), ({f"{webkit} 1"}, 2))

    def test_jobos_does_not_count_wherever_it_lies(self):
        for home in ("/Users/user/Library/Application Support/jobos/", "/tmp/another/"):
            path = f"{home}{macos.BUNDLE}/{macos.PROGRAM}"
            self.assertEqual((set(), set()), calls_macos.users(said((path, True, True))))

    def test_a_program_of_macos_that_records_is_in_no_call(self):
        """macOS 27.2 says that the first two play while they record a sound."""
        apps = "/System/Applications"
        listening, playing = calls_macos.users(said(
            (f"{apps}/QuickTime Player.app/Contents/MacOS/QuickTime Player", True, True),
            (f"{apps}/VoiceMemos.app/Contents/MacOS/VoiceMemos", True, True),
            ("/usr/libexec/replayd", True, False),
            (f"{CHROME}/Contents/MacOS/Google Chrome", True, True)))
        self.assertEqual(({CHROME}, {CHROME}), (listening, playing))

    def test_anything_else_is_no_answer(self):
        for text in (b"", b"{", b"5", b'{"path": 5}', b"[5]", b'[{"path": 5}]', b"[{}]",
                     b'[{"path": "/usr/bin/afplay", "process": 7, "plays": true}]',
                     b'[{"path": "/usr/bin/afplay", "listens": false, "plays": true}]',
                     b"\xff\xfe"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                calls_macos.users(text)


class TheWayToTheRecorder(unittest.TestCase):
    """The feeder of the sound, with a script in the application's place."""

    program = stands.Feeders.program

    def setUp(self):
        self.state = self.enterContext(tempfile.TemporaryDirectory())
        self.recorder = calls.Handed.of_recorder(self.state)

    def told(self):
        """What the recorder reads, as soon as it is written: the feeder does that beside the
        sound."""
        for _ in range(500):
            if (users := self.recorder.read()) is not None:
                return users
            threading.Event().wait(0.02)
        self.fail("nothing was written")

    def taken(self, sound):
        """Wait until no word of the application is left that nobody has taken."""
        for _ in range(500):
            if sound.said.empty():
                return
            threading.Event().wait(0.01)
        self.fail("nobody takes what the application says")

    def heard(self, *packets, env=None):
        """The samples of the first side after the application has written these packets."""
        def packet(side, data):
            return bytes([side]) + (len(data) // 2).to_bytes(4, "little") + data

        given = {}
        self.recorder.give(given)
        with mock.patch.dict(os.environ, given if env is None else env):
            sound = macos.Sound(self.program('#!/bin/sh\ncat "$0.data"\nexec sleep 30\n',
                                             b"".join(packet(*one) for one in packets)))
        self.sound = sound
        sound.keep()
        self.addCleanup(sound.process.wait)
        self.addCleanup(sound.process.kill)
        for _ in range(500):
            sound.deliver()
            if len(sound.sides[0].samples) >= sum(len(data) // 2 for side, data in packets
                                                  if side == 0):
                break
            threading.Event().wait(0.02)
        return list(sound.sides[0].samples)

    ONE, TWO = array.array("h", [7, 7]).tobytes(), array.array("h", [8]).tobytes()

    @unittest.skipIf(sys.platform == "win32", "the application's stand-in is a shell script")
    def test_the_recorder_reads_what_came_between_the_samples(self):
        users = said((HELPER, True, True), ("/usr/bin/afplay", False, True))
        users += b" " * (len(users) % 2)
        self.assertEqual([7, 7, 8], self.heard((0, self.ONE), (2, users), (0, self.TWO)))
        listening, playing = self.told()
        self.assertTrue(listening < playing)
        self.assertEqual((1, 2), (len(listening), len(playing)))

    @unittest.skipIf(sys.platform == "win32", "the application's stand-in is a shell script")
    def test_the_sound_does_not_wait_for_the_disk(self):
        """Three times the application says who plays, and the disk is not ready with the first word
        until all the sound has come. Of the others only the last one is written then."""
        ready, written = threading.Event(), []
        self.addCleanup(ready.set)

        def save(path, what):
            written.append(len(what["playing"]))
            ready.wait(20)

        packets = [(0, self.ONE)]
        for count in (1, 2, 3):
            users = said(*[(f"/usr/bin/player{number}", False, True) for number in range(count)])
            packets += [(2, users + b" " * (len(users) % 2)), (0, self.TWO)]
        with mock.patch.object(shared, "save", save):
            self.assertEqual([7, 7, 8, 8, 8], self.heard(*packets))
            ready.set()
            for _ in range(500):
                if written[-1:] == [3]:
                    break
                threading.Event().wait(0.02)
        self.assertEqual(written[-1:], [3])
        self.assertLess(len(written), 3, "a word that was overtaken is not written")

    def test_a_word_that_is_none_does_not_end_the_others(self):
        given = {}
        self.recorder.give(given)
        with mock.patch.dict(os.environ, given):
            sound = macos.Sound("program")
        sound.said.put(b"{]")
        self.taken(sound)
        sound.said.put(said((HELPER, True, True)))
        self.assertEqual((1, 1), tuple(map(len, self.told())))

    @unittest.skipIf(sys.platform == "win32", "the application's stand-in is a shell script")
    def test_an_answer_that_is_none_costs_no_sound(self):
        for users, env in ((b"{]", None), (said((HELPER, True, True)) + b" ", {})):
            with self.subTest(users=users), mock.patch.dict(os.environ):
                os.environ.pop("JOBOS_SOUND_KEY", None)
                users += b" " * (len(users) % 2)
                self.assertEqual([7, 7, 8], self.heard((0, self.ONE), (2, users), (0, self.TWO),
                                                       env=env))
                self.taken(self.sound)
                self.assertIsNone(self.recorder.read())

    def test_the_module_gives_its_feeders_the_file_and_reads_it(self):
        capture = macos.Capture({"state_dir": self.state, "pause_path": f"{self.state}/paused"},
                                (None, None), None)
        env = {}
        capture.set_environment(env)
        self.assertIsNone(capture.sound_users())
        calls.Handed.of_feeder(env).write({"a"}, set())
        self.assertEqual((1, 0), tuple(map(len, capture.sound_users())))


class TheSwift(unittest.TestCase):
    """The rules are Python's alone. The Swift passes on what Core Audio says."""

    def test_it_writes_the_packet_that_the_feeder_reads(self):
        source = CALLS.read_text(encoding="utf-8")
        self.assertIn(f"let usersTag: UInt8 = {macos.USERS}\n", source)
        for word in ('"listens": listens != 0', '"plays": plays != 0', '"path": String(',
                     '"process": Int(process)'):
            self.assertIn(word, source)

    def test_it_names_no_program_and_no_rule_for_one(self):
        source = CALLS.read_text(encoding="utf-8")
        for word in (".app\"", "Chrome", "bundle"):
            self.assertNotIn(word, source)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"),
                     "only a Mac with Apple's compiler can build the helper application")
class TheHelperItself(unittest.TestCase):
    setUpClass = classmethod(left_out.TheHelperItself.setUpClass.__func__)

    def test_it_tells_who_uses_the_sound(self):
        with subprocess.Popen(["/usr/bin/afplay", "/System/Library/Sounds/Submarine.aiff"]):
            done = subprocess.run([self.program, "users"], capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        calls_macos.users(done.stdout)
        for row in json.loads(done.stdout):
            self.assertEqual({"listens", "path", "plays", "process"}, set(row))


if __name__ == "__main__":
    unittest.main()
