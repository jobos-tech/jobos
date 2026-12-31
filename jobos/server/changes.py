"""The record of what was changed of a job: a line for each change that the page can make, which
says when it was made, by which way, and what was changed.

The change itself leaves the line, whichever way it was made:

- `page`: a browser that is signed in to the page (`jobos.server.page.CHANGES`);
- `command`: a `jobos server` command, which opens the records itself;
- `program`: a request with the owner token, as the tools of a job's agent make them;
- `bot`: a button of the job's bot in Telegram (`jobos.server.bot`);
- `server`: the server, at the end of something that was asked for. Nothing leaves such a line yet.

What only a command can do leaves none. Neither does what the records do by themselves, as they
close a task when they read that its draft was sent: nobody asked for that change. Deletions have a
record of their own (`jobos.server.deletion`).

A line names a thing as the records name it, and never holds what somebody typed or sent: no text,
no value, no description and no address. Of a setting that is on or off alone it says which it is
now. Lines are kept for good. A deletion of a stretch leaves them alone, because nothing in them was
made of a recording.

`jobos server changes` prints them (`changes_cli`), and `GET /v1/owner/jobs/<job>/changes` answers
with those of one job (`owner`).
"""

from __future__ import annotations

import re
import sqlite3
import threading
from urllib.parse import parse_qs

from jobos.server.refused import Refused

GIVEN = 50
"""How many lines a question is answered with where it does not say how many it wants."""

MOST = 1000
"""How many lines one answer has at the most."""

TABLES = """
CREATE TABLE IF NOT EXISTS changes (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    at     REAL NOT NULL,      -- seconds since 1970, the server's clock
    way    TEXT NOT NULL,      -- page, command, program, bot, server
    job    TEXT NOT NULL REFERENCES jobs(slug),
    what   TEXT NOT NULL,      -- a word of `changes.WHAT`
    name   TEXT NOT NULL       -- the thing, as a task's number
);
"""

WHAT = {
    "task_closed": "closed the task {}",
    "task_taken": "took the task {}",
    "task_waiting": "put the task {} to wait for somebody",
    "task_joined": "joined the tasks {}",
    "task_parted": "parted the task {} from another one",
    "task_asked": "asked for a reply to the task {}",
    "task_chat": "set what counts in the chat of the task {}",
    "draft_wrong": "called the reply to the task {} wrong",
    "task_handed": "handed the task {} to the agent",
    "task_ranked": "set the priority or the size of the task {}",
    "task_first": "put the task {} before the others for the agent",
    "turn_answered": "answered the question of turn {}",
    "turn_stopped": "took the task {} from the agent",
    "task_moved": "moved the task {}",
    "task_put_off": "put the task {} off to another time",
    "task_now": "had the task {} not wait for its time",
    "series_added": "had something repeated, as number {}",
    "series_changed": "changed what is repeated as number {}",
    "series_ended": "ended what was repeated as number {}",
    "workstream_opened": "opened workstream {}",
    "workstream_finished": "finished workstream {}",
    "workstream_reopened": "opened workstream {} again",
    "workstream_renamed": "gave workstream {} another title",
    "drafts_forgotten": "forgot the words of {} replies",
    "setting_set": "set {}",
    "setting_cleared": "cleared {}",
    "variable_added": "added the variable {}",
    "variable_changed": "changed the variable {}",
    "variable_removed": "removed the variable {}",
    "statement_accepted": "accepted the statement {}",
    "statements_accepted": "accepted {} statements",
    "statement_corrected": "corrected the statement {}",
    "statement_withdrawn": "withdrew the statement {}",
    "statement_restored": "brought back the statement {}",
    "download_asked": "asked for the download {}",
    "download_ready": "built the download {}",
    "download_canceled": "canceled the download {}",
    "download_deleted": "deleted the download {}",
    "work_named": "named the work of {}",
    "work_renamed": "renamed the piece of work {}",
    "work_told": "changed the sentence of the piece of work {}",
    "work_joined": "joined the piece of work {}",
    "work_parted": "parted the piece of work {}",
    "work_put": "put time into the piece of work {}",
    "work_taken": "took time out of the piece of work {}",
    "work_left": "left time of {} in no piece of work",
    "work_uncounted": "said that the piece of work {} is no work",
    "work_counted": "said that the piece of work {} is work",
    "said_forgotten": "forgot what was said of {} tasks",
    "reads_cleared": "cleared the list of what agents have read, lines in it: {}",
    "bot_connected": "connected the bot @{} in Telegram",
    "bot_disconnected": "disconnected the bot @{} in Telegram",
    "bot_tells": "switched a kind of message of the bot on: {}",
    "bot_tells_not": "switched a kind of message of the bot off: {}",
    "bot_role": "gave somebody a role on the bot, by their number in Telegram: {}",
    "bot_person_removed": "took somebody off the bot, by their number in Telegram: {}",
}
"""The words for what was changed, each with the sentence in which it is printed. `{}` stands for
the name of the thing, for the numbers of two tasks, for the number of the statements that were
accepted at once, for the day of which time was given a name or left without one, and for the number
of the lines that a list had. A word that a later JobOS wrote is not here."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/changes")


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

    def listed(self, job: str | None = None, limit: int = GIVEN) -> list[dict]:
        """The newest `limit` lines, the newest first: those of one job, or without it of all.
        Each is `{"number", "at", "way", "job", "what", "name"}`."""
        of, values = ("", ()) if job is None else ("WHERE job = ? ", (job,))
        with self._lock:
            rows = self._connection.execute(
                f"SELECT number, at, way, job, what, name FROM changes {of}"
                "ORDER BY number DESC LIMIT ?", (*values, limit)).fetchall()
        return [dict(row) for row in rows]


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer `GET /v1/owner/jobs/<job>/changes`, and None for any other request. The listener has
    let the request through its gate for the owner's addresses before, and a page key through to
    what `jobos.server.page` lets it read.

    The answer is `{"changes": [...]}` with the lines of the job as `Changes.listed` gives them,
    but for the job itself, which the address names. `limit` of the query says how many there are
    at the most, from 1 to `MOST`.
    """
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    store = handler.service.store
    job = store.job(match.group(1))["slug"]
    # An empty value is one that the key does not take, and not the same as a key that is left out.
    limit = parse_qs(query, keep_blank_values=True).get("limit", [str(GIVEN)])[0]
    if not re.fullmatch(r"[0-9]{1,4}", limit) or not 1 <= int(limit) <= MOST:
        raise Refused(400, "bad_query", f"limit is a whole number from 1 to {MOST}")
    lines = store.changes.listed(job, int(limit))
    for line in lines:
        del line["job"]
    return 200, {"changes": lines}
