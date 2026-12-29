"""The transcript of a meeting is put together from the words of its sound files when it is asked
for: where the words of each file lie, what is done where two files meet, what is said of a file
that has none, and where the transcript stands by its files."""

import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import engines, hearing, transcribe
from tests.care_records_case import P, T0
from tests.test_fast_words import SAID, Words
from tests.test_server_meetings import Home

BEGAN = T0 + 3 * P
"""When the meeting of these tests begins."""

NAMES = ("them", "me")


def turn(start, end, text, side="them"):
    return {"start": float(start), "end": float(end), "side": side, "text": text}


class OfAMeeting(Words):
    """A meeting of six files, the periods 3 to 8, of which nothing was heard yet."""

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        self.files = self.store.segments("acme", BEGAN, BEGAN + 6 * P)
        self.assertEqual((self.meeting()["start"], self.meeting()["end"]), (BEGAN, BEGAN + 6 * P))

    def meeting(self):
        [meeting] = self.store.meetings("acme", open=True)
        return meeting

    def stands(self):
        return self.meeting()["state"], self.meeting()["reason"]

    def say(self, number, *turns, seconds=300.0):
        """Have these turns be heard in a file of the meeting."""
        self.assertTrue(self.keep(self.files[number], list(turns), seconds=seconds))

    def quiet(self, *numbers):
        for number in numbers:
            self.say(number)

    def fails(self, number, *reasons):
        for reason in reasons:
            self.assertTrue(self.store.heard.failed(self.files[number], reason))

    def transcript(self, lacks=None):
        return self.store.heard.transcript(self.meeting(), lacks)

    def told(self):
        """The turns: when each begins and ends in seconds from the meeting's beginning, who spoke,
        and the words."""
        return [(round(one["start"] - BEGAN, 2), round(one["end"] - BEGAN, 2), one["side"],
                 one["text"]) for one in self.transcript()["turns"]]


class WhereTheWordsLie(OfAMeeting):
    def test_the_words_of_a_meeting_are_those_of_its_files_in_order(self):
        """Whatever order they were heard in."""
        for number in (4, 1, 5, 0, 3, 2):
            self.now += 1
            self.say(number, turn(10, 12, f"file {number}"), turn(20, 21.5, "yes", "me"))
        self.assertEqual(self.told(), [
            one for number in range(6) for one in (
                (number * P + 10.0, number * P + 12.0, "them", f"file {number}"),
                (number * P + 20.0, number * P + 21.5, "me", "yes"))])
        document = self.transcript()
        meeting = self.meeting()
        self.assertEqual(document["meeting"], {
            "id": meeting["id"], "job": "acme", "client": self.client.id, "start": BEGAN,
            "end": BEGAN + 6 * P})
        self.assertEqual((document["input"], document["made_at"]), (meeting["sound"], self.now))
        self.assertEqual((document["engine"], document["model"], document["language"]),
                         ("example", "small", "en"))
        self.assertEqual((document["said_until"], document["missing"]), (BEGAN + 6 * P, []))

    def test_the_files_of_another_computer_and_the_pictures_are_none_of_its_words(self):
        other = self.paired("desktop")
        name = self.deliver(other, BEGAN + P, BEGAN + 2 * P, ring.AUDIO)
        self.keep(self.store.segment(other.id, name), [turn(1, 2, "elsewhere")])
        name = self.deliver(self.client, BEGAN + P, BEGAN + 2 * P)
        self.keep(self.store.segment(self.client.id, name), [turn(1, 2, "a picture")])
        beside = self.store.segments("acme", BEGAN + 6 * P, BEGAN + 7 * P)
        self.keep(beside[0], [turn(1, 2, "after it")])
        self.assertIsNone(self.transcript(), "of its own files nothing was heard yet")
        self.say(1, turn(5, 6, "here"))
        self.assertEqual([text for *_, text in self.told()], ["here"])

    def test_the_words_of_a_file_lie_where_the_file_began(self):
        """Whatever the files before it hold: a little less or more than the time between them, or
        much less."""
        client, begins = self.paired("desktop"), T0 + 100 * P
        lengths = {0: 299.5, 300: 302.2, 601: 296.0, 900: 100.0, 1003: 60.0, 1200: 300.02,
                   1500: 10.0}
        for start, seconds in lengths.items():
            name = self.deliver(client, begins + start, None, ring.AUDIO)
            self.keep(self.store.segment(client.id, name), [turn(4.25, 5.5, name)],
                      seconds=seconds)
        self.store.set_meetings("acme", client.id, 0, [
            {"start": begins, "end": begins + 6 * P, "sound": "0" * 64}])
        document = self.store.heard.transcript(self.store.meetings("acme", begins)[0])
        self.assertEqual([(one["start"] - begins, one["end"] - begins)
                          for one in document["turns"]],
                         [(start + 4.25, start + 5.5) for start in lengths])

    def test_the_row_of_a_file_holds_nothing_of_the_files_beside_it(self):
        self.say(2, turn(0.5, 2, "in the morning."), turn(290, 299.5, "And then we"))
        alone = self.row(self.files[2])
        self.say(1, turn(295, 299.5, "Shall we meet"))
        self.say(3, turn(0, 3, "go home."))
        self.assertEqual([text for *_, text in self.told()],
                         ["Shall we meet in the morning.", "And then we go home."])
        self.assertEqual(self.row(self.files[2]), alone)
        self.delete(BEGAN + P + 10, BEGAN + P + 20)
        self.assertEqual(self.row(self.files[2]), alone)
        self.assertEqual([text for *_, text in self.told()],
                         ["in the morning.", "And then we go home."])


