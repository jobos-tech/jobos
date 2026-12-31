"""Tasks that nobody wrote in a chat.

JobOS files some tasks itself: every run of what the person has repeated (`jobos.server.series`).
The row of such a task has `SOURCE` in the place of an application and no conversation. Its words
are those of the row, and in the place of an author stands what it comes from, such as "Every
weekday at 08:00 UTC", so that every list says that without knowing of these tasks. In the place of
the identifier of a message is the moment at which it was filed, in milliseconds, as those of the
messages are.

Such a task is the person's until it is handed to their agent, and never waits for a look at its
chat. Nobody asked for it, so what is done with the message of somebody is refused (`no_reply`), as
it is for what the person promised (`jobos.server.promises`).
"""

from __future__ import annotations

import sqlite3
from typing import Any

from jobos.server import promises

SOURCE = "jobos"
"""The source of a task that JobOS filed itself. No reader delivers from it."""


def is_one(task: Any) -> bool:
    """Whether JobOS filed a task itself, and nobody wrote it."""
    return task["source"] == SOURCE


def file(db: sqlite3.Connection, job: str, of: str, text: str, at: float) -> int:
    """File a task with these words. `of` is what it comes from. -> its number."""
    [last] = db.execute("SELECT COALESCE(MAX(CAST(message AS INTEGER)), 0) FROM tasks "
                        "WHERE job = ? AND source = ?", (job, SOURCE)).fetchone()
    return db.execute("INSERT INTO tasks (job, source, conversation, message, version, author, "
                      "text, quote, files, images, state, filed_at) "
                      "VALUES (?, ?, '', ?, 1, ?, ?, '', '[]', 0, 'yours', ?)",
                      (job, SOURCE, str(max(int(at * 1000), last + 1)), of, text, at)).lastrowid


def asked(task: Any) -> dict | None:
    """What `Tasks.task` has under `asked` for such a task, in the form of a message, and None for
    every other one."""
    return {"id": task["message"], "author": task["author"], "own": False,
            "sent": int(task["message"]), "text": task["text"], "quote": "", "files": [],
            "images": 0, "edited": False, "context": False} if is_one(task) else None


def no_reply(task: Any) -> str:
    """The sentence that refuses what is done with the message of somebody alone, and nothing for a
    task that is one."""
    if promises.is_one(task):
        return promises.no_message(task)
    return f"JobOS filed task {task['id']} itself and nobody wrote it in a chat, so there is " \
           "nobody to whom a reply could go." if is_one(task) else ""
