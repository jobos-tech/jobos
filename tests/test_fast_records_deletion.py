"""What a deletion does with the handouts of the meetings that it reaches into
(`jobos.server.records.Records.deleted`), and what is said of a record that was being written at
that moment."""

import unittest
from unittest import mock

from jobos import ring
from jobos.client import cli as client_cli
from jobos.server import cli, clock, records
from tests.care_records_case import P, T0
from tests.test_care_client_command import Deletes
from tests.test_care_records_commands import CommandCase, counted, span
from tests.test_fast_records_due import TEN, said
from tests.test_fast_records_next import FIRST, LAST, NOTES, TOKEN, Handed
from tests.test_fast_words_transcript import BEGAN, turn

LATER = BEGAN + 7 * P
"""A moment after the meeting, at which it can still be going on."""


def words(first, last):
    """What an answer says of a record that was being written from these words."""
    return {"being_written": [{"from": int(first), "to": int(last)}]}


class Deleting(Handed):
    """The third file has a word of its own, and the meeting is the same one without that file."""

    def setUp(self):
        super().setUp()
        self.say(2, turn(5, 60, "What we say now is a secret."))
        self.last = BEGAN + 2 * P + 60.0

    def without(self, *periods, **more):
        """Have the recordings of these periods of the meeting be deleted. The answer."""
        return self.delete(BEGAN + periods[0] * P + 10, BEGAN + periods[-1] * P + 20, **more)

    def stretches(self):
        """What the records hold of the handouts: how each ended, and its stretch."""
        return self.rows("how", "first", "last")

    def met(self):
        """The meetings that are left, by their periods from the beginning of this one."""
        return [((one["start"] - BEGAN) // P, (one["end"] - BEGAN) // P)
                for one in self.store.meetings("acme", open=True)]


class WhatIsLeft(Deleting):
    def test_a_deletion_ends_the_handout_and_sends_nothing_of_what_is_left(self):
        identifier, read = self.given(), self.wording()
        self.now += 60
        self.without(2)
        self.assertEqual((self.meeting()["id"], self.met()), (identifier, [(0, 6)]))
        self.assertEqual(self.stretches(), [("deleted", FIRST, BEGAN + 6 * P)])
        self.assertEqual(self.rows("began", "ended"), [(None, self.now)])
        self.record(read, 409)
        for _ in range(3):
            self.assertIsNone(self.given())
            self.now += records.TRY_SECONDS
        self.assertEqual(self.rows("how"), [("deleted",)])

    def test_the_last_try_that_is_at_work_ends_as_well(self):
        for number in range(3):
            self.now += records.TRY_SECONDS * bool(number)
            self.assertIsNotNone(self.given())
        self.without(2)
        self.assertEqual(self.rows("how", "ended"), [("deleted", self.now)])

    def test_one_between_two_tries_ends_as_well(self):
        self.given()
        self.now += records.TRY_SECONDS
        self.without(2)
        self.assertEqual(self.rows("how", "ended"), [("deleted", self.now)])

    def test_a_meeting_that_nobody_was_told_of_is_not_told_either(self):
        self.without(2)
        self.assertEqual(self.rows("meeting", "client", "how", "tries", "began", "ended"),
                         [(self.meeting()["id"], self.client.id, "deleted", 0, None, self.now)])
        self.assertEqual(self.stretches(), [("deleted", BEGAN, BEGAN + 6 * P)])
        self.assertIsNone(self.given())

    def goes_on_after_it(self):
        """The third file is deleted when four are there, and the meeting goes on."""
        self.now = BEGAN + 4 * P
        self.say(3, said(100))
        self.without(2)
        self.assertEqual(self.rows("how", "last"), [("deleted", self.now)])
        self.now = LATER + 3600
        self.watch.once()
        self.assertIsNone(self.given(), "what was said before the deletion is part of the rest")
        self.say(4, said(99))
        self.assertIsNone(self.given())
        self.say(4, said(100))
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"]), (self.meeting()["id"], None),
                         "there is no record that the person knows of")

    def test_what_is_said_afterward_can_still_bring_the_message_about_the_whole_meeting(self):
        self.goes_on_after_it()

    def test_so_it_can_where_the_meeting_had_been_handed_out(self):
        self.given()
        self.goes_on_after_it()

    def test_a_message_that_was_sent_keeps_the_stretch_that_is_left_of_it(self):
        self.given()
        self.record(self.wording())
        kept = self.rows("ended", "tries", "record")
        self.now += 60
        self.without(2)
        self.assertEqual(self.stretches(), [("written", FIRST, self.last)])
        self.without(0)
        self.assertEqual(self.met(), [(0, 6)])
        self.assertEqual(self.stretches(), [("written", FIRST, self.last)])
        self.without(1)
        self.assertEqual(self.met(), [(2, 6)])
        self.assertEqual(self.stretches(), [("written", BEGAN + 2 * P, self.last)])
        self.assertEqual(self.rows("ended", "tries", "record"), kept)
        self.assertIsNone(self.given())

    def test_a_message_of_which_nothing_is_left_still_counts(self):
        """The rest has another identifier. The second message comes by its own rule."""
        self.say(2)
        self.given()
        self.record(self.wording())
        self.say(4, turn(1, 50, TEN, "me"), said(99, start=60))
        self.without(0, 1, 2)
        self.assertEqual(self.met(), [(2, 6)])
        self.assertEqual(self.stretches(), [("written", BEGAN + 2 * P, BEGAN + 2 * P + 1)])
        self.assertIsNone(self.given())
        self.say(4, turn(1, 50, TEN, "me"), said(100, start=60))
        self.assertIsNotNone(self.given())

    def test_a_message_about_what_is_deleted_at_the_end_ends_where_the_rest_does(self):
        self.say(5, turn(5, 60, "Goodbye."))
        self.given()
        self.record(self.wording())
        self.without(3, 4, 5)
        self.assertEqual(self.met(), [(0, 4)])
        self.assertEqual(self.stretches(), [("written", FIRST, BEGAN + 4 * P)])

    def test_a_message_about_the_end_alone_still_counts_where_the_end_is_deleted(self):
        """The meeting turned out to begin earlier after that message."""
        with self.store.transaction() as db:
            db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, how) "
                       "VALUES ('acme', ?, 'x', ?, ?, 1, 'written')",
                       (self.client.id, BEGAN + 4 * P + 5, BEGAN + 4 * P + 60))
        self.without(3, 4, 5)
        self.assertEqual(self.met(), [(0, 4)])
        self.assertEqual(self.stretches(), [("written", BEGAN + 4 * P - 1, BEGAN + 4 * P)])

    def test_two_messages_stay_two(self):
        self.goes_on()
        self.given()
        self.record(self.wording())
        self.say(4, said(100))
        self.goes_on(0)
        self.given()
        self.without(2)
        self.assertEqual(self.stretches(), [("written", FIRST, self.last),
                                            ("deleted", FIRST, BEGAN + 6 * P)])
        self.say(5, said(1000))
        self.assertIsNone(self.given())

    def test_where_the_rest_is_two_meetings_neither_is_told(self):
        self.say(4, turn(1, 50, TEN, "me"))
        self.without(2, 3)
        self.assertEqual(self.met(), [(0, 3), (3, 6)])
        self.assertEqual(self.stretches(), [("deleted", BEGAN, BEGAN + 3 * P),
                                            ("deleted", BEGAN + 3 * P, BEGAN + 6 * P)])
        self.assertIsNone(self.given())

    def test_the_handout_of_both_ends_for_both(self):
        self.say(4, turn(1, 50, TEN, "me"))
        self.given()
        self.without(2, 3)
        self.assertEqual(self.met(), [(0, 3), (3, 6)])
        self.assertEqual(self.stretches(), [("deleted", FIRST, BEGAN + 6 * P)])
        self.assertIsNone(self.given())

    def test_the_half_that_the_message_did_not_cover_is_not_told_either(self):
        self.goes_on()
        self.given()
        self.record(self.wording())
        self.goes_on(0)
        self.say(4, turn(1, 50, TEN, "me"))
        self.without(2, 3)
        self.assertEqual(self.stretches(), [("written", FIRST, self.last),
                                            ("deleted", BEGAN + 3 * P, BEGAN + 6 * P)])
        self.assertIsNone(self.given())

    def test_the_server_can_be_behind_the_clock_of_the_computer(self):
        self.now = BEGAN - 30
        with mock.patch.object(self.deletions, "clock", lambda: LATER):
            self.without(2)
        self.assertEqual(self.stretches(), [("deleted", BEGAN, BEGAN + 1)])


