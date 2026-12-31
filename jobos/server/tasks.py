"""The records of what was read of a person's chats: messages, tasks and drafts.

A reader on the work computer delivers once a minute what it read of the person's chats. This
module files each message once, however often it is read again, makes one task of each new
message from somebody else, and keeps the replies that are drafted for a task. It is rules over
SQLite and nothing else: a delivery and a few requests come in as plain values, and rows go
out.

Nothing comes of a message until a read gives its author and something of its content. A page
that is still drawing gives a row without one or the other. Such a row is stored and waits: it
is no task, closes none and is in no answer, until a later read gives it whole.

Every table carries the job's short name and every question is asked for one job, so that two
jobs on one server never see each other's messages, also where the application gave both the
same ids. Whether a job exists is for the caller to know.

A task is one version of a message, or something that the person promised in a meeting
(`jobos.server.promises`). Its state says who has it (`who`): `new` (it was filed, and nobody has
looked at it), `working` (an agent has it), `ready` (a draft awaits the person),
`yours` (it is the person's without a draft), `waiting` (the person waits for somebody else),
`aside` (it is taken for settled, and nobody is certain) or `closed` (it is certain). The first
five are open. `Tasks.put` is the one place that writes a state.

A task that is not open says why: `sent` (the person sent a draft), `answered` (the person
answered without a draft), `no_reply` (there was nothing to send), `dismissed` (the person said
that it needs none), `done` (the person, or an agent on their word, said that it is done),
`replaced` (the message was edited, and its new version is a task of its own), `gone` (its author
deleted the message), `no_promise` (what the person promised is no promise of theirs any more),
`own_words` (the person wrote there after it, and nothing shows that this was the answer),
`not_named` (the message is for others) or `short` (it asks nothing). The last two are found when a
message is filed, by the rules of `jobos.server.addressing`. What is set aside is closed after
`addressing.ASIDE_DAYS` days, with the word that it has. What an agent has and says nothing of for
`WORKING_DAYS` days is the person's again. Both are looked at with each delivery.

An edit of a message whose task nobody has looked at changes that task's words, and whom it is
meant for is asked anew. An edit of one that was taken is a new version, and so a new task,
because whoever took the first was given the old words. The earlier one is closed then, as
`replaced`. A task holds the words of its own version: what is shown of a task, and what a draft
of it is held against, is what its message said when the task was taken, and what the message
says now while the task still waits.

A draft is the reply the person is to send in the task's conversation. It is `ready` while it
awaits the person and `superseded` from the moment it no longer does: a newer draft took its
place, or its task was closed. A task has at most one draft that is ready, and a task is
`ready` exactly while it has one.

Nobody tells the records that the person has sent a reply. They learn it when a message of
the person's own is read: each new one is put to a function, given to `Tasks`, that says
which draft it is, if any. That draft becomes `sent` and its task is closed. Which draft a
message is, is that function's judgment alone, and without the function nothing is concluded from
what the person writes.

A message that is no draft closes the task whose message it quotes, whether that ever had a draft
or not. Any other can still be an answer, and the tasks that it can answer are set aside as
`own_words`. That is a guess, and is said as one: the task names the message, and the person brings
it back with one word. A task with something left to do, one in which the person waits for somebody
else and one that they brought back stay whatever they write. So does a reply that is ready where
the same person asked something else since.

A reader keeps nothing itself but its switch. Before each pass it asks for a plan: from which
moment on a message is work, what the server knows of each conversation, and in which
conversations an answer of the person is awaited. So a second computer of the same job, or a
computer that was paired anew, goes on where the first one stopped and files by the same
moment. A read that failed counts for the plan as a read does: the conversation has had its
turn, and waits for its next one like every other. So a conversation whose every read
fails is never a task, and nothing else would say so: the records count the reads of each
conversation that failed in a row, and keep it as an event when there are `STUCK` of them.
What each delivery says of the reader itself is kept as the health of that reader, and the
few things somebody should hear of are kept as events.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Collection

from jobos.server import addressing, changes, chores, matching, promises

SOURCES = ("teams",)
"""The applications a reader delivers from."""

# What one delivery may hold. A reader cuts what is longer by itself, so a delivery beyond
# these does not come from a reader that keeps the agreement, and it is refused whole.
TEXT_LIMIT = 6000      # characters of a message's words
QUOTE_LIMIT = 600      # characters of the reply a message quotes
FILES_LIMIT = 10       # file names of a message
MENTIONS_LIMIT = 20    # names that a message mentions
LIST_LIMIT = 200       # conversations in the list
READS_LIMIT = 50       # conversations read in one pass
MESSAGES_LIMIT = 500   # messages of one read
SECONDS_LIMIT = 3600   # seconds that one pass took, which stay below this

EARLIER = 25
"""How many messages before a task's own `Tasks.task` gives of its conversation."""

OTHERS = 200
"""How many other messages of its conversation, the newest, are given with a message of the
person's own to the function that says which draft it is."""

PREVIEW = 200
"""How many characters of its message the list of tasks gives for each task."""

NOTE_LIMIT = 1000
"""How many characters the note of a task may have. The list of tasks gives the note of
every task whole."""

LOOKED_AT = 24 * 3600
"""For how many seconds a task that was set aside is among those of `answered`: the daily pass
looks at each of them once."""

DRAWN = 300
"""A message whose words were not read this many seconds after it was sent shows none. Until then
the page can still be drawing it."""

CARD_LIMIT = 100
"""How many characters the id of a task's card may have. The list gives it with every task
as well."""

LIMITS = {"reads": 5, "rotation": 3, "seconds": 40}
"""What one pass may take, as every plan says it: the conversations it opens at most, how
many of those may go to the conversations read longest ago, and the seconds it has for its
reads."""

EVENTS_LIMIT = 500
"""How many events of a job's readers `Tasks.events` gives at most."""

FAILING = 3
"""How many deliveries in a row must have failed before that is kept as an event."""

STUCK = 3
"""How many reads of one conversation in a row must have failed before that is kept as an
event."""

NO_FAULT = ("busy", "shown")
"""The errors of a pass that opened nothing through nobody's fault: another caller was using
the browser (`busy`), or the person was looking at the reader's tab (`shown`). Nothing is
wrong then, so such deliveries are counted apart from those that failed, the two together."""

KINDS = ("", "two", "group", "meeting")
"""What a reader says of who is in a conversation: that it cannot tell, two people, a group, or
those of a meeting."""

MARKS = ("", "restored", "lost")
"""What a read says of the unread mark of its conversation: nothing, that it took the mark
and gave it back, or that it took the mark and could not give it back."""

STATES = ("new", "working", "ready", "yours", "waiting", "aside", "closed")
_WHO = {"new": "nobody", "working": "agent", "ready": "you", "yours": "you", "waiting": "other",
        "aside": "nobody", "closed": "nobody"}
_UNSEEN = ("not_named", "short")
"""Why a task can be set aside when it is filed, and so before anybody was given its words."""
_PLACE = ("why", "own_message", "was")
"""The columns that say of a task that is off the list how it came there."""
_BOTH = ("dismissed", "done")
"""Why a promise is closed with the message that it belongs to. The person says so, or an agent or a
package that acts for them. A look and the daily pass can say neither of a task that is open."""
_SAID = ("what", "missing", "to_do", "deadline", "whom", "part_of", "kept", "lost_at")
"""The columns that hold what an agent or the person said of a task."""
WORKING_DAYS = 1
"""After how many days a task that an agent has is the person's, where nothing was said of it."""
CARD_STATES = ("queued", "working", "blocked", "ended")
"""What can be reported of the card on which an agent works on a task."""
CLOSINGS = ("dismissed", "no_reply", "done")
"""Why a task can be closed on request."""
FOLLOWS = ("all", "named", "none")
"""What the person can say of a conversation: that every message there is meant for them, only one
in which they are named, or none."""

# A message's id is the application's server time in milliseconds, which has 13 digits. The ids
# of one conversation therefore sort as text in the order the messages were sent. A message
# that is still being sent shows a longer id that is neither a time nor ordered: taken for a
# message, it would stand as the newest of its conversation and hide every later one.
_MESSAGE_ID = re.compile(r"[1-9][0-9]{12}")
_MILLISECONDS = 10 ** 13  # every time in milliseconds that has 13 digits is below this
_COUNT = 2 ** 31          # a count below this fits every column and every reader

# Times are seconds since 1970 by the server's clock, with two exceptions, both in
# milliseconds: `messages.sent` is the application's time, and `reader_since.since` is the
# moment a reader was switched on, by the clock of its computer and never later than the
# server's clock stood when it was delivered, which is held against the times of messages
# and nothing else. `conversations.read_at` is the moment at which the
# pass began that last read the conversation or failed to read it: the moment its delivery
# was filed, less the seconds the pass took. No clock of another computer is kept, so that
# two computers of one job whose clocks differ are planned for alike.
# `conversations.failed` counts the reads of the conversation that failed since its last
# good one, whichever computers made them.
#
# `conversations.follow` is the person's own word on which messages there are meant for them:
# `all`, `named`, `none`, or NULL where there is no such word. `messages.named` is 1 where the
# message mentions the person, 0 where it mentions others alone, and NULL where it mentions
# nobody. `tasks.own_message` is the message of the person's own that set the task aside, `was`
# where the task stood before something that was read took it off the list, and `kept` whether
# the person brought it back. `working_at` is since when an agent has it that took it in a chat,
# and NULL while none has.
# The drafts that one call wrote are one round. `drafts.read` is the newest message that the writer
# was given, and empty where nobody said so.
TABLES = """
CREATE TABLE IF NOT EXISTS conversations (
    job      TEXT NOT NULL,
    source   TEXT NOT NULL,
    id       TEXT NOT NULL,
    title    TEXT NOT NULL DEFAULT '',
    section  TEXT NOT NULL DEFAULT '',
    position INTEGER,
    unread   INTEGER NOT NULL DEFAULT 0,
    read_at  REAL,
    last     TEXT NOT NULL DEFAULT '',
    failed   INTEGER NOT NULL DEFAULT 0,
    kind     TEXT NOT NULL DEFAULT '',
    link     TEXT NOT NULL DEFAULT '',
    follow   TEXT,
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
    waiting      INTEGER NOT NULL DEFAULT 0,
    named        INTEGER,
    gone_at      REAL,
    PRIMARY KEY (job, source, conversation, id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    message      TEXT NOT NULL,
    version      INTEGER NOT NULL,
    author       TEXT NOT NULL,
    text         TEXT NOT NULL,
    quote        TEXT NOT NULL,
    files        TEXT NOT NULL,
    images       INTEGER NOT NULL,
    state        TEXT NOT NULL,
    why          TEXT,
    note         TEXT NOT NULL DEFAULT '',
    card         TEXT,
    filed_at     REAL NOT NULL,
    closed_at    REAL,
    what         TEXT NOT NULL DEFAULT '',
    missing      TEXT NOT NULL DEFAULT '',
    to_do        TEXT NOT NULL DEFAULT '',
    deadline     TEXT,
    whom         TEXT NOT NULL DEFAULT '',
    part_of      INTEGER REFERENCES tasks(id),
    own_message  TEXT,
    kept         INTEGER NOT NULL DEFAULT 0,
    aside_at     REAL,
    lost_at      REAL,
    was          TEXT,
    working_at   REAL,
    UNIQUE (job, source, conversation, message, version)
);
CREATE INDEX IF NOT EXISTS tasks_by_job_state ON tasks (job, state);
CREATE INDEX IF NOT EXISTS tasks_by_part_of ON tasks (part_of);
CREATE TABLE IF NOT EXISTS drafts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    task         INTEGER NOT NULL REFERENCES tasks(id),
    conversation TEXT NOT NULL,
    text         TEXT NOT NULL,
    state        TEXT NOT NULL,
    created_at   REAL NOT NULL,
    replaced_at  REAL,
    sent_in      TEXT,
    sent_message TEXT,
    share        REAL,
    how          TEXT,
    round        INTEGER NOT NULL DEFAULT 1,
    label        TEXT NOT NULL DEFAULT '',
    writer       TEXT NOT NULL DEFAULT '',
    look         INTEGER,
    loose        TEXT NOT NULL DEFAULT '[]',
    back         TEXT NOT NULL DEFAULT '',
    back_at      REAL,
    wrong_at     REAL,
    gone_at      REAL,
    read         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS drafts_by_task ON drafts (task);
CREATE TABLE IF NOT EXISTS readers (
    job     TEXT NOT NULL,
    client  TEXT NOT NULL,
    source  TEXT NOT NULL,
    last_at REAL NOT NULL,
    good_at REAL,
    error   TEXT NOT NULL DEFAULT '',
    detail  TEXT NOT NULL DEFAULT '',
    failed  INTEGER NOT NULL DEFAULT 0,
    busy    INTEGER NOT NULL DEFAULT 0,
    seconds REAL,
    frames  TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (job, client, source)
);
CREATE TABLE IF NOT EXISTS reader_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    client       TEXT NOT NULL,
    source       TEXT NOT NULL,
    at           REAL NOT NULL,
    kind         TEXT NOT NULL,
    conversation TEXT NOT NULL DEFAULT '',
    error        TEXT NOT NULL DEFAULT '',
    detail       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reader_events_by_job ON reader_events (job, id);
CREATE TABLE IF NOT EXISTS reader_since (
    job    TEXT NOT NULL,
    source TEXT NOT NULL,
    since  INTEGER NOT NULL,
    PRIMARY KEY (job, source)
);
"""

