"""From when to when a meeting was recorded: no longer than its computer was. The records know it by
a time that is a period wider at each end, and its identifier stays. Within that time a call or the
words say when it was (`tests.test_call_times`)."""

import argparse
import json
import unittest
from unittest import mock

from jobos import ring
from jobos.server import cli as server_cli
from jobos.server import (clock, deletion, downloads_cli, meetings, reads_api, rests, telling,
                          text_api, text_search, transcribe, work_cut)
from jobos.server.archive import Archive
from tests import promises_case
from tests.test_server_meetings import LOUD, QUIET, Home, PassCase, local
from tests.test_work_cut import NUMBERS

P = ring.PERIOD
T0 = 1773483300         # 2026-03-14 10:15:00 UTC, the start of a period


def minutes(moment):
    return round((moment - T0) / 60, 2)


class Recorded:
    """A computer that records, told by the minutes after T0."""

    def records(self, client, first, last, call=(0, 0), tracks=ring.VIDEO + ring.AUDIO):
        """The computer records from one minute to another: a file of each track for every period,
        each opened two seconds after the one before it ought to end. The others in a call can be
        heard for the minutes of `call`."""
        begins, ends = T0 + round(60 * first), T0 + round(60 * last)
        while begins < ends:
            following = (begins // P + 1) * P + 2
            until = min(following, ends)
            loud = max(0, min(until, T0 + 60 * call[1]) - max(begins, T0 + 60 * call[0]))
            for track in tracks:
                name = ring.segment_name(track, begins)
                self.store.record_segment(client.id, client.job, name, track, begins, 1000,
                                          "0" * 64, ended=until)
                if track == ring.AUDIO:
                    self.store.note_sound(client.id, client.job, name, begins, "0" * 64, {
                        "far": round((QUIET * (until - begins) + LOUD * loud) / P),
                        "near": QUIET, "seconds": float(until - begins)})
            begins = following

    def finds(self):
        meetings.Pass(self.store, Archive(self.store.path.parent),
                      clock=lambda: T0 + 86400).once()

    def says(self, client, minute, text="Good morning.", side="me"):
        """Somebody says something in the recording that begins last before a minute."""
        file = max((one for one in self.store.segments(client.job, track=ring.AUDIO)
                    if one["client"] == client.id and one["start"] <= T0 + 60 * minute),
                   key=lambda one: one["start"])
        at = T0 + 60 * minute - file["start"]
        self.assertTrue(self.store.heard.write(file, {
            "turns": [{"start": at, "end": at + 2.0, "side": side, "text": text}],
            "seconds": float(file["ended"] - file["start"]), "engine": "command",
            "model": None, "language": "en"}))


class Told(Recorded, PassCase):
    """The times of the list, in minutes after T0."""

    def told(self, *asked, open=True):
        return [(minutes(one["start"]), minutes(one["end"]))
                for one in meetings.listed(self.store, "acme", *asked, open=open)]

    def known(self):
        return [(minutes(one["start"]), minutes(one["end"]))
                for one in self.store.meetings("acme", open=True)]

    def test_a_computer_that_records_all_the_time_has_the_period_before_and_after(self):
        self.records(self.one, -60, 90, call=(16, 39))
        self.finds()
        self.assertEqual(self.told(), [(10, 45)])

    def test_a_call_in_the_first_period_begins_with_the_recording(self):
        self.records(self.one, 30.5, 90, call=(31, 52))
        self.finds()
        self.assertEqual(self.known(), [(25, 60)])
        self.assertEqual(self.told(), [(30.5, 60)])
        [one] = meetings.listed(self.store, "acme")
        self.assertEqual(one["id"], f"20260314T1040-{self.one.id[2:6]}")

    def test_the_period_before_the_call_can_have_a_recording_for_a_part(self):
        self.records(self.one, 27.25, 90, call=(31, 52))
        self.finds()
        self.assertEqual(self.told(), [(27.25, 60)])

    def test_a_gap_before_the_call_ends_the_time_that_is_put_on(self):
        for first, begins in ((28, 28), (31.5, 31.5)):
            with self.subTest(begins=begins):
                self.setUp()
                self.records(self.one, -60, 26)
                self.records(self.one, first, 90, call=(32, 52))
                self.finds()
                self.assertEqual(self.known(), [(25, 60)])
                self.assertEqual(self.told(), [(begins, 60)])

    def test_a_recorder_that_opens_its_next_file_some_seconds_later_leaves_no_gap(self):
        self.records(self.one, -60, 26)
        self.records(self.one, 26 + ring.LATE_SECONDS / 60, 90, call=(32, 52))
        self.finds()
        self.assertEqual(self.told(), [(25, 60)])

    def test_the_end_is_that_of_the_recording(self):
        for last, ends in ((52.5, 52.5), (57, 57), (59.75, 59.75), (60, 60), (75, 60)):
            with self.subTest(last=last):
                self.setUp()
                self.records(self.one, -60, last, call=(31, 52))
                self.finds()
                self.assertEqual(self.known(), [(25, 60)])
                self.assertEqual(self.told(), [(25, ends)])

    def test_a_recording_that_ends_with_its_period_but_for_some_seconds_goes_on_to_its_end(self):
        """A computer gives the second in which a recording ended, and the next one opens later."""
        late = ring.LATE_SECONDS / 60
        for last, ends in ((60 - late, 60), (60 - late - 1 / 60, round(60 - late - 1 / 60, 2))):
            self.setUp()
            self.records(self.one, -60, last, call=(31, 52))
            self.finds()
            self.assertEqual(self.told(), [(25, ends)])

    def test_a_gap_after_the_call_ends_the_time_that_is_put_on(self):
        self.records(self.one, -60, 56, call=(31, 52))
        self.records(self.one, 57, 90)
        self.finds()
        self.assertEqual(self.told(), [(25, 56)])

    def test_a_gap_in_the_middle_of_a_call_ends_nothing(self):
        self.records(self.one, -60, 36, call=(16, 60))
        self.records(self.one, 43, 90, call=(16, 60))
        self.finds()
        self.assertEqual(self.told(), [(10, 65)])

    def test_two_computers_have_each_the_time_of_their_own_recordings(self):
        other = self.pair("tower")
        self.records(self.one, -60, 90, call=(31, 52))
        self.records(other, 30.5, 54, call=(31, 52))
        self.finds()
        self.assertEqual(sorted(self.told()), [(25, 60), (30.5, 54)])
        self.assertEqual(self.known(), [(25, 60)] * 2)

    def test_the_picture_counts_as_a_recording_where_there_is_no_sound(self):
        self.records(self.one, 20, 90, tracks=ring.VIDEO)
        self.records(self.one, 30.5, 56, call=(31, 52), tracks=ring.AUDIO)
        self.finds()
        self.assertEqual(self.told(), [(25, 60)])

    def test_the_words_of_a_meeting_lie_within_its_time(self):
        """A recording beyond the gap belongs to the meeting as before, with what was said in it."""
        self.records(self.one, -60, 27)
        self.records(self.one, 30.5, 56, call=(31, 52))
        self.records(self.one, 57, 90)
        self.finds()
        self.assertEqual(self.told(), [(30.5, 56)])
        self.says(self.one, 26)
        self.assertEqual(self.told(), [(25, 56)])
        self.says(self.one, 58)
        self.assertEqual(self.told(), [(25, 60)])

    def test_the_words_of_a_transcript_made_as_a_whole_can_be_in_every_recording(self):
        self.records(self.one, -60, 27)
        self.records(self.one, 30.5, 54, call=(31, 52))
        self.finds()
        [one] = self.store.meetings("acme")
        self.assertEqual(self.told(), [(30.5, 54)])
        self.store.mark_meeting("acme", one["id"], "ready")
        self.assertEqual(self.told(), [(25, 54)])

    def test_one_that_goes_on_begins_with_the_recording_and_ends_with_its_sound(self):
        self.records(self.one, 30.5, 45, call=(31, 45))
        watch = meetings.Pass(self.store, self.archive, clock=lambda: T0 + 45 * 60 + 5)
        watch.once()
        [one] = meetings.listed(self.store, "acme", open=True)
        self.assertIs(one["so_far"], True)
        self.assertEqual(self.told(), [(30.5, 45)])

    def test_a_meeting_without_a_recording_in_the_records_keeps_its_times(self):
        self.store.set_meetings("acme", self.one.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 16}])
        self.assertEqual(self.told(), [(0, 15)])
        self.records(self.one, 2, 9, tracks=ring.VIDEO)
        self.assertEqual(self.told(), [(0, 15)], "its sound is not there any more")

    def test_a_list_from_one_moment_to_another_goes_by_the_time_that_is_told(self):
        """A call right after midnight on a computer that was switched on then is one of the new
        day, although the records know it by a minute of the day before."""
        self.records(self.one, 31.5, 90, call=(32, 52))
        self.finds()
        begins = T0 + round(31.5 * 60)
        for asked, there in (((begins, None), 1), ((begins + 1, None), 0), ((None, begins), 0),
                             ((None, begins + 1), 1), ((T0, T0 + 30 * 60), 0),
                             ((T0 + 30 * 60, T0 + 24 * 3600), 1)):
            self.assertEqual(len(self.told(*asked)), there, asked)

    def test_a_long_meeting_is_long_by_the_time_that_is_told(self):
        self.records(self.one, 30.5, 115, call=(31, 112))
        self.finds()
        [one] = meetings.listed(self.store, "acme")
        self.assertEqual((self.known(), self.told()), ([(25, 120)], [(30.5, 115)]))
        self.assertIs(one["long"], False)


