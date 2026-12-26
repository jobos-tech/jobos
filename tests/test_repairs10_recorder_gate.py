"""The pairing and the pause beside a capture module that keeps neither: the recorder holds what the
module's `signal` answers against both itself, in every pass.

The modules here are those of a package. The recorder makes its passes with them, and only the
programs of its writers are stood in for.
"""

import json
import unittest
from pathlib import Path

from jobos.client import describe
from tests import test_recorder_modules_recording as recording

CAMERAS = '''"""Stand-ins for capture modules that have a `signal` of their own."""
from jobos.client.recorder import shared


class Always(shared.Capture):
    """A camera that records whenever it is asked. Its author has thought of neither the pairing
    nor the pause, and has set the word for the gate once and for all."""

    kind = "camera"

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        self.gate = "recording"
        self.asked, self.at_screen = 0, True

    def login(self):
        return self.at_screen, False

    def screen(self):
        return "camera 1"

    def signal(self, desktop_signal):
        self.asked += 1
        self.present, _ = self.login()
        return self.screen()

    def video_arguments(self):
        return "fake264", ["-f", "rawvideo", "-i", "-", "-c:v", "fake264"]

    def feeder_command(self, writer):
        return ["feeder", writer]


class Dim(Always):
    """The camera with a reason of its own not to record. It says the reason, and leaves its
    writers to the recorder."""

    dark = False

    def signal(self, desktop_signal):
        self.gate = "no_light" if self.dark else "recording"
        return "" if self.dark else super().signal(desktop_signal)


class Reporting(Always):
    """The camera with a report of its own: the same object in every pass."""

    told = {"gate": "recording", "light": 7}

    def report(self, segments):
        return self.told
'''


class Case(recording.Case):
    """A recorder of a paired computer. Each writer has two programs, a feeder and an ffmpeg."""

    def setUp(self):
        super().setUp()
        self.packages.add("jobos-capture-cameras", modules={"stand_in_cameras": CAMERAS},
                          entries={name.lower(): f"stand_in_cameras:{name}"
                                   for name in ("Always", "Dim", "Reporting")})
        self.paired, self.paused = Path(self.cfg["bound_path"]), Path(self.cfg["pause_path"])
        self.children = self.launcher()

    def passes(self, made, *steps):
        """One pass of the recorder, and one more after each of `steps`. Says what each pass has
        left: the word for the gate, how many programs had been started by then, and how many of
        them ran. The status files are in `self.statuses`, and behind them the one that the
        recorder leaves when it has ended."""
        self.statuses, left = [], []

        def look():
            status = json.loads(Path(self.cfg["status_path"]).read_text(encoding="utf-8"))
            self.statuses.append(status)
            left.append(((status["capture"] or {}).get("gate"), len(self.children),
                         sum(child.poll() is None for child in self.children)))

        def then(step):
            look()
            step()

        def end():
            look()
            made.stop_flag = True

        self.statuses.append(self.run_passes(
            made, *[lambda step=step: then(step) for step in steps], end))
        return left

    def nothing(self):
        """A step between two passes in which nothing changes."""


