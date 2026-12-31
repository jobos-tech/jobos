"""The wording of a transcript: which words a meeting's transcript has, as whoever is given them can
name them later (`jobos.server.transcribe.wording` and `read_as`)."""

import hashlib
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import meetings, transcribe
from tests.statements_case import SAID, T0, Case, P

MEETINGS = "/v1/owner/jobs/acme/meetings"

NOT_GIVEN = ({"state": "waiting"}, {"state": "running"}, {"state": "failed"}, {"open": 1})
"""What the records have of a meeting for which no transcript is given."""


class Wordings(Case):
    def setUp(self):
        super().setUp()
        self.meeting = self.met()

    def now_of(self, **other) -> dict:
        """The meeting as the records have it now, or with something else in its row."""
        return {**self.store.meeting("acme", self.meeting["id"]), **other}

    def wording(self, **other) -> str | None:
        return transcribe.wording(self.store, self.data, self.now_of(**other))

    def read_as(self, wording, **other):
        return transcribe.read_as(self.store, self.data, self.now_of(**other), wording)

    def listed(self) -> dict[str, str | None]:
        """The wordings that the list of the job's meetings has, by their identifiers."""
        return {one["id"]: one["wording"] for one in meetings.listed(self.store, "acme")}


class OfTheWordsInItsRecordings(Wordings):
    def test_the_list_and_the_answer_for_one_meeting_have_the_same(self):
        self.listening()
        waits = self.met(T0 + 20 * P)["id"]
        self.store.mark_meeting("acme", waits, "waiting")
        wording = self.wording()
        self.assertRegex(wording, "^[0-9a-f]{64}$")
        _, listed = self.ask("GET", MEETINGS, "the owner's token")
        self.assertEqual([(one["id"], one["wording"]) for one in listed["meetings"]],
                         [(self.meeting["id"], wording), (waits, None)])
        for query in ("", "?open=1"):
            _, one = self.ask("GET", f"{MEETINGS}/{self.meeting['id']}{query}",
                              "the owner's token")
            self.assertEqual((one["meeting"]["wording"], len(one["turns"])), (wording, len(SAID)))
        self.assertEqual(self.listed(), {self.meeting["id"]: wording, waits: None})

    def test_who_is_told_of_a_meeting_without_the_server_s_files_is_told_of_no_wording(self):
        """None would say that there is no transcript."""
        self.assertNotIn("wording", meetings.shown(meetings.told(self.store, self.meeting)))

    def test_there_is_none_while_no_transcript_is_given(self):
        for other in NOT_GIVEN:
            with self.subTest(other=other):
                self.assertIsNone(self.wording(**other))

    def test_it_is_there_as_soon_as_the_words_are(self):
        """The file that a person can read is written a moment later, or never where the disk is
        full."""
        self.assertFalse(self.file_of(self.meeting).exists())
        wording = self.listed()
        self.maker.tend()
        self.assertTrue(self.file_of(self.meeting).exists())
        self.assertEqual((self.listed(), None in wording.values()), (wording, False))

    def test_a_deletion_leaves_other_words_of_sound_that_reads_as_before(self):
        """A recording was heard, and was deleted before it was measured. So the digest of the
        meeting's sound does not tell the words that it had from those that are left."""
        self.day(self.client, T0 + 20 * P, "qqqL.Lqqq")
        [identifier] = self.watch.once()["added"]
        start = T0 + 24 * P
        self.day(self.client, start, "L", measured=False)
        self.transcript(identifier, [(700, 3, "me", "Nobody is to hear of this."),
                                     (1000, 3, "me", "The first yard opens in May.")])
        self.meeting = self.store.meeting("acme", identifier)
        named = self.wording()
        self.assertEqual(len(self.read_as(named)), 2)
        self.delete(start + 100, start + 200)
        self.assertEqual(self.now_of()["sound"], self.meeting["sound"])
        self.assertNotIn(self.wording(), (named, None))
        self.assertIsNone(self.read_as(named))
        self.assertEqual(len(self.read_as(self.wording())), 1)

    def test_only_a_recording_with_words_changes_it(self):
        """Nobody speaks in the second of the five."""
        before, silent = self.wording(), self.recordings(self.meeting)[1]
        self.hear(silent, ())
        self.assertEqual(self.wording(), before)
        self.hear(silent, [(20, 2, "me", "Is anybody there?")])
        self.assertNotIn(self.wording(), (before, None))

    def test_it_says_in_which_recording_the_words_were_heard(self):
        first, second, *_ = self.recordings(self.meeting)
        wordings = set()
        for file, other in ((first, second), (second, first)):
            self.hear(other, ())
            self.hear(file, SAID[:1])
            wordings.add(self.wording())
        self.assertEqual(len(wordings), 2)

    def test_two_meetings_in_which_nobody_said_a_word_have_two(self):
        """That a meeting was read is kept by its computer and the wording, so no two meetings may
        share one."""
        self.transcript(self.meeting["id"], ())
        self.met(T0 + 20 * P, said=())
        self.assertEqual(len(set(self.listed().values()) - {None}), 2)

    def test_it_gives_the_turns_of_just_these_words(self):
        turns, before = self.read_as(self.wording()), self.wording()
        self.assertEqual([turn["text"] for turn in turns], [text for *_, text in SAID])
        self.transcript(self.meeting["id"], SAID[1:])
        self.assertIsNone(self.read_as(before))
        self.assertEqual(self.read_as(self.wording()), turns[1:])
        self.transcript(self.meeting["id"], ())
        self.assertEqual(self.read_as(self.wording()), [])

    def test_words_that_are_not_given_any_more_are_not_given_for_their_wording_either(self):
        before = self.wording()
        for other in NOT_GIVEN:
            with self.subTest(other=other):
                self.assertIsNone(self.read_as(before, **other))
                self.assertIsNone(self.read_as(None, **other))
        for wording in ("", None, before.upper(), before[:-1]):
            with self.subTest(wording=wording):
                self.assertIsNone(self.read_as(wording))

    def test_words_that_come_while_they_are_read_are_noticed(self):
        before, reads = self.wording(), transcribe.published

        def read(*given):
            document = reads(*given)
            self.transcript(self.meeting["id"], SAID[:2])
            return document

        with mock.patch.object(transcribe, "published", read):
            self.assertIsNone(self.read_as(before))


