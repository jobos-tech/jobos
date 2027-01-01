"""The notes of a job: what was learned about it, written down to be found again.

A note belongs to one job and has a kind, a title and a text. The server keeps notes and
finds them: a person writes them with commands, and the job's agent writes them through the
owner's addresses. There are six kinds:

    brief      what the job is about, in the person's own words. A job has one.
    meeting    the record of one meeting. A meeting has one, and it names the `input` of
               the meeting that it was made from (`jobos.server.meetings.shown`). It is
               written only while the transcript made from that `input` is in force. One
               that names the `wording` of the words that it was made from as well is
               written while the meeting still begins with these words, also where it goes on.
    day        the record of one day. A day has one.
    fact       something that holds for the job. Any number.
    document   a text the person added. Any number.
    preparation  what an agent drafted for a meeting to come. A meeting has one. No request
               writes it: the server does, once it has looked up what the draft quotes
               (`jobos.server.preparations`).

Writing the brief, the note of a meeting or the note of a day again replaces the note that
is there: it keeps its identifier and the moment it was created, and gets the new title and
text. A fact or a document is replaced only where its identifier is given.

Search is plain. Every word asked for must occur in the title or in the text, compared
without regard to case and to how an accented letter is written (`compared`), and nothing is
ranked. The notes of one job are read row by row in the order of an index, the newest change
first, and the words are compared as the rows are read, so that the memory used does not grow
with the number of notes. That is meant for a few thousand short texts per job.

Every row carries the job's short name and every question is asked for one job, so that two
jobs on one server never see each other's notes, also where both have a meeting of the same
identifier. Whether a job exists is for the caller to know.

Nothing here is derived from recordings, so nothing here can be made again from them.
"""

from __future__ import annotations

import contextlib
import datetime
import math
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from typing import Any, Callable, Iterable

KINDS = ("brief", "meeting", "day", "fact", "document", "preparation")

TITLE_LIMIT = 200
"""Characters of a title, which is on one line."""

TEXT_LIMIT = 30_000
"""Characters of a text."""

EXCERPT = 300
"""How many characters of its text a list gives for each note."""

BRIEF_TITLE = "Brief"
"""The title of the brief that a person sets with `jobos server brief`."""

BRIEF_SHOWN = 2000
"""How many characters of a job's brief a chat of the job's agent starts with. The agent
reads the rest of a longer one when it asks for it."""

GIVEN = 20
"""How many notes one question of the owner's address is answered with, unless it asks for
another number."""

MOST = 100
"""The most notes one question of the owner's address can ask for."""

BODY_BYTES = 384 * 1024
"""The most bytes a request that writes a note holds. It is as wide as the longest note
that the rules above allow is as JSON, however its client writes it: a client may write
every character that is not ASCII as an escape, as Python's `json.dumps` does unasked, and
past the basic plane an escaped character takes twelve bytes. A text of `TEXT_LIMIT` such
characters then takes 360,000 bytes, and a title of `TITLE_LIMIT` of them 2,400 more."""

# Times are seconds since 1970 by the server's clock. `meeting` and `input` are set for the
# kind `meeting` and `day` for the kind `day`, and each is NULL for every other kind. The
# first three indexes hold a job to one brief, one note of a meeting and one note of a day,
# whatever writes the row, and find that note: SQLite counts no two NULLs as equal, so the
# notes of the other kinds are left alone. The last index gives the notes of a job in the
# order of a list. The text stands behind all columns but one in a row, so that a question for
# these does not read through it. `wording` is set for the kind `meeting` alone, and is NULL
# for a record that names none.
TABLES = """
CREATE TABLE IF NOT EXISTS notes (
    job     TEXT NOT NULL,
    id      TEXT NOT NULL,
    kind    TEXT NOT NULL,
    title   TEXT NOT NULL,
    meeting TEXT,
    input   TEXT,
    day     TEXT,
    created REAL NOT NULL,
    changed REAL NOT NULL,
    text    TEXT NOT NULL,
    wording TEXT,
    PRIMARY KEY (job, id)
);
CREATE UNIQUE INDEX IF NOT EXISTS notes_one_brief ON notes (job) WHERE kind = 'brief';
CREATE UNIQUE INDEX IF NOT EXISTS notes_one_of_a_meeting ON notes (job, meeting);
CREATE UNIQUE INDEX IF NOT EXISTS notes_one_of_a_day ON notes (job, day);
CREATE INDEX IF NOT EXISTS notes_by_job_changed ON notes (job, changed, id);
"""

