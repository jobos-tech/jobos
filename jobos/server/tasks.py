"""The records of what was read of a person's chats: messages, and the tasks made of them.

A reader on the work computer delivers once a minute what it read of the person's chats. This
module files each message once, however often it is read again, and makes one task of each new
message from somebody else. It is rules over SQLite and nothing else: a delivery comes in as
plain values, and rows go out.

Every table carries the job's short name and every question is asked for one job, so that two
jobs on one server never see each other's messages, also where the application gave both the
same ids. Whether a job exists is for the caller to know.

A task is one version of a message. Its state is `new` (filed and waiting), `working`,
`ready` or `closed`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import threading
import time
from typing import Any, Callable

SOURCES = ("teams",)
"""The applications a reader delivers from."""

# What one delivery may hold. A reader cuts what is longer by itself, so a delivery beyond
# these does not come from a reader that keeps the agreement, and it is refused whole.
TEXT_LIMIT = 6000      # characters of a message's words
QUOTE_LIMIT = 600      # characters of the reply a message quotes
FILES_LIMIT = 10       # file names of a message
LIST_LIMIT = 200       # conversations in the list
READS_LIMIT = 50       # conversations read in one pass
MESSAGES_LIMIT = 500   # messages of one read

EARLIER = 25
"""How many messages before a task's own `Tasks.task` gives of its conversation."""

PREVIEW = 200
"""How many characters of its message the list of tasks gives for each task."""

STATES = ("new", "working", "ready", "closed")

# A message's id is the application's server time in milliseconds, which has 13 digits. The ids
# of one conversation therefore sort as text in the order the messages were sent. A message
# that is still being sent shows a longer id that is neither a time nor ordered: taken for a
# message, it would stand as the newest of its conversation and hide every later one.
_MESSAGE_ID = re.compile(r"[1-9][0-9]{12}")
_MILLISECONDS = 10 ** 13  # every time in milliseconds that has 13 digits is below this
_COUNT = 2 ** 31          # a count below this fits every column and every reader

TABLES = """
CREATE TABLE IF NOT EXISTS conversations (
    job    TEXT NOT NULL,
    source TEXT NOT NULL,
    id     TEXT NOT NULL,
    title  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (job, source, id)
);
CREATE TABLE IF NOT EXISTS messages (
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    id           TEXT NOT NULL,
    author       TEXT NOT NULL,
    own          INTEGER NOT NULL,
    sent         INTEGER NOT NULL,
    text         TEXT NOT NULL,
    quote        TEXT NOT NULL,
    files        TEXT NOT NULL,
    images       INTEGER NOT NULL,
    digest       TEXT NOT NULL,
    context      INTEGER NOT NULL,
    edited       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (job, source, conversation, id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    message      TEXT NOT NULL,
    version      INTEGER NOT NULL,
    state        TEXT NOT NULL,
    why          TEXT,
    note         TEXT NOT NULL DEFAULT '',
    card         TEXT,
    filed_at     REAL NOT NULL,
    closed_at    REAL,
    UNIQUE (job, source, conversation, message, version)
);
CREATE INDEX IF NOT EXISTS tasks_by_job_state ON tasks (job, state);
"""

# A task with what the list says of it: the author and the words of its message and the title
# of its conversation.
_TASK = (
    "SELECT t.*, m.author, m.text, c.title FROM tasks t "
    "LEFT JOIN messages m ON m.job = t.job AND m.source = t.source "
    "AND m.conversation = t.conversation AND m.id = t.message "
    "LEFT JOIN conversations c ON c.job = t.job AND c.source = t.source "
    "AND c.id = t.conversation WHERE t.job = ?")


