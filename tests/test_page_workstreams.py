"""The workstream of a task on the page's view of tasks, as a headless Chrome shows it: where the
task is worked and who said so, the form that moves it, and the one for another title.

The server, the Chrome and the lines of the test's own are those of `tests/page_replies_case.py`.
Every message, name and title here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import tempfile
import unittest

from jobos.server.workstreams import ALONE, IN, NEW, NOBODY, Choice
from tests.page_replies_case import NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_word import SAYING
from tests.test_server_tasks import said

STREAM = """
    const stream = function (number) { return item(number).querySelector(".stream"); };
    /* What the part says, without its forms. */
    function at(number) {
      return Array.from(stream(number).querySelectorAll("h3, .hint, p:not(.controls, .choose)"))
        .filter(function (one) { return visible(one) && one.textContent && !one.closest("form"); })
        .map(function (one) { return one.textContent; });
    }
    const select = function (number) { return stream(number).querySelector("select"); };
    const choices = function (number) {
      return Array.from(select(number).options).map(function (one) { return one.textContent; });
    };
    const pressable = function (number) {
      return texts(stream(number).querySelectorAll("button"));
    };
    function choose(number, says) {
      const which = select(number);
      which.value = Array.from(which.options).filter(function (one) {
        return one.textContent.indexOf(says) === 0;
      })[0].value;
      which.dispatchEvent(new Event("change", { bubbles: true }));
    }
    const fields = function (number) {
      return Array.from(stream(number).querySelectorAll("input")).filter(visible);
    };
