"""The list of the tables of the records in `jobos.server.deletion`: it names every table there is,
and says of each what a deletion does with it."""

import json
import unittest
from datetime import datetime

from jobos.server import clock, deletion, transcribe
from jobos.server.front import Stretch
from tests.care_records_case import P, T0, Case

OF_A_DELETION = {"deletions", "deletion_work", "deleted"}

WORDS = {"tasks": "what", "drafts": "text", "autopilot_turns": "what || said",
         "workstreams": "title || covers", "workstream_moves": "reason",
         "autopilot_tasks": "reason"}
"""The tables whose rows stay and lose words, each with a column that has some."""


class Tables(Case):
    def tables(self) -> set[str]:
        """The tables of the records, without those that SQLite keeps for itself."""
        return {name for name, in self.store._connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}

    def rows(self, table: str) -> list[tuple]:
        return [tuple(row) for row in self.store._connection.execute(f"SELECT * FROM {table}")]

    def test_every_table_is_named_as_one_that_loses_the_stretch_or_as_one_that_is_kept(self):
        """A new table fails here until somebody has decided what a deletion does with it. Where
        it holds something that was made of recordings, a deletion has to remove that."""
        removed, kept = set(deletion.REMOVED), set(deletion.KEPT)
        self.assertEqual(self.tables() - removed - kept, set(), "nobody has decided on these")
        self.assertEqual((removed | kept) - self.tables(), set(), "there are no such tables")
        self.assertEqual(removed & kept, set())
        for table, why in {**deletion.REMOVED, **deletion.KEPT}.items():
            self.assertTrue(why, f"there is no reason for {table}")

    def filled(self, table: str) -> None:
        """Have the table hold a row, whatever its columns mean."""
        values = {"job": "acme", "client": self.client.id, "task": 1, "kind": "chat"}
        columns = self.store._connection.execute(f"PRAGMA table_info({table})").fetchall()
        row = [values.get(name, 1 if kind in ("INTEGER", "REAL") else "x")
               for _, name, kind, *_ in columns]
        with self.store.transaction() as db:
            db.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", row)

    def stated(self, meeting: dict) -> None:
        """Have somebody read the meeting for statements and write one, which is corrected."""
        turn = {"start": 5.0, "end": 9.0, "side": "me", "text": "So we start on Monday."}
        for file in self.store.segments("acme", meeting["start"], meeting["end"]):
            self.store.heard.write(file, {"turns": [turn], "seconds": 300.0, "engine": "command",
                                          "model": None, "language": "en"})
        [answer] = self.store.statements.write("acme", {
            "writer": "chat", "meeting": meeting["id"], "whole": True,
            "wording": transcribe.wording(self.store, self.data,
                                          self.store.meeting("acme", meeting["id"])),
            "statements": [{"kind": "decision", "text": "It starts.",
                            "quote": "we start on Monday"}]}, self.data,
            clock.by_zone("acme", "UTC"))["answers"]
        self.store.statements.correct("acme", answer["written"]["id"],
                                      {"text": "It starts on Monday."}, "command")

    def test_the_first_lose_what_the_stretch_holds_and_the_others_nothing(self):
        self.client = self.paired()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        first, last = T0, T0 + 12 * P
        self.written("day", "Saturday", day=f"{datetime.fromtimestamp(T0):%Y-%m-%d}")
        self.store.screen_text.write(self.store.segments("acme")[0], "example 1.0")
        self.store.heard.failed(self.store.segments("acme")[0], "It could not be read.")
        self.stated(meeting)
        with self.store.transaction() as db:
            db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries) "
                       "VALUES ('acme', ?, ?, ?, ?, 1)",
                       (self.client.id, meeting["id"], meeting["start"] + 5, meeting["end"] - 5))
        with self.store.transaction() as db:
            db.execute("INSERT INTO downloads (number, job, clients, first, last, state, bytes, "
                       "count, done, asked_at) VALUES (1, 'acme', '[]', 0, 1, 'waiting', 1, 1, 0, "
                       "0)")
            db.execute("INSERT INTO download_recordings VALUES (1, ?, ?)",
                       (self.client.id, self.store.segments("acme")[0]["name"]))
            rests = json.dumps([[self.client.id, first, last]])
            db.execute("INSERT INTO work (id, job, title, writer, rests, made, changed) "
                       "VALUES (1, 'acme', 'The plan', 'pass', ?, 1, 1)", (rests,))
            db.execute("INSERT INTO work_times VALUES ('acme', ?, ?, ?, 1, 'pass', NULL, 1)",
                       (first, last, self.client.id))
            db.execute("INSERT INTO work_sentences VALUES (1, ?, ?, 'Made it.', 'pass', 1)",
                       (first, rests))
            db.execute("INSERT INTO tasks (id, job, source, conversation, message, version, "
                       "author, text, quote, files, images, state, filed_at, what) VALUES (1, "
                       "'acme', 'teams', '1', '1', 1, 'Ben Sample', 'When?', '', '[]', 0, 'ready', "
                       "0, 'The day')")
            db.execute("INSERT INTO drafts (job, source, task, conversation, text, state, "
                       "created_at) VALUES ('acme', 'teams', 1, '1', 'On Monday.', 'ready', 0)")
            db.execute("INSERT INTO draft_sources (task, round, number, job, kind, client, at, "
                       "until, quote) VALUES (1, 1, 1, 'acme', 'meeting', ?, ?, ?, 'on Monday')",
                       (self.client.id, first + 5, first + 9))
            db.execute("INSERT INTO bots (job, number, name, connected_at) "
                       "VALUES ('acme', 1, 'acme_example_bot', 0)")
            db.execute("INSERT INTO bot_messages (number, job, kind, key, part, least, quiet, "
                       "made_at, until) VALUES (1, 'acme', 'name', '1', 'live', 'owner', 0, 0, 1)")
            db.execute("INSERT INTO bot_words VALUES (1, 'Somebody said: on Monday')")
            db.execute("INSERT INTO autopilot_turns (id, job, task, way, state, asked_at, how, "
                       "what, said) VALUES (1, 'acme', 1, 'page', 'over', 0, 'done', 'Counted "
                       "it.', 'It is counted.')")
            db.execute("INSERT INTO workstreams (id, job, title, covers, opened_by, opened_at, "
                       "open_since) VALUES (1, 'acme', 'The plan', 'When it starts.', 'agent', 0, "
                       "0)")
            db.execute("INSERT INTO workstream_moves (job, task, workstream, who, at, reason) "
                       "VALUES ('acme', 1, 1, 'agent', 0, 'It is about the plan.')")
            db.execute("INSERT INTO autopilot_tasks (task, job, agent, reason) VALUES (1, 'acme', "
                       "1, 'The numbers are in the sheet.')")
        self.store.front.take(self.client.id, [Stretch(
            T0, T0 + P, [(T0, "app", "App", "Title")], [(T0 + 60, T0 + P)])])
        days = [f"2026-03-{day:02}" for day in range(9, 16)]
        for given in ({"days": days, "from": "00:00", "to": "24:00", "meetings": [
                           {"title": "The plan", "day": days[0], "begin": "09:00"}]},
                      {"days": [f"2026-03-{day}" for day in range(16, 23)],
                       "unreadable": "It is too small."}):
            self.store.calendar.keep("acme", self.client.id, T0 + 60, given)
        self.store.preparations.keep("acme", "The plan", None, "The plan", "Say this.", [], 0)
        self.store.calls.note(self.client.id, {"since": first + 5, "ended": last - 5})
        for table in deletion.KEPT:
            if table not in OF_A_DELETION and not self.rows(table):
                self.filled(table)
        for table in {**deletion.REMOVED, **deletion.KEPT}:
            if table not in OF_A_DELETION:
                self.assertTrue(self.rows(table), f"{table} has no row, so nothing is shown of it")
        kept = {table: self.rows(table) for table in deletion.KEPT if table not in OF_A_DELETION}
        days = [note["id"] for note in self.plan(first, last)["plan"]["day_notes"]]
        self.assertEqual(self.delete(first, last, day_notes=days)["unfinished"], 0)
        self.assertEqual({table: self.rows(table) for table in deletion.REMOVED.keys() - WORDS},
                         dict.fromkeys(deletion.REMOVED.keys() - WORDS, []))
        for table, column in WORDS.items():
            [row] = self.store._connection.execute(f"SELECT {column} FROM {table}")
            self.assertEqual(tuple(row), ("",), table)
        self.assertEqual({table: self.rows(table) for table in kept}, kept)
        self.assertEqual({table: len(self.rows(table)) for table in OF_A_DELETION},
                         {"deletions": 1, "deletion_work": 0, "deleted": 12})

    def test_of_the_notes_a_fact_a_document_and_the_brief_are_kept(self):
        client = self.paired()
        self.deliver(client, T0, T0 + 299)
        kept = [self.written(kind, f"The {kind}")["id"] for kind in ("brief", "fact", "document")]
        day = self.written("day", "Saturday", day=f"{datetime.fromtimestamp(T0):%Y-%m-%d}")["id"]
        self.assertEqual(self.delete(T0 + 10, T0 + 20, day_notes=[day, *kept])["notes"], 1)
        self.assertEqual(sorted(note["id"] for note in self.store.notes.listed("acme")[0]),
                         sorted(kept))

    def test_what_a_pass_of_a_package_keeps_is_not_touched(self):
        """`docs/passes.md`: JobOS deletes nothing in it."""
        client = self.paired()
        self.deliver(client, T0, T0 + 299)
        own = self.data / "passes" / "example" / f"v-{T0}.txt"
        own.parent.mkdir(parents=True)
        own.write_text("what the pass made of a recording")
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(own.read_text(), "what the pass made of a recording")


if __name__ == "__main__":
    unittest.main()
