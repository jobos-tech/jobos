"""The sound follows the default devices of the sound server on Linux as soon as that tells of others
(`jobos.client.recorder.devices_linux`)."""

import os
import subprocess
import time
import types
import unittest
from unittest import mock

from jobos.client.recorder import devices_linux, linux
from tests import test_recorder_linux as recorders


class Program:
    """`pactl subscribe`, as far as its reader sees it."""

    def __init__(self):
        self.reads, self.writes = os.pipe()
        self.stdout, self.ended = os.fdopen(self.reads, "rb", buffering=0), False

    def says(self, *lines):
        os.write(self.writes, "".join(f"Event {line}\n" for line in lines).encode())

    def ends(self):
        os.close(self.writes)

    def wait(self):
        self.ended = True


class WhatTheSoundServerTells(unittest.TestCase):
    def setUp(self):
        self.t, self.programs, self.missing = 1000.0, [], False
        self.enterContext(mock.patch.object(
            devices_linux, "time", types.SimpleNamespace(monotonic=lambda: self.t)))
        self.enterContext(mock.patch.object(devices_linux.subprocess, "Popen", self.start))
        self.devices = devices_linux.Devices(self.setUp)

    def start(self, command, *, stdin, stdout, stderr, env, preexec_fn):
        self.assertEqual(command, ["pactl", "subscribe"])
        self.assertEqual((stdin, stdout, stderr),
                         (subprocess.DEVNULL, subprocess.PIPE, subprocess.DEVNULL))
        self.assertEqual(env["LC_ALL"], "C.UTF-8", "the lines are read in English")
        self.assertEqual(preexec_fn, self.setUp, "it ends with the recorder")
        if self.missing:
            raise FileNotFoundError("pactl")
        self.programs.append(program := Program())
        self.addCleanup(program.stdout.close)
        return program

    def test_devices_and_which_are_the_default_ones_are_told(self):
        self.assertTrue(self.devices.changed(), "before that nobody listened")
        self.assertFalse(self.devices.changed())
        for line in ("'change' on server #4294967295", "'new' on sink #74", "'remove' on sink #74",
                     "'new' on source #75", "'remove' on source #75"):
            with self.subTest(line):
                self.programs[0].says("'change' on client #9", line, "'new' on client #10")
                self.assertTrue(self.devices.changed())
                self.assertFalse(self.devices.changed())
        self.assertEqual(len(self.programs), 1)

    def test_streams_and_the_volume_are_no_other_devices(self):
        self.devices.changed()
        self.programs[0].says("'change' on sink #74", "'change' on source #75",
                              "'new' on sink-input #8", "'remove' on source-output #9",
                              "'new' on client #10", "'change' on card #1", "'new' on module #2")
        self.assertFalse(self.devices.changed())

    def test_a_sound_server_that_starts_anew_is_listened_to_again(self):
        self.devices.changed()
        self.programs[0].ends()
        self.assertFalse(self.devices.changed())
        self.assertTrue(self.programs[0].ended)
        self.t += 29.9
        self.assertFalse(self.devices.changed())
        self.assertEqual(len(self.programs), 1)
        self.t += 0.1
        self.assertTrue(self.devices.changed(), "nobody listened meanwhile")
        self.assertEqual(len(self.programs), 2)

    def test_a_computer_without_the_program_is_asked_again_later(self):
        self.missing = True
        self.assertFalse(self.devices.changed())
        self.missing = False
        self.assertFalse(self.devices.changed())
        self.t += 30
        self.assertTrue(self.devices.changed())


RECORDER, SPEAKERS, HEADSET, DESK, WORN = 4711, 32, 99, 62, 63
"""The process of the running writer, and the numbers of the sources: what each output plays, and two
microphones."""


def stream(side, source, process=RECORDER):
    """A program that records, as `pactl` lists it, with what the test needs of it."""
    return {"index": 1000 + source, "source": source, "properties": {
        "media.name": side, "application.process.id": str(process)}}


