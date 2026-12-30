"""The permission that a desktop on Wayland saves for the next time, and what JobOS does so that it
is not lost. GNOME deletes it as soon as it is given it for a new session, and gives the next one
with the answer that opens the session. So a request that is ended in between has used it up."""

import io
import math
import signal
import time
import unittest
from contextlib import redirect_stderr
from unittest import mock

from jobos import files
from jobos.client import describe
from jobos.client.recorder import linux
from tests import test_recorder_linux as stand_ins
from tests import test_recorder_wayland as wayland

CALLS = "CreateSession", "SelectSources", "Start"
NEVER = 100_000
"""Seconds after which no test is still running."""


class WhileTheDesktopHasIt(wayland.Holding):
    """A holder that opens a session from the saved token."""

    GRANTED, NEEDED = {"consent": "granted"}, {"consent": "needed"}
    DENIED, WAITING = {"consent": "denied"}, {"waiting": "dark"}

    def restore(self, until=None):
        """What it said, to the hundredth of a second. It is told to stop at the second `until`,
        and otherwise ends by itself."""
        if until:
            self.world.at(until, self.world.signal, signal.SIGTERM)
        self.hold(interactive=False)
        return [(round(seconds, 2), answer) for seconds, answer in self.said]

    def dark(self, *nights):
        self.world.nights = nights
        self.world.says = {wayland.GNOME: lambda _: self.world.dark}

    def answers(self, code, **results):
        """The person does, in the dialog that is open."""
        path = f"{linux.DESKTOP}/request/1_23/{self.world.dialog['handle_token']}"
        self.world.emit(linux.BUS, path, linux.REQUEST, "Response", code, results)

    def allows(self):
        self.answers(0, streams=[(46, {})], restore_token="next")

    def closed(self):
        """What the holder has closed: "session" or "request" for each."""
        return ["session" if path == "/session" else "request" for path in self.world.closed]

    def test_a_busy_desktop_is_waited_for(self):
        for call in CALLS:
            for seconds in (1, 10, 90):
                with self.subTest(call, seconds=seconds):
                    self.setUp()
                    self.world.takes = {call: seconds}
                    self.assertEqual(self.restore(until=200),
                                     [(round(seconds + 0.02, 2), self.GRANTED)])
                    self.assertEqual(self.token.read_text(), "next")
                    self.assertEqual(self.closed(), ["session"])

    def test_one_that_never_answers_has_two_minutes_for_each_call(self):
        for number, call in enumerate(CALLS):
            with self.subTest(call):
                self.setUp()
                self.world.takes = {call: NEVER}
                self.assertEqual(self.restore(),
                                 [(round(120 + number / 100, 2), self.NEEDED)])
                self.assertEqual(len(self.world.requested), number + 1)
                # It has been given nothing where it did not even open a session.
                self.assertEqual(self.given, [0.01] if number else [])
                self.assertEqual(self.closed(), ["request", "session"] if number else ["request"])

    def test_the_binding_does_not_end_a_call_sooner(self):
        """It would after twenty-five seconds, and the portal would go on without it."""
        asked = []

        class Portal(wayland.Portal):
            def SelectSources(self, session, options, reply_handler, error_handler, timeout):
                asked.append(timeout)
                super().SelectSources(session, options, reply_handler, error_handler, timeout)
        with mock.patch.object(wayland, "Portal", Portal):
            self.restore(until=30)
        self.assertEqual(asked, [linux.ANSWER_SECONDS])

    def test_it_is_not_given_away_while_the_screen_is_dark(self):
        """The screen was on when the holder looked, and the desktop took its time then."""
        self.world.takes = {"CreateSession": 10}
        self.dark((5, 20))
        self.assertEqual(self.restore(until=60), [(10, self.WAITING), (32.02, self.GRANTED)])
        self.assertEqual(self.given, [32])
        self.assertEqual(self.world.requested, [0, 22, 32, 32.01])

    def test_a_lock_in_the_middle_leaves_the_dialog_to_the_person(self):
        """GNOME casts nothing behind a lock. It has used the permission up by then, and its dialog
        stands behind the lock until the person comes back."""
        self.dark((0.015, 50))
        self.world.at(60, self.allows)
        self.assertEqual(self.restore(until=90), [(60, self.GRANTED)])
        self.assertEqual(self.closed(), ["session"])

    def test_a_desktop_whose_dialog_the_lock_has_outlasted_is_asked_again_after_it(self):
        self.dark((0.015, 500))
        self.assertEqual(self.restore(until=600), [(120.02, self.WAITING), (502.05, self.GRANTED)])

    def test_a_holder_that_is_told_to_stop_waits_for_the_next_one(self):
        for seconds, ends, saved in ((1.5, 1.52, "next"), (10, 2.5, "saved")):
            with self.subTest(seconds):
                self.setUp()
                self.world.takes = {"Start": seconds}
                self.assertEqual(self.restore(until=0.5), [])
                self.assertEqual((round(self.world.seconds, 2), self.token.read_text()),
                                 (ends, saved))
                self.assertEqual(self.closed()[-1], "session")

    def test_it_waits_no_longer_behind_a_lock(self):
        self.dark((0.015, 100))
        self.assertEqual(self.restore(until=5), [])
        self.assertEqual(round(self.world.seconds, 2), 7)

    def test_one_that_has_not_given_it_away_stops_at_once(self):
        self.world.takes = {"CreateSession": 10}
        with self.assertRaises(wayland.Killed):
            self.restore(until=5)
        self.assertEqual(self.given, [])

    def test_only_the_persons_no_is_one(self):
        """All portals tell it with the code 1."""
        for code, said in ((1, self.DENIED), (2, self.NEEDED)):
            with self.subTest(code):
                self.setUp()
                self.dark((0.015, 4))
                self.world.at(5, self.answers, code)
                self.assertEqual(self.restore(), [(5, said)])

    def test_a_session_that_the_desktop_ends_is_no_no_unless_the_person_said_it(self):
        for no in (False, True):
            with self.subTest(no=no):
                self.setUp()
                self.dark((0.015, 4))
                self.world.at(5, self.world.close_share)
                if no:
                    self.world.at(5.5, self.answers, 1)
                self.assertEqual(self.restore(),
                                 [(5.5, self.DENIED) if no else (6, self.NEEDED)])