class WhenAWordWasSaid(Words):
    """Hours of twelve files each, which begin every five minutes and have a little less or more
    sound than that. A word is said five seconds before the last one is over."""

    LENGTHS = (299.3, 300.3, 301.0, 302.2)

    def setUp(self):
        super().setUp()
        self.now, self.hours = T0 + 200 * P, {}
        for number, seconds in enumerate(self.LENGTHS):
            start = T0 + number * 30 * P
            self.day(self.client, start, "qqqq" + 10 * "L" + 12 * "q")
            self.hours[seconds] = start + 3 * P
        self.watch.once()
        self.assertEqual([(one["start"], one["end"]) for one in self.store.meetings("acme")],
                         [(begins, begins + 12 * P) for begins in self.hours.values()])

    def hears(self, start, seconds):
        """Have a file of so many seconds be heard. Where it has less or more of them than the
        time that it was recorded in, so does every part of it."""
        said = (P - 5) * seconds / P
        self.assertTrue(self.keep(
            self.store.segment(self.client.id, ring.segment_name("a", start)),
            [turn(said, said + 1, f"word {start}")], seconds=seconds))

    def told(self, begins):
        """When the transcript of the hour that `begins` then has the word of its last file, in
        seconds from when it was said."""
        [meeting] = [one for one in self.store.meetings("acme") if one["start"] == begins]
        last = begins + 11 * P
        [at] = [one["start"] for one in self.store.heard.transcript(meeting)["turns"]
                if one["text"] == f"word {last}"]
        return round(at - (last + P - 5), 2)

    def test_it_is_told_as_exactly_as_its_own_file_goes_and_no_other_file_moves_it(self):
        for seconds, begins in self.hours.items():
            with self.subTest(seconds=seconds):
                late, replaced, goes = (begins + number * P for number in (2, 5, 8))
                for number in range(12):
                    if begins + number * P != late:
                        self.hears(begins + number * P, seconds)
                told = self.told(begins)
                self.assertLessEqual(abs(told), abs(seconds - P))
                self.hears(late, seconds)
                self.assertEqual(self.told(begins), told, "a file that comes late")
                self.deliver(self.client, replaced, None, ring.AUDIO, 200)
                self.assertEqual(self.told(begins), told, "one of which other bytes came")
                self.hears(replaced, 120.0)
                self.assertEqual(self.told(begins), told, "and which is shorter now")
                self.delete(goes + 10, goes + 20)
                self.assertIsNone(self.store.segment(self.client.id,
                                                     ring.segment_name("a", goes)))
                self.assertEqual(self.told(begins), told, "one that was deleted")


