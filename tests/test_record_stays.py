"""A deletion takes the record of a meeting with every recording that the record can hold words of,
and leaves it where nobody spoke in what goes of its meeting. The questions and the answers name the
meetings whose records go."""

import unittest

from jobos import ring
from jobos.server import meetings
from tests import test_care_client_command as client
from tests.care_records_case import P, T0
from tests.test_call_times import SOUND, TimeCase, VOICE, at
from tests.test_care_records_commands import CommandCase, span
from tests.test_fast_records_deletion import Deleting
from tests.test_fast_records_words import MEETINGS, TOKEN
from tests.test_fast_words_transcript import BEGAN, turn


class OfAMeeting(Deleting):
    """Both sides speak in the first two of its six files, and nobody does in the others."""

    def setUp(self):
        super().setUp()
        self.quiet(2)
        self.identifier = self.meeting()["id"]

    def written(self, **more):
        """Have the record be written of the words that are there. Its row."""
        self.record(self.wording(), **more)
        return self.noted()

    def noted(self):
        found = self.store._all("SELECT * FROM notes WHERE meeting = ?", (self.identifier,))
        return dict(found[0]) if found else None

    def marked(self):
        """What the list of meetings says of the record."""
        [listed] = self.ask("GET", MEETINGS + "?open=1", TOKEN)[1]["meetings"]
        return listed["id"], listed["record"]

    def waits(self, number):
        """Nothing is kept any more of what was heard in a file."""
        file = self.files[number]
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard WHERE client = ? AND name = ?",
                       (file["client"], file["name"]))
            self.store.heard.restate(db, file["client"], BEGAN, BEGAN + 6 * P)

    def goes(self, *periods):
        """Delete these periods of the meeting. Whether the record goes, which the plan has said."""
        before = self.noted()
        self.assertIsNotNone(before)
        first, last = BEGAN + periods[0] * P + 10, BEGAN + periods[-1] * P + 20
        planned = [note["id"] for note in self.plan(first, last)["plan"]["notes"]]
        answer = self.delete(first, last)
        now = self.noted()
        self.assertEqual((planned, answer["notes"]),
                         ([], 0) if now else ([before["id"]], 1))
        if now:
            self.assertEqual({**now, "input": None}, {**before, "input": None})
        return now is None


class NobodySpoke(OfAMeeting):
    def test_a_quiet_recording_at_the_end_leaves_the_record_there(self):
        """The person takes back a private call, and the time before it reaches into the period
        behind the meeting."""
        self.written()
        self.assertFalse(self.goes(5))
        self.assertEqual(self.marked(), (self.identifier, "current"))
        self.assertEqual(self.noted()["input"], self.meeting()["sound"])

    def test_one_at_the_beginning_does_as_well(self):
        self.quiet(0)
        self.written()
        self.assertFalse(self.goes(0))
        self.assertEqual(self.marked(), (self.identifier, "current"))

    def test_the_words_of_the_meeting_are_there_again_and_the_record_is_not_asked_for(self):
        self.written()
        said = self.transcript()["turns"]
        self.goes(3, 5)
        self.assertEqual(self.transcript()["turns"], said)
        self.assertIsNone(self.given())

    def test_a_record_from_before_more_was_said_stays_what_it_was(self):
        self.written()
        self.say(2, turn(5, 60, "And one thing more."))
        self.assertEqual(self.marked(), (self.identifier, "older"))
        self.assertFalse(self.goes(5))
        self.assertEqual(self.marked(), (self.identifier, "older"))

    def test_a_later_deletion_beside_the_meeting_leaves_it_too(self):
        """The record is held against the recordings that are left from then on."""
        self.written()
        self.assertFalse(self.goes(5))
        behind = BEGAN + 7 * P
        self.assertEqual(self.delete(behind + 10, behind + 20)["removed"]["from"], behind)
        self.assertEqual(self.marked(), (self.identifier, "current"))