class AModuleThatKeepsNeither(Case):
    """Its `signal` always answers with the name of what it records."""

    def test_a_pause_ends_both_writers_in_the_pass_that_finds_it(self):
        made = self.new_ring(capture="always")
        self.assertEqual(
            self.passes(made, self.paused.touch, self.nothing, self.paused.unlink),
            [("recording", 4, 4), ("paused", 4, 0), ("paused", 4, 0), ("recording", 8, 4)])

    def test_the_end_of_the_pairing_ends_both_writers_in_the_pass_that_finds_it(self):
        made = self.new_ring(capture="always")
        self.assertEqual(
            self.passes(made, self.paired.unlink, self.nothing, self.paired.touch),
            [("recording", 4, 4), ("unbound", 4, 0), ("unbound", 4, 0), ("recording", 8, 4)])

    def test_with_both_against_it_the_word_is_that_of_the_pairing(self):
        self.paired.unlink()
        self.paused.touch()
        made = self.new_ring(capture="always")
        self.assertEqual(self.passes(made, self.paired.touch, self.paused.unlink),
                         [("unbound", 0, 0), ("paused", 0, 0), ("recording", 4, 4)])

    def told(self, change):
        """What `jobos client status` says of a recorder that has found `change`, once the rest
        of its status is seen to be that of a recorder without a signal."""
        self.passes(self.new_ring(capture="always"), change)
        _before, status, ended = self.statuses
        self.assertEqual(status["signal"], "")
        for track in ("video", "audio"):
            self.assertEqual((status[track]["state"], status[track]["alive"]),
                             ("no_signal", False), track)
        self.assertIn("signal: none\n", self.log_text())
        # The word is also that of a recorder which is stopped in this state.
        self.assertEqual((ended["video"]["state"], ended["capture"]["gate"]),
                         ("stopped", status["capture"]["gate"]))
        return describe.lines(status, describe.written(status), "linux",
                              paused=self.paused.exists())

    def test_the_status_command_says_that_recording_is_paused(self):
        self.assertEqual(self.told(self.paused.touch),
                         ["The recorder runs and waits: recording is paused."])

    def test_the_status_command_says_that_the_computer_is_not_paired(self):
        self.assertEqual(self.told(self.paired.unlink),
                         ["The recorder runs and waits for this computer to be paired."])

    def test_it_is_asked_during_a_pause_too_and_its_report_of_the_login_is_current(self):
        self.paused.touch()
        made = self.new_ring(capture="always")

        def at_the_screen(anybody):
            return lambda: setattr(made.capture, "at_screen", anybody)

        self.passes(made, at_the_screen(False), at_the_screen(True))
        self.assertEqual(made.capture.asked, 3)
        self.assertEqual([(status["capture"]["gate"], status["capture"]["session_type"])
                          for status in self.statuses[:-1]],
                         [("paused", "camera"), ("paused", "none"), ("paused", "camera")])

    def test_a_pause_that_begins_while_it_is_asked_counts_in_that_pass(self):
        """As where a module takes the end of its source for the person's pause."""
        made = self.new_ring(capture="always")

        def pause_and_answer():
            self.paused.touch()
            return True, False

        def the_source_ends():
            made.capture.login = pause_and_answer

        self.assertEqual(self.passes(made, the_source_ends),
                         [("recording", 4, 4), ("paused", 4, 0)])

    def test_a_report_of_its_own_gets_the_word_for_as_long_as_the_pause_lasts(self):
        self.passes(self.new_ring(capture="reporting"), self.paused.touch, self.paused.unlink)
        self.assertEqual([status["capture"] for status in self.statuses[:-1]],
                         [{"gate": "recording", "light": 7}, {"gate": "paused", "light": 7},
                          {"gate": "recording", "light": 7}])

    def test_a_report_that_is_no_object_does_not_end_the_recorder_at_a_pause(self):
        made = self.new_ring(capture="always")
        made.capture.report = lambda segments: None
        self.assertEqual(self.passes(made, self.paused.touch, self.paused.unlink),
                         [(None, 4, 4), ("paused", 4, 0), (None, 8, 4)])


class AModuleWithAWordOfItsOwn(Case):
    """It has said itself that something stands against recording."""

    def test_its_word_stays_during_a_pause_and_without_the_pairing(self):
        made = self.new_ring(capture="dim")

        def dark(value):
            return lambda: setattr(made.capture, "dark", value)

        self.assertEqual(
            self.passes(made, dark(True), self.paused.touch, dark(False), dark(True),
                        self.paired.unlink, dark(False)),
            [("recording", 4, 4), ("no_light", 4, 0), ("no_light", 4, 0), ("paused", 4, 0),
             ("no_light", 4, 0), ("no_light", 4, 0), ("unbound", 4, 0)])


class HalfAWriter(Case):
    """A writer of which one program has ended by itself still has the other."""

    def paused_with_halves(self, made, dark=False):
        """The passes of a recorder whose picture has lost its feeder and whose sound its ffmpeg
        when a pause begins."""
        def change():
            feeder, _ffmpeg, _feeder, ffmpeg = self.children
            feeder.poll.return_value = ffmpeg.poll.return_value = 1
            made.capture.dark = dark
            self.paused.touch()
        return self.passes(made, change)

    def test_a_pause_ends_the_other_program_too(self):
        self.assertEqual(self.paused_with_halves(self.new_ring(capture="always")),
                         [("recording", 4, 4), ("paused", 4, 0)])

    def test_also_beside_a_module_that_has_a_reason_of_its_own_and_ends_no_writer(self):
        self.assertEqual(self.paused_with_halves(self.new_ring(capture="dim"), dark=True),
                         [("recording", 4, 4), ("no_light", 4, 0)])


class WhatStays(Case):
    def test_settings_that_name_neither_file_ask_for_neither(self):
        """As they do for a recorder without a capture module."""
        self.paired.unlink()
        for unnamed in (None, ""):
            with self.subTest(unnamed):
                made = self.capturing_ring(bound_path=unnamed, pause_path=unnamed)
                self.assertEqual(self.passes(made)[0][0], "recording")
                made.lock.close()

    def test_the_words_of_the_base_class_keep_their_order(self):
        """The modules for macOS and Windows have its `signal`: a pause is named after a login
        that is missing and before a screen that is locked."""
        made, there, locked = self.new_ring(capture="fed"), [False], [True]
        made.capture.login = lambda: (there[-1], locked[-1])
        self.paired.unlink()
        self.paused.touch()
        self.assertEqual(
            self.passes(made, self.paired.touch, lambda: there.append(True), self.paused.unlink,
                        lambda: locked.append(False)),
            [("unbound", 0, 0), ("no_session", 0, 0), ("paused", 0, 0), ("locked", 0, 0),
             ("recording", 4, 4)])


if __name__ == "__main__":
    unittest.main()
