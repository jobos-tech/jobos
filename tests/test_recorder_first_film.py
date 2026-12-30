"""A film that is closed before the end of its period, because somebody waits for it: `jobos setup`
for the first one of a computer, or whoever asks about the last minutes. The recorder closes it once
it has twenty seconds, and goes on with the next one.

The recorder is that of `tests/test_recorder_listening.py`, with a stand-in for its programs and a
clock that the tests move.
"""

import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client import uploader
from jobos.client.recorder import supervisor as S
from tests import test_recorder_listening as listening
from tests import test_recorder_supervisor as recorders

T0 = listening.T0       # the start of a period


class Asked(listening.WhatTheRecorderDoes):
    """A recorder whose pictures and sound begin when the test says so."""

    lasting = ("video", "audio")

    def setUp(self):
        super().setUp()
        self.made.capture.lasting = self.lasting
        self.t = T0 + 40.0
        self.made.listening.close_now = lambda t: None
        self.request = S.film_request(self.cfg["state_dir"])
        self.request.parent.mkdir()

    def asks(self, who=S.SETUP):
        S.ask_for_the_film(self.cfg["state_dir"], self.t, who)
        self.assertTrue(self.request.is_file())

    def grows(self, at, size=1000):
        """The film and the sound of this second have so many bytes by now."""
        for track in ("v", "a"):
            recorders.put(self.root, track, T0 + at, size=size, mtime=self.t)

    def films(self):
        """The films that the uploader takes for finished, as it reads the status."""
        found = ring.closed(ring.list_segments(self.root), self.t,
                            writing=uploader.being_written(Path(self.root)))
        return [segment.start - T0 for segment in found if segment.track == "v"]

    def rests(self, seconds, then=lambda: None, sig="screen 1"):
        """Let the recorder wait and make passes for so many seconds, as its loop does. `then`
        happens after each quarter of a second. Returns the moments at which a pass had new files
        begun, by the programs of the sound: those of the film can be a little later."""
        changed, until = [], self.t + seconds

        def sleep(waited):
            self.t += waited
            then()

        slept = SimpleNamespace(**{**vars(time), "sleep": sleep})
        while self.t < until:
            with mock.patch.object(S, "time", slept):
                self.made.rest(min(S.PASS_SECONDS, until - self.t))
            before = self.made.writers[1].proc
            self.one_pass(sig)
            if self.made.writers[1].proc is not before:
                changed.append(self.t - T0)
        return changed

    def one_wait(self):
        """For how long the recorder waits for its next pass."""
        before = self.t
        with mock.patch.object(S, "time", SimpleNamespace(**{
                **vars(time), "sleep": lambda waited: setattr(self, "t", self.t + waited)})):
            self.made.rest(S.PASS_SECONDS)
        return self.t - before

    def both_begin(self):
        """The programs that were started last have begun their files."""
        for writer in self.made.writers:
            if writer.alive():
                _program, earliest = writer.encoders[-1]
                recorders.put(self.root, writer.prefix, ring.parse_name(earliest)[1], mtime=self.t)


for _name in dir(listening.WhatTheRecorderDoes):    # which are run in their own class
    if _name.startswith("test_"):
        setattr(Asked, _name, None)


