"""What the agents of a job have read: a line for each answer that gave one something of the job.

A person gives an agent the record of his work days, and what it reads goes to the provider of its
model. So the server writes down when it gave which agent what: the words on the screen from ten to
eleven, a picture, what was said in a meeting. A line has moments, a word of `WHAT` and the name
that the agent gives itself. It holds nothing of what was read, no title and no word that was
searched for, because these can be as private as what they find.

This is a record for the person and no fence. It has what agents asked of JobOS's own tools. An
agent that can use a terminal can read the files of JobOS or run its commands, and leaves no line.

What is changed of a job has another record (`jobos.server.changes`), whose lines are kept for good
and written with the change itself. These here come by the hundred on a day, go after `KEEP_DAYS`
days or when the person clears the list, and may be lost: nobody who asks for something waits until
a line is written, and no request fails because one cannot be. So who has given something only
leaves the line in memory (`Reads.leave`), and a thread writes it within a second (`Reads.run`).

A deletion of a stretch leaves the lines. That something was read stays true when it is gone, and
the plan of a deletion says how often its time was read (`Reads.of`).
"""

from __future__ import annotations

import bisect
import contextlib
import logging
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from jobos import ring
from jobos.server import changes

KEEP_DAYS = 366
"""For how many days a line is kept: a year, also one with a day more."""

EVERY = 3600.0
"""Seconds from one removal of the lines that are too old to the next."""

SOON = 1.0
"""Seconds from one look for lines that wait to be written to the next."""

PATIENCE = 10.0
"""How many seconds the thread that writes the lines waits for another program that holds the
records, before it tries again later."""

WAITING = 10_000
"""How many lines wait in memory at the most, where they cannot be written for a long time."""

MOST = 500
"""How many lines one answer has at the most."""

TABLES = """
CREATE TABLE IF NOT EXISTS reads (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    at     REAL NOT NULL,      -- when the answer was given: seconds since 1970, the server's clock
    job    TEXT NOT NULL REFERENCES jobs(slug),
    agent  TEXT NOT NULL,      -- the name that the agent gives itself
    what   TEXT NOT NULL,      -- a word of `reads.WHAT`
    first  REAL,               -- the time that was read, up to but not including `last`. Both are
    last   REAL,               -- the same moment for a picture, and missing where there is none
    client TEXT                -- the pairing of whose recording it was, where that is known
);
CREATE INDEX IF NOT EXISTS reads_by_job_at ON reads (job, at);
"""


@dataclass(frozen=True)
class Kind:
    """One kind of reading, in the words in which a person is told of it.

    `said` is the sentence of a line, with `{}` in the place of its time. `form` says how that time
    is written: as a `moment`, as the `start` of what is meant, as a `span` from one moment to
    another, or as the `days` that it lies in. Without a form there is none. `once` and `often` are
    for the sum of a day, the second with `{}` for the number. `row` is the sentence for several
    that follow each other and are of different moments, where these are told as one line: with
    their number and with the span that they lie in."""

    said: str
    form: str | None
    once: str
    often: str
    row: str = ""


WHAT = {
    "picture": Kind("a picture at {}", "moment", "1 picture", "{} pictures", "{} pictures, {{}}"),
    "words": Kind("the words on the screen, {}", "span", "the words on the screen once",
                  "the words on the screen {} times"),
    "said": Kind("what was said in the meeting of {}", "start", "what was said in a meeting once",
                 "what was said in meetings {} times"),
    "work": Kind("what the time went to, {}", "days", "what the time went to once",
                 "what the time went to {} times"),
    "search": Kind("searched the words on the screen, {}", "days", "1 search of the screens",
                   "{} searches of the screens"),
    "search_said": Kind("searched what was said in meetings, {}", "days",
                        "1 search of the meetings", "{} searches of the meetings"),
    "recorded": Kind("the times of the recordings, {}", "days", "the times of the recordings once",
                     "the times of the recordings {} times"),
    "meetings": Kind("the times of the meetings, {}", "days", "the times of the meetings once",
                     "the times of the meetings {} times"),
    "calendar": Kind("the calendar, as it stood on the screen at {}", "moment", "the calendar once",
                     "the calendar {} times"),
    "notes": Kind("notes of the job", None, "notes of the job once", "notes of the job {} times"),
    "statements": Kind("the memory of the job", None, "the memory of the job once",
                       "the memory of the job {} times"),
    "tasks": Kind("what colleagues asked, and the replies", None,
                  "the questions of colleagues once", "the questions of colleagues {} times"),
}
"""The words for what was read, in the order in which the sum of a day has them."""

SEARCHES = ("search", "search_said")
"""The words for a search. It gives what it finds in its days, which can be nothing."""

READINGS = ("picture", "words", "said", "work", "calendar", "notes")
"""The words for what gives something out of the time that a line names."""

