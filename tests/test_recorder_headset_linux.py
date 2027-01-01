"""The microphone of Bluetooth headphones on Linux, which is open during calls alone
(`devices_linux.changes_over`, `calls.Headset`)."""

import math
import signal
import subprocess
import time
import types
import unittest
from unittest import mock

from jobos.client.recorder import calls, calls_linux, devices_linux, linux
from tests import test_recorder_linux as recorders

WORN = {"device.api": "bluez5", "device.bus": "bluetooth", "bluez5.loopback": "true"}
"""What WirePlumber says of the microphone of headphones that play music."""


class WhichMicrophone(unittest.TestCase):
    """Which one changes the headphones over to the sound of a telephone while it is open."""

    def changes_over(self, properties, source="worn"):
        sources = [{"index": 4, "name": "desk"},
                   {"index": 5, "name": "worn", "properties": properties}]
        with mock.patch.object(calls_linux, "listed", {"sources": sources}.__getitem__):
            return devices_linux.changes_over(source)

    def test_the_one_that_is_there_while_the_headphones_play_music(self):
        self.assertIs(self.changes_over(WORN), True)

    def test_every_other_one_is_like_that_of_a_laptop(self):
        for what, properties in {
                "PulseAudio lists it once a call has changed the headphones over":
                    {"device.api": "bluez", "device.bus": "bluetooth"},
                "WirePlumber was told not to change them over":
                    {**WORN, "bluez5.loopback": "false"},
                "WirePlumber before 0.5": {"device.api": "bluez5", "device.bus": "bluetooth"},
                "a headset with a radio of its own": {"device.api": "alsa", "device.bus": "usb"},
                "nothing is told of it": {}, "nor that nothing is": None}.items():
            with self.subTest(what):
                self.assertIs(self.changes_over(properties), False)

    def test_one_that_is_not_listed_is_none(self):
        for source in ("", "desk", "gone"):
            with self.subTest(source):
                self.assertIs(self.changes_over(WORN, source), False)

    def test_a_sound_server_that_does_not_answer_says_nothing_of_it(self):
        for fault in (FileNotFoundError("pactl"), ValueError("pactl listed no sources"),
                      subprocess.TimeoutExpired("pactl", 2),
                      subprocess.CalledProcessError(1, "pactl")):
            with (self.subTest(fault), mock.patch.object(calls_linux, "listed", side_effect=fault)):
                self.assertIs(devices_linux.changes_over("worn"), False)