class OfFilesThatFfmpegCuts(Asked):
    def test_the_film_is_closed_once_it_has_twenty_seconds_and_the_next_one_goes_on(self):
        self.one_pass()
        self.grows(40)
        self.asks()
        self.assertEqual(self.rests(19.75), [])
        self.assertTrue(self.request.is_file())
        self.assertEqual(self.rests(1, self.both_begin), [60.0])
        self.assertFalse(self.request.exists())
        self.assertEqual(self.asked, [[40]], "the upload loop is asked for a pass")
        self.assertEqual([writer.restarts for writer in self.made.writers], [1, 1])
        self.assertEqual(self.rests(60, self.both_begin), [], "one request, one change of files")
        self.assertIn("a new file of each, because the setup waits for the first one",
                      self.log_text())

    def test_the_feeder_of_the_sound_goes_on(self):
        self.one_pass()
        self.grows(40)
        video, audio = self.made.writers
        picture, sound = video.feeder, audio.feeder
        self.asks()
        self.rests(21, self.both_begin)
        self.assertIsNot(video.feeder, picture)
        self.assertIs(audio.feeder, sound)

    def test_a_film_that_is_long_enough_is_closed_at_once(self):
        self.one_pass()
        self.grows(40)
        self.assertEqual(self.rests(60), [])
        self.asks()
        self.assertEqual(self.rests(2, self.both_begin), [100.25])

    def test_it_counts_from_the_first_picture(self):
        """Where it comes after the request. A file that is empty has none."""
        self.one_pass()
        self.asks()
        self.assertEqual(self.rests(10), [])
        self.grows(50, size=0)
        self.assertEqual(self.rests(10), [])
        self.grows(50)
        self.assertEqual(self.rests(19.75), [])
        self.assertEqual(self.rests(1, self.both_begin), [80.25])

    def test_a_question_about_the_last_minutes_closes_it_as_well(self):
        self.one_pass()
        self.grows(40)
        self.rests(10)
        self.asks(S.QUESTION)
        self.assertEqual(self.rests(9.5), [], "it has the twenty seconds first, as for the setup")
        self.assertEqual(self.rests(1, self.both_begin), [60.0])
        self.assertFalse(self.request.exists())
        self.assertEqual(self.asked, [[40]])
        self.assertIn("a new file of each, because somebody asks about the last minutes",
                      self.log_text())
        self.assertNotIn("the setup", self.log_text())

    def test_a_question_is_answered_by_the_film_that_ends_after_it(self):
        """At the end of a period that film is over a moment later, and the next one begins after
        the question. The setup asks before its first film begins, and waits for that one."""
        for who, later, changes in ((S.QUESTION, 1, 0), (S.QUESTION, 0, 1), (S.SETUP, 1, 1)):
            with self.subTest(who=who, later=later):
                self.t += 3600
                self.asks(who)
                self.t += later
                self.one_pass(sig="")
                self.one_pass()
                self.both_begin()
                self.t += 2
                self.assertEqual(len(self.rests(1)), 0)
                self.assertEqual(self.request.exists(), bool(changes), "it is not followed later")
                self.assertEqual(len(self.rests(40, self.both_begin)), changes)
                self.assertIsNone(self.made.closed_early)

    def test_a_question_from_before_the_computer_slept_closes_nothing(self):
        """Nobody waits for the film any more after a minute."""
        for sleeps, changes in ((59, 1), (61, 0)):
            with self.subTest(sleeps=sleeps):
                self.t += 3600
                self.one_pass(sig="")
                self.one_pass()
                self.both_begin()
                self.t += 25
                self.asks(S.QUESTION)
                self.t += sleeps
                self.assertEqual(len(self.rests(40, self.both_begin)), changes)
                self.assertFalse(self.request.exists())

    def test_during_a_pause_the_setup_waits_for_ten_minutes(self):
        for who, pause, changes in ((S.SETUP, 570, 1), (S.SETUP, 601, 0)):
            with self.subTest(who=who, pause=pause):
                self.t += 3600
                self.one_pass(sig="")
                self.asks(who)
                self.assertEqual(self.rests(pause, sig=""), [])
                self.assertTrue(self.request.is_file())
                self.one_pass()
                self.both_begin()
                self.t += 2
                self.assertEqual(len(self.rests(40, self.both_begin)), changes)
                self.assertFalse(self.request.exists())

    def test_a_request_from_the_future_is_removed(self):
        """The clock was set back since."""
        self.one_pass()
        self.grows(20)
        self.asks()
        self.t -= 5
        self.assertEqual(self.rests(1), [])
        self.assertFalse(self.request.exists())

    def test_one_that_cannot_be_removed_is_not_followed_twice(self):
        self.one_pass()
        self.grows(40)
        self.asks()
        with mock.patch.object(S.files, "remove", side_effect=PermissionError):
            self.assertEqual(self.rests(100, self.both_begin), [60.0])
        self.assertEqual(self.asked, [[40]], "nor is its film sent for twice")
        self.asks()
        self.assertEqual(len(self.rests(25, self.both_begin)), 1, "another one is another request")

    def test_one_that_cannot_be_read_or_makes_no_sense_ends_nothing(self):
        self.one_pass()
        self.grows(40)
        self.rests(30)
        said = {"id": "x", "at": self.t, "for": S.SETUP}
        for text in ("", "{", "[]", "3", json.dumps(said | {"id": 7}), '{"id": "x"}',
                     json.dumps(said | {"at": "now"}), json.dumps(said | {"at": None}),
                     json.dumps({"id": "x", "at": self.t}), json.dumps(said | {"for": "nobody"}),
                     json.dumps(said | {"for": [S.SETUP]})):
            with self.subTest(text=text):
                self.request.write_text(text, encoding="utf-8")
                self.assertEqual(self.rests(6), [])
        self.request.unlink()
        self.request.mkdir()
        self.assertEqual(self.rests(30), [])

    def test_an_encoder_that_ends_during_the_look_fails_nothing(self):
        """The name that was found says when its film began, also once nobody writes it any more."""
        self.one_pass()
        self.grows(40)
        self.rests(10)
        self.asks()
        film, seen = self.made.writers[0], []

        def poll():
            seen.append(self.t)
            return None if len(seen) == 1 else 1

        with mock.patch.object(film.proc, "poll", poll):
            self.assertFalse(self.made.close_on_request())
            self.assertGreater(len(seen), 0)
        self.assertEqual(self.made.requested[1:], (ring.segment_name("v", T0 + 40), T0 + 40))

    def test_the_end_of_its_period_closes_the_film_where_that_is_near(self):
        """No two files get one name, and nothing is done for the request after that."""
        self.t = T0 + 270.0
        self.one_pass()
        self.grows(270)
        self.asks()
        self.assertEqual(self.rests(29.75), [])
        self.assertTrue(self.request.is_file())

        def cut():      # which ffmpeg makes by itself
            if self.t >= T0 + 301:
                self.grows(301)

        self.assertEqual(self.rests(60, cut), [])
        self.assertFalse(self.request.exists())
        self.assertEqual(self.asked, [[270]])

    def test_a_film_left_to_that_end_for_a_question_is_sent_as_soon_as_the_next_one_is_there(self):
        """The upload loop would find it at its next pass alone, up to fifteen seconds later. The
        end of the sound has a pass asked for too, but at another moment. And the recorder can meet
        the question when the film is over and the next one runs already."""
        for asked_at, begins in ((290, 301), (299.75, 300)):
            with self.subTest(asked_at=asked_at):
                self.setUp()
                self.t, sent = T0 + 270.0, []
                self.made.wake = lambda sent=sent: sent.append((self.t - T0, self.films()))
                self.one_pass()
                self.grows(270)
                self.rests(asked_at // 1 - 270)
                self.t = T0 + asked_at

                def cut(begins=begins):     # which ffmpeg makes by itself, of the film first
                    for track, later in (("v", 0), ("a", 3)):
                        if self.t >= T0 + begins + later:
                            recorders.put(self.root, track, T0 + begins, size=1000, mtime=self.t)

                self.asks(S.QUESTION)
                self.assertEqual(self.rests(begins + 1 - asked_at, cut), [])
                self.assertEqual(sent, [(begins, [270])])
                self.assertFalse(self.request.exists())
                self.assertEqual(self.rests(60, cut), [], "the next film is not closed for it")
                self.assertEqual([films for _, films in sent], [[270], [270]],
                                 "once more for the sound, and that is all")

    def test_a_pause_closes_the_film_as_well(self):
        self.one_pass()
        self.grows(40)
        self.asks()
        self.assertEqual(self.rests(8), [])
        self.one_pass(sig="")
        self.t += 30
        self.one_pass()
        self.both_begin()
        self.t += 2
        self.assertEqual(self.rests(60), [])
        self.assertFalse(self.request.exists())

    def test_the_upload_loop_is_asked_once_the_next_film_is_there(self):
        self.one_pass()
        self.grows(40)
        self.made.closed_early = ring.segment_name("v", T0 + 40)
        self.rests(12)
        self.assertEqual(self.asked, [])

    def test_programs_that_end_before_the_first_picture_leave_the_request(self):
        self.one_pass()
        self.asks()
        self.assertEqual(self.rests(3), [])
        for writer in self.made.writers:
            writer.stop()
        self.one_pass()
        self.t += 2
        self.both_begin()
        self.assertEqual(len(self.rests(25, self.both_begin)), 1)


class OfAStillScreen(Asked):
    """GNOME gives a program that begins to read the screen its first picture when something on it
    changes. Until then the film goes on in the programs that write it."""

    late = 65

    def setUp(self):
        super().setUp()
        self.made.capture.first_picture_seconds = self.late
        self.film, _sound = self.made.writers
        self.sent = []          # the film that was open when the upload loop was asked for a pass
        self.made.wake = lambda: self.sent.append(self.film.writing(self.made.listing()))
        self.one_pass()
        self.grows(40)
        self.one_pass()
        self.asks()
        self.before = self.film.proc, self.film.feeder
        self.rests(20.5, self.goes_on)
        self.assertEqual((self.film.proc, self.film.feeder), self.before)
        self.assertIsNotNone(self.film.ahead)
        self.next = self.film.ahead
        self.assertIn("video: the next file has no picture yet; this one goes on for up to 65 s",
                      self.log_text())

    def goes_on(self):
        """The film that is open grows."""
        self.grows(40, size=int(self.t) - T0)

    def runs(self, programs):
        return [one.poll() is None for one in programs]

    def begins_with(self, second):
        recorders.put(self.root, "v", T0 + second, mtime=self.t)

    def test_the_film_goes_on_until_the_next_one_has_begun(self):
        self.rests(50, self.goes_on)
        self.assertEqual((self.runs(self.before), self.runs(self.next)), ([True] * 2, [True] * 2))
        status = self.one_pass()
        self.assertEqual(status["writing"]["v"], ring.segment_name("v", T0 + 40))
        self.assertEqual(status["video"]["state"], "running")
        self.assertEqual(self.sent, [], "it is not over")
        self.assertEqual(self.one_wait(), S.PASS_SECONDS)
        self.goes_on()
        self.begins_with(int(self.t) - T0)
        began = self.t
        self.assertEqual(self.one_wait(), 0.25, "the next pass comes at once")
        self.one_pass()
        self.assertEqual((self.film.proc, self.film.feeder), self.next)
        self.assertEqual((self.film.ahead, self.runs(self.before), self.runs(self.next)),
                         (None, [False] * 2, [True] * 2))
        self.one_pass()
        self.assertEqual(self.sent, [ring.segment_name("v", int(began))])
        self.assertEqual(self.film.restarts, 1, "a new file is not a restart")

    def test_after_65_seconds_the_next_programs_are_given_up(self):
        """Without a picture they would leave a gap. The end of the period closes the film."""
        self.rests(64, self.goes_on)
        self.assertEqual(self.film.ahead, self.next)
        self.rests(6, self.goes_on)
        self.assertEqual((self.film.ahead, self.runs(self.before), self.runs(self.next)),
                         (None, [True] * 2, [False] * 2))
        self.assertEqual((self.film.proc, self.film.feeder), self.before)
        self.assertEqual(self.rests(60, self.goes_on), [], "nor are they started once more")
        self.assertIsNone(self.film.ahead)

    def test_close_to_the_end_of_its_period_the_next_programs_are_ended(self):
        """Both could begin a file in the second of that end, in which GNOME's clock changes."""
        self.film.goes_on_until += 300
        self.rests(300 - 60.5 - S.NEAR_A_CUT_SECONDS - 1, self.goes_on)
        self.assertIsNotNone(self.film.ahead)
        self.rests(1, self.goes_on)
        self.assertEqual((self.film.ahead, self.runs(self.before), self.runs(self.next)),
                         (None, [True] * 2, [False] * 2))
        self.assertEqual((self.film.proc, self.film.feeder), self.before)

    def test_next_programs_that_have_ended_are_started_again_and_the_film_goes_on(self):
        for one in (0, 1):
            with self.subTest(ended=one):
                ahead, began = self.film.ahead, self.t
                ahead[one].poll.return_value = 1
                self.film.writing(self.made.listing())      # as the status asks
                self.rests(0.25, self.goes_on)
                self.assertEqual(self.t - began, 0.25)
                self.assertEqual(self.runs(ahead), [False] * 2, "and what was left of them ended")
                self.assertEqual(self.runs(self.film.ahead), [True] * 2)
                self.assertIsNot(self.film.ahead[one], ahead[one])
                self.assertEqual((self.film.proc, self.film.feeder), self.before)
        self.assertEqual(self.film.goes_on_until, T0 + 60 + 65, "which begins no new wait")
        self.assertEqual(self.made.capture.exits, [],
                         "the module for Wayland would take the share from the film")
        # Where they end again and again there is one start in each pass, and none in between.
        self.film.ahead[0].poll.return_value = 1
        self.one_pass()
        self.film.ahead[0].poll.return_value = 1
        self.film.writing(self.made.listing())
        self.assertEqual(self.one_wait(), S.PASS_SECONDS)

    def test_another_cut_later_has_a_wait_of_its_own(self):
        self.rests(66, self.goes_on)
        self.assertIsNone(self.film.ahead)
        self.film.cut = True
        self.one_pass()
        self.assertIsNotNone(self.film.ahead)
        self.assertEqual(self.film.goes_on_until, self.t + 65)

    def goes_over(self):
        """The next programs have their first picture now, and the film before ends."""
        self.goes_on()
        self.begins_with(int(self.t) - T0)
        self.one_pass()
        self.assertEqual((self.film.proc, self.film.feeder, self.film.ahead), (*self.next, None))

    def test_a_cut_within_the_wait_of_another_has_a_wait_of_its_own(self):
        """As where one question follows on another within a minute. The programs of the film that
        is to begin then would have only what is left of the wait of the first."""
        self.rests(9, self.goes_on)
        self.goes_over()
        self.rests(30)
        self.film.cut = True
        self.one_pass()
        self.assertIsNotNone(self.film.ahead)
        self.assertEqual(self.film.goes_on_until, self.t + 65)

    def test_a_cut_that_is_asked_for_while_the_next_programs_wait_is_done_by_them(self):
        self.rests(9, self.goes_on)
        self.film.cut = True
        self.goes_over()
        self.one_pass()
        self.assertEqual((self.film.proc, self.film.feeder, self.film.ahead), (*self.next, None))

    def test_a_pause_ends_both(self):
        self.one_pass(sig="")
        self.assertEqual((self.film.ahead, self.runs(self.before), self.runs(self.next)),
                         (None, [False] * 2, [False] * 2))

    def test_new_programs_that_are_asked_for_do_not_wait(self):
        """As where another application is to be left out from now on, also in the same second."""
        self.film.renew = self.film.cut = True
        self.one_pass()
        self.assertIsNone(self.film.ahead)
        self.assertEqual(self.runs(self.before) + self.runs(self.next), [False] * 4)
        self.assertTrue(self.film.alive())

    def test_a_next_film_that_begins_at_once_is_gone_over_to_at_once(self):
        """As where the screen changes all the time."""
        self.film._give_up_the_next()
        self.film.cut = True
        with mock.patch.object(self.film, "await_file",
                               lambda: self.begins_with(int(self.t) - T0)):
            self.one_pass()
        self.assertIsNone(self.film.ahead)
        self.assertEqual(self.runs(self.before), [False] * 2)
        # The pass had read the ring before that, so its status does not name the next film.
        self.made.sound = ring.segment_name("a", int(self.t))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.one_wait(), 0.25)
        self.one_pass()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.one_wait(), S.PASS_SECONDS)

    def test_nothing_else_waits_for_it(self):
        """The file of the sound does not, nor does a film where the capture has no such value."""
        sound = self.made.writers[1]
        self.film.stop()
        recorders.put(self.root, "a", T0 + 60, mtime=self.t)
        self.t += 2
        with mock.patch.object(sound, "feeder_goes_on", return_value=False):    # as on Windows
            before, sound.cut = sound.proc, True
            self.one_pass()
        self.assertIsNot(sound.proc, before)
        self.assertIsNone(sound.ahead)
        del self.made.capture.first_picture_seconds
        self.t = self.film.goes_on_until + 2
        self.one_pass()
        self.begins_with(int(self.t) - T0)
        self.t += 2
        before, self.film.cut = self.film.proc, True
        self.one_pass()
        self.assertIsNot(self.film.proc, before)
        self.assertIsNone(self.film.ahead)