class TheBorderOfTwoFiles(OfAMeeting):
    def test_two_pieces_of_one_side_beside_a_border_are_given_as_one_turn(self):
        self.say(0, turn(280, 290, "Good."), turn(294, 298, "We could send it on"),
                 turn(296, 299, "Is that", "me"))
        self.say(1, turn(1.5, 4, "Monday, I think."), turn(2, 3, "the plan?", "me"),
                 turn(5, 6, "Fine."))
        self.assertEqual(self.told(), [
            (280, 290, "them", "Good."), (294, 304, "them", "We could send it on Monday, I think."),
            (296, 303, "me", "Is that the plan?"), (305, 306, "them", "Fine.")])

    def test_each_has_to_lie_within_two_seconds_of_the_border(self):
        for ends, begins, joined in ((298, 2, True), (297.99, 0, False), (300, 2.01, False)):
            with self.subTest(ends=ends, begins=begins):
                self.say(0, turn(290, ends, "one"))
                self.say(1, turn(begins, 5, "two"))
                self.assertEqual([text for *_, text in self.told()],
                                 ["one two"] if joined else ["one", "two"])

    def test_a_file_can_have_up_to_three_seconds_less_sound_than_the_time_to_the_next(self):
        """A sentence goes on over the border all the same, and the two seconds count from the end
        of the sound."""
        for seconds, ends, joined in ((299.3, 299.3, True), (299.3, 297.3, True),
                                      (299.3, 297.29, False), (297.0, 297.0, True),
                                      (296.99, 296.99, False)):
            with self.subTest(seconds=seconds, ends=ends):
                self.say(0, turn(290, ends, "one"), seconds=seconds)
                self.say(1, turn(0, 5, "two"))
                self.assertEqual(self.told(), [(290, 305, "them", "one two")] if joined else [
                    (290, ends, "them", "one"), (300, 305, "them", "two")])

    def test_what_the_other_side_says_there_stays_with_the_other_side(self):
        self.say(0, turn(295, 299.5, "And you?"))
        self.say(1, turn(0.5, 2, "I am fine.", "me"))
        self.assertEqual([one[2:] for one in self.told()],
                         [("them", "And you?"), ("me", "I am fine.")])

    def test_a_sentence_goes_on_through_a_whole_file(self):
        self.say(0, turn(299, 300, "one"))
        self.say(1, turn(0, 300, "two"))
        self.say(2, turn(0, 1, "three"))
        self.assertEqual(self.told(), [(299, 601, "them", "one two three")])

    def test_there_is_no_border_across_a_file_without_words_or_a_time_without_sound(self):
        self.say(0, turn(290, 299.5, "before the hole"))
        self.fails(1, "It could not be read.")
        self.say(2, turn(0.2, 2, "behind the hole"), turn(90, 99.9, "before the pause"),
                 seconds=100.0)
        self.say(3, turn(0.2, 2, "behind the pause"))
        self.assertEqual([text for *_, text in self.told()], [
            "before the hole", "behind the hole", "before the pause", "behind the pause"])

    def test_a_short_file_that_failed_joins_nothing_either(self):
        """Less than three seconds are between the sound before it and that behind it."""
        client, begins = self.paired("desktop"), T0 + 100 * P
        found = {}
        for start in (0, 100, 102):
            name = self.deliver(client, begins + start, None, ring.AUDIO)
            found[start] = self.store.segment(client.id, name)
        self.store.set_meetings("acme", client.id, 0, [
            {"start": begins, "end": begins + P, "sound": "0" * 64}])
        self.keep(found[0], [turn(98, 99.9, "one")], seconds=100.0)
        self.keep(found[102], [turn(0, 1, "two")], seconds=100.0)
        self.store.heard.failed(found[100], "It could not be read.")
        document = self.store.heard.transcript(self.store.meetings("acme", begins)[0])
        self.assertEqual([(one["start"] - begins, one["text"]) for one in document["turns"]],
                         [(98, "one"), (102, "two")])

    def test_words_that_two_overlapping_files_both_hold_are_given_once(self):
        """The first file goes on for two seconds behind the second in the name of the next."""
        self.say(0, turn(290, 301.5, "So we send it on Monday, all of it."), seconds=302.0)
        self.say(1, turn(0, 4, "on monday all of it  And then?"), turn(6, 7, "On Monday."))
        self.assertEqual(self.told(), [
            (290, 304, "them", "So we send it on Monday, all of it. And then?"),
            (306, 307, "them", "On Monday.")])

    def test_the_turns_of_two_files_that_overlap_come_in_the_order_of_time(self):
        """The second file begins while the first one still has two seconds to go."""
        self.say(0, turn(290, 299, "Is that all?"), turn(301.5, 302, "I see.", "me"),
                 seconds=302.2)
        self.say(1, turn(0.5, 1.25, "It is."), turn(3, 4, "Fine.", "me"))
        self.assertEqual(self.told(), [
            (290, 299, "them", "Is that all?"), (300.5, 301.25, "them", "It is."),
            (301.5, 302, "me", "I see."), (303, 304, "me", "Fine.")])

    def test_a_sentence_ends_no_earlier_than_either_of_its_pieces(self):
        """And the two seconds count from the end of the sound, also where the next file has begun
        by then."""
        for ends, joined in ((302.1, True), (300.2, True), (300.19, False)):
            with self.subTest(ends=ends):
                self.say(0, turn(290, ends, "So we go"), seconds=302.2)
                self.say(1, turn(0.1, 0.9, "home."))
                self.assertEqual(self.told(), [
                    (290, max(ends, 300.9), "them", "So we go home.")] if joined else [
                    (290, ends, "them", "So we go"), (300.1, 300.9, "them", "home.")])

    def test_words_that_both_hold_are_found_across_pieces_and_a_piece_can_go_whole(self):
        self.say(0, turn(290, 300.5, "It is late. So"), turn(300.6, 301, "we go."), seconds=302.0)
        self.say(1, turn(0, 0.5, "So we"), turn(0.6, 1, "go"), turn(1.5, 3, "home."))
        self.assertEqual([text for *_, text in self.told()], ["It is late. So", "we go. home."])

    def test_at_most_five_words_go_for_each_second_that_both_hold(self):
        for seconds, said, left in (
                (301.0, "a b c d e", "f g"), (301.0, "a b c d e f", "a b c d e f g"),
                (301.2, "a b c d e f", "g"), (300.05, "a b c d e", "a b c d e f g")):
            with self.subTest(seconds=seconds, said=said):
                self.say(0, turn(290, seconds, f"x {said}"), seconds=seconds)
                self.say(1, turn(0, 3, "a b c d e f g"))
                self.assertEqual([text for *_, text in self.told()], [f"x {said} {left}"])

    def test_words_that_were_written_in_two_ways_stay_double(self):
        self.say(0, turn(290, 301.5, "Ask Verlach"), seconds=302.0)
        self.say(1, turn(0, 4, "Verlock about it."))
        self.assertEqual([text for *_, text in self.told()], ["Ask Verlach Verlock about it."])

    def test_only_words_of_the_sound_that_both_hold_are_taken_for_the_same(self):
        """One file ends long after its last word, or the next begins long before its first."""
        for ends, begins in ((299.9, 0), (301, 2.1)):
            with self.subTest(ends=ends, begins=begins):
                self.say(0, turn(290, ends, "No, no"), seconds=302.0)
                self.say(1, turn(begins, 5, "No, never."))
                said = " ".join(text for *_, text in self.told())
                self.assertEqual(said, "No, no No, never.")

    def test_words_said_twice_beside_a_border_stay_when_the_files_do_not_overlap(self):
        for seconds in (300.0, 299.2):
            self.say(0, turn(290, seconds, "Yes, yes"), seconds=seconds)
            self.say(1, turn(0, 3, "yes, all of it."))
            self.assertEqual([text for *_, text in self.told()], ["Yes, yes yes, all of it."])


