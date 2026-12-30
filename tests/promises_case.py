"""What the tests of the promises on the list of tasks share (`jobos.server.promises`): a job whose
person promised something in a meeting, and colleagues who ask for something in the chats."""

import json
import secrets

from jobos import ring
from jobos.server import drafts, promises, statements
from tests import rests_case
from tests.rests_case import CHAT, OTHER_CHAT, message, own
from tests.statements_case import CREW, PILOT, SAID, SIGNS, T0

ASKED = "Can you send me the crew list?"
"""What a colleague asks in a chat about the thing that `CREW` promises."""

GONE = {"state": "closed", "why": promises.NO_PROMISE}
"""Where the line of a statement stands that is no promise of the person any more."""


def noted(store, computer, at: float, text: str = CREW["text"], quote: str | None = CREW["quote"],
          began: float | None = None, **more) -> int:
    """A promise of the person as an agent notes it, in the records `store` of a test that has no
    sound of a meeting. The number of its line. The meeting that `began` on that `computer` goes on
    for an hour, and with None there is none. `more` are other columns of the statement."""
    now = store.clock()
    row = {"job": computer.job, "id": f"s_{secrets.token_hex(6)}", "kind": "action", "whose": "me",
           "source": "meeting", "client": computer.id, "side": "me", "at": at, "until": at + 3,
           "writer": "chat", "recorded": now, "changed": now, "quote": quote, "text": text, **more}
    with store.transaction() as db:
        if began is not None:
            db.execute("INSERT INTO meetings (job, id, client, start, \"end\", sound, state, "
                       "changed_at) VALUES (?, ?, ?, ?, ?, '', 'ready', ?)",
                       (computer.job, f"m_{int(began)}", computer.id, began, began + 3600, now))
        db.execute(f"INSERT INTO statements ({', '.join(row)}) "
                   f"VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        promises.follow(store.tasks, db, row["job"], row["id"], now)
        [number] = db.execute("SELECT id FROM tasks WHERE message = ?", (row["id"],)).fetchone()
    return number


class Case(rests_case.Case):
    def setUp(self):
        super().setUp()
        self.tasks, self.statements = self.store.tasks, self.store.statements

    # The meeting

    def said(self, *given: dict, **more) -> list[dict]:
        """An agent notes these statements of a meeting in which `SAID` was said."""
        self.meeting = getattr(self, "meeting", None) or self.met()
        return self.stated(self.meeting, *given, **more)

    def promise(self, given: dict = CREW, **more) -> int:
        """The person promised something in the meeting, and an agent noted it. The number of the
        line."""
        [self.noted] = self.said({**given, **more})
        return self.line_of(self.noted["id"])["id"]

    def of_document(self, note: str, quote: str = "I'll send Ada the crew list", **more) -> int:
        """The person promised something in a document. The number of the line."""
        text = self.store.notes.note("acme", note)["text"]
        [answer] = self.write(person=True, document=note, wording=statements.wording_of(text),
                              statements=[{**CREW, "quote": quote, **more}])
        return self.line_of(answer["written"]["id"])["id"]

    def line_of(self, statement: str, job: str = "acme") -> dict | None:
        """The line of a statement, in whatever state, and None where it has none."""
        return next((self.tasks.task(job, task["id"]) for task in self.tasks.tasks(job)
                     if task["message"] == statement), None)

    # The list

    def open(self, job: str = "acme") -> list[int]:
        """The numbers of the open tasks that are lines of the list."""
        return [task["id"] for task in self.tasks.tasks(job, "open")]

    def of(self, task: int, *keys: str) -> dict:
        """These keys of a task as the list gives it, without them its state and why it has that."""
        whole = self.tasks.task("acme", task)
        return {key: whole[key] for key in keys or ("state", "why")}

    def row(self, task: int) -> dict:
        """The row of a task as the records have it."""
        return dict(self.store._one("SELECT * FROM tasks WHERE id = ?", (task,)))

    def table(self, name: str) -> list[tuple]:
        """All that a table of the records holds."""
        return [tuple(row) for row in self.store._all(f"SELECT * FROM {name} ORDER BY rowid")]

    # The chat

    def asks(self, second: float = 60, text: str = ASKED, chat: str = CHAT,
             author: str = "Ada Example", **more) -> int:
        """A colleague asks something in a chat of two people. The number of the task."""
        return self.wrote(message(second, text, author), chat=chat, title=author, **more)["id"]

    def answers(self, second: float = 120, text: str = "You have it by Friday.", chat: str = CHAT,
                **more) -> None:
        """The person writes in a chat."""
        self.wrote(own(second, text, **more), chat=chat)

    # The agent

    def settles(self, *tasks: int, outcome: str = "to_do", writer: str = "chat", **more) -> dict:
        """One result of an agent for these tasks."""
        body = {"tasks": list(tasks), "outcome": outcome, "writer": writer, **more}
        if outcome == "reply":
            body = {"text": "You have it by Friday.", "seen": self.given(tasks[0])["seen"], **body}
        return drafts.settle(self.store, self.data, "acme", body, self.by, self.now)

    def given(self, task: int) -> dict:
        """What an agent in a chat with the person is given of a task."""
        return drafts.for_chat(self.store, self.data, "acme", task, self.by)

    def joined(self, message: int, promise: int, **more) -> None:
        """An agent has found that a message and a promise are about the same thing."""
        self.settles(message, **{"to_do": "Send it.", "same_as": promise, **more})
        self.assertEqual(self.of(promise, "part_of"), {"part_of": message})

    def looked_for(self) -> None:
        """An agent asks for work for the first time, and the person is at the computer from then
        on."""
        self.looks()
        self.now += 60

    def looks(self) -> int | None:
        """The number of the look that an agent is handed out that asks for work now."""
        start = int(self.now) - int(self.now) % ring.PERIOD - ring.PERIOD
        if not self.store.segments("acme", start, start + 1, ring.VIDEO):
            self.deliver(self.client, start, start + ring.PERIOD - 1)
        return self.store.looks.next("acme", False, self.now)["look"]

    def look_at(self, look: int) -> list[int]:
        """The numbers of the tasks that a look has."""
        return json.loads(self.store.looks.of("acme", look)["tasks"])


__all__ = ["ASKED", "CHAT", "CREW", "Case", "GONE", "OTHER_CHAT", "PILOT", "SAID", "SIGNS", "T0",
           "message", "noted", "own"]