# A line is of a stretch of time where the two share a moment. A search without a beginning is of
# all time before, and one without an end reaches to the moment at which it was made. A picture is
# asked for by a moment, and is that of the recording after it where nothing was recorded then.
_OF = ("(first IS NOT NULL OR what IN ('search', 'search_said')) AND COALESCE(first, 0) < ? "
       f"AND (COALESCE(last, at) > ? OR first = last AND last >= ? - {ring.LATE_SECONDS})")

log = logging.getLogger("jobos.server")


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def _kind(what: str) -> Kind:
    """The words for `what`. A word that a later JobOS wrote is told as it is."""
    return WHAT.get(what) or Kind(what, None, f"{what} once", f"{what} {{}} times")


def _line(row: sqlite3.Row) -> dict:
    """A line of its own for one row."""
    return {**{key: row[key] for key in ("at", "agent", "what", "first", "last", "client")},
            "times": 1}


def _joins(line: dict, row: sqlite3.Row) -> bool:
    """Whether a row that comes next to a line becomes part of it, which it then is."""
    if (line["agent"], line["what"]) != (row["agent"], row["what"]):
        return False
    if any(line[key] != row[key] for key in ("first", "last", "client")):
        if line["what"] == "picture":
            line["first"], line["last"] = (min(line["first"], row["first"]),
                                           max(line["last"], row["last"]))
        elif line["what"] == "notes":
            line["first"] = line["last"] = None
        elif line["what"] != "said" or any(line[key] != row[key] for key in ("first", "client")):
            return False        # a meeting is told by its beginning, and can have become longer
        if line["client"] != row["client"]:
            line["client"] = None
    line["times"] += 1
    return True


def _told(line: dict) -> dict:
    """A line as it is given: with the sentence for it and the form of the time in that."""
    kind, times = _kind(line["what"]), line["times"]
    said, form = kind.said, kind.form
    if kind.row and line["first"] != line["last"]:
        said, form = kind.row.format(f"{times:,}"), "span"
    elif times > 1:
        said += f", {times:,} times"
    if form == "days" and line["last"] is None:
        line["last"] = line["at"]
    return {**{key: line[key] for key in ("at", "agent", "what", "times", "first", "last",
                                          "client")}, "said": said, "form": form}


def _summed(rows: list[sqlite3.Row]) -> list[dict]:
    """What each agent read in these rows, the one that read the most first, and none where there
    is no row."""
    of_each: dict[str, Counter] = {}
    for row in rows:
        of_each.setdefault(row["agent"], Counter())[row["what"]] += 1
    order = list(WHAT)
    found = []
    for agent, counts in of_each.items():
        parts = [_kind(what).once if number == 1 else _kind(what).often.format(f"{number:,}")
                 for what, number in sorted(counts.items(), key=lambda one: (
                     order.index(one[0]) if one[0] in WHAT else len(order), one[0]))]
        *others, last = parts
        found.append({"agent": agent, "reads": counts.total(),
                      "said": f"{', '.join(others)} and {last}" if others else last})
    return sorted(found, key=lambda one: (-one["reads"], one["agent"]))


