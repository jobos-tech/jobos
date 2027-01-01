"""Which programs use the sound, as `pactl` lists them (`jobos.client.recorder.calls_linux`)."""

import json
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos.client.recorder import calls_linux, linux

SPEAKERS, MICROPHONE, HEADSET = 32, 62, 99
"""The numbers of the sources: what the speakers play, and two microphones."""


def stream(binary, process, source=MICROPHONE, corked=False, **more):
    """A row of a list as PulseAudio prints it, with what the test needs of it."""
    return {"index": process, "client": "17074", "source": source, "corked": corked,
            "properties": {"media.name": "Playback", "application.name": f"{binary} input",
                           "application.process.id": str(process),
                           "application.process.binary": binary, **more}}


FILTER = {"index": 84, "owner_module": "536870917", "client": None, "source": MICROPHONE,
          "corked": False, "properties": {"node.name": "input.loopback", "node.virtual": "true"}}
"""A part of PipeWire that takes the noise out of the microphone."""


class Case(unittest.TestCase):
    def setUp(self):
        self.lists = {"source-outputs": [], "sink-inputs": [], "sources": [
            {"index": SPEAKERS, "name": "speakers.monitor", "monitor_source": "speakers"},
            {"index": MICROPHONE, "name": "alsa_input.usb", "monitor_source": ""}]}
        self.asked, self.fails, self.t = [], None, 1000.0
        self.enterContext(mock.patch.object(calls_linux.subprocess, "run", self.run_pactl))
        self.enterContext(mock.patch.object(
            calls_linux, "time", SimpleNamespace(monotonic=lambda: self.t)))
        self.users = calls_linux.Users()

    def run_pactl(self, command, *, stdout, stderr, env, timeout, check):
        self.assertEqual(["pactl", "-f", "json", "list"], command[:4])
        self.assertEqual((env["LC_ALL"], check), ("C.UTF-8", True))
        self.asked.append(command[4])
        if self.fails:
            raise self.fails
        said = self.lists[command[4]]
        said = said if isinstance(said, bytes) else json.dumps(said).encode()
        return subprocess.CompletedProcess(command, 0, said)

    def now(self, own=()):
        self.asked.clear()
        return self.users.now(own)


class WhoUsesTheSound(Case):
    def test_the_processes_of_a_browser_are_one_program(self):
        self.lists["source-outputs"] = [stream("chrome", 501)]
        self.lists["sink-inputs"] = [stream("chrome", 502), stream("vlc", 600)]
        self.assertEqual(({"chrome"}, {"chrome", "vlc"}), self.now())

    def test_who_records_what_the_speakers_play_does_not_listen(self):
        self.lists["source-outputs"] = [stream("obs", 501, source=SPEAKERS)]
        self.assertEqual((set(), set()), self.now())

    def test_a_stream_that_stands_still_is_no_use(self):
        self.lists["source-outputs"] = [stream("chrome", 501, corked=True)]
        self.lists["sink-inputs"] = [stream("vlc", 600, corked=True)]
        self.assertEqual((set(), set()), self.now())

    def test_the_recorder_itself_does_not_count_and_another_ffmpeg_does(self):
        self.lists["source-outputs"] = [stream("ffmpeg", 700)]
        self.lists["sink-inputs"] = [stream("ffmpeg", 701)]
        self.assertEqual((set(), {"ffmpeg"}), self.now(own=[700]))
        self.assertEqual(({"ffmpeg"}, {"ffmpeg"}), self.now(own=[699]))

    def test_a_part_of_the_sound_server_is_no_program(self):
        self.lists["source-outputs"] = [FILTER, {**FILTER, "properties": None}]
        self.lists["sink-inputs"] = [FILTER]
        self.assertEqual((set(), set()), self.now())

    def test_a_program_that_does_not_tell_its_file_goes_by_its_name(self):
        self.lists["source-outputs"] = [stream("", 501, **{"application.name": "Talk"})]
        self.assertEqual(({"Talk"}, set()), self.now())


class WhatIsAsked(Case):
    def test_the_sources_only_where_one_is_new(self):
        self.now()
        self.assertEqual(["source-outputs", "sink-inputs"], self.asked)
        self.lists["source-outputs"] = [stream("chrome", 501), stream("ffmpeg", 7, SPEAKERS)]
        self.assertEqual(({"chrome"}, set()), self.now())
        self.assertEqual(["source-outputs", "sink-inputs", "sources"], self.asked)
        self.assertEqual(({"chrome"}, set()), self.now())
        self.assertEqual(["source-outputs", "sink-inputs"], self.asked)
        self.lists["source-outputs"] = [stream("chrome", 501, HEADSET)]
        self.assertEqual((set(), set()), self.now(), "its source is not listed yet")
        self.lists["sources"].append({"index": HEADSET, "name": "bluez_input.headset"})
        self.assertEqual(({"chrome"}, set()), self.now())

    def test_nothing_is_known_where_pactl_has_no_answer_and_it_is_left_alone_for_a_while(self):
        for fails, said in (
                (FileNotFoundError("pactl"), []), (subprocess.TimeoutExpired("pactl", 2), []),
                (subprocess.CalledProcessError(1, "pactl"), []), (None, b"{0,00"), (None, {}),
                (None, ["chrome"])):
            with self.subTest(fails=fails, said=said):
                self.setUp()
                self.fails, self.lists["sink-inputs"] = fails, said
                self.assertIsNone(self.now())
                self.fails, self.lists["sink-inputs"] = None, []
                self.t += 29
                self.assertIsNone(self.now())
                self.assertEqual([], self.asked)
                self.t += 1
                self.assertEqual((set(), set()), self.now())


    def test_after_one_late_answer_what_the_look_before_found_still_counts(self):
        """On a busy computer `pactl` was not done within two seconds, once. That was taken for a
        sound server that cannot be asked, and the microphone of Bluetooth headphones was open for
        forty seconds of music."""
        late = subprocess.TimeoutExpired("pactl", 2)
        self.lists["sink-inputs"] = [stream("vlc", 600)]
        for _ in range(3):
            self.fails = None
            self.assertEqual((set(), {"vlc"}), self.now())
            self.fails = late
            self.assertEqual((set(), {"vlc"}), self.now())
        self.assertIsNone(self.now(), "two in a row")
        self.fails = None
        self.assertIsNone(self.now())
        self.assertEqual([], self.asked)
        self.t += 30
        self.assertEqual((set(), {"vlc"}), self.now())
        self.fails = FileNotFoundError("pactl")
        self.assertIsNone(self.now(), "no answer is late where there is no program to ask")


class TheCaptureModule(Case):
    def test_it_leaves_out_the_ffmpeg_of_the_sound(self):
        self.lists["source-outputs"] = [stream("ffmpeg", 700), stream("chrome", 501)]
        audio = SimpleNamespace(proc=None)
        with tempfile.TemporaryDirectory() as state:
            capture = linux.Capture({"state_dir": state, "pause_path": f"{state}/paused"},
                                    (None, audio), None)
        self.assertEqual(({"ffmpeg", "chrome"}, set()), capture.sound_users())
        audio.proc = SimpleNamespace(pid=700)
        self.assertEqual(({"chrome"}, set()), capture.sound_users())


if __name__ == "__main__":
    unittest.main()
