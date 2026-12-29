"""What the models of a job's agent took: a row for each request that the agent made to a model.

JobOS asks no model itself. The agent of a job runs in Hermes, and JobOS's plugin there leaves one
small file, a line, for each request that ended: when, for which job, what it was for, which model,
how it ended and how many tokens it took. A line holds numbers and names of fixed forms and no
word of a request, of an answer or of an error, and so does this table.

The lines lie in the directory `usage` beside the server's state file. The plugin makes that
directory, and nothing here does: where it is missing, nothing waits. A line is a file `ID.json`,
where ID is 32 hexadecimal digits in lower case. The plugin writes it under another name and moves
it into place, so a file of that name is whole. Beside the lines lies the file `waiting`, whose
size in bytes is their number: the plugin adds a byte for each line and writes no further line
while the size has reached its bound, so that it needs no look through the directory.

A look (`Usage.take`) takes in `LOOK` lines at the most: it reads them, writes their rows in one
transaction, removes their files after the commit, and sets the size of `waiting` to the number of
files of the name of a line that are left. A row has the identifier of its line as its key, so a
line that is taken in twice is one row: by a server that ended between the commit and the removal,
and by a server and a command that look at the same moment. Of what lies in the directory:

- a name that is not that of a line is not opened and not removed;
- a file of the name of a line that is a link, a directory, a device or the file of another
  account is left as it is, and named once in the log of each start. What counts is what was
  opened, and it is opened without following a link where the system can do that. Windows has no
  number for an account, so the owner is not compared there;
- a file of the name of a line that is none is set aside: it is renamed to `ID.odd` and not read
  again. The log has its name and which rule it broke, and nothing of what it held. That is one
  with more than `LINE_BYTES` bytes, one that is no JSON object in UTF-8, one that lacks a key,
  one whose `id` is not that of its name, one of a job that is not there, and one with a value of
  another form than `KEYS` gives it below;
- a key that is not known is passed over, because a later plugin may write one;
- a file that is gone when it is opened or removed is no error: another reader took it in.

A deletion of a stretch leaves the table alone: nothing in it was made of a recording.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import math
import os
import re
import sqlite3
import stat
import threading
import time
from pathlib import Path
from typing import Callable

from jobos import files

DIRECTORY = "usage"
"""The name of the directory beside the server's state file in which the lines lie."""

LOOK = 200
"""How many lines one look takes in at the most."""

LINE_BYTES = 2048
"""How many bytes a line has at the most."""

MOST = 10 ** 12
"""The largest number of tokens that one count of a line can be, a million million."""

AHEAD = 24 * 3600
"""How many seconds past the server's clock the time of a line may lie."""

KEYS = ("id", "job", "at", "what", "task", "chat", "provider", "model", "ended",
        "new", "cached", "written", "output")
"""The keys of a line, which are the columns of the table in their order:

`id`        the identifier of the line, which is that of its file's name
`job`       the short name of the job whose agent made the request
`at`        when the answer or the failure came, in seconds since 1970
`what`      what the request was for: a word of lower-case letters and underscores, 40 at most
`task`      for a request that Hermes made beside a chat's own, the name that Hermes gives it,
            and empty else: letters, digits and `_.:-`, 60 at most
`chat`      the identifier of the chat in Hermes, or empty: the same characters, 100 at most
`provider`, `model`  as Hermes names them, or empty: printable characters of ASCII, 100 at most
`ended`     how it ended, a word of `ENDED`
`new`, `cached`, `written`, `output`  numbers of tokens: the input that the provider did not
            have in its cache, what it read from there, what it put there, and what the model
            wrote. Each is a whole number from 0 to `MOST`, or null where it was not given.
"""

COUNTS = ("new", "cached", "written", "output")

ENDED = {
    "answered": "",
    "sign_in": "the provider refused the sign-in",
    "limit": "the provider's limit was reached",
    "model": "the provider does not have this model",
    "time": "the provider did not answer in time",
    "rejected": "the provider refused the request",
    "error": "the request failed",
}
"""The words for how a request ended, each with what is said of a request that got no answer."""