class ItCanHoldWords(OfAMeeting):
    def test_one_quiet_word_takes_it_along(self):
        self.say(5, turn(20, 21, "Hm."))
        self.written()
        self.assertTrue(self.goes(5))
        self.assertEqual(self.marked(), (self.identifier, "none"))

    def test_so_does_one_that_was_said_after_the_record(self):
        self.written()
        self.say(5, turn(20, 21, "Hm."))
        self.assertTrue(self.goes(5))

    def test_a_word_in_one_of_several_does(self):
        self.say(4, turn(20, 21, "Hm."))
        self.written()
        self.assertTrue(self.goes(3, 5))

    def test_a_recording_that_waits_to_be_heard_does(self):
        self.waits(5)
        self.written()
        self.assertTrue(self.goes(5))

    def test_one_that_could_not_be_heard_does(self):
        self.waits(5)
        self.fails(5, "it broke", "it broke")
        self.written()
        self.assertTrue(self.goes(5))

    def test_one_that_had_a_word_when_the_record_was_written_does(self):
        """It was heard anew since, and gave none."""
        self.say(5, turn(20, 21, "Hm."))
        self.written()
        self.quiet(5)
        self.assertTrue(self.goes(5))

    def test_a_record_that_does_not_name_its_words_goes(self):
        self.record()
        self.assertEqual(self.marked(), (self.identifier, "current"))
        self.assertTrue(self.goes(5))


class OfWhatIsLeft(TimeCase):
    """The record of a meeting whose calls and sound are told by the test."""

    def setUp(self):
        super().setUp()
        self.identifier = None

    def written(self):
        [meeting] = self.store.meetings("acme", open=True)
        self.identifier = meeting["id"]
        self.store.notes.write("acme", {
            "kind": "meeting", "title": "Two things", "text": "It was about two things.",
            "meeting": meeting["id"], "input": meeting["sound"],
            "wording": self.store.heard.wording(meeting)})
        return meeting

    def there(self):
        return [note["meeting"] for note in self.store.notes.listed("acme")[0]]

    def test_a_meeting_that_falls_into_two_loses_it(self):
        """Music played between the two halves, and nobody spoke. The record is of both."""
        self.records({3: SOUND, 5: SOUND, 7: SOUND})
        self.watch.once()
        self.words(("10:31:10", "them"), ("10:51:10", "them"))
        self.written()
        self.delete(T0 + at("10:41:00"), T0 + at("10:42:00"))
        self.assertEqual(len(self.store.meetings("acme", open=True)), 2)
        self.assertEqual(self.there(), [])

    def two_calls(self):
        """The second is one in which nothing was made out. Whoever writes the record is told of
        it, and has a part for each."""
        self.records({3: VOICE, 4: VOICE, 5: SOUND})
        self.call("10:30:20", "10:38:40")
        self.call("10:41:10", "10:43:50")
        self.watch.once()
        self.words(("10:31:10", "them"), ("10:36:10", "me"))
        meeting = self.written()
        told = meetings.told(self.store, meeting)
        self.assertEqual(len(meetings.several(self.store, meeting, told["began"],
                                              told["ended"])), 2)

    def test_the_record_of_two_calls_goes_with_one_of_them(self):
        self.two_calls()
        self.delete(T0 + at("10:41:00"), T0 + at("10:42:00"))
        self.assertEqual([one["id"] for one in self.store.meetings("acme", open=True)],
                         [self.identifier])
        self.assertEqual(self.there(), [])

    def test_it_goes_with_one_in_the_middle_as_well(self):
        """The meeting is as long as it was before, and the record can tell of a third call."""
        self.records({3: VOICE, 4: SOUND, 5: VOICE})
        self.call("10:30:20", "10:32:40")
        self.call("10:36:10", "10:38:00")
        self.call("10:42:10", "10:44:20")
        self.watch.once()
        self.words(("10:31:10", "them"), ("10:43:10", "me"))
        before = self.written()
        self.delete(T0 + at("10:36:00"), T0 + at("10:37:00"))
        [left] = self.store.meetings("acme", open=True)
        self.assertEqual((left["id"], left["end"]), (before["id"], before["end"]))
        self.assertEqual(self.there(), [])

    def test_it_stays_where_both_calls_do(self):
        self.two_calls()
        self.delete(T0 + at("10:46:00"), T0 + at("10:47:00"))
        self.assertEqual(self.there(), [self.identifier])


