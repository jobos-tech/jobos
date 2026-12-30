"""What the tests of the replies in the agent's tools share: the plugin as Hermes loads it, set to
the job `acme`, beside the server itself, whose records have chats, a meeting, a screen and notes.
"""

from jobos.hermes_plugin import tasks
from jobos.server import drafts
from tests import rests_case, statements_plugin_case
from tests.rests_case import OTHER_CHAT, message, own
from tests.statements_plugin_case import UTC
from tests.test_hermes_plugin_evening_screens import Execution

ASKED = "Did the count of the north shelves include the returns?"
REPLY = "No, the returns are counted apart from Monday on."
QUOTE = "returns are counted apart from Monday on"
"""What somebody asks, what the person can answer, and the words of the meeting for it."""

PASS, OTHER = Execution("jobos-evening"), Execution("jobos-other")
"""What Hermes says of the run in which a tool is called: the daily pass, and any other."""


class Case(statements_plugin_case.Case, rests_case.Case):
    def setUp(self):
        super().setUp()
        # The note of each list says otherwise that it has no promises of meetings.
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        # The plugin keeps what it gave out for as long as its process lives.
        for kept in (tasks.GIVEN, tasks.LACKS):
            kept.clear()
            self.addCleanup(kept.clear)

    def filed(self, text: str = ASKED, second: float = 60, **more) -> int:
        """The number of the task of a message that somebody wrote."""
        return self.wrote(message(second, text), **more)["id"]

    def stored(self, *numbers: int, outcome: str = "reply", **more) -> dict:
        """What the server answers to a result that did not come through the tools."""
        body = {"tasks": list(numbers), "outcome": outcome, "writer": "chat", **more}
        if outcome == "reply":
            seen = drafts.for_chat(self.store, self.data, "acme", numbers[0], self.by)["seen"]
            body = {"seen": seen, **({} if "choices" in body else {"text": REPLY}), **body}
        return drafts.settle(self.store, self.data, "acme", body, self.by, self.now)

    def tasks(self, run=None, chat: str = "s1", **args) -> dict:
        """What `jobos_tasks` answers in a chat, or in the `run` of a cron job."""
        self.context.run = run
        return self.call("jobos_tasks", chat, **args)

    def settle(self, *numbers: int, outcome: str = "reply", run=None, chat: str = "s1",
               **args) -> dict:
        """What `jobos_settle` answers, but for the day and the clock. A reply that is given no text
        has one."""
        self.context.run = run
        if outcome == "reply" and not args.get("choices"):
            args = {"text": REPLY, **args}
        given = self.call("jobos_settle", chat, tasks=list(numbers), outcome=outcome, **args)
        if "failed" not in given:
            self.assertEqual((given.pop("today"), given.pop("clock")), ("2026-03-14", UTC))
        return given

    def sent(self) -> dict:
        """The one result that the server was asked to store since this was last looked at."""
        [body] = [body for method, what, body in self.asked()
                  if (method, what) == ("POST", "tasks/settle")]
        return body

    def of(self, number: int) -> dict:
        """A task as the records have it."""
        return self.store.tasks.task("acme", number)


__all__ = ["ASKED", "Case", "OTHER", "OTHER_CHAT", "PASS", "QUOTE", "REPLY", "message", "own"]
