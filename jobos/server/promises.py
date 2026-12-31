"""What the person promised, on the list of what they were asked.

Somebody says in a meeting "I'll send you the crew list by Friday", and an agent notes it as a
statement of the job (`jobos.server.statements`). That is owed as much as the answer to a message
is. So a statement of one of the `KINDS` that is the person's own has a line among the tasks
(`jobos.server.tasks`), which is theirs from the start and stays until they say that it is done.

The row of such a task has `SOURCE` in the place of an application, the identifier of the statement
in the place of a message, and no conversation. It holds no word of the statement: whoever reads the
task reads the words from there (`of`). So a correction shows on the list at once, and what a
deletion takes out of the memory is gone from the list as well.

The line goes with its statement (`follow`), in the transaction that changes it. It closes as
`NO_PROMISE` where the statement was withdrawn or removed, where it is somebody else's by now or is
neither a commitment nor an action, and is open again once that is taken back. One that the person
has closed stays closed. What they do with the line changes nothing in the memory: that they
promised it stays true.

A promise and a message can be about the same thing. The message leads then, because it has the
chat, and the promise is part of its task. It goes where that one goes, but for this: what the
person writes in the chat and what an agent finds by itself is no word on the promise. Where such a
thing takes the message off the list, the promise is a line of its own again (`Tasks.put`).

What was written before there were such lines has none, whatever is done with it later. The records
say from when on there are (`SINCE`): whoever opens the list after an update would otherwise find
what they promised in half a year.
"""

from __future__ import annotations

import functools
import sqlite3
from typing import Any, Callable, Iterable

from jobos.server.notes import compared

SOURCE = "memory"
"""The source of a task that is a promise. No reader delivers from it."""

KINDS = ("commitment", "action")
"""The kinds of statements by which the person promised something, where they are the person's."""

ME = "me"
"""Whose a statement of the person's own is, in the word of the statements."""

NO_PROMISE = "no_promise"
"""Why the line of a statement is closed that is no promise of the person any more."""

SINCE = "promises_since"
"""Where the records keep from which moment on a promise has a line (`meta`). A file that was made
with such lines has none, and every promise in it has one."""

_STATEMENT = (
    "s.id AS statement, s.text, s.quote, s.kind, s.whose, s.source, s.writer, s.at, s.client, "
    "s.side, s.day, s.accepted, s.withdrawn, (SELECT g.start FROM meetings g WHERE g.job = s.job "
    'AND g.client = s.client AND g.start <= s.at AND g."end" > s.at) AS began, '
    "(SELECT n.title FROM notes n WHERE n.job = s.job AND n.id = s.note) AS title")
"""What is read of the statement of a promise."""

BY_MESSAGE = f"CASE t.source WHEN '{SOURCE}' THEN '' ELSE t.message END"
"""By what tasks `t` stand in the order in which their messages were sent. The identifier of a
statement says nothing of that, and of promises the number decides."""


def is_one(task: Any) -> bool:
    """Whether a task is a promise and no message."""
    return task["source"] == SOURCE


def _owed(kind: str, whose: str, withdrawn: float | None) -> bool:
    return kind in KINDS and compared(whose) == ME and withdrawn is None


def of(ask: Callable, job: str, task: int | None = None,
       told: Callable[[str, int], int] = lambda client, start: start) -> dict[int, dict]:
    """The statements of the promises of a job, each by the number of its task. The task of a
    message has that of the first promise that is part of it. With `task` it is what is said of
    that one alone. `ask` answers a query with its rows. Where the job has no promise it is asked
    nothing else. `told` says when a meeting began, as it is told, that the records know by this
    pairing and this start."""
    if not ask("SELECT 1 FROM tasks WHERE job = ? AND source = ? LIMIT 1", (job, SOURCE)):
        return {}
    only, values = ("", ()) if task is None else ("AND ?3 IN (t.id, t.part_of) ", (task,))
    found: dict[int, dict] = {}
    began = functools.cache(told)
    for row in ask(f"SELECT t.id AS task, t.part_of, {_STATEMENT} FROM tasks t JOIN statements s "
                   "ON s.job = t.job AND s.id = t.message WHERE t.job = ?1 AND t.source = ?2 "
                   f"{only}ORDER BY t.id", (job, SOURCE, *values)):
        row = {**row, "began": None if row["began"] is None else
               began(row["client"], row["began"])}
        found[row["task"]] = row
        if row["part_of"] is not None:
            found.setdefault(row["part_of"], row)
    return found


def stands(task: Any) -> bool:
    """Whether a promise, as `Tasks` reads it, is one of the person still. One that is not is on no
    list, whoever wants to bring it back."""
    said = task["promised"]
    return said is not None and _owed(said["kind"], said["whose"], said["withdrawn"])