class OfATranscriptThatWasMadeAsAWhole(Wordings):
    """An earlier JobOS made the transcript of a meeting as a whole, and nothing is kept of its
    single recordings. Its words are in its file alone."""

    def setUp(self):
        super().setUp()
        self.by_file = self.wording()
        self.turns = self.made_whole(self.meeting)

    def digest(self) -> str:
        return hashlib.sha256(self.file_of(self.meeting).read_bytes()).hexdigest()

    def reads(self):
        """Watch which files are read as a whole while the block runs."""
        return mock.patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes)

    def test_it_is_the_digest_of_the_file(self):
        self.assertEqual(self.listed(), {self.meeting["id"]: self.digest()})
        self.assertEqual(self.read_as(self.digest()), self.turns)
        self.assertNotEqual(self.digest(), self.by_file)

    def test_the_words_of_the_recordings_go_before_the_file(self):
        """Somebody had the meeting heard anew, or a recording of it came late. The file from
        before is there until the next one is written."""
        whole = self.digest()
        self.transcript(self.meeting["id"])
        self.assertEqual((self.wording(), self.digest()), (self.by_file, whole))
        self.assertIsNone(self.read_as(whole))

    def test_there_is_none_while_no_transcript_is_given(self):
        for other in (*NOT_GIVEN, {"sound": "0" * 64}):
            with self.subTest(other=other):
                self.assertIsNone(self.wording(**other))
        path = self.file_of(self.meeting)
        for broken in (b"", b"{", b"[]", b"\xff\xfe", b"null", b'{"turns": []}'):
            with self.subTest(broken=broken):
                files.write_atomic(path, broken)
                self.assertIsNone(self.wording())
        files.remove(path)
        self.assertIsNone(self.wording())

    def test_a_file_that_cannot_be_read_costs_the_list_nothing_but_its_wording(self):
        other = self.met(T0 + 20 * P)
        path = self.file_of(self.meeting)
        files.remove(path)
        path.mkdir()
        self.assertEqual({identifier: wording is None
                          for identifier, wording in self.listed().items()},
                         {self.meeting["id"]: True, other["id"]: False})

    def test_a_list_reads_a_transcript_once_for_as_long_as_its_file_is_the_same(self):
        self.made_whole(self.met(T0 + 20 * P))
        first = self.listed()
        with self.reads() as read:
            for _ in range(3):
                self.assertEqual(self.listed(), first)
        self.assertEqual(read.call_count, 0)
        self.made_whole(self.meeting, made_at=self.now + 60)
        with self.reads() as read:
            listed = self.listed()
        self.assertEqual(read.call_count, 1)
        self.assertEqual(listed, {**first, self.meeting["id"]: self.digest()})

    def test_a_file_is_read_again_where_its_size_its_time_or_the_file_itself_is_another(self):
        """Each of the three alone tells. Two transcripts of one length can be written in the same
        moment of a disk's clock, and the one from before is still there while the later one is
        written, so they are two files."""
        path, moment = self.file_of(self.meeting), 10 ** 18
        os.utime(path, ns=(moment, moment))
        self.assertEqual(self.wording(), self.digest())
        longer = path.read_bytes() + b"\n"
        for what, data, later, write in (
                ("size", longer, 0, Path.write_bytes),
                ("time", longer.replace(b"Friday", b"Monday"), 100, Path.write_bytes),
                ("file", longer, 100, files.write_atomic)):
            write(path, data)
            os.utime(path, ns=(moment, moment + later))
            with self.subTest(what=what):
                self.assertEqual(self.wording(), self.digest())

    def test_words_that_are_not_given_any_more_are_not_given_for_their_wording_either(self):
        before = self.wording()
        for other in (*NOT_GIVEN, {"sound": "0" * 64}):
            with self.subTest(other=other):
                self.assertIsNone(self.read_as(before, **other))
        files.remove(self.file_of(self.meeting))
        self.assertIsNone(self.read_as(before))

    def test_a_file_that_cannot_be_read_just_then_gives_no_words(self):
        """Its wording is known all the same, from when the file was read before."""
        before = self.wording()
        with mock.patch.object(transcribe, "read", return_value=None):
            self.assertEqual(self.wording(), before)
            self.assertIsNone(self.read_as(before))
        self.assertEqual(self.read_as(before), self.turns)

    def test_a_file_that_goes_while_it_is_read_is_noticed(self):
        path, before, reads = self.file_of(self.meeting), self.wording(), transcribe.read

        def read(*given):
            document = reads(*given)
            files.remove(path)
            return document

        for named in (before, None):
            with self.subTest(named=named), mock.patch.object(transcribe, "read", read):
                self.assertIsNone(self.read_as(named))
            self.made_whole(self.meeting)


if __name__ == "__main__":
    unittest.main()