class Refused(wayland.Holding):
    """A saved token that the portal does not even take, as from a damaged file."""

    def setUp(self):
        super().setUp()
        self.world.refused = ["saved"]
        self.complaints = io.StringIO()
        self.enterContext(redirect_stderr(self.complaints))

    def test_whoever_asks_for_the_dialog_gets_it(self):
        self.world.at(30, self.world.signal, signal.SIGTERM)
        self.assertEqual(self.hold(interactive=True), [(0.04, {"consent": "granted"})])
        self.assertEqual(self.token.read_text(), "next")
        self.assertIn("Restore token is not a valid UUID", self.complaints.getvalue())

    def test_a_start_without_a_person_has_come_to_nothing_and_is_tried_again_later(self):
        self.assertEqual(self.hold(interactive=False), [(0.02, {"consent": "needed"})])
        self.assertEqual(self.token.read_text(), "saved")

    def test_an_error_that_is_not_about_a_token_is_told(self):
        self.token.unlink()
        self.world.refused = [None]
        for interactive in (True, False):
            with self.assertRaises(wayland.World.DBusException):
                self.hold(interactive)


class Lost(wayland.Passes):
    """What the recorder does while the desktop has the saved token, and after an opening that came
    to nothing."""

    def setUp(self):
        super().setUp()
        # A whole number, and steps of eighths below: tenths do not add up to the second again.
        self.now = float(math.ceil(time.monotonic()))
        self.enterContext(mock.patch.object(time, "monotonic", lambda: self.now))

    def says(self, **line):
        """The holder says something, and the recorder takes it in. Returns its state."""
        self.capture.holder.say(**line)
        return self.tick()

    def given(self):
        """The holder of a recorder that has just given the token away."""
        self.tick()
        self.assertEqual(self.says(waiting="answer")["gate"], "opening")
        return self.capture.holder

    def lock(self):
        self.wayland(LockedHint="yes")

    def test_a_lock_or_a_pause_leaves_the_holder_until_the_desktop_has_answered(self):
        for begin, end, gate in ((self.lock, self.wayland, "locked"),
                                 (lambda: self.capture.pause.touch(),
                                  lambda: self.capture.pause.unlink(), "paused")):
            for read in (True, False):
                with self.subTest(gate, read=read):
                    self.tick()
                    holder = self.capture.holder
                    holder.say(waiting="answer")
                    if read:
                        self.tick()
                    begin()
                    for _ in range(3):
                        self.assertEqual(self.tick()["gate"], gate)
                    self.assertEqual(holder.signals, [])
                    self.assertEqual(self.says(consent="granted")["gate"], gate)
                    self.assertEqual(holder.signals, [signal.SIGTERM])
                    self.assertIsNone(self.capture.holder)
                    end()
                    self.assertEqual(self.tick()["gate"], "opening")
                    self.capture.close()

    def test_one_that_has_given_nothing_away_is_ended_by_a_lock(self):
        self.tick()
        holder = self.capture.holder
        self.lock()
        self.tick()
        self.assertEqual(holder.signals, [signal.SIGTERM])

    def test_a_wait_behind_the_lock_ends_once_nothing_is_given_away_any_more(self):
        holder = self.given()
        self.lock()
        self.tick()
        self.assertEqual(self.says(waiting="dark")["gate"], "locked")
        self.assertEqual(holder.signals, [signal.SIGTERM])

    def test_an_opening_that_came_to_nothing_is_tried_again_at_growing_distances(self):
        self.tick()
        for seconds in (5, 10, 20, 40, 80, 160, 320, 640, 900, 900):
            self.assertEqual(self.says(consent="needed")["gate"], "consent_needed")
            self.now += seconds - 0.125
            self.tick()
            self.assertIsNone(self.capture.holder, seconds)
            self.now += 0.125
            self.assertEqual(self.tick()["gate"], "consent_needed")
            self.assertEqual(self.capture.holder.args[-1], "restore")
        self.assertEqual(self.says(consent="granted")["gate"], "recording")
        self.capture.close()
        self.tick()
        self.says(consent="needed")
        self.now += 5
        self.tick()
        self.assertIsNotNone(self.capture.holder)       # they begin anew

    def test_an_unlock_tries_it_at_once(self):
        self.tick()
        for _ in range(3):
            self.says(consent="needed")
            self.now += 40
            self.tick()
        self.says(consent="needed")
        self.lock()
        self.tick()
        self.assertIsNone(self.capture.holder)
        self.wayland()
        self.tick()
        self.assertEqual(self.capture.holder.args[-1], "restore")

    def test_a_recorder_that_starts_tries_it_unless_the_person_has_said_no(self):
        for consent, tries in (("needed", 1), ("denied", 0)):
            files.write_json(self.capture.status, {"consent": consent})
            self.holders.clear()
            self.capture, self.writers = stand_ins.recorder_of(self.cfg)
            self.addCleanup(self.capture.close)
            for _ in range(2):
                self.tick()
                self.now += 1000
            self.assertEqual(len(self.holders), tries, consent)

    def test_without_a_saved_one_nobody_is_asked(self):
        self.capture.token.unlink()
        for _ in range(3):
            self.assertEqual(self.tick()["gate"], "consent_needed")
            self.now += 1000
        self.assertEqual(self.holders, [])

    def test_a_request_for_the_dialog_waits_for_the_answer_that_is_due(self):
        holder = self.given()
        files.write_json(self.capture.request, {"id": "one"})
        self.tick()
        self.assertEqual((holder.signals, len(self.holders)), ([], 1))
        self.says(consent="needed")
        self.assertEqual(self.capture.holder.args[-1], "ask")
        self.assertEqual(self.says(consent="granted")["consent_request"], "one")

    def test_after_ten_seconds_it_is_said_that_the_desktop_may_be_asking(self):
        self.given()
        self.now += 9.875
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"]), ("opening", "closed"))
        self.now += 0.125
        status = self.tick()
        self.assertEqual((status["gate"], status["portal"]), ("consent_needed", "asks"))
        whole = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "capture": status}
        self.assertEqual(describe.lines(whole, time.time(), system="linux"), [
            "The recorder runs and waits for the desktop's answer. If it asks which screen to "
            "share, choose the screen there and allow it."])
        self.assertEqual(describe.word(whole, {}, time.time(), True, None, "linux"), (
            "cannot", "JobOS waits for the desktop. If it asks which screen to share, allow it. "
                      "Nothing is recorded."))
        self.assertEqual(self.says(consent="granted")["portal"], "open")

    def test_a_dialog_that_a_person_asked_for_is_told_from_the_start(self):
        files.write_json(self.capture.request, {"id": "one"})
        self.assertEqual(self.tick()["portal"], "asks")


if __name__ == "__main__":
    unittest.main()
