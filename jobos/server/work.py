"""The names of a day's work: pieces of work, each with a number, a title, its time, and a sentence for
each day on which it was worked on.

A piece goes on over as many days as it takes. Its time is kept in rows (`work_times`), and each row
is time that counts: whole minutes that one pairing recorded. A stretch with a gap inside is two
rows. So the length of anything is the sum of its rows, and no second number can differ from it. No
two rows of a job hold the same minute, which whoever writes one makes sure of in the transaction
that writes. A row without a piece is time that somebody took out of every piece, or that the daily
pass was shown and left without a name.

The day of a row and that of a sentence are worked out from their minutes by the clock of the job. A
job that gets another time zone keeps its hours, and some of them move to the day before or after,
as its recordings do.

A piece that was joined to another one counts to that one on every day and keeps its own rows, its
title and its sentences. Whoever reads follows `part_of` (`Work.rows`), so nothing has to be brought
back when the two are taken apart.

A title and a sentence say for which time they were given (`rests`). The time of a piece changes
afterward, and a name can still have come from what stood on the screen in a stretch that is in
another piece by now.
"""

from __future__ import annotations

import sqlite3

from jobos.server.refused import Refused

# Times are seconds since 1970. Those of a stretch are whole minutes. `rests` is a list of
# `[client, from, to]` as JSON. For the title that an agent gave these are the times of the entry
# with which it began the piece, for one that the person gave all that the piece had at that moment,
# and for a sentence the times of its piece on that day. The tables do not refer to each other with
# `REFERENCES`: what is left of them is written anew when something is taken out of the records.
TABLES = """
CREATE TABLE IF NOT EXISTS work (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,     -- which a person and an agent say
    job      TEXT NOT NULL REFERENCES jobs(slug),
    title    TEXT NOT NULL,
    was      TEXT,                                  -- an agent's title that the person replaced
    writer   TEXT NOT NULL,                         -- of the title: person, pass, chat or mcp
    rests    TEXT NOT NULL,
    part_of  INTEGER,                               -- the piece to which it was joined
    joined   TEXT,                                  -- who joined it or took it apart
    counts   INTEGER NOT NULL DEFAULT 1,            -- 0 for what is no work
    counted  TEXT,                                  -- who said that it is none, or that it is
    made     REAL NOT NULL,
    changed  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS work_times (
    job      TEXT NOT NULL REFERENCES jobs(slug),
    start    INTEGER NOT NULL,
    until    INTEGER NOT NULL,
    client   TEXT NOT NULL REFERENCES clients(id),  -- the pairing that spoke for these minutes
    work     INTEGER,                               -- NULL for time in no piece
    writer   TEXT NOT NULL,
    was      INTEGER,                               -- the piece out of which it was taken
    at       REAL NOT NULL,                         -- when it was written
    PRIMARY KEY (job, start)
);
CREATE TABLE IF NOT EXISTS work_sentences (
    work     INTEGER NOT NULL,
    at       INTEGER NOT NULL,                      -- the first minute of which it tells
    rests    TEXT NOT NULL,
    text     TEXT NOT NULL,
    writer   TEXT NOT NULL,
    written  REAL NOT NULL,
    PRIMARY KEY (work, at)
);
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def _ends(db: sqlite3.Connection, job: str) -> dict[int, int]:
    """For each piece of the job the one to which its time counts: the last one that `part_of` leads
    to, or itself."""
    into = {row["id"]: row["part_of"]
            for row in db.execute("SELECT id, part_of FROM work WHERE job = ?", (job,))}
    found = {}
    for piece in into:
        end = piece
        while into[end] is not None:
            end = into[end]
        found[piece] = end
    return found


class Work:
    """The pieces of work of one server, asked for one job at a time. `store` is the server's records,
    whose one connection and lock everything here goes over.

    `db` is that connection within a transaction of `Store.transaction`."""

    def __init__(self, store):
        self._store = store

    def rows(self, db: sqlite3.Connection, job: str, first: int, last: int) -> list[dict]:
        """The rows of time that hold a minute from `first` up to `last`, whole and the oldest first.
        Each has its `start`, its `until`, the `client`, the piece `work` that it belongs to, its
        `writer`, `was`, and in `counts_to` the piece to which it counts, None for time in none."""
        ends = _ends(db, job)
        return [{**dict(row), "counts_to": ends.get(row["work"])} for row in db.execute(
            "SELECT start, until, client, work, writer, was FROM work_times "
            "WHERE job = ? AND start < ? AND until > ? ORDER BY start", (job, last, first))]

    def one(self, db: sqlite3.Connection, job: str, piece: int) -> dict:
        """The row of a piece of work. Raises `Refused` with `no_piece` for a number that no piece of
        this job has."""
        try:
            row = db.execute("SELECT * FROM work WHERE job = ? AND id = ?", (job, piece)).fetchone()
        except OverflowError:       # a larger number than SQLite has
            row = None
        if row is None:
            raise Refused(404, "no_piece", f"This job has no piece of work {piece}. Its pieces are "
                                           "listed under `pieces`.")
        return dict(row)
