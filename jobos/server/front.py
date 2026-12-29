"""Which window was in front of a recorded computer, as the server's records keep it.

A recorded computer notes each window that comes to the front: the moment, the application and the
title. It writes this log in files, one for each period as for its recordings. What one file says is
a *stretch* here. The table `front` has a row for each window of it, from the moment at which the
window came until the next one came or the stretch ended. No two rows of a pairing hold the same
moment, and a time of which nobody noted anything has no row.

While something was open that is not recorded, the log says so and not what it was. Such a row has
no application, no name and no title.

A title is a word that stood on the screen, and goes as such a word does. The deletion of a stretch
takes out the rows of that time and of the time of every recording that goes with it
(`jobos.server.deletion`). A row that reaches out of it is cut there, since its other part is of
recordings that stay.
"""

from __future__ import annotations

import sqlite3
from typing import Collection, Iterable, NamedTuple

from jobos import ring

REACH = ring.PERIOD + ring.LATE_SECONDS
"""No stretch, and so no row, is longer than this many seconds: as long as a recording can be."""

TABLES = """
CREATE TABLE IF NOT EXISTS front (
    client TEXT NOT NULL REFERENCES clients(id),
    start  REAL NOT NULL,
    until  REAL NOT NULL,
    app    TEXT,        -- as the computer's system calls it, NULL for a time that was left out
    name   TEXT,        -- as a person calls it
    title  TEXT,        -- NULL where the computer keeps no titles
    PRIMARY KEY (client, start)
);
CREATE INDEX IF NOT EXISTS front_by_start ON front (start);
"""

_PUT = "INSERT INTO front (client, start, until, app, name, title) VALUES (?, ?, ?, ?, ?, ?)"


class Stretch(NamedTuple):
    """What one file of the log says: from when to when it was written, in seconds since 1970, and
    its windows in the order in which they were noted, each as the moment at which it came, the
    application, its name and the title. The last three are None for one that was left out."""

    first: float
    last: float
    rows: list[tuple[float, str | None, str | None, str | None]]


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


class Front:
    """The log of the windows of one server, asked for by the pairings of its computers. `store` is
    the server's records, whose one connection and lock everything here goes over."""

    def __init__(self, store):
        self._store = store

    def take(self, client: str, stretches: Iterable[Stretch]) -> None:
        """Keep what these stretches of a pairing say, in the place of all that was kept of their
        time. To take the same ones a second time changes nothing.

        Two files of a computer can share the seconds in which the later one was begun. They are
        taken in the order in which they begin, so what the later one says of these counts. So it
        is within a file whose computer had its clock set back: from the moment on that a window
        names, what was noted before it does not count.

        A stretch ends `LATE_SECONDS` after its period at the latest, as a recording does. A
        computer that slept writes in the file that it had open once more when it wakes, and the
        window that was in front as it fell asleep was not in front until then.
        """
        with self._store.transaction() as db:
            for first, last, rows in sorted(stretches, key=lambda stretch: stretch.first):
                last = min(last, ring.period_end(first) + ring.LATE_SECONDS)
                self.take_out(db, client, first, last)
                until = last
                for at, *window in reversed(rows):
                    begins = max(at, first)
                    if begins < until:
                        db.execute(_PUT, (client, begins, until, *window))
                        until = begins

    def take_out(self, db: sqlite3.Connection, client: str, first: float, last: float) -> None:
        """Take what was kept of a pairing from `first` up to `last` out of the records, in the
        transaction of the caller. A row that reaches out of that time keeps what lies outside."""
        there = "client = ? AND start > ? AND start < ? AND until > ?"
        its = client, first - REACH, last, first
        cut = db.execute(f"SELECT * FROM front WHERE {there} AND (start < ? OR until > ?)",
                         (*its, first, last)).fetchall()
        db.execute(f"DELETE FROM front WHERE {there}", its)
        for _, start, until, *window in cut:
            for begins, ends in ((start, first), (last, until)):
                if begins < ends:
                    db.execute(_PUT, (client, begins, ends, *window))

    def between(self, clients: Collection[str], start: float, end: float) -> list[dict]:
        """The windows that were in front of the computers of these pairings from `start` up to
        `end`, in the order of time and cut at both, so that their lengths can be added up: each
        with `client`, `start`, `until`, `app`, `name`, `title` and `left_out`. Whether a pairing
        exists, and of which job it is, is for the caller to know."""
        rows = self._store._all(
            f"SELECT * FROM front WHERE client IN ({', '.join('?' * len(clients))}) "
            "AND start > ? AND start < ? AND until > ? ORDER BY start, client",
            (*clients, start - REACH, end, start))
        return [{**dict(row), "start": max(row["start"], start), "until": min(row["until"], end),
                 "left_out": row["app"] is None} for row in rows]