class Reads:
    """The lines of one server. `store` is the server's records."""

    def __init__(self, store):
        self._store = store
        self._waiting: list[tuple] = []
        self._guard = threading.Lock()      # held for a look at `_waiting` alone
        self._failing = False

    def leave(self, job: str, agent: str, what: str, first: float | None, last: float | None,
              client: str | None) -> None:
        """Have a line written soon. This takes no lock for longer than a list needs and touches no
        file, so it can be called by a request."""
        with self._guard:
            if len(self._waiting) < WAITING:
                self._waiting.append((self._store.clock(), job, agent, what, first, last, client))

    def write(self) -> None:
        """Write the lines that wait into the records. Those that cannot be written wait on, and
        the error is raised.

        It has a connection of its own for the moment. On that of the store it would wait for a
        program that holds the records, and for the disk, with the lock that every request needs."""
        with self._guard:
            lines, self._waiting = self._waiting, []
        if not lines:
            return
        try:
            with contextlib.closing(sqlite3.connect(self._store.path, timeout=PATIENCE,
                                                    isolation_level=None)) as db:
                db.execute("BEGIN IMMEDIATE")
                db.executemany("INSERT INTO reads (at, job, agent, what, first, last, client) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)", lines)
                db.execute("COMMIT")
        except BaseException:
            with self._guard:
                self._waiting[:0] = lines
            raise

    def forget(self) -> None:
        """Remove the lines that are older than `KEEP_DAYS` days."""
        oldest = (self._store.clock() - KEEP_DAYS * 24 * 3600,)
        if self._rows("SELECT 1 FROM reads WHERE at < ? LIMIT 1", oldest):
            with self._store.transaction() as db:
                db.execute("DELETE FROM reads WHERE at < ?", oldest)

    def clear(self, job: str, way: str) -> int:
        """Remove every line of a job, also those that wait, and return how many there were. This
        leaves a line in the record of changes, whose way is `way`, where there was one."""
        with self._guard:
            kept = [line for line in self._waiting if line[1] != job]
            number, self._waiting = len(self._waiting) - len(kept), kept
        with self._store.transaction() as db:
            number += db.execute("DELETE FROM reads WHERE job = ?", (job,)).rowcount
            if number:
                changes.made(db, self._store.clock(), way, "reads_cleared", job, str(number))
        return number

    def _rows(self, query: str, values: tuple) -> list[sqlite3.Row]:
        return self._store._all(query, values)

    def asked(self, job: str, edges: list[int], of: tuple[float, float] | None = None) -> dict:
        """What the agents of a job have read between the moments `edges`, which are 2 or more whole
        seconds since 1970, each later than the one before. Two neighbors are the edges of one day.
        With `of`, two moments, there is only what was read of the time between these.

        `since` is when the oldest line of the job was left, None where there is none. `agents` has
        what each agent read in all of it, the one that read the most first, as its number of
        `reads` and as a sentence, `said`. `days` has those days that have a line, the newest first,
        each with `from` and `to`, with `agents` for that day alone, and with `lines`, the newest
        first. There are `MOST` lines in all at the most, and `left_out` is how many the day has
        beside them.

        A line stands for reads that are equal and follow each other, and for pictures or notes that
        do: `times` is their number and `at` when the last of them was given. `said` is its sentence
        with `{}` in the place of the time, whose `form` says how it is written (`Kind`): from
        `first` to `last`. The `first` of a meeting is when it began."""
        [[since]] = self._rows("SELECT MIN(at) FROM reads WHERE job = ?", (job,))
        rows = self._rows("SELECT at, agent, what, first, last, client FROM reads "
                          "WHERE job = ? AND at >= ? AND at < ? "
                          f"{'' if of is None else f'AND {_OF} '}ORDER BY at DESC, number DESC",
                          (job, edges[0], edges[-1], *(() if of is None else _ends(*of))))
        days, room = [], MOST
        for day, found in groupby(rows, lambda row: bisect.bisect_right(edges, row["at"])):
            held, lines = list(found), []
            for row in held:
                if not lines or not _joins(lines[-1], row):
                    lines.append(_line(row))
            days.append({"from": edges[day - 1], "to": edges[day], "agents": _summed(held),
                         "lines": [_told(self._begun(line)) for line in lines[:room]],
                         "left_out": max(0, len(lines) - room)})
            room = max(0, room - len(lines))
        return {"since": since, "agents": _summed(rows), "days": days}

    def _begun(self, line: dict) -> dict:
        """A line as it is, and that of a meeting with the moment at which the meeting began, by
        which every list has it. Its row has the start of the recordings: an agent is given what was
        said in all of them, and that is found again by its time."""
        if line["what"] != "said":
            return line
        return {**line, "first": self._store._began(line["client"], line["first"])}

    def of(self, job: str, first: float, last: float) -> dict:
        """How often something was read out of this time, `reads`, the names of the `agents` that
        did so, and how many `searches` there were over days that hold some of it."""
        def who(words: tuple[str, ...]) -> list[str]:
            return [row["agent"] for row in self._rows(
                f"SELECT agent FROM reads WHERE job = ? AND {_OF} "
                f"AND what IN ({', '.join('?' * len(words))})", (job, *_ends(first, last), *words))]

        read = who(READINGS)
        return {"reads": len(read), "searches": len(who(SEARCHES)), "agents": sorted(set(read))}

    def look(self) -> None:
        """Write what waits. A failure is said in the log, once until a line was written again."""
        try:
            self.write()
            self._failing = False
        except Exception as error:
            if not self._failing:
                log.warning("what agents have read could not be written down: %s", error)
            self._failing = True

    def run(self, stop: threading.Event, soon: float = SOON, every: float = EVERY) -> None:
        """Until `stop` is set, look every `soon` seconds for lines that wait, and every `every`
        seconds for those that are too old. What is left after that is written by `look`."""
        due = time.monotonic()
        while not stop.wait(soon):
            self.look()
            if time.monotonic() >= due:
                due = time.monotonic() + every
                try:
                    self.forget()
                except Exception:
                    log.exception("removing old lines of what agents have read failed; the next "
                                  "look tries again")


def _ends(first: float, last: float) -> tuple[float, float, float]:
    """The values for `_OF`, for the time from `first` to `last`."""
    return last, first, first


def start(kept: Reads, stop: threading.Event, soon: float = SOON) -> threading.Thread:
    """Run `Reads.run` in a thread of its own. Returns the thread, which ends soon after `stop` is
    set and which the caller joins before it closes the records."""
    thread = threading.Thread(target=kept.run, args=(stop, soon), name="jobos-reads", daemon=True)
    thread.start()
    return thread