class WhatIsGone(Deleting):
    def test_a_deletion_leaves_no_handout_of_a_meeting_that_is_gone(self):
        """Whatever became of it."""
        for how in ("written", "given_up", "deleted", "gone", None):
            with self.store.transaction() as db:
                db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, how) "
                           "VALUES ('acme', ?, 'x', ?, ?, 1, ?)",
                           (self.client.id, FIRST, LAST, how))
        self.without(0, 1, 2, 3, 4, 5)
        self.assertEqual((self.met(), self.rows()), ([], []))

    def test_of_a_meeting_that_is_left_those_go_that_count_as_no_message(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, how) "
                       "VALUES ('acme', ?, 'x', ?, ?, 1, 'gone')", (self.client.id, FIRST, LAST))
        self.without(2)
        self.assertEqual(self.stretches(), [("deleted", BEGAN, BEGAN + 6 * P)])

    def test_what_is_said_after_a_meeting_was_deleted_is_a_meeting_of_its_own(self):
        """Everything that was there of it went while it went on."""
        self.given()
        self.without(0, 1, 2, 3, 4, 5)
        self.assertIsNotNone(self.one_more(20))
        self.assertIsNotNone(self.given())

    def test_the_handouts_of_other_meetings_are_left_alone(self):
        """The next meeting begins where this one ends, and another computer was in the same
        call."""
        end, other = BEGAN + 6 * P, self.paired("desktop").id
        with self.store.transaction() as db:
            for client, first, last in ((self.client.id, end, end + 60),
                                        (self.client.id, BEGAN - 60, BEGAN),
                                        (other, FIRST, LAST)):
                db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, how) "
                           "VALUES ('acme', ?, 'x', ?, ?, 1, 'written')", (client, first, last))
        before = self.rows()
        self.without(2)
        self.assertEqual(self.rows()[:3], before)
        self.without(0, 1, 2, 3, 4, 5)
        self.assertEqual(self.rows(), before)

    def test_a_deletion_that_reaches_into_no_meeting_changes_no_handout(self):
        self.given()
        before = self.rows()
        self.delete(T0 + 10, T0 + P + 10)
        self.assertEqual(self.rows(), before)


