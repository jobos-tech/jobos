"""What an agent left over of a task, as tasks of their own.

An outcome says in `left` what is left over (`jobos.server.autopilot`). Nobody reads a report twice,
so each of these lines becomes a task (`jobos.server.chores`). It is the person's until they hand it
over, and it is worked where the task was of which it is left over, by the chat that knows it.

A line can have the time at which the agent looks again. It is worked then without being asked for
(`jobos.server.later`), but no more than `TIMES` times in a row: what comes after that is the
person's, who is asked whether the agent should. Each word of theirs begins the count anew, a
hand-over as well as an answer. An outcome can have several lines, so all that comes of one word is
counted together.

**An agent names again what is still left over** when somebody asks about the task once more. A line
with the words of an earlier one of the same task becomes no second task, also where the person has
closed the first. One with a time is the plan to look again, which comes back on purpose with the
same words. While the earlier look still waits, it gets the new time, because the agent has just
said to somebody when it looks. A time that the person gave to it stays.

The words are the agent's, made of what the task had. So they go with a deletion that takes those of
the task (`made_of`). They also go as everything does that was said of a task, at the person's word
and some time after this one was closed (`jobos.server.forgetting`).
"""

from __future__ import annotations

import sqlite3
from typing import Iterable

from jobos.server import autopilot, chores, later

TIMES = 3
"""How often in a row an agent looks again by itself."""

TABLES = """
CREATE TABLE IF NOT EXISTS autopilot_left (
    task  INTEGER PRIMARY KEY REFERENCES tasks(id),
    job   TEXT NOT NULL REFERENCES jobs(slug),
    of    INTEGER NOT NULL REFERENCES tasks(id),            -- the task of which it is left over
    since INTEGER NOT NULL REFERENCES autopilot_turns(id),  -- the last word of the person before it
    given INTEGER NOT NULL                                  -- whether the agent took it by itself
);
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def made_of(db: sqlite3.Connection, job: str, tasks: Iterable[int]) -> set[int]:
    """The tasks that were left over of these, and of those again."""
    first = found = set(tasks)
    # Such a task is filed after the one of which it is left over, so it has a higher number.
    for of, task in db.execute("SELECT of, task FROM autopilot_left WHERE job = ? ORDER BY task",
                               (job,)):
        if of in found:
            found = found | {task}
    return found - first


def _compared(line: str) -> str:
    """A line as it is compared with another one: capitals and a full stop at its end do not count.
    Neither do runs of spaces, of which no line has any (`drafts._line`)."""
    return line.casefold().removesuffix(".").rstrip()


class LeftOver:
    """What is left over on one server. `store` is its records."""

    def __init__(self, store):
        self.store = store

    def file(self, pilot: autopilot.Autopilot, db: sqlite3.Connection, turn: sqlite3.Row,
             lines: list[tuple[str, later.Time | None]], now: float) -> None:
        """File what a turn left over: each line, with the time at which the agent looks again, or
        None. One that an earlier turn left over already is no other task."""
        job, of = turn["job"], turn["task"]
        since = db.execute("SELECT since FROM autopilot_left WHERE task = ?", (of,)).fetchone()[0] \
            if turn["way"] == autopilot.ITSELF else turn["id"]
        there, looks = self._earlier(db, job, of)
        for words, at in lines:
            same = _compared(words)
            look = next((one for one in looks if at is not None and one["words"] == same), None)
            if look is not None and look["who"] == later.AGENT:
                looks.remove(look)      # another line with these words is another look
                self.store.later.put(db, job, look["turn"], at, later.AGENT, now)
            if look is not None or at is None and same in there:
                continue
            [given] = db.execute("SELECT COUNT(*) FROM autopilot_left WHERE since = ? AND given",
                                 (since,)).fetchone()
            goes = at is not None and given < TIMES
            task = chores.file(db, job, f"Left over from task {of}", words, now)
            db.execute("INSERT INTO autopilot_left (task, job, of, since, given) "
                       "VALUES (?, ?, ?, ?, ?)", (task, job, of, since, goes))
            self.store.workstreams.goes_on(db, job, task, of, now)
            if goes:
                made = pilot._made(db, job, task, autopilot.ITSELF, "", now)
                self.store.later.put(db, job, made, at, later.AGENT, now)
                pilot.say(job, now, "handed_over", task, later._why(job, later.AGENT, at),
                          turn=made, db=db)
                continue
            pilot.say(job, now, "left_over", task, f"your agent left it over from task {of}", db=db)
            if at is not None:
                db.execute("UPDATE tasks SET to_do = ? WHERE id = ?",
                           (f"Say whether your agent is to look again on {later.said(at, job)}. It "
                            f"has done so {TIMES} times by itself.", task))

    def _earlier(self, db: sqlite3.Connection, job: str, of: int) -> tuple[set[str], list[dict]]:
        """What was left over so far of a task and of its parts: every line whose words are still
        there, as it is compared, and the looks that wait for their time, as `Later.told` has them,
        each with its `words`."""
        there = {row["id"]: _compared(row["text"]) for row in db.execute(
            "SELECT t.id, t.text FROM autopilot_left l JOIN tasks t ON t.id = l.task "
            f"WHERE l.of IN {autopilot.ITS} AND t.text != ''", (of,))}
        return set(there.values()), [{**one, "words": there[one["task"]]}
                                     for one in self.store.later.told(job) if one["task"] in there]

    @staticmethod
    def forget(db: sqlite3.Connection, task: int) -> None:
        """Take out the words of a task that an agent left over."""
        db.execute("UPDATE tasks SET text = '' WHERE id = ? AND id IN (SELECT task "
                   "FROM autopilot_left)", (task,))