class OfFilesThatHaveProgramsOfTheirOwn(Asked):
    """As on X11 and on Windows."""

    lasting = ()

    def test_the_film_is_closed_once_it_has_twenty_seconds_and_the_next_one_goes_on(self):
        self.one_pass()
        self.grows(40)
        self.asks()
        self.assertEqual(self.rests(20.5, self.both_begin), [60.0])
        self.assertEqual(self.asked, [[40]])
        self.assertEqual(self.rests(60, self.both_begin), [])
        self.assertEqual(sorted(recorders.segment_files(self.root)), sorted(
            ring.segment_name(track, T0 + at) for track in ("a", "v") for at in (40, 60)))

    def test_a_sound_that_begins_in_the_second_of_the_change_goes_on(self):
        """Its next file would have the name of the one that it has just begun."""
        audio = self.made.writers[1]
        self.one_pass()
        self.grows(40)
        self.asks()
        self.assertEqual(self.rests(19.25), [])
        for began, changes in ((59, 2), (60, 1)):
            with self.subTest(began=began), mock.patch.object(audio, "encoders", [
                    (audio.proc, ring.segment_name("a", T0 + began))]):
                self.t = T0 + 60.5
                self.assertTrue(self.made.close_on_request())
                self.assertEqual([one.cut for one in self.made.writers].count(True), changes)
                self.made.request_done = ""
                self.asks()
                for one in self.made.writers:
                    one.cut = False

    def test_near_the_end_of_its_period_the_film_is_left_to_it(self):
        self.t = T0 + 270.0
        self.one_pass()
        self.grows(270)
        self.one_pass()
        self.asks()
        self.assertEqual(self.rests(60, self.both_begin), [300.0])
        self.assertFalse(self.request.exists())