class Commands(Recorded, Home):
    def setUp(self):
        super().setUp()
        self.records(self.laptop, 31 + 10 / 60, 58 + 59 / 60, call=(32, 52))
        self.finds()
        [self.one] = self.store.meetings("acme")

    def test_the_list_says_when_the_recording_began_and_ended(self):
        code, out, err = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(f"{self.one['id']}  {local(T0 + 31 * 60)} to "
                                       f"{local(T0 + 59 * 60, '%H:%M')}    28 min  laptop"), out)

    def test_the_json_of_the_list_has_the_same_time(self):
        _, out, _ = self.run_command("server", "meetings", "acme", "--json")
        [one] = json.loads(out)
        self.assertEqual((one["start"], one["end"]), (T0 + 31 * 60 + 10, T0 + 58 * 60 + 59))

    def test_the_transcript_says_the_time_in_its_json_and_at_the_head_of_its_file(self):
        for minute in range(31, 59):
            self.says(self.laptop, minute + 0.5)
        given = {"start": T0 + 31 * 60 + 10, "end": T0 + 58 * 60 + 59}
        for more in ((), ("--open",)):
            _, out, _ = self.run_command("server", "transcript", "acme", self.one["id"], "--json",
                                         *more)
            told = json.loads(out)["meeting"]
            self.assertEqual({key: told[key] for key in given}, given, more)
        maker = transcribe.Maker(self.store, Archive(self.dirs.data), self.dirs.state,
                                 self.settings)
        maker._write_whole()
        written, words = transcribe.kept(self.dirs.data, "acme", self.one["id"])
        told = json.loads(written.read_text("utf-8"))["meeting"]
        self.assertEqual({key: told[key] for key in given}, given)
        by = clock.of(self.store, "acme")
        first = T0 + 34 * 60 + 30       # in each recording it is the last of these words that stays
        self.assertIn(f", {by.span(first, T0 + 59 * 60, '%H:%M')}\n", words.read_text("utf-8"))

    def test_the_plan_of_a_deletion_is_printed_with_the_time_of_the_list(self):
        archive = Archive(self.dirs.data)
        held = deletion.Deletions(self.store, archive, meetings.Pass(self.store, archive),
                                  self.dirs.state)
        answer = held.by_owner("acme", {"from": T0 + 32 * 60, "to": T0 + 33 * 60, "dry": True})
        args = argparse.Namespace(job="acme", keep_notes=False, day_notes=False)
        lines = server_cli._with_them(answer, args, clock.of(self.store, "acme"))
        [row] = [line for line in lines if self.one["id"] in line]
        self.assertRegex(row, f"{local(T0 + 31 * 60, '%H:%M')} \\S* ?to "
                              f"{local(T0 + 59 * 60, '%H:%M')}")

    def test_a_file_of_the_meeting_is_built_from_the_time_that_is_told(self):
        asked = []

        def plan(kept, job, first, last, clients):
            asked.append((first, last))
            raise ValueError("no more is wanted")

        args = argparse.Namespace(job="acme", end=None, begin=None, client=None, yes=True,
                                  meeting=self.one["id"])
        with mock.patch("jobos.server.downloads.Downloads.plan", plan), \
                self.assertRaises(ValueError):
            downloads_cli._add(args)
        self.assertEqual(asked, [(T0 + 31 * 60 + 10, T0 + 58 * 60 + 59)])


