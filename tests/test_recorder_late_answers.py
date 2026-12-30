"""What the recorder on Linux does on a computer that is so busy that the system answers late or not
at all: it goes by what it knows. A look that failed says nothing, and least of all that something
has ended."""

import io
import signal
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import linux
from tests import test_recorder_wayland as wayland

LISTS, NO_LIST = "list-sessions) cat sessions ;;", "list-sessions) exit 1 ;;"
TELLS, TELLS_NOTHING = 'show-session) cat "session-$2" ;;', "show-session) exit 1 ;;"
HANGS = "list-sessions) sleep 60 ;;"

SILENT = (NO_LIST, TELLS), (LISTS, TELLS_NOTHING)
"""Both ways in which `loginctl` can fail to tell of the login."""


class Login(wayland.Passes):
    """A recorder of a login whose logind answers late."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0
        self.enterContext(mock.patch.object(time, "monotonic", lambda: self.now))
        self.video, self.audio = self.writers
        self.video.logfh = io.StringIO()

    def answers(self, lists=LISTS, tells=TELLS):
        """What `loginctl` does from now on."""
        self.program("loginctl", f'echo "$1" >> asked\ncase "$1" in {lists} {tells} esac')

    def said(self):
        """The lines of the log since this was called last, without their time."""
        lines = [line.split(" ", 1)[1] for line in self.video.logfh.getvalue().splitlines()]
        self.video.logfh.seek(0)
        self.video.logfh.truncate()
        return lines

    def tick(self):
        display = self.capture.signal(lambda cfg: cfg["display"])
        for writer in self.writers:
            writer.tick(bool(display))
        return self.capture.report([])


NO_ANSWER = ("logind gives no answer about the login at the screen; what it said last counts for "
             "up to 60 s")


class WithoutAnAnswer(Login):
    def test_a_recording_goes_on(self):
        for login, begins in ((self.login, self.tick), (self.wayland, self.recording)):
            login()
            begins()
            programs = [(writer.proc, writer.feeder) for writer in self.writers]
            for way in SILENT:
                self.answers(*way)
                for _ in range(3):
                    self.assertEqual(self.tick()["gate"], "recording")
                    self.now += 5
                self.assertEqual([(one.proc, one.feeder) for one in self.writers], programs)
                self.assertEqual(self.said(), [NO_ANSWER])
                self.answers()
                self.assertEqual(self.tick()["gate"], "recording")
                self.assertEqual(self.said(), [])

    def test_a_command_that_hangs_is_no_answer_either(self):
        self.recording()
        self.answers(HANGS)
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.said(), [NO_ANSWER])

    def test_a_holder_is_left_to_wait_for_the_next_permission(self):
        """Without it the permission is lost, because the desktop has used the saved one up."""
        self.tick()
        holder = self.capture.holder
        holder.say(waiting="answer")
        for way in SILENT:
            self.answers(*way)
            self.assertEqual(self.tick()["gate"], "opening")
            self.assertEqual(holder.signals, [])
        holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def test_a_screen_that_was_locked_stays_so(self):
        self.recording()
        self.wayland(LockedHint="yes")
        self.assertEqual(self.tick()["gate"], "locked")
        for way in SILENT:
            self.answers(*way)
            self.assertEqual(self.tick()["gate"], "locked")
        self.answers()
        self.wayland()
        self.assertEqual(self.tick()["gate"], "opening")

    def test_after_a_minute_there_is_no_login_any_more(self):
        self.x_server(1)        # the one that the compositor runs for X programs
        for login, begins in ((self.login, self.tick), (self.wayland, self.recording)):
            for way in SILENT:
                self.answers()
                login()
                begins()
                self.answers(*way)
                self.tick()
                self.now += 59.5
                self.assertEqual(self.tick()["gate"], "recording")
                self.now += 0.5
                for _ in range(2):
                    self.assertEqual(self.tick()["gate"], "no_session")
                self.assertIsNone(self.video.proc)
                self.assertEqual(self.said(), [NO_ANSWER])
                self.answers()
                self.assertIn(self.tick()["gate"], ("recording", "opening"))

    def test_the_minute_begins_anew_after_each_answer(self):
        self.recording()
        for _ in range(4):
            for way in SILENT:
                self.answers(*way)
                self.tick()
                self.now += 40
                self.assertEqual(self.tick()["gate"], "recording")
                self.answers()
                self.tick()

    def test_a_login_that_is_over_ends_the_recording_at_once(self):
        self.recording()
        self.fact("sessions", "")
        self.assertEqual(self.tick()["gate"], "no_session")
        self.assertEqual(self.said(), [])

    def test_another_login_that_is_not_told_of_is_none(self):
        """Only what was known can go on to count."""
        self.answers()
        self.recording()
        self.fact("sessions", f"8 {linux.os.getuid()} user seat0\n"
                              f"5 {linux.os.getuid()} user seat0\n")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.said(), [])
        self.fact("sessions", f"8 {linux.os.getuid()} user seat0\n")
        self.assertEqual(self.tick()["gate"], "no_session")

    def test_a_computer_without_logind_has_its_own_display_as_before(self):
        self.x_server(7)
        self.remote_desktop(":7")
        for environment, first in (("DISPLAY=:7", ()), ("DISPLAY=:7", (HANGS,)),
                                   ("DISPLAY=:7\nWAYLAND_DISPLAY=of-an-earlier-login", ())):
            for lists in (NO_LIST, HANGS):
                self.capture.session, self.capture.known = None, ""
                self.fact("environment", environment)
                self.answers(*first)
                self.assertEqual(self.tick()["gate"], "recording")
                self.answers(lists)
                for _ in range(2):
                    self.assertEqual(self.tick()["gate"], "recording")
                    self.assertEqual(self.capture.session, ("display:7", "x11"))
        Path(self.bin, "loginctl").unlink()
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.said(), [])

    def test_the_display_that_a_compositor_runs_for_x_programs_is_no_desktop_of_its_own(self):
        """As at a login, when the computer is busy and logind has told nothing yet."""
        self.x_server(1)
        for lists, tells in ((HANGS, TELLS), (LISTS, "show-session) sleep 60 ;;")):
            self.capture.session, self.capture.known = None, ""
            self.answers(lists, tells)
            self.assertEqual(self.tick()["gate"], "no_session")
            self.answers()
            self.assertEqual(self.tick()["gate"], "opening")


class AShareThatEnds(Login):
    """Whose doing it was is asked of logind, too."""

    def ends(self, **found):
        self.recording()
        self.capture.holder.say(closed=True, **found)
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.now += 3

    def test_it_is_asked_again_until_it_answers(self):
        for locked, paused in (("no", True), ("yes", False)):
            self.ends()
            for way in SILENT:
                self.answers(*way)
                for _ in range(2):
                    self.assertEqual(self.tick()["gate"], "share_ended")
                    self.assertFalse(self.capture.pause.exists())
            self.answers()
            self.wayland(LockedHint=locked)
            self.assertEqual(self.tick()["gate"], "paused" if paused else "locked")
            self.assertEqual(self.capture.pause.exists(), paused)
            self.capture.pause.unlink(missing_ok=True)
            self.wayland()
            self.capture.close()


if __name__ == "__main__":
    unittest.main()
