"""The server's records: jobs, clients, pairing codes and the index of received segments.

One SQLite file. Recordings themselves are files in the archive; this is the index that says
which exist, and the only place where credentials are checked. Credentials are stored as SHA-256
digests, so the file does not give anyone a token or a code.
"""

from __future__ import annotations

import calendar
import contextlib
import hashlib
import json
import math
import re
import secrets
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Collection

from jobos import ring
from jobos.server import changes, hearing, matching, notes, screen_text, tasks
from jobos.server import job_settings
from jobos.server import variables
from jobos.server import usage
from jobos.server import statements
from jobos.server import records
from jobos.server import reads
from jobos.server import forgetting
from jobos.server import looks
from jobos.server import front
from jobos.server import calls
from jobos.server import calendar_weeks
from jobos.server import preparations
from jobos.server import autopilot
from jobos.server import workstreams
from jobos.server import later
from jobos.server import series
from jobos.server import left_over
from jobos.server import additions
from jobos.server import once_more
from jobos.server import taking
from jobos.server.bot import desk, people

PAIRING_SECONDS = 15 * 60
"""How long a pairing code can be used."""

# Letters and digits that are not mistaken for each other when read aloud or typed from a screen.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_GROUPS, _CODE_GROUP_LENGTH = 3, 4

_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_DEVICES = frozenset(["con", "prn", "aux", "nul",
                      *(f"{port}{number}" for port in ("com", "lpt") for number in range(1, 10))])
"""The names that Windows keeps for its devices, as a job's short name would spell them.
Windows makes no directory of such a name, and a job's recordings are kept in a directory
of the job's short name."""
SYSTEMS = ("linux", "macos", "windows")