class AFileWithoutWords(OfAMeeting):
    def test_a_late_file_is_a_hole_that_is_said_and_the_words_behind_it_stay(self):
        """The file of the third period arrives when those behind it were heard."""
        late = self.files.pop(2)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE client = ? AND name = ?",
                       (late["client"], late["name"]))
        for number in range(5):
            self.say(number, turn(1, 2, f"file {number}"))
        self.assertEqual((self.stands(), self.transcript()["missing"]), (("ready", None), []))
        words = self.told()
        self.deliver(self.client, late["start"], late["start"] + 250, ring.AUDIO)
        self.assertEqual(self.stands(), ("waiting", None))
        document = self.transcript()
        self.assertEqual(document["missing"], [
            {"start": BEGAN + 2 * P, "end": BEGAN + 2 * P + 250, "waits": True,
             "reason": "being made into words"}])
        self.assertEqual((self.told(), len(words)), (words, 5))
        self.assertEqual(document["said_until"], BEGAN + 6 * P)

    def test_files_behind_the_last_one_that_was_heard_are_no_holes(self):
        """They are what is still to be said."""
        self.say(1, turn(1, 2, "yes"))
        document = self.transcript()
        self.assertEqual((document["said_until"], [hole["start"] for hole in document["missing"]]),
                         (BEGAN + 2 * P, [BEGAN]))

    def test_without_a_recognizer_a_hole_says_what_a_meeting_says(self):
        self.say(1, turn(1, 2, "yes"))
        self.fails(0, "It could not be read.")
        lacks = "No recognizer is installed on the server."
        [hole] = self.transcript(lacks)["missing"]
        self.assertEqual((hole["waits"], hole["reason"]), (True, lacks))
        self.fails(0, "It could not be read again.")
        [hole] = self.transcript(lacks)["missing"]
        self.assertEqual((hole["waits"], hole["reason"]), (False, "It could not be read again."))

    def test_a_hole_ends_with_its_file_and_not_behind_the_next_one(self):
        """Nobody said when the recording in the first file ended, and the next begins in the same
        period."""
        client, begins = self.paired("desktop"), T0 + 100 * P
        found = [self.store.segment(client.id, self.deliver(client, begins + start, None,
                                                            ring.AUDIO)) for start in (0, 120)]
        self.store.set_meetings("acme", client.id, 0, [
            {"start": begins, "end": begins + P, "sound": "0" * 64}])
        for file in found:
            for _ in range(2):
                self.store.heard.failed(file, "It could not be read.")
        meeting = self.store.meetings("acme", begins)[0]
        document = self.store.heard.transcript(meeting)
        self.assertEqual([(hole["start"] - begins, hole["end"] - begins)
                          for hole in document["missing"]], [(0, 120), (120, P)])
        self.assertEqual(document["said_until"], begins + P)

    def test_a_file_that_fails_twice_leaves_the_meeting_ready_with_a_hole(self):
        self.quiet(0, 2, 3, 4)
        self.say(5, turn(1, 2, "yes"))
        self.fails(1, "The recognizer ended.")
        self.assertEqual(self.stands(), ("waiting", None), "it is tried once more")
        self.fails(1, "The recognizer ended again.")
        self.assertEqual(self.stands(), ("ready", None))
        self.assertEqual(self.transcript()["missing"], [
            {"start": BEGAN + P, "end": BEGAN + 2 * P - 1, "waits": False,
             "reason": "The recognizer ended again."}])

    def test_a_meeting_of_which_no_file_can_be_heard_has_failed(self):
        for number in range(6):
            self.assertEqual(self.stands(), ("waiting", None))
            self.fails(number, "It could not be read.", f"File {number} could not be read.")
        self.assertEqual(self.stands(), ("failed", "File 0 could not be read."))
        document = self.transcript()
        self.assertEqual((document["turns"], len(document["missing"])), ([], 6))
        self.assertEqual((document["engine"], document["made_at"]), (None, None))
        self.quiet(3)
        self.assertEqual(self.stands(), ("ready", None))


