"""The first recording of a computer that is being set up: the recorder closes it after twenty
seconds, where `jobos setup` has asked for that, and goes on with the next one.

The recorder is that of `tests/test_recorder_listening.py`, with a stand-in for its programs and a
clock that the tests move.
"""

import json
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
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
        self.request = S.first_request(self.cfg)
        self.request.parent.mkdir()

    def asks(self):
        S.ask_for_a_first_film(self.cfg, self.t)
        self.assertTrue(self.request.is_file())

    def grows(self, at, size=1000):
        """The film and the sound of this second have so many bytes by now."""
        for track in ("v", "a"):
            recorders.put(self.root, track, T0 + at, size=size, mtime=self.t)

    def rests(self, seconds, then=lambda: None, sig="screen 1"):
        """Let the recorder wait and make passes for so many seconds, as its loop does. `then`
        happens after each quarter of a second. Returns the moments at which a pass began new
        files."""
        changed, until = [], self.t + seconds

        def sleep(waited):
            self.t += waited
            then()

        slept = SimpleNamespace(**{**vars(time), "sleep": sleep})
        while self.t < until:
            with mock.patch.object(S, "time", slept):
                self.made.rest(min(S.PASS_SECONDS, until - self.t))
            before = [writer.proc for writer in self.made.writers]
            self.one_pass(sig)
            if [writer.proc for writer in self.made.writers] != before:
                changed.append(self.t - T0)
        return changed

    def both_begin(self):
        """The programs that were started last have begun their files."""
        for writer in self.made.writers:
            if writer.alive():
                recorders.put(self.root, writer.prefix, int(writer.started_at), mtime=self.t)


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

    def test_during_a_pause_it_waits_for_ten_minutes(self):
        for pause, changes in ((570, 1), (601, 0)):
            with self.subTest(pause=pause):
                self.t += 3600
                self.one_pass(sig="")
                self.asks()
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
        for text in ("", "{", "[]", "3", json.dumps({"id": 7, "at": self.t}), '{"id": "x"}',
                     json.dumps({"id": "x", "at": "now"}), json.dumps({"id": "x", "at": None})):
            with self.subTest(text=text):
                self.request.write_text(text, encoding="utf-8")
                self.assertEqual(self.rests(6), [])
        self.request.unlink()
        self.request.mkdir()
        self.assertEqual(self.rests(30), [])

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
        self.made.first_closed = ring.segment_name("v", T0 + 40)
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


class OfFilesThatTheRecorderNames(Asked):
    """As on X11 and on Windows. Such a file is there before its first picture."""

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
                self.assertTrue(self.made.first_film())
                self.assertEqual([one.cut for one in self.made.writers].count(True), changes)
                self.made.first_done = ""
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
        before = self.t
        with mock.patch.object(S, "time", SimpleNamespace(**{
                **vars(time), "sleep": lambda waited: setattr(self, "t", self.t + waited)})):
            self.made.rest(S.PASS_SECONDS)
        self.assertEqual(self.t - before, 0.25)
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
            S.ask_for_a_first_film(self.cfg, T0)
        self.assertFalse(S.first_request(self.cfg).exists())


if __name__ == "__main__":
    unittest.main()