_NOTE = "SELECT * FROM notes WHERE job = ? AND id = ?"

# What a request to write a note of each kind holds besides `kind`, `title` and `text`. A
# fact and a document may leave their `id` out, and the note of a meeting its `wording`. Every
# other key is required.
_TAKES = {"brief": (), "meeting": ("meeting", "input", "wording"), "day": ("day",),
          "fact": ("id",), "document": ("id",)}
_MAY_LACK = ("id", "wording")

# The kinds of which a job has one note for one thing, each with the condition that finds
# that note among the job's and the keys whose values the condition takes.
_ONE = {"brief": ("kind = 'brief'", ()), "meeting": ("meeting = ?", ("meeting",)),
        "day": ("day = ?", ("day",))}

# ASCII digits alone: `\d` and `int` take the digits of every script, and one day or one
# input written in two ways would be two.
_INPUT = re.compile(r"[0-9a-f]{64}")
_DAY = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_SPACE = re.compile(r"\s+")


class NotesError(Exception):
    """A request the notes do not allow. `code` is a stable word for the caller: `bad_note`,
    `bad_query`, `no_note`, `no_meeting`, `stale`, `other_words` or `other_kind`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def is_day(text: str) -> bool:
    """Whether `text` is a date that exists, written `YYYY-MM-DD`."""
    match = _DAY.fullmatch(text)
    if match is None:
        return False
    try:
        datetime.date(*map(int, match.groups()))
    except ValueError:
        return False
    return True


def _bad(message: str) -> NotesError:
    return NotesError("bad_note", message)


def _checked(body: Any) -> dict:
    """The note that a request to write one describes, held to every rule that needs no
    look at the records: `kind`, `title` and `text` as they are stored, and `meeting`,
    `input`, `wording`, `day` and `id`, each None where the request has none."""
    if not isinstance(body, dict):
        raise _bad("a note is an object with kind, title and text")
    kind = body.get("kind")
    if not isinstance(kind, str) or kind not in _TAKES:
        raise _bad(f"kind is one of {', '.join(_TAKES)}")
    takes = ("kind", "title", "text", *_TAKES[kind])
    for key in body:
        if key == "id" and key not in takes:
            raise _bad(f"a note of kind {kind} takes no id: it is replaced by writing it "
                       "again")
        if key not in takes:
            raise _bad(f"a note of kind {kind} has no key {key}: it takes "
                       f"{', '.join(takes)}")
    note = dict.fromkeys(("meeting", "input", "wording", "day", "id"))
    for key in takes:
        if key not in body:
            if key in _MAY_LACK:
                continue
            raise _bad(f"a note of kind {kind} needs {key}")
        value = body[key]
        if not isinstance(value, str):
            raise _bad(f"{key} has to be text")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            # JSON can spell one half of a surrogate pair, which is no character and which
            # the file cannot hold.
            raise _bad(f"{key} holds half of a surrogate pair, which is no text") from None
        note[key] = value
    title, text = note["title"].strip(), note["text"].rstrip()
    for name, value in (("title", title), ("text", text)):
        if "\0" in value:
            raise _bad(f"the {name} holds a NUL character")
        if not value:
            raise _bad(f"the {name} is empty")
    if len(title.splitlines()) > 1:
        raise _bad("the title is on one line")
    if len(title) > TITLE_LIMIT:
        raise _bad(f"the title has {len(title)} characters and may have {TITLE_LIMIT}")
    if len(text) > TEXT_LIMIT:
        raise _bad(f"the text has {len(text)} characters and may have {TEXT_LIMIT}")
    if kind == "meeting" and not _INPUT.fullmatch(note["input"]):
        raise _bad("input is 64 hexadecimal digits in lower case, as the list of meetings "
                   "gives it for the meeting")
    if kind == "day" and not is_day(note["day"]):
        raise _bad("day is a date that exists, written YYYY-MM-DD")
    return {**note, "title": title, "text": text}


def _given(row: sqlite3.Row, whole: bool = True) -> dict:
    """A note as it is given: whole, or as a list gives it, with an excerpt in place of its
    text. The excerpt is the first `EXCERPT` characters of the text, with every run of white
    space made one space."""
    text = row["text"]
    said = {"text": text} if whole else {"excerpt": _SPACE.sub(" ", text[:EXCERPT])}
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], **said,
            "characters": len(text), "meeting": row["meeting"], "input": row["input"],
            "day": row["day"], "created": row["created"], "changed": row["changed"]}


def compared(text: str) -> str:
    """`text` as the search compares it: without case, and with every accented letter as the
    one character that stands for it, where there is one.

    A keyboard types that character, and the name of a file that a Mac application saved has
    the letter and its accent as two. The case goes first, because for some letters only one
    of the two cases has such a character.
    """
    return unicodedata.normalize("NFC", text.casefold())


class Notes:
    """The notes of one server, asked for one job at a time.

    `connection` is the server's own connection to its SQLite file, and `lock` is the lock
    that guards it. Every change is one transaction that takes the write lock at its start,
    so that what it read still holds when it writes, also against another process.

    `store` is the records of the server, which know the words of its meetings. Notes that
    were given none take no record that names a wording.
    """

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 clock: Callable[[], float] = time.time, store=None):
        self._connection = connection
        self._lock = lock
        self.clock = clock
        self._store = store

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

    def _one(self, query: str, values: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._connection.execute(query, values).fetchone()

    # Writing

    def write(self, job: str, body: Any) -> tuple[dict, bool]:
        """Write the note that `body` describes. Returns the note whole, and whether it
        replaced one that was there.

        `body` holds `kind`, `title` and `text`, and by kind: nothing more for the brief;
        `meeting`, the identifier of a meeting of the job, and `input`, 64 hexadecimal
        digits in lower case, for the note of a meeting, and the `wording` of the words that
        it was written from, where the transcript came with one; `day`, a date `YYYY-MM-DD`
        that exists, for the note of a day; and for a fact or a document, where it is to
        replace one, the `id` of that note. Each value is text. The title is taken without
        the white space around it and the text without the white space at its end.

        Refused with `bad_note` is a body that is none of this, with a sentence that says
        in what: a kind that no request writes, a key that its kind does not take, a key
        that is missing, a value that is not text, a title that is empty, longer than
        `TITLE_LIMIT` characters or not on one line, a text that is empty or longer than
        `TEXT_LIMIT` characters, and a NUL in either. `no_note` refuses an `id` that no note
        of the job has, and `other_kind` one whose note is of another kind than the body says.

        `no_meeting` refuses the note of a meeting that the job does not have. One that names a
        `wording` is refused with `other_words` where the meeting does not begin with those words
        any more (`transcribe.has`). That more was said since is no reason: the note holds nothing
        that is gone, and it is marked as older (`marked`). `stale` refuses one without a wording
        whose meeting may still be going on, or whose `input` is not that of a transcript which is
        ready. All of it is asked in the transaction that writes. A deletion takes the words out in
        the transaction that takes the recordings out, so an agent that has read what was said and
        writes its record of it afterward does not bring that back.
        """
        note = _checked(body)
        kind = note["kind"]
        with self._write() as db:
            if kind == "meeting":
                meeting = db.execute("SELECT * FROM meetings WHERE job = ? AND id = ?",
                                     (job, note["meeting"])).fetchone()
                if meeting is None:
                    raise NotesError("no_meeting", f"the job {job} has no meeting "
                                                   f"{note['meeting']}")
                self._holds(meeting, note)
            held = self._held(db, job, note)
            now = self.clock()
            if held is None:
                identifier = self._free(db, job)
                db.execute(
                    "INSERT INTO notes (job, id, kind, title, text, meeting, input, wording, "
                    "day, created, changed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (job, identifier, kind, note["title"], note["text"], note["meeting"],
                     note["input"], note["wording"], note["day"], now, now))
            else:
                identifier = held["id"]
                db.execute("UPDATE notes SET title = ?, text = ?, input = ?, wording = ?, "
                           "changed = ? WHERE job = ? AND id = ?",
                           (note["title"], note["text"], note["input"], note["wording"], now,
                            job, identifier))
            if kind == "meeting" and self._store is not None:
                self._store.records.written(db, job, dict(meeting), note["wording"])
            row = db.execute(_NOTE, (job, identifier)).fetchone()
        return _given(row), held is not None

    def put(self, db: sqlite3.Connection, job: str, kind: str, title: str, text: str,
            identifier: str | None = None) -> str:
        """Write a note that the server itself makes, in the transaction of the caller: over the one
        with this identifier, or a new one without. Returns the identifier."""
        now = self.clock()
        if identifier is None:
            identifier = self._free(db, job)
            db.execute("INSERT INTO notes (job, id, kind, title, text, created, changed) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (job, identifier, kind, title, text, now, now))
        else:
            db.execute("UPDATE notes SET title = ?, text = ?, changed = ? WHERE job = ? AND id = ?",
                       (title, text, now, job, identifier))
        return identifier

    def _holds(self, meeting: sqlite3.Row, note: dict) -> None:
        """That the words which the note of a meeting was written from are still the meeting's."""
        from jobos.server import transcribe     # which imports the records, and they this module

        if note["wording"] is not None:
            if self._store is None or not transcribe.has(
                    self._store, self._store.path.parent, dict(meeting), note["wording"]):
                raise NotesError(
                    "other_words", f"the meeting {note['meeting']} has other words now than those "
                    "that this record was written from: a recording of it was deleted, replaced or "
                    "heard anew since, or one came late. Nothing was written. Read its transcript "
                    "again from the beginning and write the record from that")
        elif meeting["open"]:
            raise NotesError(
                "stale", f"the meeting {note['meeting']} still goes on, as far as the "
                "server can tell; write its record once it is over")
        elif (meeting["state"], meeting["sound"]) != ("ready", note["input"]):
            raise NotesError(
                "stale", f"the transcript of the meeting {note['meeting']} was made anew "
                "or is being made anew since this record was written from it; read the "
                "transcript again and write the record from that")

    @staticmethod
    def _held(db: sqlite3.Connection, job: str, note: dict) -> sqlite3.Row | None:
        """The note of the job that writing `note` replaces, None where it adds one."""
        kind, identifier = note["kind"], note["id"]
        if identifier is not None:
            row = db.execute(_NOTE, (job, identifier)).fetchone()
            if row is None:
                raise NotesError("no_note", f"the job {job} has no note {identifier}")
            if row["kind"] != kind:
                raise NotesError("other_kind", f"the note {identifier} is of the kind "
                                               f"{row['kind']} and not of the kind {kind}")
            return row
        if kind not in _ONE:
            return None
        condition, keys = _ONE[kind]
        return db.execute(f"SELECT * FROM notes WHERE job = ? AND {condition}",
                          (job, *(note[key] for key in keys))).fetchone()

    @staticmethod
    def _free(db: sqlite3.Connection, job: str) -> str:
        """An identifier that no note of the job has: `n_` and twelve hexadecimal digits."""
        while True:
            identifier = "n_" + secrets.token_hex(6)
            if db.execute(_NOTE, (job, identifier)).fetchone() is None:
                return identifier

    def remove(self, job: str, identifier: str) -> dict:
        """Remove a note of the job. Returns it whole, as it was, with what went because it rests
        on it: the words of replies to colleagues, and what was prepared for a meeting
        (`forgetting.removed`). That of a meeting is kept in mind as removed, so that no agent
        writes it again by itself (`records.Records.removed`)."""
        from jobos.server import forgetting     # which imports this module

        replied = {}
        with self._write() as db:
            row = db.execute(_NOTE, (job, identifier)).fetchone()
            if row is None:
                raise NotesError("no_note", f"the job {job} has no note {identifier}")
            db.execute("DELETE FROM notes WHERE job = ? AND id = ?", (job, identifier))
            if self._store is not None:
                replied = forgetting.removed(self._store, db, job, noted=[identifier])
                self._store.records.removed(db, job, row["meeting"])
        if replied:
            self._store.settle(forgetting.SETTLE_SECONDS)
        return {**_given(row), **replied}

    # Reading

    def note(self, job: str, identifier: str) -> dict:
        """A note of the job, whole."""
        row = self._one(_NOTE, (job, identifier))
        if row is None:
            raise NotesError("no_note", f"the job {job} has no note {identifier}")
        return _given(row)

    def brief(self, job: str) -> dict | None:
        """The job's brief, whole. None for a job without one."""
        row = self._one("SELECT * FROM notes WHERE job = ? AND kind = 'brief'", (job,))
        return _given(row) if row is not None else None

    def record(self, job: str, meeting: str | None = None, day: str | None = None) -> dict | None:
        """The record of one `meeting` or of one `day`, whole, None where there is none. It is asked
        for by one of the two, so no note of another kind is ever given.

        `by` says who wrote it: an `agent`, because no command and no view of the page writes one of
        these. `older` says whether the meeting has other words now than the record was written from
        (`marked`). A day has none, and neither has a meeting that is gone.
        """
        if (meeting is None) == (day is None):
            raise NotesError("bad_query", "a record is asked for by one `meeting` or by one `day`")
        if day is not None and not is_day(day):
            raise NotesError("bad_query", "day is a date that exists, written YYYY-MM-DD")
        which, value = ("day", day) if meeting is None else ("meeting", meeting)
        with self._lock:
            row = self._one(f"SELECT * FROM notes WHERE job = ? AND {which} = ?", (job, value))
            if row is None:
                return None
            met = self._one("SELECT id, sound AS input FROM meetings WHERE job = ? AND id = ?",
                            (job, row["meeting"]))
            older = met is not None and self.marked(job, [dict(met)])[0]["record"] == "older"
        return {**_given(row), "by": "agent", "older": older}

    def last_day(self, job: str) -> dict | None:
        """The record of the last day that has one, whole. None for a job without any."""
        row = self._one("SELECT * FROM notes WHERE job = ? AND day IS NOT NULL "
                        "ORDER BY day DESC LIMIT 1", (job,))
        return _given(row) if row is not None else None

    def listed(self, job: str, words: Iterable[str] = (), kind: str | None = None,
               since: float | None = None, meeting: str | None = None,
               day: str | None = None, limit: int | None = None,
               whole: bool = False) -> tuple[list[dict], bool]:
        """The job's notes, the newest change first, each with an excerpt in place of its
        text or, with `whole`, with its text, and whether more of them matched than are given.

        A note is given if every one of `words` occurs in its title or in its text, without
        regard to case and to how an accented letter is written. `kind`, `meeting` and `day`
        narrow the list to the notes of that kind, of that meeting and of that day, and
        `since` to those changed at that moment or later. `limit` is how many are given at
        most; without one all are.
        """
        query, values = "SELECT * FROM notes WHERE job = ?", [job]
        for condition, value in (("kind = ?", kind), ("changed >= ?", since),
                                 ("meeting = ?", meeting), ("day = ?", day)):
            if value is not None:
                query += f" AND {condition}"
                values.append(value)
        words = [compared(word) for word in words]
        found: list[dict] = []
        more = False
        with self._lock:
            # The rows come in the order of the index `notes_by_job_changed`, or, where
            # one note at most can answer (the brief, the record of one meeting or of one
            # day), through the index that holds the job to one. So the job's notes are
            # never sorted, and each is weighed and dropped before the next is read.
            rows = self._connection.execute(query + " ORDER BY changed DESC, id DESC", values)
            try:
                for row in rows:
                    held = compared(f"{row['title']}\n{row['text']}")
                    if not all(word in held for word in words):
                        continue
                    if limit is not None and len(found) == limit:
                        more = True
                        break
                    found.append(_given(row, whole))
            finally:
                rows.close()
        return found, more

    def asked(self, job: str, query: dict[str, list[str]]) -> dict:
        """What the owner's address answers to a question about the job's notes: `notes`,
        as `listed` gives them, and `more`.

        `query` is the question as `urllib.parse.parse_qs` reads it, every key optional:
        `words`, split at white space; `kind`; `since`, in seconds since 1970; `meeting`;
        `day`; and `limit`, 1 to `MOST`, without which `GIVEN` notes are given. A value
        that its key does not take is refused with `bad_query`.
        """
        def one(key: str) -> str | None:
            return query[key][0] if key in query else None

        kind, day, since, limit = one("kind"), one("day"), None, GIVEN
        if kind is not None and kind not in KINDS:
            raise NotesError("bad_query", f"kind is one of {', '.join(KINDS)}")
        if day is not None and not is_day(day):
            raise NotesError("bad_query", "day is a date that exists, written YYYY-MM-DD")
        if "since" in query:
            try:
                since = float(query["since"][0])
            except ValueError:
                since = math.nan
            if not math.isfinite(since):
                raise NotesError("bad_query", "since is a moment in seconds since 1970")
        if "limit" in query:
            try:
                limit = int(query["limit"][0])
            except ValueError:
                limit = 0
            if not 1 <= limit <= MOST:
                raise NotesError("bad_query", f"limit is a whole number from 1 to {MOST}")
        words = " ".join(query.get("words", ())).split()
        notes, more = self.listed(job, words, kind, since, one("meeting"), day, limit)
        return {"notes": notes, "more": more}

    def marked(self, job: str, meetings: list[dict]) -> list[dict]:
        """The job's `meetings`, as `jobos.server.meetings.shown` gives them, each with what
        the notes say of it in two more keys, and in a third where the job has a note of it.

        `record` is `none` where the job has no note of the meeting, `removed` where the person
        took that one out and it is to stay out (`records.Records.stay_out`), `current` where its
        note names the `wording` of the words that the meeting has now, and `older` where
        it names another: more was said since, or a stretch without words has some by now.
        A note without a wording is held against the `input` of the meeting in the same
        way: it is older once the meeting is made of other sound. `note` is the identifier
        of that note, or None. `title` is the title of the note, unless the meeting comes with
        one already. The notes are asked once, however many meetings there are.
        """
        with self._lock:
            rows = self._connection.execute(
                "SELECT meeting, id, title, input, wording FROM notes "
                "WHERE job = ? AND meeting IS NOT NULL", (job,)).fetchall()
        held = {row["meeting"]: row for row in rows}
        out = self._store.records.stay_out(job, [
            meeting for meeting in meetings if meeting["id"] not in held]
        ) if self._store is not None else ()
        marked = []
        for meeting in meetings:
            row = held.get(meeting["id"])
            if row is None:
                record, note = "removed" if meeting["id"] in out else "none", None
            else:
                same = (row["input"] == meeting["input"] if row["wording"] is None
                        else row["wording"] == self._words_of(job, meeting))
                record, note = "current" if same else "older", row["id"]
                meeting = {**meeting, "title": meeting.get("title") or row["title"]}
            marked.append({**meeting, "record": record, "note": note})
        return marked

    def _words_of(self, job: str, meeting: dict) -> str | None:
        """The wording of the words that a meeting of a list has now. An asker who does not know
        of meetings that may still be going on is told of none for as long as a file of the
        meeting waits to be heard."""
        from jobos.server import transcribe

        if meeting.get("wording") is not None or self._store is None:
            return meeting.get("wording")
        row = self._store._one("SELECT * FROM meetings WHERE job = ? AND id = ?",
                               (job, meeting["id"]))
        return row and transcribe.wording(self._store, self._store.path.parent, dict(row), True)