class ItsSound(Asked):
    """The page plays the film with it, and says of a film alone that it has none."""

    def test_it_is_sent_right_after_the_film(self):
        """Its next file can begin after the pass had read the ring and before the pass is over.
        The status names it only in the next pass, which does not wait for its turn then."""
        self.one_pass()
        self.grows(40)
        self.asks()
        self.rests(20)
        self.assertEqual(self.asked, [])
        turns = self.made.turns

        def and_begin(sig, listing):
            told = turns(sig, listing)
            self.both_begin()
            return told

        with mock.patch.object(self.made, "turns", and_begin):
            self.rests(0.25)
        self.assertEqual(self.made.sound, ring.segment_name("a", T0 + 40))
        self.assertEqual(self.one_wait(), 0.25)
        self.one_pass()
        self.assertEqual((self.asked[-1], self.made.sound),
                         ([40], ring.segment_name("a", T0 + 60)))


class WithoutSound(Asked):
    """Where nothing records the sound, nobody else asks the upload loop for a pass."""

    def test_the_film_is_sent_all_the_same(self):
        self.made.writers[1].tick = lambda have_signal, listing: self.made.writers[1]._state("idle")
        self.one_pass()
        self.both_begin()
        sent = []
        self.made.wake = lambda: sent.append(self.made.writers[0].writing(self.made.listing()))
        self.asks()
        self.rests(60, self.both_begin)
        self.assertEqual(sent, [ring.segment_name("v", T0 + 60)], "once, and the next one is there")


class TheRequest(recorders.Case):
    def test_one_that_cannot_be_written_is_done_without(self):
        with mock.patch.object(files, "write_json", side_effect=OSError("full")):
            S.ask_for_the_film(self.cfg["state_dir"], T0, S.SETUP)
        self.assertFalse(S.film_request(self.cfg["state_dir"]).exists())


if __name__ == "__main__":
    unittest.main()
