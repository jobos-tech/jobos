"""What the recorder does where the system does not start one of its programs. Windows refuses a new
ffmpeg until it knows it, and while an update replaces ffmpeg there is none for a moment."""

import errno
import signal
import unittest
from unittest import mock

from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as shared
from tests.test_recorder_why_ended import StartsCase

BLOCKED = "An Application Control policy has blocked this file"
GONE = "No such file or directory"


def blocked():
    """What Python makes of a program that a policy refuses. It does not name the file."""
    error = OSError(errno.EINVAL, BLOCKED)
    error.winerror = 4551
    return error


def gone():
    error = FileNotFoundError(errno.ENOENT, GONE)
    error.winerror = 2
    return error


class Case(StartsCase):
    """A recorder whose system refuses each program for which `refuses` is true, with the error that
    `says` makes."""

    settings = {"stall_seconds": 10_000, "idle_retry_seconds": 15}

    def setUp(self):
        super().setUp()
        self.ffmpeg = self.made.cfg["ffmpeg"]
        self.refuses, self.says = (lambda command: False), blocked
        self.children, self.asked = [], []
        starts = S.subprocess.Popen.side_effect

        def asks(command, **kwargs):
            self.asked.append((self.clock, command[0]))
            if self.refuses(command):
                raise self.says()
            child = starts(command, **kwargs)
            self.children.append(child)
            return child

        S.subprocess.Popen.side_effect = asks

    def refuses_ffmpeg(self, of=""):
        """ffmpeg is refused, or only that with the word `of` in its command."""
        self.refuses = lambda command: command[0] == self.ffmpeg and of in " ".join(command)

    def turns(self):
        """One pass over both writers, as the recorder makes it."""
        return self.made.turns("screen 1", self.made.listing())

    def assert_refused(self, state, file, why=BLOCKED, judged=True):
        self.assertEqual((state["state"], state["alive"], state["refused"]),
                         ("waiting", False, {"file": file, "why": why, "judged": judged}))

    def assert_ended(self, *programs):
        """Each was told to end once, in its own way."""
        for program, number in zip(programs, (signal.SIGTERM, signal.SIGINT)):
            program.send_signal.assert_called_once_with(number)


class AtEachStart(Case):
    """The writer whose program is refused is over, with its file closed, and the other goes on."""

    def test_the_first_of_all(self):
        self.refuses_ffmpeg(of="fake264")
        video, audio = self.turns()
        self.assert_refused(video, self.ffmpeg)
        self.assertEqual((audio["state"], audio["alive"], "refused" in audio),
                         ("running", True, False))
        [feeder, *_others] = self.children
        self.assert_ended(feeder)
        feeder.stdout.close.assert_called_once_with()
        self.assertEqual((self.video.proc, self.video.feeder, self.video.restarts), (None, None, 0))

    def test_one_behind_an_end(self):
        self.turns()
        self.video.proc.poll.return_value = 1
        feeder = self.video.feeder
        self.refuses_ffmpeg(of="fake264")
        video, audio = self.turns()
        self.assert_refused(video, self.ffmpeg)
        self.assertTrue(audio["alive"])
        self.assert_ended(feeder)
        self.assertEqual(self.video.restarts, 1)

    def test_one_for_another_size_of_the_display(self):
        """Where the recorder grabs the display itself."""
        self.made.cfg["video_encoder"] = "libx264"
        with mock.patch.object(shared.FakeCapture, "video_arguments", lambda capture: None), \
                mock.patch.object(S, "display_size", return_value="1920x1080") as size:
            self.turns()
            feeder, encoder = self.video.feeder, self.video.proc
            self.refuses_ffmpeg(of="libx264")
            self.clock += 31
            size.return_value = "1280x720"
            video, audio = self.turns()
        self.assert_refused(video, self.ffmpeg)
        self.assertTrue(audio["alive"])
        self.assert_ended(feeder, encoder)
        self.assertEqual(self.video.restarts, 1)

    def test_one_for_the_next_file_while_the_present_one_is_written(self):
        """The programs of the sound still run when the next ones are started, and those of a film
        that has no picture so far are ended before."""
        for writer, of in ((self.video, "fake264"), (self.audio, "s16le")):
            with self.subTest(writer.name):
                self.refuses = lambda command: False
                self.clock += 300
                self.turns()
                feeder, encoder, starts = writer.feeder, writer.proc, writer.restarts
                self.refuses_ffmpeg(of=of)
                self.clock += 20
                writer.renew = True
                states = dict(zip(("video", "audio"), self.turns()))
                self.assert_refused(states.pop(writer.name), self.ffmpeg)
                self.assertTrue(states.popitem()[1]["alive"])
                self.assert_ended(feeder, encoder)
                self.assertEqual((writer.proc, writer.restarts), (None, starts))

    def test_one_that_was_to_read_on_from_the_same_feeder(self):
        with mock.patch.object(shared.FakeCapture, "lasting", ("audio",)), \
                mock.patch.object(S, "WINDOWS", False):
            self.turns()
            feeder, encoder = self.audio.feeder, self.audio.proc
            self.refuses_ffmpeg(of="s16le")
            self.clock += 20
            self.audio.cut = True
            video, audio = self.turns()
        self.assert_refused(audio, self.ffmpeg)
        self.assertTrue(video["alive"])
        self.assert_ended(feeder, encoder)
        self.assertEqual((self.audio.proc, self.audio.feeder, self.audio.restarts),
                         (None, None, 1))

    def test_a_feeder(self):
        """Nothing is started that would wait for it."""
        self.refuses, self.says = (lambda command: command[0] == "feeder"), gone
        for state in self.turns():
            self.assert_refused(state, "feeder", GONE, judged=False)
        self.assertEqual(self.children, [])


