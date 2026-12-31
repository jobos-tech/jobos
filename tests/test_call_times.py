"""A call has one time, wherever a meeting is named: the one that its computer tells of it. Where
that tells of none, the words of the meeting say when it was (`jobos.server.meetings.told`)."""

import argparse
import json
import time
import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import cli as server_cli
from jobos.server import clock, deletion, downloads_cli, meetings, text_api, transcribe
from jobos.server.archive import Archive
from tests.care_records_case import P, T0
from tests.test_server_meetings import Home, local
from tests.test_short_calls import CallCase

VOICE = {"loud": 40}
"""What the far side of a period has in which the others spoke for a while in a call. By its bytes
alone it would be none with sound."""

SOUND = {"loud": 120, "far": 900_000}
"""And one that has sound whether or not there was a call."""


def at(shown):
    """The seconds after `T0`, which is 10:15:00, of a time such as `10:26:33`."""
    hours, minutes, seconds = map(int, shown.split(":"))
    return 3600 * hours + 60 * minutes + seconds - 36900


def times(one, *keys):
    """These moments of a meeting, as `at` takes them."""
    return tuple(time.strftime("%H:%M:%S", time.gmtime(one[key])) for key in keys)


class TimeCase(CallCase):
    """A computer that has recorded for two hours from 10:15 on, unless a test says otherwise. Times
    are those of its clock."""

    def records(self, sound, periods=24, client=None):
        """The sound of each period: `sound` has those with some by the number of the period."""
        for period in range(periods):
            self.hears(period, client=client, **sound.get(period, {}))

    def call(self, since, ended, client=None):
        self.says(at(since), ended and at(ended), client=client)

    def words(self, *turns, waits=(), client=None):
        """What was heard in every recording: `turns` of two seconds each, as `(time, side)`. The
        recordings of the periods `waits` are still to be heard."""
        for file in self.store.segments("acme", track=ring.AUDIO):
            if file["client"] != (client or self.client).id \
                    or (file["start"] - T0) // P in waits:
                continue
            its = [{"start": T0 + at(time) - file["start"] + 0.4,
                    "end": T0 + at(time) - file["start"] + 2.4, "side": side, "text": "Yes."}
                   for time, side in turns if file["start"] <= T0 + at(time) <= file["ended"]]
            self.assertTrue(self.store.heard.write(file, {
                "turns": its, "seconds": float(P), "engine": "command", "model": None,
                "language": "en"}))

    def told(self, open=True):
        """When each meeting is told to have begun and ended."""
        return [times(one, "began", "ended")
                for one in meetings.listed(self.store, "acme", open=open)]

    def recorded(self):
        """Its `start` and its `end`, which are those of its recordings."""
        return [times(one, "start", "end")
                for one in meetings.listed(self.store, "acme", open=True)]