BEFORE = """
CREATE TABLE IF NOT EXISTS conversations (
    job      TEXT NOT NULL,
    source   TEXT NOT NULL,
    id       TEXT NOT NULL,
    title    TEXT NOT NULL DEFAULT '',
    section  TEXT NOT NULL DEFAULT '',
    position INTEGER,
    unread   INTEGER NOT NULL DEFAULT 0,
    read_at  REAL,
    last     TEXT NOT NULL DEFAULT '',
    failed   INTEGER NOT NULL DEFAULT 0,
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
    waiting      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (job, source, conversation, id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    message      TEXT NOT NULL,
    version      INTEGER NOT NULL,
    author       TEXT NOT NULL,
    text         TEXT NOT NULL,
    quote        TEXT NOT NULL,
    files        TEXT NOT NULL,
    images       INTEGER NOT NULL,
    state        TEXT NOT NULL,
    why          TEXT,
    note         TEXT NOT NULL DEFAULT '',
    card         TEXT,
    filed_at     REAL NOT NULL,
    closed_at    REAL,
    UNIQUE (job, source, conversation, message, version)
);
CREATE TABLE IF NOT EXISTS drafts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    task         INTEGER NOT NULL REFERENCES tasks(id),
    conversation TEXT NOT NULL,
    text         TEXT NOT NULL,
    state        TEXT NOT NULL,
    created_at   REAL NOT NULL,
    replaced_at  REAL,
    sent_in      TEXT,
    sent_message TEXT,
    share        REAL,
    how          TEXT
);
"""
"""The four tables that a step of the records adds columns to, as they were before it: a file from
before there were tasks has none of them when the step runs (`jobos.server.store`)."""

# A conversation goes by the newest title, kind and link that were given for it. A list or a read
# that gives none leaves what is known.
_GIVEN = ", ".join(f"{name} = CASE WHEN excluded.{name} != '' THEN excluded.{name} ELSE {name} END"
                   for name in ("title", "kind", "link"))

# A task with what the list says of it: the task itself, which holds the author and the words
# of its version, what is known of its conversation, the words of its draft that awaits the
# person, the message of the person's own that set it aside, and the task of the version before
# that an edit closed for this one. A task has at most one draft that awaits the person.
_TASK = (
    "SELECT t.*, c.title, c.kind, c.link, c.follow, (SELECT d.text FROM drafts d "
    "WHERE d.task = t.id AND d.state = 'ready' ORDER BY d.id LIMIT 1) AS draft, "
    "m.sent AS own_sent, m.text AS own_text, (SELECT r.id FROM tasks r WHERE r.job = t.job "
    "AND r.source = t.source AND r.conversation = t.conversation AND r.message = t.message "
    "AND r.version = t.version - 1 AND r.why = 'replaced') AS replaces FROM tasks t "
    "LEFT JOIN conversations c ON c.job = t.job AND c.source = t.source "
    "AND c.id = t.conversation "
    "LEFT JOIN messages m ON m.job = t.job AND m.source = t.source "
    "AND m.conversation = t.conversation AND m.id = t.own_message WHERE t.job = ?")


# The drafts that a message of the person's own may be: every one that awaits the person, or
# did until a newer one took its place or its task was closed. Each comes with the message
# its task was filed for, in the words of that task's version, and with the state of the task.
_DRAFTS = (
    "SELECT d.*, t.message, t.state AS task_state, t.author, t.text AS asked, c.title "
    "FROM drafts d JOIN tasks t ON t.id = d.task "
    "LEFT JOIN conversations c ON c.job = d.job AND c.source = d.source "
    "AND c.id = d.conversation "
    "WHERE d.job = ? AND d.source = ? AND d.state IN ('ready', 'superseded') ORDER BY d.id")