class ARecordThatWasBeingWritten(Deleting):
    STRETCH = BEGAN + 2 * P + 10, BEGAN + 2 * P + 20

    def said(self, answer):
        """What an answer says of records that were being written, None where it says nothing."""
        return answer.get("being_written")

    def test_a_deletion_says_that_a_message_may_still_arrive(self):
        """The plan and the answer, each with the stretch of the words that were handed out."""
        self.given()
        written = words(FIRST, self.last)["being_written"]
        self.assertEqual(self.said(self.plan(*self.STRETCH)), written)
        self.assertEqual(self.rows("how"), [(None,)], "a look changes nothing")
        self.assertEqual(self.said(self.delete(*self.STRETCH)), written)
        self.assertIsNone(self.said(self.delete(*self.STRETCH)))

    def test_a_recorded_computer_is_told_it_with_the_first_answer(self):
        self.given()
        answer = self.asks(self.client, *self.STRETCH, request="0" * 32)
        self.assertEqual(self.said(answer), words(FIRST, self.last)["being_written"])
        again = self.asks(self.client, *self.STRETCH, request="0" * 32)
        self.assertEqual((again["number"], self.said(again)), (answer["number"], None))

    def test_nothing_is_said_where_nobody_was_handed_it(self):
        self.assertIsNone(self.said(self.plan(*self.STRETCH)))
        self.assertIsNone(self.said(self.without(2)))

    def test_nothing_is_said_of_a_try_that_is_over(self):
        self.given()
        self.now += records.TRY_SECONDS - 1
        self.assertIsNotNone(self.said(self.plan(*self.STRETCH)))
        self.now += 1
        self.assertIsNone(self.said(self.without(2)))

    def test_nothing_is_said_of_a_record_that_is_there(self):
        self.given()
        self.record(self.wording())
        self.assertIsNone(self.said(self.without(2)))

    def test_nothing_is_said_of_a_record_that_is_kept(self):
        """What went was said after its words. So the record is taken, and its message tells of
        nothing that is gone."""
        self.goes_on()
        self.given()
        read = self.wording()
        self.say(4, turn(1, 299, "One more secret."))
        self.assertIsNone(self.said(self.without(4)))
        self.record(read)
        self.assertEqual(self.rows("how"), [("deleted",)])

    def test_nor_where_nobody_spoke_in_what_went(self):
        self.say(4, turn(1, 50, "Goodbye."))
        self.given()
        read = self.wording()
        self.assertIsNone(self.said(self.without(3)))
        self.record(read)

    def test_it_is_said_where_the_rest_is_another_meeting(self):
        """No word of the record is gone. But the meeting that it names is."""
        self.say(0)
        self.say(1)
        self.say(2, turn(1, 60, TEN, "me"))
        self.given()
        self.assertEqual(self.said(self.without(0, 1)),
                         words(BEGAN + 2 * P + 1, BEGAN + 2 * P + 60)["being_written"])
        self.assertEqual(self.met(), [(1, 6)])

    def test_it_is_said_where_the_meeting_falls_into_two(self):
        """The two recordings that went held no word, and the first of the two has not all the words
        that were handed out."""
        self.say(2)
        self.say(4, turn(1, 50, "And then this."))
        self.given()
        self.assertIsNotNone(self.said(self.without(2, 3)))
        self.assertEqual(self.met(), [(0, 3), (3, 6)])

    def test_a_recording_of_the_same_name_on_another_computer_is_another_one(self):
        """This computer's had ended before the stretch, and that of the other one goes."""
        self.one_more(4, self.paired("desktop"))
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET ended = ? WHERE client = ? AND start = ?",
                       (BEGAN + 2 * P + 100, self.client.id, BEGAN + 2 * P))
        while self.given() != self.meeting()["id"]:
            self.now += records.TRY_SECONDS
        self.assertIsNone(self.said(self.delete(BEGAN + 2 * P + 200, BEGAN + 3 * P + 10)))

    def test_a_record_that_the_owner_keeps_the_others_of_is_not_kept(self):
        self.given()
        read = self.wording()
        self.assertIsNotNone(self.said(self.without(2, keep_notes=True)))
        self.record(read, 409)

    def test_it_is_named_by_the_time_of_its_call(self):
        self.given()
        self.store.calls.note(self.client.id, {"since": BEGAN + 4, "ended": BEGAN + 5 * P - 20})
        self.assertEqual(self.said(self.without(2)),
                         words(BEGAN + 4, BEGAN + 5 * P)["being_written"])

    def test_more_would_go_says_it_too(self):
        self.given()
        status, answer = self.ask("POST", "/v1/owner/jobs/acme/deletions", TOKEN, {
            "from": BEGAN + 2 * P, "to": BEGAN + 2 * P + 9,
            "within": {"from": BEGAN + 2 * P + 5, "to": BEGAN + 2 * P + 6}})
        self.assertEqual((status, answer["error"], self.said(answer)),
                         (409, "changed", words(FIRST, self.last)["being_written"]))