class WhereItStands(OfAMeeting):
    """The state of a meeting follows from its files, in every transaction that changes something of
    them."""

    def ready(self):
        self.quiet(*range(6))
        self.assertEqual(self.stands(), ("ready", None))

    def test_a_file_that_arrives_within_the_meeting_waits_at_once(self):
        self.ready()
        before = self.meeting()["changed_at"]
        self.now += 60
        seen, data = [], b"some sound"
        self.store.record_segment(
            self.client.id, "acme", ring.segment_name("a", BEGAN + 10), ring.AUDIO, BEGAN + 10,
            len(data), "1" * 64, None, lambda: seen.append(self.stands()))
        self.assertEqual(seen, [("waiting", None)], "before the file is in its place")
        self.assertEqual((before, self.meeting()["changed_at"]), (self.now - 60, self.now))

    def test_what_is_no_new_sound_of_the_meeting_changes_nothing(self):
        self.ready()
        before = self.meeting()
        self.now += 60
        file = self.files[2]
        self.deliver(self.client, BEGAN + 6 * P, None, ring.AUDIO, size=200)
        self.deliver(self.client, BEGAN - 5, None, ring.AUDIO)
        self.deliver(self.client, BEGAN + 10)
        self.deliver(self.paired("desktop"), BEGAN + 10, None, ring.AUDIO)
        self.store.record_segment(self.client.id, "acme", file["name"], "a", file["start"],
                                  file["bytes"], file["sha256"])
        self.assertEqual(self.meeting(), before)

    def test_a_file_that_comes_again_with_other_bytes_waits(self):
        for number in (0, 1, 5):
            with self.subTest(number=number):
                self.ready()
                self.deliver(self.client, BEGAN + number * P, None, ring.AUDIO, size=200 + number)
                self.assertEqual(self.stands(), ("waiting", None))
                self.files = self.store.segments("acme", BEGAN, BEGAN + 6 * P)

    def test_the_moment_of_the_change_is_that_of_another_state(self):
        before = self.meeting()["changed_at"]
        self.now += 60
        self.quiet(0, 1, 2, 3, 4)
        self.assertEqual(self.meeting()["changed_at"], before)
        self.quiet(5)
        self.assertEqual(self.meeting()["changed_at"], self.now)

    def test_a_delivery_that_a_question_finishes_waits(self):
        self.ready()
        file = self.files[1]
        self.store.record_segment(self.client.id, "acme", file["name"], "a", file["start"],
                                  file["bytes"], file["sha256"], resumed=True)
        self.assertEqual(self.stands(), ("waiting", None))

    def judged(self, *periods):
        """Have the pass find a meeting over these periods, counted from `BEGAN`. What it did, and
        where each meeting that had changed stood when its old transcript was removed."""
        seen, found = [], [{"start": BEGAN + first * P, "end": BEGAN + last * P,
                            "sound": f"{first}{last}" * 32} for first, last in periods]
        with mock.patch.object(self.watch, "look", return_value=(found, None)), \
                mock.patch.object(self.maker, "forget", lambda job, identifier: seen.append(
                    [one["state"] for one in self.store.meetings(job) if one["id"] == identifier])):
            return self.watch.judge("acme", self.client.id, 0), seen

    def test_a_meeting_that_grows_has_only_the_new_files_to_hear(self):
        self.ready()
        done, _ = self.judged((0, 7))
        self.assertEqual(done["changed"], [self.meeting()["id"]])
        self.assertEqual(self.stands(), ("waiting", None))
        self.keep(self.store.segments("acme", BEGAN + 6 * P, BEGAN + 7 * P)[0], [])
        self.assertEqual(self.stands(), ("ready", None))

    def test_a_meeting_that_changed_waits_until_its_old_transcript_is_gone(self):
        """All the words of what is left are there. A server that ends in between leaves no
        transcript of other sound beside a meeting that is said to be ready."""
        self.ready()
        done, seen = self.judged((0, 5))
        self.assertEqual((done["changed"], seen), ([self.meeting()["id"]], [["waiting"]]))
        self.assertEqual(self.stands(), ("ready", None))

    def test_a_meeting_that_gets_another_beginning_has_the_words_that_are_there(self):
        """It has a new identifier then."""
        self.ready()
        old = self.meeting()
        done, _ = self.judged((1, 6))
        self.assertEqual(done["removed"], [old["id"]])
        self.assertEqual((self.meeting()["id"], self.stands()), (done["added"][0], ("ready", None)))

    def test_a_file_that_goes_can_leave_the_meeting_ready(self):
        """The one that goes was the last that waited."""
        self.quiet(0, 1, 2, 3, 4)
        self.assertEqual(self.stands(), ("waiting", None))
        self.delete(BEGAN + 5 * P + 10, BEGAN + 5 * P + 20)
        self.assertEqual(self.stands(), ("ready", None))


