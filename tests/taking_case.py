"""A job whose autopilot takes tasks by itself, with real looks at what colleagues ask, for the
tests of what it takes and in which order (`jobos.server.taking`). And a job of which each list of
the view Autopilot has something, for the tests of the page (`overseen`)."""

import threading
from unittest import mock

from jobos.server import autopilot_view
from tests.autopilot_case import DONE, INSTRUCTIONS, WORK, Agent, AutopilotCase
from tests.looks_case import LooksCase

TO_DO = "Put the numbers of last week into the sheet."
WHY = "The sheet and the numbers are among the files of the job."
RESULTS = {"to_do": {"to_do": TO_DO}, "missing": {"text": "Which of the two sheets is meant."},
           "nothing": {"text": "It asks nothing."}, "reply": {}}
"""What a look stores with each outcome where the test does not say it."""
CAME = {"question": {"outcome": "needs", "question": "Which of the two sheets?"},
        "step": {"outcome": "needs", "question": "May I send it?", "step": "Mail it to Ben."},
        "reply": {"outcome": "draft", "reply": {"text": "They are in."}},
        "undone": {"outcome": "not_mine", "reason": "Somebody has to carry it."},
        "done": DONE}
"""What came of the tasks of `overseen` with which the agent is through."""


def due(store, task, by=None, job="acme", **said):
    """Have a task be one that is taken by itself, as a look leaves it. `said` is what the look says
    of it. -> its number."""
    with store.transaction() as db:
        store.taking.filed(db, job, task, lambda: True)
        db.execute("UPDATE tasks SET state = 'yours', to_do = ?, deadline = ? WHERE id = ?",
                   (TO_DO, by, task))
        store.taking.judged(db, job, task, {"agent": "yes", **said}, store.clock())
    return task


def overseen(case, asked):
    """Switch the autopilot of `acme` on for a class of the page's tests, and put something into
    each list of its view. That is done when the page asks for the view the first time, because a
    walk through the other views has closed by then what was there before. `asked` files the message
    of somebody and gives the number of its task.

    -> the tasks, by what became of them: those of `CAME`; what the agent `runs`; and what waits,
    because it was `handed` over or because it is `due`."""
    store, root = case.store, case.store.path.parent
    store.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(root))
    store.taking.set("acme", "by-itself")
    agent, seen, filling, tasks = Agent(store, root), autopilot_view.seen, threading.Lock(), {}

    def hands(name):
        tasks[name] = asked()
        agent.will(tasks[name], CAME.get(name))
        store.autopilot.hand_over("acme", tasks[name], None, "page")

    def filled(records, job):
        with filling:
            if not tasks:
                for name in CAME:
                    hands(name)
                    agent.work()
                hands("runs")
                agent.begin()
                hands("handed")
                tasks["due"] = due(store, asked())
        return seen(records, job)

    patch = mock.patch.object(autopilot_view, "seen", filled)
    patch.start()
    case.addClassCleanup(patch.stop)
    return tasks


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
        return due(self.store, self.task(job=job), job=job, **said)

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

    def writes_in(self, task, text, **more):
        """The person writes something in the chat of a task."""
        self.later(5)
        self.writes(text, ago=0, chat=self.tasks.task("acme", task)["conversation"], **more)

    def drafts_of(self, task):
        """How the replies to a task stand."""
        return [draft["state"] for draft in self.tasks.task("acme", task)["drafts"]]
