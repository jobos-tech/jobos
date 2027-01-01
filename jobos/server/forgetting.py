"""What the replies to colleagues rest on, and how their words go.

An agent drafts a reply (`jobos.server.tasks`) from what was said in a meeting, what stood on a
screen, what a note or a statement says and what was written in the chat. A row of `draft_sources`
is one such thing: the place, and the words that stand there. The reply repeats them, so whoever
deletes the place has to find the reply.

The table takes no row by which that could not be done. A meeting and a screen have their computer
and their time, a note and a statement have their identifier, and there is no other kind: a
deletion would pass over one that it does not know.

What goes are the words: those of the reply, what it rests on, what the person said when they sent
it back, what was said of its task, what the turns of an agent that worked the task have
(`jobos.server.autopilot`), and what its workstream is called, with the last task of that
(`jobos.server.workstreams`). A later round of the drafts of a task goes with an earlier
one, because it was written from that one and can hold its words without naming what they rest on.
So do the tasks that an agent made of what was left over of one (`jobos.server.left_over`).
That there was a reply stays, with how and when it was sent. The task stays, and so does the
message of the colleague. A task whose reply awaited the person is the person's then.

A promise on the list (`jobos.server.promises`) has its words from its statement alone. Where that
goes, the line is closed, and what was said of the promise goes, with the reply to the message that
it is part of: whoever wrote that one had read it.

A reply that names nothing can have been written from what the agent had read, and nobody can tell.
The same holds for what an agent said of a task without naming anything. Whoever deletes is told how
many of both there are.

The same goes at the person's word (`forget`), and by itself `KEEP_DAYS` days after the task was
closed (`age`).
"""

from __future__ import annotations

import math
import sqlite3
from operator import itemgetter
from typing import Any, Callable, Iterable

from jobos import ring
from jobos.server import (autopilot, changes, left_over, promises, statements, taking,
                          workstreams)
from jobos.server.refused import Refused

# Times are seconds since 1970. `at` and `until` are those of the words in a meeting
# (`statements.Place`), and of a screen `at` is the moment of the picture that was read. `earliest`
# is the beginning of a meeting whose transcript was made as a whole: its times run late, and the
# words were said at some moment from then on (`jobos.server.statements`). `title` is that of the
# window. The title of a note is looked up by its identifier, so that it is in one place alone.
# Round -1 has what earlier words rest on that are shown elsewhere than with the task (`WORKED`).
TABLES = """
CREATE TABLE IF NOT EXISTS draft_sources (
    task      INTEGER NOT NULL REFERENCES tasks(id),
    round     INTEGER NOT NULL,             -- of its drafts, 0 for what is missing or to be done
    number    INTEGER NOT NULL,             -- 1, 2, 3, as they are shown
    job       TEXT NOT NULL,
    kind      TEXT NOT NULL,                -- chat, meeting, screen, note, statement
    client    TEXT REFERENCES clients(id),  -- of a meeting and a screen
    at        REAL,
    until     REAL,
    earliest  REAL,
    side      TEXT,                         -- of a meeting: me or them
    title     TEXT,                         -- of a screen
    note      TEXT,
    statement TEXT,
    message   TEXT,
    quote     TEXT NOT NULL,                -- the passage in the words of the place itself
    PRIMARY KEY (task, round, number),
    CHECK (CASE kind
        WHEN 'chat' THEN 1
        WHEN 'meeting' THEN client IS NOT NULL AND at IS NOT NULL AND until IS NOT NULL
        WHEN 'screen' THEN client IS NOT NULL AND at IS NOT NULL
        WHEN 'note' THEN note IS NOT NULL
        WHEN 'statement' THEN statement IS NOT NULL
        ELSE 0 END)
);
"""

KEEP_DAYS = 90
"""How many days after its task was closed the words of a reply go by themselves."""

_TURNS = f"EXISTS (SELECT 1 FROM autopilot_turns u WHERE u.task = t.id AND ({autopilot.HELD}))"
"""Whether a turn of an agent at the task `t` has words of it."""

PLACED = f"{_TURNS} OR {workstreams.HELD}"
"""The same, or whether it has a place that was given to it with words. What an agent left over of
another task has one from the beginning."""

WORKED = f"{PLACED} OR {taking.HELD}"
"""The same, or whether it has a reason in words why an agent could do it or not. The next result of
the task writes over none of this, but for the reason, which a look says anew. So what it rests on
stays as well (`drafts._rest`)."""

