"""The words of the recorded sound, as the server's records keep them: file by file.

What was heard in one sound file is one row of the table `heard`. The row belongs to the delivery
that was heard, which `segments` names by its SHA-256. So it goes in the transaction that takes the
file's own row out of the records, and in the one that notes a delivery of other bytes under the
same name. And no row is written for a delivery that `segments` does not name any more, whatever is
still at work on it.

A row holds nothing of the files beside its own: a file that goes or is replaced changes no other
file's words, and no other file is heard again for it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

TABLES = """
CREATE TABLE IF NOT EXISTS heard (
    client   TEXT NOT NULL,
    name     TEXT NOT NULL,         -- of the sound file, as in `segments`
    job      TEXT NOT NULL,
    start    INTEGER NOT NULL,
    sha256   TEXT NOT NULL,         -- the delivery that was heard
    turns    TEXT,                  -- as JSON, NULL for a file that could not be heard
    seconds  REAL,                  -- of sound that the file gave when it was decoded
    digest   TEXT,                  -- of its turns, NULL where nobody said a word
    engine   TEXT,
    model    TEXT,
    language TEXT,
    made_at  REAL NOT NULL,
    tries    INTEGER NOT NULL,      -- how often it could not be heard
    reason   TEXT,                  -- why not, the last time
    gave_way INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (client, name),
    FOREIGN KEY (client, name) REFERENCES segments (client, name) ON DELETE CASCADE
);
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def digest(turns: list[dict]) -> str | None:
    """The SHA-256 over the words of one file, in one written form: for each turn its side, its
    start and its end in hundredths of a second from the file's beginning, and its text. None
    where nothing was said."""
    if not turns:
        return None
    said = [[turn["side"], round(turn["start"] * 100), round(turn["end"] * 100), turn["text"]]
            for turn in turns]
    return hashlib.sha256(json.dumps(said, separators=(",", ":")).encode()).hexdigest()


class Heard:
    """What the records of one server hold of the words in its sound files. `store` is the records,
    whose connection and lock everything here goes over.

    A `file` is a row of `segments`, or its `client`, `name` and `sha256`: one delivery of a file.
    """

    def __init__(self, store):
        self._store = store

    def row(self, client: str, name: str) -> dict | None:
        """What is kept of a file, None where nothing is."""
        row = self._store._one("SELECT * FROM heard WHERE client = ? AND name = ?",
                               (client, name))
        return dict(row) if row is not None else None

    def write(self, file: dict, made: dict) -> bool:
        """Keep what was heard in a file: its `turns`, each with `start` and `end` in seconds from
        the file's beginning, `side` and `text`; the `seconds` of sound that it gave; and the
        `engine`, the `model` and the `language`. Returns whether it was kept. It is not where the
        records hold another delivery of the file by now, or none."""
        with self._store.transaction() as db:
            return self._put(db, file, {
                "turns": json.dumps(made["turns"]), "digest": digest(made["turns"]),
                **{key: made[key] for key in ("seconds", "engine", "model", "language")},
                "tries": 0})

    def failed(self, file: dict, reason: str) -> bool:
        """Note that a file could not be heard, with the `reason` in one sentence. Returns whether
        it was noted, as `write` does."""
        with self._store.transaction() as db:
            before = db.execute("SELECT tries FROM heard WHERE client = ? AND name = ?",
                                (file["client"], file["name"])).fetchone()
            return self._put(db, file, {"tries": (before["tries"] if before else 0) + 1,
                                        "reason": reason})

    def _put(self, db: sqlite3.Connection, file: dict, values: dict) -> bool:
        """Write the row of a file anew, where `segments` still names this delivery of it."""
        named = db.execute("SELECT job, start FROM segments WHERE client = ? AND name = ? "
                           "AND sha256 = ?",
                           (file["client"], file["name"], file["sha256"])).fetchone()
        if named is None:
            return False
        row = {**{key: file[key] for key in ("client", "name", "sha256")}, **dict(named),
               "made_at": self._store.clock(), **values}
        db.execute(f"INSERT OR REPLACE INTO heard ({', '.join(row)}) "
                   f"VALUES ({', '.join('?' * len(row))})", list(row.values()))
        return True
