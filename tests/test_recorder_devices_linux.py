"""The sound follows the default devices of the sound server on Linux as soon as that tells of others
(`jobos.client.recorder.devices_linux`)."""

import os
import subprocess
import types
import unittest
from unittest import mock

from jobos.client.recorder import devices_linux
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
