"""What the tests of the replies share: the records of a server with a computer, a meeting and its
words, the tasks of a chat, and replies that say what they rest on."""

from tests import statements_case
from tests.statements_case import P, T0
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, delivery, own, read, said

ASKED = "Did the count of the north shelves include the returns?"
"""What a colleague asks in the chat."""


class Case(statements_case.Case):
    def comes(self, *messages, chat: str = CHAT, job: str = "acme") -> None:
        """Have a reader deliver what was read of a chat of two people."""
        self.store.tasks.file(job, "c_reader", delivery(read(*messages, chat=chat)))

    def task(self, number: int = 1, chat: str = CHAT, job: str = "acme", **more) -> int:
        """The number of a task that waits: a colleague has written."""
        message = said(number, **{"text": ASKED, **more})
        self.comes(message, chat=chat, job=job)
        [task] = [task["id"] for task in self.store.tasks.tasks(job)
                  if (task["conversation"], task["message"]) == (chat, message["id"])]
        return task

    def reply(self, task: int, *sources: dict, text: str = "It did, all of them.",
              job: str = "acme", **more) -> int:
        """An agent stores a reply to a task, with what it rests on. Its round."""
        made = self.store.tasks.draft(job, task, text)["id"]
        with self.store.transaction() as db:
            for name, value in more.items():
                db.execute(f"UPDATE drafts SET {name} = ? WHERE id = ?", (value, made))
        round = self.store._one("SELECT round FROM drafts WHERE id = ?", (made,))["round"]
        self.rests(task, round, *sources)
        return round

    def choice(self, task: int, round: int, text: str) -> None:
        """Another reply of the same round, of which the person sends one."""
        with self.store.transaction() as db:
            db.execute("INSERT INTO drafts (job, source, task, conversation, text, state, "
                       "created_at, round) SELECT job, source, id, conversation, ?, 'ready', ?, ? "
                       "FROM tasks WHERE id = ?", (text, self.now, round, task))

    def says(self, task: int, state: str | None = None, **columns) -> None:
        """An agent or the person says something of a task, and has it stand there from now on."""
        note = columns.pop("note", None)
        with self.store.transaction() as db:
            self.store.tasks.put(db, task, state or self.of(task)["state"], self.now, **columns)
            if note is not None:
                db.execute("UPDATE tasks SET note = ? WHERE id = ?", (note, task))

    def of(self, task: int) -> dict:
        """The row of a task."""
        return dict(self.store._one("SELECT * FROM tasks WHERE id = ?", (task,)))

    def drafts(self, task: int) -> list[dict]:
        """The rows of the replies to a task, the oldest first."""
        return [dict(row) for row in self.store._all(
            "SELECT * FROM drafts WHERE task = ? ORDER BY id", (task,))]

    def texts(self, task: int) -> list[str]:
        """The words of the replies to a task, "" where they were taken out."""
        return [draft["text"] for draft in self.drafts(task)]

    def sources(self, task: int) -> list[int]:
        """The round of each thing that is kept as what the replies to a task rest on."""
        return [row["round"] for row in self.rows("draft_sources") if row["task"] == task]

    def holding(self, *marks: str) -> list[str]:
        """Which of these texts can be read in the files of the records, whoever opens them."""
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        return [mark for mark in marks if mark.encode() in held]

    def gone(self, meeting: dict, second: float, **more) -> dict:
        """The owner has the recording deleted that holds this second of a meeting."""
        moment = int(meeting["start"] + second)
        return self.delete(moment, moment + 1, **more)

    def rests(self, task: int, round: int, *sources: dict) -> None:
        """Note what a round of the drafts of a task rests on, as whoever stores a reply does it."""
        job = self.store._one("SELECT job FROM tasks WHERE id = ?", (task,))["job"]
        with self.store.transaction() as db:
            for number, source in enumerate(sources, 1):
                row = {"task": task, "round": round, "number": number, "job": job, **source}
                db.execute(f"INSERT INTO draft_sources ({', '.join(row)}) "
                           f"VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def heard(meeting: dict, second: float, quote: str = "said in the meeting", long: float = 4,
          **more) -> dict:
    """Words of a meeting that begin so many seconds after it did."""
    at = meeting["start"] + second
    return {"kind": "meeting", "client": meeting["client"], "at": at, "until": at + long,
            "side": "them", "quote": quote, **more}


def shown(client, at: float, quote: str = "stood on the screen", **more) -> dict:
    """Words that stood on the screen of a computer at a moment."""
    return {"kind": "screen", "client": client.id, "at": at, "title": "north-shelves-count.md",
            "quote": quote, **more}


__all__ = ["ASKED", "CHAT", "Case", "OTHER_CHAT", "P", "SINCE", "T0", "heard", "own", "said",
           "shown"]
