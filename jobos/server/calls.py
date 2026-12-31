"""When there was a call at a recorded computer, as the server's records keep it.

With each report and each recording that it delivers, a computer tells of its last call: since when
it goes on, and when it ended (`timeline.call`). Its last report holds that one alone. The table
`calls` has each that was told of, because the sound of a call is judged when its recordings have
come, and again for as long as the meetings of those days are looked for (`jobos.server.meetings`).
Nothing is there of a call that an older recorder saw, or of an earlier one of several that a
computer had while it could not reach the server.

A row says when, and neither who called nor with which program. The deletion of a stretch takes out
its time and that of the recordings that go with it, and keeps the rest of a call. A computer goes
on telling of its last call afterward, so what was deleted is left out each time it does.
"""

from __future__ import annotations

import sqlite3
from typing import Iterable

from jobos.server.front import without

TABLE = """CREATE TABLE IF NOT EXISTS calls (
    client TEXT NOT NULL REFERENCES clients(id),
    since  INTEGER NOT NULL,
    until  INTEGER NOT NULL,    -- of one that goes on, when the computer last said so
    PRIMARY KEY (client, since)
)"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    connection.execute(TABLE)


class Calls:
    """The calls of one server, asked for by the pairings of its computers. `store` is the server's
    records, whose one connection and lock everything here goes over."""

    def __init__(self, store):
        self._store = store

    def note(self, client: str, call: dict | None) -> None:
        """Keep what a computer says of its last call (`timeline.call`), None where it says nothing
        of one, in the place of what it said of the same call before. One that goes on is known to
        do so up to now, by the clock of this computer."""
        if call is None:
            return
        from jobos.server import deletion       # which imports the records, and these this module

        since, until = call["since"], call["ended"]
        if until is None:
            until = int(self._store.clock())
        with self._store.transaction() as db:
            db.execute("DELETE FROM calls WHERE client = ? AND since = ?", (client, since))
            self._put(db, client, without(since, until, deletion.taken(self._store, client)))

    def of(self, client: str, first: int,
           gone: Iterable[tuple[int, int]] = ()) -> list[tuple[int, int]]:
        """From when to when each call of a pairing went on that had not ended by `first`, in their
        order, without the times that are `gone`."""
        rows = self._store._all("SELECT since, until FROM calls WHERE client = ? AND until > ? "
                                "ORDER BY since", (client, first))
        return [part for row in rows for part in without(*row, gone)]

    def take_out(self, db: sqlite3.Connection, client: str, first: int, last: int) -> None:
        """Take the time from `first` up to `last` out of the calls of a pairing, in the transaction
        of the caller."""
        there = "FROM calls WHERE client = ? AND since < ? AND until > ?", (client, last, first)
        rows = db.execute(f"SELECT since, until {there[0]}", there[1]).fetchall()
        db.execute(f"DELETE {there[0]}", there[1])
        for row in rows:
            self._put(db, client, without(*row, [(first, last)]))

    @staticmethod
    def _put(db: sqlite3.Connection, client: str, parts: list[tuple[int, int]]) -> None:
        db.executemany("INSERT OR REPLACE INTO calls (client, since, until) VALUES (?, ?, ?)",
                       [(client, *part) for part in parts])