class ADeletion(OfAMeeting):
    def test_a_transcript_without_the_removed_words_is_there_at_once(self):
        for number in range(6):
            self.say(number, turn(1, 2, f"file {number}"))
        meeting = self.meeting()
        self.delete(BEGAN + 2 * P + 10, BEGAN + 2 * P + 20)
        self.assertEqual((self.meeting()["id"], self.stands()), (meeting["id"], ("ready", None)))
        self.assertNotEqual(self.meeting()["sound"], meeting["sound"])
        self.assertEqual([text for *_, text in self.told()],
                         [f"file {number}" for number in (0, 1, 3, 4, 5)])
        self.assertEqual(self.transcript()["missing"], [], "there is no file, so there is no hole")

    def test_a_recording_that_was_not_measured_leaves_the_meeting_as_it_was(self):
        """It was no part of the sound that the meeting is made of, so nothing of that changes. The
        second one begins in the last second of the meeting."""
        self.quiet(*range(6))
        meeting = self.meeting()
        for start in (BEGAN + 10, BEGAN + 6 * P - 1):
            with self.subTest(start=start - BEGAN):
                self.deliver(self.client, start, start, ring.AUDIO)
                self.assertEqual(self.stands(), ("waiting", None))
                with mock.patch("jobos.ring.may_hold", lambda began, *_: began == start):
                    self.assertEqual(self.delete(start, start + 1)["recordings"], 1)
                self.assertEqual((self.meeting()["sound"], self.stands()),
                                 (meeting["sound"], ("ready", None)))

    def test_nobody_is_given_words_of_the_meeting_until_it_was_looked_for_again(self):
        """Its row names the sound that was there, so a record of the deleted words would be taken
        for one of what is left."""
        self.quiet(*range(6))
        seen, real = [], self.watch.judge

        def judge(*given):
            seen.append(self.stands())
            return real(*given)

        with mock.patch.object(self.watch, "judge", judge):
            self.delete(BEGAN + 2 * P + 10, BEGAN + 2 * P + 20)
        self.assertEqual((seen, self.stands()), ([("waiting", None)], ("ready", None)))

    def test_a_deletion_during_a_meeting_leaves_the_meeting_open(self):
        self.day(self.client, T0 - 20 * P, "q" * 20)       # what silence holds here
        self.now = BEGAN + 5 * P + 60
        self.store.set_meetings("acme", self.client.id, 0, [
            {**{key: self.meeting()[key] for key in ("start", "end", "sound")}, "open": True}])
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments WHERE start >= ?", (BEGAN + 5 * P,))
            db.execute("DELETE FROM sound WHERE start >= ?", (BEGAN + 5 * P,))
        for number in range(5):
            self.say(number, turn(1, 2, f"file {number}"))
        self.delete(BEGAN + 10, BEGAN + P)
        meeting = self.meeting()
        self.assertEqual((meeting["open"], meeting["state"]), (1, "ready"))
        self.assertEqual([text for *_, text in self.told()], [f"file {n}" for n in range(1, 5)])


