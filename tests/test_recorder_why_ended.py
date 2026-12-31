"""What the recorder's log says of a start: why the programs of the start before it had ended
(`Writer.ended`)."""

import signal
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as shared


class StartsCase(shared.Case):
    """A recorder whose programs are not real, and whose clock stands unless a test moves it."""

    settings = {"stall_seconds": 10, "idle_retry_seconds": 30}

    def setUp(self):
        super().setUp()
        shared.CaptureSeam.launcher(self)
        self.clock = 1000.0
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: self.clock))
        Path(self.cfg["bound_path"]).touch()
        self.made = self.capturing_ring(**self.settings)
        self.video, self.audio = self.made.writers

    def said(self, name="video"):
        """What the log says of the last start of a writer."""
        return [line.partition(" ")[2] for line in self.log_text().splitlines()
                if f"{name}: started" in line][-1]


class ByItself(StartsCase):
    def test_the_first_start_has_none_before_it(self):
        self.video.stop("another session at the screen")        # as at the first look at one
        self.video.tick(True)
        self.assertEqual(self.said(), "video: started (start 1)")

    def test_each_program_that_ended_has_its_status(self):
        for start, (feeder, encoder, said) in enumerate((
                (3, None, "the feeder with status 3"), (None, 1, "ffmpeg with status 1"),
                (None, -9, "ffmpeg with status -9"),
                (0, 0, "the feeder with status 0 and ffmpeg with status 0")), 2):
            self.video.tick(True)
            self.video.feeder.poll.return_value = feeder
            self.video.proc.poll.return_value = encoder
            self.video.tick(True)
            self.assertEqual(self.said(), f"video: started (start {start}). "
                                          f"Start {start - 1} had ended: by itself, {said}")

    def test_an_ffmpeg_without_a_feeder(self):
        self.made.capture.feeder_command = lambda name: None
        self.audio.tick(True)
        self.audio.proc.poll.return_value = 0
        self.audio.tick(True)
        self.assertEqual(self.said("audio"), "audio: started (start 2). Start 1 had ended: "
                                             "by itself, ffmpeg with status 0")

    def test_one_that_wrote_nothing(self):
        for wait in (0, 11, 30):
            self.clock += wait
            self.video.tick(True)
        self.assertEqual(self.said(), "video: started (start 2) after 41 s without a signal or "
                                      "output. Start 1 had ended: no output for 10 s")

    def test_a_module_that_ends_a_writer_can_say_why(self):
        self.video.tick(True)
        self.video.stop("other screens are to be recorded")
        self.video.stop("the second reason is none")
        self.video.tick(True)
        self.assertEqual(self.said(), "video: started (start 2). Start 1 had ended: other screens "
                                      "are to be recorded")
        self.video.stop()
        self.video.tick(True)
        self.assertEqual(self.said(), "video: started (start 3)", "nobody has said why")


    def test_a_module_that_knows_why_its_feeder_has_ended(self):
        """As the one for Windows does of a lock. The next one starts in the same pass."""
        self.made.capture.feeder_exit = lambda code, name: self.audio.stop(f"{name}: for {code}")
        self.audio.tick(True)
        self.audio.feeder.poll.return_value = 9
        self.audio.tick(True)
        self.assertEqual(self.said("audio"),
                         "audio: started (start 2). Start 1 had ended: audio: for 9")


class NotAllowed(StartsCase):
    """The word for the gate is the one in the status."""

    def passes(self, *happens):
        """Have the recorder make a pass before each of `happens`, and end after the last one."""
        happens = list(happens)

        def rests(_seconds):
            happens.pop(0)()
            self.clock += 5
            self.made.stop_flag = not happens

        before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(self.made, "rest", side_effect=rests):
                self.made.run()
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)

    def gate(self, word):
        """Has the module answer so from the next pass on."""
        def happens():
            self.made.capture.answer = "screen 1" if word == "recording" else ""
            self.made.capture.report = lambda segments: {"gate": word}
        return happens

    def nothing(self):
        pass

    def test_the_first_thing_that_stood_against_it_is_named_for_both(self):
        self.passes(self.gate("locked"), self.gate("paused"), self.gate("recording"), self.nothing)
        for name in ("video", "audio"):
            self.assertEqual(self.said(name),
                             f"{name}: started (start 2) after 10 s without a signal or output. "
                             "Start 1 had ended: recording was not allowed (locked)")

    def test_each_time_it_is_that_of_this_time(self):
        self.passes(self.gate("consent_needed"), self.gate("recording"), self.gate("cable_out"),
                    self.gate("recording"), self.nothing)
        self.assertTrue(self.said().endswith("Start 2 had ended: recording was not allowed "
                                             "(cable_out)"), self.said())

    def test_a_module_that_ends_its_writers_itself(self):
        """As those of JobOS do in `signal`."""
        capture = self.made.capture

        def answers(_desktop_signal):
            if not capture.answer:
                self.video.stop()
                self.audio.stop()
            return capture.answer

        capture.signal = answers
        self.passes(self.gate("no_session"), self.gate("recording"), self.nothing)
        self.assertTrue(self.said().endswith("Start 1 had ended: recording was not allowed "
                                             "(no_session)"), self.said())

    def test_what_the_recorder_itself_has_against_it(self):
        pause = Path(self.cfg["pause_path"])
        self.passes(pause.touch, pause.unlink, self.nothing)
        self.assertTrue(self.said().endswith("(paused)"), self.said())

    def test_a_feeder_that_ended_before_the_pause_says_more(self):
        """The person's stop in the menu bar of a Mac ends the feeder, and the pause follows."""
        def ends():
            self.video.feeder.poll.return_value = 5
            Path(self.cfg["pause_path"]).touch()

        self.made.capture.stop_codes = (5,)
        self.made.capture.signal = lambda _desktop_signal: self.made.hear() or "screen 1"
        self.passes(ends, Path(self.cfg["pause_path"]).unlink, self.nothing)
        self.assertTrue(self.said().endswith("by itself, the feeder with status 5"), self.said())

    def test_a_module_whose_report_has_no_word(self):
        def says_nothing(report):
            def happens():
                self.made.capture.answer = ""
                self.made.capture.report = lambda segments: report
            return happens

        self.passes(says_nothing(None), self.gate("recording"), says_nothing({}),
                    self.gate("recording"), self.nothing)
        starts = [line for line in self.log_text().splitlines() if "video: started" in line]
        self.assertEqual((len(starts), [line for line in starts if "had ended" in line]), (3, []))


if __name__ == "__main__":
    unittest.main()
