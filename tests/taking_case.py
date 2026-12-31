"""A job whose autopilot takes tasks by itself, with real looks at what colleagues ask, for the
tests of what it takes and in which order (`jobos.server.taking`)."""

from tests.autopilot_case import WORK, AutopilotCase
from tests.looks_case import LooksCase

TO_DO = "Put the numbers of last week into the sheet."
WHY = "The sheet and the numbers are among the files of the job."
RESULTS = {"to_do": {"to_do": TO_DO}, "missing": {"text": "Which of the two sheets is meant."},
           "nothing": {"text": "It asks nothing."}, "reply": {}}
"""What a look stores with each outcome where the test does not say it."""


class TakingCase(AutopilotCase, LooksCase):
    """`acme` has the autopilot on, and it takes tasks by itself from the beginning of the test on,
    as many as it can. The person is at their computer, and an agent asks for looks."""

    rows = LooksCase.rows

    def setUp(self):
        super().setUp()
        self.taking = self.store.taking
        self.chats = 0
        self.taking.set("acme", "by-itself", a_day=50)
        self.later(1)

    def chat(self):
        """A chat of two people in which nothing was written yet."""
        self.chats += 1
        return f"19:{self.chats:03}@thread.v2"

    def look(self, task, outcome="to_do", agent="yes", agent_why=WHY, **said):
        """Have a look store this of a task that waits for one."""
        look = self.next()
        self.assertEqual(self.about(look), [task])
        self.given(look)
        words = {"agent": agent, "agent_why": agent_why}
        LooksCase.stores(self, look, task, outcome=outcome, **RESULTS[outcome] | {
            key: value for key, value in words.items() if value is not None} | said)

    def looked(self, text=WORK, outcome="to_do", chat=None, about=None, **said):
        """The number of the task of a message that somebody wrote in a chat of its own, and of
        which a look has stored this. `about` is what the reader says of the message and the
        chat."""
        task = self.asks(text, chat=chat or self.chat(), **about or {})
        self.look(task, outcome, **said)
        return task

    def due(self, job="acme", **said):
        """A task that is due, in a job of which no look is taken."""
        task = self.task(job=job)
        with self.store.transaction() as db:
            self.taking.filed(db, job, task, lambda: True)
            db.execute("UPDATE tasks SET state = 'yours', to_do = ? WHERE id = ?", (TO_DO, task))
            self.taking.judged(db, job, task, {"agent": "yes", **said}, self.clock.now)
        return task

    def runs(self):
        """Have the server look at what is to be done. -> the tasks whose turns begin."""
        self.taking.take()
        return [one.task for one in self.agent.begin()]

    def ends(self, task, **more):
        """Have the turn end that is at work at a task."""
        [one] = [one for one in self.agent.begun if one.task == task
                 and self.turn(one.turn)["ended"] is None]
        self.agent.end(one, **more)

    def log_of(self, task):
        """The sentences of the log about a task, the oldest first."""
        return [line["says"] for line in reversed(self.autopilot.log("acme", 1000))
                if line["task"] == task]
