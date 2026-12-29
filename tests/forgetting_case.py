"""What the tests of the replies share: the records of a server with a computer, a meeting and its
words, the tasks of a chat, and replies that say what they rest on."""

from tests import statements_case
from tests.statements_case import P, T0
from tests.test_server_tasks import CHAT, OTHER_CHAT, delivery, own, read, said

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


__all__ = ["ASKED", "CHAT", "Case", "OTHER_CHAT", "P", "T0", "heard", "own", "said", "shown"]
