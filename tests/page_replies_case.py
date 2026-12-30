"""Tasks to which an agent stored a reply, for the tests that open them on the page in a headless
Chrome. The server, the Chrome and the lines of the test's own are those of
`tests/test_page_tasks_browser.py`. Every message, name and reply here is made up.
"""

import subprocess
import types
from datetime import datetime, timezone
from unittest import mock

from jobos.server import clock, drafts, rests
from jobos.server.tasks import Tasks
from tests import test_page_browser
from tests.test_page_tasks_shown import Shown
from tests.test_server_tasks import delivery, read

NORTH = "19:north@thread.v2"
ASKED = "Did the count of the north shelves include the returns?"
KEPT = "What you change here is kept nowhere. JobOS reads in the chat what you sent."
NEWS = "Something new has come for this task. It is shown when you leave the field."

READING = """
    /* The day of the page is the one of the records. The clock of the steps goes on. */
    const before = Date.now;
    const shift = <today> * 1000 - before.call(Date);
    Date.now = function () { return before.call(Date) + shift; };
    one("#again").click();
    await sleep(300);

    function visible(part) {
      return part.checkVisibility({ visibilityProperty: true });
    }
    function texts(parts) {
      return Array.from(parts).filter(visible).map(function (part) { return part.textContent; });
    }
    async function open(number) {
      if (item(number).querySelector(".line").getAttribute("aria-expanded") !== "true") {
        item(number).querySelector(".line").click();
      }
      await sleep(600);
    }
    function reply(number) {
      return item(number).querySelector(".whole .reply");
    }
    function field(number) {
      return reply(number).querySelector("textarea");
    }
    function button(number, says) {
      return Array.from(item(number).querySelectorAll(".whole button")).filter(function (one) {
        return visible(one) && one.textContent.indexOf(says) === 0;
      })[0];
    }
    /* What a person types into a field stands there, and the page hears of it. */
    function type(into, text) {
      into.focus();
      into.value = text;
      into.dispatchEvent(new Event("input", { bubbles: true }));
    }
    /* The things that a reply rests on: number, place, address and words. */
    function rests(number) {
      return Array.from(item(number).querySelectorAll(".reply .rests li")).map(function (thing) {
        const place = thing.querySelector(".place");
        return [thing.querySelector(".number").textContent, place.textContent,
                place.getAttribute("href"), thing.querySelector(".words").textContent];
      });
    }
    /* The records of the server change, and are asked for no sooner than the page asks. */
    function change() {
      return fetch("/v1/owner/jobs/acme/tasks?state=closed", { headers: {
        Authorization: "Bearer " + JSON.parse(sessionStorage.getItem("jobos-page-key")).key } });
    }
"""


def minute(moment: float) -> str:
    """A time of the day as the page writes it in the Chrome of the tests."""
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%I:%M %p")


class Replied(Shown):
    """The page of a job with replies, in a window of the size `WINDOW`, whose pixels are `SCALE`
    pixels of the screen, as they are where a person has the browser show everything larger."""

    WINDOW, SCALE = (1280, 900), 1

    @classmethod
    def records(cls):
        """What the tasks of the job are changed to, one after another, each time that the lines of
        the test's own say so (`change`)."""
        cls.changes = iter(())
        cls.filed()
        cls.today = int(cls.clock.now) + 60

        def tasks(job, state=None):
            if state == "closed":
                next(cls.changes)()
            return Tasks.tasks(cls.tasks, job, state)

        cls.tasks.tasks = tasks
        cls.addClassCleanup(delattr, cls.tasks, "tasks")

    @classmethod
    def filed(cls):
        """File the tasks and the replies of the class."""

    @classmethod
    def load(cls):
        """The page in a Chrome whose window has the size of the class. `loaded` starts it by the
        `subprocess` of its module, which is replaced there alone."""
        width, height = cls.WINDOW

        def started(words, **more):
            return subprocess.Popen([words[0], f"--window-size={width},{height}",
                                     f"--force-device-scale-factor={cls.SCALE}", *words[1:]],
                                    **more)

        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            super().load()

    @classmethod
    def steps(cls):
        with mock.patch.object(cls, "STEPS", READING + cls.STEPS):
            return super().steps()

    @classmethod
    def deliver(cls, *messages, chat=NORTH, title="Ben Sample", **more):
        """What a reader read of a chat, which has two people if `more` does not say otherwise."""
        cls.clock.now += 60
        cls.tasks.file("acme", cls.laptop.id,
                       delivery(read(*messages, chat=chat, title=title, **more)))

    @classmethod
    def settle(cls, *tasks, outcome="reply", things=(), **more):
        """Store what an agent makes of a task, as `drafts.settle` takes it from an agent in a chat.
        `things` are what it rests on, each as `rests.look_up` gives it: that they stand there is
        held by the tests of `jobos.server.rests`."""
        cls.clock.now += 60
        by, root = clock.of(cls.store, "acme"), cls.store.path.parent
        body = {"tasks": list(tasks), "outcome": outcome, "writer": "chat", **more}
        if outcome == "reply":
            body["seen"] = drafts.for_chat(cls.store, root, "acme", tasks[0], by)["seen"]
        rows = [{**dict.fromkeys(rests._ROW), "number": number, "job": "acme", **thing}
                for number, thing in enumerate(things, 1)]
        if rows:
            body["rests_on"] = [{"from": row["kind"], "quote": row["quote"]} for row in rows]
        with mock.patch.object(rests, "look_up", lambda *_: rows):
            drafts.settle(cls.store, root, "acme", body, by, cls.clock.now)

    @classmethod
    def stated(cls, name, at, side=None, client=None, quote="counted apart"):
        """A statement of the memory, of a meeting of that computer or of a document."""
        row = {"job": "acme", "id": name, "kind": "decision", "whose": "", "writer": "chat",
               "source": "meeting" if client else "document", "client": client, "side": side,
               "at": at, "recorded": at, "changed": at, "quote": quote, "text": quote}
        with cls.store.transaction() as db:
            db.execute(f"INSERT INTO statements ({', '.join(row)}) "
                       f"VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        return {"kind": "statement", "statement": name, "at": at, "side": side, "quote": quote}

    @classmethod
    def noted(cls, kind, title, text, at=None, **more):
        """A note of the job, as something that a reply rests on."""
        note, _ = cls.store.notes.write("acme", {"kind": kind, "title": title, "text": text,
                                                 **more})
        return {"kind": "note", "note": note["id"], "at": at, "quote": text}


__all__ = ["ASKED", "KEPT", "NEWS", "NORTH", "Replied", "minute"]