class WhichRecordsGo(OfAMeeting):
    """Every record that goes is named by the time of its meeting, as everybody is told of that."""

    def setUp(self):
        super().setUp()
        self.written()
        told = meetings.told(self.store, self.meeting())
        self.of = {"from": told["began"], "to": meetings.until(told["began"], told["ended"])}

    def test_the_plan_of_the_owner_has_the_time_with_each(self):
        [note] = self.plan(BEGAN + 10, BEGAN + 20)["plan"]["notes"]
        self.assertEqual({key: note[key] for key in ("from", "to")}, self.of)

    def test_a_recorded_computer_is_told_before_and_after_it(self):
        stretch = {"from": BEGAN + 10, "to": BEGAN + 20}
        looked = self.deletions.by_client(self.client, {**stretch, "dry": True})
        self.assertEqual((looked["notes"], looked["records_of"]), (1, [self.of]))
        request = {**stretch, "id": "0" * 32}
        self.assertEqual(self.deletions.by_client(self.client, request)["records_of"], [self.of])
        self.assertNotIn("records_of", self.deletions.by_client(self.client, request))

    def test_nothing_is_said_of_one_that_stays(self):
        stretch = {"from": BEGAN + 5 * P + 10, "to": BEGAN + 5 * P + 20}
        looked = self.deletions.by_client(self.client, {**stretch, "dry": True})
        self.assertEqual(looked["notes"], 0)
        self.assertNotIn("records_of", looked)


class AtTheServer(CommandCase):
    """What `jobos server delete` prints of the records, and with it the bot."""

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqqLLLqqqq")
        self.watch.once()
        self.first, self.second = self.store.meetings("acme")
        self.notes = [self.written("meeting", title, meeting=one["id"], input=one["sound"])
                      for one, title in ((self.first, "The plan"), (self.second, "The paint"))]

    def said(self, first, last, *more):
        status, out, err = self.deletes(*self.stretch(first, last), "--yes", *more)
        self.assertEqual((status, err), (0, ""))
        return out

    def test_the_question_and_the_answer_name_the_meeting_of_a_record_that_goes(self):
        out = self.said(T0 + 5 * P, T0 + 5 * P + 60)
        time = span(self.first["start"], self.first["end"], True, "%H:%M")
        self.assertIn("\nThese records of the meetings are deleted:\n"
                      f"  {self.notes[0]['id']}  {time}  The plan\n", out)
        time = span(self.first["start"], self.first["end"], False, "%H:%M")
        self.assertIn(f"; the record of the meeting of {time} is deleted.", out)
        self.assertNotIn(self.notes[1]["id"], out)

    def test_several_are_named_in_one_sentence_and_that_of_a_day_is_counted(self):
        self.written("day", "Saturday", day=span(T0, T0 + 1)[:len("2026-03-14")])
        out = self.said(T0 + 5 * P, T0 + 13 * P, "--day-notes")
        times = [span(one["start"], one["end"], False, "%H:%M")
                 for one in (self.first, self.second)]
        self.assertIn(f"; the records of the meetings of {times[0]} and {times[1]} are deleted; "
                      "1 other record is deleted.", out)


class AtARecordedComputer(client.Deletes):
    """What `jobos client delete` says, by the answer of its server."""

    def names(self, *of):
        self.server.counts.update(notes=len(of), records_of=[
            {"from": client.T0 + first, "to": client.T0 + last} for first, last in of])
        self.said = self.delete("--last", "10m")[1]
        return [f"{self.minute(first)} to {self.minute(last)}" for first, last in of]

    def minute(self, seconds):
        return self.at(client.T0 + seconds).rpartition(":")[0]

    def test_the_question_and_the_answer_name_the_meeting_of_a_record_that_goes(self):
        [time] = self.names((300, 840))
        self.assertIn("the transcripts of the meetings in it, the record of the meeting of "
                      f"{time}, the statements about those meetings, and the hours", self.question)
        self.assertIn("; 1 meeting loses the words of that time; the record of the meeting of "
                      f"{time} is deleted", self.said)

    def test_several_are_named_in_one_sentence(self):
        first, second = self.names((300, 420), (600, 840))
        self.assertIn(f"the records of the meetings of {first} and {second}, the statements",
                      self.question)
        self.assertIn(f"; the records of the meetings of {first} and {second} are deleted",
                      self.said)


if __name__ == "__main__":
    unittest.main()