_SAID = f"what || missing || to_do || note != '' OR {WORKED}"
"""Whether something was said of a task in words. An agent alone fills the first three
(`jobos.server.tasks`). The note can also be the person's, from when they closed the task, and
nothing in the records tells whose it is. What a turn of an agent has is the agent's, and what the
person said to it. Whether an agent could do the task is what a look said of it."""

SETTLE_SECONDS = 2
"""How long a request waits for another program that is reading the records, whose log cannot be
emptied meanwhile. What went can be read there until then, and `Store.unsettled` says so."""

NAMED = """
CREATE TRIGGER IF NOT EXISTS deletions_name_replies BEFORE INSERT ON deletions
WHEN NEW.replies IS NULL BEGIN
    SELECT RAISE(ABORT, 'this deletion does not say what it did with the replies');
END
"""
"""Ends every deletion that does not say how many replies lost their words, as `statements.NAMED`
does for the statements: a server that was started before there was the table would leave them."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open, and the trigger on its deletions.
    Safe to run again."""
    # The trigger is no part of `TABLES`, because it has a semicolon within.
    for statement in (*filter(None, map(str.strip, TABLES.split(";"))), NAMED):
        connection.execute(statement)


def _taken(db: sqlite3.Connection, rows: list[dict]) -> Callable[[Any], bool]:
    """What tells whether the words of a source go with the recordings `rows`, the oldest first."""
    lost = {"meeting": statements.losing(db, rows, ring.AUDIO),
            "screen": statements.losing(db, rows, ring.VIDEO)}

    def taken(source: Any) -> bool:
        if source["kind"] not in lost:
            return False
        until = source["at"] if source["until"] is None else source["until"]
        return lost[source["kind"]](
            *statements.around(source["client"], source["at"], until, source["earliest"]))

    return taken


def newest(db: sqlite3.Connection, job: str) -> int:
    """The number of the newest deletion of a job, 0 where there is none: what `gone` is given.
    Ask for it before the sources of a reply are looked up."""
    return db.execute("SELECT COALESCE(MAX(number), 0) FROM deletions WHERE job = ?",
                      (job,)).fetchone()[0]


def gone(db: sqlite3.Connection, job: str, sources: Iterable[dict], since: int) -> int | None:
    """The `number` of the first of these sources that went after they were looked up, None where
    all of them are there. `since` is what `newest` gave before that.

    The transaction that writes a reply asks for it. Files are read to look a quote up, so that is
    done before, and a deletion can be carried out in between. That one finds no reply whose words
    it could take out, and no later one would find this reply either.
    """
    # The end of a recording went with its row, so each counts to the last moment that it can have.
    rows = [{"client": client, "name": name, "track": track, "start": start, "ended": None}
            for client, name in db.execute(
                "SELECT client, name FROM deleted WHERE deletion IN "
                "(SELECT number FROM deletions WHERE job = ? AND number > ?)", (job, since))
            for track, start in [ring.parse_name(name)]]
    taken = _taken(db, sorted(rows, key=itemgetter("start")))
    for source in sources:
        # Each of these two can also be removed by itself, which is no deletion.
        table = {"note": "notes", "statement": "statements"}.get(source["kind"])
        if taken(source) or table and db.execute(
                f"SELECT 1 FROM {table} WHERE job = ? AND id = ?",
                (job, source[source["kind"]])).fetchone() is None:
            return source["number"]
    return None


def gone_with(db: sqlite3.Connection, job: str, rows: list[dict], stated: Iterable[str],
              noted: Iterable[str]) -> dict:
    """What loses its words when the recordings `rows` of a job, the oldest first, go, and the
    statements and the notes with these identifiers.

    `lines` are the promises among the tasks whose statement goes, which `take_out` closes, and
    `promises` those of them that are on the list until then.
    `rounds` has for each task the first round of its drafts that goes. All of them go with
    something on which round 0 rests: what is missing or to be done can have been said before any
    of the drafts. `replies` is how many go, and `each` has the task and the round of every one. The
    drafts of one round are one reply, of which the person sends one. `of` has the numbers of their
    tasks, and `tasks` those of the tasks that have no such reply and lose what was said of them.
    These tasks stay, so none of the `lines` is among them. `unnamed` is how many replies name
    nothing that they rest on, and stay. `unnamed_tasks` is of how many tasks the same holds for
    what was said of them, where no reply to them has words.
    """
    taken, removed = _taken(db, rows), {"statement": set(stated), "note": set(noted)}
    first: dict[int, int] = {}
    for source in db.execute("SELECT * FROM draft_sources WHERE job = ?", (job,)):
        kind, task = source["kind"], source["task"]
        if taken(source) or kind in removed and source[kind] in removed[kind]:
            first[task] = min(first.get(task, source["round"]), source["round"])
    first |= _leading(db, job, first)
    lines = promises.lines_of(db, job, removed["statement"])
    first |= {task: 0 for task in (*lines, *_leading(db, job, lines)) if _has_words(db, task)}
    first |= dict.fromkeys(left_over.made_of(db, job, first), 0)
    found = _counted(db, job, first)
    return {**found, "tasks": [task for task in found["tasks"] if task not in lines],
            "lines": list(lines), "promises": promises.on_the_list(db, lines)}


