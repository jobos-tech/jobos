"""The record of a meeting that the person removed does not come back by itself. The records keep
that it was removed (`jobos.server.records.Records.removed`), whoever asks for the meetings reads
so, and no agent is given the meeting until it is asked for the record, or much more is said."""

import unittest

from jobos.hermes_plugin import schemas
from tests.test_fast_records_deletion import Deleting
from tests.test_fast_records_due import TEN, said, turn
from tests.test_fast_records_next import FIRST, LAST, P, Handed
from tests.test_fast_records_words import MEETINGS, TOKEN
from tests.test_fast_words_transcript import BEGAN


class Removing:
    """What these tests do with the first meeting of the laptop."""

    def removes(self, identifier=None):
        """The person removes the record of the meeting, or of another one."""
        [note] = self.store.notes.listed("acme", meeting=identifier or self.meeting()["id"])[0]
        self.store.notes.remove("acme", note["id"])

    def others(self):
        """A later meeting of the laptop, and one of another computer beside the first."""
        tower, _ = self.store.pair(self.store.invite("acme"), "tower", "linux")
        return self.one_more(20), self.one_more(5, tower)

    def written(self, identifier):
        self.record(meeting=identifier, input=self.store.meeting("acme", identifier)["sound"])

    def goes_on_with(self, *turns):
        """The meeting goes on for one recording more, in which this is said."""
        with self.store.transaction() as db:
            db.execute('UPDATE meetings SET "end" = ?', (BEGAN + 7 * P,))
        [file] = self.store.segments("acme", BEGAN + 6 * P, BEGAN + 7 * P)
        self.assertTrue(self.keep(file, list(turns), seconds=300.0))

    def has(self, identifier=None):
        """What the list of the meetings says of the record of one, and of the note that is it."""
        identifier = identifier or self.meeting()["id"]
        [one] = [meeting for meeting in self.ask("GET", MEETINGS + "?open=1", TOKEN)[1]["meetings"]
                 if meeting["id"] == identifier]
        return one["record"], one["note"]


