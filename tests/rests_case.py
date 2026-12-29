"""What the tests of `jobos.server.rests` share: a job with a chat, a meeting, a screen, notes and
statements, as the server keeps them, and a second job that has the same."""

from jobos import ring
from jobos.server import clock, rests
from jobos.server.refused import Refused
from tests import statements_case, text_search_case
from tests.statements_case import T0

CHAT, OTHER_CHAT = "19:abc@thread.v2", "19:def@thread.v2"
SCREEN = T0 + 7200
"""When the recording of a screen begins that `Case.screen` makes."""

RETURNS = ((70, 4, "them", "Good morning. Shall we begin?"),
           (560, 5, "them", "The returns are counted apart from Monday on."),
           (968.4, 3.5, "me", "I'll send you the crew list by Friday noon."))
"""What is said in the meeting that `Case.held` makes."""


def message(second: float, text: str, author: str = "Ben Sample", **more) -> dict:
    """A message as a reader delivers it, sent so many seconds after `T0`."""
    sent = round(1000 * (T0 + second))
    return {"id": str(sent), "author": author, "sent": sent, "text": text, "quote": "",
            "files": [], "images": 0, "context": False, **more}


def own(second: float, text: str, **more) -> dict:
    """A message of the person's own."""
    return message(second, text, "User Name", **more)


class Case(statements_case.Case):
    recorded, shown = text_search_case.Case.recorded, text_search_case.Case.shown

    def setUp(self):
        super().setUp()
        self.studio, self.texts = self.client, self.store.screen_text
        self.by = clock.by_zone("acme", "UTC")

    def globex(self):
        """A computer of a second job."""
        self.store.add_job("globex", "Globex")
        return self.paired("tower", job="globex")

    # What is there

    def wrote(self, *messages, job: str = "acme", chat: str = CHAT, client=None, **more) -> dict:
        """Have these messages of a chat of two people be read. The newest task of the chat, and
        None where nothing there is a task."""
        self.store.tasks.file(job, (client or self.client).id, {
            "source": "teams", "since": 1000 * (T0 - 86400), "self": ["User Name"], "ok": True,
            "error": "", "detail": "", "seconds": 1.0, "list": [], "frames": {
                "asked": 1, "late": 0, "worst": 0.1, "redraws": 0, "redraw": "x11"},
            "reads": [{"id": chat, "ok": True, "title": "Ben Sample", "kind": "two",
                       "complete": True, "mark": "", "messages": list(messages), **more}]})
        return next((self.store.tasks.task(job, task["id"]) for task in self.store.tasks.tasks(job)
                     if task["conversation"] == chat), None)

    def asked(self, **more) -> dict:
        """The task of one question."""
        return self.wrote(message(60, "Did the count of the north shelves include the returns?"),
                          **more)

    def held(self, start: int = T0, client=None, said=RETURNS) -> dict:
        """A meeting with these words."""
        job = (client or self.client).job
        self.day(client or self.client, start, "qqqLLLqqq")
        before = {meeting["id"] for meeting in self.store.meetings(job)}
        self.watch.once()
        [meeting] = [meeting for meeting in self.store.meetings(job)
                     if meeting["id"] not in before]
        for file in self.store.segments(job, meeting["start"], meeting["end"], ring.AUDIO):
            begins = file["start"] - meeting["start"]
            if file["client"] == meeting["client"]:
                self.hear(file, [(second - begins, *more) for second, *more in said
                                 if begins <= second < begins + ring.PERIOD])
        return self.store.meeting(job, meeting["id"])

    def screen(self, *lines, client=None, at: float = 0) -> str:
        """A screen that shows these lines for a minute, in a recording that begins at `SCREEN` and
        `at` seconds. The time that `jobos_search` gives for it."""
        start = SCREEN + int(at)
        self.shown(start, (0, ["count.md | Editor", *lines]), ended=start + 60, client=client)
        return f"{start}.000"

    def note(self, text: str, title: str = "Counting", kind: str = "fact", job: str = "acme",
             **more) -> str:
        return self.store.notes.write(job, {"kind": kind, "title": title, "text": text,
                                            **more})[0]["id"]

    def statement(self, meeting: dict, text: str = "Returns are counted apart from Monday on.",
                  quote: str = "returns are counted apart from Monday on") -> str:
        job = meeting["job"]
        [answer] = self.store.statements.write(job, {
            "writer": "chat", "meeting": meeting["id"],
            "wording": self.store.heard.wording(meeting),
            "statements": [{"kind": "decision", "text": text, "quote": quote}]},
            self.data, clock.by_zone(job, "UTC"))["answers"]
        return answer["written"]["id"]

    # What is asked

    def rows(self, *things, task: dict | None = None, job: str = "acme") -> list[dict]:
        """The rows of what a reply is said to rest on."""
        return rests.look_up(self.store, self.data, job, task or self.asked(job=job),
                             list(things), self.by)

    def row(self, *things, **more) -> dict:
        [row] = self.rows(*things, **more)
        return row

    def refused(self, *things, code: str = "not_there", number: int = 1, **more) -> str:
        """The sentence with which these are refused."""
        with self.assertRaises(Refused) as caught:
            self.rows(*things, **more)
        self.assertEqual((caught.exception.status, caught.exception.code, caught.exception.more),
                         (400, code, {"number": number}))
        return str(caught.exception)


__all__ = ["CHAT", "Case", "OTHER_CHAT", "RETURNS", "SCREEN", "T0", "message", "own"]