_TABLES = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    slug       TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    system     TEXT NOT NULL,
    job        TEXT NOT NULL REFERENCES jobs(slug),
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    seen_at    REAL,
    status     TEXT,
    revoked_at REAL,
    left_at    REAL
);
CREATE TABLE IF NOT EXISTS pairings (
    code_hash  TEXT PRIMARY KEY,
    job        TEXT NOT NULL REFERENCES jobs(slug),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at    REAL
);
CREATE TABLE IF NOT EXISTS segments (
    client      TEXT NOT NULL REFERENCES clients(id),
    name        TEXT NOT NULL,
    job         TEXT NOT NULL REFERENCES jobs(slug),
    track       TEXT NOT NULL,
    start       INTEGER NOT NULL,
    bytes       INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    received_at REAL NOT NULL,
    ended       INTEGER,
    pruned_at   REAL,
    arrival     INTEGER,
    PRIMARY KEY (client, name)
);
CREATE INDEX IF NOT EXISTS segments_by_job_start ON segments (job, start);
CREATE INDEX IF NOT EXISTS segments_by_arrival ON segments (arrival);
CREATE INDEX IF NOT EXISTS segments_by_job_arrival ON segments (job, arrival);
CREATE TABLE IF NOT EXISTS sound (
    client      TEXT NOT NULL REFERENCES clients(id),
    name        TEXT NOT NULL,
    job         TEXT NOT NULL REFERENCES jobs(slug),
    start       INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    far         INTEGER,
    near        INTEGER,
    seconds     REAL,
    taken       INTEGER NOT NULL DEFAULT 0,
    measured_at REAL NOT NULL,
    loud        INTEGER,
    PRIMARY KEY (client, name)
);
CREATE INDEX IF NOT EXISTS sound_by_client_start ON sound (client, start);
CREATE TABLE IF NOT EXISTS meetings (
    job        TEXT NOT NULL REFERENCES jobs(slug),
    id         TEXT NOT NULL,
    client     TEXT NOT NULL REFERENCES clients(id),
    start      INTEGER NOT NULL,
    "end"      INTEGER NOT NULL,
    sound      TEXT NOT NULL,
    state      TEXT NOT NULL,
    reason     TEXT,
    changed_at REAL NOT NULL,
    open       INTEGER NOT NULL DEFAULT 0,
    over_at    REAL,
    anew_at    REAL,
    PRIMARY KEY (job, id)
);
CREATE INDEX IF NOT EXISTS meetings_by_client_start ON meetings (client, start);
CREATE TABLE IF NOT EXISTS deletions (
    number     INTEGER PRIMARY KEY,
    job        TEXT NOT NULL REFERENCES jobs(slug),
    clients    TEXT,
    first      INTEGER NOT NULL,
    last       INTEGER NOT NULL,
    keep_notes INTEGER NOT NULL,
    day_notes  TEXT NOT NULL,
    asked_by   TEXT REFERENCES clients(id),
    request    TEXT,
    asked_at   REAL NOT NULL,
    state      TEXT NOT NULL,
    removed    TEXT NOT NULL,
    recordings INTEGER NOT NULL,
    bytes      INTEGER NOT NULL,
    meetings   INTEGER NOT NULL,
    notes      INTEGER NOT NULL,
    done_at    REAL,
    statements INTEGER,
    downloads  INTEGER NOT NULL DEFAULT 0,
    work       INTEGER,
    replies    INTEGER
);
CREATE INDEX IF NOT EXISTS deletions_by_job ON deletions (job, number);
CREATE UNIQUE INDEX IF NOT EXISTS deletions_by_request ON deletions (asked_by, request);
CREATE TABLE IF NOT EXISTS deletion_work (
    id       INTEGER PRIMARY KEY,
    deletion INTEGER NOT NULL REFERENCES deletions(number),
    kind     TEXT NOT NULL,
    client   TEXT,
    what     TEXT
);
CREATE INDEX IF NOT EXISTS deletion_work_by_deletion ON deletion_work (deletion, id);
CREATE TABLE IF NOT EXISTS deleted (
    client   TEXT NOT NULL REFERENCES clients(id),
    name     TEXT NOT NULL,
    deletion INTEGER NOT NULL REFERENCES deletions(number),
    PRIMARY KEY (client, name)
);
CREATE TABLE IF NOT EXISTS downloads (
    number   INTEGER PRIMARY KEY AUTOINCREMENT,
    job      TEXT NOT NULL REFERENCES jobs(slug),
    request  TEXT,
    clients  TEXT NOT NULL,
    first    INTEGER NOT NULL,
    last     INTEGER NOT NULL,
    state    TEXT NOT NULL,
    mark     TEXT,
    bytes    INTEGER NOT NULL,
    count    INTEGER NOT NULL,
    done     INTEGER NOT NULL,
    files    TEXT,
    pieces   TEXT,
    asked_at REAL NOT NULL,
    ended_at REAL,
    reason   TEXT,
    UNIQUE (job, request)
);
CREATE TABLE IF NOT EXISTS download_recordings (
    download INTEGER NOT NULL REFERENCES downloads(number),
    client   TEXT NOT NULL,
    name     TEXT NOT NULL,
    PRIMARY KEY (download, client, name)
);
CREATE INDEX IF NOT EXISTS downloads_by_recording ON download_recordings (client, name);
"""

_STEPS = {
    2: [
        # When the client last wrote the segment's file, which is where its recording ends.
        "ALTER TABLE segments ADD COLUMN ended INTEGER",
        # When the client ended its pairing from its own side.
        "ALTER TABLE clients ADD COLUMN left_at REAL",
        # When the server deleted the segment's file, because video is kept for a limited time.
        "ALTER TABLE segments ADD COLUMN pruned_at REAL",
    ],
    3: [
        # The number that the server gave the delivery which the row describes. The rows that
        # are there get theirs from `Store._number`.
        "ALTER TABLE segments ADD COLUMN arrival INTEGER",
    ],
    # The tables of the deletions, which are new and need no statement. A JobOS that does not
    # know them would take recordings into a stretch that was deleted, so it is to refuse the
    # file, as it does one of any newer schema.
    4: [],
    # The words that were read from the screens, whose table is new as well. A JobOS that does
    # not know them would keep them past the days for which they are kept, and would leave the
    # pictures in the working directory of a reading that was cut off.
    5: [],
    6: [
        # The table as it was before this step, for a file from before there were meetings.
        """CREATE TABLE IF NOT EXISTS meetings (
            job        TEXT NOT NULL REFERENCES jobs(slug),
            id         TEXT NOT NULL,
            client     TEXT NOT NULL REFERENCES clients(id),
            start      INTEGER NOT NULL,
            "end"      INTEGER NOT NULL,
            sound      TEXT NOT NULL,
            state      TEXT NOT NULL,
            reason     TEXT,
            changed_at REAL NOT NULL,
            PRIMARY KEY (job, id)
        )""",
        # Whether the meeting may still be going on. One that was found before is over.
        "ALTER TABLE meetings ADD COLUMN open INTEGER NOT NULL DEFAULT 0",
        # When the server found that it no longer does.
        "ALTER TABLE meetings ADD COLUMN over_at REAL",
    ],
    # The words of the sound files, whose table is new. A JobOS that does not know them would
    # keep those of a delivery that another one has replaced.
    7: [
        # When somebody last asked for the transcript to be made anew.
        "ALTER TABLE meetings ADD COLUMN anew_at REAL",
    ],
    # The tables of the statements are new. A JobOS that does not know them would leave the words
    # of a recording in them that it deletes.
    8: [
        # The table as it was before this step, for a file from before there were deletions.
        """CREATE TABLE IF NOT EXISTS deletions (
            number     INTEGER PRIMARY KEY,
            job        TEXT NOT NULL REFERENCES jobs(slug),
            clients    TEXT,
            first      INTEGER NOT NULL,
            last       INTEGER NOT NULL,
            keep_notes INTEGER NOT NULL,
            day_notes  TEXT NOT NULL,
            asked_by   TEXT REFERENCES clients(id),
            request    TEXT,
            asked_at   REAL NOT NULL,
            state      TEXT NOT NULL,
            removed    TEXT NOT NULL,
            recordings INTEGER NOT NULL,
            bytes      INTEGER NOT NULL,
            meetings   INTEGER NOT NULL,
            notes      INTEGER NOT NULL,
            done_at    REAL
        )""",
        # How many statements a deletion took. NULL for one from before there were any.
        "ALTER TABLE deletions ADD COLUMN statements INTEGER",
    ],
    # The table of the handouts is new as well. A JobOS that does not know it would leave a meeting
    # handed out that it takes out.
    9: [
        # The table as it was before this step, for a file from before there were notes.
        """CREATE TABLE IF NOT EXISTS notes (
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
            PRIMARY KEY (job, id)
        )""",
        # Which words the record of a meeting was written from. NULL where it says nothing of them.
        "ALTER TABLE notes ADD COLUMN wording TEXT",
    ],
    # The downloads, whose two tables are new. A JobOS that does not know them would delete a
    # stretch and leave the files that were made of it.
    10: [
        # How many downloads went with the deletion.
        "ALTER TABLE deletions ADD COLUMN downloads INTEGER NOT NULL DEFAULT 0",
    ],
    # The names of the work, whose tables are new. A JobOS that does not know them would leave
    # those of a time that it deletes.
    11: [
        # How many pieces of work lost time to a deletion. NULL for one from before there were any.
        "ALTER TABLE deletions ADD COLUMN work INTEGER",
    ],
    # A JobOS that does not know the switch `agent_pictures` would give agents the pictures that the
    # person keeps from them. And one that does not know the table of what agents have read would
    # keep its lines for longer than the person is told.
    12: [],
    # Who has a task, and why one was set aside. A JobOS that does not know these states would
    # list what was set aside among the tasks that wait.
    13: [
        # The tables as they were before this step, for a file from before there were tasks.
        *filter(None, map(str.strip, tasks.BEFORE.split(";"))),
        # What the reader says of a conversation, and the person's own word on it.
        "ALTER TABLE conversations ADD COLUMN kind TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE conversations ADD COLUMN link TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE conversations ADD COLUMN follow TEXT",
        # Whether a message mentions the person, and when it was found deleted by its author.
        "ALTER TABLE messages ADD COLUMN named INTEGER",
        "ALTER TABLE messages ADD COLUMN gone_at REAL",
        # What is asked in a task, what is missing or to be done, by when, and by whom.
        "ALTER TABLE tasks ADD COLUMN what TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tasks ADD COLUMN missing TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tasks ADD COLUMN to_do TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tasks ADD COLUMN deadline TEXT",
        "ALTER TABLE tasks ADD COLUMN whom TEXT NOT NULL DEFAULT ''",
        # The task that it is part of.
        "ALTER TABLE tasks ADD COLUMN part_of INTEGER REFERENCES tasks(id)",
        # The person's message that set it aside, and whether the person brought it back.
        "ALTER TABLE tasks ADD COLUMN own_message TEXT",
        "ALTER TABLE tasks ADD COLUMN kept INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE tasks ADD COLUMN aside_at REAL",
        # When a deletion took the reply to it.
        "ALTER TABLE tasks ADD COLUMN lost_at REAL",
        # Where it stood before something that was read took it off the list.
        "ALTER TABLE tasks ADD COLUMN was TEXT",
        # Drafts that one call wrote are one round, and the person sends one of them. Each draft
        # that is there was written by a call of its own.
        "ALTER TABLE drafts ADD COLUMN round INTEGER NOT NULL DEFAULT 1",
        "UPDATE drafts SET round = (SELECT COUNT(*) FROM drafts earlier "
        "WHERE earlier.task = drafts.task AND earlier.id <= drafts.id)",
        # What the draft is called among those of its round, and who wrote it.
        "ALTER TABLE drafts ADD COLUMN label TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE drafts ADD COLUMN writer TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE drafts ADD COLUMN look INTEGER",
        # The words in it that nothing it rests on has, as a JSON list.
        "ALTER TABLE drafts ADD COLUMN loose TEXT NOT NULL DEFAULT '[]'",
        # What the person said when they sent it back, and that they called it wrong.
        "ALTER TABLE drafts ADD COLUMN back TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE drafts ADD COLUMN back_at REAL",
        "ALTER TABLE drafts ADD COLUMN wrong_at REAL",
        # When its words were taken out.
        "ALTER TABLE drafts ADD COLUMN gone_at REAL",
        # How many replies lost their words with a deletion. NULL for one from before.
        "ALTER TABLE deletions ADD COLUMN replies INTEGER",
    ],
    # What the replies rest on, whose table is new. A JobOS that does not know it would delete a
    # stretch and leave the replies that repeat its words.
    14: [
        # Since when an agent has a task. One that has it already is not known to have forgotten it.
        "ALTER TABLE tasks ADD COLUMN working_at REAL",
        # The newest message that the writer of a draft was given. Of the earlier ones nobody knows.
        "ALTER TABLE drafts ADD COLUMN read TEXT NOT NULL DEFAULT ''",
    ],
    # The looks of an agent, whose table is new. A JobOS that does not know them would take back no
    # look that is over, and its tasks would stay with an agent for good.
    15: [],
    # The log of the windows, whose table is new. A JobOS that does not know it would leave the
    # titles in it of a stretch that it deletes.
    16: [],
    # From when on a promise has a line among the tasks (`jobos.server.promises`). One from before
    # has none, and a file that is made anew holds none from before. A JobOS that does not know such
    # a line takes the identifier of its statement for the time of a message.
    17: [
        "INSERT OR IGNORE INTO meta (key, value) "
        "VALUES ('promises_since', (julianday('now') - 2440587.5) * 86400.0)",
    ],
    # When somebody touched a computer and when nobody did, whose table is new. A JobOS that does
    # not know it would leave the times of a stretch that it deletes.
    18: [],
    # The bots in Telegram, whose tables are new. A JobOS that does not know them would leave the
    # words of the messages that wait there, which can be those of a stretch that it deletes.
    19: [],
    # The tasks that an agent works, whose tables are new. A JobOS that does not know them would
    # leave the words of an agent there that a deletion takes from its task.
    20: [],
    # The workstreams, which task is in which, at which later time one is worked, what repeats and
    # what was left over, whose tables are new. A JobOS that does not know them would leave words
    # there that a deletion takes from the tasks, and would give out at once what is to wait.
    21: [],
    # What a look said of a task for the autopilot, whose table is new. A JobOS that does not know
    # it would leave the reason there, in the words of the look, that a deletion takes from its
    # task.
    22: [],
    # When there was a call at a computer, whose table is new. A JobOS that does not know it would
    # leave the times there of a stretch that it deletes.
    23: [
        # The table as it was before this step, for a file from before there were meetings.
        """CREATE TABLE IF NOT EXISTS sound (
            client      TEXT NOT NULL REFERENCES clients(id),
            name        TEXT NOT NULL,
            job         TEXT NOT NULL REFERENCES jobs(slug),
            start       INTEGER NOT NULL,
            sha256      TEXT NOT NULL,
            far         INTEGER,
            near        INTEGER,
            seconds     REAL,
            taken       INTEGER NOT NULL DEFAULT 0,
            measured_at REAL NOT NULL,
            PRIMARY KEY (client, name)
        )""",
        # In how many seconds the others were heard. NULL for what was measured before.
        "ALTER TABLE sound ADD COLUMN loud INTEGER",
    ],
}
"""What brings a file from the schema before to each later one, in the order it is applied.