class TasksError(Exception):
    """A request the records do not allow. `code` is a stable word for the caller:
    `bad_request`, `not_found` or `not_allowed`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


class Tasks:
    """The records of one server, asked for one job at a time.

    `connection` is the server's own connection to its SQLite file, and `lock` is the lock
    that guards it. Every change is one transaction that takes the write lock at its start, so
    that what it read still holds when it writes, also against another process.
    """

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 clock: Callable[[], float] = time.time):
        self._connection = connection
        self._lock = lock
        self.clock = clock

    @contextlib.contextmanager
    def _write(self):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            self._connection.execute("COMMIT")

    def _all(self, query: str, values: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(query, values).fetchall()

    # Filing what a reader delivers

    def file(self, job: str, client: str, body: Any) -> dict:
        """File what one pass of the reader on the computer `client` delivers.

        A delivery is filed whole, in one transaction and with one filing time, or refused
        whole with `bad_request`. The answer says how many tasks it filed and how many it
        closed.
        """
        delivery = _delivery(body)
        filed = 0
        with self._write() as db:
            at = self.clock()
            if delivery["ok"]:
                for read in delivery["reads"]:
                    filed += self._read(db, job, delivery, read, at)
        return {"ok": True, "filed": filed, "closed": 0}

    def _read(self, db, job: str, delivery: dict, read: dict, at: float) -> int:
        """File the messages of one conversation that was read. -> how many tasks it filed."""
        if read["skipped"] or not read["ok"]:
            return 0
        key = (job, delivery["source"], read["id"])
        db.execute("INSERT INTO conversations (job, source, id, title) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (job, source, id) DO UPDATE SET title = "
                   "CASE WHEN excluded.title != '' THEN excluded.title ELSE title END",
                   (*key, read["title"]))
        filed = 0
        for message in read["messages"]:
            was = self._store(db, key, message)
            if was == "new" and not message["own"]:
                filed += self._version(db, key, message["id"], 1, at)
        return filed

    def _store(self, db, key: tuple, message: dict) -> str:
        """Keep one message of the conversation `key`, once, and say what this read of it was.

        `new`, or `context` for a new message that is no work. `edited` where the words, the
        quote or the file names differ from the stored ones. `shown` where the message was
        stored without words and files and this read has them, which is no edit: its author
        changed nothing. Otherwise `same`, and a read without words and files leaves a stored
        message as it is. An edit or a showing that reads as context is `context` too: the
        message takes the words, and nothing else comes of it.
        """
        where = " WHERE job = ? AND source = ? AND conversation = ? AND id = ?"
        values = (*key, message["id"])
        stored = db.execute("SELECT text, quote, files, digest FROM messages" + where,
                            values).fetchone()
        files = json.dumps(message["files"], ensure_ascii=False)
        if stored is None:
            db.execute(
                "INSERT INTO messages (job, source, conversation, id, author, own, sent, text, "
                "quote, files, images, digest, context) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?)",
                (*values, message["author"], message["own"], message["sent"], message["text"],
                 message["quote"], files, message["images"], message["digest"],
                 message["context"]))
            return "context" if message["context"] else "new"
        if stored["digest"] == message["digest"] or _bare(message):
            return "same"
        shown = _bare({**stored, "files": json.loads(stored["files"])})
        db.execute("UPDATE messages SET text = ?, quote = ?, files = ?, images = ?, digest = ?, "
                   "edited = MAX(edited, ?)" + where,
                   (message["text"], message["quote"], files, message["images"],
                    message["digest"], 0 if shown else 1, *values))
        if message["context"]:
            return "context"
        return "shown" if shown else "edited"

    def _version(self, db, key: tuple, message: str, version: int, at: float) -> int:
        """File one version of a message as a task that waits. A version exists once, and
        filing it again changes nothing. -> 1 if it was filed, else 0."""
        return db.execute("INSERT OR IGNORE INTO tasks (job, source, conversation, message, "
                          "version, state, filed_at) VALUES (?, ?, ?, ?, ?, 'new', ?)",
                          (*key, message, version, at)).rowcount

    # Asking

    def tasks(self, job: str, state: str | None = None) -> list[dict]:
        """The job's tasks, newest first: all of them, those of one state, or with `open`
        those that are not closed.

        Each is `{"id", "state", "why", "note", "card", "filed", "closed", "source",
        "conversation", "title", "message", "version", "author", "text"}`: `message` is the id
        of the message the task was filed for, `author` who wrote it, `text` the first
        characters of its words, and `title` the title of its conversation. Times are seconds
        since 1970 by the server's clock.
        """
        query, values = _TASK, [job]
        if state == "open":
            query += " AND t.state != 'closed'"
        elif isinstance(state, str) and state in STATES:
            query += " AND t.state = ?"
            values.append(state)
        elif state is not None:
            raise TasksError("bad_request", "state must be one of: open, " + ", ".join(STATES))
        # Of the tasks that one delivery filed, the one of the later message is the newer.
        order = " ORDER BY t.filed_at DESC, t.message DESC, t.id DESC"
        return [_task(row) for row in self._all(query + order, values)]

    def task(self, job: str, identifier: int | str) -> dict:
        """One task: what `tasks` lists of it, and with it `asked` (its message whole),
        `earlier` (up to 25 messages of the conversation before it) and `later` (every message
        after it), both in the order they were sent.

        A message is `{"id", "author", "own", "sent", "text", "quote", "files", "images",
        "edited", "context"}`; `sent` is the application's time in milliseconds.
        """
        with self._lock:
            row = self._found(job, identifier)
            where = "SELECT * FROM messages WHERE job = ? AND source = ? AND conversation = ? "
            key = (job, row["source"], row["conversation"], row["message"])
            asked = self._all(where + "AND id = ?", key)
            earlier = self._all(where + "AND id < ? ORDER BY id DESC LIMIT ?", (*key, EARLIER))
            later = self._all(where + "AND id > ? ORDER BY id", key)
        return {**_task(row), "asked": _said(asked[0]) if asked else None,
                "earlier": [_said(message) for message in reversed(earlier)],
                "later": [_said(message) for message in later]}

    def _found(self, job: str, identifier: int | str) -> sqlite3.Row:
        """The job's task of that number, or `not_found`."""
        number = None
        if isinstance(identifier, str) and re.fullmatch(r"[0-9]{1,18}", identifier):
            number = int(identifier)
        elif type(identifier) is int and 0 <= identifier < 2 ** 62:
            number = identifier
        rows = [] if number is None else self._all(_TASK + " AND t.id = ?", (job, number))
        if not rows:
            raise TasksError("not_found", "this job has no task of that number")
        return rows[0]