class WhatIsPrinted(unittest.TestCase):

    ANSWER = {"removed": {"from": T0, "to": T0 + P}, "recordings": 1, "bytes": 0, "meetings": 1,
              "notes": 0, "statements": 0, "work": 0, "unfinished": 0,
              "plan": {"work": {"pieces": [], "minutes": 0, "sentences": []}},
              **words(T0 + 60, T0 + 1200)}

    def test_the_one_at_the_server_says_it_behind_what_it_deleted(self):
        by = clock.by_zone("acme", "UTC")
        said = cli._deleted(self.ANSWER, by)
        self.assertTrue(said.startswith("Deleted: 1 recording"), said)
        self.assertTrue(said.endswith(
            ". A record of the meeting of 2026-03-14 10:16 to 10:35 was being written. It is not "
            "kept, but its message may still arrive."), said)

    def test_the_one_at_a_recorded_computer_says_it_as_well(self):
        when = [client_cli.describe.moment(at, T0) for at in (T0 + 60, T0 + 1200)]
        said = client_cli._what_went_there(self.ANSWER, T0)
        self.assertTrue(said.startswith("Deleted on the server: 1 recording"), said)
        self.assertTrue(said.endswith(
            f". A record of the meeting of {when[0]} to {when[1]} was being written. It is not "
            "kept, but its message may still arrive."), said)

    def test_an_answer_without_it_has_no_such_sentence(self):
        """Also that of a server from before there were handouts."""
        answer = {**self.ANSWER}
        del answer["being_written"]
        for said in (cli._deleted(answer, clock.by_zone("acme", "UTC")),
                     client_cli._what_went_there(answer, T0)):
            self.assertNotIn("being written", said)


class AtARecordedComputer(Deletes):
    def test_the_command_says_it_after_what_was_deleted(self):
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        _, start = ring.parse_name(self.within[0])
        self.server.counts.update(words(start + 60, start + 200), notes=0)
        status, out, _err = self.delete("--last", "10m")
        self.assertEqual(status, 0)
        [line] = [one for one in out.splitlines() if one.startswith("Deleted on the server: ")]
        self.assertTrue(line.endswith(
            f". A record of the meeting of {self.at(start + 60)} to {self.at(start + 200)} was "
            "being written. It is not kept, but its message may still arrive."), line)


class ThePlanAtTheServer(CommandCase):
    def test_the_plan_says_it_before_the_question(self):
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        for file in self.store.segments("acme", BEGAN, BEGAN + 6 * P):
            self.assertTrue(self.store.heard.write(file, {
                "turns": [turn(10, 20, TEN, "me")], "seconds": 300.0, "engine": "command",
                "model": None, "language": "en"}))
        self.assertIsNotNone(self.store.records.next("acme")["meeting"])
        status, out, err = self.deletes(*self.stretch(BEGAN + P + 10, BEGAN + P + 20), "--yes")
        self.assertEqual((status, err), (0, ""))
        first, last = BEGAN + 10, BEGAN + 5 * P + 20
        lines = counted(out).splitlines()
        self.assertIn(f"A record of the meeting of {span(first, last, True, '%H:%M')} was being "
                      "written. It is not kept, but its message may still arrive.", lines)
        self.assertTrue(lines[-1].endswith(
            f" A record of the meeting of {span(first, last, form='%H:%M')} was being written. It "
            "is not kept, but its message may still arrive."), lines[-1])


if __name__ == "__main__":
    unittest.main()
