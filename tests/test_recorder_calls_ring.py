"""What the recorder does when a call is over: it closes the file of the sound and says it in the
status (`jobos.client.recorder.supervisor`, `jobos.client.recorder.listening`)."""

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.client.recorder import shared
from jobos.client.recorder import supervisor as S
from tests import test_recorder_listening as listened
from tests import test_recorder_supervisor as recorders
from tests.test_recorder_listening import T0, TALK


class TheFileOfTheSound(listened.Ring):
    """When it is closed, with the end of a call from outside. A look comes every five seconds."""

    def ends(self, after):
        self.listening.call_ended = T0 + after

    def test_it_is_closed_when_the_call_is_over_and_once(self):
        self.play(100, far=TALK)
        self.ends(100)
        self.play(190, far=TALK)
        self.assertEqual([105], self.closes)

    def test_not_for_a_call_that_goes_on(self):
        self.play(200, far=TALK)
        self.listening.call_ended = None
        self.play(90, far=TALK)
        self.assertEqual([], self.closes)

    def test_the_quiet_after_the_call_closes_no_file_more(self):
        self.play(100, far=TALK)
        self.ends(100)
        self.play(190)
        self.assertEqual([105], self.closes)

    def test_a_file_that_was_closed_for_a_quiet_since_then_has_the_end_already(self):
        """A program that plays on has ended the call long before that is known."""
        self.play(100, far=TALK)
        self.play(48)
        self.ends(110)
        self.play(40)
        self.assertEqual([145], self.closes)

    def test_nor_is_a_file_closed_that_began_behind_the_end(self):
        self.play(297, far=TALK)
        self.ends(296)
        self.play(100, far=TALK)
        self.assertEqual([], self.closes)

    def test_a_file_that_has_just_begun_is_closed_when_it_is_ten_seconds_old(self):
        self.play(302, far=TALK)
        self.ends(300)
        self.play(100, far=TALK)
        self.assertEqual([310], self.closes)

    def test_the_end_of_a_period_closes_it_as_well(self):
        self.play(289, far=TALK)
        self.ends(288)
        self.play(200)
        self.assertEqual([], self.closes)

    def test_what_is_said_in_the_next_call_closes_a_file_again(self):
        self.play(100, far=TALK)
        self.ends(100)
        self.play(20)
        self.listening.call_ended = None
        self.play(60, far=TALK)
        self.play(60)
        self.assertEqual([105, 225], self.closes)

    def test_an_end_before_the_first_file_closes_nothing(self):
        self.listening = listened.listening.Listening(self.period)
        self.ends(-60)
        self.play(100, far=TALK)
        self.assertEqual([], self.closes)

    def test_it_says_for_what(self):
        self.play(100, far=TALK)
        self.ends(100)
        self.play(4)
        self.assertEqual("call over", self.listening.close_now(self.t))
        self.assertIs(False, self.listening.close_now(self.t))


