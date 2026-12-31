"""The records of meetings and of days as the server gives them to its page: the title of one beside
its meeting, and the one address that gives a record whole. A page key opens that address and no
other note of the job. What the page makes of them is in `tests/test_page_records_browser.py`."""

import json
import unittest

from tests.test_fast_records_note import Recorded
from tests.test_fast_records_words import TOKEN
from tests.test_fast_words_transcript import turn
from tests.test_server_notes_api import (DAY, LATER_INPUT, NOTES, T0, AddressCase, brief, day,
                                         document, fact)

RECORD = "/v1/owner/jobs/acme/record"


class Titles(AddressCase):
    """The title of a record stands with its meeting, so a list of twenty takes one request."""

    def titles(self, job="acme"):
        """What the list has for the title of each meeting. Each of them alone says the same."""
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/meetings")
        self.assertEqual(status, 200, answer)
        for meeting in answer["meetings"]:
            alone = self.ask("GET", f"/v1/owner/jobs/{job}/meetings/{meeting['id']}")[1]["meeting"]
            self.assertEqual(alone, meeting)
        return [meeting.get("title", "no title") for meeting in answer["meetings"]]

    def test_a_meeting_has_the_title_of_its_record_and_one_without_has_none(self):
        first, second = (self.meeting(start=T0 + number * 3600) for number in range(2))
        self.assertEqual(self.titles(), ["no title"] * 2)
        note = self.written(self.of_meeting(second, title="Weekly <b>planning</b>"))
        self.written(day())
        self.assertEqual(self.titles(), ["no title", "Weekly <b>planning</b>"])
        self.assertEqual(self.meeting(start=T0 + 3600, sound=LATER_INPUT), second)
        self.assertEqual(self.titles(), ["no title", "Weekly <b>planning</b>"],
                         "an older record is one, too")
        self.assertEqual(self.ask("POST", f"{NOTES}/{note['id']}/remove")[0], 200)
        self.assertEqual(self.titles(), ["no title"] * 2)

    def test_it_is_the_title_of_the_jobs_own_record(self):
        identifier = self.meeting()
        self.assertEqual(self.meeting(self.other), identifier, "one identifier in both jobs")
        self.written(self.of_meeting(identifier, title="Rockets"), job="globex")
        self.assertEqual((self.titles(), self.titles("globex")), (["no title"], ["Rockets"]))

    def test_a_title_that_a_meeting_has_already_goes_first(self):
        identifier = self.meeting()
        self.written(self.of_meeting(identifier))
        for own, given in (("Told", "Told"), (None, "Weekly planning"), ("", "Weekly planning")):
            [meeting] = self.store.notes.marked("acme", [
                {"id": identifier, "input": LATER_INPUT, "title": own}])
            self.assertEqual(meeting["title"], given, repr(own))
        [meeting] = self.store.notes.marked("acme", [{"id": "another", "title": None}])
        self.assertEqual(meeting, {"id": "another", "title": None, "record": "none", "note": None})


