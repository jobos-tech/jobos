"""A deletion between the look-up of what a reply rests on and the write of the reply
(`jobos.server.forgetting.gone`). It finds no reply whose words it could take out, and no later one
finds it either, so the write has to notice."""

import unittest

from jobos import ring
from jobos.server import forgetting
from tests.forgetting_case import P, T0, Case, heard, shown
from tests.statements_case import PILOT

NOTHING = dict.fromkeys(("client", "at", "until", "earliest", "side", "title", "note", "statement",
                         "message", "quote"))
"""A source as `rests.look_up` gives it, before anything is known of it."""


class WhatWentMeanwhile(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()

    def newest(self, job: str = "acme") -> int:
        with self.store.transaction() as db:
            return forgetting.newest(db, job)

    def went(self, *sources: dict, since: int = 0, job: str = "acme") -> int | None:
        rows = [{**NOTHING, "number": number, **source} for number, source in enumerate(sources, 1)]
        with self.store.transaction() as db:
            return forgetting.gone(db, job, rows, since)

    def test_the_newest_deletion_is_that_of_the_job(self):
        self.store.add_job("globex")
        self.assertEqual(self.newest(), 0)
        self.delete(T0 - 20, T0 - 10)
        self.delete(T0 - 20, T0 - 10, job="globex")
        self.assertEqual((self.newest(), self.newest("globex")), (1, 2))

    def test_the_words_of_a_meeting_are_gone_with_the_recording_in_which_they_were_heard(self):
        kept, lost = heard(self.meeting, 970), heard(self.meeting, 701)
        self.assertIsNone(self.went(kept, lost))
        self.delete(self.meeting["start"] + 700, self.meeting["start"] + 701)
        self.assertEqual((self.went(kept), self.went(kept, lost), self.went(lost, kept, lost)),
                         (None, 2, 1))
        other = self.paired("tower")
        self.assertIsNone(self.went({**lost, "client": other.id}))

    def test_what_was_deleted_before_the_look_up_is_not_asked_for(self):
        """The look-up has not found it then. What it found is there."""
        self.delete(self.meeting["start"] + 700, self.meeting["start"] + 701)
        self.assertIsNone(self.went(heard(self.meeting, 701), since=self.newest()))

    def test_a_deletion_of_another_job_takes_nothing(self):
        self.delete(self.meeting["start"] + 700, self.meeting["start"] + 701)
        self.store.add_job("globex")
        self.assertIsNone(self.went(heard(self.meeting, 701), job="globex"))

    def test_words_of_a_transcript_made_as_a_whole_can_have_been_said_earlier(self):
        late = heard(self.meeting, 970)
        self.delete(self.meeting["start"] + 700, self.meeting["start"] + 701)
        self.assertEqual((self.went(late), self.went({**late, "earliest": self.meeting["start"]})),
                         (None, 1))

    def test_a_screen_goes_with_the_picture_and_a_meeting_with_the_sound(self):
        for first, track in ((T0 + 20 * P, ring.VIDEO), (T0 + 30 * P, ring.AUDIO)):
            self.deliver(self.client, first, first + P - 1, track)
            self.delete(first + 10, first + 20)
            words = {"client": self.client.id, "at": first + 100.0, "until": first + 100.0}
            with self.subTest(track=track):
                self.assertEqual([self.went({"kind": kind, **words})
                                  for kind in ("screen", "meeting")],
                                 [1, None] if track == ring.VIDEO else [None, 1])
        self.assertEqual(self.went(shown(self.client, T0 + 20 * P + 100.0)), 1)

    def test_a_note_and_a_statement_can_be_removed_without_a_deletion(self):
        note = self.written("fact", "The yards")["id"]
        [one] = self.stated(self.meeting, PILOT)
        rests = {"kind": "note", "note": note}, {"kind": "statement", "statement": one["id"]}
        self.assertIsNone(self.went(*rests))
        self.store.statements.remove("acme", one["id"])
        self.assertEqual(self.went(*rests), 2)
        self.store.notes.remove("acme", note)
        self.assertEqual(self.went(*rests), 1)

    def test_a_note_of_another_job_is_none(self):
        self.store.add_job("globex")
        note = self.written("fact", "The yards", job="globex")["id"]
        self.assertEqual((self.went({"kind": "note", "note": note}),
                          self.went({"kind": "note", "note": note}, job="globex")), (1, None))

    def test_a_message_of_the_chat_goes_with_no_deletion(self):
        self.delete(self.meeting["start"], self.meeting["end"])
        self.assertIsNone(self.went({"kind": "chat", "message": "1798000000001",
                                     "at": self.meeting["start"] + 701.0}))


if __name__ == "__main__":
    unittest.main()