class FromBefore(OfAMeeting):
    """A transcript that was made of a meeting as a whole."""

    def test_a_transcript_from_before_is_given_as_it_was_and_its_record_stays_current(self):
        meeting = self.meeting()
        kept, _ = self.transcribed(meeting)
        document = {"meeting": {"id": meeting["id"]}, "engine": "example", "model": None,
                    "language": None, "made_at": 1.0, "input": meeting["sound"],
                    "turns": [turn(BEGAN + 1, BEGAN + 2, "yes")]}
        files.write_json(kept, document)
        self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        for open in (False, True):
            self.assertEqual(transcribe.published(self.store, self.data, self.meeting(), open),
                             document)
        self.assertEqual(self.store.heard.said_until(self.meeting()), BEGAN + 6 * P - 1)
        [listed] = self.service.meetings("acme", {"open": ["1"]})["meetings"]
        self.assertEqual((listed["transcript"], listed["record"], listed["said_until"]),
                         ("ready", "current", BEGAN + 6 * P - 1))
        self.assertEqual(self.service.meetings("acme", {}, meeting["id"])["missing"], [])

    def test_what_is_no_new_sound_leaves_it_as_it_is(self):
        """None of its files was heard by itself, so to look at them would have it wait."""
        self.transcribed(self.meeting())
        file = self.files[1]
        self.deliver(self.client, BEGAN + 10)
        self.deliver(self.client, BEGAN - 5, None, ring.AUDIO)
        self.deliver(self.client, BEGAN + 6 * P, None, ring.AUDIO, size=200)
        self.store.record_segment(self.client.id, "acme", file["name"], "a", file["start"],
                                  file["bytes"], file["sha256"])
        self.assertEqual(self.stands(), ("ready", None))

    def test_a_file_that_is_added_has_all_of_them_heard(self):
        self.transcribed(self.meeting())
        self.deliver(self.client, BEGAN + 10, None, ring.AUDIO)
        self.assertEqual(self.stands(), ("waiting", None))
        self.assertIsNone(self.store.heard.said_until(self.meeting()))


