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
  opened, and it is opened without following a link where the system can do that. Where it cannot,
  a link to a file is read as that file, and a link to nothing is left. Windows has no number for
  an account, so the owner is not compared there;
- a file of the name of a line that is none is set aside: it is renamed to `ID.odd` and not read
  again. The log has its name and which rule it broke, and nothing of what it held. That is one
  with more than `LINE_BYTES` bytes, one that is no JSON object in UTF-8, one that lacks a key,
  one whose `id` is not that of its name, one of a job that is not there, and one with a value of
  another form than `KEYS` gives it below;
- a key that is not known is passed over, because a later plugin may write one;
- a file that is gone when it is opened or removed is no error: another reader took it in.

The server looks when it starts and then every `EVERY` seconds, and `SOON` seconds after a look
that left lines waiting, in a thread of its own (`start`). That thread also removes the rows that
are older than `KEEP_DAYS` days, and from the directory the files `ID.tmp` and `ID.odd` that are
older than `REMAINS` seconds: what the plugin left when it was ended in the middle of a line, and
what a look set aside. A file that is set aside counts as written then.

`GET /v1/owner/jobs/<job>/usage` answers with the sums of a period (`owner`, `Usage.asked`). Who
asks names the moments between which the requests are summed, so the server needs to know no
clock for it. Such a question makes one look before it is answered, and the answer says how many
lines still wait.

Two more files of the directory are read and never changed: `dropped` and `unattributed`, in which
the plugin keeps as their sizes how many requests left no line, and how many it could tell to no
job. They are of all jobs together, because a line that was not written names none.

Who is to change nothing reads the lines that wait where they lie (`Usage.not_taken`), and leaves
them to the next look.

A deletion of a stretch leaves the table alone: nothing in it was made of a recording.
"""

from __future__ import annotations

import bisect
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
from itertools import pairwise
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs

from jobos import files
from jobos.server import agent_state
from jobos.server.refused import Refused

DIRECTORY = "usage"
"""The name of the directory beside the server's state file in which the lines lie."""

LOOK = 200
"""How many lines one look takes in at the most."""

EVERY = 3600.0
"""Seconds from one look of the server's thread to the next."""

SOON = 1.0
"""Seconds to the next look after one that left lines waiting."""

KEEP_DAYS = 400
"""For how many days a row is kept: a year, with a margin."""

REMAINS = 24 * 3600
"""After how many seconds a file `ID.tmp` or `ID.odd` is removed from the directory."""

LINE_BYTES = 2048
"""How many bytes a line has at the most."""

MOST = 10 ** 12
"""The largest number of tokens that one count of a line can be, a million million."""

AHEAD = 24 * 3600
"""How many seconds past the server's clock the time of a line may lie."""

EDGES = 400
"""How many moments a question names at the most, between which its requests are summed."""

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

WHAT = {
    "chats": ("Your chats",
              "What you asked in the agent's chats, with what its helpers asked for it."),
    "daily_pass": ("The daily pass",
                   "Once a day the agent makes the records of the job's meetings and of the day."),
    "meetings": ("The records of meetings",
                 "A few minutes after a meeting in which you spoke the agent writes its record."),
    "replies": ("The replies",
                "What colleagues asked you, looked at one chat at a time, and the replies to it."),
    "scheduled": ("Other scheduled jobs",
                  "What runs in Hermes at a time that somebody set, beside the daily pass."),
    "sorting": ("The workstreams",
                "To which of your workstreams a task belongs that your agent is to work."),
    "autopilot": ("The autopilot",
                  "What you handed to your agent, worked in chats of its own, task by task."),
}
"""The words for what a request was for, each with its name and with what is said of it. A row can
have another word, which a later plugin wrote: it is kept, and shown as it is. No row has the last
one: the plugin knows a chat and not what it is for, and the server knows the chats in which it had
a task worked (`jobos.server.autopilot`)."""