class TheRunningWriterIsMoved(unittest.TestCase):
    """The far side hears what an output plays and the near one a microphone. The writer listens to
    the speakers and to the microphone on the desk."""

    def setUp(self):
        self.lists = {
            "source-outputs": [stream("far", SPEAKERS), stream("near", DESK),
                               stream("far", HEADSET, process=900),
                               {"index": 84, "properties": None}],
            "sources": [{"index": number, "name": name} for number, name in (
                (SPEAKERS, "speakers.monitor"), (HEADSET, "headset.monitor"), (DESK, "desk"),
                (WORN, "worn"))]}
        self.moves, self.status = [], 0
        self.enterContext(mock.patch.object(devices_linux.calls_linux, "listed", self.listed))
        self.enterContext(mock.patch.object(devices_linux.subprocess, "run", self.move))

    def listed(self, kind):
        if self.lists is None:
            raise ValueError("pactl listed nothing")
        return self.lists[kind]

    def move(self, command, *, stdout, stderr, timeout):
        self.assertEqual((command[:2], stdout, stderr), (["pactl", "move-source-output"],
                                                         subprocess.DEVNULL, subprocess.DEVNULL))
        self.moves.append(tuple(map(int, command[2:])))
        return subprocess.CompletedProcess(command, self.status)

    def follow(self, output, microphone):
        self.moves.clear()
        return devices_linux.follow(RECORDER, output, microphone)

    def test_a_side_is_moved_to_its_new_device_and_the_other_is_left(self):
        self.assertIs(self.follow("headset", "desk"), True)
        self.assertEqual(self.moves, [(1000 + SPEAKERS, HEADSET)])
        self.assertIs(self.follow("speakers", "worn"), True)
        self.assertEqual(self.moves, [(1000 + DESK, WORN)])
        self.assertIs(self.follow("headset", "worn"), True)
        self.assertEqual(self.moves, [(1000 + SPEAKERS, HEADSET), (1000 + DESK, WORN)])

    def test_what_the_sound_server_has_moved_by_itself_stays_where_it_is(self):
        self.lists["source-outputs"] = [stream("far", HEADSET), stream("near", WORN)]
        self.assertIs(self.follow("headset", "worn"), True)
        self.assertEqual(self.moves, [])

    def test_a_side_that_has_no_device_or_had_none_needs_a_new_writer(self):
        """The writer has silence for such a side, in the place of a stream."""
        self.assertIs(self.follow("speakers", ""), False)
        self.assertIs(self.follow("", "desk"), False)
        self.lists["source-outputs"] = [stream("far", SPEAKERS)]
        self.assertIs(self.follow("speakers", "desk"), False)
        self.assertEqual(self.moves, [])
        self.assertIs(self.follow("speakers", ""), True, "it has had none all along")

    def test_a_stream_that_cannot_be_moved_needs_a_new_writer(self):
        self.status = 1
        self.assertIs(self.follow("headset", "desk"), False)
        for fault in (OSError(), subprocess.TimeoutExpired("pactl", 2)):
            with (self.subTest(fault), mock.patch.object(devices_linux.subprocess, "run",
                                                         side_effect=fault)):
                self.assertIs(self.follow("headset", "desk"), False)

    def test_a_sound_server_that_does_not_list_its_streams_tells_nothing(self):
        self.lists = None
        self.assertIsNone(self.follow("speakers", "desk"))


