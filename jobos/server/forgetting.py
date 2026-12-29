"""What the replies to colleagues rest on.

An agent drafts a reply (`jobos.server.tasks`) from what was said in a meeting, what stood on a
screen, what a note or a statement says and what was written in the chat. A row of `draft_sources`
is one such thing: the place, and the words that stand there. The reply repeats them, so whoever
deletes the place has to find the reply.

The table takes no row by which that could not be done. A meeting and a screen have their computer
and their time, a note and a statement have their identifier, and there is no other kind: a
deletion would pass over one that it does not know.
"""

from __future__ import annotations

import sqlite3
from operator import itemgetter
from typing import Any, Callable, Iterable

from jobos import ring
from jobos.server import statements

# Times are seconds since 1970. `at` and `until` are those of the words in a meeting
# (`statements.Place`), and of a screen `at` is the moment of the picture that was read. `earliest`
# is the beginning of a meeting whose transcript was made as a whole: its times run late, and the
# words were said at some moment from then on (`jobos.server.statements`). `title` is that of the
# window. The title of a note is looked up by its identifier, so that it is in one place alone.
TABLES = """
CREATE TABLE IF NOT EXISTS draft_sources (
    task      INTEGER NOT NULL REFERENCES tasks(id),
    round     INTEGER NOT NULL,             -- of its drafts, 0 for what is missing or to be done
    number    INTEGER NOT NULL,             -- 1, 2, 3, as they are shown
    job       TEXT NOT NULL,
    kind      TEXT NOT NULL,                -- chat, meeting, screen, note, statement
    client    TEXT REFERENCES clients(id),  -- of a meeting and a screen
    at        REAL,
    until     REAL,
    earliest  REAL,
    side      TEXT,                         -- of a meeting: me or them
    title     TEXT,                         -- of a screen
    note      TEXT,
    statement TEXT,
    message   TEXT,
    quote     TEXT NOT NULL,                -- the passage in the words of the place itself
    PRIMARY KEY (task, round, number),
    CHECK (CASE kind
        WHEN 'chat' THEN 1
        WHEN 'meeting' THEN client IS NOT NULL AND at IS NOT NULL AND until IS NOT NULL
        WHEN 'screen' THEN client IS NOT NULL AND at IS NOT NULL
        WHEN 'note' THEN note IS NOT NULL
        WHEN 'statement' THEN statement IS NOT NULL
        ELSE 0 END)
);
"""


NAMED = """
CREATE TRIGGER IF NOT EXISTS deletions_name_replies BEFORE INSERT ON deletions
WHEN NEW.replies IS NULL BEGIN
    SELECT RAISE(ABORT, 'this deletion does not say what it did with the replies');
END
"""
"""Ends every deletion that does not say how many replies lost their words, as `statements.NAMED`
does for the statements: a server that was started before there was the table would leave them."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open, and the trigger on its deletions.
    Safe to run again."""
    # The trigger is no part of `TABLES`, because it has a semicolon within.
    for statement in (*filter(None, map(str.strip, TABLES.split(";"))), NAMED):
        connection.execute(statement)


def _taken(db: sqlite3.Connection, rows: list[dict]) -> Callable[[Any], bool]:
    """What tells whether the words of a source go with the recordings `rows`, the oldest first."""
    lost = {"meeting": statements.losing(db, rows, ring.AUDIO),
            "screen": statements.losing(db, rows, ring.VIDEO)}

    def taken(source: Any) -> bool:
        if source["kind"] not in lost:
            return False
        until = source["at"] if source["until"] is None else source["until"]
        return lost[source["kind"]](
            *statements.around(source["client"], source["at"], until, source["earliest"]))

    return taken


def newest(db: sqlite3.Connection, job: str) -> int:
    """The number of the newest deletion of a job, 0 where there is none: what `gone` is given.
    Ask for it before the sources of a reply are looked up."""
    return db.execute("SELECT COALESCE(MAX(number), 0) FROM deletions WHERE job = ?",
                      (job,)).fetchone()[0]


def gone(db: sqlite3.Connection, job: str, sources: Iterable[dict], since: int) -> int | None:
    """The `number` of the first of these sources that went after they were looked up, None where
    all of them are there. `since` is what `newest` gave before that.

    The transaction that writes a reply asks for it. Files are read to look a quote up, so that is
    done before, and a deletion can be carried out in between. That one finds no reply whose words
    it could take out, and no later one would find this reply either.
    """
    # The end of a recording went with its row, so each counts to the last moment that it can have.
    rows = [{"client": client, "name": name, "track": track, "start": start, "ended": None}
            for client, name in db.execute(
                "SELECT client, name FROM deleted WHERE deletion IN "
                "(SELECT number FROM deletions WHERE job = ? AND number > ?)", (job, since))
            for track, start in [ring.parse_name(name)]]
    taken = _taken(db, sorted(rows, key=itemgetter("start")))
    for source in sources:
        # Each of these two can also be removed by itself, which is no deletion.
        table = {"note": "notes", "statement": "statements"}.get(source["kind"])
        if taken(source) or table and db.execute(
                f"SELECT 1 FROM {table} WHERE job = ? AND id = ?",
                (job, source[source["kind"]])).fetchone() is None:
            return source["number"]
    return None