class Record(AddressCase):
    """What a page key is given at the address of a record."""

    def setUp(self):
        super().setUp()
        self.key = self.page_key()

    def record(self, query, job="acme"):
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/record?{query}", token=self.key)
        self.assertEqual((status, set(answer)), (200, {"record"}), answer)
        return answer["record"]

    def test_the_record_of_a_meeting_comes_whole_with_when_and_by_whom_it_was_written(self):
        identifier = self.meeting()
        text = "Decided:\n- the shelves\n\n" + "x" * 5000
        self.written(self.of_meeting(identifier, "A first text."))
        self.clock.now += 600
        note = self.written(self.of_meeting(identifier, text))
        self.assertEqual(self.record(f"meeting={identifier}"),
                         {**note, "by": "agent", "older": False})
        self.assertEqual((note["title"], note["text"], note["created"], note["changed"]),
                         ("Weekly planning", text, T0, T0 + 600))

    def test_it_says_whether_the_meeting_has_other_words_since(self):
        identifier = self.meeting()
        self.written(self.of_meeting(identifier))
        self.assertIs(self.record(f"meeting={identifier}")["older"], False)
        self.assertEqual(self.meeting(sound=LATER_INPUT), identifier)
        self.assertIs(self.record(f"meeting={identifier}")["older"], True)
        self.written(self.of_meeting(identifier, input=LATER_INPUT))
        self.assertIs(self.record(f"meeting={identifier}")["older"], False)
        # The owner can keep a record beyond its meeting, which has no words then.
        self.store.set_meetings("acme", self.laptop.id, 0, [])
        self.assertIs(self.record(f"meeting={identifier}")["older"], False)

    def test_the_record_of_a_day_comes_in_the_same_way(self):
        note = self.written(day())
        self.assertEqual(self.record(f"day={DAY}"), {**note, "by": "agent", "older": False})

    def test_where_there_is_none_it_is_null(self):
        identifier = self.meeting()
        self.assertEqual(self.meeting(self.other), identifier, "one identifier in both jobs")
        self.written(self.of_meeting(identifier), job="globex")
        self.written(day(), job="globex")
        self.written(day(day="2026-03-15"))
        for query in (f"meeting={identifier}", "meeting=20260101T0000-none", f"day={DAY}"):
            self.assertIsNone(self.record(query), query)
        self.assertEqual(self.record(f"day={DAY}", "globex")["title"], "A day of deliveries")

    def test_one_that_is_removed_is_gone_with_the_next_answer(self):
        identifier = self.meeting()
        for note, query in ((self.of_meeting(identifier), f"meeting={identifier}"),
                            (day(), f"day={DAY}")):
            written = self.written(note)
            self.assertEqual(self.record(query)["id"], written["id"])
            self.assertEqual(self.ask("POST", f"{NOTES}/{written['id']}/remove")[0], 200)
            self.assertIsNone(self.record(query), query)

    def test_a_question_that_names_not_one_meeting_or_one_day_is_refused(self):
        self.written(brief())
        for query in ("", "meeting=1&day=" + DAY, "kind=brief", "words=anvils"):
            self.assertIn("meeting", self.refused((400, "bad_query"), "GET", f"{RECORD}?{query}",
                                                  token=self.key))
        for wrong in ("2026-02-30", "today", "20260314", ""):
            self.assertIn("YYYY-MM-DD", self.refused(
                (400, "bad_query"), "GET", f"{RECORD}?day={wrong}", token=self.key))
        self.refused((404, "no_job"), "GET", f"/v1/owner/jobs/another/record?day={DAY}",
                     token=self.key)

    def test_no_other_note_is_given_there_and_none_at_all_at_the_notes_addresses(self):
        notes = [self.written(note) for note in (brief(), fact(), document())]
        for note in notes:
            for query in (f"meeting={note['id']}", "meeting=", "meeting=None"):
                self.assertIsNone(self.record(query), query)
            self.refused((403, "page_reads"), "GET", f"{NOTES}/{note['id']}", token=self.key)
        record = self.written(day())
        self.refused((403, "page_reads"), "GET", f"{NOTES}/{record['id']}", token=self.key)
        self.refused((403, "page_reads"), "GET", f"{NOTES}?day={DAY}", token=self.key)

    def test_nothing_is_written_there_and_nobody_else_reads_there(self):
        self.written(day())
        self.refused((403, "page_reads"), "POST", RECORD, day(), token=self.key)
        for token in (None, "another", self.laptop_token):
            status, answer = self.ask("GET", f"{RECORD}?day={DAY}", token=token)
            self.assertEqual((status, "record" in answer), (401, False), json.dumps(answer))
        self.assertEqual(self.ask("GET", f"{RECORD}?day={DAY}")[1]["record"]["day"], DAY,
                         "the owner does")


class WhileAMeetingMayGoOn(Recorded):
    """A record that comes by itself is written from the words so far, minutes before its meeting
    counts as over."""

    def older(self):
        status, answer = self.ask("GET", f"{RECORD}?meeting={self.meeting()['id']}", TOKEN)
        self.assertEqual(status, 200, answer)
        return answer["record"]["older"]

    def test_it_is_older_once_more_was_said_and_not_because_the_meeting_may_go_on(self):
        self.goes_on()
        self.record(self.wording())
        self.assertFalse(self.older(), "it has every word that is there")
        self.say(2, turn(1, 2, "Yes."))
        self.assertTrue(self.older())
        self.record(self.wording(), 200)
        self.assertFalse(self.older())
        self.goes_on(0)
        self.assertFalse(self.older(), "the end of a meeting adds no word")


if __name__ == "__main__":
    unittest.main()
