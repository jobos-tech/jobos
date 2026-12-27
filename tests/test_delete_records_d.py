"""An agent's record of a meeting is taken only while the transcript that it was written from is in
force. What an agent has read before a deletion and writes down afterward is refused."""

import contextlib
import unittest
from unittest import mock

from jobos.server.notes import NotesError
from tests.care_records_case import P, T0, Case

OTHER = "9a" * 32
"""The sound of another state of a meeting than the one it is in."""

SENTENCE = ("the transcript of the meeting {} was made anew or is being made anew since this "
            "record was written from it; read the transcript again and write the record from that")


class Records(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.recordings = self.day(self.client, T0, "qqqqLLLLLLqqqq")
        self.watch.once()
        self.assertEqual(self.meetings(), [(3, 11, "waiting")])
        self.transcribed(self.now_is())

    def now_is(self) -> dict:
        """The meeting as the records have it."""
        [meeting] = self.store.meetings("acme")
        return meeting

    def record(self, sound: str, title: str = "The plan") -> dict:
        """The agent writes its record of the meeting, from the transcript of this sound."""
        return self.store.notes.write("acme", {
            "kind": "meeting", "title": title, "text": "What was said.",
            "meeting": self.now_is()["id"], "input": sound})[0]

    def records(self) -> list[dict]:
        return self.store.notes.listed("acme", kind="meeting")[0]

    def is_stale(self, sound: str) -> None:
        """That a record from the transcript of this sound is refused and changes nothing."""
        before = self.records()
        self.now += 60
        with self.assertRaises(NotesError) as refused:
            self.record(sound, "Written too late")
        self.assertEqual((refused.exception.code, str(refused.exception)),
                         ("stale", SENTENCE.format(self.now_is()["id"])))
        self.assertEqual(self.records(), before)


class ARecordOfAMeeting(Records):
    def test_it_is_taken_where_the_transcript_that_it_names_is_ready_and_nowhere_else(self):
        meeting = self.now_is()
        for state in ("waiting", "running", "failed"):
            for sound in (meeting["sound"], OTHER):
                with self.subTest(state=state, right=sound != OTHER):
                    self.assertTrue(self.store.mark_meeting("acme", meeting["id"], state, "why"))
                    self.is_stale(sound)
        self.assertTrue(self.store.mark_meeting("acme", meeting["id"], "ready"))
        self.is_stale(OTHER)
        written = self.record(meeting["sound"])
        self.assertEqual((written["meeting"], written["input"]), (meeting["id"], meeting["sound"]))
        self.assertEqual([note["id"] for note in self.records()], [written["id"]])

    def test_one_that_is_written_again_is_held_to_the_same(self):
        meeting = self.now_is()
        first = self.record(meeting["sound"])
        for state, sound in (("waiting", meeting["sound"]), ("ready", OTHER)):
            with self.subTest(state=state):
                self.assertTrue(self.store.mark_meeting("acme", meeting["id"], state))
                self.is_stale(sound)
        again = self.record(meeting["sound"], "The plan, corrected")
        self.assertEqual((again["id"], again["title"]), (first["id"], "The plan, corrected"))

    def test_the_transcript_is_looked_at_in_the_transaction_that_writes(self):
        """A deletion that is written down a moment before is seen."""
        meeting, real = self.now_is(), self.store.notes._write

        @contextlib.contextmanager
        def write():
            self.assertTrue(self.store.mark_meeting("acme", meeting["id"], "waiting"))
            with real() as db:
                yield db

        with mock.patch.object(self.store.notes, "_write", write):
            self.is_stale(meeting["sound"])

    def test_the_owners_address_answers_409(self):
        self.listening()
        meeting = self.now_is()
        body = {"kind": "meeting", "title": "The plan", "text": "What was said.",
                "meeting": meeting["id"], "input": OTHER}
        path = "/v1/owner/jobs/acme/notes"
        self.assertEqual(self.ask("POST", path, "the owner's token", body),
                         (409, {"error": "stale", "message": SENTENCE.format(meeting["id"])}))
        status, _ = self.ask("POST", path, "the owner's token",
                             {**body, "input": meeting["sound"]})
        self.assertEqual(status, 201)


class AMeetingOfADeletedStretch(Records):
    def test_no_record_of_what_was_said_in_it_is_taken_from_the_deletion_on(self):
        """The agent has read the whole transcript, and its record is on the way."""
        read, tries, real = self.now_is()["sound"], [], self.deletions._do

        def do(*given, **named):
            tries.append(self.now_is()["state"])
            self.is_stale(read)
            return real(*given, **named)

        with mock.patch.object(self.deletions, "_do", do):
            answer = self.delete(T0 + 8 * P, T0 + 8 * P + 10)
        self.assertEqual((answer["recordings"], answer["unfinished"]), (1, 0))
        self.assertEqual(tries, ["waiting"] * 2, "before the work under the lock and after it")
        self.is_stale(read)
        self.transcribed(self.now_is(), "what is left of it")
        now = self.now_is()["sound"]
        self.assertNotEqual(now, read)
        self.is_stale(read)
        self.assertEqual(self.record(now)["input"], now)


if __name__ == "__main__":
    unittest.main()
