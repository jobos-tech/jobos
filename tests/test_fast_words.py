"""The words of a meeting are kept by the sound files that they were heard in: a row of the table
`heard` for each, which holds what one delivery of one file says and goes with it."""

import contextlib
import hashlib
import json
import sqlite3
import unittest
from unittest import mock

from jobos import ring
from jobos.server import hearing
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests import tasks_before
from tests.care_records_case import P, T0, Case, content

SAID = [{"start": 1.0, "end": 2.5, "side": "them", "text": "Good morning."},
        {"start": 2.75, "end": 4.0, "side": "me", "text": "Is that Ang\u00e9lique?"}]
"""The turns of a file, with times from its beginning."""


class Words(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def sound(self, period, size=100):
        """Have the server take the sound file of a period. The file as `segments` names it."""
        start = T0 + period * P
        return self.store.segment(self.client.id, self.deliver(
            self.client, start, start + P - 1, ring.AUDIO, size))

    def keep(self, file, turns=SAID, **more):
        """Have the words of a file kept. Whether they were."""
        return self.store.heard.write(file, {
            "turns": turns, "seconds": 299.5, "engine": "example", "model": "small",
            "language": "en", **more})

    def row(self, file):
        """What the records hold of the words of a file."""
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            raw.row_factory = sqlite3.Row
            found = raw.execute("SELECT * FROM heard WHERE client = ? AND name = ?",
                                (file["client"], file["name"])).fetchone()
        return dict(found) if found else None


class TheRowOfAFile(Words):
    def test_it_holds_what_one_delivery_says_and_who_heard_it(self):
        file = self.sound(0)
        self.now += 5
        self.assertTrue(self.keep(file))
        row = self.row(file)
        self.assertEqual(json.loads(row.pop("turns")), SAID)
        self.assertEqual(row.pop("digest"), hearing.digest(SAID))
        self.assertEqual(row, {
            "client": self.client.id, "name": file["name"], "job": "acme", "start": T0,
            "sha256": file["sha256"], "seconds": 299.5, "engine": "example", "model": "small",
            "language": "en", "made_at": self.now, "tries": 0, "reason": None, "gave_way": 0})

    def test_a_row_is_written_for_the_delivery_that_segments_names_and_for_no_other(self):
        first = self.sound(0)
        second = self.sound(0, size=200)
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertFalse(self.keep(first))
        self.assertFalse(self.store.heard.failed(first, "It could not be read."))
        self.assertIsNone(self.row(first))
        self.assertTrue(self.keep(second))
        self.assertFalse(self.keep(first, []))
        self.assertEqual(self.row(second)["sha256"], second["sha256"])
        self.assertEqual(json.loads(self.row(second)["turns"]), SAID)

    def test_words_for_a_recording_that_is_gone_are_dropped(self):
        file = self.sound(0)
        self.delete(T0 + 10, T0 + 20)
        self.assertFalse(self.keep(file))
        self.assertFalse(self.store.heard.failed(file, "It could not be read."))
        self.assertIsNone(self.row(file))

    def test_a_file_that_could_not_be_heard_has_the_reason_and_the_number_of_tries(self):
        file = self.sound(0)
        for tries, reason in ((1, "It could not be read."), (2, "The recognizer ended.")):
            self.assertTrue(self.store.heard.failed(file, reason))
            row = self.row(file)
            self.assertEqual((row["tries"], row["reason"], row["turns"], row["digest"]),
                             (tries, reason, None, None))
        self.assertTrue(self.keep(file), "somebody asked for it once more")
        row = self.row(file)
        self.assertEqual((row["tries"], row["reason"]), (0, None))

    def test_half_of_a_surrogate_pair_is_no_reason_to_lose_the_words(self):
        file, turns = self.sound(0), [{**SAID[0], "text": "a \ud83d b"}]
        self.assertTrue(self.keep(file, turns))
        self.assertEqual(json.loads(self.row(file)["turns"]), turns)
        self.assertEqual(self.row(file)["digest"], hearing.digest(turns))

    def test_the_tries_are_those_of_one_delivery(self):
        self.store.heard.failed(self.sound(0), "It could not be read.")
        second = self.sound(0, size=200)
        self.store.heard.failed(second, "It could not be read.")
        self.assertEqual(self.row(second)["tries"], 1)


class TheDigest(unittest.TestCase):
    """What a record of a meeting will be held against: the same words give the same digest."""

    def test_it_is_the_sha256_of_the_turns_in_one_written_form(self):
        self.assertEqual(hearing.digest(SAID), hashlib.sha256(
            b'[["them",100,250,"Good morning."],["me",275,400,"Is that Ang\\u00e9lique?"]]'
        ).hexdigest())

    def test_everything_of_a_turn_counts_and_nothing_else(self):
        [turn, other] = SAID
        self.assertEqual(hearing.digest([{**turn, "more": 1}, other]), hearing.digest(SAID))
        for changed in ({"side": "me"}, {"start": 1.01}, {"end": 2.51}, {"text": "Good evening."}):
            with self.subTest(changed=changed):
                self.assertNotEqual(hearing.digest([{**turn, **changed}, other]),
                                    hearing.digest(SAID))
        self.assertNotEqual(hearing.digest([other, turn]), hearing.digest(SAID))

    def test_a_file_without_a_word_has_none(self):
        self.assertIsNone(hearing.digest([]))


class WhatRemovesThem(Words):
    def test_a_delivery_that_replaces_a_file_removes_its_words_at_once(self):
        """In the transaction that writes its own row: nobody finds the new delivery with the words
        of the one before, also not where its file is being moved into the archive."""
        file, seen = self.sound(0), []
        beside = self.sound(1)
        self.keep(file)
        self.keep(beside)
        name, data = file["name"], content("other bytes")
        self.store.record_segment(
            self.client.id, "acme", name, ring.AUDIO, T0, len(data),
            hashlib.sha256(data).hexdigest(), None, lambda: seen.append(self.row(file)))
        self.assertEqual(seen, [None])
        self.assertIsNone(self.row(file))
        self.assertEqual(json.loads(self.row(beside)["turns"]), SAID)

    def test_the_same_bytes_once_more_leave_them(self):
        file = self.sound(0)
        self.keep(file)
        self.assertTrue(self.store.record_segment(
            self.client.id, "acme", file["name"], ring.AUDIO, T0, file["bytes"],
            file["sha256"]))
        self.assertEqual(json.loads(self.row(file)["turns"]), SAID)

    def test_a_delivery_that_is_finished_by_a_question_has_the_file_heard_again(self):
        """The row can have been there before the bytes were in their place. What the file was
        found to be until then is not what it is now."""
        file = self.sound(0)
        self.store.heard.failed(file, "It is not the file that was delivered.")
        self.assertTrue(self.store.record_segment(
            self.client.id, "acme", file["name"], ring.AUDIO, T0, file["bytes"],
            file["sha256"], resumed=True))
        self.assertIsNone(self.row(file))

    def test_the_words_of_a_removed_recording_go_with_it(self):
        """In the transaction that takes the recording out of the records, and out of their file."""
        kept, gone = self.sound(0), self.sound(2)
        self.keep(kept, [{**SAID[0], "text": "a sentence that stays"}])
        self.keep(gone, [{**SAID[0], "text": "a sentence that was deleted"}])
        found, real = [], self.deletions._do

        def do(*given, **named):
            found.append(self.row(gone))
            return real(*given, **named)

        with mock.patch.object(self.deletions, "_do", do):
            self.assertEqual(self.delete(T0 + 2 * P, T0 + 2 * P + 10)["recordings"], 1)
        self.assertEqual(found, [None, None], "before the work under the lock and after it")
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        self.assertIn(b"a sentence that stays", held)
        self.assertNotIn(b"a sentence that was deleted", held)

    def test_the_files_beside_a_removed_one_keep_their_words(self):
        files = [self.sound(period) for period in range(3)]
        for number, file in enumerate(files):
            self.keep(file, [{**SAID[0], "text": f"file {number}"}])
        before = [self.row(file) for file in files]
        self.delete(T0 + P + 10, T0 + P + 20)
        self.assertEqual([self.row(file) for file in files], [before[0], None, before[2]])


class TheRecordsForm(Words):
    """Step 7 of the records' form."""

    def before(self):
        """The records as a JobOS of the form before left them, with a meeting."""
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.store.close()
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw, raw:
            raw.execute("DROP TABLE heard")
            raw.execute("ALTER TABLE meetings DROP COLUMN anew_at")
            raw.execute("DROP TRIGGER deletions_name_statements")
            raw.execute("ALTER TABLE deletions DROP COLUMN statements")
            raw.execute("ALTER TABLE notes DROP COLUMN wording")
            raw.execute("ALTER TABLE deletions DROP COLUMN downloads")
            for change in (*tasks_before.ALL, tasks_before.SOUND):
                raw.execute(change)
            for table in ("handouts", "download_recordings", "downloads"):
                raw.execute(f"DROP TABLE {table}")
            raw.execute("DROP TRIGGER deletions_name_work")
            raw.execute("ALTER TABLE deletions DROP COLUMN work")
            raw.execute("UPDATE meta SET value = '6' WHERE key = 'schema'")
        return meeting

    def layout(self, path):
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return [raw.execute(f"PRAGMA {what}({table})").fetchall()
                    for table in ("meetings", "heard") for what in ("table_info",
                                                                   "foreign_key_list")]

    def test_the_records_are_brought_to_the_new_form_once_and_an_older_jobos_refuses_them(self):
        meeting = self.before()
        for _ in range(2):
            store = Store(self.store.path, clock=self.clock)
            self.addCleanup(store.close)
            self.assertEqual(store.meetings("acme"), [meeting])
            self.assertIsNone(meeting["anew_at"])
            self.assertIsNone(store.heard.row(self.client.id, ring.segment_name("a", T0)))
            store.close()
        new = self.tmp / "new.db"
        Store(new).close()
        self.assertEqual(self.layout(self.store.path), self.layout(new))
        with mock.patch.object(store_module, "SCHEMA", 6), self.assertRaises(StoreError) as refused:
            Store(self.store.path)
        self.assertEqual(refused.exception.code, "schema")
        self.assertIn("a newer JobOS wrote it", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
