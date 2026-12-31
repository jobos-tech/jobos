"""What an agent left over of a task, as tasks of their own.

An outcome says in `left` what is left over (`jobos.server.autopilot`). Nobody reads a report twice,
so each of these lines becomes a task (`jobos.server.chores`). It is the person's until they hand it
over, and it is worked where the task was of which it is left over, by the chat that knows it.

A line can have the time at which the agent looks again. It is worked then without being asked for
(`jobos.server.later`), but no more than `TIMES` times in a row: what comes after that is the
person's, who is asked whether the agent should. Each word of theirs begins the count anew, a
hand-over as well as an answer. An outcome can have several lines, so all that comes of one word is
counted together.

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


class LeftOver:
    """What is left over on one server. `store` is its records."""

    def __init__(self, store):
        self.store = store

    def file(self, pilot: autopilot.Autopilot, db: sqlite3.Connection, turn: sqlite3.Row,
             lines: list[tuple[str, later.Time | None]], now: float) -> None:
        """File what a turn left over: each line, with the time at which the agent looks again, or
        None."""
        job, of = turn["job"], turn["task"]
        since = db.execute("SELECT since FROM autopilot_left WHERE task = ?", (of,)).fetchone()[0] \
            if turn["way"] == autopilot.ITSELF else turn["id"]
        for words, at in lines:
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

    @staticmethod
    def forget(db: sqlite3.Connection, task: int) -> None:
        """Take out the words of a task that an agent left over."""
        db.execute("UPDATE tasks SET text = '' WHERE id = ? AND id IN (SELECT task "
                   "FROM autopilot_left)", (task,))