class TriedAgain(Case):
    def starts_of(self, seconds):
        """The moments at which an ffmpeg was asked for, with a pass each second from now on."""
        self.asked.clear()
        begins = self.clock
        for second in range(seconds + 1):
            self.clock = begins + second
            self.video.tick(True)
        return [int(at - begins) for at, program in self.asked if program == self.ffmpeg]

    def test_after_twice_as_long_each_time_and_five_minutes_at_the_most(self):
        self.refuses_ffmpeg()
        self.assertEqual(self.starts_of(1400), [0, 15, 45, 105, 225, 465, 765, 1065, 1365])

    def test_a_refusal_that_lasts_for_weeks_does_not_end_the_recorder(self):
        """The settings can have a fraction, and a wait that only grows gets too large for one."""
        self.refuses_ffmpeg()
        self.made.cfg["idle_retry_seconds"] = 0.5
        waits = []
        for _ in range(3000):
            self.clock = self.video.next_start_at
            self.video.tick(True)
            waits.append(self.video.next_start_at - self.clock)
        self.assertEqual(waits, [0.5, 1, 2, 4, 8, 16, 32, 64, 128, 256] + [300] * 2990)

    def test_one_that_starts_sets_the_wait_back(self):
        self.refuses_ffmpeg()
        self.assertEqual(self.starts_of(50), [0, 15, 45])
        self.refuses = lambda command: False
        self.assertEqual(self.starts_of(100), [55])
        self.assertNotIn("refused", self.video.tick(True))
        self.video.proc.poll.return_value = 1
        self.refuses_ffmpeg()
        self.assertEqual(self.starts_of(50), [0, 15, 45])

    def test_a_clock_that_is_set_back_makes_no_wait_longer(self):
        self.refuses_ffmpeg()
        self.starts_of(470)
        self.clock -= 400
        self.assertEqual(self.starts_of(0), [0])

    def test_an_ffmpeg_that_has_come_to_another_place_is_found(self):
        """winget keeps each version in a directory of its own and removes the one before."""
        self.says, self.made.cfg["ffmpeg"] = gone, "/old/ffmpeg"
        self.refuses = lambda command: command[0] == "/old/ffmpeg"
        self.video.tick(True)
        places = {"ffmpeg": "/new/ffmpeg"}
        with mock.patch.object(S.programs, "find", places.get):
            self.clock += 15
            state = self.video.tick(True)
        self.assertEqual((state["alive"], self.video.proc.args[0]), (True, "/new/ffmpeg"))
        self.audio.tick(True)
        self.assertEqual(self.audio.proc.args[0], "/new/ffmpeg")

    def test_a_path_in_the_settings_that_leads_nowhere_is_kept(self):
        self.says = gone
        self.refuses_ffmpeg()
        with mock.patch.object(S.programs, "find", return_value=None):
            self.starts_of(20)
        self.assertEqual(self.made.cfg["ffmpeg"], self.ffmpeg)


class InTheLog(Case):
    def lines(self):
        return [line.partition(" ")[2] for line in self.log_text().splitlines()
                if "video: " in line]

    def test_one_line_for_as_long_as_it_lasts_and_one_when_it_is_over(self):
        self.video.tick(True)
        self.video.proc.poll.return_value = 1
        self.refuses_ffmpeg()
        for self.clock in range(1000, 1600, 5):
            self.video.tick(True)
        self.refuses = lambda command: False
        self.clock = 2000
        self.video.tick(True)
        self.assertEqual(self.lines(), [
            "video: started (start 1)",
            f"video: {self.ffmpeg} cannot be started: {BLOCKED}. It is tried again until it starts",
            "video: started (start 2) after 1000 s without a signal or output. Start 1 had ended: "
            "by itself, ffmpeg with status 1"])

    def test_another_reason_has_a_line_of_its_own(self):
        """As where the old one is gone first, and the new one is not known to Windows yet."""
        self.refuses_ffmpeg()
        for says, self.clock in ((gone, 1000), (gone, 1020), (blocked, 1060), (blocked, 1200)):
            self.says = says
            self.video.tick(True)
        self.assertEqual([GONE in line for line in self.lines()], [True, False])

    def test_a_film_that_ended_for_it_is_said_to_have_ended_for_it(self):
        self.video.tick(True)
        self.refuses_ffmpeg()
        self.clock, self.video.renew = 1020, True
        self.video.tick(True)
        self.refuses = lambda command: False
        self.clock = 1040
        self.video.tick(True)
        self.assertTrue(self.lines()[-1].endswith(
            f"Start 1 had ended: {self.ffmpeg} did not start for the next file"), self.lines()[-1])


if __name__ == "__main__":
    unittest.main()