def _task(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "state": row["state"], "why": row["why"], "note": row["note"],
            "card": row["card"], "filed": row["filed_at"], "closed": row["closed_at"],
            "source": row["source"], "conversation": row["conversation"],
            "title": row["title"] or "", "message": row["message"], "version": row["version"],
            "author": row["author"] or "", "text": (row["text"] or "")[:PREVIEW]}


def _said(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "author": row["author"], "own": bool(row["own"]),
            "sent": row["sent"], "text": row["text"], "quote": row["quote"],
            "files": json.loads(row["files"]), "images": row["images"],
            "edited": bool(row["edited"]), "context": bool(row["context"])}


def _name(name: str) -> str:
    """A person's name as it is compared: case and runs of spaces set aside."""
    return " ".join(name.split()).casefold()


def _bare(message) -> bool:
    """Whether a message has neither words nor files, as one that the page has not drawn
    yet."""
    return not (message["text"].strip() or message["quote"].strip() or message["files"])


# Reading a delivery. Every check is made here, before anything is written, so that a delivery
# is filed whole or refused whole. A refusal names the field and never repeats a value, because
# any value of a delivery may be a word of somebody's message.

def _refuse(what: str):
    raise TasksError("bad_request", what)


def _text(value: Any, name: str, most: int | None = None) -> str:
    if not isinstance(value, str):
        _refuse(f"{name} must be text")
    if most is not None and len(value) > most:
        _refuse(f"{name} is longer than {most} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        # Half of a character pair, which a cut in the page can leave and no file can hold.
        value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return value


def _named(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        _refuse(f"{name} must be the id of a conversation")
    return _text(value, name)


def _flag(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        _refuse(f"{name} must be true or false")
    return value


def _whole_number(value: Any, name: str, least: int = 0, below: int = _COUNT) -> int:
    if type(value) is not int or not least <= value < below:
        _refuse(f"{name} must be a whole number, at least {least} and below {below}")
    return value


def _number(value: Any, name: str, least: float = 0.0, below: float = float(_COUNT)) -> float:
    if type(value) not in (int, float) or not least <= value < below:
        _refuse(f"{name} must be a number, at least {least:g} and below {below:g}")
    return float(value)


def _rows(value: Any, name: str, most: int) -> list[dict]:
    if not isinstance(value, list):
        _refuse(f"{name} must be a list")
    if len(value) > most:
        _refuse(f"{name} holds more than {most} entries")
    for number, row in enumerate(value):
        if not isinstance(row, dict):
            _refuse(f"{name}[{number}] must be an object")
    return value


def _delivery(body: Any) -> dict:
    """The delivery as it is filed, or `bad_request`."""
    if not isinstance(body, dict):
        _refuse("the delivery must be an object")
    if not isinstance(body.get("source"), str) or body["source"] not in SOURCES:
        _refuse("source must be one of: " + ", ".join(SOURCES))
    names = body.get("self")
    if not isinstance(names, list):
        _refuse("self must be a list of the names the chats show for the person")
    own = {_name(_text(name, f"self[{number}]")) for number, name in enumerate(names)} - {""}
    if not own:
        _refuse("self must hold a name: without one the person's own messages become tasks")
    # From this moment on a message is work. Without it everything would be, also what was
    # said long before the reader was switched on.
    since = _whole_number(body.get("since"), "since", 1, _MILLISECONDS)
    frames = body.get("frames", {})
    if not isinstance(frames, dict):
        _refuse("frames must be an object")
    return {
        "source": body["source"],
        "ended": _number(body.get("ended"), "ended", 1.0, 1e11),
        "ok": _flag(body.get("ok"), "ok"),
        "error": _text(body.get("error", ""), "error"),
        "detail": _text(body.get("detail", ""), "detail"),
        "seconds": _number(body["seconds"], "seconds") if "seconds" in body else None,
        "frames": _frames(frames),
        "list": [_listed(row, f"list[{number}]") for number, row
                 in enumerate(_rows(body.get("list", []), "list", LIST_LIMIT))],
        "reads": [_reading(row, f"reads[{number}]", since, own) for number, row
                  in enumerate(_rows(body.get("reads", []), "reads", READS_LIMIT))],
    }


def _frames(given: dict) -> dict:
    """The figures of how the reader's tab drew, as far as the delivery gives them."""
    kept: dict = {}
    for key in ("asked", "late", "redraws"):
        if key in given:
            kept[key] = _whole_number(given[key], f"frames.{key}")
    if "worst" in given:
        kept["worst"] = _number(given["worst"], "frames.worst")
    if "redraw" in given:
        kept["redraw"] = _text(given["redraw"], "frames.redraw")
    return kept


def _listed(row: dict, name: str) -> dict:
    return {"id": _named(row.get("id"), f"{name}.id"),
            "title": _text(row.get("title", ""), f"{name}.title"),
            "section": _text(row.get("section", ""), f"{name}.section"),
            "index": _whole_number(row["index"], f"{name}.index") if "index" in row else None,
            "unread": _flag(row.get("unread", False), f"{name}.unread")}


def _reading(row: dict, name: str, since: int, own: set[str]) -> dict:
    read = {"id": _named(row.get("id"), f"{name}.id"),
            "skipped": _flag(row.get("skipped", False), f"{name}.skipped")}
    if read["skipped"]:
        return read
    messages = _rows(row.get("messages", []), f"{name}.messages", MESSAGES_LIMIT)
    told = (_message(message, f"{name}.messages[{number}]", since, own)
            for number, message in enumerate(messages))
    return {**read, "ok": _flag(row.get("ok"), f"{name}.ok"),
            "title": _text(row.get("title", ""), f"{name}.title"),
            "complete": _flag(row.get("complete", True), f"{name}.complete"),
            "mark": _text(row.get("mark", ""), f"{name}.mark"),
            "messages": [message for message in told if message is not None]}


def _message(row: dict, name: str, since: int, own: set[str]) -> dict | None:
    """A message as it is stored, or None for a row that is none: only a row with a settled
    id is looked at any further."""
    identifier = _text(row.get("id"), f"{name}.id")
    if not _MESSAGE_ID.fullmatch(identifier):
        return None
    author = _text(row.get("author"), f"{name}.author")
    sent = _whole_number(row.get("sent"), f"{name}.sent", 0, _MILLISECONDS)
    text = _text(row.get("text"), f"{name}.text", TEXT_LIMIT)
    quote = _text(row.get("quote", ""), f"{name}.quote", QUOTE_LIMIT)
    files = row.get("files", [])
    if not isinstance(files, list):
        _refuse(f"{name}.files must be a list of file names")
    if len(files) > FILES_LIMIT:
        _refuse(f"{name}.files holds more than {FILES_LIMIT} entries")
    files = [_text(file, f"{name}.files[{number}]") for number, file in enumerate(files)]
    context = _flag(row.get("context", False), f"{name}.context")
    return {
        "id": identifier, "author": author, "sent": sent, "text": text, "quote": quote,
        "files": files, "images": _whole_number(row.get("images", 0), f"{name}.images"),
        # The person's own messages are told from other people's by the name the chats show.
        "own": _name(author) in own,
        # Context is what was there before the reader was switched on, and what the reader
        # gives as there before. It is kept for whoever works on a later message.
        "context": context or sent <= since,
        "digest": hashlib.sha256(json.dumps([text, quote, files]).encode()).hexdigest(),
    }