class WhatTheOwnerIsAnswered(OfAMeeting):
    def asked(self, **query):
        query = {key: [value] for key, value in query.items()}
        with mock.patch.object(engines, "choose", return_value=(mock.Mock(), None)):
            [listed] = self.service.meetings("acme", query)["meetings"] or [None]
            return listed, self.service.meetings("acme", query, self.meeting()["id"])

    def test_words_are_given_as_far_as_they_go_to_whoever_asks_with_open(self):
        listed, answer = self.asked(open="1")
        self.assertEqual((listed["said_until"], answer["turns"], answer["missing"]), (None, [], []))
        self.say(0, turn(1, 2, "yes"))
        self.say(2, turn(1, 2, "no"))
        listed, answer = self.asked(open="1")
        self.assertEqual((listed["transcript"], listed["said_until"]), ("waiting", BEGAN + 3 * P))
        self.assertEqual({key: value for key, value in answer["meeting"].items()
                          if key not in ("record", "note")},
                         {key: value for key, value in listed.items()
                          if key not in ("record", "note")})
        self.assertEqual([one["text"] for one in answer["turns"]], ["yes", "no"])
        self.assertEqual([hole["start"] for hole in answer["missing"]], [BEGAN + P])
        self.assertEqual((answer["engine"], answer["made_at"]), ("example", self.now))

    def test_without_open_no_word_of_a_meeting_is_given_of_which_a_file_waits(self):
        """`missing` is there in every answer, and `said_until` in none."""
        for number in range(5):
            self.say(number, turn(1, 2, "yes"))
        listed, answer = self.asked()
        self.assertEqual((listed["transcript"], answer["turns"], answer["missing"],
                          answer["engine"]), ("waiting", [], [], None))
        for number in range(2):
            self.fails(5, "It could not be read.")
        listed, answer = self.asked()
        self.assertEqual((listed["transcript"], len(answer["turns"])), ("ready", 5))
        self.assertEqual(answer["missing"], [
            {"start": BEGAN + 5 * P, "end": BEGAN + 6 * P - 1, "waits": False,
             "reason": "It could not be read."}])
        for one in (listed, answer["meeting"], answer):
            self.assertNotIn("said_until", one)
            self.assertNotIn("so_far", one)

    def test_an_open_meeting_whose_words_are_all_there_is_given_to_nobody_else(self):
        self.quiet(*range(6))
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1")
        listed, answer = self.asked()
        self.assertEqual((listed, answer["meeting"]["transcript"], answer["made_at"]),
                         (None, "waiting", None))
        listed, answer = self.asked(open="1")
        self.assertEqual((listed["transcript"], listed["so_far"], answer["made_at"]),
                         ("ready", True, self.now))

    def test_a_meeting_and_its_words_are_read_at_one_moment(self):
        """A file that arrives while the answer is made belongs to it whole or not at all."""
        self.quiet(*range(6))
        self.assertTrue(self.store.meeting("acme", self.meeting()["id"]))
        real, held = self.store.heard.transcript, []

        def transcript(*given):
            held.append(self.store._connection.in_transaction)
            return real(*given)

        with mock.patch.object(self.store.heard, "transcript", transcript):
            self.asked()
        self.assertEqual(held, [True])


class WhatIsPrinted(Home):
    """A hole stands in its place wherever a transcript is printed."""

    HOLE = "this stretch could not be made into words: The recognizer ended."

    def setUp(self):
        super().setUp()
        for number in range(3):
            self.store.record_segment(self.laptop.id, "acme",
                                      ring.segment_name("a", T0 + number * P), "a",
                                      T0 + number * P, 100, f"{number}" * 64, T0 + number * P + 299)
        [self.meeting] = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 64}])["added"]
        self.files = self.store.segments("acme")
        for _ in range(2):
            self.store.heard.failed(self.files[1], "The recognizer ended.")

    def say(self, number, *turns):
        self.store.heard.write(self.files[number], {"turns": list(turns), "seconds": 300.0,
                                                    "engine": "example", "model": None,
                                                    "language": None})

    def printed(self, *more):
        code, out, err = self.run_command("server", "transcript", "acme", self.meeting, *more)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_a_hole_is_a_line_in_its_place(self):
        self.say(0, turn(299, 299.9, "Shall we?"))
        self.say(2, turn(0, 1, "Yes."))
        at = [transcribe.clock.by_zone("acme", None).written(T0 + number * P, "%H:%M")
              for number in (1, 2)]
        lines = self.printed().splitlines()
        self.assertEqual([line.split("  ")[-1] for line in lines],
                         ["Shall we?", f"{at[0]} to {at[1]}: {self.HOLE}", "Yes."])
        self.assertEqual(json.loads(self.printed("--json"))["missing"], [
            {"start": T0 + P, "end": T0 + P + 299, "waits": False,
             "reason": "The recognizer ended."}])
        self.assertNotIn("said_until", json.loads(self.printed("--json")))

    def test_where_nobody_spoke_beside_a_hole_both_are_said(self):
        self.say(0)
        self.say(2)
        lines = self.printed().splitlines()
        self.assertTrue(lines[0].endswith(self.HOLE))
        self.assertEqual(lines[1:], ["Nothing was said that the recognizer made out."])
        document = json.loads(self.printed("--json"))
        text = transcribe.text(document, transcribe.clock.by_zone("acme", None))
        self.assertEqual(text.splitlines()[2:], lines)

    def test_a_script_is_not_given_the_transcript_of_which_a_file_waits(self):
        """A person is, with a last line that says so."""
        self.say(0, turn(299, 299.9, "Shall we?"))
        code, out, err = self.run_command("server", "transcript", "acme", self.meeting, "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertNotIn("Shall we?", err)
        first, _, last = self.printed().splitlines()
        self.assertTrue(first.endswith("Shall we?"), first)
        self.assertTrue(last.endswith("more of its sound waits to be made into words."), last)


if __name__ == "__main__":
    unittest.main()