TABLES = """
CREATE TABLE IF NOT EXISTS usage (
    id       TEXT PRIMARY KEY,
    job      TEXT NOT NULL,
    at       REAL NOT NULL,
    what     TEXT NOT NULL,
    task     TEXT NOT NULL,
    chat     TEXT NOT NULL,
    provider TEXT NOT NULL,
    model    TEXT NOT NULL,
    ended    TEXT NOT NULL,
    new      INTEGER,
    cached   INTEGER,
    written  INTEGER,
    output   INTEGER
);
CREATE INDEX IF NOT EXISTS usage_by_job_at ON usage (job, at);
"""

_LINE = re.compile(r"[0-9a-f]{32}\.json")

_TEXTS = {
    "what": re.compile(r"[a-z_]{1,40}"),
    "task": re.compile(r"[A-Za-z0-9_.:-]{0,60}"),
    "chat": re.compile(r"[A-Za-z0-9_.:-]{0,100}"),
    "provider": re.compile(r"[ -~]{0,100}"),
    "model": re.compile(r"[ -~]{0,100}"),
}

_INSERT = (f"INSERT OR IGNORE INTO usage ({', '.join(KEYS)}) "
           f"VALUES ({', '.join('?' * len(KEYS))})")

# Without following a link, and without waiting for the other end of a pipe that lies there.
_NOT_A_LINK = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
_BINARY = getattr(os, "O_BINARY", 0)

log = logging.getLogger("jobos.server")


class _Left(Exception):
    """A file of the name of a line that is left as it is. The text says why."""