class TheRecorder(recorders.Case):
    """The recorder from its first pass to its last, with a clock of its own and stand-ins for its
    programs. The encoder of the sound writes a second of it into its file each second."""

    launcher = recorders.CaptureSeam.launcher

    # A program that JobOS names nowhere: `front/list.json` has browsers and password managers.
    CALLER, NOBODY = ({"softphone"}, {"softphone"}), (set(), set())

    def setUp(self):
        super().setUp()
        self.launcher()
        Path(self.cfg["bound_path"]).touch()
        self.made = self.capturing_ring()
        self.t, self.users, self.far, self.script = T0 + 100.0, self.CALLER, TALK, {}
        self.asked, self.sent, self.said = [], [], {}
        self.made.capture.sound_users = self.sound_users
        self.made.wake = lambda: self.sent.append(self.t - T0)
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: self.t))
        self.enterContext(mock.patch.object(S.time, "sleep", side_effect=self.sleep))
        self.enterContext(mock.patch.object(S.signal, "signal"))

    def sound_users(self):
        self.asked.append(self.t - T0)
        return self.users

    def sleep(self, seconds):
        before, self.t = int(self.t), self.t + seconds
        sound = self.made.writers[1]
        if int(self.t) > before and sound.alive():
            name = sound.encoders[-1][1]
            with open(os.path.join(self.root, name), "ab") as out:
                out.write(b"" if out.tell() else listened.head())
                out.write(listened.cluster(before - ring.parse_name(name)[1], self.far,
                                           listened.SILENCE))
        self.said[self.t - T0] = self.call()
        for at in [at for at in self.script if T0 + at <= self.t]:
            for name, value in self.script.pop(at).items():
                setattr(self.made.capture if name == "answer" else self, name, value)

    def call(self):
        """The part `call` of the status, in seconds since the beginning of the period."""
        try:
            with open(self.cfg["status_path"], encoding="utf-8") as source:
                call = json.load(source).get("call", {})
        except FileNotFoundError:
            return {}
        return {key: at if at is None else at - T0 for key, at in call.items()}

    def run_until(self, ends, script=None):
        """Let the recorder run from second 100 on. `script` says by the second what changes: who
        uses the sound, what the others say, or the signal, which is `answer`."""
        self.script = {**(script or {}), ends: {"stopped": True}}
        self.assertEqual(0, self.made.run())

    @property
    def stopped(self):
        return self.made.stop_flag

    @stopped.setter
    def stopped(self, value):
        self.made.stop_flag = value

    def sound_files(self):
        return sorted(ring.parse_name(name)[1] - T0 for name in os.listdir(self.root)
                      if name.startswith("a-"))

    def test_it_looks_every_two_seconds_while_it_records(self):
        self.run_until(120, {110: {"answer": ""}, 116: {"answer": "screen 1"}})
        self.assertEqual([100, 102, 104, 106, 108], self.asked[:5])
        self.assertEqual([], [at for at in self.asked if 110 < at < 116])
        self.assertGreater(self.asked[-1], 116)

    def test_the_end_of_a_call_closes_the_file_at_once_and_is_said(self):
        self.run_until(180, {130: {"users": self.NOBODY}})
        first, second = self.sound_files()
        self.assertEqual(100, first)
        self.assertTrue(135 <= second <= 138, second)
        self.assertEqual(1, len(self.sent))
        self.assertTrue(second <= self.sent[0] <= second + 2, self.sent)
        self.assertEqual({"since": 100, "ended": None}, self.said[129])
        self.assertEqual({"since": 100, "ended": 128}, self.said[self.sent[0]])
        self.assertIn("audio: a new file, because the call is over", self.log_text())

    def test_a_call_that_has_ended_stays_in_the_last_status(self):
        self.run_until(180, {130: {"users": self.NOBODY}})
        self.assertEqual({"since": 100, "ended": 128}, self.call())

    def test_of_one_that_went_on_the_last_status_says_nothing(self):
        self.run_until(180)
        self.assertEqual({"since": 100, "ended": None}, self.said[179])
        self.assertEqual({}, self.call())
        self.assertEqual([100], self.sound_files())

    def test_who_leaves_and_locks_the_screen_has_ended_the_call(self):
        self.run_until(180, {130: {"users": self.NOBODY}, 133: {"answer": ""}})
        self.assertEqual({"since": 100, "ended": 128}, self.call())

    def test_of_a_call_behind_a_locked_screen_nothing_is_said(self):
        self.run_until(200, {130: {"answer": ""}, 150: {"answer": "screen 1"}})
        self.assertEqual({}, self.said[140])
        self.assertEqual({"since": 151, "ended": None}, self.said[199])

    def test_a_quiet_far_side_ends_the_call_of_a_program_that_plays_on(self):
        self.run_until(250, {130: {"users": (set(), {"softphone"}), "far": listened.SILENCE}})
        ended = [at for at, call in self.said.items() if call.get("ended")]
        self.assertTrue(175 <= ended[0] <= 185, ended[0])
        self.assertEqual({"since": 100, "ended": 128}, self.call())

    def test_a_program_that_plays_on_and_is_heard_ends_it_after_two_minutes(self):
        self.run_until(290, {130: {"users": (set(), {"softphone"})}})
        ended = [at for at, call in self.said.items() if call.get("ended")]
        self.assertTrue(250 <= ended[0] <= 253, ended[0])

    def test_where_the_system_does_not_tell_nothing_is_said(self):
        for users in (None, "no method"):
            with self.subTest(users=users):
                self.setUp()
                self.users = users
                if users:
                    del self.made.capture.sound_users
                self.run_until(130)
                self.assertNotIn({"since": 100, "ended": None}, self.said.values())
                status = json.loads(Path(self.cfg["status_path"]).read_text(encoding="utf-8"))
                self.assertNotIn("call", status)

    def test_no_program_is_named_in_any_file(self):
        self.run_until(180, {130: {"users": self.NOBODY}})
        for directory, _names, files in os.walk(self.tmp):
            for name in files:
                if name != S.LOCK:      # it is empty, and on Windows a file with a lock is not read
                    self.assertNotIn(b"softphone", Path(directory, name).read_bytes(), name)

    def test_a_clock_that_is_set_back_does_not_keep_it_from_looking(self):
        self.made.looked_at = self.t + 3600
        self.run_until(106)
        self.assertEqual([100, 102, 104], self.asked)


class AModuleOfItsOwn(unittest.TestCase):
    def test_it_knows_nothing_of_calls_unless_it_says_so(self):
        self.assertIsNone(shared.Capture.sound_users(SimpleNamespace()))


if __name__ == "__main__":
    unittest.main()
