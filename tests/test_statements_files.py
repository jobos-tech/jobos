"""Statements of a meeting while what the records keep of its recordings changes
(`jobos.server.hearing`)."""

import unittest
from unittest import mock

from jobos.server import meetings
from jobos.server.refused import Refused
from tests.statements_case import CREW, PILOT, SAID, T0, Case, P


class ByFile(Case):
    """A meeting of five recordings. In the first and in the last one nobody says a word. The one in
    the middle arrives when the meeting was found already and is heard before it is measured, so
    the digest of the meeting's sound says nothing of it."""

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqL.Lqqq")
        [identifier] = self.watch.once()["added"]
        self.day(self.client, T0 + 4 * P, "L", measured=False)
        self.meeting = self.store.meeting("acme", identifier)
        self.files = self.recordings(self.meeting)
        for file, said in zip(self.files, ((), SAID[:1], [(101, *SAID[1][1:])],
                                           [(68.4, *SAID[4][1:])], ()), strict=True):
            self.hear(file, said)
        self.meeting = self.store.meeting("acme", identifier)
        self.assertEqual(self.meeting["state"], "ready")

    def listed(self) -> str | None:
        """The wording that the list of the job's meetings has for the one that there is."""
        [meeting] = meetings.listed(self.store, "acme")
        return meeting["wording"]

    def without(self, number: int) -> dict:
        """Delete the recording with this number."""
        start = self.files[number]["start"]
        return self.delete(start + 100, start + 200)

    def test_a_meeting_has_a_wording_as_soon_as_its_words_are_there(self):
        """The two files that a person can read are written a moment later, or never where the disk
        is full."""
        self.assertFalse(self.file_of(self.meeting).exists())
        wording = self.listed()
        self.assertIsNotNone(wording)
        self.maker.tend()
        self.assertTrue(self.file_of(self.meeting).exists())
        self.assertEqual(self.listed(), wording)
        [one] = self.stated(self.meeting, PILOT)
        self.assertEqual((one["at"], one["source_now"]), (T0 + 4 * P + 101.0, "same"))

    def test_a_deletion_between_the_reading_and_the_write_leaves_no_statement(self):
        """Also where the file of the transcript cannot be removed at once, as one that another
        program has open on Windows. The meeting is ready again then, with the words that are
        left."""
        self.maker.tend()
        with mock.patch.object(self.maker, "forget", return_value=False), \
                self.before_the_write(lambda: self.without(2)), \
                self.assertRaises(Refused) as caught:
            self.quoted(self.meeting, PILOT)
        self.assertEqual((caught.exception.code, self.rows()), ("other_words", []))

    def test_only_a_file_with_words_changes_the_wording(self):
        before = self.listed()
        self.without(0)
        self.assertEqual(self.listed(), before)
        self.without(2)
        self.assertNotIn(self.listed(), (before, None))

    def test_the_words_that_are_left_can_be_quoted_and_the_others_cannot(self):
        read = self.its_wording(self.meeting)
        self.without(2)
        [meeting] = self.store.meetings("acme")
        with self.assertRaises(Refused) as caught:
            self.quoted(meeting, PILOT, CREW, wording=read)
        self.assertEqual(caught.exception.code, "other_words")
        self.assertEqual([list(answer) for answer in self.quoted(meeting, PILOT, CREW)],
                         [["refused"], ["written"]])

    def test_two_meetings_in_which_nobody_said_a_word_are_two_readings(self):
        """A reading is kept by its pairing and the wording, so no two meetings may share one."""
        self.transcript(self.meeting["id"], ())
        other = self.met(T0 + 40 * P, said=())
        for meeting in (self.meeting, other):
            self.quoted(meeting, whole=True)
        listed = meetings.listed(self.store, "acme")
        self.assertEqual(len({one["wording"] for one in listed}), 2)
        marked = self.store.statements.marked("acme", self.store.notes.marked("acme", listed))
        self.assertEqual([one["statements"] for one in marked], ["read", "read"])


if __name__ == "__main__":
    unittest.main()