class TheComputerTells(TimeCase):
    def test_a_meeting_goes_from_the_beginning_of_its_call_to_its_end(self):
        self.records({2: VOICE, 3: VOICE, 9: VOICE})
        self.call("10:29:51", "10:35:51")
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        self.assertEqual(self.told(), [("10:29:51", "10:35:51"), ("11:01:33", "11:03:04")])

    def test_what_the_records_know_it_by_stays_beside_that(self):
        self.records({9: VOICE})
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        [one] = meetings.listed(self.store, "acme", open=True)
        self.assertEqual(self.recorded(), [("10:55:00", "11:10:00")])
        self.assertEqual(one["id"], f"20260314T1055-{self.client.id[2:6]}")

    def test_the_words_do_not_move_it(self):
        """Somebody talks in the room before the call, and to themselves behind it."""
        self.records({9: VOICE})
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        self.words(("10:57:10", "me"), ("11:01:48", "them"), ("11:06:00", "me"))
        self.assertEqual(self.told(), [("11:01:33", "11:03:04")])

    def test_two_calls_in_one_meeting_are_told_from_the_first_to_the_last(self):
        self.records({3: VOICE, 4: VOICE})
        self.call("10:30:10", "10:33:00")
        self.call("10:36:20", "10:38:30")
        self.watch.once()
        self.assertEqual(self.recorded(), [("10:25:00", "10:45:00")])
        self.assertEqual(self.told(), [("10:30:10", "10:38:30")])

    def test_a_call_that_began_or_ended_in_a_period_without_a_word_counts_whole(self):
        """It lies across the end of a period, and nobody has spoken in the first seconds of it."""
        self.records({4: VOICE})
        self.call("10:34:50", "10:40:12")
        self.watch.once()
        self.assertEqual(self.recorded(), [("10:30:00", "10:45:00")])
        self.assertEqual(self.told(), [("10:34:50", "10:40:12")])

    def test_a_ring_that_nobody_answered_is_not_where_it_began(self):
        self.records({4: VOICE})
        self.call("10:35:10", "10:35:40")
        self.call("10:36:30", "10:39:00")
        self.call("10:39:20", "10:39:50")
        self.watch.once()
        self.assertEqual(self.told(), [("10:36:30", "10:39:00")])

    def test_a_call_of_a_minute_is_one(self):
        self.records({4: VOICE})
        self.call("10:35:10", "10:36:10")
        self.watch.once()
        self.assertEqual(self.told(), [("10:35:10", "10:36:10")])

    def test_a_call_in_which_nobody_was_heard_beside_the_meeting_is_none_of_it(self):
        self.records({4: VOICE})
        self.call("10:31:00", "10:33:00")
        self.call("10:36:30", "10:39:00")
        self.call("10:41:00", "10:43:00")
        self.watch.once()
        self.assertEqual(self.told(), [("10:36:30", "10:39:00")])

    def test_a_video_behind_the_last_call_is_none_of_it(self):
        """Five calls and a video, as a computer told of them on one evening: the server found one
        meeting in all that."""
        self.records({1: VOICE, 2: VOICE, 3: VOICE, 4: VOICE, 5: SOUND, 6: SOUND})
        for since, ended in (("10:21:37", "10:23:16"), ("10:23:56", "10:26:50"),
                             ("10:27:30", "10:29:14"), ("10:32:11", "10:34:55"),
                             ("10:35:27", "10:43:06")):
            self.call(since, ended)
        self.watch.once()
        self.words(("10:21:45", "them"), ("10:43:00", "me"), ("10:46:40", "me"))
        self.assertEqual(self.recorded(), [("10:15:00", "10:55:00")])
        self.assertEqual(self.told(), [("10:21:37", "10:43:06")])

    def test_the_calls_of_another_computer_say_nothing_of_it(self):
        other = self.paired("tower")
        self.records({9: SOUND})
        self.records({9: VOICE}, client=other)
        self.call("11:01:33", "11:03:04", client=other)
        self.watch.once()
        self.assertEqual(sorted(self.told()), [("10:55:00", "11:10:00"), ("11:01:33", "11:03:04")])

    def test_what_a_deletion_leaves_of_a_call_says_it(self):
        self.records({3: VOICE, 4: VOICE, 5: VOICE})
        self.call("10:31:10", "10:44:20")
        self.watch.once()
        with self.store.transaction() as db:
            self.store.calls.take_out(db, self.client.id, T0 + at("10:40:00"), T0 + at("10:45:00"))
        self.assertEqual(self.told(), [("10:31:10", "10:40:00")])


class ACallIsOnlyAPartOfIt(TimeCase):
    """Whoever listens to a talk in a browser holds no microphone, so that is no call."""

    def setUp(self):
        super().setUp()
        self.records({period: SOUND for period in range(4, 14)})
        self.watch.once()

    def test_a_short_one_in_a_long_talk_does_not_say_when_the_talk_was(self):
        self.call("10:50:00", "10:53:00")
        self.assertEqual(self.told(), [("10:30:00", "11:30:00")])
        self.words(("10:37:20", "them"), ("10:50:10", "them"), ("11:23:40", "them"))
        self.assertEqual(self.told(), [("10:37:20", "11:23:43")])

    def test_one_that_reaches_over_half_of_its_periods_does(self):
        self.words(("10:37:20", "them"), ("11:23:40", "them"))
        for since, ended, told in (("10:50:00", "11:14:30", ("10:50:00", "11:14:30")),
                                   ("10:54:30", "11:10:30", ("10:54:30", "11:10:30")),
                                   ("10:50:00", "11:10:00", ("10:37:20", "11:23:43"))):
            with self.store.transaction() as db:
                db.execute("DELETE FROM calls")
            self.call(since, ended)
            self.assertEqual(self.told(), [told], since)


    def test_what_it_has_beside_the_talk_is_none_of_that(self):
        self.words(("10:37:20", "them"), ("11:23:40", "them"))
        for since, ended in (("10:16:00", "10:37:00"), ("11:21:00", "11:44:00")):
            with self.store.transaction() as db:
                db.execute("DELETE FROM calls")
            self.call(since, ended)
            self.assertEqual(self.told(), [("10:37:20", "11:23:43")], since)


