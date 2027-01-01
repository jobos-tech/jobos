"""What an agent prepared for a meeting, as the records keep it.

A preparation is a note of the job of a kind of its own (`jobos.server.notes`), so every agent finds
it with the other notes, and what this module has beside it is for which meeting it is. It is made
once for a meeting. One that is made again takes the place of the older one, and keeps what the
person had corrected in it. Which meeting that is, its title and its begin say. A meeting that was
moved in the calendar since takes its preparation along.

Nobody has said what a preparation says: an agent drafted it. So nothing can rest on one
(`jobos.server.rests`), and it goes a week after its meeting, before anybody takes it for something
that was said.

**How it goes with what it was made of.** It is written from everything that the agent found in the
records, and names only what it quotes. So a deletion takes every preparation that was made since
the deleted time began, and the removal of a note or of a statement takes those that name it. It can
be made again from what is left.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Iterable

from jobos.server import clock, forgetting
from jobos.server.notes import TITLE_LIMIT, compared
from jobos.server.refused import Refused

KIND = "preparation"

KEEP_SECONDS = 7 * 86400
"""How long after its meeting a preparation is kept."""

EARLY, LATE = 900, 7200
"""How many seconds before its meeting and after its begin a call is the one that a preparation is
for. People come early, and a meeting begins late."""

CORRECTIONS, LONGEST = 20, 500
"""How many corrections a preparation has, and how many characters each."""

CORRECTED = "## What you corrected"
"""The heading of the last part of a preparation."""

TABLES = """
CREATE TABLE IF NOT EXISTS preparations (
    job         TEXT NOT NULL,
    note        TEXT NOT NULL,
    title       TEXT NOT NULL,          -- of the meeting
    start       REAL,                   -- when it begins, NULL where nobody has said
    made        REAL NOT NULL,          -- when it was kept: what was recorded up to then can be
                                        -- in it
    rests_on    TEXT NOT NULL,          -- the notes and the statements that it quotes, as JSON
    corrections TEXT NOT NULL,          -- as JSON, the oldest first
    PRIMARY KEY (job, note),
    FOREIGN KEY (job, note) REFERENCES notes (job, id) ON DELETE CASCADE
);
"""

GONE = ("Something that was recorded or noted was deleted while your agent was at this, so nothing "
        "was kept. Ask for it once more.")


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    connection.execute(TABLES)


class Preparations:
    """The preparations of every job. `store` is the server's records, whose one connection and lock
    guard every statement here. Whether a job exists is for the caller to know."""

    def __init__(self, store):
        self._store = store

    def of(self, job: str, title: str, start: float | None) -> dict | None:
        """The preparation for a meeting: its `note` with `text`, for when it was `made`, and its
        `corrections`. `start` is None for a meeting of which nobody has said when it begins, and
        then it is the one that was made last."""
        return next((self._told(row) for row in self._rows(job) if row["start"] == start
                     and compared(row["title"]) == compared(title)), None)

    def moved(self, db: sqlite3.Connection, job: str, title: str, start: float,
              now: float) -> None:
        """Have what was prepared for a meeting be for its new time, also in the name of its note.
        In the transaction that takes a new reading of the week (`calendar_weeks`): once the older
        time is over, nobody can tell a meeting that was moved from one that took place."""
        held = self.of(job, title, start)
        if held is None or self.of(job, title, now):
            return
        name = called(held["title"], now, clock.of(self._store, job))
        self._store.notes.put(db, job, KIND, name, held["text"], held["note"])
        db.execute("UPDATE preparations SET start = ? WHERE job = ? AND note = ?",
                   (now, job, held["note"]))

    def every(self, job: str) -> list[dict]:
        """The preparations of a job as `of` gives one, the one that was made last first."""
        return [self._told(row) for row in self._rows(job)]

    def at(self, job: str, moment: float) -> dict | None:
        """The preparation for the meeting that goes on in a call which began at this moment, None
        where nothing was prepared for it: that for the meeting whose begin is the nearest, and else
        the newest for one of which nobody has said when it begins."""
        rows = self._rows(job)
        near = [row for row in rows if row["start"] is not None
                and row["start"] - EARLY <= moment < row["start"] + LATE]
        other = [row for row in rows if row["start"] is None
                 and moment - LATE <= row["made"] <= moment + LATE]
        for row in sorted(near, key=lambda row: abs(row["start"] - moment)) + other:
            return self._told(row)
        return None

    def keep(self, job: str, title: str, start: float | None, name: str, text: str,
             rests_on: Iterable[str], since: int) -> dict:
        """Keep what an agent wrote for a meeting, in the place of what there was for it, and return
        it as `of` does. `name` is the title of the note, and `since` the newest deletion
        (`forgetting.newest`) before the agent was asked. Where something was deleted since, or one
        of the notes and statements is gone on which it rests, nothing is kept and `Refused` says
        so: its words can stand in the text."""
        rests_on = sorted(set(rests_on))
        with self._store.transaction() as db:
            if forgetting.newest(db, job) != since or not all(
                    _is_there(db, job, one) for one in rests_on):
                raise Refused(409, "gone", GONE)
            held = self.of(job, title, start)
            corrections = held["corrections"] if held else []
            note = self._store.notes.put(db, job, KIND, name[:TITLE_LIMIT],
                                         _with(text, corrections), held and held["note"])
            db.execute("INSERT OR REPLACE INTO preparations (job, note, title, start, made, "
                       "rests_on, corrections) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (job, note, title, start, self._store.clock(), json.dumps(rests_on),
                        json.dumps(corrections)))
            return self._told(self._row(db, job, note))

    def correct(self, job: str, note: str, words: str) -> dict:
        """Add what the person says is otherwise, and return the preparation. It stands at its end,
        and holds for each later one for this meeting. Refused where it is gone, and where it has as
        many as there can be."""
        with self._store.transaction() as db:
            row = self._row(db, job, note)
            if row is None:
                raise Refused(404, "no_note", "That preparation is not there any more.")
            corrections = json.loads(row["corrections"])
            if len(corrections) >= CORRECTIONS:
                raise Refused(409, "too_many", f"This has {CORRECTIONS} corrections already, and "
                                               "no room for more.")
            words = " ".join(words.split())[:LONGEST]
            text = row["text"] + ("" if corrections else f"\n\n{CORRECTED}") + f"\n- {words}"
            self._store.notes.put(db, job, KIND, row["name"], text, note)
            db.execute("UPDATE preparations SET corrections = ? WHERE job = ? AND note = ?",
                       (json.dumps([*corrections, words]), job, note))
            return self._told(self._row(db, job, note))

    def _rows(self, job: str) -> list[sqlite3.Row]:
        """The preparations of a job, the one that was made last first."""
        return self._store._all(f"{_ROW} WHERE p.job = ? ORDER BY p.made DESC, p.note", (job,))

    @staticmethod
    def _row(db: sqlite3.Connection, job: str, note: str) -> sqlite3.Row | None:
        return db.execute(f"{_ROW} WHERE p.job = ? AND p.note = ?", (job, note)).fetchone()

    @staticmethod
    def _told(row: sqlite3.Row) -> dict:
        return {**{key: row[key] for key in ("note", "title", "start", "made", "name", "text")},
                "corrections": json.loads(row["corrections"])}

    # How it goes

    @staticmethod
    def would_go(db: sqlite3.Connection, job: str, since: float) -> list[dict]:
        """The preparations that were made from this moment on and can hold words of what was
        recorded then, each with the `id` and the `title` of its note."""
        return [{"id": row["note"], "title": row["name"]} for row in db.execute(
            f"{_ROW} WHERE p.job = ? AND p.made >= ? ORDER BY p.made", (job, since))]

    def removed(self, db: sqlite3.Connection, job: str, *identifiers: str) -> list[str]:
        """Take those out that quote one of these notes and statements, which are removed in the
        same transaction. -> The titles of their notes, the oldest first."""
        gone = [row for row in db.execute(f"{_ROW} WHERE p.job = ? ORDER BY p.made", (job,))
                if not set(identifiers).isdisjoint(json.loads(row["rests_on"]))]
        self.remove(db, job, [row["note"] for row in gone])
        return [row["name"] for row in gone]

    def expire(self) -> int:
        """Delete those whose meeting was more than `KEEP_SECONDS` ago, in every job. One of which
        nobody has said when it begins counts from when it was made. Returns how many went."""
        before = self._store.clock() - KEEP_SECONDS
        with self._store.transaction() as db:
            old = db.execute("SELECT job, note FROM preparations WHERE COALESCE(start, made) < ?",
                             (before,)).fetchall()
            for job, note in old:
                self.remove(db, job, [note])
        return len(old)

    @staticmethod
    def remove(db: sqlite3.Connection, job: str, notes: Iterable[str]) -> None:
        """Remove the notes of these preparations, in the transaction of the caller. What is kept
        here of each goes with its note, by the table's own rule."""
        db.executemany("DELETE FROM notes WHERE job = ? AND id = ?", [(job, one) for one in notes])


_ROW = ("SELECT p.*, n.title AS name, n.text AS text FROM preparations p "
        "JOIN notes n ON n.job = p.job AND n.id = p.note")


def _is_there(db: sqlite3.Connection, job: str, identifier: str) -> bool:
    """Whether the job has a note or a statement with this identifier. No two of them share one."""
    return any(db.execute(f"SELECT 1 FROM {table} WHERE job = ? AND id = ?",
                          (job, identifier)).fetchone() for table in ("notes", "statements"))


def _with(text: str, corrections: list[str]) -> str:
    """A text with the corrections of the person behind it."""
    return "\n".join([text, "", CORRECTED, *(f"- {one}" for one in corrections)]) \
        if corrections else text


def called(title: str, start: float | None, by: clock.Clock) -> str:
    """The title of the note for a meeting: "Stand-up, 2026-12-28 09:00"."""
    when = "" if start is None else f", {by.written(start, '%Y-%m-%d %H:%M')}"
    return f"{title[:TITLE_LIMIT - len(when)]}{when}"