def order(task: Any) -> tuple:
    """By which of several tasks that are one thing the first one leads: a message before what has
    no chat, the older message before the newer one, a task that JobOS filed itself before a
    promise, and of two promises the one that was noted first."""
    return (is_one(task), not task["conversation"], "" if is_one(task) else task["message"],
            task["id"])


def no_message(task: Any) -> str:
    """The sentence that refuses what is done with a message alone."""
    return (f"Task {task['id']} is something that the person promised, and no message to which a "
            "reply could be sent.")


def told(said: Any | None, whole: bool = False) -> dict | None:
    """What a task has under `promised`: the promise that it is, or that is part of the task of a
    message, whose statement `of` has read. None where the statement is gone.

    It has the `statement` by its identifier, its `standing`, `accepted` or `unread`, and its
    `writer`; its `source`, `meeting`, `document` or `day`; `at` which moment it was said, on which
    `client` and `side`, and when that meeting `began`, or None where there is no meeting any more;
    the `title` of the document, and the `day` from which it holds, which is not one by which it is
    due. With `whole` it also has its `text` and its `quote`.
    """
    if said is None:
        return None
    found = {"statement": said["statement"],
             "standing": "unread" if said["accepted"] is None else "accepted",
             **{key: said[key] for key in (
                 "writer", "source", "at", "client", "side", "began", "title", "day")}}
    return found | ({key: said[key] for key in ("text", "quote")} if whole else {})


def where(said: Any, written: Callable[[float], str]) -> str:
    """Where a promise comes from: the meeting by when it began, or by when the words were said
    where there is no meeting any more, the document by its title, or the day for which it was
    noted. `said` is what `told` gives, and `written` writes a moment."""
    if said["source"] == "document":
        return f"document {said['title']}" if said["title"] else "document that is gone"
    if said["source"] == "day":
        return f"noted for {said['day']}"
    return f"meeting of {written(said['at'] if said['began'] is None else said['began'])}"


def follow(tasks: Any, db: sqlite3.Connection, job: str, identifier: str, at: float) -> None:
    """Bring the line of a statement to what the statement is now, in the transaction that has
    written or changed it. `tasks` is the `Tasks` of the records. A change of something that does
    not matter here leaves the line as it is. Where a statement is removed, the line is closed by
    `jobos.server.forgetting`, with the words that go."""
    one = db.execute("SELECT * FROM statements WHERE job = ? AND id = ?",
                     (job, identifier)).fetchone()
    line = db.execute("SELECT * FROM tasks WHERE job = ? AND source = ? AND message = ?",
                      (job, SOURCE, identifier)).fetchone()
    owed = _owed(one["kind"], one["whose"], one["withdrawn"])
    if line is None:
        if owed and one["recorded"] >= _since(db):
            db.execute("INSERT INTO tasks (job, source, conversation, message, version, author, "
                       "text, quote, files, images, state, filed_at) "
                       "VALUES (?, ?, '', ?, 1, '', '', '', '[]', 0, 'yours', ?)",
                       (job, SOURCE, identifier, at))
    elif not owed:
        close(tasks, db, line["id"], at)
    elif line["why"] == NO_PROMISE:
        tasks.put(db, line["id"], "yours", at)


def close(tasks: Any, db: sqlite3.Connection, line: int, at: float) -> None:
    """Close the line of a statement that is no promise of the person any more. One that is closed
    already keeps its word, and is part of nothing from now on: the task of the message that it was
    closed with can be opened again, and takes along what is part of it."""
    if db.execute("UPDATE tasks SET part_of = NULL WHERE id = ? AND state = 'closed'",
                  (line,)).rowcount == 0:
        tasks.put(db, line, "closed", at, why=NO_PROMISE)


def _since(db: sqlite3.Connection) -> float:
    row = db.execute("SELECT value FROM meta WHERE key = ?", (SINCE,)).fetchone()
    return float(row[0]) if row else 0.0


def on_the_list(db: sqlite3.Connection, lines: Iterable[int]) -> list[int]:
    """Those of these lines that are not closed, in the order of their numbers."""
    return [line for line in sorted(lines) if db.execute(
        "SELECT state != 'closed' FROM tasks WHERE id = ?", (line,)).fetchone()[0]]


def lines_of(db: sqlite3.Connection, job: str, statements: Iterable[str]) -> dict[int, str]:
    """The lines that these statements have, by the numbers of their tasks."""
    found = set(statements)
    return {task: statement for task, statement in db.execute(
        "SELECT id, message FROM tasks WHERE job = ? AND source = ?", (job, SOURCE))
        if statement in found}
