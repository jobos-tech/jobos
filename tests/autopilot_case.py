"""A job whose person hands tasks to their agent, and a stand-in for that agent and for the server
that starts it, for the tests of the autopilot (`jobos.server.autopilot`) and of what is built on
it."""

from jobos.server.refused import Refused
from tests.replies_case import RepliesCase
from tests.test_server_tasks import CHAT

INSTRUCTIONS = "Work in the folder alone. Sheets and small scripts you may change by yourself."
WORK = "Can you put the numbers of last week into the sheet?"
DONE = {"outcome": "done", "what": "Put the numbers of last week into the sheet."}
HOUR = 3600.0


class Agent:
    """Plays the person's agent and the server that starts it, with no program and no model.

    `will` says which outcome the turns at a task store from now on, `DONE` where nothing was said,
    and None for an agent that ends without storing anything. `begin` begins every turn that may
    run now, as the server does, and has each read its text; `end` has the agent of one store its
    outcome and its program end; and `work` does both until nothing may begin any more.

    `begun` has every turn that was begun, in their order, and `texts` the text of each, by its
    number. `refusals` has what was refused of the outcomes, and `sessions` by which name the
    stand-in keeps each chat, as Hermes says it at the end of a turn."""

    def __init__(self, store, root):
        self.store, self.root = store, root
        self.outcomes, self.begun, self.texts = {}, [], {}
        self.refusals, self.sessions = [], {}

    def will(self, task, outcome):
        self.outcomes[task] = outcome

    def begin(self, job="acme"):
        found = []
        while (one := self.store.autopilot.begin(job)) is not None:
            if len(found) > 500:
                raise AssertionError("any number of turns begins at once")
            self.texts[one.turn] = self.store.autopilot.text(job, one.turn, self.root)
            self.begun.append(one)
            found.append(one)
        return found

    def session(self, one):
        """The identifier by which the stand-in keeps the chat of a turn."""
        return self.sessions.setdefault(one.chat, one.session or f"local-{one.chat:04}")

    def store_it(self, one, job="acme", outcome=None):
        """Have the agent of a turn store an outcome: this one, or the one of its task. -> the
        answer of the tool, or the refusal."""
        body = outcome or self.outcomes.get(one.task, DONE)
        try:
            return self.store.autopilot.outcome(job, one.turn, body, self.root, self.session(one))
        except Refused as no:
            self.refusals.append(no)
            return no

    def end(self, one, job="acme", said="I have looked at it.", how="answered", fault=""):
        """Have the agent of a turn store its outcome, if it has one, and its program end. It is
        asked once more where the server says so."""
        for _ in range(2):
            if how == "answered" and self.outcomes.get(one.task, DONE) is not None:
                self.store_it(one, job)
            over = self.store.autopilot.ended(job, one.turn, how, said, self.session(one), fault)
            if over == "over":
                return
        raise AssertionError(f"turn {one.turn} is asked for a third time")

    def work(self, job="acme"):
        done = []
        while begun := self.begin(job):
            for one in begun:
                self.end(one, job)
            done += begun
            if len(done) > 500:
                raise AssertionError("the same turns begin again and again")
        return done


class AutopilotCase(RepliesCase):
    """`acme` has the autopilot switched on, with instructions and a folder, and `globex` has none.
    The agent of `acme` is played by `Agent`."""

    def setUp(self):
        super().setUp()
        self.folder = self.root / "work"
        self.folder.mkdir()
        self.autopilot = self.store.autopilot
        self.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.agent = Agent(self.store, self.root)
        self.numbers = 100

    def task(self, text=WORK, chat=CHAT, job="acme", **more):
        """The number of the task of a message that somebody just wrote."""
        self.numbers += 1
        return self.filed(self.numbers, text, job, chat, **more)

    def hand(self, text=WORK, words=None, way="page", outcome=DONE, **more):
        """Hand over the task of a message that somebody just wrote. -> its number and that of the
        turn."""
        task = self.task(text, **more)
        self.agent.will(task, outcome)
        return task, self.autopilot.hand_over("acme", task, words, way)

    def turn(self, number, job="acme"):
        """The row of a turn."""
        return dict(self.autopilot._turn(job, number))

    def state(self, task, job="acme"):
        return self.tasks.task(job, task)["state"]

    def shown(self, key, job="acme"):
        """The numbers of the turns that one list of `told` has."""
        return [one["turn"] for one in self.autopilot.told(job)[key]]

    def logged(self, job="acme"):
        """The words of the log, the oldest first, each with the number of its task."""
        return [(line["what"], line["task"]) for line in reversed(self.autopilot.log(job, 1000))]

    def rows(self):
        """How many rows the tables of the autopilot have."""
        return [self.store._one(f"SELECT COUNT(*) FROM autopilot_{name}")[0]
                for name in ("chats", "turns", "log")]

    def refuses(self, status, code, call, *args, **kwargs):
        """That something is refused with this status and word, and leaves nothing behind. -> the
        refusal."""
        before = self.kept(), self.rows()
        with self.assertRaises(Refused) as caught:
            call(*args, **kwargs)
        self.assertEqual((caught.exception.status, caught.exception.code), (status, code),
                         str(caught.exception))
        self.assertEqual((self.kept(), self.rows()), before, "a refusal left something behind")
        return caught.exception