SWITCHED_ON = ("meetings", "replies", "sorting", "autopilot")
"""Of these words the ones that are told only of a job that has had such a request. The person has
to switch on what asks, and is not shown before that what it could take."""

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
_REMAINS = re.compile(r"[0-9a-f]{32}\.(?:tmp|odd)")
_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/usage")
_EDGES = re.compile(r"[0-9]{1,11}(?:,[0-9]{1,11})*")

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
        # A system that follows links finds nothing to open behind a link to nothing, and the
        # link stays where it is: taken for a line that is gone, it would wait at every look.
        if os.path.lexists(path):
            raise _Left("it is a link to nothing") from None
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
    left where it is no file. A link in its place is not followed where the system can open a file
    that way."""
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


def _counted(directory: Path | None, name: str) -> dict:
    """A number that the plugin keeps as the size of a file of the directory, and when that file
    last grew. What is no file is no number, and a link is not followed."""
    found = None
    if directory is not None:
        with contextlib.suppress(OSError):
            found = os.lstat(directory / name)
    if found is None or not stat.S_ISREG(found.st_mode) or not found.st_size:
        return {"number": 0, "last": None}
    return {"number": found.st_size, "last": found.st_mtime}


def _sums() -> dict:
    """The sums of no request."""
    return {"requests": 0, "failed": 0, "new": 0, "cached": 0, "output": 0,
            "missing": {"new": 0, "cached": 0, "output": 0}}


def _summed(total: dict, sums: dict) -> None:
    """Add the sums of some requests to those of others."""
    for key, value in sums.items():
        if key == "missing":
            _summed(total[key], value)
        else:
            total[key] += value


def _amount(sums: dict) -> int:
    """What the words and the models are compared by: new input and output together."""
    return sums["new"] + sums["output"]


def _listed(models: dict) -> list[dict]:
    """The sums of models, the largest amount first and then by their names."""
    return [{"provider": provider, "model": model, **sums}
            for (provider, model), sums in sorted(
                models.items(), key=lambda found: (-_amount(found[1]), found[0]))]


def _failure(found: list[tuple], set_now: dict[str, str]) -> dict | None:
    """The last of the requests `found`, which got no answer, as the answer names it, and how many
    they are. Each is its moment, its identifier, the word for how it ended and its model."""
    if not found:
        return None
    at, _, ended, model = max(found)
    then = {"then": set_now[model]} if ended == "model" and model in set_now else {}
    return {"at": at, "ended": ended, "said": ENDED.get(ended) or ENDED["error"], **then,
            "number": len(found)}


def edges_of(text: str) -> list[int]:
    """The moments that a question names in `edges`: 2 to `EDGES` whole numbers of seconds since
    1970 with commas between them, each later than the one before. Raises `Refused` for every
    other text."""
    edges = list(map(int, text.split(","))) if _EDGES.fullmatch(text) else []
    if not 2 <= len(edges) <= EDGES or any(late <= early for early, late in pairwise(edges)):
        raise Refused(400, "bad_query", f"edges are 2 to {EDGES} whole seconds with commas "
                                        "between them, each later than the one before")
    return edges


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer `GET /v1/owner/jobs/<job>/usage?edges=...`, and None for any other request. The
    listener has let the request through its gate for the owner's addresses before.

    The answer is that of `Usage.asked` for the moments that `edges` names (`edges_of`), for the
    page with how the agent of the job stands beside it (`agent_state.beside`). One look is made
    before it, where the server knows its state directory, so the answer says how many lines wait
    after that look.
    """
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    service = handler.service
    job = service.store.job(match.group(1))["slug"]
    # An empty value is one that the key does not take, and not the same as a key that is left out.
    edges = edges_of(parse_qs(query, keep_blank_values=True).get("edges", [""])[0])
    if service.state is not None:
        service.store.usage.take(service.state)
    beside = agent_state.beside(handler, job)
    set_now = beside.get("agent", {}).get("models")
    return 200, {**service.store.usage.asked(job, edges, service.state, set_now), **beside}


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

    def take(self, state: Path | str, stop: threading.Event | None = None) -> int:
        """One look into the directory `usage` of the state directory `state`: take in `LOOK`
        lines at the most, as the module says. Returns how many lines still wait there for a
        later look, 0 where there is no such directory.

        A look ends where `stop` is set before it has read all of its files, and has then
        written no row and removed no file, so that a server which ends does not wait for it.

        Raises `sqlite3.Error` where the rows cannot be written. Every file is then where it
        was, but for those that were set aside.
        """
        directory = Path(state) / DIRECTORY
        rows, taken, jobs = [], [], None
        waits = [name for name in _lines(directory) if name not in self._left]
        for name in waits[:LOOK]:
            if stop is not None and stop.is_set():
                return len(waits)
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

    def not_taken(self, state: Path | str | None) -> list[dict]:
        """The rows of the lines that wait in the directory `usage` of the state directory `state`,
        each with the keys `KEYS`, and none where nobody knows that directory. No row is written
        and no file is touched. A file that a look would set aside or leave is passed over."""
        found: list[dict] = []
        directory = None if state is None else Path(state) / DIRECTORY
        names = [] if directory is None else _lines(directory)
        if names:
            with self._lock:
                jobs = {slug for slug, in self._connection.execute("SELECT slug FROM jobs")}
        for name in names:
            with contextlib.suppress(_Left, _Odd):
                data = _read(directory / name)
                if data is not None:
                    found.append(dict(zip(KEYS, _row(data, name[:32], jobs, self.clock()))))
        return found

    def asked(self, job: str, edges: list[int], state: Path | str | None,
              set_now: dict[str, str] | None = None) -> dict:
        """What the models of a job's agent took between the moments `edges`, which are 2 or
        more whole seconds since 1970, each later than the one before. Two neighbors are one
        bar, which holds the moments from the first up to and not including the second, and the
        period is all bars together. `state` is the server's state directory, or None where
        nobody knows it. `set_now` has the models that are set for the agent, as
        `agent_state.told` gives them. Whether there is such a job is for the caller to know.

        `since`         when the oldest request of the job was, None before the first
        `waiting`       how many lines of the directory are not taken in yet, of all jobs
        `unattributed`, `dropped`  how many requests the plugin could tell to no job, and how
                        many left no line: `number`, and `last`, when it last grew. They are of
                        all jobs together and since counting began.
        `all`           the sums of the period, `incomplete`, `failure` and `models`
        `what`          an entry for each word of `WHAT`, but for those of `SWITCHED_ON` that
                        the job's rows do not have, and for every other word that they have:
                        `what`, its `name`, what it `does`, its sums, `tasks`, `last`,
                        `failure` and `models`. The largest amount of new input and output
                        comes first, and then they stand by their words.
        `bars`          for each bar `from`, `to`, and under `what` the sums of each word that
                        has a request in it, without `failed`

        Sums are `requests`, `failed` (how many of them got no answer), `new`, `cached` and
        `output` in tokens, and `missing`. `new` is the input that the provider had not in its
        cache together with what it put there. A sum holds what the requests gave, and
        `missing` says for each of the three how many answered requests lack a count of it.
        `incomplete` is how many answered requests lack any count. `models` are the sums by
        `provider` and `model`, in the order of `what`. `last` is when the word had its last
        request at all, None where it had none.

        The word `autopilot` has `worked` besides: for each task that the agent worked, the number
        of the `task` and its sums, the largest amount first.

        `tasks` are the side requests, which Hermes makes beside those of a chat or of a run: for
        each name that it gives them, the most first, `requests` and how many of these `failed`.
        `failure` is about the other requests of the period, the ones of the chats and of the runs
        themselves: `number`, how many of them got no answer, and of the last such one, also where
        later ones got theirs, `at`, `ended`, `said` in words and, for all together, `what`. It is
        None where each of them was answered, whatever became of the side requests. Where the
        provider did not have its model, and the agent is still set to that one, `then` is the
        sentence that `set_now` has for it. Of another one nobody knows here who had set it.
        """
        edges, set_now = list(edges), set_now or {}
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, at, what, task, provider, model, ended, new, cached, written, output, "
                "chat FROM usage WHERE job = ? AND at >= ? AND at < ?",
                (job, edges[0], edges[-1])).fetchall()
            chats = self._connection.execute(
                "SELECT what, chat, MAX(at) FROM usage WHERE job = ? GROUP BY what, chat",
                (job,)).fetchall()
            turns: dict[str, list[tuple[float, int]]] = {}
            for chat, began, task in self._connection.execute(
                    "SELECT ran_in, COALESCE(first_began, began) AS since, task "
                    "FROM autopilot_turns WHERE job = ? AND ran_in != '' AND since IS NOT NULL "
                    "ORDER BY since, id", (job,)):
                turns.setdefault(chat, []).append((began, task))
            [since] = self._connection.execute(
                "SELECT MIN(at) FROM usage WHERE job = ?", (job,)).fetchone()
        # The rows are summed once, by bar, word and model, and everything else is put together
        # from those sums: there are far fewer of them than rows.
        def word_of(what: str, chat: str) -> str:
            return "autopilot" if what == "chats" and chat in turns else what

        lasts: dict[str, float] = {}
        for what, chat, at in chats:
            lasts[word_of(what, chat)] = max(at, lasts.get(word_of(what, chat), at))
        cells, tasks, failures, incomplete = {}, {}, {}, 0
        worked: dict[int, dict] = {}
        for identifier, at, what, task, provider, model, ended, *counts, chat in rows:
            new, cached, written, output = counts
            what = word_of(what, chat)
            key = (bisect.bisect_right(edges, at) - 1, what, provider, model)
            if what == "autopilot":     # the turn that had begun by then, in a chat of several
                began = [turn for turn in turns[chat] if turn[0] <= at] or turns[chat][:1]
                key = (*key, began[-1][1])
            cell = cells.get(key)
            if cell is None:
                cell = cells[key] = _sums()
            cell["requests"] += 1
            cell["new"] += (new or 0) + (written or 0)
            cell["cached"] += cached or 0
            cell["output"] += output or 0
            if ended == "answered":
                missing = cell["missing"]
                missing["new"] += new is None or written is None
                missing["cached"] += cached is None
                missing["output"] += output is None
                incomplete += None in counts
            else:
                cell["failed"] += 1
                if not task:
                    failures.setdefault(what, []).append((at, identifier, ended, model))
            if task:
                named = tasks.setdefault((what, task), {"requests": 0, "failed": 0})
                named["requests"] += 1
                named["failed"] += ended != "answered"
        total, models = _sums(), {}
        words = {word: (_sums(), {}) for word in (*WHAT, *lasts)
                 if word in lasts or word not in SWITCHED_ON}
        bars = [{"from": first, "to": last, "what": {}} for first, last in pairwise(edges)]
        for (bar, what, provider, model, *number), cell in cells.items():
            of_word, its_models = words.setdefault(what, (_sums(), {}))
            for sums in (total, of_word, models.setdefault((provider, model), _sums()),
                         its_models.setdefault((provider, model), _sums()),
                         bars[bar]["what"].setdefault(what, _sums()),
                         *(worked.setdefault(one, _sums()) for one in number)):
                _summed(sums, cell)
        for bar in bars:
            for sums in bar["what"].values():
                del sums["failed"]
        entries = []
        for word, (sums, its_models) in sorted(
                words.items(), key=lambda found: (-_amount(found[1][0]), found[0])):
            name, does = WHAT.get(word, (word, ""))
            beside = sorted(((task, count) for (of, task), count in tasks.items() if of == word),
                            key=lambda found: (-found[1]["requests"], found[0]))
            entries.append({"what": word, "name": name, "does": does, **sums,
                            "tasks": dict(beside), "last": lasts.get(word),
                            "failure": _failure(failures.get(word, []), set_now),
                            "models": _listed(its_models)})
            if word == "autopilot":
                entries[-1]["worked"] = [{"task": task, **sums} for task, sums in sorted(
                    worked.items(), key=lambda found: (-_amount(found[1]), found[0]))]
        failure = _failure(sum(failures.values(), []), set_now)
        if failure:
            failure = {"what": max(failures, key=lambda word: max(failures[word])), **failure}
        directory = None if state is None else Path(state) / DIRECTORY
        return {
            "since": since,
            "waiting": self._waiting(directory),
            "unattributed": _counted(directory, "unattributed"),
            "dropped": _counted(directory, "dropped"),
            "all": {**total, "incomplete": incomplete, "failure": failure,
                    "models": _listed(models)},
            "what": entries,
            "bars": bars,
        }

    def _waiting(self, directory: Path | None) -> int:
        """How many lines lie in the directory for a later look, none where nobody knows it."""
        return 0 if directory is None else sum(
            name not in self._left for name in _lines(directory))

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
        # It is kept for `REMAINS` seconds from now, however long the file has waited.
        with contextlib.suppress(OSError):
            os.utime(directory / odd, (self.clock(),) * 2)
        log.warning("%s in %s is no line of a request and was set aside as %s: %s", name,
                    directory, odd, rule)

    def forget(self, state: Path | str) -> None:
        """Remove the rows that are older than `KEEP_DAYS` days, and from the directory `usage`
        of the state directory the files `ID.tmp` and `ID.odd` that were written more than
        `REMAINS` seconds ago. What has such a name and is no file is left."""
        now = self.clock()
        oldest = now - KEEP_DAYS * 24 * 3600
        with self._lock:
            old = self._connection.execute(
                "SELECT 1 FROM usage WHERE at < ? LIMIT 1", (oldest,)).fetchone()
        if old:     # most hours have none, and then nothing is written into the records
            with self._write() as db:
                db.execute("DELETE FROM usage WHERE at < ?", (oldest,))
        directory = Path(state) / DIRECTORY
        try:
            with os.scandir(directory) as entries:
                names = [entry.name for entry in entries if _REMAINS.fullmatch(entry.name)]
        except OSError:
            return
        for name in names:
            with contextlib.suppress(OSError):
                found = os.lstat(directory / name)
                if stat.S_ISREG(found.st_mode) and found.st_mtime < now - REMAINS:
                    files.remove(directory / name)

    def run(self, stop: threading.Event, state: Path | str, every: float = EVERY,
            soon: float = SOON) -> None:
        """Look now and then every `every` seconds, and `soon` seconds after a look that left
        lines waiting, until `stop` is set. After each look the old rows and the old remains go
        (`forget`).

        A look that fails, because the records are busy or the disk is away, is logged, and
        the next one is made all the same.
        """
        while not stop.is_set():
            waits = 0
            try:
                waits = self.take(state, stop)
                self.forget(state)
            except Exception:
                log.exception("taking in what the agent's models took failed; the next look "
                              "tries again")
            stop.wait(soon if waits else every)


def start(used: Usage, state: Path | str, stop: threading.Event) -> threading.Thread:
    """Run `Usage.run` in a thread of its own. Returns the thread, which ends soon after `stop`
    is set and which the caller joins before it closes the records."""
    thread = threading.Thread(target=used.run, args=(stop, state), name="jobos-usage",
                              daemon=True)
    thread.start()
    return thread
