"""What has waited for a day, named once more.

A reply that is ready and a question of the agent are told when they come (`jobos.server.telling`).
That can be in the middle of something else, and soon the message stands far up in its chat. So each
of them is named once more after it has waited for `WAITED`: once, and while the person is at their
computer (`Looks.is_there`). One message names all of them, each in a line that says since when it
waits. It repeats no reply, which is on the page.

This is for a job whose autopilot is on (`jobos.server.autopilot`). An agent that works by itself
stands still where nobody answers it. In every other job the messages are the ones that they were.

A day is counted from the first message too, which can have come later than the reply: an agent that
asks for nothing over a weekend brings it on Monday. What was named is kept by the number of the
reply or of the turn that asks (`TABLES`), so that another reply to the same task has a day of its
own. It is noted when the message is given out. One that could not be sent is not named again.
"""

from __future__ import annotations

import json
import sqlite3

WAITED = 24 * 3600.0
"""After how many seconds something is named once more."""

TABLES = """
CREATE TABLE IF NOT EXISTS told_again (
    what TEXT NOT NULL,                         -- reply or question
    id   INTEGER NOT NULL,                      -- of the draft, or of the turn that asks
    job  TEXT NOT NULL REFERENCES jobs(slug),
    task INTEGER NOT NULL REFERENCES tasks(id),
    at   REAL NOT NULL,
    PRIMARY KEY (what, id)
);
CREATE INDEX IF NOT EXISTS told_again_by_job ON told_again (job, at);
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def waits(store, job: str, now: float, first: float = 0.0) -> list[sqlite3.Row]:
    """What is to be named now, the one that has waited longest first: `what` it is, `reply` or
    `question`, its `id`, the `task`, `since` when it waits, and the words of the `question`. What
    has waited since before the moment `first` is left out."""
    from jobos.server import telling        # which rests on the records

    if not store.autopilot.is_on(job) or not store.looks.is_there(job, now):
        return []
    # Of these a message went within the day, or it is still to go.
    told = {task for look in store._all(
        "SELECT tasks FROM looks WHERE job = ? AND (told_at > ? OR told IS NULL "
        "AND how = 'stored' AND ended > ?)", (job, now - WAITED, now - telling.KEPT))
        for task in json.loads(look["tasks"])}
    return [one for one in store._all(
        "SELECT * FROM (SELECT 'reply' AS what, MAX(id) AS id, task, MIN(created_at) AS since, "
        "'' AS question FROM drafts WHERE job = ?1 AND state = 'ready' GROUP BY task "
        "UNION ALL SELECT 'question', u.id, u.task, u.over_at, u.question FROM autopilot_turns u "
        "JOIN tasks t ON t.id = u.task WHERE u.job = ?1 AND t.state = 'yours' "
        "AND u.how = 'needs' AND u.settled_at IS NULL AND COALESCE(u.told_at, 0) <= ?2) w "
        "WHERE since <= ?2 "
        "AND NOT EXISTS (SELECT 1 FROM told_again WHERE what = w.what AND id = w.id) "
        "AND since >= ?3 ORDER BY since, task", (job, now - WAITED, first))
        if one["task"] not in told]


def due(store, job: str, now: float, first: float = 0.0) -> dict | None:
    """The message that names what is to be named now, as `telling.due` gives one, or None. Under
    `again` it has what it names, for `note`. `first` is as in `waits`."""
    from jobos.server import clock, rests, telling      # which rest on the records

    found = waits(store, job, now, first)
    if not found:
        return None
    by, many = clock.of(store, job), len(found) > 1
    lines = [f"{job}: " + (f"{len(found)} tasks still wait for you." if many else
                           "one task still waits for you.")]
    for one in found[:telling.LISTED]:
        [task] = rests.listed(store, job, [store.tasks.task(job, one["task"])], 2 * telling.FIRST)
        name = telling._line(task["author"], telling.LINE)
        since = telling._when(one["since"], by, now)
        lines.append(" ".join((
            f"{one['task']}  {name}:" if name else f"{one['task']} ",
            telling._sentence(task["what"]) if task["what"] else
            telling._quoted(task["text"], telling.FIRST),
            f"The reply is ready since {since}." if one["what"] == "reply" else
            f"Your agent asks since {since}: {telling._sentence(one['question'])}")))
    if len(found) > telling.LISTED:
        lines.append(f"and {len(found) - telling.LISTED} more")
    lines.append(f"The page of JobOS has {'them' if many else 'it'} under Tasks.")
    return {"looks": [], "again": found, **telling.in_pieces(job, [lines])}


def note(db: sqlite3.Connection, job: str, found: list[sqlite3.Row], now: float) -> None:
    """Note that these were named, as `waits` gave them, in the transaction that gives them out."""
    db.executemany("INSERT INTO told_again (what, id, job, task, at) VALUES (?, ?, ?, ?, ?)",
                   [(one["what"], one["id"], job, one["task"], now) for one in found])


def named_since(store, job: str, moment: float) -> list[int] | None:
    """The tasks that were named last, where that was after this moment, those of them that are on
    the list by themselves still. None where nothing was named after it."""
    last = store._one("SELECT MAX(at) AS at FROM told_again WHERE job = ? AND at > ?",
                      (job, moment))["at"]
    return None if last is None else [row["task"] for row in store._all(
        "SELECT a.task FROM told_again a JOIN tasks t ON t.id = a.task WHERE a.job = ? "
        "AND a.at = ? AND t.part_of IS NULL AND t.state NOT IN ('aside', 'closed') "
        "ORDER BY a.task", (job, last))]