class TheCallWasLongerThanTheMeeting(TimeCase):
    def test_a_call_that_began_before_the_recording_did_begins_with_its_first_word(self):
        self.records({}, 3)
        self.hears(6, begins=40, **VOICE)
        self.hears(7, **VOICE)
        for period in range(8, 12):
            self.hears(period)
        self.call("10:43:00", "10:52:10")
        self.watch.once()
        self.assertEqual(self.told(), [("10:45:40", "10:52:10")], "nobody has heard it yet")
        self.words(("10:45:52", "them"), ("10:52:00", "me"))
        self.assertEqual(self.told(), [("10:45:52", "10:52:10")])

    def test_a_microphone_that_is_held_all_day_leaves_it_to_the_words(self):
        self.records({9: VOICE, 10: VOICE})
        self.call("10:15:10", "12:14:00")
        self.watch.once()
        self.assertEqual(self.told(), [("10:55:00", "11:15:00")])
        self.words(("11:02:20", "them"), ("11:08:41", "me"))
        self.assertEqual(self.told(), [("11:02:20", "11:08:44")])

    def test_where_the_words_are_none_of_the_call_the_recordings_say_it(self):
        """The call went on behind the meeting, and nothing was made out in it. Somebody spoke in
        the room before."""
        self.records({9: VOICE})
        self.call("11:01:33", "11:40:00")
        self.watch.once()
        self.words(("10:57:10", "me"))
        self.assertEqual(self.told(), self.recorded())


