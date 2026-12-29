"""That a meeting was read for statements, and which meetings the daily pass is to read
(`jobos.server.statements.Statements.marked`)."""

import unittest
from unittest import mock

from jobos.server import meetings
from jobos.server.statements import AGAIN_SECONDS, READ_MEETINGS, READ_SECONDS
from tests.statements_case import CREW, NEVER, P, PILOT, SAID, T0, Case

HOUR = 3600


class ReadingsCase(Case):
    def setUp(self):
        super().setUp()
        self.now = T0 - HOUR
        self.turn(True)
        self.now = T0 + 6 * HOUR

    def turn(self, on: bool) -> None:
        """Set whether the daily pass reads the job's meetings for statements."""
        self.store.job_settings.change("acme", {"read_meetings": on}, "command")

    def recorded(self, meeting: dict) -> None:
        """Have the record of a meeting written from its transcript, as the pass does it first."""
        self.store.notes.write("acme", {
            "kind": "meeting", "title": "The pilot", "text": "What was said.",
            "meeting": meeting["id"], "input": meeting["sound"]})

    def marks(self, *of) -> list[tuple[str, bool]]:
        """What the list of the job's meetings says of each: its `statements` and `to_read`."""
        listed = self.store.notes.marked("acme", meetings.listed(self.store, "acme", *of))
        return [(one["statements"], one["to_read"])
                for one in self.store.statements.marked("acme", listed)]