def _has_words(db: sqlite3.Connection, task: int) -> bool:
    """Whether something was said of a task, or a reply to it has its words. Of a promise the name
    of somebody for whom the person waits is such a thing. A message can go on waiting."""
    return db.execute(f"SELECT ({_SAID}) OR source = ?1 AND whom != '' OR EXISTS (SELECT 1 "
                      "FROM drafts d WHERE d.task = t.id AND gone_at IS NULL) FROM tasks t "
                      "WHERE id = ?2", (promises.SOURCE, task)).fetchone()[0]


def _leading(db: sqlite3.Connection, job: str, tasks: Iterable[int]) -> dict[int, int]:
    """The tasks of which these are a part, each with round 0. The one reply that answers several
    messages is that of the task that leads them. It was written by somebody who had the earlier
    replies to each of them before them."""
    return {row["part_of"]: 0 for row in db.execute(
                "SELECT id, part_of FROM tasks WHERE job = ? AND part_of IS NOT NULL", (job,))
            if row["id"] in tasks}


def _counted(db: sqlite3.Connection, job: str, first: dict[int, int]) -> dict:
    """What `gone_with` answers where of each of the tasks in `first` the drafts go from that round
    on."""
    each: list[tuple[int, int]] = []
    kept: set[int] = set()                      # the tasks with a reply that stays
    unnamed = unnamed_tasks = 0
    for draft in db.execute(
            "SELECT task, round, EXISTS (SELECT 1 FROM draft_sources s WHERE s.task = d.task "
            "AND s.round = d.round) AS named FROM drafts d WHERE job = ? AND gone_at IS NULL "
            "GROUP BY task, round", (job,)):
        if draft["round"] >= first.get(draft["task"], math.inf):
            each.append((draft["task"], draft["round"]))
        else:
            kept.add(draft["task"])
            unnamed += not draft["named"]
    of, tasks = {task for task, _ in each}, []
    for task in db.execute(
            "SELECT id, part_of, EXISTS (SELECT 1 FROM draft_sources s WHERE s.task = t.id "
            f"AND s.round = 0) AS named FROM tasks t WHERE job = ? AND ({_SAID} OR named) "
            "ORDER BY id", (job,)):
        # What was said of a task goes with what was said of the one that leads it (`take_out`).
        if task["id"] in first or task["part_of"] in first:
            if task["id"] not in of:
                tasks.append(task["id"])
        elif not task["named"] and task["id"] not in kept:
            unnamed_tasks += 1
    return {"rounds": first, "replies": len(each), "each": each, "of": sorted(of), "tasks": tasks,
            "unnamed": unnamed, "unnamed_tasks": unnamed_tasks}


def take_out(store: Any, db: sqlite3.Connection, gone: dict, at: float, lost: bool = True) -> None:
    """Take the words out that `gone_with` found, in the transaction that takes out what they rest
    on. `at` is the moment, and `lost` whether the tasks are to say that a deletion took them.
    Nothing of them can be read in the files of the records then, once their log is emptied
    (`Store.settle`)."""
    for line in gone.get("lines", ()):
        promises.close(store.tasks, db, line, at)
    for task, first in gone["rounds"].items():
        db.execute("UPDATE drafts SET text = '', label = '', loose = '[]', back = '', gone_at = ?3 "
                   "WHERE task = ?1 AND round >= ?2 AND gone_at IS NULL", (task, first, at))
        db.execute("DELETE FROM draft_sources WHERE task = ?1 AND round >= ?2 OR round <= 0 "
                   "AND task IN (SELECT id FROM tasks WHERE id = ?1 OR part_of = ?1)",
                   (task, first))
        # A look or a turn that is at work was given these words, and could store them once more.
        [state] = db.execute("SELECT state FROM tasks WHERE id = ?", (task,)).fetchone()
        at_work = store.looks.moved(db, task, at)
        if store.autopilot.moved(db, task, at) or at_work or state == "ready":
            store.tasks.put(db, task, "yours", at)
        store.autopilot.forget(db, task, at)
        store.workstreams.forget(db, task, at)
        store.left_over.forget(db, task)
        store.taking.forget(db, task)
        # A task that was off the list can come back to where it stood (`was`), and there is no
        # reply any more that could await the person there.
        db.execute("UPDATE tasks SET what = '', missing = '', to_do = '', deadline = NULL, "
                   "note = '', whom = CASE state WHEN 'waiting' THEN whom ELSE '' END, "
                   "was = CASE was WHEN 'ready' THEN 'yours' ELSE was END, "
                   "lost_at = COALESCE(?2, lost_at) WHERE id = ?1 OR part_of = ?1",
                   (task, at if lost else None))
    if gone["rounds"]:
        # The tables refer to each other, and each is empty for a moment.
        db.execute("PRAGMA defer_foreign_keys = ON")
        statements.write_anew(db, ("tasks", "drafts", "draft_sources", "autopilot_turns",
                                   "autopilot_chats", "workstreams", "workstream_moves",
                                   "autopilot_tasks"))