class _Odd(Exception):
    """A file of the name of a line that is none. The text says which rule it breaks, in words
    that hold nothing of the file."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def _lines(directory: Path) -> list[str]:
    """The names of the files in the directory that have the name of a line, in their order.
    There are none where there is no such directory."""
    try:
        with os.scandir(directory) as entries:
            return sorted(entry.name for entry in entries if _LINE.fullmatch(entry.name))
    except OSError:
        return []


def _read(path: Path) -> bytes | None:
    """What the file of a line holds: its first `LINE_BYTES` bytes and one more, by which a longer
    one is known. None for a file that is gone. Raises `_Left` for what is left as it is."""
    try:
        handle = os.open(path, os.O_RDONLY | _NOT_A_LINK | _BINARY)
    except FileNotFoundError:
        return None
    except OSError as error:
        # Which of the two numbers a link is refused with depends on the system.
        link = error.errno in (errno.ELOOP, errno.EMLINK)
        raise _Left("it is a link" if link else "it cannot be opened") from None
    try:
        found = os.fstat(handle)
        if not stat.S_ISREG(found.st_mode):
            raise _Left("it is no file")
        if hasattr(os, "geteuid") and found.st_uid != os.geteuid():
            raise _Left("it is a file of another account")
        data = b""
        while len(data) <= LINE_BYTES:
            piece = os.read(handle, LINE_BYTES + 1 - len(data))
            if not piece:
                break
            data += piece
        return data
    except OSError:
        raise _Left("it cannot be read") from None
    finally:
        os.close(handle)


def _row(data: bytes, identifier: str, jobs: set[str], now: float) -> tuple:
    """The row of the line that a file of the name `identifier` holds, in the order of `KEYS`.
    `jobs` are the jobs that there are, and `now` is the server's time. Raises `_Odd` for what is
    no line."""
    if len(data) > LINE_BYTES:
        raise _Odd(f"it is longer than {LINE_BYTES:,} bytes")
    try:
        # As UTF-8 and nothing else: `json.loads` would take the bytes of other encodings too. A
        # file of brackets alone is nested deeper than Python follows.
        line = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        line = None
    if not isinstance(line, dict):
        raise _Odd("it is no JSON object")
    for key in KEYS:
        if key not in line:
            raise _Odd(f"it lacks the key {key}")
    if line["id"] != identifier:
        raise _Odd("its id is not that of its name")
    if not isinstance(line["job"], str) or line["job"] not in jobs:
        raise _Odd("its job is not there")
    for key in COUNTS:
        count = line[key]
        # `True` is a whole number to Python, and none here.
        if count is not None and not (type(count) is int and 0 <= count <= MOST):
            raise _Odd(f"its count {key} is neither null nor a whole number from 0 to a million "
                       "million")
    try:
        at = float(line["at"]) if type(line["at"]) in (int, float) else math.nan
    except OverflowError:       # a whole number that is too large for the records
        at = math.nan
    if not math.isfinite(at) or at > now + AHEAD:
        raise _Odd("its time is no finite number or lies more than a day ahead")
    for key, form in _TEXTS.items():
        if not isinstance(line[key], str) or not form.fullmatch(line[key]):
            raise _Odd(f"its {key} has another form")
    if not isinstance(line["ended"], str) or line["ended"] not in ENDED:
        raise _Odd("its ended has another form")
    return tuple(at if key == "at" else line[key] for key in KEYS)


def _sized(path: Path, size: int) -> None:
    """Give the file `waiting` this size. It is made where it is missing and lines lie there, and
    left where it is no file: a link in its place is not followed."""
    try:
        handle = os.open(path, os.O_WRONLY | _NOT_A_LINK | _BINARY | (os.O_CREAT if size else 0),
                         0o600)
    except OSError:
        return
    try:
        os.ftruncate(handle, size)
    except OSError:
        pass
    finally:
        os.close(handle)


class Usage:
    """The rows of one server, and the looks that take the lines in.

    `connection` is the server's own connection to its SQLite file, `lock` the lock that guards
    it, and `clock` the server's clock. A look reads the files without the lock and writes its
    rows in one transaction, so that two looks at once, of this process or of two, keep one row
    of each line.
    """

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 clock: Callable[[], float] = time.time):
        self._connection = connection
        self._lock = lock
        self.clock = clock
        # The files of the name of a line that this process has left as they are. No look opens
        # one of them again, and each is named in the log once.
        self._left: set[str] = set()

    @contextlib.contextmanager
    def _write(self):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException:
                # The connection is the whole server's: left inside a transaction, it would
                # refuse the next one of everybody. A failure that ended the transaction by
                # itself leaves nothing to roll back, and the first error is the one to raise.
                with contextlib.suppress(sqlite3.Error):
                    if self._connection.in_transaction:
                        self._connection.execute("ROLLBACK")
                raise

    def take(self, state: Path | str) -> int:
        """One look into the directory `usage` of the state directory `state`: take in `LOOK`
        lines at the most, as the module says. Returns how many lines still wait there for a
        later look, 0 where there is no such directory.

        Raises `sqlite3.Error` where the rows cannot be written. Every file is then where it
        was, but for those that were set aside.
        """
        directory = Path(state) / DIRECTORY
        rows, taken, jobs = [], [], None
        for name in [name for name in _lines(directory) if name not in self._left][:LOOK]:
            try:
                data = _read(directory / name)
                if data is None:
                    continue        # another reader took it in
                if jobs is None:
                    with self._lock:
                        jobs = {slug for slug, in self._connection.execute(
                            "SELECT slug FROM jobs")}
                rows.append(_row(data, name[:32], jobs, self.clock()))
                taken.append(name)
            except _Left as left:
                self._leave(directory, name, str(left))
            except _Odd as odd:
                self._set_aside(directory, name, str(odd))
        if rows:
            with self._write() as db:
                db.executemany(_INSERT, rows)
            for name in taken:
                try:
                    files.remove(directory / name)
                except OSError:
                    self._leave(directory, name, "it was taken in and cannot be removed")
        names = _lines(directory)
        _sized(directory / "waiting", len(names))
        return sum(name not in self._left for name in names)

    def _leave(self, directory: Path, name: str, why: str) -> None:
        """Leave a file of the name of a line as it is, for as long as this process runs."""
        self._left.add(name)
        log.warning("%s in %s is left as it is: %s", name, directory, why)

    def _set_aside(self, directory: Path, name: str, rule: str) -> None:
        """Rename a file that is no line, so that no look reads it again. `rule` is what the log
        says of it."""
        odd = f"{name[:32]}.odd"
        try:
            files.patiently(os.replace, directory / name, directory / odd)
        except FileNotFoundError:
            return      # another reader set it aside
        except OSError:
            return self._leave(directory, name, "it is no line of a request and cannot be set "
                                                "aside")
        log.warning("%s in %s is no line of a request and was set aside as %s: %s", name,
                    directory, odd, rule)
