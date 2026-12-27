"""The record of what was changed of a job: a line for each change that the page can make, which
says when it was made, by which way, and what was changed.

The change itself leaves the line, whichever way it was made:

- `page`: a browser that is signed in to the page (`jobos.server.page.CHANGES`);
- `command`: a `jobos server` command, which opens the records itself;
- `program`: a request with the owner token, as the tools of a job's agent make them;
- `server`: the server, at the end of something that was asked for. Nothing leaves such a line yet.

What only a command can do leaves none. Neither does what the records do by themselves, as they
close a task when they read that its draft was sent: nobody asked for that change. Deletions have a
record of their own (`jobos.server.deletion`).

A line names a thing as the records name it, and never holds what somebody typed or sent: no text,
no value, no description and no address. Lines are kept for good. A deletion of a stretch leaves
them alone, because nothing in them was made of a recording.
"""

from __future__ import annotations

import sqlite3
import threading

TABLES = """
CREATE TABLE IF NOT EXISTS changes (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    at     REAL NOT NULL,      -- seconds since 1970, the server's clock
    way    TEXT NOT NULL,      -- page, command, program, server
    job    TEXT NOT NULL REFERENCES jobs(slug),
    what   TEXT NOT NULL,      -- a word of `changes.WHAT`
    name   TEXT NOT NULL       -- the thing, as a task's number
);
"""

WHAT = {
    "task_closed": "closed the task {}",
}
"""The words for what was changed, each with the sentence in which it is printed. `{}` stands for
the name of the thing. A word that a later JobOS wrote is not here."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def made(db: sqlite3.Connection, at: float, way: str, what: str, job: str, name: str) -> int:
    """Write one line and return its number, which no other line ever has.

    `db` is the connection within the transaction that makes the change, so that there is no
    change without its line and no line without its change. `name` comes from the records and
    never from the request.
    """
    return db.execute("INSERT INTO changes (at, way, job, what, name) VALUES (?, ?, ?, ?, ?)",
                      (at, way, job, what, name)).lastrowid


class Changes:
    """The lines as they are read, over the one connection of the server's records and its lock."""

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock):
        self._connection = connection
        self._lock = lock

    def listed(self, job: str | None = None, limit: int = 50) -> list[dict]:
        """The newest `limit` lines, the newest first: those of one job, or without it of all.
        Each is `{"number", "at", "way", "job", "what", "name"}`."""
        of, values = ("", ()) if job is None else ("WHERE job = ? ", (job,))
        with self._lock:
            rows = self._connection.execute(
                f"SELECT number, at, way, job, what, name FROM changes {of}"
                "ORDER BY number DESC LIMIT ?", (*values, limit)).fetchall()
        return [dict(row) for row in rows]