class TheWordsTell(TimeCase):
    """A computer that tells of no call, as one with an older recorder."""

    def setUp(self):
        super().setUp()
        self.records({9: SOUND, 10: SOUND})
        self.watch.once()

    def test_it_goes_from_the_first_word_to_the_last_in_whole_seconds(self):
        self.words(("11:01:48", "them"), ("11:04:00", "me"), ("11:07:12", "me"))
        self.assertEqual(self.told(), [("11:01:48", "11:07:15")])
        [one] = meetings.listed(self.store, "acme")
        self.assertEqual([type(one[key]) for key in ("began", "ended")], [int, int])

    def test_the_last_word_is_the_one_that_ends_last(self):
        """Both sides speak at once, and the one that began first goes on."""
        [file] = [file for file in self.store.segments("acme", track=ring.AUDIO)
                  if (file["start"] - T0) // P == 10]
        self.words(("11:01:48", "them"))
        self.assertTrue(self.store.heard.write(file, {
            "turns": [{"start": 60.0, "end": 119.5, "side": "them", "text": "All of it."},
                      {"start": 70.0, "end": 71.0, "side": "me", "text": "Yes."}],
            "seconds": float(P), "engine": "command", "model": None, "language": "en"}))
        self.assertEqual(self.told(), [("11:01:48", "11:07:00")])

    def test_until_they_are_there_the_recordings_say_it(self):
        self.assertEqual(self.told(), [("10:55:00", "11:15:00")])
        self.words()
        self.assertEqual(self.told(), [("10:55:00", "11:15:00")], "nobody said a word")

    def test_a_recording_that_waits_can_have_an_earlier_word_or_a_later_one(self):
        said = ("11:01:48", "them"), ("11:07:12", "me")
        for waits, told in (((8, 9), ("10:55:00", "11:07:15")), ((8,), ("10:55:00", "11:07:15")),
                            ((11,), ("11:01:48", "11:15:00")), ((10,), ("11:01:48", "11:15:00")),
                            ((), ("11:01:48", "11:07:15"))):
            with self.subTest(waits=waits):
                [one] = self.store.meetings("acme")
                self.store.heard.anew("acme", one["id"])
                self.now += 1
                self.anew_at = self.store.meeting("acme", one["id"])["anew_at"]
                self.words(*said, waits=waits)
                self.assertEqual(self.told(), [told])

    def words(self, *turns, waits=(), client=None):
        """A file that is to be heard anew is kept with the moment at which that was asked for."""
        whole = self.store.segments

        def segments(*asked, **more):
            return [{**one, "anew_at": getattr(self, "anew_at", None)}
                    for one in whole(*asked, **more)]

        with mock.patch.object(self.store, "segments", segments):
            super().words(*turns, waits=waits, client=client)

    def test_a_recording_that_failed_for_good_is_waited_for_no_longer(self):
        self.words(("11:01:48", "them"), ("11:07:12", "me"), waits=(8, 11))
        for file in self.store.segments("acme", track=ring.AUDIO):
            if (file["start"] - T0) // P in (8, 11):
                for _ in range(2):
                    self.store.heard.failed(file, "The sound could not be read.")
        self.assertEqual(self.told(), [("11:01:48", "11:07:15")])

    def test_no_word_behind_the_end_of_its_recordings_makes_it_longer(self):
        """The sound of a recording can be some seconds longer than its time was."""
        [file] = [file for file in self.store.segments("acme", track=ring.AUDIO)
                  if (file["start"] - T0) // P == 11]
        self.words()
        self.store.heard.write(file, {
            "turns": [{"start": 120.0, "end": 303.5, "side": "them", "text": "Goodbye."}],
            "seconds": 304.0, "engine": "command", "model": None, "language": "en"})
        self.assertEqual(self.told(), [("11:12:00", "11:15:00")])

    def test_those_of_a_transcript_that_was_made_as_a_whole_are_in_its_file(self):
        [one] = self.store.meetings("acme")
        document, _ = transcribe.kept(self.data, "acme", one["id"])
        for sound, told in (("0" * 64, ("10:55:00", "11:15:00")),
                            (one["sound"], ("11:01:48", "11:07:15"))):
            files.write_json(document, {"input": sound, "turns": [
                {"start": T0 + at("11:01:48") + 0.4, "end": T0 + at("11:07:12") + 2.4},
                {"start": T0 + at("11:03:00"), "end": T0 + at("11:03:01")}]})
            self.store.mark_meeting("acme", one["id"], "ready")
            self.assertEqual(self.told(), [told])
        files.write_json(document, {"input": one["sound"], "turns": []})
        self.assertEqual(self.told(), [("10:55:00", "11:15:00")])


class WhileItGoesOn(TimeCase):
    def goes(self, period, sound, ended=None):
        """A period is over and its recording is there. The computer tells of its call."""
        self.now = T0 + (period + 1) * P + 5
        self.hears(period, **sound)
        self.call("10:26:33", ended)
        self.watch.once()

    def test_it_goes_from_the_beginning_of_the_call_to_where_its_sound_is(self):
        for period, sound in enumerate(({}, {}, VOICE, VOICE, {})):
            self.goes(period, sound)
        self.assertEqual(self.recorded(), [("10:20:00", "10:40:00")])
        self.assertEqual(self.told(), [("10:26:33", "10:40:00")])

    def test_once_the_call_has_ended_it_is_told_to_that_end(self):
        """The mark that it may still be going on stays for some minutes more."""
        for period, sound in enumerate(({}, {}, VOICE)):
            self.goes(period, sound, "10:28:04")
        [one] = meetings.listed(self.store, "acme", open=True)
        self.assertIs(one["so_far"], True)
        self.assertEqual(self.told(), [("10:26:33", "10:28:04")])
        for period in (3, 4):
            self.goes(period, {}, "10:28:04")
        self.assertEqual(self.told(open=False), [("10:26:33", "10:28:04")])

    def test_without_a_call_it_begins_with_its_first_word_and_has_no_last_one_yet(self):
        for period, sound in enumerate(({}, {}, SOUND)):
            self.now = T0 + (period + 1) * P + 5
            self.hears(period, **sound)
            self.watch.once()
        self.words(("10:26:48", "them"), ("10:28:00", "me"))
        self.assertEqual(self.told(), [("10:26:48", "10:30:00")])

    def test_a_call_whose_first_recording_is_not_here_yet_says_nothing(self):
        """A video was played, and the recording of that is all there is when the call begins."""
        self.now = T0 + 60
        self.hears(0, ends=60, **SOUND)
        self.watch.once()
        self.now = T0 + 200
        self.call("10:16:33", None)
        self.assertEqual(self.recorded(), [("10:15:00", "10:16:00")])
        self.assertEqual(self.told(), self.recorded())


class TheList(TimeCase):
    def test_a_meeting_is_long_by_the_time_that_is_told(self):
        self.records({period: SOUND for period in range(2, 21)}, 30)
        self.watch.once()
        for ended, long in (("11:57:10", False), ("11:57:11", True)):
            self.call("10:27:10", ended)
            [one] = meetings.listed(self.store, "acme")
            self.assertEqual((one["end"] - one["start"], one["long"]), (21 * P, long))

    def test_each_says_by_which_minute_its_end_is_told_and_how_many_minutes_it_has(self):
        """The page and the tools of an agent take both as they are."""
        self.records({2: VOICE, 9: VOICE})
        self.call("10:26:20", "10:29:51")
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        self.assertEqual([(*times(one, "began", "until"), one["minutes"])
                          for one in meetings.listed(self.store, "acme")],
                         [("10:26:20", "10:30:00", 4), ("11:01:33", "11:03:00", 2)])

    def test_a_day_has_the_meetings_that_began_on_it_by_either_time(self):
        """A program that asks by a time inside of the recordings finds the meeting as before, and
        a call right after midnight is one of the new day."""
        self.records({9: SOUND})
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        start, began = T0 + at("10:55:00"), T0 + at("11:01:33")
        for asked, there in (((start, start + 1), 1), ((start + 1, began), 0),
                             ((began, began + 1), 1), ((began + 1, None), 0), ((None, start), 0),
                             ((None, start + 1), 1), ((began, None), 1), ((None, None), 1)):
            found = meetings.listed(self.store, "acme", *asked)
            self.assertEqual(len(found), there, asked)

    def test_they_come_in_the_order_in_which_they_began(self):
        """The recordings of the one that began later begin earlier."""
        other = self.paired("tower")
        self.records({9: SOUND, 10: VOICE})
        self.records({10: VOICE}, client=other)
        self.call("11:07:20", "11:09:50")
        self.call("11:05:10", "11:06:40", client=other)
        self.watch.once()
        text = text_api.told(self.store, "acme", {}, T0, T0 + 2 * 3600, T0 + 2 * 3600)
        for found in (meetings.listed(self.store, "acme"), text["meetings"]):
            self.assertEqual([times(one, "start", "began") for one in found],
                             [("11:00:00", "11:05:10"), ("10:55:00", "11:07:20")])

    def test_one_whose_first_word_came_long_after_its_sound_is_found_by_it(self):
        self.records({period: SOUND for period in range(2, 14)})
        self.watch.once()
        self.words(("11:12:20", "them"), ("11:20:00", "them"))
        began = T0 + at("11:12:20")
        self.assertEqual(len(meetings.listed(self.store, "acme", began, began + 1)), 1)

    def test_those_that_were_over_before_are_not_worked_out(self):
        self.records({2: SOUND, 9: SOUND})
        self.watch.once()
        with mock.patch.object(meetings, "told", side_effect=meetings.told) as told:
            meetings.listed(self.store, "acme", T0 + at("10:35:00"))
            self.assertEqual(told.call_count, 1)

    def test_when_the_meeting_began_that_the_records_know_by_its_start(self):
        self.records({9: SOUND})
        self.call("11:01:33", "11:03:04")
        self.watch.once()
        self.assertEqual(meetings.began(self.store, self.client.id, T0 + at("10:55:00")),
                         T0 + at("11:01:33"))


class WhatAnAgentRead(TimeCase):
    """The log of it names a meeting by when it began, as every list does."""

    def setUp(self):
        super().setUp()
        self.other = self.paired("tower")
        self.records({9: VOICE})
        self.records({9: VOICE}, client=self.other)
        self.call("11:01:33", "11:03:04")
        self.call("11:02:10", "11:05:20", client=self.other)
        self.watch.once()

    def read(self, *clients):
        """The transcripts of the meetings of these computers are given to an agent."""
        for client in clients:
            [one] = [one for one in self.store.meetings("acme") if one["client"] == client.id]
            self.store.reads.leave("acme", "Hermes", "said", one["start"], one["end"], client.id)
        self.store.reads.write()

    def lines(self, of=None):
        """The lines of the log, the newest first."""
        return [(line["said"], *times(line, "first"), line["client"])
                for day in self.store.reads.asked("acme", [0, 2 ** 33], of)["days"]
                for line in day["lines"]]

    def test_a_line_has_the_beginning_of_the_call(self):
        self.read(self.client, self.client)
        self.assertEqual(self.lines(), [("what was said in the meeting of {}, 2 times",
                                         "11:01:33", self.client.id)])

    def test_two_of_the_same_recordings_are_two_meetings(self):
        self.read(self.client, self.other)
        self.assertEqual(self.lines(), [
            ("what was said in the meeting of {}", "11:02:10", self.other.id),
            ("what was said in the meeting of {}", "11:01:33", self.client.id)])

    def test_what_was_given_of_a_time_is_all_of_its_recordings(self):
        """The transcript has what was said in the room before the call as well."""
        self.read(self.client)
        for since, ended, there in (("10:54:00", "10:55:00", 0), ("10:56:00", "10:57:00", 1),
                                    ("11:09:00", "11:12:00", 1), ("11:10:00", "11:12:00", 0)):
            self.assertEqual(len(self.lines((T0 + at(since), T0 + at(ended)))), there, since)

    def test_one_that_is_not_there_any_more_keeps_the_time_of_its_recordings(self):
        self.read(self.client)
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings")
        self.assertEqual(self.lines(), [("what was said in the meeting of {}", "10:55:00",
                                         self.client.id)])


class TheMinutes(unittest.TestCase):
    """How a time in seconds is told in minutes, everywhere in the same way."""

    def test_the_end_is_told_by_the_nearest_minute(self):
        for began, ended, until, minutes in (("10:26:33", "10:28:04", "10:28:00", 2),
                                             ("10:29:51", "10:35:51", "10:36:00", 6),
                                             ("10:20:00", "10:27:30", "10:28:00", 8),
                                             ("10:20:00", "10:27:29", "10:27:00", 7)):
            with self.subTest(ended=ended):
                self.assertEqual(meetings.until(T0 + at(began), T0 + at(ended)), T0 + at(until))
                self.assertEqual(meetings.minutes(T0 + at(began), T0 + at(ended)), minutes)

    def test_so_is_that_of_a_stretch_without_words(self):
        """It ends with its recording, which can be the last second of a period."""
        hole = {"start": T0, "end": T0 + P - 1, "reason": "The recognizer ended."}
        self.assertEqual(transcribe.lines({"turns": [], "missing": [hole]},
                                          clock.Clock("acme", "UTC", True, lambda moment: 0)),
                         ["10:15 to 10:20: this stretch could not be made into words: "
                          "The recognizer ended."])

    def test_one_of_some_seconds_has_a_minute(self):
        self.assertEqual(meetings.until(T0 + at("10:26:05"), T0 + at("10:26:12")),
                         T0 + at("10:27:00"))
        self.assertEqual(meetings.minutes(T0 + at("10:26:05"), T0 + at("10:26:12")), 1)


class Commands(Home):
    """What the commands print of the call from 10:26:33 to 10:28:04."""

    def setUp(self):
        super().setUp()
        self.began, self.ended = T0 + at("10:26:33"), T0 + at("10:28:04")
        for period in range(8):
            begins = T0 + period * P
            for track in (ring.VIDEO, ring.AUDIO):
                self.store.record_segment(self.laptop.id, "acme", ring.segment_name(track, begins),
                                          track, begins, 1000, "0" * 64, ended=begins + P - 1)
            self.store.note_sound(self.laptop.id, "acme", ring.segment_name("a", begins), begins,
                                  "0" * 64, {"far": 900_000 if period == 2 else 45_000,
                                             "near": 45_000, "seconds": float(P)})
        self.store.calls.note(self.laptop.id, {"since": self.began, "ended": self.ended})
        meetings.Pass(self.store, Archive(self.dirs.data), clock=lambda: T0 + 86400).once()
        [self.one] = self.store.meetings("acme")
        self.by = clock.of(self.store, "acme")

    def heard(self):
        for file in self.store.segments("acme", track=ring.AUDIO):
            its = [{"start": 100.0, "end": 104.0, "side": "them", "text": "Good morning."}] \
                if file["start"] == T0 + 2 * P else []
            self.assertTrue(self.store.heard.write(file, {
                "turns": its, "seconds": float(P), "engine": "command", "model": None,
                "language": "en"}))

    def test_the_list_has_the_time_of_the_call(self):
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(f"{self.one['id']}  {local(self.began)} to "
                                       f"{local(self.ended, '%H:%M')}     2 min  laptop"), out)

    def test_its_json_has_both(self):
        _, out, _ = self.run_command("server", "meetings", "acme", "--json")
        [one] = json.loads(out)
        self.assertEqual([one[key] for key in ("start", "end", "began", "ended", "until")],
                         [T0 + at("10:20:00"), T0 + at("10:35:00"), self.began, self.ended,
                          T0 + at("10:28:00")])
        self.assertEqual(one["minutes"], 2)

    def test_so_have_the_transcript_and_its_two_files(self):
        self.heard()
        given = {"start": T0 + at("10:20:00"), "end": T0 + at("10:35:00"), "began": self.began,
                 "ended": self.ended}
        for more in ((), ("--open",)):
            _, out, _ = self.run_command("server", "transcript", "acme", self.one["id"], "--json",
                                         *more)
            told = json.loads(out)["meeting"]
            self.assertEqual({key: told[key] for key in given}, given, more)
        transcribe.Maker(self.store, Archive(self.dirs.data), self.dirs.state,
                         self.settings)._write_whole()
        written, words = transcribe.kept(self.dirs.data, "acme", self.one["id"])
        told = json.loads(written.read_text("utf-8"))["meeting"]
        self.assertEqual({key: told[key] for key in given}, given)
        head = words.read_text("utf-8").splitlines()[0]
        self.assertTrue(head.endswith(
            f", {self.by.span(self.began, T0 + at('10:28:00'), '%H:%M')}"), head)

    def test_the_plan_of_a_deletion_has_both_and_is_printed_with_that_of_the_call(self):
        archive = Archive(self.dirs.data)
        held = deletion.Deletions(self.store, archive, meetings.Pass(self.store, archive),
                                  self.dirs.state)
        answer = held.by_owner("acme", {"from": self.began, "to": self.began + 60, "dry": True})
        [one] = answer["plan"]["meetings"]
        self.assertEqual([one[key] for key in ("start", "end", "began", "ended")],
                         [T0 + at("10:20:00"), T0 + at("10:35:00"), self.began, self.ended])
        lines = server_cli._with_them(
            answer, argparse.Namespace(job="acme", keep_notes=False, day_notes=False), self.by)
        [row] = [line for line in lines if self.one["id"] in line]
        self.assertRegex(row, f"{local(self.began, '%H:%M')} \\S* ?to "
                              f"{local(self.ended, '%H:%M')}")

    def test_a_server_from_before_that_says_when_its_recordings_were(self):
        """The command asks the server that runs, and that can be one from before an update."""
        plan = {"meetings": [{"id": "m", "client": "c", "start": T0, "end": T0 + 899,
                              "becomes": "removed"}],
                "clients": [{"id": "c", "name": "laptop"}], "notes": [], "day_notes": [],
                "statements": [], "replies": {"each": [], "of": [], "tasks": 0, "unnamed": 0,
                                              "unnamed_tasks": 0},
                "work": {"pieces": [], "minutes": 0, "sentences": []}, "copies": []}
        answer = {"plan": plan, "removed": None, "recordings": 0, "bytes": 0, "notes": 0,
                  "statements": 0, "replies": 0, "meetings": 1, "downloads": 0, "unfinished": 0}
        lines = server_cli._with_them(
            answer, argparse.Namespace(job="acme", keep_notes=False, day_notes=False), self.by)
        [row] = [line for line in lines if line.startswith("  m ")]
        self.assertRegex(row, f"{local(T0, '%H:%M')} \\S* ?to {local(T0 + 900, '%H:%M')}")

    def test_a_file_of_the_meeting_has_the_call_from_its_first_second_to_its_last(self):
        asked = []

        def plan(kept, job, first, last, clients):
            asked.append((first, last))
            raise ValueError("no more is wanted")

        args = argparse.Namespace(job="acme", end=None, begin=None, client=None, yes=True,
                                  meeting=self.one["id"])
        with mock.patch("jobos.server.downloads.Downloads.plan", plan), \
                self.assertRaises(ValueError):
            downloads_cli._add(args)
        self.assertEqual(asked, [(self.began, self.ended)])


__all__ = ["SOUND", "TimeCase", "VOICE", "at"]


if __name__ == "__main__":
    unittest.main()