class WhatWasRead(ReadingsCase):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.recorded(self.meeting)

    def test_a_meeting_is_read_once_somebody_says_that_it_was_read_whole(self):
        self.assertEqual(self.marks(), [("none", True)])
        self.quoted(self.meeting, PILOT)
        self.assertEqual(self.marks(), [("none", True)], "that was a part of it")
        self.quoted(self.meeting, PILOT, whole=True)
        self.assertEqual(self.marks(), [("read", False)], "also where all of it was there")
        self.assertEqual(self.rows("statement_readings"), [{
            "job": "acme", "client": self.client.id, "first": self.meeting["start"],
            "last": self.meeting["end"], "wording": self.its_wording(self.meeting),
            "at": self.now, "refused": 0}])

    def test_an_empty_reading_counts_as_read(self):
        for writer in ("chat", "pass"):
            more = {} if writer == "pass" else {"whole": True}      # which every one of these is
            self.assertEqual(self.quoted(self.meeting, writer=writer, **more), [])
            self.assertEqual(self.marks(), [("read", False)])
            with self.store.transaction() as db:
                db.execute("DELETE FROM statement_readings")

    def test_words_that_were_made_again_were_read_as_others(self):
        self.quoted(self.meeting, PILOT, writer="pass")
        self.now += 60
        self.transcript(self.meeting["id"], SAID[1:])
        self.assertEqual(self.marks(), [("older", False)])
        self.store.mark_meeting("acme", self.meeting["id"], "waiting")
        self.assertEqual(self.marks(), [("older", False)])
        self.transcript(self.meeting["id"], SAID[2:])
        self.quoted(self.meeting, CREW, whole=True)
        self.assertEqual(self.marks(), [("read", False)])

    def test_a_reading_with_some_refused_is_a_reading_and_one_with_all_refused_is_tried_once_more(
            self):
        self.assertEqual(AGAIN_SECONDS, 12 * HOUR)
        first = self.now
        self.quoted(self.meeting, NEVER, NEVER, writer="pass")
        self.assertEqual(self.marks(), [("refused", False)])
        for later, days, read in ((AGAIN_SECONDS, 1, False), (AGAIN_SECONDS + 1, 1, True)):
            self.now = first + later
            with self.subTest(later=later):
                self.assertEqual(self.marks(), [("refused", read)])
                self.assertEqual([row["refused"] for row in self.rows("statement_readings")],
                                 [days])
            if not read:
                self.quoted(self.meeting, NEVER, writer="pass")
        self.quoted(self.meeting, NEVER, writer="pass")
        [reading] = self.rows("statement_readings")
        self.assertEqual((reading["refused"], reading["at"]), (2, self.now))
        self.now += 30 * 24 * HOUR
        self.assertEqual(self.marks(), [("refused", False)], "it was tried on two days")
        self.quoted(self.meeting, NEVER, PILOT, whole=True)
        self.assertEqual(self.marks(), [("read", False)])
        self.now += 30 * 24 * HOUR
        self.quoted(self.meeting, NEVER, whole=True)
        self.assertEqual(self.marks(), [("read", False)], "it stays read")

    def test_two_wordings_that_were_refused_are_two_days(self):
        self.quoted(self.meeting, NEVER, writer="pass")
        self.now += AGAIN_SECONDS + 1
        self.transcript(self.meeting["id"], SAID[1:])
        self.assertEqual(self.marks(), [("refused", True)])
        self.quoted(self.meeting, NEVER, writer="pass")
        self.now += AGAIN_SECONDS + 1
        self.assertEqual(self.marks(), [("refused", False)])
        self.transcript(self.meeting["id"], SAID)
        self.quoted(self.meeting, PILOT, whole=True)
        self.transcript(self.meeting["id"], SAID[1:])
        self.assertEqual(self.marks(), [("older", False)], "one of them was read")

    def test_a_reading_is_of_the_meeting_of_its_computer_at_its_time(self):
        """The identifier of the meeting is not asked, and neither is a meeting beside it."""
        other = self.met(client=self.paired("tower"))
        self.recorded(other)
        self.quoted(self.meeting, PILOT, whole=True)
        by_client = {one["client"]: one["statements"] for one in self.store.statements.marked(
            "acme", self.store.notes.marked("acme", meetings.listed(self.store, "acme")))}
        self.assertEqual(by_client, {self.client.id: "read", other["client"]: "none"})
        start, end = self.meeting["start"], self.meeting["end"]
        for begins, ends, state in ((start + P, end + P, "read"), (end - 1, end + P, "read"),
                                    (end, end + P, "none"), (start - P, start + 1, "read"),
                                    (start - P, start, "none")):
            shown = {"id": "x", "client": self.client.id, "start": begins, "end": ends,
                     "wording": self.its_wording(self.meeting), "record": "current"}
            with self.subTest(begins=begins - start, ends=ends - start):
                [marked] = self.store.statements.marked("acme", [shown])
                self.assertEqual(marked["statements"], state)
                self.assertEqual({key: marked[key] for key in shown}, shown)
        self.assertEqual(self.store.statements.marked("globex", [shown])[0]["statements"], "none")

    def test_a_meeting_finds_its_readings_among_many_also_one_that_began_long_before_it(self):
        """A meeting that was read as one of three days can be several by now."""
        day, tower = 24 * HOUR, self.paired("tower").id
        rows = [(self.client.id, 0, 3 * day + 60, "long"), (tower, 4 * day, 4 * day + HOUR, "4"),
                *((self.client.id, number * day, number * day + HOUR, f"{number}")
                  for number in (6, 5, 2, 1))]
        with self.store.transaction() as db:
            for client, first, last, wording in rows:
                db.execute("INSERT INTO statement_readings VALUES ('acme', ?, ?, ?, ?, 0, 0)",
                           (client, first, last, wording))
        found = [{"id": f"m{number}", "client": self.client.id, "start": number * day,
                  "end": number * day + 60, "wording": f"{number}", "record": "current"}
                 for number in range(8)]
        after = {**found[3], "id": "after", "start": 3 * day + 60, "end": 3 * day + 120}
        marked = self.store.statements.marked("acme", [
            *reversed(found), after, {**found[4], "id": "tower", "client": tower},
            {**found[4], "id": "tower, heard again", "client": tower, "wording": "new"},
            {**found[7], "id": "words of m1", "wording": "1"},
            {**found[5], "id": "words of m6", "wording": "6"}])
        self.assertEqual([(one["id"], one["statements"]) for one in marked], [
            ("m7", "none"), ("m6", "read"), ("m5", "read"), ("m4", "none"), ("m3", "older"),
            ("m2", "read"), ("m1", "read"), ("m0", "older"), ("after", "none"),
            ("tower", "read"), ("tower, heard again", "older"), ("words of m1", "none"),
            ("words of m6", "older")], "in the order in which they came")


