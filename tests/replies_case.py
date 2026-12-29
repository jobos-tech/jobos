"""Records with chats that a reader delivered, for the tests of the replies to them."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import clock, drafts, forgetting, rests
from jobos.server.refused import Refused
from jobos.server.store import Store
from tests import replies_stand_in
from tests.test_server_tasks import CHAT, SINCE, Clock, delivery, own, read, said

ASKED = "Did the count of the north shelves include the returns?"
REPLY = "No, the returns are counted apart from Monday on."
TABLES = ("tasks", "drafts", "draft_sources", "changes")
"""What a result can write to."""


def with_the_others(case):
    """Put stand-ins into the place of what the replies need and this JobOS does not have."""
    for module, name in ((rests, "loose"), (rests, "holds_a_secret"), (rests, "given"),
                         (forgetting, "forget")):
        if not hasattr(module, name):
            patch = mock.patch.object(module, name, getattr(replies_stand_in, name), create=True)
            patch.start()
            case.addCleanup(patch.stop)


class RepliesCase(unittest.TestCase):
    """The jobs `acme` and `globex`, and a chat of two people in which somebody asks something."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = Clock()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        for job in ("acme", "globex"):
            self.store.add_job(job)
            self.store.job_settings.change(job, {"zone": "UTC"}, "command")
        with_the_others(self)
        self.tasks = self.store.tasks

    def deliver(self, *messages, job="acme", **more):
        """What a pass read of one chat."""
        return self.tasks.file(job, "c_1", delivery(read(*messages, **more)))

    def sends(self, text, chat=CHAT, **more):
        """The person writes a message in a chat a minute later, and the reader reads it."""
        self.clock.now += 60
        return self.deliver(own(int(self.clock.now * 1000) - SINCE, text, **more), chat=chat)

    def filed(self, number=5, text=ASKED, job="acme", chat=CHAT, **more):
        """The number of the task of a message that somebody else sent."""
        self.deliver(said(number, text, **more), job=job, chat=chat)
        [task] = [task for task in self.tasks.tasks(job)
                  if (task["conversation"], task["message"]) == (chat, str(SINCE + number))]
        return task["id"]

    def for_chat(self, task, job="acme"):
        return drafts.for_chat(self.store, self.root, job, task, clock.of(self.store, job))

    def settle(self, *tasks, outcome="reply", writer="chat", job="acme", **more):
        """One result, as an agent stores it that was given the first of the tasks just now."""
        body = {"tasks": list(tasks), "outcome": outcome, "writer": writer, **more}
        if outcome == "reply":
            body = {"text": REPLY, "seen": self.for_chat(tasks[0], job)["seen"], **body}
            if "choices" in body:
                del body["text"]
        return self.sent(body, job)

    def sent(self, body, job="acme"):
        return drafts.settle(self.store, self.root, job, body, clock.of(self.store, job),
                             self.clock.now)

    def kept(self):
        """Every row that a result can have written or changed."""
        return {table: [tuple(row) for row in self.tasks._all(f"SELECT * FROM {table}")]
                for table in TABLES}

    def refused(self, status, code, call, *args, **kwargs):
        """That a result is refused with this status and word, and that nothing of it is left
        behind. -> the refusal."""
        before = self.kept()
        with self.assertRaises(Refused) as caught:
            call(*args, **kwargs)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code),
                         str(caught.exception))
        self.assertEqual(self.kept(), before, "a result that was refused left something behind")
        return caught.exception

    def lines(self):
        """The record of what was changed of the tasks: the way, the word and the name."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))
                if not line["what"].startswith("setting_")]