`_TABLES` describes the newest schema, which a new file gets at once. A column that is added
there needs its statement here too, at the end of its table as `ALTER TABLE` puts it, so that
an upgraded file and a new one are alike. A new table needs no step: opening a file creates
the tables it lacks, and the indexes. That comes after the steps, so that an index of
`_TABLES` can be of a column that a step adds.

So a step that adds a column to a table which came without a step first makes that table, as it
was before the column: a file from before the table does not have it when the step runs. The
table is written out in the step, because the one in `_TABLES` has the column already.
"""

SCHEMA = max(_STEPS)
"""The newest schema, which is the one that the last step leads to."""


def _moved(known: dict[int, sqlite3.Row], found: list[dict]) -> dict[int, int]:
    """Which meetings only begin at another time now, as when a recording came late or silence is
    judged in another way: where each begins, and where it began before. `known` are those of the
    records by their beginning. One is the same where it is found no longer, another one was not
    there before, their times overlap, and neither overlaps a second such meeting."""
    begins = {meeting["start"] for meeting in found}
    pairs = [(was, meeting["start"]) for was, row in known.items() if was not in begins
             for meeting in found if meeting["start"] not in known
             and was < meeting["end"] and meeting["start"] < row["end"]]
    old, new = (Counter(starts) for starts in zip(*pairs)) if pairs else ({}, {})
    return {start: was for was, start in pairs if old[was] == new[start] == 1}


class StoreError(Exception):
    """A request the records do not allow. `code` is a stable word for the caller."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Client:
    id: str
    name: str
    system: str
    job: str
    created_at: float
    seen_at: float | None
    status: dict | None
    revoked_at: float | None
    left_at: float | None = None

    @property
    def ended_at(self) -> float | None:
        """When the pairing ended: the client left or the owner revoked it, whichever came
        first. None while the pairing is in force."""
        ends = [at for at in (self.left_at, self.revoked_at) if at is not None]
        return min(ends) if ends else None


def _work():
    """The module of the names of the work. It is not imported above: its answers are made of what
    other modules say of the recordings, and these import this one."""
    from jobos.server import work

    return work


def unusable(path: Path | str, error: sqlite3.Error) -> StoreError:
    """The refusal for records that SQLite fails on: the code `records`, and a sentence
    with the file at `path` and SQLite's own words."""
    return StoreError("records", f"the server's records in {path} cannot be used: {error}")


_OUT_OF_REACH = frozenset((
    sqlite3.SQLITE_FULL,        # the disk is full
    sqlite3.SQLITE_IOERR,       # the disk failed
    sqlite3.SQLITE_READONLY,    # the account or the volume does not let the file be written
    sqlite3.SQLITE_CANTOPEN,    # the file, or one that SQLite keeps beside it, does not open
    sqlite3.SQLITE_BUSY,        # another program holds the records
    sqlite3.SQLITE_LOCKED,      # another statement of this one does
))


def out_of_reach(error: BaseException) -> bool:
    """Whether `error` says that the records cannot be written, or cannot be reached, now.

    That is no fault of JobOS, and SQLite's words say all there is to say of it. SQLite
    raises an error of the same class for a statement that names a table or a column which
    is not there, and only the traceback says where such a fault is. The two are told apart
    by the code that SQLite gives with an error. Damaged records do not count either, nor
    does an error that is not SQLite's.
    """
    code = getattr(error, "sqlite_errorcode", None)
    # An extended code, as that of a write that the disk failed, has its primary one in its
    # lowest eight bits.
    return code is not None and (code & 0xFF) in _OUT_OF_REACH


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


NESTED_MOST = 20
"""How deep lists and objects can be nested in what a request brings. JobOS's own have fewer than
ten levels. How deep Python reads and writes them differs by its version, and one that is read can
be too deep to be written."""

UNREADABLE = "unreadable"
"""Stands in the place of the last report of a computer that cannot be read (`Client.status`), and
is the word for what such a computer does (`timeline.state`)."""


