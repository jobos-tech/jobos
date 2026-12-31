"""What is kept of the words that stood on the recorded screens (`jobos.server.screen_text`): that
it comes back as it was put in, what a second reading changes, of which recordings nothing is
written, which one is due, and what the search and the agent's tools ask."""

import contextlib
import json
import random
import sqlite3
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import notes, screen_text
from jobos.server import store as store_module
from jobos.server.store import Store, StoreError
from tests import screen_text_rows, tasks_before

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD
DAY = 86400
ENGINE = "example 1.0"
SIZE = [1920, 1080]


def line(text: str, left: int = 100, top: int = 200, width: int = 90, height: int = 20) -> dict:
    return {"text": text, "left": left, "top": top, "width": width, "height": height}


class Asked:
    """Stands around the connection of the records and keeps the statements that were run."""

    def __init__(self, connection):
        self.connection = connection
        self.ran = []

    def execute(self, statement, values=()):
        self.ran.append((statement, values))
        return self.connection.execute(statement, values)

    @property
    def in_transaction(self):
        return self.connection.in_transaction


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.now = T0 + 3600.0
        self.store = Store(self.path, clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.texts = self.store.screen_text
        self.store.add_job("acme")
        self.studio = self.paired("studio")

    def paired(self, name: str, job: str = "acme"):
        return self.store.pair(self.store.invite(job), name, "linux")[0]

    def recorded(self, start: int = T0, ended: int | None = None, client=None,
                 sha256: str = "a" * 64, track: str = ring.VIDEO) -> dict:
        """Have the records hold a recording. What a go at it is begun with."""
        client = client or self.studio
        name = ring.segment_name(track, start)
        self.store.record_segment(client.id, client.job, name, track, start, 10, sha256, ended)
        return {"client": client.id, "name": name, "sha256": sha256}

    def read(self, begun: dict, *pictures, **more) -> bool:
        """Have the pictures of a recording read, a list of lines for each, five seconds apart."""
        return self.texts.write(
            begun, ENGINE, size=SIZE, **more,
            chosen=[[5000 * at, 5000 * at, 5000 * (at + 1), 1] for at in range(len(pictures))],
            read=[[5000 * at, lines] for at, lines in enumerate(pictures)])

    def kept(self, begun: dict) -> dict | None:
        return self.texts.recording(begun["client"], begun["name"])

    def lines(self, begun: dict) -> list[list[dict]]:
        """The lines of each picture as they come back."""
        return [picture["lines"] for picture in self.kept(begun)["pictures"]]

    def row(self, begun: dict) -> dict | None:
        """The row of a recording as the file has it."""
        row = self.store._connection.execute(
            "SELECT * FROM screen_text WHERE client = ? AND name = ?",
            (begun["client"], begun["name"])).fetchone()
        return dict(row) if row is not None else None

    def seen(self, begun: dict) -> dict:
        return json.loads(zlib.decompress(self.row(begun)["seen"]))


class WhatIsKept(Case):
    def test_a_recording_comes_back_in_the_form_that_its_readers_rest_on(self):
        begun = self.recorded(T0, T0 + 299)
        lines = [line("Next steps", 320, 430, 90, 30), line("1 of 2", 10, 1000)]
        self.assertTrue(self.texts.write(
            begun, "rapidocr 3.10.1", size=SIZE,
            chosen=[[0, 0, 65000, 1], [90204, 65000, 120310, 1], [150100, 120310, 180000, 2],
                    [205300, 180000, 299000, 1]],
            read=[[90204, lines], [0, []], [205300, None]]))
        self.assertEqual(self.kept(begun), {
            "client": self.studio.id, "name": "v-20260314T101500.mkv", "start": T0,
            "end": T0 + 299, "state": "in_part", "reason": None, "engine": "rapidocr 3.10.1",
            "size": SIZE, "pictures": [
                {"at": T0, "from": T0, "to": T0 + 65.0, "state": "read", "lines": []},
                {"at": T0 + 90.204, "from": T0 + 65.0, "to": T0 + 120.31, "state": "read",
                 "lines": lines},
                {"at": T0 + 150.1, "from": T0 + 120.31, "to": T0 + 180.0, "state": "waiting",
                 "lines": []},
                {"at": T0 + 205.3, "from": T0 + 180.0, "to": T0 + 299.0, "state": "failed",
                 "lines": []}]})

    def test_no_thousandth_of_a_moment_is_lost(self):
        begun = self.recorded()
        moments = [*range(0, 40000, 37), 299999]
        self.texts.write(begun, ENGINE, size=SIZE, chosen=[[at, at, at + 1, 1] for at in moments])
        for at, picture in zip(moments, self.kept(begun)["pictures"], strict=True):
            self.assertEqual(picture["at"], float(f"{T0 + at // 1000}.{at % 1000:03}"))

    def test_nothing_comes_back_of_a_recording_of_which_nothing_is_kept(self):
        begun = self.recorded()
        self.assertIsNone(self.kept(begun))
        self.assertIsNone(self.kept({"client": self.studio.id, "name": "v-20260314T102000.mkv"}))

    def test_one_whose_end_is_not_known_ends_with_its_period(self):
        begun = self.recorded(T0 + 40)
        self.read(begun, [])
        self.assertEqual(self.kept(begun)["end"], T0 + P)

    def test_a_line_that_stands_in_all_pictures_is_kept_once(self):
        begun = self.recorded()
        panel, first, second = line("Files  Mail", 0, 0), line("one", 0, 40), line("two", 0, 40)
        self.read(begun, [panel, first], [panel, second], [panel, first], [])
        self.assertEqual(self.lines(begun), [[panel, first], [panel, second], [panel, first], []])
        self.assertEqual(self.seen(begun), {
            "size": SIZE,
            "lines": [["Files  Mail", 0, 0, 90, 20], ["one", 0, 40, 90, 20],
                      ["two", 0, 40, 90, 20]],
            "pictures": [[0, 0, 5000, [0, 1]], [5000, 5000, 10000, [0, 2]],
                         [10000, 10000, 15000, [0, 1]], [15000, 15000, 20000, []]]})

    def test_a_side_that_moved_by_twelve_pixels_is_the_same_line_and_by_thirteen_another(self):
        for number, (what, by) in enumerate([
                ({"left": 1}, 1), ({"left": 1}, -1), ({"top": 1}, 1), ({"top": 1}, -1),
                ({"width": 1}, 1), ({"width": 1}, -1), ({"height": 1}, 1), ({"height": -1}, 1),
                ({"left": 1, "width": -1}, 1), ({"top": 1, "height": -1}, 1)]):
            for pixels in (12, 13):
                with self.subTest(what=what, by=by, pixels=pixels):
                    begun = self.recorded(T0 + 2 * number + pixels % 12)
                    first = line("Next steps", 100, 200, 90, 40)
                    other = {**first, **{side: first[side] + times * by * pixels
                                         for side, times in what.items()}}
                    self.read(begun, [first], [other])
                    self.assertEqual(self.lines(begun), [[first], [first if pixels == 12
                                                                   else other]])

    def test_a_line_is_held_against_the_box_that_is_kept_and_not_against_the_last_one(self):
        """A line that scrolls slowly would otherwise be kept at a place that it left long ago."""
        begun = self.recorded()
        boxes = [line("Next steps", top=top) for top in (200, 208, 216, 224)]
        self.read(begun, *([box] for box in boxes))
        self.assertEqual(self.lines(begun), [[boxes[0]], [boxes[0]], [boxes[2]], [boxes[2]]])

    def test_the_box_is_that_of_the_picture_that_was_read_first(self):
        begun = self.recorded()
        early, late = line("Next steps", 100), line("Next steps", 106)
        self.texts.write(begun, ENGINE, size=SIZE, chosen=[[0, 0, 5000, 2], [5000, 5000, 9000, 1]],
                         read=[[5000, [late]]])
        self.texts.write(begun, ENGINE, read=[[0, [early]]])
        self.assertEqual(self.lines(begun), [[late], [late]])

    def test_two_lines_of_one_picture_are_two_though_they_read_alike_and_stand_close(self):
        begun = self.recorded()
        rows = [line("0", 100, top) for top in (200, 210, 220)]
        self.read(begun, rows, rows[:2], rows)
        self.assertEqual(self.lines(begun), [rows, rows[:2], rows])
        self.assertEqual(self.seen(begun)["lines"],
                         [["0", 100, top, 90, 20] for top in (200, 210, 220)])

    def test_another_text_at_the_same_place_is_another_line(self):
        begun = self.recorded()
        texts = ["Next steps", "Next Steps", "Next steps.", "caf\u00e9", "cafe\u0301"]
        self.read(begun, *([line(text)] for text in texts))
        self.assertEqual([[box["text"] for box in boxes] for boxes in self.lines(begun)],
                         [[text] for text in texts])

    def test_the_words_are_kept_once_and_as_a_search_compares_them(self):
        begun = self.recorded()
        self.read(begun, [line("Two  pallets\tof QF-20817"), line("CAFE\u0301 of two")],
                  [line("two pallets"), line("stra\u00dfe\u2003100 %")])
        self.assertEqual(self.row(begun)["words"],
                         "two\npallets\nof\nqf-20817\ncaf\u00e9\nstrasse\n100\n%")
        self.assertEqual(notes.compared("CAFE\u0301"), "caf\u00e9", "the function that compares")

    def test_half_a_character_is_kept_as_a_question_mark(self):
        """JSON can spell one half of a surrogate pair. SQLite takes no text with one in it, so
        what is read of the recording could otherwise never be written."""
        begun = self.recorded()
        self.assertTrue(self.read(begun, [line("ok \ud83d ok")]))
        self.assertEqual(self.lines(begun), [[line("ok ? ok")]])


class Merging(Case):
    def test_the_same_reading_merged_twice_leaves_the_row_byte_for_byte(self):
        begun = self.recorded()
        pictures = [[line("one"), line("two", top=210)], [line("two", top=214)], [], None]
        self.read(begun, *pictures)
        before = self.row(begun)
        self.now += 60
        self.assertTrue(self.read(begun, *pictures))
        self.assertEqual(self.row(begun), before)
        self.assertEqual(before["read_at"], self.now - 60)

    def test_any_reading_merged_again_changes_nothing_and_gives_back_what_was_read(self):
        """On made readings of few texts at few places, where a line has many to be taken for,
        with pictures that are read a second time."""
        store = Store(":memory:", clock=lambda: self.now)
        self.addCleanup(store.close)
        store.add_job("acme")
        client = store.pair(store.invite("acme"), "studio", "linux")[0]
        chance = random.Random(20260314)
        for number in range(150):
            name = ring.segment_name(ring.VIDEO, T0 + number)
            store.record_segment(client.id, "acme", name, "v", T0 + number, 10, "a" * 64)
            begun = {"client": client.id, "name": name, "sha256": "a" * 64}
            chosen, last = [[at, at, at + 1, 1] for at in range(5)], {}
            for _ in range(3):
                read = [[at, [line(chance.choice("ab"), chance.randrange(0, 40, 4), 0, 5, 5)
                              for _ in range(chance.randrange(5))]]
                        for at in chance.sample(range(5), 3)]
                last.update(read)
                given = {"size": SIZE, "chosen": chosen, "read": read}
                self.assertTrue(store.screen_text.write(begun, ENGINE, **given))
                before = store.screen_text._row(begun)
                self.assertTrue(store.screen_text.write(begun, ENGINE, **given))
                self.assertEqual(tuple(store.screen_text._row(begun)), tuple(before))
                pictures = store.screen_text.recording(client.id, name)["pictures"]
                for at, lines in last.items():
                    self.assertEqual(len(pictures[at]["lines"]), len(lines))
                    for came, put in zip(pictures[at]["lines"], lines):
                        self.assertEqual(came["text"], put["text"])
                        self.assertLessEqual(abs(came["left"] - put["left"]), 12)
                held = {box["text"] for lines in last.values() for box in lines}
                self.assertEqual(set(before["words"].split()), held)

    def test_what_a_go_reads_on_is_added_to_what_was_there(self):
        begun = self.recorded()
        chosen = [[0, 0, 5000, 1], [5000, 5000, 10000, 1], [10000, 10000, 15000, 2]]
        first, second, third = [line("one")], [line("two")], [line("three")]
        self.texts.write(begun, ENGINE, size=SIZE, chosen=chosen, read=[[0, first]])
        self.texts.write(begun, ENGINE, size=SIZE, chosen=chosen, read=[[0, first], [5000, second]])
        self.assertEqual(self.lines(begun), [first, second, []])
        self.texts.write(begun, "another 2", read=[[10000, third]])
        self.assertEqual(self.lines(begun), [first, second, third])
        self.assertEqual(self.kept(begun)["engine"], "another 2")
        self.assertEqual(self.kept(begun)["state"], "read")

    def test_a_second_reading_of_a_picture_takes_the_place_of_the_first_with_its_words(self):
        begun = self.recorded()
        self.read(begun, [line("gone"), line("stays", top=300)], [line("stays", top=300)])
        self.texts.write(begun, ENGINE, read=[[0, [line("came")]]])
        self.assertEqual(self.lines(begun), [[line("came")], [line("stays", top=300)]])
        self.assertEqual(self.seen(begun)["lines"], [["stays", 100, 300, 90, 20],
                                                     ["came", 100, 200, 90, 20]])
        self.assertEqual(self.row(begun)["words"], "stays\ncame")
        self.texts.write(begun, ENGINE, read=[[0, None]])
        self.assertEqual([picture["state"] for picture in self.kept(begun)["pictures"]],
                         ["failed", "read"])
        self.assertEqual(self.row(begun)["words"], "stays")

    def test_the_choice_is_written_once(self):
        begun = self.recorded()
        chosen = [[0, 0, 5000, 1], [5000, 5000, 10000, 2]]
        self.texts.write(begun, ENGINE, size=SIZE, chosen=chosen)
        self.assertEqual(self.kept(begun)["state"], "unread", "chosen, and nothing read yet")
        self.texts.write(begun, ENGINE, size=[640, 480], chosen=[[7, 0, 9000, 1]],
                         read=[[7, [line("not chosen")]], [0, [line("chosen")]]])
        self.assertEqual(self.seen(begun), {
            "size": SIZE, "lines": [["chosen", 100, 200, 90, 20]],
            "pictures": [[0, 0, 5000, [0]], [5000, 5000, 10000, 2]]})

    def test_the_columns_say_what_waits_and_what_failed(self):
        for number, (states, go, waiting, failed, state) in enumerate((
                ([1, 1, 2], 1, 3, 0, "unread"),
                ([[], 1, 2], 1, 2, 0, "in_part"),
                ([[], [], 2], 2, 1, 0, "in_part"),
                ([None, None, 2], 2, 1, 2, "unread"),
                ([[line("x")], None, 2], 2, 1, 1, "in_part"),
                ([[], [], []], 0, 0, 0, "read"),
                ([[], None, []], 0, 0, 1, "failed"),
                ([None, None, None], 0, 0, 3, "failed"))):
            with self.subTest(states=states):
                begun = self.recorded(T0 + number)
                self.texts.write(
                    begun, ENGINE, size=SIZE,
                    chosen=[[at, at, at + 1, what if what in (1, 2) else 1]
                            for at, what in enumerate(states)],
                    read=[[at, what] for at, what in enumerate(states) if what not in (1, 2)])
                row = self.row(begun)
                self.assertEqual((row["go"], row["waiting"], row["failed"], row["tries"]),
                                 (go, waiting, failed, 0))
                self.assertEqual(self.kept(begun)["state"], state)

    def test_a_picture_can_be_left_for_the_second_go(self):
        begun = self.recorded()
        self.texts.write(begun, ENGINE, size=SIZE, chosen=[[0, 0, 5000, 1], [5000, 5000, 9000, 1]],
                         read=[[0, []]])
        self.assertEqual(self.row(begun)["go"], 1)
        self.texts.write(begun, ENGINE, read=[[5000, 2]])
        self.assertEqual((self.row(begun)["go"], self.row(begun)["waiting"]), (2, 1))
        self.assertEqual(self.kept(begun)["pictures"][1]["state"], "waiting")

    def test_pictures_that_cannot_be_got_out_are_tried_once_more_and_then_given_up(self):
        begun = self.recorded()
        self.assertTrue(self.texts.write(begun, ENGINE, failure="They could not be got out."))
        self.assertEqual((self.row(begun)["tries"], self.row(begun)["go"]), (1, 1))
        kept = self.kept(begun)
        self.assertEqual((kept["state"], kept["reason"], kept["size"], kept["pictures"]),
                         ("unread", None, None, []))
        self.assertTrue(self.texts.write(begun, ENGINE, failure="Again they could not."))
        self.assertEqual((self.row(begun)["tries"], self.row(begun)["go"]), (2, 0))
        kept = self.kept(begun)
        self.assertEqual((kept["state"], kept["reason"], kept["pictures"]),
                         ("failed", "Again they could not.", []))

    def test_a_recording_that_is_given_up_keeps_what_was_read_and_waits_for_nothing(self):
        begun = self.recorded()
        self.texts.write(begun, ENGINE, failure="They could not be got out.")
        self.texts.write(begun, ENGINE, size=SIZE, chosen=[[0, 0, 5000, 1], [5000, 5000, 9000, 2]],
                         read=[[0, [line("one")]]])
        self.assertEqual((self.kept(begun)["state"], self.row(begun)["tries"]), ("in_part", 1))
        self.texts.write(begun, ENGINE, failure="They could not be got out.")
        row, kept = self.row(begun), self.kept(begun)
        self.assertEqual((row["go"], row["waiting"], row["failed"], row["words"]), (0, 0, 1, "one"))
        self.assertEqual((kept["state"], [picture["state"] for picture in kept["pictures"]]),
                         ("failed", ["read", "failed"]))


class TheTwoQuestions(Case):
    """Asked in the transaction that writes: is the recording still the delivery that was begun,
    and is it not past `keep_days`."""

    def test_nothing_is_written_of_a_recording_that_is_gone(self):
        begun = self.recorded()
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.assertFalse(self.read(begun, [line("one")]))
        self.assertIsNone(self.row(begun))

    def test_nothing_is_written_of_a_recording_that_is_another_delivery_by_now(self):
        begun = self.recorded(sha256="a" * 64)
        now = self.recorded(sha256="b" * 64)
        self.assertFalse(self.read(begun, [line("of the old one")]))
        self.assertIsNone(self.row(begun))
        self.assertTrue(self.read(now, [line("of the new one")]))
        self.assertFalse(self.texts.write(begun, ENGINE, failure="They could not be got out."))
        self.assertEqual((self.row(now)["words"], self.row(now)["tries"]), ("of\nthe\nnew\none", 0))

    def test_they_are_asked_after_the_transaction_has_begun(self):
        begun = self.recorded()
        self.texts._connection = asked = Asked(self.texts._connection)
        self.read(begun, [line("one")])
        ran = [statement.split()[0] for statement, _ in asked.ran]
        self.assertEqual(ran, ["BEGIN", "SELECT", "SELECT", "INSERT", "COMMIT"])

    def test_the_words_of_a_recording_whose_file_went_for_its_age_are_written(self):
        """What was got out before is read to its end."""
        begun = self.recorded()
        self.store.mark_pruned(self.store.segment(begun["client"], begun["name"]))
        self.assertTrue(self.read(begun, [line("one")]))

    def test_nothing_is_written_past_keep_days(self):
        begun = self.recorded()
        self.now = T0 + 7 * DAY
        self.assertTrue(self.read(begun, [line("one")], keep_days=7), "seven days to the second")
        self.now += 1
        before = self.row(begun)
        self.assertFalse(self.read(begun, [line("two")], keep_days=7))
        self.assertEqual(self.row(begun), before)
        self.assertTrue(self.read(begun, [line("two")], keep_days=8))
        self.assertTrue(self.read(begun, [line("two")]), "0 keeps for good")

    def test_a_limit_that_passes_while_a_recording_is_read_is_noticed(self):
        self.recorded()
        self.now = T0 + 7 * DAY - 1
        begun = self.texts.due(1, 30, 7)
        self.assertEqual(begun["start"], T0)
        self.now += 2
        self.assertFalse(self.read(begun, [line("one")], keep_days=7))
        self.assertIsNone(self.row(begun))
        self.assertIsNone(self.texts.due(1, 30, 7), "and it is not begun again")

    def test_what_fails_in_the_transaction_leaves_the_records_usable(self):
        begun = self.recorded()
        with self.assertRaises(KeyError):
            self.read(begun, [{"text": "a line without a box"}])
        self.assertIsNone(self.row(begun))
        self.assertTrue(self.read(begun, [line("one")]))


class WhatIsDue(Case):
    def due(self, go: int = 1, back_days: int = 7, keep_days: int = 0, skipped=()):
        """The start of the recording that is due, in seconds from `T0`."""
        found = self.texts.due(go, back_days, keep_days, skipped)
        return found and found["start"] - T0

    def test_the_newest_that_waits_for_its_first_go_is_due(self):
        begun = [self.recorded(T0 + number * P) for number in (1, 0, 2)]
        self.assertEqual(self.due(), 2 * P)
        self.read(begun[2], [])
        self.assertEqual(self.due(), P)
        self.read(begun[0], [])
        self.read(begun[1], [])
        self.assertIsNone(self.due())
        self.assertIsNone(self.due(2))

    def test_what_is_due_says_what_a_go_at_it_needs(self):
        begun = self.recorded(T0 + 2, T0 + 99)
        self.assertEqual(self.texts.due(1, 7), {
            **begun, "job": "acme", "start": T0 + 2, "ended": T0 + 99, "chosen": None})
        self.assertIsNone(self.texts.due(2, 7))

    def test_a_first_go_that_was_interrupted_goes_on_with_the_choice_that_was_made(self):
        begun = self.recorded()
        self.texts.write(begun, ENGINE, size=SIZE, read=[[0, []]], chosen=[
            [0, 0, 5000, 1], [5000, 5000, 9000, 1], [9000, 9000, 12000, 2]])
        self.assertEqual(self.texts.due(1, 7)["chosen"], [[5000, 5000, 9000]])
        self.assertIsNone(self.texts.due(2, 7), "its first go is not finished")
        self.texts.write(begun, ENGINE, read=[[5000, None]])
        self.assertIsNone(self.texts.due(1, 7))
        self.assertEqual(self.texts.due(2, 7)["chosen"], [[9000, 9000, 12000]])

    def test_pictures_that_could_not_be_got_out_once_are_due_and_after_that_not(self):
        begun = self.recorded()
        self.texts.write(begun, ENGINE, failure="They could not be got out.")
        self.assertEqual((self.due(), self.texts.due(1, 7)["chosen"]), (0, None))
        self.texts.write(begun, ENGINE, failure="They could not be got out.")
        self.assertEqual((self.due(1), self.due(2)), (None, None))
        self.recorded(sha256="b" * 64)
        self.assertEqual(self.due(), 0, "another delivery begins anew")

    def test_what_began_before_back_days_or_keep_days_is_left_alone(self):
        self.recorded()
        self.now = T0 + 7 * DAY
        self.assertEqual((self.due(1, 7), self.due(1, 30, 7)), (0, 0))
        self.now += 1
        self.assertEqual((self.due(1, 7), self.due(1, 30, 7), self.due(1, 30)), (None, None, 0))

    def test_sound_and_a_picture_recording_without_its_file_are_not_due(self):
        self.recorded(T0 + 2 * P, track=ring.AUDIO)
        begun = self.recorded(T0 + P)
        self.recorded()
        self.store.mark_pruned(self.store.segment(begun["client"], begun["name"]))
        self.assertEqual(self.due(), 0)
        second = self.recorded(T0 + 3 * P)
        self.texts.write(second, ENGINE, size=SIZE, chosen=[[0, 0, 5000, 2]])
        self.assertEqual(self.due(2), 3 * P)
        self.store.mark_pruned(self.store.segment(second["client"], second["name"]))
        self.assertIsNone(self.due(2))

    def test_it_is_of_every_job_but_of_no_pairing_that_is_skipped(self):
        self.store.add_job("globex")
        other, third = self.paired("tower", "globex"), self.paired("laptop")
        self.recorded(T0)
        self.recorded(T0 + P, client=third)
        self.recorded(T0 + 2 * P, client=other)
        self.assertEqual(self.due(), 2 * P)
        self.assertEqual(self.due(skipped={other.id}), P)
        self.assertEqual(self.due(skipped=[other.id, third.id]), 0)
        self.assertIsNone(self.due(skipped=[other.id, third.id, self.studio.id]))


class WhatIsPastItsLimit(Case):
    def test_the_day_before_the_limit_goes_and_the_day_after_it_stays(self):
        old, limit, new = (self.recorded(T0 + day * DAY) for day in (0, 1, 2))
        for begun in (old, limit, new):
            self.read(begun, [line("one")])
        self.now = T0 + 8 * DAY
        self.assertEqual(self.texts.expire(7), 1)
        self.assertEqual([self.row(begun) is not None for begun in (old, limit, new)],
                         [False, True, True])
        self.assertEqual(self.texts.expire(7), 0)
        self.assertEqual(len(self.store.segments("acme")), 3, "the recordings are kept")

    def test_no_limit_keeps_the_words_for_good(self):
        self.read(self.recorded(), [line("one")])
        self.now = T0 + 9999 * DAY
        self.assertEqual(self.texts.expire(0), 0)
        self.assertEqual(self.texts.expire(9998), 1)


class HowTheReadingStands(Case):
    def test_it_is_none_until_it_is_noted_and_then_what_was_noted(self):
        self.assertIsNone(self.texts.state())
        self.assertTrue(self.texts.note_state("rapidocr 3.10.1"))
        self.assertEqual(self.texts.state(),
                         {"engine": "rapidocr 3.10.1", "sentence": None, "since": self.now})

    def test_it_is_written_only_where_something_of_it_changes(self):
        self.texts.note_state(ENGINE, "The disk is full.")
        self.texts._connection = asked = Asked(self.texts._connection)
        self.now += 60
        self.assertFalse(self.texts.note_state(ENGINE, "The disk is full."))
        self.assertEqual([statement.split()[0] for statement, _ in asked.ran], ["SELECT"])
        self.assertTrue(self.texts.note_state("another 2", "The disk is full."))
        self.assertTrue(self.texts.note_state("another 2", "It is not installed."))
        self.assertTrue(self.texts.note_state("another 2"))

    def test_since_is_when_it_began_to_work_or_ceased_to(self):
        began = self.now
        self.texts.note_state(ENGINE)
        self.now += 60
        self.texts.note_state("another 2")
        self.assertEqual(self.texts.state()["since"], began)
        self.texts.note_state("another 2", "The disk is full.")
        self.now += 60
        self.texts.note_state("another 2", "It is not installed.")
        self.assertEqual(self.texts.state(), {"engine": "another 2", "since": began + 60,
                                              "sentence": "It is not installed."})
        self.texts.note_state("another 2")
        self.assertEqual(self.texts.state()["since"], began + 120)

    def test_the_form_of_the_records_stays_beside_it(self):
        self.texts.note_state(ENGINE)
        self.store.close()
        again = Store(self.path)
        self.addCleanup(again.close)
        self.assertEqual(again.screen_text.state()["engine"], ENGINE)


class OnAMadeDay(unittest.TestCase):
    """The six questions, asked of the records that `tests.screen_text_rows` makes."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name) / "server.db"
        cls.made = screen_text_rows.make(path)
        cls.store = Store(path, clock=lambda: cls.made.now)
        cls.addClassCleanup(cls.store.close)
        cls.texts = cls.store.screen_text

    def put(self, *clients) -> list[dict]:
        """What was put in for these pairings, or for all, the oldest first."""
        return sorted((one for (client, _), one in self.made.put.items()
                       if not clients or client in clients),
                      key=lambda one: (one["start"], one["client"]))

    def one(self, hour: int, minute: int) -> dict:
        """The studio's recording of the period that began then."""
        name = ring.segment_name(ring.VIDEO, screen_text_rows.at(hour, minute) + 2)
        return self.made.put[self.made.studio, name]

    @staticmethod
    def is_kept(one: dict) -> bool:
        return bool(one["pictures"]) or one["reason"] is not None \
            or one["start"] == screen_text_rows.at(16, 45) + 2

    @contextlib.contextmanager
    def asked(self):
        """The statements that are run in the block."""
        real = self.texts._connection
        self.texts._connection = standing = Asked(real)
        try:
            yield standing.ran
        finally:
            self.texts._connection = real

    @contextlib.contextmanager
    def nothing_is_opened_under_the_lock(self):
        """Fail where a row is opened in the block while its thread holds the records' lock."""
        real, opened = screen_text._opened, []

        def watched(blob):
            def take():
                if self.store._lock.acquire(blocking=False):
                    self.store._lock.release()
                    opened.append(True)
                else:
                    opened.append(False)
            thread = threading.Thread(target=take)
            thread.start()
            thread.join()
            return real(blob)

        with mock.patch.object(screen_text, "_opened", watched):
            yield
        self.assertEqual(set(opened), {True}, "whether another thread could take the lock then")

    def test_the_day_is_the_one_that_is_described(self):
        states = {}
        for one in self.put():
            states.setdefault(one["client"], []).append(one["state"])
        self.assertEqual({client: len(found) for client, found in states.items()},
                         {self.made.studio: 92, self.made.laptop: 18, self.made.earlier: 18})
        studio = states[self.made.studio]
        self.assertEqual({state: studio.count(state) for state in set(studio)},
                         {"read": 75, "in_part": 12, "unread": 3, "failed": 2})
        self.assertEqual(len(self.made.gone), 4)
        [deletion] = self.store.deletions("acme")
        self.assertEqual((deletion["state"], deletion["recordings"]), ("done", 4))
        self.assertEqual(self.one(9, 30)["reason"], screen_text_rows.REASON)
        self.assertIsNotNone(self.store.client(self.made.earlier).left_at)

    def test_a_window_goes_back_through_the_names_of_a_pairing(self):
        self.assertEqual(screen_text.WINDOW, 200)
        for client in (self.made.studio, self.made.laptop, self.made.earlier):
            put = list(reversed(self.put(client)))
            with mock.patch.object(screen_text, "WINDOW", 10):
                found, before, sizes = [], None, []
                for _ in range(len(put) // 10 + 1):
                    window = self.texts.window(client, [], before)
                    sizes.append(len(window))
                    found += window
                    before = window[-1]["name"]
            self.assertEqual(sizes, [10] * (len(put) // 10) + [len(put) % 10])
            self.assertEqual([{key: one[key] for key in ("name", "start", "end", "state")}
                              for one in found],
                             [{key: one[key] for key in ("name", "start", "end", "state")}
                              for one in put])
            self.assertEqual(self.texts.window(client, []), found)

    def test_a_window_says_of_each_recording_whether_it_has_every_word(self):
        for words in (["qf-20817"], ["qf-2081"], ["count", "suppliers"], ["found", "stock"],
                      ["files", "nowhere"], ["95%"], ["_"], ["'"], ["10:0"], ["Files"], ["%"]):
            with self.subTest(words=words):
                expected = {}
                for one in self.put(self.made.studio):
                    held = {word for picture in one["pictures"] for box in picture["lines"]
                            for word in notes.compared(box["text"]).split()}
                    expected[one["name"]] = all(any(asked in word for word in held)
                                                for asked in words)
                found = {one["name"]: one["has"]
                         for one in self.texts.window(self.made.studio, words)}
                self.assertEqual(found, expected)
                self.assertTrue(all(isinstance(has, bool) for has in found.values()))
                self.assertEqual(any(found.values()), words not in
                                 (["files", "nowhere"], ["95%"], ["'"], ["Files"], ["%"]))
                self.assertFalse(all(found.values()))

    def test_a_recording_of_which_nothing_is_kept_has_no_words_not_even_none(self):
        self.assertEqual({one["name"]: one["has"] for one in
                          self.texts.window(self.made.studio, [])},
                         {one["name"]: self.is_kept(one) for one in self.put(self.made.studio)})

    def test_a_window_is_one_statement_that_goes_by_the_names(self):
        with self.asked() as ran:
            self.texts.window(self.made.studio, ["count", "stock"], "v-20260314T160002.mkv")
        [(question, values)] = ran
        plan = [row["detail"] for row in self.store._connection.execute(
            "EXPLAIN QUERY PLAN " + question, values)]
        self.assertRegex(plan[0], r"\ASEARCH s USING INDEX sqlite_autoindex_segments_1 "
                                  r"\(client=\? AND name>\? AND name<\?\)")
        self.assertRegex(plan[1], r"\ASEARCH t USING INDEX sqlite_autoindex_screen_text_1 "
                                  r"\(client=\? AND name=\?\)")
        self.assertEqual(len(plan), 2, plan)

    def test_each_recording_comes_back_as_it_was_put_in(self):
        for one in self.put():
            found = self.texts.recording(one["client"], one["name"])
            if not self.is_kept(one):
                self.assertIsNone(found)
                continue
            pictures = found.pop("pictures")
            self.assertEqual(found, {key: one[key] for key in one if key != "pictures"})
            for came, put in zip(pictures, one["pictures"], strict=True):
                lines = came.pop("lines")
                self.assertEqual(came, {key: put[key] for key in put if key != "lines"})
                for box, wanted in zip(lines, put["lines"], strict=True):
                    self.assertEqual(box.keys(), wanted.keys())
                    self.assertEqual(box["text"], wanted["text"])
                    for side in ("left", "top", "width", "height"):
                        self.assertLessEqual(abs(box[side] - wanted[side]), 12)
        for client, name in self.made.gone:
            self.assertIsNone(self.texts.recording(client, name))

    def test_nothing_is_opened_while_the_records_are_held(self):
        with self.nothing_is_opened_under_the_lock():
            self.texts.recording(self.made.studio, self.one(10, 0)["name"])
        with self.nothing_is_opened_under_the_lock():
            list(self.texts.read("acme", screen_text_rows.at(9), screen_text_rows.at(9, 20)))
        with self.nothing_is_opened_under_the_lock():       # 15:30, which has no word
            self.texts.recordings("acme")
        with self.nothing_is_opened_under_the_lock():
            self.texts.window(self.made.studio, [])

    def test_the_recordings_of_a_stretch_are_read_the_oldest_first_and_one_at_a_time(self):
        first, last = screen_text_rows.at(10, 30), screen_text_rows.at(11, 55) + P + 5
        put = [one for one in self.put() if self.is_kept(one)]
        end = {(self.made.studio, self.one(11, 55)["name"]): 10}      # nobody knows its end
        wanted = [(one["client"], one["name"]) for one in put if one["start"] < last
                  and one["end"] + end.get((one["client"], one["name"]), 0) >= first]
        found = self.texts.read("acme", first, last)
        self.assertEqual([(one["client"], one["name"]) for one in found], wanted)
        with self.asked() as ran:
            some = self.texts.read("acme", first, last)
            self.assertEqual(ran, [], "nothing is asked before it is wanted")
            next(some)
            asked = len(ran)
            one = next(some)
            self.assertEqual(len(ran), asked + 1)
            self.assertEqual(one, self.texts.recording(one["client"], one["name"]))

    def test_a_recording_may_hold_a_moment_up_to_the_end_of_the_second_in_which_it_ended(self):
        one, after = self.one(8, 0), self.one(8, 5)
        for moment, wanted in ((one["end"] + 0.7, [one, after]), (one["end"] + 1.0, [after])):
            found = self.texts.read("acme", moment, moment + 0.1)
            self.assertEqual([found["name"] for found in found],
                             [wanted["name"] for wanted in wanted])
        last = self.one(11, 55)
        for beyond, wanted in ((10.9, [last["name"]]), (11, [])):
            found = self.texts.read("acme", last["end"] + beyond, last["end"] + 60)
            self.assertEqual([found["name"] for found in found], wanted)

    def test_one_that_goes_while_the_others_are_read_is_passed_over(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "server.db"
        made = screen_text_rows.make(path)
        store = Store(path)
        self.addCleanup(store.close)
        read = store.screen_text.read("acme", screen_text_rows.at(8), screen_text_rows.at(9),
                                      [made.studio])
        first = next(read)
        with store.transaction() as db:
            db.execute("DELETE FROM segments WHERE start = ?", (first["start"] + P,))
        self.assertEqual(next(read)["start"], first["start"] + 2 * P)

    def test_the_recordings_that_overlap_a_stretch_say_how_they_stand(self):
        found = self.texts.recordings("acme")
        put = self.put()
        self.assertEqual(
            found, [{"client": one["client"], "name": one["name"], "start": one["start"],
                     "end": one["end"], "state": one["state"],
                     "wordless": one["start"] == screen_text_rows.at(15, 30) + 2,
                     "pruned": one["start"] == screen_text_rows.at(8) + 2} for one in put])
        one, after = self.one(8, 0), self.one(8, 5)
        for start, end, wanted in ((one["end"] - 0.5, one["end"] + 1, [one, after]),
                                   (one["end"], one["end"] + 1, [after]),
                                   (0, one["start"], []), (0, one["start"] + 0.5, [one]),
                                   (None, after["start"] + 1, [one, after]),
                                   (self.one(16, 55)["start"] + 5, None, [self.one(16, 55)])):
            with self.subTest(start=start, end=end):
                self.assertEqual([found["name"] for found in
                                  self.texts.recordings("acme", start, end)],
                                 [wanted["name"] for wanted in wanted])

    def test_a_question_is_of_one_job_and_can_be_of_some_of_its_pairings(self):
        self.assertEqual(self.texts.recordings("globex"), [])
        self.assertEqual(list(self.texts.read("globex", 0, 2 ** 40)), [])
        both = [self.made.laptop, self.made.earlier]
        for clients in ([self.made.laptop], set(both), []):
            wanted = [one["name"] for one in (self.put(*clients) if clients else [])]
            self.assertEqual([one["name"] for one in
                              self.texts.recordings("acme", clients=clients)], wanted)
            self.assertEqual([one["name"] for one in self.texts.read("acme", 0, 2 ** 40, clients)],
                             [name for name in wanted if name != "v-20260314T142502.mkv"])

    def test_a_bounded_number_of_rows_is_read_for_each_time_that_the_records_are_held(self):
        self.assertEqual(screen_text.PAGE, 2000)
        whole = self.texts.recordings("acme")
        with mock.patch.object(screen_text, "PAGE", 32), self.asked() as ran:
            self.assertEqual(self.texts.recordings("acme"), whole)
        self.assertEqual(len(whole), 128)
        self.assertEqual(len(ran), 5, "four full pages, and one that says that there is no more")
        for question, values in ran:
            self.assertRegex(self.store._connection.execute(
                "EXPLAIN QUERY PLAN " + question, values).fetchone()["detail"],
                r"\ASEARCH s USING INDEX segments_by_job_start \(job=\? AND start>\? "
                r"AND start<\?\)")

    def test_the_source_of_a_moment_is_the_recording_of_which_a_picture_was_read_then(self):
        for one in self.put():
            for picture in one["pictures"]:
                found = self.texts.source("acme", picture["at"], [one["client"]])
                self.assertEqual(found, (one["client"], one["name"])
                                 if picture["state"] == "read" else None)
        at = self.one(9, 0)["pictures"][1]["at"]
        self.assertIsNone(self.texts.source("acme", at + 0.001))
        self.assertIsNone(self.texts.source("acme", at - 0.001))
        self.assertIsNone(self.texts.source("acme", at, [self.made.laptop]))
        self.assertIsNone(self.texts.source("globex", at))

    def test_of_two_files_that_overlap_the_source_is_the_one_that_was_read(self):
        """The last picture of a recording was taken when the next file had begun."""
        one, after = self.one(9, 0), self.one(9, 5)
        at = one["pictures"][-1]["at"]
        self.assertTrue(after["start"] < at < one["end"])
        self.assertEqual(self.texts.source("acme", at), (one["client"], one["name"]))

    def test_how_the_reading_stands_is_there(self):
        self.assertEqual(self.texts.state(), {"engine": screen_text_rows.ENGINE, "sentence": None,
                                              "since": self.made.now})


class OtherTracks(Case):
    def test_only_picture_recordings_are_asked_about(self):
        """A sound recording has no pictures, and a file of a track that the server does not know
        is kept and nothing is done with it."""
        for track in ("a", "u", "w"):
            self.recorded(T0 + 5, track=track)
        self.assertEqual((self.texts.window(self.studio.id, []), self.texts.recordings("acme"),
                          self.texts.due(1, 7)), ([], [], None))
        begun = self.recorded(T0 + 5)
        self.assertEqual([[one["name"] for one in found] for found in
                          (self.texts.window(self.studio.id, []), self.texts.recordings("acme"),
                           [self.texts.due(1, 7)])], [[begun["name"]]] * 3)


class MomentsAfterTheEnd(Case):
    def test_a_picture_that_was_taken_after_the_reported_end_is_found(self):
        """The pictures of a file can run ahead of the clock by which its end was reported."""
        begun = self.recorded(T0, T0 + 100)
        self.texts.write(begun, ENGINE, size=SIZE, chosen=[[104250, 0, 105250, 1]],
                         read=[[104250, []]])
        self.assertEqual(self.texts.source("acme", T0 + 104.25), (begun["client"], begun["name"]))


class OneMomentOfTwoRecordings(Case):
    """The last picture of a recording and the first one of the next can have the same moment. A
    file is named after the whole second in which it began, and that second is the moment of its
    first picture."""

    def follow(self, start: int, earlier, later, last_first: bool = False) -> tuple[str, str]:
        """Have two recordings that follow each other delivered and read, each of one of these
        pairings. The later one is what comes back, in the form of `source`."""
        whole = 1000 * P
        both = [(start, earlier, [[0, 0, whole - 1000, 1], [whole, whole - 1000, whole + 1000, 1]]),
                (start + P, later, [[0, 0, whole, 1]])]
        for began, client, chosen in reversed(both) if last_first else both:
            begun = self.recorded(began, began + P, client)
            self.assertTrue(self.texts.write(begun, ENGINE, size=SIZE, chosen=chosen,
                                             read=[[at, []] for at, *_ in chosen]))
        return later.id, ring.segment_name(ring.VIDEO, start + P)

    def test_the_source_is_the_one_that_began_last(self):
        later = self.follow(T0, self.studio, self.studio)
        self.assertEqual(self.texts.source("acme", T0 + P), later)
        self.assertEqual(self.texts.source("acme", T0),
                         (self.studio.id, ring.segment_name(ring.VIDEO, T0)))

    def test_neither_the_order_of_arrival_nor_that_of_the_identifiers_decides_it(self):
        """The computer was paired anew, and what the earlier pairing had left came with either."""
        pairings = sorted([self.studio, self.paired("studio")], key=lambda client: client.id)
        start = T0 - 10 * DAY
        for earlier, later in (pairings, pairings[::-1]):
            for last_first in (False, True):
                start += DAY
                wanted = self.follow(start, earlier, later, last_first)
                for page in (1, screen_text.PAGE):
                    with self.subTest(earlier=earlier.id < later.id, last_first=last_first,
                                      page=page), mock.patch.object(screen_text, "PAGE", page):
                        self.assertEqual(self.texts.source("acme", start + P), wanted)


class TheRecordsFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"

    def raw(self, *statements):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            for statement in statements:
                raw.execute(statement)
            raw.commit()

    def form(self) -> str:
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return raw.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()[0]

    def test_records_of_the_form_before_open_and_get_the_table(self):
        screen_text_rows.make(self.path)
        self.raw("DROP TABLE screen_text", "DELETE FROM meta WHERE key = 'screen_text'",
                 "DROP TABLE heard",
                 *(f"ALTER TABLE meetings DROP COLUMN {column}"
                   for column in ("open", "over_at", "anew_at")),
                 "DROP TRIGGER deletions_name_statements",
                 "ALTER TABLE deletions DROP COLUMN statements",
                 "ALTER TABLE notes DROP COLUMN wording", "DROP TABLE handouts",
                 "ALTER TABLE deletions DROP COLUMN downloads",
                 "DROP TABLE download_recordings", "DROP TABLE downloads",
                 "DROP TRIGGER deletions_name_work", "ALTER TABLE deletions DROP COLUMN work",
                 *tasks_before.ALL, tasks_before.SOUND,
                 "UPDATE meta SET value = '4' WHERE key = 'schema'")
        store = Store(self.path)
        self.addCleanup(store.close)
        self.assertEqual(self.form(), str(store_module.SCHEMA))
        self.assertEqual({one["state"] for one in store.screen_text.recordings("acme")}, {"unread"})
        self.assertIsNone(store.screen_text.state())

    def test_an_older_jobos_refuses_the_records_afterward_with_its_sentence(self):
        """It would keep words past `keep_days`, and leave what a child that was cut off had in
        its working directory."""
        Store(self.path).close()
        with mock.patch.object(store_module, "SCHEMA", 4), self.assertRaises(StoreError) as refused:
            Store(self.path)
        self.assertEqual((refused.exception.code, str(refused.exception)), (
            "schema", f"{self.path} has schema {store_module.SCHEMA}, and this JobOS reads up to "
                      "4: a newer JobOS wrote it, and that is the one to run"))

    def test_records_of_a_form_above_this_one_are_refused_with_the_stores_sentence(self):
        Store(self.path).close()
        self.raw(f"UPDATE meta SET value = '{store_module.SCHEMA + 1}' WHERE key = 'schema'")
        with self.assertRaises(StoreError) as refused:
            Store(self.path)
        self.assertEqual((refused.exception.code, str(refused.exception)), (
            "schema", f"{self.path} has schema {store_module.SCHEMA + 1}, and this JobOS reads up "
                      f"to {store_module.SCHEMA}: a newer JobOS wrote it, and that is the one to "
                      "run"))


if __name__ == "__main__":
    unittest.main()