class TasksError(Exception):
    """A request the records do not allow. `code` is a stable word for the caller:
    `bad_request`, `not_found` or `not_allowed`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def who(state: str) -> str:
    """Who has a task of this state: `nobody`, `you` (the person), `agent` or `other` (somebody
    whom the person waits for). No table keeps it, because a second record of the state would
    one day say something else."""
    return _WHO[state]


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


class Tasks:
    """The records of one server, asked for one job at a time.

    `connection` is the server's own connection to its SQLite file, and `lock` is the lock
    that guards it. Every change is one transaction that takes the write lock at its start, so
    that what it read still holds when it writes, also against another process.

    `answered(message, drafts, others)` says which draft a new message of the person's own
    is: `{"draft": id, "share": 0 to 1, "how": word}`, or None. `message` is `{"conversation",
    "title", "id", "sent", "text", "quote"}`, with the title of its conversation. `drafts` are
    all of the job and the application that are `ready` or `superseded`, each `{"id",
    "conversation", "text", "created", "state", "replaced", "asked"}`: both times are
    milliseconds, `replaced` is None for a ready one, and `asked` is the message its task was
    filed for, `{"conversation", "title", "author", "id", "text"}`, with the author and the
    words of that task's version. `others` are the other stored messages of the message's
    conversation that are whole, the newest `OTHERS` at most, each `{"id", "text"}`, in the
    order they were sent. It is called inside the transaction that files the delivery, so a
    fault in it leaves nothing of that delivery.

    `names(job)` gives the names by which the settings of a job know the person. They count
    beside those that a delivery gives, where a message is held against who it is meant for.

    `moved(db, task, at, state)` is called with each task that is to be brought into a state, or
    without the state where it is joined to another one or parted from it. It says whether an agent
    was at the task: at a look, which loses it with this (`jobos.server.looks`), or at a turn that
    works it (`jobos.server.autopilot`).

    `began(client, start)` says when a meeting began by the time that is told of it, which the
    records know by the pairing and this start (`jobos.server.meetings.told`).

    `filed(db, job, task, certain)` is called with each task of a message that is filed or whose
    words an edit has changed. `certain()` says whether something tells that the message is for the
    person (`addressing.certain`).

    `worked(task)` says whether an agent is at work on a task or has asked something about it, so
    that what is left to do in it is with that agent (`jobos.server.autopilot`).
    """

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 clock: Callable[[], float] = time.time,
                 answered: Callable[[dict, list, list], dict | None] | None = None,
                 names: Callable[[str], Collection[str]] = lambda job: (),
                 moved: Callable[[sqlite3.Connection, int, float], bool] = lambda *task: False,
                 began: Callable[[str, int], int] = lambda client, start: start,
                 filed: Callable[..., None] = lambda *task: None,
                 worked: Callable[[int], bool] = lambda task: False):
        self._connection = connection
        self._lock = lock
        self.clock = clock
        self._answered = answered
        self._names = names
        self._moved = moved
        self._began = began
        self._filed = filed
        self._worked = worked

    @contextlib.contextmanager
    def _write(self):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException:
                # The commit can fail as well as anything before it, and the connection is
                # the whole server's: left inside a transaction, it would refuse the next
                # one of everybody. A failure that ended the transaction by itself leaves
                # nothing to roll back. Whatever comes of the rollback, the first error is
                # the one to raise.
                with contextlib.suppress(sqlite3.Error):
                    if self._connection.in_transaction:
                        self._connection.execute("ROLLBACK")
                raise

    def _all(self, query: str, values: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(query, values).fetchall()

    # Filing what a reader delivers

    def file(self, job: str, client: str, body: Any) -> dict:
        """File what one pass of the reader on the computer `client` delivers.

        A delivery is filed whole, in one transaction and with one filing time, or refused
        whole with `bad_request`. The answer says how many tasks it filed, also those that were
        set aside at once, and how many it closed. What is closed with it because it was set
        aside long enough ago is not counted: nothing in the delivery closed that.
        """
        delivery = _delivery(body)
        reader = (job, client, delivery["source"])
        filed = closed = 0
        with self._write() as db:
            at = self.clock()
            self._health(db, reader, delivery, at)
            since = self._since(db, job, delivery, at)
            # A pass that failed read nothing, so neither its list nor its messages are
            # taken. An unread mark that one of its reads lost is kept all the same.
            if delivery["ok"]:
                self._listed(db, job, delivery)
                for read in delivery["reads"]:
                    counts = self._read(db, reader, delivery, read, at, since)
                    filed, closed = filed + counts[0], closed + counts[1]
            else:
                for read in delivery["reads"]:
                    self._lost(db, reader, read, at)
            self._age(db, job, at)
        return {"ok": True, "filed": filed, "closed": closed}

    def over(self, job: str) -> None:
        """Give the person the promises that an agent has forgotten (`_age`). A job can have
        meetings and no chat that is read, so this waits for no delivery. It begins no transaction
        where there is nothing to give back."""
        at = self.clock()
        if self._all("SELECT 1 FROM tasks WHERE job = ? AND source = ? AND state = 'working' "
                     "AND part_of IS NULL AND working_at <= ? LIMIT 1",
                     (job, promises.SOURCE, at - WORKING_DAYS * 24 * 3600)):
            with self._write() as db:
                self._age(db, job, at)

    def _age(self, db, job: str, at: float) -> None:
        """Close what was set aside `addressing.ASIDE_DAYS` days ago or longer, with the word
        that it has, and give the person what an agent took `WORKING_DAYS` days ago or longer and
        said nothing more of. Whoever took it in a chat may have forgotten it, and the person owes
        it all the same."""
        for state, since, days, then in (("aside", "aside_at", addressing.ASIDE_DAYS, "closed"),
                                         ("working", "working_at", WORKING_DAYS, "yours")):
            # What is part of another one goes with it.
            rows = db.execute(f"SELECT id FROM tasks WHERE job = ? AND state = '{state}' "
                              f"AND part_of IS NULL AND {since} <= ?",
                              (job, at - days * 24 * 3600))
            for row in rows.fetchall():
                self.put(db, row["id"], then, at)

    def _health(self, db, reader: tuple, delivery: dict, at: float) -> None:
        """Keep what a delivery says of the reader itself, and an event where that is news:
        the delivery with which a row of failures reaches `FAILING`, and the good one that
        ends such a row. A pass that opened nothing through nobody's fault (`NO_FAULT`) is
        counted in `busy`: it neither counts as failed nor ends a row of failures."""
        was = db.execute("SELECT failed, busy FROM readers WHERE job = ? AND client = ? "
                         "AND source = ?", reader).fetchone()
        failed, busy = (was["failed"], was["busy"]) if was is not None else (0, 0)
        if delivery["ok"]:
            if failed >= FAILING:
                self._event(db, reader, at, "working")
            failed = busy = 0
        elif delivery["error"] in NO_FAULT:
            busy += 1
        else:
            failed, busy = failed + 1, 0
            if failed == FAILING:
                self._event(db, reader, at, "failing", error=delivery["error"],
                            detail=delivery["detail"])
        db.execute(
            "INSERT INTO readers (job, client, source, last_at, good_at, error, detail, failed, "
            "busy, seconds, frames) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (job, client, source) DO UPDATE SET last_at = excluded.last_at, "
            "good_at = COALESCE(excluded.good_at, good_at), error = excluded.error, "
            "detail = excluded.detail, failed = excluded.failed, busy = excluded.busy, "
            "seconds = excluded.seconds, frames = excluded.frames",
            (*reader, at, at if delivery["ok"] else None, delivery["error"], delivery["detail"],
             failed, busy, delivery["seconds"], json.dumps(delivery["frames"])))

    def _event(self, db, reader: tuple, at: float, kind: str, conversation: str = "",
               error: str = "", detail: str = "") -> None:
        """Keep something somebody should hear of. `kind` is `failing`, `working`,
        `mark_lost`, `incomplete` or `stuck`."""
        db.execute("INSERT INTO reader_events (job, client, source, at, kind, conversation, "
                   "error, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (*reader, at, kind, conversation, error, detail))

    def _since(self, db, job: str, delivery: dict, at: float) -> int:
        """Keep from which moment on a message is work, and answer that moment as it stands
        with this delivery, which is filed at the moment `at`.

        Each computer says when its reader was last switched on. The job goes by the newest
        of those moments, so that two computers that were switched on at different times
        file one message alike. A newer moment moves the kept one, also where its pass
        failed, and an older one changes nothing.

        A moment that lies after the server's own clock is kept as the server's clock at
        this filing. The moment is given by the clock of the computer that delivers, and one
        that runs a day ahead would otherwise make a day of messages no work for every
        computer of the job, with nothing to take the moment back. The delivery is not
        refused for it: where it is the server's clock that is behind, that would refuse
        every reader whose clock is right.
        """
        key = (job, delivery["source"])
        db.execute("INSERT INTO reader_since (job, source, since) VALUES (?, ?, ?) "
                   "ON CONFLICT (job, source) DO UPDATE SET since = MAX(since, excluded.since)",
                   (*key, min(delivery["since"], math.floor(at * 1000))))
        return db.execute("SELECT since FROM reader_since WHERE job = ? AND source = ?",
                          key).fetchone()["since"]

    def _listed(self, db, job: str, delivery: dict) -> None:
        """Store each conversation that the list shows for the first time, with what the
        list shows of it. Of a conversation that is stored already a list changes the title,
        the kind and the link only: its place, its section and its unread mark are kept as of
        its last turn, so that a change for which a pass had no read left is still a change at
        the next pass.
        """
        for row in delivery["list"]:
            db.execute(
                "INSERT INTO conversations (job, source, id, title, section, position, unread, "
                "kind, link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (job, source, id) DO UPDATE SET " + _GIVEN,
                (job, delivery["source"], row["id"], row["title"], row["section"], row["index"],
                 row["unread"], row["kind"], row["link"]))

    def _read(self, db, reader: tuple, delivery: dict, read: dict, at: float,
              since: int) -> tuple:
        """File the messages of one conversation that was read. -> how many tasks that filed
        and how many it closed. A message that is not newer than `since` is no work.

        A read that failed files nothing and stores no conversation, and it was the turn of
        its conversation all the same: what the list showed of the conversation and the
        moment its pass began are kept as after a good read. A conversation that cannot be
        read would otherwise stay the one that the list shows as changed and the one read
        longest ago, and take a read of every pass from the others. A read that was skipped
        opened nothing and was no turn.

        The reads of a stored conversation that failed in a row are counted, and a good read
        ends the row. The read by which the row reaches `STUCK` is kept as an event with its
        error, and no later read of the row is: a conversation that cannot be read is said
        once.
        """
        self._lost(db, reader, read, at)
        if read["skipped"]:
            return 0, 0
        job, _, source = reader
        key = (job, source, read["id"])
        if read["ok"]:
            db.execute("INSERT INTO conversations (job, source, id, title, kind, link) "
                       "VALUES (?, ?, ?, ?, ?, ?) "
                       "ON CONFLICT (job, source, id) DO UPDATE SET " + _GIVEN,
                       (*key, read["title"], read["kind"], read["link"]))
        # The reader holds the next list against what the list showed when a conversation
        # last had its turn. A conversation that the list of this delivery does not show
        # keeps what was shown of it before.
        shown = next((row for row in delivery["list"] if row["id"] == read["id"]), None)
        if shown is not None:
            db.execute("UPDATE conversations SET section = ?, position = ?, unread = ? "
                       "WHERE job = ? AND source = ? AND id = ?",
                       (shown["section"], shown["index"], shown["unread"], *key))
        if not read["ok"]:
            db.execute("UPDATE conversations SET read_at = ?, failed = failed + 1 "
                       "WHERE job = ? AND source = ? AND id = ?",
                       (at - delivery["seconds"], *key))
            row = db.execute("SELECT failed FROM conversations WHERE job = ? AND source = ? "
                             "AND id = ?", key).fetchone()
            if row is not None and row["failed"] == STUCK:
                self._event(db, reader, at, "stuck", read["id"], error=read["error"])
            return 0, 0
        if not read["complete"]:
            # Messages between what was stored before and what this read gave may be missing.
            # The newest stored message moves on all the same, so that nothing but this event
            # shows the gap afterward.
            self._event(db, reader, at, "incomplete", read["id"])
        # What decides whom a message is for: what is known of the conversation, and the names
        # of the person.
        chat = dict(db.execute("SELECT title, kind, follow FROM conversations WHERE job = ? "
                               "AND source = ? AND id = ?", key).fetchone())
        chat["names"] = [*delivery["names"], *self._names(job)]
        # Every message of the read is stored before any is acted on, so that whatever is
        # asked about one of them sees the conversation as far as it is known. They are acted
        # on in the order they were sent, whatever order the read gave them in.
        messages = [{**message, "context": message["context"] or message["sent"] <= since,
                     "named": addressing.mentions(message["mentions"], chat["names"])
                     if message["mentions"] else None} for message in read["messages"]]
        told = [(message, self._store(db, key, message, at)) for message in messages]
        filed, closed, made = 0, 0, {}
        for message, was in sorted(told, key=lambda pair: pair[0]["id"]):
            if was == "gone":
                closed += self._gone(db, key, message["id"], at)
            elif message["own"]:
                if was == "new":
                    closed += self._offer(db, key, chat, message, at)
            elif was == "new":
                self._heard(db, job, message, at)
                number = self._version(db, key, chat, message, 1, at)
                if number is not None:
                    made[number] = message["id"]
            elif was == "edited":
                counts = self._edited(db, key, chat, message, at)
                filed, closed = filed + counts[0], closed + counts[1]
        if made:
            closed += self._answered_before(db, key, chat, made, at)
        # The reader is told both with its next plan: how long ago a conversation had its
        # turn decides whose turn it is, and its newest stored message is how far the server
        # knows it. A conversation had its turn when the pass that read it began, which is
        # the moment of this filing less the time the pass took.
        # A good read also ends a row of reads that failed.
        db.execute("UPDATE conversations SET read_at = ?, failed = 0, last = COALESCE(("
                   "SELECT MAX(id) FROM messages WHERE job = ? AND source = ? "
                   "AND conversation = ?), '') WHERE job = ? AND source = ? AND id = ?",
                   (at - delivery["seconds"], *key, *key))
        return filed + len(made), closed

    def _lost(self, db, reader: tuple, read: dict, at: float) -> None:
        """Keep it as an event where the person had marked a conversation unread, a read took
        that mark and it could not be given back. A read can fail after it took the mark,
        and so can its pass."""
        if not read["skipped"] and read["mark"] == "lost":
            self._event(db, reader, at, "mark_lost", read["id"])

    def _offer(self, db, key: tuple, chat: dict, message: dict, at: float) -> int:
        """Ask which draft, if any, a new message of the person's own is, and settle the task
        of that draft, or the tasks that the message answers otherwise. -> how many tasks that
        closed.

        The draft becomes `sent` and keeps the message, the share of it that the message
        carries and how it was sent. Its task is settled as `sent`, or as `answered` where the
        answer says `quoted`: the person then answered without the draft, quoting the message
        the task was filed for. A task that was closed meanwhile stays as it is, and one that an
        agent works goes on: its reply was written for the time until the work is done.
        """
        if self._answered is None:
            return 0
        job, source, conversation = key
        # A message closes at most one task. One whose row is gone reads as new again, and
        # the draft it was is on record.
        carried = db.execute("SELECT 1 FROM drafts WHERE job = ? AND source = ? "
                             "AND sent_in = ? AND sent_message = ?", (*key, message["id"]))
        if carried.fetchone() is not None:
            return 0
        title = db.execute("SELECT title FROM conversations WHERE job = ? AND source = ? "
                           "AND id = ?", key).fetchone()
        drafts = db.execute(_DRAFTS, (job, source)).fetchall()
        # A reply stops awaiting the person when an agent is given its task. It is theirs to send
        # all the same.
        last = {draft["task"]: draft["round"] for draft in drafts
                if draft["task_state"] == "working"}
        held = {draft["id"] for draft in drafts if draft["round"] == last.get(draft["task"])
                and self._worked(draft["task"])}
        others = self._beside(db, key, message)
        answer = self._answered(
            {"conversation": conversation, "title": title["title"], "id": message["id"],
             "sent": message["sent"], "text": message["text"], "quote": message["quote"]},
            [_offered(draft) | ({"state": "ready"} if draft["id"] in held else {})
             for draft in drafts], others)
        if answer is None:
            return self._own_words(db, key, chat, message, others, at)
        named = [draft for draft in drafts if draft["id"] == answer["draft"]]
        if not named:
            # Closing the task of a draft that was not offered could close another job's.
            raise ValueError("the draft named for a message is none of those that were offered")
        db.execute("UPDATE drafts SET state = 'sent', sent_in = ?, sent_message = ?, share = ?, "
                   "how = ? WHERE id = ?",
                   (conversation, message["id"], answer["share"], answer["how"], named[0]["id"]))
        if named[0]["task_state"] == "closed" \
                or named[0]["id"] in held and answer["how"] != "quoted":
            return 0
        task = db.execute("SELECT * FROM tasks WHERE id = ?", (named[0]["task"],)).fetchone()
        return self._settle(db, task, "answered" if answer["how"] == "quoted" else "sent", at)

    def _beside(self, db, key: tuple, message: Any) -> list[dict]:
        """The newest messages of a conversation but this one, the oldest first. A quote is held
        against them, because it can show the beginning of several."""
        others = db.execute("SELECT id, text FROM messages WHERE job = ? AND source = ? "
                            "AND waiting = 0 "
                            "AND conversation = ? AND id != ? ORDER BY id DESC LIMIT ?",
                            (*key, message["id"], OTHERS)).fetchall()
        return [{"id": other["id"], "text": other["text"]} for other in reversed(others)]

    def _answered_before(self, db, key: tuple, chat: dict, made: dict[int, str],
                         at: float) -> int:
        """Take what the person wrote to the tasks that were filed just now for messages from before
        it. A conversation is read from its end, and a later pass can bring what one did not reach:
        an answer is known then before what it answers. `made` has the message of each of these
        tasks. A message that carried a draft was the answer to the task of that. -> how many tasks
        that closed."""
        wrote = db.execute("SELECT * FROM messages m WHERE job = ? AND source = ? "
                           "AND conversation = ? AND id > ? AND own = 1 AND waiting = 0 "
                           "AND gone_at IS NULL AND NOT EXISTS (SELECT 1 FROM drafts "
                           "WHERE job = m.job AND source = m.source AND sent_in = m.conversation "
                           "AND sent_message = m.id) ORDER BY id",
                           (*key, min(made.values()))).fetchall()
        return sum(self._own_words(db, key, chat, message, self._beside(db, key, message), at, made)
                   for message in wrote)

    def _settle(self, db, task: sqlite3.Row, why: str, at: float) -> int:
        """End what the person had to answer in a task. -> 1 if that closed it, else 0.

        What is to be done beside the reply stays with the person, also where it was said of
        another message that is part of the task, and with the agent that is at it. Where the reply
        that they sent asks something back, they wait for whoever is to answer it. A part of another
        task that is settled by itself is a task of its own then.
        """
        if self._to_do(db, task):
            if not self._worked(task["id"]):
                self.put(db, task["id"], "yours", at, part_of=None)
        elif why == "sent" and task["whom"]:
            self.put(db, task["id"], "waiting", at, whom=task["whom"], part_of=None)
        else:
            self.put(db, task["id"], "closed", at, why=why)
            return 1
        return 0

    def _own_words(self, db, key: tuple, chat: dict, message: Any, others: list, at: float,
                   only: Collection[int] | None = None) -> int:
        """Take a message of the person's own that is no draft to the tasks that it can be the
        answer to: those of messages before it in its conversation. -> how many tasks that
        closed.

        A task whose message it quotes was answered, and is settled. Otherwise it may answer
        whatever waits for a reply in a chat of two people, and in a group what somebody asked
        whom it quotes, or who wrote directly before it where it quotes nobody. Those are set
        aside, and name the message. None of it touches a task in which the person waits for
        somebody else, or one that they brought back, and none that an agent is at: "on it" says
        that it goes on. A reply that is ready stays where who asked for it asked something else
        since: the message is taken for the answer to that. A task that is part of another one goes
        with that one, unless the message quotes it. With `only` it touches none but the tasks of
        these numbers.
        """
        tasks = db.execute("SELECT * FROM tasks WHERE job = ? AND source = ? "
                           "AND conversation = ? AND message < ? "
                           "AND state NOT IN ('waiting', 'closed') AND kept = 0 ORDER BY id",
                           (*key, message["id"])).fetchall()
        asked = [{"id": task["message"], "text": task["text"]} for task in tasks]
        quoted = matching.quoted(message, asked, others)
        if only is not None:
            tasks = [task for task in tasks if task["id"] in only]
        if quoted is not None:
            return sum(self._settle(db, task, "answered", at) for task in tasks
                       if task["message"] == quoted)
        # Also a row that is not whole yet: whose it is may not be known, and then nobody's.
        before = db.execute("SELECT author FROM messages WHERE job = ? AND source = ? "
                            "AND conversation = ? AND id < ? ORDER BY id DESC LIMIT 1",
                            (*key, message["id"])).fetchone()
        for task in tasks:
            if message["quote"]:
                to = addressing.stands(task["author"], message["quote"])
            else:
                to = before is not None and before["author"] == task["author"]
            if task["state"] == "aside" or task["part_of"] is not None \
                    or not (to or addressing.two(chat, task["author"])) \
                    or task["state"] == "ready" and self._asked_since(db, task, message["id"]) \
                    or self._worked(task["id"]):
                continue
            if self._to_do(db, task):
                self.put(db, task["id"], "yours", at)
            else:
                self.put(db, task["id"], "aside", at, why="own_words",
                         own_message=message["id"], was=task["state"])
        return 0

    @staticmethod
    def _to_do(db, task: sqlite3.Row) -> bool:
        """Whether there is something to do beside the reply to a task or to a message that is part
        of it. A promise that is part of it stays by itself (`_promises_stay`)."""
        return db.execute("SELECT 1 FROM tasks WHERE to_do != '' AND (id = ?1 OR part_of = ?1 "
                          "AND source != ?2) LIMIT 1",
                          (task["id"], promises.SOURCE)).fetchone() is not None

    @staticmethod
    def did(db, task: int) -> None:
        """What is to be done beside the reply to a task is done, by the measure of `_to_do`."""
        db.execute("UPDATE tasks SET to_do = '' WHERE id = ?1 OR part_of = ?1 AND source != ?2",
                   (task, promises.SOURCE))

    def _asked_since(self, db, task: sqlite3.Row, until: str) -> bool:
        """Whether the author of a task's message asked something else in that conversation after it
        and before the message `until`. What the reply to the task answers as well is nothing
        else."""
        return db.execute(
            "SELECT 1 FROM tasks WHERE job = ? AND source = ? AND conversation = ? AND author = ? "
            "AND message > ? AND message < ? AND part_of IS NOT ? AND (why IS NULL "
            "OR why NOT IN ('short', 'not_named', 'gone')) LIMIT 1",
            (task["job"], task["source"], task["conversation"], task["author"], task["message"],
             until, task["id"])).fetchone() is not None

    def _heard(self, db, job: str, message: dict, at: float) -> None:
        """Give the person back what waits for the author of a message that is new, in whatever
        conversation it was written. One from before the message of the task, or from before the
        reply with which the person asked something back, is no answer to it: a conversation can
        be read a while after somebody wrote there. A promise counts from when it was filed. What
        is part of another task goes with it."""
        for task in db.execute(
                "SELECT id, whom FROM tasks WHERE job = ?1 AND state = 'waiting' "
                "AND part_of IS NULL AND ?2 > "
                "COALESCE((SELECT MAX(sent_message) FROM drafts WHERE task = tasks.id), "
                "CASE source WHEN ?3 THEN CAST(CAST(filed_at * 1000 AS INTEGER) AS TEXT) "
                "ELSE message END)",
                (job, message["id"], promises.SOURCE)).fetchall():
            if addressing.alike(message["author"], task["whom"]):
                self.put(db, task["id"], "yours", at)

    def _alone(self, db, task: sqlite3.Row, at: float) -> None:
        """Make what was part of a task a task of its own, because the message of that one is no
        longer what it was. One that had the reply to both has none any more, and waits. A promise
        is the person's, with a reply or without one."""
        self._promises_stay(db, task["id"], at)
        waits = db.execute("SELECT id FROM tasks WHERE part_of = ? AND state = 'ready'",
                           (task["id"],)).fetchall()
        db.execute("UPDATE tasks SET part_of = NULL WHERE part_of = ?", (task["id"],))
        for part in waits:
            self.put(db, part["id"], "new", at)

    def _gone(self, db, key: tuple, message: str, at: float) -> int:
        """Take it to the tasks that the author of a message deleted it. -> how many tasks that
        closed.

        An open task of the message is closed as `gone`, and so is one that was set aside. What
        was part of it is not: that is another message, or a promise. Where the message was the
        person's own, what it had set aside is what it was before: nothing answers it any more.
        """
        where = "SELECT * FROM tasks WHERE job = ? AND source = ? AND conversation = ? "
        tasks = db.execute(where + "AND message = ? AND state != 'closed'",
                           (*key, message)).fetchall()
        for task in tasks:
            self._alone(db, task, at)
            self.put(db, task["id"], "closed", at, why="gone",
                     was=" ".join(filter(None, (task["state"], task["why"]))))
        for task in db.execute(where + "AND own_message = ? AND state = 'aside' "
                                       "AND part_of IS NULL", (*key, message)).fetchall():
            self._restore(db, task, at)
        return len(tasks)

    def _back(self, db, key: tuple, message: str, at: float) -> None:
        """Take it to the tasks that a message which was taken for deleted has its words."""
        for task in db.execute("SELECT * FROM tasks WHERE job = ? AND source = ? "
                               "AND conversation = ? AND message = ? AND state = 'closed' "
                               "AND why = 'gone'", (*key, message)).fetchall():
            self._restore(db, task, at)

    def _restore(self, db, task: sqlite3.Row, at: float) -> None:
        """Bring a task back to where it stood before something that was read took it off the
        list (`was`), with the drafts that awaited the person until then. One that was part of
        another task had the reply to both, which is with that one, and waits."""
        state, _, why = (task["was"] or "new").partition(" ")
        since = task["closed_at"] if task["state"] == "closed" else task["aside_at"]
        if state == "ready" and not db.execute(
                "UPDATE drafts SET state = 'ready', replaced_at = NULL WHERE task = ? "
                "AND state = 'superseded' AND replaced_at = ?", (task["id"], since)).rowcount:
            state = "new"
        self.put(db, task["id"], state, at, why=why or None)

    def _store(self, db, key: tuple, message: dict, at: float) -> str:
        """Keep one message of the conversation `key`, once, and say what this read of it was.

        `waiting` for a message that is read for the first time and is not whole: it is
        stored as it is, and nothing comes of it. `new` for the first read that gives a
        message whole, or `context` where that message is no work: a stored row that waited
        takes everything from that read. `edited` where the words, the quote or the file
        names of a whole message differ from the stored ones: the message takes the new
        ones. `gone` where the reader says for the first time of a stored message that it was
        deleted: the moment is kept, and so are the words where they had been read. Otherwise
        `same`: a read that is not whole changes nothing else of a stored message, whole or not.
        """
        where = " WHERE job = ? AND source = ? AND conversation = ? AND id = ?"
        values = (*key, message["id"])
        stored = db.execute("SELECT digest, waiting, gone_at FROM messages" + where,
                            values).fetchone()
        files = json.dumps(message["files"], ensure_ascii=False)
        whole = _whole(message)
        if stored is None or (stored["waiting"] and whole):
            db.execute(
                "INSERT OR REPLACE INTO messages (job, source, conversation, id, author, own, "
                "sent, text, quote, files, images, digest, context, waiting, named) VALUES (?, "
                "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, message["author"], message["own"], message["sent"], message["text"],
                 message["quote"], files, message["images"], message["digest"],
                 message["context"], not whole, message["named"]))
            if not whole:
                return "waiting"
            return "context" if message["context"] else "new"
        if not whole:
            if not message["gone"] or stored["gone_at"] is not None:
                return "same"
            db.execute("UPDATE messages SET gone_at = ?" + where, (at, *values))
            return "gone"
        if stored["gone_at"] is not None:
            # A page that was slow showed nothing of it, or its author took the deletion back.
            db.execute("UPDATE messages SET gone_at = NULL" + where, values)
            self._back(db, key, message["id"], at)
        if stored["digest"] == message["digest"]:
            return "same"
        db.execute("UPDATE messages SET text = ?, quote = ?, files = ?, images = ?, digest = ?, "
                   "named = ?, edited = 1" + where,
                   (message["text"], message["quote"], files, message["images"],
                    message["digest"], message["named"], *values))
        return "edited"

    def _version(self, db, key: tuple, chat: dict, message: dict, version: int,
                 at: float) -> int | None:
        """File one version of a message as a task, with the words of that version. It waits,
        or is set aside at once (`_judge`). A version exists once, and filing it again changes
        nothing. In a conversation of which the person wants nothing no task is filed. -> the
        number of the task, or None where none was filed."""
        if chat["follow"] == "none":
            return None
        made = db.execute("INSERT OR IGNORE INTO tasks (job, source, conversation, message, "
                          "version, author, text, quote, files, images, state, filed_at) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)",
                          (*key, message["id"], version, *_words(message), at))
        if not made.rowcount:
            return None
        self._judge(db, key, chat, message, made.lastrowid, at)
        return made.lastrowid

    def _judge(self, db, key: tuple, chat: dict, message: dict, identifier: int,
               at: float) -> None:
        """Have the task of a message wait, or set it aside where the message is not meant for
        the person or is too short to ask anything."""
        # Only a quote is held against them, and there can be years of them.
        def his():
            return (row["text"] for row in (db.execute(
                "SELECT text FROM messages WHERE job = ? AND source = ? AND conversation = ? "
                "AND own = 1 AND waiting = 0 ORDER BY id DESC", key) if message["quote"] else ()))
        others = self._others(db, key) if chat["kind"] == "meeting" else 0
        why = addressing.meant(message, {**chat, "others": others}, chat["names"], his())
        self.put(db, identifier, "aside" if why else "new", at, why=why or None)
        self._filed(db, key[0], identifier,
                    lambda: addressing.certain(message, chat, chat["names"], his()))

    def _others(self, db, key: tuple) -> int:
        """How many other people have written in a conversation, as far as it is known. A message
        that was deleted before it was read has no author, and tells of nobody."""
        return db.execute("SELECT COUNT(DISTINCT author) FROM messages WHERE job = ? "
                          "AND source = ? AND conversation = ? AND own = 0 AND author != ''",
                          key).fetchone()[0]

    def _edited(self, db, key: tuple, chat: dict, message: dict, at: float) -> tuple[int, int]:
        """Take an edit of somebody else's message to the tasks of that message. -> how many
        tasks that filed and how many it closed.

        Nobody was given the words of a task that still waits, or that was set aside when it
        was filed (`_UNSEEN`), so that task takes the new ones, and is judged by them: an edit
        can add the name of the person. In a conversation of which the person wants nothing
        by now it stays where it is. Whoever took a task was given its words: the new ones are
        then the next version, a task of its own, which is the person's where they had made the
        earlier one theirs. The earlier version keeps its words, and is closed as `replaced`
        unless it was closed before, so that one message has one task that is open. What was
        part of it is another message, and waits by itself (`_alone`). An edit that reads as
        context files no version, and a message that never was a task stays none.
        """
        latest = db.execute(
            "SELECT id, version, state, why, kept FROM tasks WHERE job = ? AND source = ? "
            "AND conversation = ? AND message = ? ORDER BY version DESC LIMIT 1",
            (*key, message["id"])).fetchone()
        if latest is None:
            return 0, 0
        if latest["state"] == "new" or latest["state"] == "aside" and latest["why"] in _UNSEEN:
            db.execute("UPDATE tasks SET author = ?, text = ?, quote = ?, files = ?, images = ? "
                       "WHERE id = ?", (*_words(message), latest["id"]))
            if chat["follow"] != "none":
                self._judge(db, key, chat, message, latest["id"], at)
            return 0, 0
        if message["context"]:
            return 0, 0
        newer = self._version(db, key, chat, message, latest["version"] + 1, at)
        if newer is None or latest["state"] == "closed":
            return int(newer is not None), 0
        if latest["state"] == "yours" or latest["kept"]:
            self.put(db, newer, "yours", at, kept=latest["kept"])
        self._alone(db, latest, at)
        self.put(db, latest["id"], "closed", at, why="replaced")
        return 1, 1

    # The life of a task

    def card(self, job: str, identifier: int | str, card: str | int, state: str,
             note: str = "") -> dict:
        """Take what is reported of the card on which an agent works on a task. -> the task.

        `queued` says that the card exists and nobody has taken it: the task still waits, and
        an edit of its message still replaces its words. `working` takes a task that waits.
        `blocked` changes no state. With each of the three the `WORKING_DAYS` of a task that the
        agent has begin anew. `ended` closes a task that waits or that the agent has as
        `no_reply`. Any other stays what it is, because the card is done and the person's part
        is not: a draft of it awaits the person, it is the person's or waits for somebody else,
        or it was set aside. A note that is not empty replaces the task's note. A task has
        one card: its id is kept from the first report on, and a report from another card is
        refused. A report about a closed task changes nothing but the note.

        The id of the card, without the spaces around it, may have `CARD_LIMIT` characters
        and the note `NOTE_LIMIT`. A longer one is refused with `bad_request`, in a sentence
        that says how long it is and how long it may be. A promise needs no reply in the first
        place, so one that the agent has is the person's again when the card `ended`.
        """
        if not isinstance(state, str) or state not in CARD_STATES:
            raise TasksError("bad_request", "state must be one of: " + ", ".join(CARD_STATES))
        card = _text(str(card) if type(card) is int else card, "card").strip()
        if not card:
            raise TasksError("bad_request", "card must be the id of the card")
        card = _within(card, "card", CARD_LIMIT)
        note = _within(_text(note, "note"), "note", NOTE_LIMIT)
        with self._write() as db:
            task = self._found(job, identifier)
            if task["card"] not in (None, card):
                raise TasksError("not_allowed", "this task has another card")
            if note:
                db.execute("UPDATE tasks SET note = ? WHERE id = ?", (note, task["id"]))
            if task["state"] != "closed":
                db.execute("UPDATE tasks SET card = ? WHERE id = ?", (card, task["id"]))
                if state == "working" and task["state"] == "new" \
                        or state != "ended" and task["state"] == "working":
                    self.put(db, task["id"], "working", self.clock())
                elif state == "ended" and task["state"] in ("new", "working"):
                    if chores.no_reply(task):
                        self.put(db, task["id"], "yours", self.clock())
                    else:
                        self.put(db, task["id"], "closed", self.clock(), why="no_reply")
            return _task(self._found(job, identifier))

    def draft(self, job: str, identifier: int | str, text: str) -> dict:
        """Store the reply the person is to send in the task's conversation, and make the task
        `ready`. A draft of the task that awaited the person until now is superseded. A task that
        was part of another one is one of its own then, because the list has no parts. The words
        are not judged, beyond that there are some and not too many.

        The draft is answered as `{"id", "task", "conversation", "state", "text", "created",
        "replaced", "sent"}`, with both times in seconds by the server's clock. `sent` is None
        until a message of the person's own is read that is this draft.
        """
        text = _text(text, "text", TEXT_LIMIT)
        if not text.strip():
            raise TasksError("bad_request", "text must hold the words of the draft")
        with self._write() as db:
            task = _of_a_message(self._found(job, identifier))
            if task["state"] == "closed":
                raise TasksError("not_allowed", "this task is closed and takes no draft")
            at = self.clock()
            self._retire(db, task["id"], at)
            made = db.execute(
                "INSERT INTO drafts (job, source, task, conversation, text, state, created_at, "
                "round) VALUES (?, ?, ?, ?, ?, 'ready', ?, (SELECT COALESCE(MAX(round), 0) + 1 "
                "FROM drafts WHERE task = ?))",
                (job, task["source"], task["id"], task["conversation"], text, at,
                 task["id"])).lastrowid
            self.put(db, task["id"], "ready", at, lost_at=None, part_of=None)
            return _draft(db.execute("SELECT * FROM drafts WHERE id = ?", (made,)).fetchone())

    def close(self, job: str, identifier: int | str, why: str, note: str = "",
              way: str = "program") -> dict:
        """Close a task on request. -> the task.

        `dismissed` and `done` are the person's word and close a task in any other state: it
        needs no reply, or it is done. `no_reply` is the word of an agent that found nothing to
        send, which a task that is the person's does not allow, whether a draft awaits them or
        not, and neither does a promise. Closing a closed task answers what it is and changes
        nothing. A note that is not empty becomes the task's note; one of more than `NOTE_LIMIT`
        characters is refused with `bad_request`, in a sentence that says how long it is and how
        long it may be.

        A task that is closed here leaves a line in the record of what was changed, in the same
        transaction. `way` is the way by which the request came, as that record names it
        (`jobos.server.changes`).
        """
        if not isinstance(why, str) or why not in CLOSINGS:
            raise TasksError("bad_request", "why must be one of: " + ", ".join(CLOSINGS))
        note = _within(_text(note, "note"), "note", NOTE_LIMIT)
        with self._write() as db:
            task = self._found(job, identifier)
            if task["state"] != "closed":
                if why == "no_reply":
                    _of_a_message(task)
                if why == "no_reply" and who(task["state"]) == "you":
                    has = ("a draft of this task awaits the person" if task["state"] == "ready"
                           else "this task is the person's")
                    raise TasksError("not_allowed", f"{has}, so it cannot be closed as no_reply")
                if note:
                    db.execute("UPDATE tasks SET note = ? WHERE id = ?", (note, task["id"]))
                at = self.clock()
                self.put(db, task["id"], "closed", at, why=why)
                changes.made(db, at, way, "task_closed", job, str(task["id"]))
            return _task(self._found(job, identifier))

    def mine(self, job: str, identifier: int | str, way: str = "program") -> dict:
        """Make a task the person's own, from whatever state: one that was set aside or closed
        is open again, and one that somebody has or that has a draft is done by the person
        without it. -> the task.

        One that was part of another task is a task of its own then, with its own line on the list.
        One that was off the list is `kept` from then on: the person brought it back, so no later
        message of their own takes it off again. One that they took from the list is not. What
        they write in its chat can be the answer to it, as to any other. It leaves a line in the
        record of what was changed, as in `close`. A task that is `yours` already stays as it is
        and leaves none, unless a look at it was asked for: that is taken back with this.
        """
        with self._write() as db:
            self.take(db, self._found(job, identifier), self.clock(), way)
            return _task(self._found(job, identifier))

    def take(self, db, task: sqlite3.Row, at: float, way: str, keep: bool = True) -> None:
        """`mine` within the transaction of the caller. Without `keep` it is not the person who
        brings a task back, and what they write in its chat can take it off the list again."""
        _still_promised(task)
        if (task["state"] != "yours" or task["part_of"] is not None
                or self._moved(db, task["id"], at, "yours")):
            self.put(db, task["id"], "yours", at, **brought_back(task, keep))
            changes.made(db, at, way, "task_taken", task["job"], str(task["id"]))

    def wait(self, db, task: sqlite3.Row, whom: str, at: float, way: str) -> None:
        """Have the person wait for the answer of `whom` in a task, from whatever state, within the
        transaction of the caller. One that was off the list is `kept`, and it leaves a line in the
        record of what was changed, both as in `mine`, and it takes back a look that was asked for.
        A task that waits for the same one already stays as it is and leaves none."""
        _still_promised(task)
        if ((task["state"], task["whom"]) != ("waiting", whom) or task["part_of"] is not None
                or self._moved(db, task["id"], at, "waiting")):
            self.put(db, task["id"], "waiting", at, whom=whom, **brought_back(task))
            changes.made(db, at, way, "task_waiting", task["job"], str(task["id"]))

    def join(self, db, first: int, others: list[int], at: float) -> None:
        """Make the tasks `others` a part of the task `first`, because one result is for them all,
        within the transaction of the caller. What was part of one of them is part of `first` as
        well then, so that no part has parts. No draft of any of them awaits the person any more:
        the result takes their place."""
        for other in others:
            db.execute("UPDATE tasks SET part_of = ?1 WHERE id = ?2 OR part_of = ?2",
                       (first, other))
        db.execute("UPDATE tasks SET part_of = NULL WHERE id = ?", (first,))
        self._retire(db, first, at)

    def under(self, db, task: int, leads: dict | sqlite3.Row, at: float, **said) -> None:
        """Make a task a part of the one that `leads`, with all that was part of it, within the
        transaction of the caller. It goes where that one is, and that one stays as it is. `said`
        are columns of `_SAID` that change with it."""
        self.put(db, task, leads["state"], at,
                 **{**said, "whom": leads["whom"], "part_of": leads["id"]})
        db.execute("UPDATE tasks SET part_of = ? WHERE part_of = ?", (leads["id"], task))

    def same(self, job: str, identifier: int | str, other: int | None,
             way: str = "program") -> dict:
        """Have two open tasks be one line, because the person says that they are the same thing. ->
        the task that leads.

        A message leads a promise, because it has the chat, and of two messages the older one leads
        (`promises.order`). The other is a part of it from then on, with all that was part of that
        one, and goes where it goes. A reply to the one that leads still awaits the person. One to
        the other does not, because there is one reply to both. Each keeps what was said of it. A
        task that was part of a third one leaves that.

        With None for `other` the task is the same as no other one: a part is a line of its own
        again, and one that leads loses its parts. A promise is the person's then. A message that an
        agent has, or whose reply was one to both, waits for an agent, and every other one stays
        where it is.

        What is so already stays as it is. A change leaves a line in the record of what was
        changed. Refused is `bad_request` for what is no other task, and `not_allowed` for one that
        is off the list.
        """
        if other is not None and type(other) is not int:
            raise TasksError("bad_request", "as is the number of another task, or null for none")
        with self._write() as db:
            task, at = _on_the_list(self._found(job, identifier)), self.clock()
            parts = [task] if task["part_of"] is not None else []
            if other is None:
                parts = parts or self._all("SELECT * FROM tasks WHERE part_of = ? ORDER BY id",
                                           (task["id"],))
                for part in parts:
                    self._apart(db, part, at)
                    changes.made(db, at, way, "task_parted", job, str(part["id"]))
                return _task(self._found(job, task["id"]))
            second = self._found(job, other)
            if second["id"] == task["id"]:
                raise TasksError("bad_request", "a task is the same as another one, not as itself")
            second = _on_the_list(self._found(job, second["part_of"] or second["id"]))
            if (task["part_of"] or task["id"]) == second["id"]:
                return _task(second)
            for part in parts:
                self._apart(db, part, at)
            first, last = sorted((self._found(job, task["id"]), second), key=promises.order)
            # Also where `put` leaves both, because the one that leads is `new` or `ready`.
            self._moved(db, last["id"], at)
            self._retire(db, last["id"], at)
            self.under(db, last["id"], first, at)
            changes.made(db, at, way, "task_joined", job, f"{first['id']} and {last['id']}")
            return _task(self._found(job, first["id"]))

    def _apart(self, db, part: dict | sqlite3.Row, at: float) -> None:
        """Make a part of a task a task of its own, as `same` says it of each. A look that has it
        with the other one would join the two again, and has it no more."""
        self._moved(db, part["id"], at)
        state = "yours" if chores.no_reply(part) else \
            "new" if part["state"] in ("ready", "working") else part["state"]
        self.put(db, part["id"], state, at, part_of=None)

    def follow(self, job: str, identifier: int | str, how: str | None,
               way: str = "program") -> dict:
        """Keep the person's word on the conversation of a task: which of its messages are meant
        for them (`FOLLOWS`), or None, which takes the word back. -> the task.

        It holds for the messages that come from then on, and changes no task that is there. A
        word that is another one than before leaves a line in the record of what was changed.
        """
        if how is not None and (not isinstance(how, str) or how not in FOLLOWS):
            raise TasksError("bad_request", f"follow must be one of: {', '.join(FOLLOWS)}, or "
                                            "null for none of these")
        with self._write() as db:
            task = _of_a_message(self._found(job, identifier))
            if task["follow"] != how:
                db.execute("UPDATE conversations SET follow = ? WHERE job = ? AND source = ? "
                           "AND id = ?", (how, job, task["source"], task["conversation"]))
                changes.made(db, self.clock(), way, "task_chat", job, str(task["id"]))
            return _task(self._found(job, identifier))

    def put(self, db, identifier: int, state: str, at: float, **columns) -> None:
        """Bring a task into a state at the moment `at`. This is the one place that writes a
        state. `db` is the connection within the transaction that makes the change.

        `columns` are further columns of the task that change with it, those of `_PLACE` and
        `_SAID`. `why` says why a task is off the list, and one that is `aside` and is closed
        without another word keeps the one it has. An open task has none, and nothing else that
        said why and since when it was off the list.

        The draft of the task that awaited the person stops awaiting where the new state is
        another one than `ready`. A task that is part of this one goes where it goes: it takes
        its state, what is said of its place (`_PLACE`) and for whom the person waits, and keeps
        what is said of itself. A part that is closed by itself is part of nothing any more, unless
        `part_of` is given: the next reply to the other one would open it again. A promise that is
        part of this one is closed with it where this one was dismissed or is done (`_BOTH`). Where
        anything else takes this one off the list, the promise stays, as a task of its own.
        """
        if state not in STATES or not columns.keys() <= {*_PLACE, *_SAID}:
            raise ValueError(f"no state or no column of a task: {state}, {', '.join(columns)}")
        if state == "closed":
            columns = {"part_of": None, **columns}
        # One that waits is looked at by whoever has it to look at, also with the words of an edit.
        if state != "new" and self._moved(db, identifier, at, state) \
                and columns.get("was") == "working":
            columns["was"] = "new"      # nobody is at it any more when it comes back
        if state != "ready":
            self._retire(db, identifier, at)
        if state == "aside" or state == "closed" and columns.get("why") not in _BOTH:
            self._promises_stay(db, identifier, at)
        place = {"state": state, "was": None, "closed_at": at if state == "closed" else None,
                 "working_at": at if state == "working" else None}
        if state == "aside":
            place["aside_at"] = at
        elif state != "closed":
            place |= {"why": None, "own_message": None, "aside_at": None}
        place |= {name: columns[name] for name in _PLACE if name in columns}
        if state == "waiting" and "whom" in columns:
            place["whom"] = columns["whom"]
        said = {name: columns[name] for name in _SAID if name in columns}
        for values, which in ((place, "id = ?1 OR part_of = ?1"), (said, "id = ?1")):
            if values:
                sets = ", ".join(f"{name} = ?{at}" for at, name in enumerate(values, 2))
                db.execute(f"UPDATE tasks SET {sets} WHERE {which}",
                           (identifier, *values.values()))

    def _promises_stay(self, db, identifier: int, at: float) -> None:
        """Make the promises that are part of a task a task of their own, which is the person's.
        They are the same thing without the message as well, so the first leads the others."""
        first = None
        for part, in db.execute("SELECT id FROM tasks WHERE part_of = ? AND source = ? "
                                "ORDER BY id", (identifier, promises.SOURCE)).fetchall():
            self.put(db, part, "yours", at, part_of=first)
            first = first or part

    def _retire(self, db, identifier: int, at: float) -> None:
        """The draft of a task that awaited the person stops awaiting at this moment, and so
        does that of a part of the task."""
        db.execute("UPDATE drafts SET state = 'superseded', replaced_at = ?2 WHERE state = 'ready' "
                   "AND task IN (SELECT id FROM tasks WHERE id = ?1 OR part_of = ?1)",
                   (identifier, at))

    # Asking

    def plan(self, job: str, source: str) -> dict:
        """What a reader of the application `source` is told before a pass.

        `since` is the moment from which a message is work, in milliseconds, as the server
        holds it for the job: the newest moment at which one of its readers was switched on,
        and 0 while no delivery has come. A reader that gave a moment from the future is
        taken to have been switched on when it delivered that moment.

        `known` holds for each conversation `{"index", "section", "unread", "age", "last"}`:
        its place, its section and its unread mark as the list showed them at its last turn,
        or when it was first seen where it had none (`index` is None where the list gave
        none), the seconds since the pass of its last turn began (None where it had none),
        and the id of its newest stored message ("" where it has none). A conversation had
        its turn in a pass that read it or failed to read it. The age is counted by the
        server's clock at the moment of this answer and is never below zero.

        `force` names the conversations with a task that is `working`, `ready` or `yours`,
        where an answer of the person is awaited: the one whose turn was longest ago first, and
        one that never had a turn before all. Those in which nobody but the person is at work
        come behind the others. `limits` is `LIMITS`.
        """
        if not isinstance(source, str) or source not in SOURCES:
            raise TasksError("bad_request", "source must be one of: " + ", ".join(SOURCES))
        with self._lock:
            since = self._all("SELECT since FROM reader_since WHERE job = ? AND source = ?",
                              (job, source))
            rows = self._all("SELECT * FROM conversations WHERE job = ? AND source = ?",
                             (job, source))
            force = self._all(
                "SELECT c.id FROM conversations c JOIN tasks t ON t.job = c.job "
                "AND t.source = c.source AND t.conversation = c.id "
                "AND t.state IN ('working', 'ready', 'yours') WHERE c.job = ? AND c.source = ? "
                "GROUP BY c.id ORDER BY MIN(t.state = 'yours'), c.read_at, c.id", (job, source))
            now = self.clock()
        known = {row["id"]: {"index": row["position"], "section": row["section"],
                             "unread": bool(row["unread"]), "age": _age(row["read_at"], now),
                             "last": row["last"]} for row in rows}
        return {"since": since[0]["since"] if since else 0, "known": known,
                "force": [row["id"] for row in force], "limits": dict(LIMITS)}

    def reader(self, job: str) -> list[dict]:
        """The health of the job's readers, one for each computer and application.

        Each is `{"client", "source", "last", "good", "error", "detail", "failed", "busy",
        "seconds", "frames"}`: when the last delivery came and when the last good one (None
        where none was good yet), the error of the last delivery and its sentence for a person,
        how many deliveries failed in a row, how long the last pass took, and how its tab
        drew as far as the delivery said. `busy` counts the deliveries in a row of passes that
        opened nothing through nobody's fault: those that found the browser in use by another
        caller and those that found the person looking at the reader's tab. Such a pass
        neither counts as failed nor ends a row of failures.
        """
        rows = self._all("SELECT * FROM readers WHERE job = ? ORDER BY client, source", (job,))
        return [{"client": row["client"], "source": row["source"], "last": row["last_at"],
                 "good": row["good_at"], "error": row["error"], "detail": row["detail"],
                 "failed": row["failed"], "busy": row["busy"], "seconds": row["seconds"],
                 "frames": json.loads(row["frames"])} for row in rows]

    def events(self, job: str, limit: int = 50) -> list[dict]:
        """What somebody should hear of the job's readers: the newest events, newest first,
        `limit` of them at most, which is a whole number from 1 to `EVENTS_LIMIT`.

        Each is `{"id", "at", "client", "source", "kind", "conversation", "title", "error",
        "detail"}`. `kind` is `failing` (the delivery with which a row of failures reached
        `FAILING`, with its error and its sentence), `working` (the good delivery that ended
        such a row), `mark_lost` (a read took the person's unread mark of the conversation
        and could not give it back), `incomplete` (a read could not reach the messages
        stored before it, so messages of the conversation may be missing) or `stuck` (the
        read with which the reads of the conversation that failed in a row reached `STUCK`,
        with the error of that read: the conversation cannot be read, and no message of it
        becomes a task). `conversation` and `title` are the id and the title of the
        conversation, "" where the event has none or the title is not known.
        """
        limit = _whole_number(limit, "limit", 1, EVENTS_LIMIT + 1)
        rows = self._all(
            "SELECT e.*, c.title FROM reader_events e LEFT JOIN conversations c "
            "ON c.job = e.job AND c.source = e.source AND c.id = e.conversation "
            "WHERE e.job = ? ORDER BY e.id DESC LIMIT ?", (job, limit))
        return [{"id": row["id"], "at": row["at"], "client": row["client"],
                 "source": row["source"], "kind": row["kind"],
                 "conversation": row["conversation"], "title": row["title"] or "",
                 "error": row["error"], "detail": row["detail"]} for row in rows]

    def tasks(self, job: str, state: str | None = None) -> list[dict]:
        """The job's tasks, newest first: all of them, those of one state, with `open` those
        that are neither `aside` nor `closed`, or with `answered` the guesses of the last
        `LOOKED_AT` seconds. Those are the tasks that were set aside because the person wrote
        something after the message, or because it is short. Whoever can read both sees whether
        the guess was right. A task that is part of another one is not among them: `task` has it
        with that one.

        Each is `{"id", "state", "why", "note", "card", "filed", "closed", "source",
        "conversation", "title", "message", "version", "author", "text", "draft"}`: `message`
        is the id of the message the task was filed for, `author` who wrote it and `text` the
        first characters of its words, both as the task's own version holds them, `title` the
        title of its conversation, and `draft` the words of its draft that awaits the person,
        of several to choose from those of the first, None where none does. Times are seconds
        since 1970 by the server's clock.

        With these it has:

        - `who` has the task (the function `who`), and `whom` the person waits for;
        - `what` is asked in one line, what is `missing` for a reply, what is `to_do` and `by`
          which day, `YYYY-MM-DD` or None: what an agent or the person said of it, "" where
          nobody did;
        - of its conversation the `kind` (`two`, `group`, `meeting`, or "" where the reader could
          not tell), the `link` that opens it, or "", and in `follow` the person's word on which
          of its messages are meant for them, or None;
        - `own`, the message of the person's own that set the task aside, `{"sent", "text"}`
          with the application's time in milliseconds and its first characters, or None;
        - `lost`, when a deletion took its reply, `replaces`, the number of the task that an edit
          of the message closed for this one, `part_of`, the number of the task that this one is
          part of, and `standing`, each None where there is none.

        A task that is a promise has the source `promises.SOURCE`, the identifier of its statement
        as its `message`, the first characters of that as its `text`, and neither an author nor a
        conversation. It has one key more, `promised`, as `promises.told` gives it, and so has the
        task of a message that a promise is part of.
        """
        query, values = _TASK + " AND t.part_of IS NULL", [job]
        if state == "open":
            query += " AND t.state NOT IN ('aside', 'closed')"
        elif state == "answered":
            query += (" AND t.state = 'aside' AND t.why IN ('own_words', 'short') "
                      "AND t.aside_at > ?")
            values.append(self.clock() - LOOKED_AT)
        elif isinstance(state, str) and state in STATES:
            query += " AND t.state = ?"
            values.append(state)
        elif state is not None:
            raise TasksError("bad_request",
                             "state must be one of: open, answered, " + ", ".join(STATES))
        # Of the tasks that one delivery filed, the one of the later message is the newer.
        order = f" ORDER BY t.filed_at DESC, {promises.BY_MESSAGE} DESC, t.id DESC"
        return [_task(row) for row in self._rows(query + order, values)]

    def aside(self, job: str) -> dict[str, int]:
        """How many tasks of the job are set aside, by the word that says why. A part of another
        one is not counted, as it is not listed."""
        rows = self._all("SELECT why, COUNT(*) AS many FROM tasks WHERE job = ? "
                         "AND state = 'aside' AND part_of IS NULL GROUP BY why ORDER BY why",
                         (job,))
        return {row["why"]: row["many"] for row in rows}

    def counted(self, job: str, since: float) -> dict:
        """How the chats of the job were read since the moment `since`, in numbers and without a
        word of anybody. By them a person sees what the reader of a real account cannot do.

        `messages` were sent since then and read, `own` of them by the person. `mentions` of
        them mention somebody, and `named` of these the person. `gone` were found deleted.
        `wordless` are the messages of somebody else that show no words, no quote, no file and no
        picture although they are older than `DRAWN`: no task comes of them.
        `kinds` has how many of the conversations that had a turn are of two people, a group, of
        a meeting, or of a kind that the reader could not tell (""). `read_after` has the
        seconds from the sending of a message of somebody else to its task: half of them took
        as long as the first number at the most, and nine in ten as long as the second. It is
        empty where there was none.
        """
        with self._lock:
            [said] = self._all(
                "SELECT COUNT(*) AS messages, COALESCE(SUM(own), 0) AS own, "
                "COUNT(named) AS mentions, COALESCE(SUM(named), 0) AS named FROM messages "
                "WHERE job = ? AND waiting = 0 AND sent >= ?", (job, since * 1000))
            [gone] = self._all("SELECT COUNT(*) AS gone FROM messages WHERE job = ? "
                               "AND waiting = 0 AND gone_at >= ?", (job, since))
            # A row without an author is none that a person can look for: it was deleted before it
            # was read for the first time, or the page never drew it.
            [bare] = self._all(
                "SELECT COUNT(*) AS wordless FROM messages WHERE job = ? AND waiting = 1 "
                "AND own = 0 AND context = 0 AND TRIM(author) != '' AND gone_at IS NULL "
                "AND sent >= ? AND sent < ?",
                (job, since * 1000, (self.clock() - DRAWN) * 1000))
            kinds = self._all("SELECT kind, COUNT(*) AS many FROM conversations WHERE job = ? "
                              "AND read_at >= ? GROUP BY kind", (job, since))
            filed = self._all(
                "SELECT t.filed_at - m.sent / 1000.0 AS after FROM tasks t JOIN messages m "
                "ON m.job = t.job AND m.source = t.source AND m.conversation = t.conversation "
                "AND m.id = t.message WHERE t.job = ? AND t.version = 1 AND m.sent >= ? "
                "ORDER BY after", (job, since * 1000))
        held = {row["kind"]: row["many"] for row in kinds}
        # The server's clock can be behind that of the application.
        after = [max(0.0, round(row["after"], 3)) for row in filed]
        return {**dict(said), **dict(gone), **dict(bare),
                "kinds": {kind: held.get(kind, 0) for kind in KINDS},
                "read_after": [after[-(-len(after) * tenths // 10) - 1] for tenths in (5, 9)]
                if after else []}

    def last(self, job: str) -> float | None:
        """When the messages of a conversation of the job were last read, or None where none
        were: the moment its pass began. A read that failed gave no message."""
        [row] = self._all("SELECT MAX(read_at) AS at FROM conversations WHERE job = ? "
                          "AND failed = 0", (job,))
        return row["at"]

    def task(self, job: str, identifier: int | str) -> dict:
        """One task: what `tasks` lists of it, and with it `asked` (the message of its version
        whole: the author, the words, the quote, the file names and the pictures as the task
        holds them, the rest as the message is stored), `earlier` (up to 25 messages of the
        conversation before it), `later` (every message after it), both in the order they
        were sent, `drafts` (its drafts as `drafts.of` gives them, oldest first), `rests_on` (what
        is `missing`, `to_do` or in its `note` rests on, as `drafts.rests_on` gives it) and `parts`
        (the tasks that are part of it, as the list gives a task). A draft the person sent says so
        in `sent`:
        `{"conversation", "message", "share", "how"}`, the message of the person's own that it was,
        how much of the draft that message carries, and how it was sent.

        A message is `{"id", "author", "own", "sent", "text", "quote", "files", "images",
        "edited", "context"}`; `sent` is the application's time in milliseconds. Of one that its
        author has deleted `gone` is True, and it has nothing of what it held. `asked` is not
        among those: a task whose message was deleted is closed, and says why. A promise has no
        message, so `asked` is None and the two others are empty. Its words stand under `promised`.
        A task that JobOS filed itself has its own words under `asked`, and the two others are empty
        (`jobos.server.chores`).
        """
        from jobos.server import drafts     # which rests on this module

        with self._lock:
            row = self._found(job, identifier)
            where = ("SELECT * FROM messages WHERE job = ? AND source = ? AND conversation = ? "
                     "AND waiting = 0 ")
            key = (job, row["source"], row["conversation"], row["message"])
            asked = self._all(where + "AND id = ?", key)
            earlier = self._all(where + "AND id < ? ORDER BY id DESC LIMIT ?", (*key, EARLIER))
            later = self._all(where + "AND id > ? ORDER BY id", key)
            parts = self._rows(f"{_TASK} AND t.part_of = ? ORDER BY t.source = ?, "
                               f"{promises.BY_MESSAGE}, t.id", (job, row["id"], promises.SOURCE))
            written = drafts.of(self._connection, row["id"])
            # Without one of the three nothing was ever said to rest on something.
            rests = (drafts.rests_on(self._connection, row["id"], 0)
                     if row["missing"] or row["to_do"] or row["note"] else [])
        return {**_task(row, True),
                "asked": _asked(asked[0], row) if asked else chores.asked(row),
                "earlier": [_said(message) for message in reversed(earlier)],
                "later": [_said(message) for message in later],
                "parts": [_task(part, True) for part in parts], "rests_on": rests,
                "drafts": written}

    def _rows(self, query: str, values: tuple | list, only: int | None = None) -> list[dict]:
        """The rows of a query that begins as `_TASK` does, and so has the job as its first value.
        Each has under `promised` the statement that `promises.of` reads for it, or None. `only`
        says that there is one row at the most, that of the task with this number."""
        with self._lock:
            rows = self._all(query, values)
            said = promises.of(self._all, values[0], only, self._began)
        return [{**row, "promised": said.get(row["id"])} for row in rows]

    def _found(self, job: str, identifier: int | str) -> dict:
        """The job's task of that number, or `not_found`."""
        number = None
        if isinstance(identifier, str) and re.fullmatch(r"[0-9]{1,18}", identifier):
            number = int(identifier)
        elif type(identifier) is int and 0 <= identifier < 2 ** 62:
            number = identifier
        rows = [] if number is None else self._rows(_TASK + " AND t.id = ?", (job, number), number)
        if not rows:
            raise TasksError("not_found", "this job has no task of that number")
        return rows[0]


def brought_back(task: sqlite3.Row, keep: bool = True) -> dict:
    """What `Tasks.put` writes of a task beside its state where the person puts it on the list
    by itself. It is part of no other task then, and `kept` if it was off the list. Without
    `keep` it is not the person who does so."""
    back = {"kept": 1} if keep and task["state"] in ("aside", "closed") else {}
    return {"part_of": None, **back}


def _on_the_list(task: dict) -> dict:
    """The task, where it is open. What is off the list goes with nothing."""
    if task["state"] in ("aside", "closed"):
        raise TasksError("not_allowed", f"Task {task['id']} is off the list. Open it again first.")
    return task


def _of_a_message(task: dict) -> dict:
    """The task, where it is one of a message. A promise has no chat, and neither has a task that
    JobOS filed itself, so no reply goes there."""
    if no := chores.no_reply(task):
        raise TasksError("not_allowed", no)
    return task


def _still_promised(task: dict) -> None:
    """Refuse to open the line of a statement that is no promise of the person any more. The
    statement says so, and the way back is a change of that."""
    if promises.is_one(task) and not promises.stands(task):
        raise TasksError("not_allowed", f"Task {task['id']} is no promise of the person any more: "
                                        "its statement was withdrawn or removed, or says something "
                                        "else by now.")


def _task(row: dict, whole: bool = False) -> dict:
    wrote = None
    if row["own_sent"] is not None:
        wrote = {"sent": row["own_sent"], "text": row["own_text"][:PREVIEW]}
    said, promised, text = row["promised"], promises.is_one(row), row["text"]
    if promised:
        text = said["text"] if said else ""
    more = {"promised": promises.told(said, whole)} if promised or said else {}
    return {"id": row["id"], "state": row["state"], "why": row["why"], "note": row["note"],
            "card": row["card"], "filed": row["filed_at"], "closed": row["closed_at"],
            "source": row["source"], "conversation": row["conversation"],
            "title": row["title"] or "", "message": row["message"], "version": row["version"],
            "author": row["author"], "text": text[:PREVIEW], "draft": row["draft"],
            "who": who(row["state"]), "whom": row["whom"], "what": row["what"],
            "missing": row["missing"], "to_do": row["to_do"], "by": row["deadline"],
            "kind": row["kind"] or "", "follow": row["follow"], "link": row["link"] or "",
            "own": wrote, "lost": row["lost_at"], "replaces": row["replaces"],
            "part_of": row["part_of"], "standing": None, **more}


def _words(message: dict) -> tuple:
    """What a task holds of its version of a message, as the message was read: the author,
    the words, the quote, the file names and how many pictures."""
    return (message["author"], message["text"], message["quote"],
            json.dumps(message["files"], ensure_ascii=False), message["images"])


def _asked(message: sqlite3.Row, task: sqlite3.Row) -> dict:
    """The message a task was filed for, in the words of that task's version: what the task
    holds of it, and the rest as the message is stored."""
    said = {**_said(message), "author": task["author"], "text": task["text"],
            "quote": task["quote"], "files": json.loads(task["files"]),
            "images": task["images"]}
    said.pop("gone", None)
    return said


def _said(row: sqlite3.Row) -> dict:
    """A message of a conversation. The records keep the words of one that its author has deleted,
    because a page that was slow can have looked like that. What somebody took back is shown to
    nobody again, so they are not given."""
    said = {"id": row["id"], "author": row["author"], "own": bool(row["own"]),
            "sent": row["sent"], "text": row["text"], "quote": row["quote"],
            "files": json.loads(row["files"]), "images": row["images"],
            "edited": bool(row["edited"]), "context": bool(row["context"])}
    if row["gone_at"] is not None:
        said |= {"text": "", "quote": "", "files": [], "images": 0, "gone": True}
    return said


def _draft(row: sqlite3.Row) -> dict:
    sent = None
    if row["sent_message"] is not None:
        sent = {"conversation": row["sent_in"], "message": row["sent_message"],
                "share": row["share"], "how": row["how"]}
    return {"id": row["id"], "task": row["task"], "conversation": row["conversation"],
            "state": row["state"], "text": row["text"], "created": row["created_at"],
            "replaced": row["replaced_at"], "sent": sent}


def _offered(row: sqlite3.Row) -> dict:
    """A draft as it is given to the function that says which draft a message is. Its times
    are milliseconds there, as the times of messages are."""
    replaced = None if row["replaced_at"] is None else round(row["replaced_at"] * 1000)
    return {"id": row["id"], "conversation": row["conversation"], "text": row["text"],
            "created": round(row["created_at"] * 1000), "state": row["state"],
            "replaced": replaced,
            "asked": {"conversation": row["conversation"], "title": row["title"] or "",
                      "author": row["author"], "id": row["message"], "text": row["asked"]}}


def _age(read_at: float | None, now: float) -> float | None:
    """How many seconds ago a conversation was read, or None where it never was. A clock
    that was set back puts no read into the future."""
    return None if read_at is None else max(0.0, now - read_at)


def _name(name: str) -> str:
    """A person's name as it is compared: case and runs of spaces set aside."""
    return " ".join(name.split()).casefold()


def _whole(message: dict) -> bool:
    """Whether a read gave a message's author and something of its content: words, a quote,
    a file name or a picture. A page that is still drawing gives a row without one or the
    other."""
    content = (message["text"].strip() or message["quote"].strip() or message["files"]
               or message["images"])
    return bool(message["author"].strip() and content)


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
    return storable(value)


def storable(value: str) -> str:
    """A text as a file can hold it: half of a character pair, which a cut can leave, becomes the
    sign that stands for one that cannot be read."""
    return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _within(value: str, name: str, most: int) -> str:
    """A text that the list repeats for every task, held to the length it may have."""
    if len(value) > most:
        _refuse(f"{name} has {len(value)} characters and may have {most}")
    return value


def _named(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        _refuse(f"{name} must be the id of a conversation")
    return _text(value, name)


def _kind(value: Any, name: str) -> str:
    if value not in KINDS:
        _refuse(f'{name} must be "", "two", "group" or "meeting"')
    return value


def _link(value: Any, name: str) -> str:
    """The address that opens a conversation. The page offers it as a link, and an address of
    another kind can be one that the browser runs, so any but one of the web is taken for none."""
    value = _text(value, name)
    return value if re.fullmatch(r"https://[^\s/]\S*", value) else ""


def _mark(value: Any, name: str) -> str:
    if value not in MARKS:
        _refuse(f'{name} must be "", "restored" or "lost"')
    return value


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
    # When the reader was last switched on, on the computer that delivers. Without such a
    # moment everything would be work, also what was said long before.
    since = _whole_number(body.get("since"), "since", 1, _MILLISECONDS)
    frames = body.get("frames", {})
    if not isinstance(frames, dict):
        _refuse("frames must be an object")
    return {
        "source": body["source"],
        "names": names,
        "since": since,
        "ok": _flag(body.get("ok"), "ok"),
        "error": _text(body.get("error", ""), "error"),
        "detail": _text(body.get("detail", ""), "detail"),
        "seconds": _number(body.get("seconds"), "seconds", 0.0, float(SECONDS_LIMIT)),
        "frames": _frames(frames),
        "list": [_listed(row, f"list[{number}]") for number, row
                 in enumerate(_rows(body.get("list", []), "list", LIST_LIMIT))],
        "reads": [_reading(row, f"reads[{number}]", own, body["source"]) for number, row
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
            "unread": _flag(row.get("unread", False), f"{name}.unread"),
            "kind": _kind(row.get("kind", ""), f"{name}.kind"),
            "link": _link(row.get("link", ""), f"{name}.link")}


def _reading(row: dict, name: str, own: set[str], source: str) -> dict:
    read = {"id": _named(row.get("id"), f"{name}.id"),
            "skipped": _flag(row.get("skipped", False), f"{name}.skipped")}
    if read["skipped"]:
        return read
    messages = _rows(row.get("messages", []), f"{name}.messages", MESSAGES_LIMIT)
    told = (_message(message, f"{name}.messages[{number}]", own, source)
            for number, message in enumerate(messages))
    return {**read, "ok": _flag(row.get("ok"), f"{name}.ok"),
            "error": _text(row.get("error", ""), f"{name}.error"),
            "title": _text(row.get("title", ""), f"{name}.title"),
            "kind": _kind(row.get("kind", ""), f"{name}.kind"),
            "link": _link(row.get("link", ""), f"{name}.link"),
            "complete": _flag(row.get("complete", True), f"{name}.complete"),
            "mark": _mark(row.get("mark", ""), f"{name}.mark"),
            "messages": [message for message in told if message is not None]}


def _message(row: dict, name: str, own: set[str], source: str) -> dict | None:
    """A message as it is stored, or None for a row that is none: only a row with a settled
    id is looked at any further."""
    identifier = _text(row.get("id"), f"{name}.id")
    if not _MESSAGE_ID.fullmatch(identifier):
        return None
    author = _text(row.get("author"), f"{name}.author")
    sent = _whole_number(row.get("sent"), f"{name}.sent", 0, _MILLISECONDS)
    if source == "teams" and sent != int(identifier):
        # The id of a message of this application is the time at which it was sent.
        _refuse(f"{name}.sent must be the number of the message's id")
    text = _text(row.get("text"), f"{name}.text", TEXT_LIMIT)
    quote = _text(row.get("quote", ""), f"{name}.quote", QUOTE_LIMIT)
    files = row.get("files", [])
    if not isinstance(files, list):
        _refuse(f"{name}.files must be a list of file names")
    if len(files) > FILES_LIMIT:
        _refuse(f"{name}.files holds more than {FILES_LIMIT} entries")
    files = [_text(file, f"{name}.files[{number}]") for number, file in enumerate(files)]
    mentions = row.get("mentions", [])
    if not isinstance(mentions, list):
        _refuse(f"{name}.mentions must be a list of names")
    if len(mentions) > MENTIONS_LIMIT:
        _refuse(f"{name}.mentions holds more than {MENTIONS_LIMIT} entries")
    mentions = [_text(one, f"{name}.mentions[{number}]") for number, one in enumerate(mentions)]
    context = _flag(row.get("context", False), f"{name}.context")
    return {
        "id": identifier, "author": author, "sent": sent, "text": text, "quote": quote,
        "files": files, "images": _whole_number(row.get("images", 0), f"{name}.images"),
        # The person's own messages are told from other people's by the name the chats show.
        "own": _name(author) in own,
        # What the reader gives as there before it was switched on. Whether a message is
        # older than the moment its job goes by is seen when the delivery is filed. Context
        # is no work, and is kept for whoever works on a later message.
        "context": context,
        "mentions": mentions,
        "gone": _flag(row.get("gone", False), f"{name}.gone"),
        "digest": hashlib.sha256(json.dumps([text, quote, files]).encode()).hexdigest(),
    }
