"""A job whose agent works each task in the chat of its workstream, for the tests of
`jobos.server.workstreams` and of what is built on it."""

from jobos.server.workstreams import Choice
from tests.autopilot_case import WORK, AutopilotCase
from tests.test_server_tasks import CHAT

OTHER = "19:def@thread.v2"
DAY = 24 * 3600.0
REPORT = Choice("new", title="Monthly report", covers="The numbers of each month and their sheet.",
                reason="It asks for the numbers of the report.")
MOVE = Choice("new", title="Office move", covers="What has to be done before the move in May.",
              reason="It is about the new office.")
ALONE = Choice("alone", reason="It belongs to nothing else.")


class WorkstreamsCase(AutopilotCase):
    """The server of `acme` gives each turn the chat of its workstream. Where a task belongs is said
    by a stand-in for the agent (`agent_says`), which is asked only where the test asks it
    (`ask`)."""

    def setUp(self):
        super().setUp()
        self.workstreams = self.store.workstreams
        self.workstreams.serve(self.autopilot)
        self.choices, self.asked = {}, []

    def agent_says(self, task, choice):
        """What the agent answers when it is asked where this task belongs."""
        self.choices[task] = choice

    def ask(self, job="acme"):
        """Have the agent say of each task that waits for it where the task belongs. -> the tasks
        for which it was asked."""
        found = [turn["task"] for turn in self.workstreams.asks(job)]
        for task in found:
            self.workstreams.placed(job, task, self.choices.get(task, ALONE))
        self.asked += found
        return found

    def given(self, choice, text=WORK, chat=CHAT, **more):
        """Hand over the task of a message that somebody just wrote, of which the agent says that it
        belongs there. -> its number and that of the turn."""
        task, turn = self.hand(text, chat=chat, **more)
        self.agent_says(task, choice)
        self.ask()
        return task, turn

    def there(self, number):
        """That the agent says of a task that it belongs to this workstream."""
        return Choice("in", number=number, reason="It is the same matter.")

    def streams(self, state=None, job="acme"):
        """The workstreams of a job, by their numbers."""
        return {one["id"]: one for one in self.workstreams.told(job)
                if state in (None, one["state"])}

    def place(self, task, job="acme"):
        """In which workstream a task is, None for a chat of its own, and who said so. "" where
        nobody has said it."""
        place = self.workstreams.place(job, task)
        return (place["workstream"], place["who"]) if place else ""

    def chat(self, turn):
        """In which chat a turn was worked."""
        return self.turn(turn)["chat"]

    def rows(self):
        return [*super().rows(), *(self.store._one(f"SELECT COUNT(*) FROM {name}")[0]
                                   for name in ("workstreams", "workstream_moves"))]