def strict_json(text: str | bytes) -> Any:
    """What this JSON says. Raises `ValueError` for text that is no JSON, and for JSON of which
    others could not read what Python writes: the numbers `NaN` and `Infinity`, which are none, one
    that is too large for a number of a computer, which would become `Infinity`, and what is nested
    in more than `NESTED_MOST` levels."""
    def none(name: str) -> None:
        raise ValueError(f"{name} is no number of JSON")

    def finite(digits: str) -> float:
        number = float(digits)
        if not math.isfinite(number):
            raise ValueError("it has a number that is too large")
        return number

    try:
        found = json.loads(text, parse_constant=none, parse_float=finite)
    except RecursionError:
        raise ValueError("it is nested too deep") from None
    level = [found]
    for _ in range(NESTED_MOST + 1):
        level = [one for one in level if isinstance(one, dict | list)]
        if not level:
            return found
        level = [inner for one in level
                 for inner in (one.values() if isinstance(one, dict) else one)]
    raise ValueError("it is nested too deep")


def normal_code(code: str) -> str:
    """A pairing code as it is compared: upper case, without the hyphens and spaces of display."""
    return re.sub(r"[\s-]", "", code).upper()


def bad_slug(slug: str) -> str | None:
    """Why no job can be given the short name `slug`, in a sentence without its capital and
    its period; None for a short name that a job can have.

    `Store.add_job` refuses with this sentence. The rule stands outside the records so that
    it can be asked where a person names a job, before there is a server to refuse it.
    """
    if not _SLUG.fullmatch(slug):
        return ("a job's short name is lower-case letters, digits and hyphens, at most 63, "
                "and does not start with a hyphen")
    if slug in _DEVICES:
        # On every system, so that a server's data can be moved from one to another.
        return (f"a job cannot have the short name {slug}: Windows keeps that name for a "
                "device, and a job's recordings are kept in a directory of that name")
    return None