def removed(store: Any, db: sqlite3.Connection, job: str, stated: Iterable[str] = (),
            noted: Iterable[str] = ()) -> dict:
    """Take the words out of the replies that rest on statements or notes which a person removes by
    themselves, in the transaction that removes them. -> `replies`, `of` and `tasks`, as
    `gone_with` gives them, each where there are some. What was prepared for a meeting and quotes
    one of them goes as well, and `prepared` has the titles of it."""
    stated, noted = tuple(stated), tuple(noted)
    prepared = store.preparations.removed(db, job, *stated, *noted)
    gone = gone_with(db, job, [], stated, noted)
    take_out(store, db, gone, store.clock())
    gone["prepared"] = prepared
    return {key: gone[key] for key in ("replies", "of", "tasks", "prepared") if gone[key]}


def forget_words(store: Any, job: str, task: int | None, now: float, way: str) -> dict:
    """Take the words out of the replies to one task and what was said of it, or with None of every
    task of the job, because the person wants it. What names nothing it rests on goes as well.

    -> `replies`, `of` and `tasks`, as `gone_with` gives them. Each of the two that has something
    leaves a line in the record of what was changed. `way` is the way by which it was asked for, as
    that record names it (`jobos.server.changes`)."""
    with store.transaction() as db:
        every = [number for number, in db.execute("SELECT id FROM tasks WHERE job = ?", (job,))]
        if task is None:
            gone = _counted(db, job, dict.fromkeys(every, 0))
            gone["rounds"] = dict.fromkeys((*gone["of"], *gone["tasks"]), 0)
        elif task in every:
            gone = _counted(db, job, {task: 0, **_leading(db, job, [task])})
        else:
            raise Refused(404, "no_task", f"the job {job} has no task {task}")
        lost = {"drafts_forgotten": gone["replies"], "said_forgotten": len(gone["tasks"])}
        if any(lost.values()):
            take_out(store, db, gone, now, lost=False)
        for what, count in lost.items():
            if count:
                changes.made(db, now, way, what, job, str(count))
    if any(lost.values()):
        store.settle(SETTLE_SECONDS)
    return {key: gone[key] for key in ("replies", "of", "tasks")}


def age(store: Any, now: float) -> int:
    """Take the words out of the replies, and what was said of their tasks, where the task was
    closed `KEEP_DAYS` days ago or longer, in every job. -> how many replies."""
    with store.transaction() as db:
        due: dict[str, dict[int, int]] = {}
        for task, job in db.execute(
                "SELECT id, job FROM tasks t WHERE state = 'closed' AND closed_at <= ? AND "
                "(what || missing || to_do || note || whom != '' OR deadline IS NOT NULL "
                "OR EXISTS (SELECT 1 FROM drafts d WHERE d.task = t.id AND gone_at IS NULL) "
                f"OR EXISTS (SELECT 1 FROM draft_sources s WHERE s.task = t.id) OR {WORKED})",
                (now - KEEP_DAYS * 24 * 3600,)):
            due.setdefault(job, {})[task] = 0
        # A task that leads one of them can still be open, and keeps its reply.
        found = [_counted(db, job, first) for job, first in due.items()]
        for gone in found:
            take_out(store, db, gone, now, lost=False)
    if found:
        store.settle(SETTLE_SECONDS)
    return sum(gone["replies"] for gone in found)