class DuringCallsAlone(recorders.Recording):
    """The capture module, with headphones whose microphone is the default input."""

    def setUp(self):
        super().setUp()
        self.t, self.listening, self.asked = float(math.ceil(time.monotonic())), set(), []
        self.enterContext(mock.patch.object(linux, "time", types.SimpleNamespace(
            **{**vars(time), "monotonic": lambda: self.t})))
        self.enterContext(mock.patch.object(calls_linux, "listed", self.listed))
        self.enterContext(mock.patch.object(
            devices_linux, "follow",
            lambda _pid, *devices: self.asked.append(devices) or self.follows))
        self.follows, self.stream = True, {"application.process.id": "501"}
        self.sound("headphones", "worn")

    def listed(self, kind):
        """What the sound server lists: two microphones, and the programs that listen to one."""
        return {"sources": [{"index": 4, "name": "microphone", "properties": {}},
                            {"index": 5, "name": "worn", "properties": WORN}],
                "source-outputs": [{"source": 5, "properties": {
                    **self.stream, "application.process.binary": program}}
                    for program in self.listening],
                "sink-inputs": []}[kind]

    def look(self, *listening, after=2.0):
        """A look at who uses the sound, so many seconds after the last one, which finds these
        programs at a microphone. Returns whether the next pass is to come at once."""
        self.t, self.listening = self.t + after, set(listening)
        self.capture.sound_users()
        return self.capture.changed()

    def hears(self):
        """Whether the writer that runs was started with an output, and with a microphone."""
        self.assertTrue(self.audio.alive())
        command = self.audio.proc.args
        self.assertEqual(command[-5:-1], ["-map", "[far]", "-map", "[near]"], "both tracks")
        return "@DEFAULT_MONITOR@" in command, "@DEFAULT_SOURCE@" in command

    def devices(self, output, source):
        """Other default devices, of which the sound server has just told, and a pass."""
        self.sound(output, source)
        self.capture.others, self.capture.check_at = True, 0
        self.tick()

    def test_it_is_closed_while_nobody_else_listens(self):
        self.tick()
        self.assertEqual(self.hears(), (True, False))
        self.assertEqual([one.startswith("[0:a]volume=0,") for one in self.audio.proc.args
                          if "atrim" in one], [False, True], "the near side is silent")
        for _ in range(60):
            self.assertFalse(self.look())
            self.tick()
        self.assertEqual((self.audio.renewed, self.audio.restarts), (0, 1))

    def test_it_is_opened_in_the_pass_after_the_look_that_finds_a_call(self):
        self.tick()
        self.assertTrue(self.look("teams"))
        self.tick()
        self.assertEqual((self.hears(), self.audio.renewed), ((True, True), 1))
        self.assertFalse(self.look("teams"), "it is open")
        self.tick()
        self.assertEqual((self.audio.renewed, self.video.renewed), (1, 0))

    def test_one_late_answer_of_the_sound_server_does_not_open_it(self):
        self.tick()
        self.assertFalse(self.look())
        late = subprocess.TimeoutExpired("pactl", 2)
        with mock.patch.object(calls_linux, "listed", side_effect=late):
            self.assertFalse(self.look())
            self.assertTrue(self.look(), "after two in a row nobody can tell who listens")

    def test_it_is_closed_ten_seconds_after_the_last_look_that_found_one(self):
        self.tick()
        self.look("teams")
        self.tick()
        for _ in range(4):
            self.assertFalse(self.look())
            self.tick()
        self.assertEqual(self.hears(), (True, True))
        self.t += 1.875
        self.assertFalse(self.capture.changed())
        self.t += 0.125
        self.assertTrue(self.capture.changed(), "it waits for no look")
        self.tick()
        self.assertEqual((self.hears(), self.audio.renewed), ((True, False), 2),
                         "the next file overlaps: a program that has only muted the person does "
                         "not listen, and the others speak on")
        self.assertFalse(self.capture.changed())

    def test_the_writer_that_has_it_open_is_not_a_program_that_listens(self):
        """The sound server can still list its stream in the moment after it has ended. The number
        of one that ended long before can be that of another program by now."""
        self.tick()
        self.look("teams")
        writers = [self.audio.proc]
        self.tick()
        writers.append(self.audio.proc)
        self.look(after=10)
        self.tick()
        self.assertEqual(self.hears(), (True, False))
        for writer, listens in zip(reversed(writers), (False, True)):
            with mock.patch.dict(self.stream, {"application.process.id": str(writer.pid)}):
                self.assertIs(self.look("ffmpeg", after=0), listens)

    def test_it_is_open_where_nobody_can_tell_who_listens(self):
        self.tick()
        with mock.patch.object(self.capture.users, "now", return_value=None):
            self.capture.sound_users()
        self.assertTrue(self.capture.changed())
        self.tick()
        self.assertEqual(self.hears(), (True, True))

    def test_a_writer_that_starts_goes_by_the_last_look(self):
        """As after a lock of the screen, during which nobody looks."""
        self.tick()
        self.look("teams")
        for passed, heard in ((9.875, True), (0.125, False)):
            self.audio.stop()
            self.assertFalse(self.capture.changed(), "no sound is recorded")
            self.t += passed
            self.tick()
            self.assertEqual(self.hears(), (True, heard))

    def test_another_microphone_is_open_whoever_listens(self):
        self.sound("headphones", "microphone")
        self.tick()
        self.assertEqual(self.hears(), (True, True))
        for listening in ((), ("teams",), ()):
            for _ in range(8):
                self.assertFalse(self.look(*listening))
                self.tick()
        self.assertEqual(self.audio.renewed, 0)

    def test_headphones_that_are_put_on_do_not_keep_the_sound_of_a_telephone(self):
        """The sound server has moved the near side to them by itself. The writer can have started
        a moment ago, as where the headphones wake together with the computer."""
        self.sound("speakers", "microphone")
        self.tick()
        writer = self.audio.proc
        self.devices("headphones", "worn")
        self.assertEqual((self.hears(), self.audio.restarts), ((True, False), 2))
        self.assertEqual((writer.signals, self.audio.renewed), ([signal.SIGINT], 0),
                         "it is ended first, and the next one is not waited for")
        self.devices("speakers", "microphone")
        self.assertEqual(self.asked, [("speakers", "microphone")])

    def test_headphones_that_are_put_on_in_a_call_are_heard_by_the_writer_that_runs(self):
        self.sound("speakers", "microphone")
        self.tick()
        self.look("teams")
        self.devices("headphones", "worn")
        self.assertEqual((self.asked, self.audio.renewed), ([("headphones", "worn")], 0))
        self.look("teams")
        self.devices("speakers", "microphone")
        self.assertEqual((self.asked[1:], self.audio.renewed), ([("speakers", "microphone")], 0))
        self.look(after=10)
        self.tick()
        self.assertEqual(self.audio.renewed, 0, "another microphone stays open")
        self.look("teams")
        self.devices("headphones", "worn")
        self.look(after=10)
        self.tick()
        self.assertEqual((self.hears(), self.audio.renewed), ((True, False), 1))

    def test_headphones_that_are_put_on_in_a_call_are_the_first_microphone(self):
        """As those that take the place of others with an empty battery."""
        self.sound("speakers", "")
        self.tick()
        self.assertEqual(self.hears(), (True, False))
        self.assertFalse(self.look("teams"), "there is nothing to open")
        self.devices("headphones", "worn")
        self.assertEqual((self.hears(), self.audio.renewed), ((True, True), 1))

    def test_another_output_is_followed_while_the_microphone_is_closed(self):
        self.tick()
        self.devices("speakers", "worn")
        self.assertEqual((self.asked, self.audio.renewed), ([("speakers", "")], 0))

    def test_the_status_says_that_it_is_open_during_calls_alone(self):
        self.assertIs(self.tick()["headset"], True)
        self.look("teams")
        self.assertIs(self.tick()["headset"], True, "also in a call")
        self.sound("headphones", "microphone")
        self.capture.check_at = 0
        self.assertNotIn("headset", self.tick(), "another microphone is open all day")

    def test_the_status_says_nothing_where_nobody_can_tell_of_calls(self):
        self.tick()
        with mock.patch.object(self.capture.users, "now", return_value=None):
            self.capture.sound_users()
        self.assertNotIn("headset", self.tick(), "it is open all the time")
        self.look()
        self.assertIn("headset", self.tick())

    def test_the_rule_is_that_of_every_system(self):
        self.assertIsInstance(self.capture.headset, calls.Headset)


for _name in dir(recorders.Recording):      # which are run in their own class
    if _name.startswith("test_"):
        setattr(DuringCallsAlone, _name, None)


if __name__ == "__main__":
    unittest.main()