class Readers(promises_case.Case):
    """Everybody else who tells a person or an agent when a meeting was. The computer of these tests
    records from the beginning of a call on, and until its end."""

    def setUp(self):
        super().setUp()
        self.meeting = self.met(periods="LLL")
        # A recording is said to end with the last second of its last period.
        self.begins, self.ends = promises_case.T0, promises_case.T0 + 3 * P - 1
        # The first sentence of all was said before there was a recording.
        self.first = self.meeting["start"] + promises_case.SAID[1][0]

    def test_the_records_know_it_by_the_wider_time(self):
        self.assertEqual((self.meeting["start"], self.meeting["end"]),
                         (self.begins - P, self.ends + 1 + P))

    def test_the_text_of_a_stretch_has_the_meeting_for_its_time(self):
        around = self.begins - 3600, self.ends + 3600
        answer = text_api.told(self.store, "acme", {}, *around, self.now)
        [one] = answer["meetings"]
        self.assertEqual((one["start"], one["end"]), (self.begins, self.ends))
        self.assertEqual(set(one) & {*text_search.FOR_THE_CUT, "known"}, set())
        [row] = [row for row in answer["text"].splitlines() if "a meeting, " in row]
        self.assertEqual((one["began"], self.ends > one["ended"]), (self.first, True))
        self.assertTrue(row.startswith(f"{self.by.written(one['began'], '%H:%M:%S')} to "
                                       f"{self.by.written(one['ended'], '%H:%M:%S')} "), row)

    def test_a_stretch_that_only_the_wider_time_touches_has_no_meeting(self):
        for first, last in ((self.begins - P, self.begins), (self.ends, self.ends + P)):
            answer = text_api.told(self.store, "acme", {}, first, last, self.now)
            self.assertEqual(answer["meetings"], [])

    def test_a_call_without_words_is_work_from_the_first_minute_of_its_recording(self):
        """What was put on before and after it is taken off again, and no minute of the call."""
        for file in self.recordings(self.meeting):
            self.hear(file, [])
        asked = text_search.asked(self.store, "acme", {}, self.begins - 3600, self.ends + 3600,
                                  self.now)
        cut = work_cut.cut(asked, [], NUMBERS)
        self.assertEqual([(one["from"], one["to"]) for one in cut["stretches"]],
                         [(self.begins, self.ends + 1)])

    def test_a_statement_says_when_its_meeting_began(self):
        [one] = self.said(promises_case.CREW)
        self.assertEqual(one["began"], self.first)

    def test_a_promise_says_when_its_meeting_began(self):
        number = self.promise()
        self.assertEqual(self.tasks.task("acme", number)["promised"]["began"], self.first)
        [listed] = self.tasks.tasks("acme")
        self.assertEqual(listed["promised"]["began"], self.first)

    def test_a_message_that_rests_on_the_meeting_says_when_it_began(self):
        thing = {"side": "me", "client": self.client.id, "at": self.begins + 400,
                 "statement": None}
        task = telling._with_more(self.store, "acme", {
            "id": 1, "rests_on": [thing], "drafts": [], "asked": None, "again": None,
            "replaces": None})
        self.assertEqual(task["rests_on"][0]["begins"], self.first)

    def test_a_record_on_which_a_reply_rests_has_the_time_of_its_meeting(self):
        self.store.notes.write("acme", {
            "kind": "meeting", "title": "Crew", "text": "Ada gets the list.",
            "meeting": self.meeting["id"], "input": self.meeting["sound"]})
        [note] = self.store.notes.listed("acme")[0]
        held = rests._Records(self.store, self.data, "acme", {}, self.by)
        self.assertEqual(held.note(rests._Thing(1, note["id"], "Ada gets the list.", None))["at"],
                         self.first)

    def test_the_plan_of_a_deletion_says_when_the_meeting_was(self):
        held = deletion.Deletions(self.store, self.archive, self.watch, self.data)
        plan = held.by_owner("acme", {"from": self.begins, "to": self.begins + 60,
                                      "dry": True})["plan"]
        self.assertEqual([(one["id"], one["start"], one["end"]) for one in plan["meetings"]],
                         [(self.meeting["id"], self.begins, self.ends)])

    def test_the_line_of_who_read_a_record_has_the_time_of_its_meeting(self):
        self.store.notes.write("acme", {
            "kind": "meeting", "title": "Crew", "text": "Little.", "meeting": self.meeting["id"],
            "input": self.meeting["sound"], "wording": self.its_wording(self.meeting)})
        [note] = self.store.notes.listed("acme")[0]
        self.assertEqual(reads_api._notes(self.store, "acme", {}, {"note": note})[1:3],
                         (self.begins, self.ends))