class Store:
    """All access goes through one connection behind a lock.

    The listener serves each request on a thread of its own, and nothing here is busy enough for
    one connection to be a limit. Another process, such as the command line while the server
    runs, opens the same file with a `Store` of its own; SQLite's write-ahead log lets the two
    work side by side.
    """

    def __init__(self, path: Path | str, clock: Callable[[], float] = time.time):
        """Open the records at `path`, a new file or one that a JobOS wrote.

        Raises `StoreError`: `schema` for a file whose schema this JobOS cannot read, and
        `records`, with SQLite's own words, for a file that SQLite cannot open, read or
        bring up to date. No connection stays open behind either.
        """
        self.path = Path(path)
        self.clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        try:
            self._connection = sqlite3.connect(self.path, timeout=30, check_same_thread=False,
                                               isolation_level=None)
        except sqlite3.Error as error:
            raise unusable(self.path, error) from error
        self._connection.row_factory = sqlite3.Row
        try:
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA foreign_keys = ON")
            # What is deleted from the records is overwritten in their file. SQLite otherwise
            # leaves it to be read there until something else is written in its place, unless
            # it was built to do this by itself.
            self._connection.execute("PRAGMA secure_delete = ON")
            self._prepare()
        except BaseException as error:
            self.close()
            if isinstance(error, sqlite3.Error):
                raise unusable(self.path, error) from error
            raise
        self.notes = notes.Notes(self._connection, self._lock, clock, self)
        self.tasks = tasks.Tasks(self._connection, self._lock, clock, matching.answered,
                                 self._person, self._moved, self._began, self._filed,
                                 self._worked)
        self.variables = variables.Variables(self)
        self.screen_text = screen_text.Texts(self._connection, self._lock, clock, self.variables)
        self.heard = hearing.Heard(self)
        self.changes = changes.Changes(self._connection, self._lock)
        self.job_settings = job_settings.JobSettings(self._connection, self._lock,
                                                     self.transaction, clock)
        self.usage = usage.Usage(self._connection, self._lock, clock)
        self.statements = statements.Statements(self)
        self.records = records.Records(self)
        self.work = _work().Work(self)
        self.reads = reads.Reads(self)
        self.looks = looks.Looks(self)
        self.autopilot = autopilot.Autopilot(self, ready=taking.ready)
        self.workstreams = workstreams.Workstreams(self)
        self.later = later.Later(self)
        self.series = series.Series(self)
        self.left_over = left_over.LeftOver(self)
        self.additions = additions.Additions(self)
        self.taking = taking.Taking(self)
        self.front = front.Front(self)
        self.calls = calls.Calls(self)
        self.calendar = calendar_weeks.Weeks(self)
        self.preparations = preparations.Preparations(self)
        self.people = people.People(self)
        self.outbox = desk.Outbox(self)
        self.screen_text.kept["front"] = screen_text.Kept(front.TITLES, [math.inf, ""], 1000,
                                                          self.front.renewed)

    def _person(self, job: str) -> list[str]:
        """The names by which the settings of a job know the person."""
        kept = self.job_settings.all(job)
        return [kept["person"], *kept["others"]]

    def _moved(self, db, task: int, at: float, state: str | None = None) -> bool:
        """Take a task that is brought somewhere from the look that has it, stop the turn that works
        it, and leave it to the person where they brought it there. -> whether an agent was at it,
        or could have been given it."""
        return any([self.looks.moved(db, task, at), self.autopilot.moved(db, task, at, state),
                    self.taking.moved(db, task, at, state)])

    def _filed(self, db, job: str, task: int, certain: Callable[[], bool]) -> None:
        self.taking.filed(db, job, task, certain)

    def _worked(self, task: int) -> bool:
        return self.autopilot.has(task)

    def _began(self, client: str, start: int) -> int:
        """When the meeting began, as it is told, that this pairing has from `start` on."""
        from jobos.server import meetings     # which imports this module

        return meetings.began(self, client, start)

    def _prepare(self) -> None:
        """Create what a new file lacks and bring an older file up to date.

        All of it is one transaction, which begins by reading the file's schema number. A
        file of a newer schema is refused before anything is created or altered in it: a
        later JobOS may have laid its tables out so that the statements of this one cannot
        run against them. So is a file whose `meta` table holds no schema number, or one
        that is no whole number from 1 on: nothing says how its tables are laid out. A file
        without that table is a new one. A file whose upgrade fails is left as it was, and
        of two programs that open an older file at once the second finds it upgraded.
        """
        with self._write() as db:
            found = SCHEMA      # a new file is made at the newest schema and needs no step
            if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                          "AND name = 'meta'").fetchone():
                row = db.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
                try:
                    found = int(row[0]) if row else 0
                except (TypeError, ValueError):
                    found = 0
                if found < 1:
                    has = ("a schema number that is no whole number from 1 on" if row
                           else "no schema number")
                    raise StoreError("schema", f"{self.path} has {has}, and this JobOS "
                                               "cannot read it: the file is damaged, or "
                                               "JobOS did not write it")
            if found > SCHEMA:
                raise StoreError("schema", f"{self.path} has schema {found}, and this JobOS "
                                           f"reads up to {SCHEMA}: a newer JobOS wrote it, "
                                           "and that is the one to run")
            for step in range(found + 1, SCHEMA + 1):
                for statement in _STEPS[step]:
                    db.execute(statement)
            for statement in filter(None, map(str.strip, _TABLES.split(";"))):
                db.execute(statement)
            notes.install(db)
            tasks.install(db)
            screen_text.install(db)
            hearing.install(db)
            changes.install(db)
            job_settings.install(db)
            variables.install(db)
            usage.install(db)
            statements.install(db)
            records.install(db)
            _work().install(db)
            reads.install(db)
            forgetting.install(db)
            looks.install(db)
            front.install(db)
            calls.install(db)
            calendar_weeks.install(db)
            preparations.install(db)
            people.install(db)
            desk.install(db)
            autopilot.install(db)
            workstreams.install(db)
            later.install(db)
            series.install(db)
            left_over.install(db)
            additions.install(db)
            once_more.install(db)
            taking.install(db)
            db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema', ?)",
                       (str(SCHEMA),))
            db.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(SCHEMA),))
            self._number(db)

    def _number(self, db: sqlite3.Connection) -> None:
        """Give an arrival to every segment that has none, in the order in which the server
        took them.

        These are the rows of a file that an older JobOS made. They are also what a server
        of an older JobOS has recorded since: it goes on with the code it loaded when a
        newer one is installed, also once a command of the newer one has brought this file
        up to date. So they are looked for at every open and not in the step alone.
        """
        db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('arrival', '0')")
        rows = db.execute("SELECT rowid FROM segments WHERE arrival IS NULL "
                          "ORDER BY received_at, client, name").fetchall()
        first = self._arrivals(db, len(rows))
        db.executemany("UPDATE segments SET arrival = ? WHERE rowid = ?",
                       [(arrival, row["rowid"]) for arrival, row in enumerate(rows, first)])

    @staticmethod
    def _arrivals(db: sqlite3.Connection, count: int) -> int:
        """Give out the next `count` arrivals of this file. Returns the first of them.

        The last one that was given out is kept in `meta`. The largest one among the
        segments would not do in its place: where the newest of them were removed, it would
        have numbers given out again that a program has worked through already.
        """
        [last] = db.execute("SELECT value FROM meta WHERE key = 'arrival'").fetchone()
        db.execute("UPDATE meta SET value = ? WHERE key = 'arrival'", (str(int(last) + count),))
        return int(last) + 1

    @contextlib.contextmanager
    def _write(self):
        """One transaction that takes the write lock at its start, so that what it read still
        holds when it writes, also against another process.

        A statement or a commit that fails is followed by a rollback, because every later
        call uses this one connection and could not begin a transaction inside one that was
        left open. What failed is raised, whatever becomes of the rollback.
        """
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except BaseException:
                # As after a commit that fails, below: a rollback that SQLite refuses must
                # not take the place of the error that the statement raised.
                with contextlib.suppress(sqlite3.Error):
                    self._connection.execute("ROLLBACK")
                raise
            try:
                self._connection.execute("COMMIT")
            except BaseException:
                # SQLite may have ended the transaction itself, as it can on a full disk, and
                # then refuses the rollback. That says nothing of why the commit failed.
                with contextlib.suppress(sqlite3.Error):
                    self._connection.execute("ROLLBACK")
                raise

    def _all(self, query: str, values: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(query, values).fetchall()

    def _one(self, query: str, values: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._connection.execute(query, values).fetchone()

    def settle(self, seconds: float | None = None) -> bool:
        """Have everything that was written reach the records' own file, and empty the log that
        SQLite writes beside it first, in which what was replaced or deleted since can still be
        read. Returns whether the log was emptied.

        It is not where the disk has no room, or where another program goes on reading the
        records for longer than this waits for it: `seconds`, or as long as every statement
        waits. Nobody else is answered meanwhile. That is noted (`unsettled`). The next call of
        this tries again, and so does the server when it starts, and takes the note away.
        """
        with self._lock:
            noted, emptied = None, False
            with contextlib.suppress(sqlite3.Error):
                noted = self._one("SELECT value FROM meta WHERE key = 'unsettled'")
                [usual] = self._connection.execute("PRAGMA busy_timeout").fetchone()
                if seconds is not None:
                    self._connection.execute(f"PRAGMA busy_timeout = {round(seconds * 1000)}")
                try:
                    # The first of three numbers is 1 where a reader kept the log as it is.
                    [kept, *_] = self._connection.execute(
                        "PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    emptied = not kept
                finally:
                    self._connection.execute(f"PRAGMA busy_timeout = {usual}")
            with contextlib.suppress(sqlite3.Error):
                if not emptied:
                    with self._write() as db:
                        db.execute("INSERT OR REPLACE INTO meta (key, value) "
                                   "VALUES ('unsettled', ?)", (secrets.token_hex(8),))
                elif noted:
                    # This one note alone: another process can have written one since, of what it
                    # put into the log after it was emptied here.
                    with self._write() as db:
                        db.execute("DELETE FROM meta WHERE key = 'unsettled' AND value = ?",
                                   tuple(noted))
            return emptied

    def unsettled(self) -> bool:
        """Whether something that was replaced or deleted can still be read beside the records,
        because their log could not be emptied since (`settle`)."""
        return self._one("SELECT 1 FROM meta WHERE key = 'unsettled'") is not None

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    # Jobs

    def add_job(self, slug: str, name: str | None = None) -> dict:
        refused = bad_slug(slug)
        if refused:
            raise StoreError("bad_slug", refused)
        try:
            with self._write() as db:
                db.execute("INSERT INTO jobs (slug, name, created_at) VALUES (?, ?, ?)",
                           (slug, name or slug, self.clock()))
        except sqlite3.IntegrityError:
            raise StoreError("job_exists", f"a job called {slug} exists already") from None
        return self.job(slug)

    def job(self, slug: str) -> dict:
        row = self._one("SELECT slug, name, created_at FROM jobs WHERE slug = ?", (slug,))
        if row is None:
            raise StoreError("no_job", f"there is no job called {slug}")
        return dict(row)

    def jobs(self) -> list[dict]:
        rows = self._all("SELECT slug, name, created_at FROM jobs ORDER BY slug")
        return [dict(row) for row in rows]

    # Pairing

    def invite(self, job: str, seconds: float = PAIRING_SECONDS) -> str:
        """A new pairing code for `job`, usable once within `seconds`."""
        self.job(job)
        groups = ["".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_GROUP_LENGTH))
                  for _ in range(_CODE_GROUPS)]
        code = "-".join(groups)
        now = self.clock()
        with self._write() as db:
            db.execute("DELETE FROM pairings WHERE expires_at < ? OR used_at IS NOT NULL", (now,))
            db.execute("INSERT INTO pairings (code_hash, job, created_at, expires_at) "
                       "VALUES (?, ?, ?, ?)", (digest(normal_code(code)), job, now, now + seconds))
        return code

    def pair(self, code: str, name: str, system: str) -> tuple[Client, str]:
        """Use a pairing code. Returns the new client and its token, which is not stored."""
        if system not in SYSTEMS:
            raise StoreError("bad_system", f"system is one of {', '.join(SYSTEMS)}")
        name = _name(str(name))
        token = secrets.token_urlsafe(32)
        identifier = "c_" + secrets.token_hex(6)
        now = self.clock()
        # One transaction, so that two computers cannot both use a code.
        with self._write() as db:
            row = db.execute("SELECT job FROM pairings WHERE code_hash = ? AND used_at IS NULL "
                             "AND expires_at >= ?", (digest(normal_code(code)), now)).fetchone()
            if row is None:
                raise StoreError("bad_code", "this pairing code is unknown, used or expired")
            db.execute("UPDATE pairings SET used_at = ? WHERE code_hash = ?",
                       (now, digest(normal_code(code))))
            db.execute("INSERT INTO clients (id, name, system, job, token_hash, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (identifier, name, system, row["job"], digest(token), now))
        return self.client(identifier), token

    # Clients

    def client(self, identifier: str) -> Client:
        row = self._one("SELECT * FROM clients WHERE id = ?", (identifier,))
        if row is None:
            raise StoreError("no_client", f"there is no client {identifier}")
        return _client(row)

    def clients(self) -> list[Client]:
        return [_client(row) for row in self._all("SELECT * FROM clients ORDER BY created_at, id")]

    def client_by_token(self, token: str) -> Client | None:
        """The client a token belongs to, also one whose pairing has ended; None for an
        unknown token."""
        row = self._one("SELECT * FROM clients WHERE token_hash = ?", (digest(token),))
        return _client(row) if row is not None else None

    def report(self, identifier: str, status: dict) -> None:
        with self._write() as db:
            db.execute("UPDATE clients SET seen_at = ?, status = ? WHERE id = ?",
                       (self.clock(), json.dumps(status, sort_keys=True), identifier))

    def note_call(self, identifier: str, call: dict) -> None:
        """Put what a computer says of its last call (`timeline.call`) into its last report, where
        it stands until the next one. A computer that has not reported yet is about to."""
        with self._write() as db:
            row = db.execute("SELECT status FROM clients WHERE id = ?", (identifier,)).fetchone()
            status = _report(row["status"])
            if isinstance(status, dict):
                db.execute("UPDATE clients SET status = ? WHERE id = ?",
                           (json.dumps({**status, "call": call}, sort_keys=True), identifier))

    def revoke(self, identifier: str) -> Client:
        # The pairing ends before anything that the computer has said is read.
        with self._write() as db:
            db.execute("UPDATE clients SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ?",
                       (self.clock(), identifier))
        return self.client(identifier)

    def leave(self, identifier: str) -> Client:
        """Note that the client ended its pairing from its own side. It left when it first
        said so."""
        with self._write() as db:
            db.execute("UPDATE clients SET left_at = COALESCE(left_at, ?) WHERE id = ?",
                       (self.clock(), identifier))
        return self.client(identifier)

    # Segments

    def segment(self, client: str, name: str) -> dict | None:
        row = self._one("SELECT * FROM segments WHERE client = ? AND name = ?", (client, name))
        return dict(row) if row is not None else None

    def record_segment(self, client: str, job: str, name: str, track: str, start: int,
                       size: int, sha256: str, ended: int | None = None,
                       place: Callable[[], Any] | None = None, resumed: bool = False) -> bool:
        """Note that the archive holds this segment, replacing an earlier upload of its name.

        `ended` is when the recording in its file ended, where the client said so. A segment
        whose file the server had deleted is in force again.

        The row gets the next arrival of the records, also where it replaces one: a number
        that is larger than every one given out before. It is given in the transaction that
        writes the row, so that no row appears below an arrival that was there to be seen.

        `place` moves the file of the segment into the archive, over that of an earlier upload.
        It is called when the row is written, and before anybody else in this process reads the
        records, who would find the row and not yet the file. Whoever gives it has the name for
        itself (`Archive.locked`). What it raises is raised here, and the row stays.

        `resumed` says that every byte had arrived with an earlier request, which did not come to
        its end. It can have written the row and not have moved the file. What was made of the
        segment since was made of an earlier file or of none then, and the digest, which is the
        same as before, does not tell. So its words go, and a measurement of it counts as one of
        other bytes from now on. The row of the measurement stays: without it the meeting would
        have no sound there until the pass measures the segment anew.

        A meeting that the segment begins in has it as one more file to hear from then on, or
        once more where its bytes are others now or it could not be heard before.

        Returns whether the segment was noted. It is not where a deletion turns it away
        (`jobos.server.deletion.turned_away`). That is asked in the same transaction: a
        deletion either is there by then, or finds the row and removes it. An earlier upload of
        the name stays then as it is, with all that the records hold of it.
        """
        # That module imports this one, so it is looked up when it is needed.
        from jobos.server import deletion

        with self._lock:
            with self._write() as db:
                if deletion.turned_away(self, job, client, name, start, ended):
                    return False
                # The words on its pictures and in its sound are those of bytes that are gone now.
                # Where the same bytes come again they stay.
                for table in ("screen_text", "heard"):
                    db.execute(f"DELETE FROM {table} WHERE client = ? AND name = ? "
                               "AND (sha256 <> ? OR ?)", (client, name, sha256, resumed))
                # A file that could not be heard is tried anew, since what the archive held of it
                # can have been damaged.
                failed = db.execute("DELETE FROM heard WHERE client = ? AND name = ? "
                                    "AND turns IS NULL", (client, name)).rowcount
                if resumed:
                    db.execute("UPDATE sound SET sha256 = '' WHERE client = ? AND name = ? "
                               "AND sha256 = ?", (client, name, sha256))
                known = db.execute("SELECT 1 FROM segments WHERE client = ? AND name = ? "
                                   "AND sha256 = ?", (client, name, sha256)).fetchone()
                arrival = self._arrivals(db, 1)
                db.execute(
                    "INSERT INTO segments (client, name, job, track, start, bytes, sha256, "
                    "received_at, ended, arrival) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (client, name) DO UPDATE SET job = excluded.job, "
                    "bytes = excluded.bytes, sha256 = excluded.sha256, "
                    "received_at = excluded.received_at, ended = excluded.ended, "
                    "pruned_at = NULL, arrival = excluded.arrival",
                    (client, name, job, track, start, size, sha256, self.clock(), ended,
                     arrival))
                if track == ring.AUDIO and (resumed or failed or known is None):
                    self.heard.restate(db, client, start, start + 1)
            if place is not None:
                place()
        return True

    def segments(self, job: str, start: int | None = None, end: int | None = None,
                 track: str | None = None) -> list[dict]:
        """The job's segments that begin in `[start, end)`, oldest first."""
        query = "SELECT * FROM segments WHERE job = ?"
        values: list[Any] = [job]
        if start is not None:
            query += " AND start >= ?"
            values.append(start)
        if end is not None:
            query += " AND start < ?"
            values.append(end)
        if track is not None:
            query += " AND track = ?"
            values.append(track)
        return [dict(row) for row in self._all(query + " ORDER BY start, track, client", values)]

    def newest(self, job: str) -> int | None:
        """When the newest segment of the job begins, and None for a job without one."""
        return self._one("SELECT MAX(start) FROM segments WHERE job = ?", (job,))[0]

    def arrived(self, after: int, limit: int, job: str | None = None,
                track: str | None = None) -> list[dict]:
        """The segments whose arrival is larger than `after`, the oldest arrival first and
        `limit` of them at most: of every job, or of `job` alone.

        A program that keeps the arrival of the last row it was given, and asks for what is
        above it the next time, is given each delivery once. `received_at` cannot serve for
        that: two deliveries can have the same one, and a clock can be set back.
        """
        query = "SELECT * FROM segments WHERE arrival > ?"
        values: list[Any] = [after]
        if job is not None:
            query += " AND job = ?"
            values.append(job)
        if track is not None:
            query += " AND track = ?"
            values.append(track)
        rows = self._all(query + " ORDER BY arrival LIMIT ?", [*values, limit])
        return [dict(row) for row in rows]

    def kept(self, track: str, before: int) -> list[dict]:
        """The segments of `track`, of every job, that began before `before` and whose files
        the archive still holds, oldest first."""
        rows = self._all("SELECT * FROM segments WHERE track = ? AND start < ? "
                         "AND pruned_at IS NULL ORDER BY start, client", (track, before))
        return [dict(row) for row in rows]

    def mark_pruned(self, segment: dict) -> None:
        """Note that the server deleted the file of `segment`, a row as `kept` gave it.

        A segment that was delivered again since the row was read has a file once more,
        and stays in force: only the delivery that the row describes is marked.
        """
        with self._write() as db:
            db.execute("UPDATE segments SET pruned_at = ? "
                       "WHERE client = ? AND name = ? AND received_at = ?",
                       (self.clock(), segment["client"], segment["name"],
                        segment["received_at"]))

    # Sound and meetings
    #
    # `sound` holds what was measured of each sound segment: the bytes of its two sides and
    # its length, or nothing but the note that it could not be measured. `taken` says whether
    # the meetings have been worked out with that measurement for good. `meetings` holds what
    # was found, and where the transcript of each stands: waiting, running, ready or failed.
    # `open` marks a meeting that may still be going on, and `over_at` is when a meeting that
    # had the mark lost it.

    def unmeasured(self, limit: int, job: str | None = None) -> list[dict]:
        """Sound segments whose two sides are not measured as they are archived now, newest
        first. A segment that was delivered again with other bytes is among them."""
        query = ("SELECT s.client, s.name, s.job, s.start, s.sha256 FROM segments s "
                 "LEFT JOIN sound m ON m.client = s.client AND m.name = s.name "
                 "WHERE s.track = 'a' AND (m.name IS NULL OR m.sha256 <> s.sha256)")
        values: list[Any] = []
        if job is not None:
            query += " AND s.job = ?"
            values.append(job)
        rows = self._all(query + " ORDER BY s.start DESC, s.client LIMIT ?", [*values, limit])
        return [dict(row) for row in rows]

    def note_sound(self, client: str, job: str, name: str, start: int, sha256: str,
                   measured: dict | None) -> None:
        """Keep the measurement of a sound segment: `far`, `near`, `seconds` and `loud`. None notes
        that the segment could not be measured."""
        measured = measured or {}
        with self._write() as db:
            db.execute(
                "INSERT INTO sound (client, name, job, start, sha256, far, near, seconds, "
                "taken, measured_at, loud) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?) "
                "ON CONFLICT (client, name) DO UPDATE SET sha256 = excluded.sha256, "
                "far = excluded.far, near = excluded.near, seconds = excluded.seconds, "
                "taken = 0, measured_at = excluded.measured_at, loud = excluded.loud",
                (client, name, job, start, sha256, measured.get("far"), measured.get("near"),
                 measured.get("seconds"), self.clock(), measured.get("loud")))

    def sound(self, client: str, since: int, until: int | None = None) -> list[dict]:
        """What was measured of the client's sound segments that begin at or after `since`, and
        before `until` where that is given, oldest first."""
        query = ("SELECT name, start, sha256, far, near, seconds, loud, measured_at FROM sound "
                 "WHERE client = ? AND start >= ?")
        values: list[Any] = [client, since]
        if until is not None:
            query += " AND start < ?"
            values.append(until)
        return [dict(row) for row in self._all(query + " ORDER BY start, name", values)]

    def sound_clients(self) -> list[dict]:
        """The clients whose meetings have to be worked out again: those with a measurement
        that is not taken into account for good. `fresh` is where the earliest such one begins."""
        rows = self._all("SELECT client, job, MIN(start) AS fresh FROM sound WHERE taken = 0 "
                         "GROUP BY client, job ORDER BY client")
        return [dict(row) for row in rows]

    def set_meetings(self, job: str, client: str, since: int, found: list[dict],
                     hold: int | None = None, until: int | None = None) -> dict:
        """Bring the client's meetings that end at or after `since` in line with `found`.

        `found` is what the measurements say now: `start`, `end` and `sound`, a digest of the
        segments in between, and `open` for one that may still be going on. A meeting that is
        found as it is recorded is left as it is. One whose end or sound differs is updated, and
        its transcript waits: whoever calls this has what is kept of the old one removed, and then
        where it stands worked out (`hearing.Heard.work_out`). One that begins where none is
        recorded is added, and stands where its files do. One that is no longer found is removed.
        One of these that is in the place of the other is the same meeting, whose beginning has
        moved (`_moved`). It is changed and keeps its identifier, by which its record, its
        transcript and whatever somebody wrote of it name it. A record that got the new one instead
        would outlive its words: a deletion reads out of the identifier since when the sound went
        that a record was written from (`deletion.Deletions._was_heard`).
        Returns the identifiers `added`, `changed` and `removed`.

        The mark of an open meeting is set and taken off by itself. That is no change of the
        meeting: it says nothing of the sound that a transcript is made from, so the state of
        the transcript and `changed_at` stay as they are, and no identifier is returned for it.

        The measurements of segments that begin before `hold`, or all of them without one,
        count as taken into account from then on. Those from `hold` on do not, also where they
        did before: what they show can still change without a new one.

        With `until`, only the meetings that begin before that moment are brought in line, and
        `found` holds no others. No measurement counts as taken into account then that did not
        before, because those of other times were not looked at. A deletion asks so, and what is
        left of a meeting that has lost its beginning is another one: a record that the owner keeps
        of the first is not to be written anew from the rest.
        """
        done: dict[str, list[str]] = {"added": [], "changed": [], "removed": []}
        now = self.clock()
        with self._write() as db:
            known = {row["start"]: row for row in db.execute(
                'SELECT * FROM meetings WHERE client = ? AND "end" >= ? '
                "AND (? IS NULL OR start < ?)", (client, since, until, until))}
            moved = _moved(known, found) if until is None else {}
            for meeting in found:
                going = bool(meeting.get("open"))
                row = known.pop(meeting["start"], None) or db.execute(
                    "SELECT * FROM meetings WHERE client = ? AND start = ?",
                    (client, meeting["start"])).fetchone()
                if row is None and meeting["start"] in moved:
                    row = known.pop(moved[meeting["start"]])
                if row is None:
                    identifier = self._meeting_id(db, job, client, meeting["start"])
                    db.execute(
                        'INSERT INTO meetings (job, id, client, start, "end", sound, state, '
                        "changed_at, open) VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
                        (job, identifier, client, meeting["start"], meeting["end"],
                         meeting["sound"], now, going))
                    self.heard.restate(db, client, meeting["start"], meeting["end"])
                    done["added"].append(identifier)
                    continue
                is_now = meeting["start"], meeting["end"], meeting["sound"]
                if (row["start"], row["end"], row["sound"]) != is_now:
                    db.execute(
                        'UPDATE meetings SET start = ?, "end" = ?, sound = ?, state = \'waiting\', '
                        "reason = NULL, changed_at = ? WHERE job = ? AND id = ?",
                        (*is_now, now, row["job"], row["id"]))
                    if meeting["end"] < row["end"] or meeting["start"] != row["start"]:
                        self.records.gone(db, row["job"], row["id"], {
                            **dict(row), "start": meeting["start"], "end": meeting["end"]})
                    done["changed"].append(row["id"])
                if row["open"] != going:
                    db.execute("UPDATE meetings SET open = ?, over_at = ? WHERE job = ? AND id = ?",
                               (going, None if going else now, row["job"], row["id"]))
            for row in known.values():
                db.execute("DELETE FROM meetings WHERE job = ? AND id = ?",
                           (row["job"], row["id"]))
                self.records.gone(db, row["job"], row["id"])
                done["removed"].append(row["id"])
            if until is None:
                db.execute("UPDATE sound SET taken = 1 WHERE client = ? AND taken = 0 "
                           "AND (? IS NULL OR start < ?)", (client, hold, hold))
            if hold is not None:
                db.execute("UPDATE sound SET taken = 0 WHERE client = ? AND taken = 1 "
                           "AND start >= ?", (client, hold))
        return done

    @staticmethod
    def _meeting_id(db: sqlite3.Connection, job: str, client: str, start: int) -> str:
        """A meeting's identifier: the minute it begins as it is found for the first time, in UTC,
        and as much of its client's identifier as tells it from another meeting of that minute."""
        stamp = time.strftime("%Y%m%dT%H%M", time.gmtime(start))
        digits = client.removeprefix("c_")
        for length in range(4, len(digits) + 1, 2):
            identifier = f"{stamp}-{digits[:length]}"
            if db.execute("SELECT 1 FROM meetings WHERE job = ? AND id = ?",
                          (job, identifier)).fetchone() is None:
                return identifier
        return f"{stamp}-{digits}"

    @staticmethod
    def meeting_began(identifier: str) -> tuple[int, str]:
        """What the identifier of a meeting says of it, also of one that is no longer there: the
        minute in which it began when it was found for the first time, and how the identifier of its
        client begins."""
        stamp, _, digits = identifier.partition("-")
        return calendar.timegm(time.strptime(stamp, "%Y%m%dT%H%M")), f"c_{digits}"

    def meetings(self, job: str, start: int | None = None, end: int | None = None,
                 open: bool = False) -> list[dict]:
        """The job's meetings that begin in `[start, end)`, oldest first.

        Those that may still be going on are among them with `open` alone. Whoever does not
        ask for them takes every meeting that it is given for one that is over."""
        query = "SELECT * FROM meetings WHERE job = ?"
        values: list[Any] = [job]
        if not open:
            query += " AND open = 0"
        if start is not None:
            query += " AND start >= ?"
            values.append(start)
        if end is not None:
            query += " AND start < ?"
            values.append(end)
        return [dict(row) for row in self._all(query + " ORDER BY start, client", values)]

    def meeting(self, job: str, identifier: str) -> dict:
        """One meeting of the job, also where it may still be going on."""
        row = self._one("SELECT * FROM meetings WHERE job = ? AND id = ?", (job, identifier))
        if row is None:
            raise StoreError("no_meeting", f"the job {job} has no meeting {identifier}")
        return dict(row)

    def goes_on(self, client: str) -> bool:
        """Whether a meeting of this client may still be going on."""
        return self._one("SELECT 1 FROM meetings WHERE client = ? AND open = 1",
                         (client,)) is not None

    def mark_meeting(self, job: str, identifier: str, state: str, reason: str | None = None,
                     was: dict | None = None) -> bool:
        """Note where a meeting's transcript stands. With `was`, only if the meeting still
        has that `state` and that `sound`. Returns whether it was noted."""
        query = "UPDATE meetings SET state = ?, reason = ?, changed_at = ? WHERE job = ? AND id = ?"
        values: list[Any] = [state, reason, self.clock(), job, identifier]
        if was is not None:
            query += " AND state = ? AND sound = ?"
            values += [was["state"], was["sound"]]
        with self._write() as db:
            return db.execute(query, values).rowcount == 1

    # Deletions
    #
    # `deletions` has an entry for every deletion of a stretch, `deletion_work` a line for each
    # thing that one of them still has to remove or to do, and `deleted` the name of every
    # segment that one removed. `jobos.server.deletion` writes them and says what they are for.

    @contextlib.contextmanager
    def transaction(self):
        """One transaction for a change that reaches over several tables, as `_write` makes it.
        What else of this object is called in the block is part of it."""
        with self._write() as db:
            yield db

    def deletions(self, job: str | None = None) -> list[dict]:
        """Every deletion, or every one of `job`, the newest first.

        `clients` is the pairings that it names, or None for the whole job, `removed` the
        first and the last moment of what each pairing lost, by its identifier, `day_notes`
        the notes of days that went with it, and `unfinished` how many lines of its work are
        left.
        """
        query = ("SELECT d.*, (SELECT COUNT(*) FROM deletion_work w WHERE w.deletion = d.number) "
                 "AS unfinished FROM deletions d")
        rows = self._all(query + (" WHERE d.job = ?" if job is not None else "")
                         + " ORDER BY d.number DESC", () if job is None else (job,))
        return [{**dict(row), "keep_notes": bool(row["keep_notes"]),
                 **{key: json.loads(row[key]) if row[key] is not None else None
                    for key in ("clients", "day_notes", "removed")}} for row in rows]

    def newest_deletion(self, job: str) -> int | None:
        """The number of the newest deletion of a job, None where there is none. What it takes is
        gone from the records once it has its number."""
        return self._one("SELECT MAX(number) FROM deletions WHERE job = ?", (job,))[0]

    def deletion_work(self, number: int) -> list[dict]:
        """What is left of the work of a deletion, in the order in which it is done."""
        rows = self._all("SELECT id, kind, client, what FROM deletion_work WHERE deletion = ? "
                         "ORDER BY id", (number,))
        return [dict(row) for row in rows]

    def deleted(self, clients: Collection[str], name: str) -> bool:
        """Whether a deletion removed the segment `name` of one of these clients."""
        marks = ", ".join("?" * len(clients))
        return self._one(f"SELECT 1 FROM deleted WHERE name = ? AND client IN ({marks})",
                         (name, *clients)) is not None


def _report(kept: str | None) -> Any:
    """The last report of a computer as the records have it, None for one that has not reported. An
    earlier JobOS took reports that cannot be given on (`strict_json`). Such a one reads as a report
    that says nothing but that."""
    try:
        return strict_json(kept) if kept else None
    except ValueError:
        return {UNREADABLE: True}


def _name(given: str) -> str:
    """The name that a computer gives itself, as one line of what can be printed. Commands and the
    log write it as it is, and a control character in it would drive the terminal."""
    printable = "".join(sign if sign.isprintable() else " " for sign in given)
    return " ".join(printable.split())[:80] or "computer"


def _client(row: sqlite3.Row) -> Client:
    return Client(
        # An earlier JobOS kept a name as it came.
        id=row["id"], name=_name(row["name"]), system=row["system"], job=row["job"],
        created_at=row["created_at"], seen_at=row["seen_at"],
        status=_report(row["status"]),
        revoked_at=row["revoked_at"], left_at=row["left_at"],
    )