class OfAMeeting(Removing, Handed):
    def test_it_is_said_to_be_removed_and_no_agent_is_given_the_meeting(self):
        self.assertEqual(self.has(), ("none", None))
        self.record(self.wording())
        self.assertEqual(self.has()[0], "current")
        self.removes()
        self.assertEqual(self.has(), ("removed", None))
        self.assertIsNone(self.given())

    def test_it_is_so_as_well_where_the_record_had_come_by_itself(self):
        self.given()
        self.record(self.wording())
        self.removes()
        self.assertEqual(self.has(), ("removed", None))
        self.assertIsNone(self.given())
        self.assertEqual(self.rows("how", "tries"), [("written", 1), ("removed", 0)])

    def test_once_it_is_written_again_it_is_there_as_every_other(self):
        meetings = self.meeting()["id"], *self.others()
        for again in meetings:
            with self.subTest(meeting=again):
                for one in meetings:
                    self.written(one)
                    self.removes(one)
                self.written(again)
                self.assertEqual(self.has(again)[0], "current")
                self.assertEqual(self.rows("meeting"), [(one,) for one in meetings if one != again],
                                 "what was removed of the others stays away")
                self.removes(again)

    def test_the_record_of_another_meeting_is_read_as_before(self):
        other = self.one_more(20)
        self.written(other)
        self.record(self.wording())
        self.removes()
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/record?meeting={other}", TOKEN)
        self.assertEqual((status, answer["record"]["meeting"]), (200, other))

    def test_a_hundred_words_that_others_say_later_bring_one_again(self):
        self.record(self.wording())
        self.removes()
        self.goes_on_with(said(99), turn(80, 200, TEN * 20, "me"))
        self.assertEqual(self.has(), ("removed", None))
        self.assertIsNone(self.given())
        self.goes_on_with(said(100))
        self.assertEqual(self.has(), ("none", None))
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"]), (self.meeting()["id"], None))

    def test_what_had_been_said_when_it_was_removed_does_not(self):
        """The record had none of it yet, and a part is made into words only after that."""
        before = self.wording()
        self.say(3, said(200))
        self.record(before)
        self.assertEqual(self.has()[0], "older")
        self.removes()
        self.say(4, said(200))
        self.assertEqual(self.has(), ("removed", None))
        self.assertIsNone(self.given())

    def test_it_holds_for_the_time_of_the_meeting_whatever_its_identifier_is(self):
        """One that turns out to begin earlier has another one."""
        self.record(self.wording())
        self.removes()
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET id = 'another'")
        self.assertEqual(self.has("another"), ("removed", None))

    def test_no_other_meeting_is_meant(self):
        first, (later, beside) = self.meeting()["id"], self.others()
        for one, others in ((later, (first, beside)), (first, (beside,))):
            self.written(one)
            self.removes(one)
            self.assertEqual([self.has(other)[0] for other in others], ["none"] * len(others))

    def test_the_record_of_a_day_that_is_removed_leaves_nothing(self):
        """A daily pass writes that of its own day alone, and it is to do so."""
        note, _ = self.store.notes.write("acme", {
            "kind": "day", "title": "A day", "text": "One meeting.", "day": "2026-03-14"})
        self.store.notes.remove("acme", note["id"])
        self.assertEqual(self.rows(), [])

    def test_one_whose_meeting_is_gone_is_removed_as_before(self):
        self.record(self.wording())
        identifier = self.meeting()["id"]
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings")
        [note] = self.store.notes.listed("acme", meeting=identifier)[0]
        self.assertEqual(self.store.notes.remove("acme", note["id"])["id"], note["id"])
        self.assertEqual(self.rows(), [])

    def test_a_run_that_brought_no_later_one_is_not_told_of_any_more(self):
        """Nobody is to ask the agent for a record that was removed."""
        records, began = self.store.records, self.now
        for tries, lost in ((3, records.without_a_record), (1, records.too_late)):
            with self.subTest(tries=tries):
                self.now = began
                with self.store.transaction() as db:
                    db.execute("DELETE FROM handouts")
                self.say(5)
                self.record(self.wording())
                self.say(5, said(100, start=240))       # up to the end of the recording
                for _ in range(tries):
                    self.assertIsNotNone(self.given())
                    self.now += 900
                if tries == 1:
                    self.now += 24 * 3600
                self.removes()
                self.assertEqual(lost("acme"), [])

    def test_a_run_for_another_meeting_is_told_of_as_before(self):
        """Another computer can have been in a meeting at the same time, and this one later."""
        tower, _ = self.store.pair(self.store.invite("acme"), "tower", "linux")
        for _ in range(3):
            self.given()
            self.now += 900
        with self.store.transaction() as db:
            db.executemany(
                "INSERT INTO handouts (job, client, meeting, first, last, tries, how) "
                "VALUES ('acme', ?, 'x', ?, ?, 0, 'removed')",
                [(tower.id, FIRST, LAST), (self.client.id, LAST, LAST + 60)])
        self.assertEqual(len(self.store.records.without_a_record("acme")), 1)

    def test_a_run_for_what_was_said_after_that_is_told_of_as_every_other(self):
        self.record(self.wording())
        self.removes()
        self.goes_on_with(said(100))
        for _ in range(3):
            self.assertIsNotNone(self.given())
            self.now += 900
        self.assertEqual([one["meeting"] for one in self.store.records.without_a_record("acme")],
                         [self.meeting()["id"]])

    def test_the_agent_is_told_what_the_word_means(self):
        self.assertIn("`removed`, when the person took it out: write it again only when they ask",
                      schemas.MEETINGS["description"])


class OfADeletion(Removing, Deleting):
    def test_it_goes_with_the_meeting_and_stays_for_what_is_left_of_it(self):
        self.record(self.wording())
        self.removes()
        self.without(5)
        self.assertEqual(self.has(), ("removed", None))
        self.without(0, 1, 2, 3, 4)
        self.assertEqual((self.met(), self.rows()), ([], []))


if __name__ == "__main__":
    unittest.main()