class WhichAreToBeRead(ReadingsCase):
    def listed(self, *lengths: int, **more) -> list[dict]:
        """Meetings of these lengths in seconds, one a day, as the list of them has them."""
        return [{"id": f"m{number}", "client": self.client.id, "start": T0 + number * 24 * HOUR,
                 "end": T0 + number * 24 * HOUR + length, "wording": f"{number}",
                 "record": "current", **more} for number, length in enumerate(lengths)]

    def to_read(self, *lengths: int, **more) -> list[int]:
        """The numbers of those of them that the pass is to read."""
        marked = self.store.statements.marked("acme", self.listed(*lengths, **more))
        return [number for number, one in enumerate(marked) if one["to_read"]]

    def test_which_meetings_are_to_be_read(self):
        """Each condition by itself: the setting, when it was turned on, the transcript and the
        record of the meeting."""
        self.assertEqual(self.to_read(HOUR), [0])
        for more in ({"wording": None}, {"record": "none"}, {"record": "older"}):
            with self.subTest(more=more):
                self.assertEqual(self.to_read(HOUR, **more), [])
        self.turn(False)
        self.assertEqual(self.to_read(HOUR), [])
        for turned, wanted in ((T0 - 1, [0]), (T0, [])):
            self.now = turned
            self.turn(True)
            with self.subTest(turned=turned - T0):
                self.assertEqual(self.to_read(HOUR), wanted)
            self.now -= HOUR
            self.turn(False)
            self.assertEqual(self.to_read(HOUR), [], "it was turned off before the meeting began")
        self.turn(None)
        self.assertEqual(self.to_read(HOUR), [])

    def test_words_are_looked_up_of_a_meeting_alone_that_was_going_on_when_it_was_turned_on(self):
        """Every other one lies whole before that moment or whole after it, and the list of the
        meetings is asked for often."""
        self.now = T0 + 2 * 24 * HOUR + 60
        self.turn(False)
        self.turn(True)
        for more, wanted in (({}, ["m2"]), ({"record": "none"}, []), ({"wording": None}, [])):
            with self.subTest(more=more), \
                    mock.patch.object(self.store.heard, "transcript", return_value=None) as asked:
                self.to_read(*[HOUR] * 5, **more)
                self.assertEqual([call.args[0]["id"] for call in asked.call_args_list], wanted)

    def test_no_more_are_read_in_one_run_than_two_hours_and_eight_meetings(self):
        minute = 60
        self.assertEqual((READ_SECONDS, READ_MEETINGS), (120 * minute, 8))
        self.assertEqual(self.to_read(3 * HOUR), [], "it would end no run")
        self.assertEqual(self.to_read(2 * HOUR), [0])
        self.assertEqual(self.to_read(2 * HOUR + 1), [])
        self.assertEqual(self.to_read(3 * HOUR, 20 * minute, 90 * minute, 30 * minute), [1, 3])
        self.assertEqual(self.to_read(70 * minute, 20 * minute, 30 * minute), [0, 1, 2])
        self.assertEqual(self.to_read(*[10 * minute] * 5, 5 * minute, *[10 * minute] * 3),
                         [0, 1, 2, 3, 4, 5, 6, 7], "nine wait, and the ninth goes last")
        self.assertEqual(self.to_read(*[10 * minute] * 8, 5 * minute), [0, 1, 2, 3, 4, 5, 6, 8])

    def test_one_that_may_still_be_going_on_is_not_read(self):
        meeting = self.met()
        self.recorded(meeting)
        self.assertEqual(self.marks(), [("none", True)])
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1")
        self.assertEqual(self.marks(None, None, None, True), [("none", False)])


class FromItsFirstWords(ReadingsCase):
    """A meeting begins with a quiet period, which can hold the moment at which the setting was
    turned on. Then its first words decide whether it is read."""

    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.recorded(self.meeting)
        self.start, self.end = self.meeting["start"], self.meeting["end"]

    def read(self, turned: float) -> bool:
        """Whether the pass is to read the meeting where the setting was turned on so many seconds
        after its start."""
        now, self.now = self.now, self.start + turned
        self.turn(False)
        self.turn(True)
        self.now = now
        [(state, to_read)] = self.marks()
        self.assertEqual(state, "none")
        return to_read

    def test_a_meeting_is_read_whose_first_words_were_said_after_it_was_turned_on(self):
        first, long = SAID[0][0], self.end - self.start
        for turned, wanted in ((-1, True), (0, True), (first - 1, True), (first, False),
                               (first + 1, False), (SAID[1][0], False), (long - 1, False),
                               (long, False), (long + P, False)):
            with self.subTest(turned=turned):
                self.assertIs(self.read(turned), wanted)

    def test_what_was_said_first_is_what_the_transcript_has_now(self):
        """A recording can come late, or be heard anew."""
        self.assertIs(self.read(80), False)
        self.transcript(self.meeting["id"], SAID[1:])
        self.assertIs(self.read(80), True)
        self.transcript(self.meeting["id"], SAID)
        self.assertIs(self.read(80), False)

    def test_the_start_decides_where_nobody_said_a_word(self):
        self.transcript(self.meeting["id"], ())
        self.assertIsNotNone(self.its_wording(self.meeting))
        self.assertEqual([self.read(turned) for turned in (-1, 0, 80)], [True, False, False])

    def test_the_start_decides_of_a_transcript_that_was_made_as_a_whole(self):
        """Its times run late, and an earlier JobOS made it, which had no such setting."""
        self.made_whole(self.meeting)
        self.assertEqual([self.read(turned) for turned in (-1, 0, 60)], [True, False, False])


if __name__ == "__main__":
    unittest.main()