class TheSoundFollows(recorders.Recording):
    """The capture module, told by a sound server that the test speaks for."""

    def setUp(self):
        super().setUp()
        self.told = False
        self.enterContext(mock.patch.object(devices_linux.Devices, "changed", self.tells))
        self.tick()
        self.assertTrue(self.audio.alive())

    def tells(self):
        told, self.told = self.told, False
        return told

    def test_another_default_device_is_taken_up_in_a_pass_that_comes_at_once(self):
        self.assertFalse(self.capture.changed())
        self.sound("headset 2", "microphone")
        self.tick()
        self.assertEqual(self.audio.renewed, 0, "the next look is half a minute away")
        self.told = True
        self.assertTrue(self.capture.changed())
        self.assertFalse(self.capture.changed(), "one pass for what was told")
        self.tick()
        self.assertEqual((self.audio.renewed, self.video.renewed), (1, 0))
        self.assertIn("headset 2", str(self.capture.devices))

    def follows(self, answer):
        """Have the running writer moved with this answer. Returns what that is asked for."""
        asked = []
        self.enterContext(mock.patch.object(
            devices_linux, "follow", lambda *words: asked.append(words) or answer))
        return asked

    def test_the_running_writer_goes_on_where_it_can_be_moved(self):
        """However quickly the changes follow one another, the file goes on, as with a Bluetooth
        headset, which has other devices during a call."""
        asked = self.follows(True)
        for name in ("headset 2", "headset", "headset 3"):
            self.sound(name, "microphone")
            self.told = True
            self.assertTrue(self.capture.changed())
            self.tick()
        self.assertEqual(asked, [(self.audio.proc.pid, name, "microphone")
                                 for name in ("headset 2", "headset", "headset 3")])
        self.assertEqual((self.audio.renewed, self.audio.restarts), (0, 1))
        self.capture.check_at = 0
        self.tick()
        self.assertEqual(len(asked), 3, "nothing has changed since")

    def test_a_writer_that_has_only_started_is_given_time_to_open_its_sides(self):
        """The sound server does not list them before. After a sleep it tells of other devices at
        this very moment, where a headset wakes together with the computer."""
        answers, asked = iter((False, False, True)), []
        self.enterContext(mock.patch.object(
            devices_linux, "follow", lambda *words: asked.append(words) or next(answers)))
        self.told = True
        self.capture.changed()
        for look in (1, 2):
            self.tick()
            self.assertEqual(len(asked), look)
            self.assertAlmostEqual(self.capture.check_at, time.monotonic() + 1, delta=0.5)
            self.capture.check_at = 0
        self.tick()
        self.capture.check_at = 0
        self.tick()
        self.assertEqual(asked, [(self.audio.proc.pid, "headset", "microphone")] * 3)
        self.assertEqual((self.audio.renewed, self.audio.restarts), (0, 1))

    def test_no_time_is_given_where_the_clock_was_set_back(self):
        self.follows(False)
        self.audio.started_at += 3600
        self.told = True
        self.capture.changed()
        self.tick()
        self.tick()
        self.assertEqual(self.audio.renewed, 1)

    def test_it_is_replaced_where_it_cannot_be_moved(self):
        self.follows(False)
        self.audio.started_at -= linux.OPEN_SECONDS
        self.sound("headset 2", "microphone")
        self.told = True
        self.capture.changed()
        self.tick()
        self.tick()
        self.assertEqual(self.audio.renewed, 1)

    def test_a_device_that_came_back_can_have_taken_the_sound_along(self):
        """PulseAudio moves a stream to the device on which it was last put by hand once that is
        there again, whichever the default one is."""
        asked = self.follows(True)
        self.told = True
        self.capture.changed()
        self.tick()
        self.assertEqual(asked, [(self.audio.proc.pid, "headset", "microphone")])

    def test_the_monitor_of_an_output_is_no_microphone(self):
        """It is the default input of a computer that has none."""
        asked = self.follows(True)
        self.sound("headset", "headset.monitor")
        self.told = True
        self.capture.changed()
        self.tick()
        self.assertEqual(asked, [(self.audio.proc.pid, "headset", "")])

    def test_the_streams_of_the_writer_are_named_by_their_sides(self):
        """The sound server lists them by that name."""
        command = self.audio.proc.args
        for side, device in (("far", "@DEFAULT_MONITOR@"), ("near", "@DEFAULT_SOURCE@")):
            at = command.index(device)
            self.assertIn(("-stream_name", side), list(zip(command[at - 8:at], command[at - 7:at])))

    def test_what_is_told_of_other_devices_replaces_nothing(self):
        self.told = True
        self.assertTrue(self.capture.changed())
        self.tick()
        self.assertEqual(self.audio.renewed, 0)

    def test_nothing_comes_at_once_while_no_sound_is_recorded(self):
        self.audio.stop()
        self.told = True
        self.assertFalse(self.capture.changed())


for _name in dir(recorders.Recording):      # which are run in their own class
    if _name.startswith("test_"):
        setattr(TheSoundFollows, _name, None)


if __name__ == "__main__":
    unittest.main()