"""


class Streams(Replied):
    """A job whose agent works tasks, with a workstream that the agent opened, one of the person,
    one that is finished, and tasks of which nobody has said where they belong."""

    @classmethod
    def filed(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        pilot, cls.streams = cls.store.autopilot, cls.store.workstreams
        cls.streams.serve(pilot)
        pilot.set("acme", on=True, instructions="Notes only.", folder=folder.name)

        def ask(number, text, choice=None, who="agent"):
            task = cls.ask(number, text, chat=NORTH, title="Ben Sample")
            if choice is not None:
                pilot.hand_over("acme", task, None, "page")
                cls.streams.placed("acme", task, choice, who)
            return task
        cls.report = ask(5, "Can you send the numbers?", Choice(
            NEW, title="Monthly <b>report</b>", covers="The numbers of each month.",
            reason="It asks for <i>the numbers</i>."))
        cls.small = ask(6, "What is the code of the printer?", Choice(ALONE, reason="It is small."))
        cls.silent = ask(7, "And that?", Choice(ALONE), NOBODY)
        cls.nobody = ask(8, "Can you order boxes?")
        cls.shut = ask(9, "Is it open?")
        cls.streams.move("acme", cls.shut, "Old matter", "page", new=True)
        cls.tasks.close("acme", cls.shut, "done")
        cls.streams.finish("acme", 2, "page")
        cls.told = ask(11, "Can you say when it is in?", Choice(IN, number=1, reason="The same."))
        cls.knows(cls.told, "Office <b>move</b>", "Purchasing", "", "Numbers", "Kitchen")
        cls.busy = ask(10, "Can you count them?", Choice(IN, number=1, reason="The same."))
        [turn] = [turn for turn in pilot.waiting("acme") if turn["task"] == cls.busy]
        with cls.store.transaction() as db:
            db.execute("UPDATE autopilot_turns SET state = 'running', began = ? WHERE id = ?",
                       (cls.clock.now, turn["id"]))


    @classmethod
    def knows(cls, task, *titles):
        """Give a task the reply of a turn that ran in the chat of the first workstream, which has a
        task from a conversation of each of these titles, the last one first."""
        for number, title in enumerate(reversed(titles)):
            chat = f"19:beside-{number}@thread.v2"
            cls.deliver(said(20 + number, "Can you count it?"), chat=chat, title=title or "x")
            [other] = [one["id"] for one in cls.tasks.tasks("acme") if one["conversation"] == chat]
            cls.streams.move("acme", other, 1, "page")
            with cls.store.transaction() as db:
                db.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, chat))
        cls.settle(task, text="It is in.")
        with cls.store.transaction() as db:
            chat = cls.store.autopilot.new_chat(db, "acme", "Monthly report")["id"]
            db.execute("UPDATE workstreams SET chat = ?1, chats = '[' || ?1 || ']' WHERE id = 1",
                       (chat,))
            db.execute("UPDATE autopilot_turns SET state = 'over', how = 'done', chat = ?1, "
                       "began = ?2, over_at = ?2, settled_at = NULL WHERE task = ?3",
                       (chat, cls.clock.now, task))
            db.execute("UPDATE drafts SET writer = 'autopilot', created_at = ? WHERE task = ?",
                       (cls.clock.now, task))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Moves(Streams):
    BUDGET = 60_000
    STEPS = SAYING + STREAM + """
    await open(<told>);
    seen.told = { says: texts(reply(<told>).querySelectorAll(".knows p")),
                  field: field(<told>).value,
                  bold: reply(<told>).querySelectorAll(".knows b").length };
    await open(<report>);
    seen.report = { says: at(<report>), order: order(<report>), buttons: pressable(<report>),
                    knows: item(<report>).querySelectorAll(".knows p").length,
                    bold: all(".stream b, .stream i").length };
    await open(<small>);
    seen.small = { says: at(<small>), buttons: pressable(<small>) };
    await press(button(<small>, "Move it"));
    seen.alone = choices(<small>);
    await open(<silent>);
    seen.silent = at(<silent>);
    await openClosed(<shut>);
    seen.shut = { says: at(<shut>), buttons: pressable(<shut>) };

    await open(<nobody>);
    seen.nobody = { says: at(<nobody>), buttons: pressable(<nobody>) };
    await press(button(<nobody>, "Move it"));
    seen.form = { choices: choices(<nobody>), fields: fields(<nobody>).length,
                  place: document.activeElement === select(<nobody>), sent: sent.length };
    choose(<nobody>, "A new workstream");
    seen.asks = fields(<nobody>).length;
    await press(stream(<nobody>).querySelector("form button"));
    seen.empty = { sent: sent.length, says: stream(<nobody>).querySelector(".trouble").textContent,
                   place: document.activeElement === fields(<nobody>)[0] };
    type(fields(<nobody>)[0], "  Office   move ");
    await press(stream(<nobody>).querySelector("form button"));
    seen.moved = { sent: sent.splice(0), says: at(<nobody>), aloud: one("#copied").textContent,
                   form: fields(<nobody>).length, buttons: pressable(<nobody>) };
    await press(button(<nobody>, "Move it"));
    seen.next = choices(<nobody>);
    choose(<nobody>, "1");
    await press(stream(<nobody>).querySelector("form button"));
    seen.there = { sent: sent.splice(0), says: at(<nobody>) };
    await press(button(<nobody>, "Another title"));
    seen.title = [fields(<nobody>)[0].value, document.activeElement === fields(<nobody>)[0]];
    type(fields(<nobody>)[0], "Numbers");
    await press(Array.from(stream(<nobody>).querySelectorAll("form:not([hidden]) button"))[0]);
    seen.called = { sent: sent.splice(0), says: at(<nobody>)[1],
                    aloud: one("#copied").textContent };
    await press(button(<nobody>, "Move it"));
    choose(<nobody>, "A chat of its own");
    await press(stream(<nobody>).querySelector("form button"));
    seen.own = { sent: sent.splice(0), says: at(<nobody>), aloud: one("#copied").textContent };

    await open(<busy>);
    await press(button(<busy>, "Move it"));
    choose(<busy>, "A chat of its own");
    await press(stream(<busy>).querySelector("form button"));
    seen.busy = { says: stream(<busy>).querySelector(".trouble").textContent, at: at(<busy>)[1],
                  form: select(<busy>).closest("form").hidden };
    """
    MOVES = ["Move it ..."]
    BOTH = [*MOVES, "Another title ..."]

    def test_a_task_says_where_it_is_worked_and_who_said_so(self):
        """What an agent wrote makes no element."""
        report = self.seen["report"]
        self.assertEqual(report["says"], [
            "Workstream", "Monthly <b>report</b>: The numbers of each month.",
            "Your agent put it there: It asks for <i>the numbers</i>."])
        self.assertEqual((report["bold"], report["buttons"]), (0, self.BOTH))
        self.assertEqual(report["order"][-2:], ["stream", "follows"])

    def test_beside_a_reply_stands_from_where_else_its_chat_has_tasks(self):
        """What was asked there can stand in the reply. Three are named, and none makes an element.
        A task without a reply says nothing of it."""
        self.assertEqual(self.seen["told"], {"says": [
            "Your agent wrote this in a chat that also has tasks from \"Office <b>move</b>\", "
            "\"Purchasing\", a chat without a title and 2 more. Look that nothing of them is in it "
            "before you send it."], "field": "It is in.", "bold": 0})
        self.assertEqual(self.seen["report"]["knows"], 0)

    def test_a_task_in_no_workstream_says_so(self):
        self.assertEqual(self.seen["small"], {"says": [
            "Workstream", "Your agent gave it a chat of its own: It is small."],
            "buttons": self.MOVES})
        self.assertEqual(self.seen["silent"], [
            "Workstream", "It has a chat of its own. Your agent was asked twice where it belongs, "
                          "and did not say."])
        self.assertEqual(self.seen["nobody"], {"says": [
            "Workstream", "It is in none yet. Your agent is asked once you hand the task to it."],
            "buttons": self.MOVES})

    def test_a_task_that_is_closed_is_not_moved_there(self):
        self.assertEqual(self.seen["shut"], {
            "says": ["Workstream", "Old matter", "You put it there."], "buttons": []})

    def test_the_form_has_the_open_ones_first_and_what_is_so_already_is_not_there(self):
        report, old = "1 \u00b7 Monthly <b>report</b>", "2 \u00b7 Old matter (finished)"
        self.assertEqual(self.seen["form"], {
            "choices": [report, "A new workstream", "A chat of its own", old],
            "fields": 0, "place": True, "sent": 0})
        self.assertEqual(self.seen["alone"], [report, "A new workstream", old])
        self.assertEqual(self.seen["next"], [report, "A new workstream", "A chat of its own", old])

    def test_a_new_one_needs_a_title(self):
        self.assertEqual(self.seen["asks"], 1)
        self.assertEqual(self.seen["empty"], {
            "sent": 0, "says": "There is no title in the field.", "place": True})
        moved = self.seen["moved"]
        self.assertEqual(moved["sent"], [["autopilot/workstreams/move", {
            "task": self.nobody, "new": "Office move"}]])
        self.assertEqual((moved["says"], moved["aloud"], moved["form"], moved["buttons"]),
                         (["Workstream", "Office move", "You put it there."],
                          f"Task {self.nobody} is in workstream Office move.", 0, self.BOTH))

    def test_a_task_goes_into_another_one_and_into_a_chat_of_its_own(self):
        there = self.seen["there"]
        self.assertEqual(there["sent"], [["autopilot/workstreams/move", {
            "task": self.nobody, "to": 1}]])
        self.assertEqual(there["says"][1:], [
            "Monthly <b>report</b>: The numbers of each month.", "You put it there."])
        self.assertEqual(self.seen["own"], {
            "sent": [["autopilot/workstreams/move", {"task": self.nobody, "to": None}]],
            "says": ["Workstream", "You gave it a chat of its own."],
            "aloud": f"Task {self.nobody} has a chat of its own."})

    def test_a_workstream_gets_another_title(self):
        self.assertEqual(self.seen["title"], ["Monthly <b>report</b>", True])
        self.assertEqual(self.seen["called"], {
            "sent": [["autopilot/workstreams/title", {"workstream": 1, "title": "Numbers"}]],
            "says": "Numbers: The numbers of each month.",
            "aloud": "The workstream is called Numbers."})

    def test_what_the_server_refuses_is_said_and_the_form_stays(self):
        busy = self.seen["busy"]
        self.assertIn("Stop it first", busy["says"])
        self.assertEqual((busy["at"], busy["form"]),
                         ("Numbers: The numbers of each month.", False))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Looks(Streams):
    READ_ONLY = True
    STEPS = SAYING + STREAM + """
    await open(<report>);
    seen.report = { says: at(<report>), buttons: pressable(<report>).length };
    """

    def test_a_page_that_only_reads_says_it_and_moves_nothing(self):
        self.assertEqual(self.seen["report"], {"says": [
            "Workstream", "Monthly <b>report</b>: The numbers of each month.",
            "Your agent put it there: It asks for <i>the numbers</i>."], "buttons": 0})


if __name__ == "__main__":
    unittest.main()
