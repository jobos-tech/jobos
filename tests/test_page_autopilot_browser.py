"""The view Autopilot of the server's page, in a headless Chrome: what stands under which heading,
what the person does there, and that nothing moves while they type.

What the view is given is held by `tests/test_autopilot_view.py`. No agent runs:
`tests/autopilot_case.py` plays it, and the page is driven as in `tests/test_autopilot_page.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import types
import unittest

from tests.autopilot_case import DONE, INSTRUCTIONS
from tests.clock_case import NOBODYS_ZONE
from tests.page_replies_case import minute
from tests.taking_case import due
from tests.test_autopilot_page import NEEDS, SEES, STEP, Piloted
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import ROUND

NEWS = "Something new has come. It is shown when you leave the field."
NOT_MINE = {"outcome": "not_mine", "reason": "Somebody has to <i>carry</i> it."}
FAR = "Can you  look at the shelves\nand " + "look at the shelves and " * 20 + "tell me?"
MINUTE = 60_000

VIEW = SEES + """
    const view = one("#view-autopilot");
    /* The links of the row that are in sight. */
    function row() {
      return texts(all("#views a"));
    }
    /* Go there. What the list of tasks said for a screen reader before is not of this view. */
    async function go() {
      all("#views a").filter(function (link) {
        return link.textContent.indexOf("Autopilot") === 0;
      })[0].click();
      await sleep(400);
      one("#copied").textContent = "";
    }
    /* The page asks by itself once a minute. */
    async function minute() {
      await sleep(61000);
    }
    function heads() {
      return texts(view.querySelectorAll("h2"));
    }
    function part(heading) {
      return Array.from(view.querySelectorAll(".part")).filter(function (one) {
        return visible(one) && one.querySelector("h2").textContent === heading;
      })[0];
    }
    function entry(heading, number) {
      return Array.from(part(heading).querySelectorAll(".entry")).filter(function (one) {
        return one.querySelector("h3 a").textContent === "Task " + number;
      })[0];
    }
    function entries(heading) {
      return !part(heading) ? null : Array.from(part(heading).querySelectorAll(".entry")).map(
        function (one) {
          return {
            head: one.querySelector("h3").textContent, asked: texts(one.querySelectorAll(".gist")),
            says: texts(one.querySelectorAll("p:not(.hint, .controls, .trouble, .words, .rank)")),
            words: texts(one.querySelectorAll(".words")),
            hint: texts(one.querySelectorAll(".hint")), markup: one.querySelectorAll("b, i").length,
            buttons: texts(one.querySelectorAll("button")),
            picks: Array.from(one.querySelectorAll("select")).filter(visible).map(
              function (field) { return field.value; }),
            trouble: texts(one.querySelectorAll(".trouble")).filter(Boolean) };
        });
    }
    function press_(heading, number, says) {
      const [found] = Array.from(entry(heading, number).querySelectorAll("button")).filter(
        function (one) { return visible(one) && one.textContent.indexOf(says) === 0; });
      if (!found) {
        throw new Error("task " + number + " has no " + says + " under " + heading);
      }
      return press(found);
    }
    async function pick(field, word) {
      field.focus();
      field.value = word;
      field.dispatchEvent(new Event("change", { bubbles: true }));
      await sleep(400);
    }
    /* Of the next request whose address has these words the answer comes once `free` is called.
       While `broken` stands in an address, the server answers that something is wrong with it. */
    const asks = window.fetch;
    let holds = null;
    let free = null;
    let broken = null;
    let ended = false;      // the key of the page holds no more
    function hold(words) {
      holds = { words: words, until: new Promise(function (done) { free = done; }) };
    }
    window.fetch = async function (address, more) {
      if (ended) {
        return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
      }
      if (broken && address.indexOf(broken) >= 0) {
        return new Response(JSON.stringify({ error: "server", message: "no room." }),
                            { status: 500 });
      }
      const held = holds && address.indexOf(holds.words) >= 0 ? holds : null;
      holds = held ? null : holds;
      const answer = await asks.call(window, address, more);
      if (!held) {
        return answer;
      }
      const text = await answer.text();
      await held.until;
      return new Response(text);
    };
    /* Where the keyboard's place is: the text of the element, or its identifier. */
    function place() {
      const at = document.activeElement;
      return at.id || at.textContent;
    }
"""


class Overseen(Piloted):
    """A page that goes to the view of a job whose autopilot is on."""

    BUDGET = 12 * MINUTE

    @classmethod
    def worked(cls, outcome, task=None, words=None, **more):
        """Have the task of a new message, or this one, handed over and come back with this. -> its
        number."""
        task = task or cls.another(**more)
        cls.store.autopilot.hand_over("acme", task, words, "page")
        cls.agent.will(task, outcome)
        cls.agent.work()
        return task

    @classmethod
    def another(cls, text="Can you count the shelves?", name="Dee Sample", **more):
        cls.numbers = getattr(cls, "numbers", 100) + 1
        chat = f"19:{cls.numbers}@thread.v2"
        return cls.ask(cls.numbers, text, name, chat, name, **more)

    @classmethod
    def due(cls, **said):
        """A task that the autopilot takes by itself. -> its number."""
        cls.clock.now += 1
        return due(cls.store, cls.another("Can you put <b>the numbers</b> into the sheet?"), **said)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FromAQuestionToItsEnd(Overseen):
    STEPS = VIEW + """
    seen.row = [row()];
    await go();
    seen.empty = { heads: heads(), title: one("#title").textContent, says: texts(
      view.querySelectorAll(".how p")), hint: texts(view.querySelectorAll(":scope > .hint")),
      needs: part("Needs you").textContent,
      link: view.querySelector(".hint a").getAttribute("href") };

    await change();
    await minute();
    seen.row.push(row());
    seen.asks = entries("Needs you");
    seen.link = entry("Needs you", <task>).querySelector("h3 a").getAttribute("href");
    seen.log = texts(part("The log").querySelectorAll(".entry"));
    seen.none = texts(part("Needs you").querySelectorAll(":scope > .hint"));

    /* Something new comes while the person types: nothing moves until they leave the field. */
    const typed = view.querySelector(".field input");
    seen.label = typed.labels[0].textContent;
    type(typed, "The north <b>one</b>.");
    const stood = [view.textContent, view.getBoundingClientRect().height,
                   typed.getBoundingClientRect().top];
    await minute();
    seen.nothing = [texts(view.querySelectorAll(".notes p")), one("#copied").textContent];
    await change();
    await minute();
    seen.still = [stood[0] === view.textContent, stood[1] === view.getBoundingClientRect().height,
                  stood[2] === typed.getBoundingClientRect().top,
                  texts(view.querySelectorAll(".notes p")), one("#copied").textContent, row()];
    typed.blur();
    await sleep(1500);
    seen.shown = [entries("Needs you").length, typed.value, texts(
      view.querySelectorAll(".notes p")), typed.isConnected];

    typed.focus();
    typed.form.requestSubmit();
    await sleep(600);
    seen.answered = [sent.splice(0), entries("Needs you").length, one("#copied").textContent,
                     place(), entries("Waits")];
    const beside = entry("Needs you", <step>).querySelector("input");
    type(beside, "Use the new address.");
    await press_("Needs you", <step>, "Yes, to this step");
    await press_("Needs you", <step>, "Yes, to this step");
    seen.beside = [sent.length, entries("Needs you")[0].trouble, beside.value];
    beside.value = " ";
    await sleep(3000);
    await press_("Needs you", <step>, "Yes, to this step");
    seen.sure = [sent.length, texts(entry("Needs you", <step>).querySelectorAll("button")),
                 entries("Needs you")[0].trouble];
    await press_("Needs you", <step>, "Yes, to this step");
    seen.yes = [sent.splice(0), entries("Needs you"), place()];

    await change();
    await minute();
    seen.runs = entries("Being worked");
    await press_("Being worked", <step>, "Stop");
    await press_("Being worked", <step>, "Stop");
    seen.stopped = [sent.splice(0), entries("Being worked").length, one("#copied").textContent];
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.step = cls.another("Can you mail it to Ben?")
        cls.changes = iter((
            lambda: cls.worked(NEEDS, cls.task), lambda: cls.worked(STEP, cls.step),
            cls.agent.begin))

    def test_the_row_has_the_view_and_says_how_much_needs_the_person(self):
        self.assertEqual([[text for text in row if text.startswith("Autopilot")]
                          for row in self.seen["row"]],
                         [["Autopilot"], ["Autopilot · 1 needs you"]])
        self.assertIn("Autopilot · 1 needs you", self.seen["still"][5], "the row waits as well")

    def test_a_view_with_nothing_in_it_says_how_it_begins(self):
        empty = self.seen["empty"]
        self.assertEqual((empty["title"], empty["heads"]), ("Acme Ltd, Autopilot",
                                                            ["Needs you", "The log"]))
        self.assertEqual(empty["says"], ["The autopilot of acme is on.",
                                         "Your agent works the tasks that you hand to it."])
        self.assertEqual(empty["hint"], ["To hand a task to your agent, open it under Tasks and "
                                         "choose Have it worked."])
        self.assertEqual(empty["needs"], "Needs youNothing needs you now.")
        self.assertEqual(empty["link"], "#job=acme&view=tasks")

    def test_a_question_stands_with_who_asked_what_and_a_field_for_the_answer(self):
        [asks] = self.seen["asks"]
        self.assertEqual((asks["head"], asks["asked"]), (f"Task {self.task} Ben Sample",
                                                         ["Can you count the shelves?"]))
        self.assertRegex(asks["says"][0], r"^Your agent asks you something \(\d\d:\d\d\)\.$")
        self.assertEqual((asks["words"], asks["buttons"], asks["trouble"]),
                         ([NEEDS["question"]], ["Answer"], []))
        self.assertEqual((self.seen["label"], self.seen["none"]), ("Your answer", []))
        self.assertEqual(self.seen["link"], f"#job=acme&view=tasks&task={self.task}")

    def test_the_log_says_when_what_was_decided_and_about_which_task(self):
        at = minute(self.clock.now)
        self.assertEqual(self.seen["log"][:4], [
            f"{at} Task {self.task} Asked you: it asks you something.",
            f"{at} Task {self.task} Given to a chat: turn 1 works it in chat 1.",
            f"{at} Task {self.task} Handed over: you asked for it.",
            f"{minute(self.clock.now - 60)} Switched on: you set it with a command."])

    def test_nothing_moves_while_the_person_types(self):
        self.assertEqual(self.seen["nothing"],
                         [["Your agent goes on with it in the same chat."], ""])
        text, height, top, notes, aloud, _ = self.seen["still"]
        self.assertEqual((text, height, top), (True, True, True))
        self.assertEqual((notes, aloud), ([NEWS], NEWS))
        many, typed, notes, there = self.seen["shown"]
        self.assertEqual((many, typed, there), (2, "The north <b>one</b>.", True))
        self.assertEqual(notes, ["Your agent goes on with it in the same chat."] * 2)

    def test_the_answer_goes_to_the_agent_and_the_next_entry_has_the_keyboards_place(self):
        sent, many, aloud, place, waits = self.seen["answered"]
        self.assertEqual(sent, [["autopilot/answer", {"turn": 1,
                                                      "words": "The north <b>one</b>."}]])
        self.assertEqual((many, aloud, place),
                         (1, "Your answer goes to your agent.", f"Task {self.step}"))
        self.assertEqual([one["head"] for one in waits], [f"Task {self.task} Ben Sample"])
        self.assertEqual((waits[0]["words"], waits[0]["markup"]), ([], 0))

    def test_a_yes_takes_no_words_with_it_and_says_so(self):
        self.assertEqual(self.seen["beside"], [
            0, ["Your agent would not read what you typed with a yes. Choose Answer to send it, or "
                "empty the field."], "Use the new address."])

    def test_a_yes_asks_once_more(self):
        self.assertEqual(self.seen["sure"], [0, ["Answer", "Yes, to this step?", "No"], []])
        sent, needs, place = self.seen["yes"]
        self.assertEqual((sent, needs, place),
                         ([["autopilot/answer", {"turn": 2, "words": "yes"}]], [], "title"))

    def test_what_is_being_worked_can_be_stopped(self):
        self.assertEqual([(one["head"], one["buttons"]) for one in self.seen["runs"]], [
            (f"Task {self.task} Ben Sample", ["Stop"]), (f"Task {self.step} Dee Sample", ["Stop"])])
        self.assertRegex(self.seen["runs"][0]["says"][0], r"^Your agent has it since \d\d:\d\d\.$")
        self.assertEqual(self.seen["runs"][0]["words"], ["The north <b>one</b>."])
        self.assertEqual(self.seen["stopped"], [
            [["autopilot/stop", {"turn": 4}]], 1, f"Task {self.step} is yours again."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TwoQuestions(Overseen):
    """The person does something at one entry and types into another one before the answer comes."""

    STEPS = VIEW + """
    await go();
    const first = entry("Needs you", <task>).querySelector("input");
    const other = entry("Needs you", <step>).querySelector("input");
    type(first, "The north one.");
    first.form.querySelector("button").click();
    type(other, "Not to Ben");
    await sleep(600);
    function news() {
      return Array.from(view.querySelectorAll(".entry.news")).map(function (one) {
        return one.querySelector("h3 a").textContent;
      });
    }
    seen.typing = [sent.splice(0).length, entries("Needs you").length, news(), other.value];
    /* From one field to the other: only the one that is typed into says that something came. */
    first.focus();
    await sleep(1500);
    seen.across = [entries("Needs you").length, news()];
    other.focus();
    await sleep(1500);
    other.blur();
    await sleep(1500);
    seen.left = [entries("Needs you").length, news(), other.value];
    await press_("Needs you", <step>, "No");
    seen.no = [sent.splice(0), entries("Needs you").length];
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.worked(NEEDS, cls.task)
        cls.step = cls.worked(STEP)

    def test_what_came_of_it_is_shown_once_they_have_left_the_field(self):
        self.assertEqual(self.seen["typing"], [1, 2, [f"Task {self.step}"], "Not to Ben"])
        self.assertEqual(self.seen["across"], [2, [f"Task {self.task}"]])
        self.assertEqual(self.seen["left"], [1, [], "Not to Ben"])

    def test_what_they_typed_goes_with_a_no(self):
        self.assertEqual(self.seen["no"], [
            [["autopilot/answer", {"turn": 2, "words": "No. Not to Ben"}]], 0])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhatWaits(Overseen):
    STEPS = VIEW + """
    await go();
    seen.stands = texts(view.querySelectorAll(".how p"));
    const change_ = view.querySelector(".commands");
    change_.open = true;
    seen.commands = texts(change_.querySelectorAll(".hint, code"));
    await press(change_.querySelector("button"));
    seen.copied = [wrote.slice(), one("#copied").textContent];
    seen.waits = entries("Waits");
    seen.list = getComputedStyle(part("Waits").querySelector(".entries")).listStyleType;

    await press_("Waits", <low>, "First");
    seen.first = [sent.splice(0), entries("Waits").map(function (one) {
      return [one.head, one.buttons, one.hint];
    }), one("#copied").textContent, place()];
    const urgency = entry("Waits", <plain>).querySelector("select");
    seen.labels = [urgency.labels[0].textContent, texts(urgency.options).length,
                   Array.from(urgency.options).map(function (one) { return one.value; })];
    await pick(urgency, "urgent");
    seen.ranked = [sent.splice(0), entries("Waits").map(function (one) {
      return [one.head, one.picks];
    }), document.activeElement === urgency, one("#copied").textContent];

    answers = { error: "server", message: "the disk is full." };
    await pick(urgency, "low");
    seen.trouble = [entries("Waits")[1].trouble, urgency.value];
    answers = null;
    sent.length = 0;
    urgency.value = "normal";
    urgency.dispatchEvent(new Event("change", { bubbles: true }));
    await pick(urgency, "low");
    seen.once = [sent.splice(0), urgency.value, entries("Waits")[2].trouble];

    /* Somebody sets another one with a command. What is selected here stays so. */
    select(entry("Waits", <plain>).querySelector("p").firstChild, 0, 8);
    await change();
    await minute();
    seen.command = [entries("Waits").map(function (one) { return one.picks; }), selected()];

    /* What was asked before the person did something is answered after it. */
    hold("/autopilot/view");
    await minute();
    await press_("Waits", <high>, "First");
    const heads_ = entries("Waits").map(function (one) { return one.head; });
    free();
    await sleep(400);
    seen.late = [heads_, entries("Waits").map(function (one) { return one.head; })];
    sent.length = 0;

    /* The view is left before the answer to a press comes. */
    hold("/autopilot/first");
    await press_("Waits", <low>, "First");
    location.hash = "#job=acme&view=tasks";
    await sleep(600);
    await go();
    await press_("Waits", <low>, "Not for the agent");
    seen.back = sent.splice(0);

    await press_("Waits", <plain>, "Not for the agent");
    seen.kept = [sent.splice(0), entries("Waits").map(function (one) { return one.head; }), place(),
                 one("#copied").textContent];
    await press_("Waits", <high>, "Not for the agent");
    seen.none = [part("Waits") === undefined, place()];

    broken = "/autopilot/view";
    await minute();
    seen.broken = [one("#said").textContent];
    broken = null;
    await minute();
    seen.broken.push(one("#said").textContent);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.clock.now += 60
        cls.store.taking.set("acme", "by-itself", a_day=3)
        cls.clock.now += 60
        cls.high = cls.due(urgency="high", size="small", by="2026-03-20")
        cls.plain = cls.due()
        cls.low = cls.due(urgency="low")
        cls.changes = iter([lambda: cls.store.taking.rank("acme", cls.low, "command",
                                                          size="large")])

    def test_it_says_which_way_and_how_many_of_today_and_which_commands_change_it(self):
        self.assertEqual(self.seen["stands"], [
            "The autopilot of acme is on.", "Your agent takes by itself what is work for it, and "
            "works the tasks that you hand to it.",
            "By itself it takes 3 a day at the most, and has taken 0 today.",
            "No agent looks at what colleagues ask just now, and without a look nothing is taken."])
        self.assertEqual(self.seen["commands"], [
            "Have it work only what you hand to it:",
            "jobos server autopilot acme takes handed-over",
            "Set how many it takes by itself in a day:", "jobos server autopilot acme --a-day 5",
            "Switch it off:", "jobos server autopilot acme off"])
        self.assertEqual(self.seen["copied"], [["jobos server autopilot acme takes handed-over"],
                                               "The text is on the clipboard."])

    def test_each_has_its_place_the_reason_and_what_can_be_done(self):
        waits = self.seen["waits"]
        self.assertEqual([(one["head"], one["picks"], one["hint"]) for one in waits], [
            (f"Task {self.high} Dee Sample", ["high", "small"],
             ["To be done by Friday, March 20."]),
            (f"Task {self.plain} Dee Sample", ["normal", "medium"], []),
            (f"Task {self.low} Dee Sample", ["low", "medium"], [])])
        self.assertEqual(self.seen["list"], "decimal")
        for one in waits:
            self.assertRegex(one["says"][0], r"^It waits since \d\d:\d\d, and your agent takes it "
                                             r"by itself\.$")
            self.assertEqual((one["asked"], one["markup"], one["buttons"]), (
                ["Can you put <b>the numbers</b> into the sheet?"], 0,
                ["First", "Not for the agent"]))

    def test_one_is_put_first(self):
        sent, waits, aloud, place = self.seen["first"]
        self.assertEqual(sent, [["autopilot/first", {"task": self.low}]])
        self.assertEqual(waits[0], [f"Task {self.low} Dee Sample", ["Not for the agent"],
                                    ["You put it first."]])
        self.assertEqual([head for head, *_ in waits[1:]],
                         [f"Task {self.high} Dee Sample", f"Task {self.plain} Dee Sample"])
        self.assertEqual((aloud, place), (f"Task {self.low} goes before the others.",
                                          f"Task {self.low}"), "the button has gone")

    def test_the_person_says_how_urgent_one_is(self):
        self.assertEqual(self.seen["labels"], ["Priority", 0, ["urgent", "high", "normal", "low"]])
        sent, waits, there, aloud = self.seen["ranked"]
        self.assertEqual(sent, [["autopilot/rank", {"task": self.plain, "urgency": "urgent"}]])
        self.assertEqual(waits, [[f"Task {self.low} Dee Sample", ["low", "medium"]],
                                 [f"Task {self.plain} Dee Sample", ["urgent", "medium"]],
                                 [f"Task {self.high} Dee Sample", ["high", "small"]]])
        self.assertEqual((there, aloud), (True, f"Priority of task {self.plain}: urgent."))

    def test_what_the_server_refuses_is_said_there_and_the_field_says_what_holds(self):
        self.assertEqual(self.seen["trouble"],
                         [["The server answered: the disk is full."], "urgent"])

    def test_two_choices_at_once_are_one_request_and_the_trouble_before_it_is_gone(self):
        self.assertEqual(self.seen["once"], [
            [["autopilot/rank", {"task": self.plain, "urgency": "normal"}]], "normal", []])

    def test_what_a_command_sets_is_shown_and_what_is_selected_stays(self):
        self.assertEqual(self.seen["command"], [
            [["low", "large"], ["high", "small"], ["normal", "medium"]], "It waits"])

    def test_an_answer_from_before_changes_nothing_that_came_after_it(self):
        after = [f"Task {task} Dee Sample" for task in (self.high, self.low, self.plain)]
        self.assertEqual(self.seen["late"], [after, after])

    def test_who_left_the_view_before_an_answer_came_can_go_on(self):
        self.assertEqual(self.seen["back"], [["autopilot/first", {"task": self.low}],
                                             ["autopilot/keep", {"task": self.low}]])

    def test_one_is_taken_away_and_the_one_before_it_has_the_keyboards_place(self):
        """It was the last one. After the only one the heading has it."""
        self.assertEqual(self.seen["kept"], [
            [["autopilot/keep", {"task": self.plain}]], [f"Task {self.high} Dee Sample"],
            f"Task {self.high}", f"Task {self.plain} is yours."])
        self.assertEqual(self.seen["none"], [True, "title"])

    def test_a_view_that_gets_no_answer_says_so_until_it_gets_one(self):
        self.assertEqual(self.seen["broken"], ["The server answered: no room.", ""])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhatCameBack(Overseen):
    STEPS = VIEW + """
    seen.row = row();
    await go();
    seen.heads = heads();
    seen.needs = entries("Needs you");
    seen.today = entries("Today");
    seen.took = texts(part("Today").querySelectorAll(":scope > .hint"));
    seen.far = entries("Today").filter(function (one) {
      return one.head.indexOf("Task <far> ") === 0;
    })[0];
    await change();
    await press_("Needs you", <gone>, "Have it worked again");
    await press_("Needs you", <gone>, "Have it worked again");
    seen.gone = [sent.splice(0).length, entries("Needs you").length,
                 texts(view.querySelectorAll(":scope > .trouble")), one("#copied").textContent];
    await press_("Needs you", <undone>, "Have it worked again");
    await press_("Needs you", <undone>, "Have it worked again");
    seen.trouble = texts(view.querySelectorAll(":scope > .trouble"));
    seen.again = [sent.splice(0), entries("Needs you").length, one("#copied").textContent];
    await press_("Needs you", <other>, "Done");
    await press_("Needs you", <other>, "Done");
    seen.closed = [sent.splice(0), entries("Needs you").length, one("#copied").textContent];
    await press_("Today", <did>, "Open again");
    seen.opened = [sent.splice(0), entries("Today")[0].buttons, one("#copied").textContent];
    entry("Needs you", <reply>).querySelector(".controls a").click();
    await sleep(600);
    seen.there = [location.hash, field(<reply>).value];
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.undone, cls.other = cls.worked(NOT_MINE, cls.task), cls.worked(NOT_MINE)
        cls.reply = cls.worked({"outcome": "draft", "reply": {"text": "All <b>40</b>."}})
        cls.gone = cls.worked(NOT_MINE)
        cls.changes = iter([lambda: cls.store.tasks.close("acme", cls.gone, "done", way="bot")])
        cls.far = cls.ask(90, FAR, "Dee Sample", ROUND, "Budget round")
        cls.worked(DONE, cls.far)
        cls.did = cls.worked({**DONE, "see": ["/home/ada/a.ods"]}, words="Week 51.")
        took = {"task": cls.did, "new": 12000, "output": 345, "missing": {"new": 0, "output": 0}}
        cls.store.usage.asked = lambda job, edges, state: {
            "what": [{"what": "autopilot", "worked": [took]}]}
        cls.addClassCleanup(delattr, cls.store.usage, "asked")

    def test_what_needs_the_person_has_the_words_of_the_agent_and_what_can_be_done(self):
        reply, undone, *_ = self.seen["needs"]
        self.assertEqual((reply["head"], reply["words"], reply["markup"], reply["buttons"]),
                         (f"Task {self.reply} Dee Sample", ["All <b>40</b>."], 0, ["Done"]))
        self.assertEqual(reply["says"][1:], ["The reply:"])
        self.assertRegex(undone["says"][0], r"^Your agent says that it is no work for an agent")
        self.assertEqual((undone["words"], undone["markup"], undone["buttons"]),
                         ([NOT_MINE["reason"]], 0, ["Have it worked again", "Done"]))
        self.assertIn("Autopilot · 3 need you", self.seen["row"])

    def test_of_a_long_message_the_beginning_is_shown_and_a_group_has_its_name(self):
        far = self.seen["far"]
        self.assertEqual(far["head"], f"Task {self.far} Dee Sample in Budget round")
        self.assertEqual(far["asked"], ["Can you " + "look at the shelves and " * 8 + "…"])

    def test_what_went_wrong_with_an_entry_that_has_gone_is_said_above(self):
        """The person closed the task in the bot, and this page did not know it yet."""
        sent, many, trouble, aloud = self.seen["gone"]
        self.assertEqual((sent, many, aloud), (1, 3, ""))
        self.assertEqual(trouble, [f"The server answered: Task {self.gone} is closed. Open it "
                                   "again, and then hand it over."])
        self.assertEqual(self.seen["trouble"], [], "it is gone with the next press")

    def test_a_reply_leads_to_where_it_is_changed_and_copied(self):
        self.assertEqual(self.seen["there"],
                         [f"#job=acme&view=tasks&task={self.reply}", "All <b>40</b>."])

    def test_what_is_done_today_stands_there_with_what_it_took(self):
        did, _ = self.seen["today"]
        self.assertRegex(did["says"][0], r"^Your agent did it \(\d\d:\d\d\)\.$")
        self.assertEqual((did["words"], did["buttons"]),
                         (["Week 51.", DONE["what"], "/home/ada/a.ods"], ["Open again"]))
        took = "It took 12,345 tokens of new input and output today."
        self.assertEqual((did["hint"][-1], self.seen["took"]), (took, [took]))

    def test_the_person_hands_over_again_closes_and_opens(self):
        self.assertEqual(self.seen["again"], [
            [["autopilot/work", {"task": self.undone}]], 2, f"Your agent has task {self.undone} "
                                                             "now."])
        self.assertEqual(self.seen["closed"], [
            [[f"tasks/{self.other}/close", {"why": "done"}]], 1, f"Task {self.other} is closed."])
        self.assertEqual(self.seen["opened"], [
            [[f"tasks/{self.did}/mine", {}]], [], f"Task {self.did} is open again, and it is "
                                                  "yours."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WithoutIt(Overseen):
    """A job that has it off, one of which it is switched off meanwhile, and a view that somebody
    opens by its address."""

    STEPS = VIEW + """
    seen.on = row();
    await go();
    await change();
    await minute();
    seen.off = [row(), texts(view.querySelectorAll(".how p")), entries("Needs you"), heads(),
                texts(view.querySelectorAll(":scope > .hint"))];
    view.querySelector(".commands").open = true;
    seen.commands = texts(view.querySelectorAll(".commands code"));
    await change();
    await minute();
    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    seen.leaves = row();
    await sleep(500);
    const change_ = view.querySelector(".commands");
    change_.open = true;
    seen.globex = [row(), one("#title").textContent, texts(view.querySelectorAll(".how p")),
                   heads(), texts(change_.querySelectorAll("code")),
                   texts(view.querySelectorAll(":scope > .hint"))];
    location.hash = "#job=acme&view=tasks";
    await sleep(500);
    seen.back = row();
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.worked(NEEDS, cls.task)
        cls.changes = iter((lambda: cls.store.autopilot.set("acme", on=False),
                            lambda: cls.store.autopilot.set("acme", on=True)))

    def test_the_row_has_the_view_while_it_is_on_and_no_longer(self):
        def there(row):
            return [text for text in row if text.startswith("Autopilot")]
        self.assertEqual([there(self.seen[key]) for key in ("on", "back")],
                         [["Autopilot · 1 needs you"]] * 2)
        self.assertEqual([there(self.seen[key][0]) for key in ("off", "globex")], [[], []])
        self.assertEqual(there(self.seen["leaves"]), [], "it goes with the job that has it")

    def test_a_view_that_is_open_then_says_so_and_offers_nothing_that_is_refused(self):
        _, says, needs, heads, hint = self.seen["off"]
        self.assertEqual((says, hint), (["The autopilot of acme is off."], []))
        self.assertEqual(([one["buttons"] for one in needs], heads[0]), ([[]], "Needs you"))
        self.assertEqual(self.seen["commands"], ["jobos server autopilot acme"])

    def test_a_job_that_never_had_it_says_so_and_which_command_shows_what_it_needs(self):
        self.assertEqual(self.seen["globex"][1:], [
            "globex, Autopilot", ["The autopilot of globex is off."], [],
            ["jobos server autopilot globex"], []])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ByTheClockOfTheJob(Overseen):
    """The person sets a time zone while the page is open. The browser is on UTC."""

    STEPS = VIEW + """
    function times() {
      return [entries("Needs you")[0].says[0], texts(part("The log").querySelectorAll(".at"))[0]];
    }
    await go();
    seen.before = times();
    all("#views a").filter(function (link) { return link.textContent === "Settings"; })[0].click();
    await sleep(400);
    type(all("#view-settings label").filter(function (one) {
      return one.textContent === "Time zone";
    })[0].control, "/*ZONE*/");
    await press(all("#view-settings button").filter(function (one) {
      return one.textContent === "Save";
    })[0]);
    await go();
    seen.after = times();
    """.replace("/*ZONE*/", NOBODYS_ZONE)

    @classmethod
    def filed(cls):
        super().filed()
        cls.worked(NEEDS, cls.task)

    def test_the_times_follow_it(self):
        here, there = minute(self.clock.now), minute(self.clock.now - 12 * 3600)
        self.assertNotEqual(here, there)
        self.assertEqual(self.seen["before"], [f"Your agent asks you something ({here}).", here])
        self.assertEqual([text[-7:] for text in self.seen["after"]], [f"{there}).", there])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooked(Overseen):
    """A page that only reads."""

    READ_ONLY = True
    STEPS = VIEW + """
    await go();
    seen.needs = entries("Needs you");
    seen.waits = entries("Waits");
    seen.fields = view.querySelectorAll("input, select").length;
    const lines_ = Array.from(part("The log").querySelectorAll(".entry"));
    seen.log = [texts(lines_), lines_[0].querySelectorAll("b").length];
    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    await sleep(500);
    seen.empty = [heads(), texts(view.querySelectorAll(":scope > .hint")),
                  texts(part("The log").querySelectorAll("code"))];
    ended = true;
    await minute();
    seen.ended = view.childNodes.length;
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.worked(STEP, cls.task)
        cls.store.taking.set("acme", "by-itself")
        cls.clock.now += 60
        cls.high = cls.due(urgency="high", by="2026-03-20")
        cls.clock.now += 60
        cls.left = cls.due(agent="no", agent_why="Somebody has\nto <b>carry</b> it.")
        cls.store.autopilot.set("globex", on=True, instructions=INSTRUCTIONS,
                                folder=str(cls.store.path.parent))
        for job in ("acme", "globex"):      # the clock is no reason to begin the view anew
            cls.store.job_settings.change(job, {"zone": "UTC"}, "command")

    def test_it_says_why_nothing_can_be_done_there_and_not_how_to_hand_something_over(self):
        self.assertEqual(self.seen["empty"], [
            ["Needs you", "The log"], [
                "This page only reads. To change something here, run jobos server page --open on "
                "the server's computer."],
            ["jobos server autopilot globex log --since 30d"]])

    def test_once_the_page_is_signed_out_nothing_of_it_is_left(self):
        self.assertEqual(self.seen["ended"], 0)

    def test_behind_a_line_of_the_log_stands_what_the_look_said(self):
        (left, takes, *_), markup = self.seen["log"]
        self.assertEqual(left.partition(" ")[2], (
            f"Task {self.left} Left to you: an agent cannot do it without you. Your agent says "
            "why: \"Somebody has to <b>carry</b> it.\""))
        self.assertEqual(takes.partition(" ")[2], "What it takes: by itself what is work for your "
                                                  "agent, from now on, as you set it with a "
                                                  "command.")
        self.assertEqual(markup, 0)

    def test_it_says_everything_and_has_no_control(self):
        [asks], [waits] = self.seen["needs"], self.seen["waits"]
        self.assertEqual((asks["words"], asks["buttons"]),
                         ([STEP["question"], STEP["hangs"], STEP["step"]], []))
        self.assertEqual((waits["buttons"], waits["hint"]), (
            [], ["Priority high, size medium. To be done by Friday, March 20."]))
        self.assertEqual(self.seen["fields"], 0)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OfAServerWithMore(Overseen):
    """What is for a later time, and the workstreams, where the records of those are there. The
    window is as narrow as a telephone."""

    WINDOW = (500, 900)
    STEPS = VIEW + """
    await go();
    seen.heads = heads();
    seen.later = entries("Later");
    seen.streams = Array.from(part("Workstreams").querySelectorAll(".entry")).map(function (one) {
      return [one.querySelector("h3").textContent, texts(one.querySelectorAll(".gist")),
              texts(one.querySelectorAll(".hint")), one.querySelectorAll("b").length,
              Array.from(one.querySelectorAll("a")).map(function (link) {
                return link.getAttribute("href");
              })];
    });
    await press_("Later", <task>, "Not for the agent");
    seen.kept = [sent.splice(0), entries("Later")];
    seen.wide = [document.documentElement.scrollWidth, document.documentElement.clientWidth,
      Array.from(view.querySelectorAll("*")).filter(visible).filter(function (one) {
        return one.getBoundingClientRect().right > document.documentElement.clientWidth;
      }).map(function (one) { return one.tagName + "." + one.className; })];
    """

    @classmethod
    def filed(cls):
        super().filed()
        turn = cls.store.autopilot.hand_over("acme", cls.task, None, "page")
        cls.worked({**NEEDS, "question": f"Is it {'/north' * 60}?"})
        cls.worked({**DONE, "see": ["/home/ada/" + "a" * 200]})
        cls.store.later = types.SimpleNamespace(told=lambda job: [
            {"task": cls.task, "turn": turn, "at": cls.clock.now + 3600, "zone": "UTC",
             "who": "you", "says": "Saturday 2026-03-14 15:00 UTC", "far": "in 1 hour"}]
            if cls.store.autopilot._turn("acme", turn)["state"] == "waits" else [])
        cls.store.workstreams = types.SimpleNamespace(told=lambda job: [
            {"title": "The <b>returns</b>", "covers": "Sheets of the north.", "state": "open",
             "tasks": [9, 8, 7, 5, 4, 2],
             "called": "JobOS acme, workstream 1, 2026-03-14 10:30:00"},
            {"title": "The move", "covers": "", "state": "finished", "tasks": [3], "called": ""}])
        for name in ("later", "workstreams"):
            cls.addClassCleanup(delattr, cls.store, name)

    @classmethod
    def worked(cls, outcome, task=None, **more):
        """The task that is for later waits, so it begins no turn."""
        ready = cls.store.autopilot.ready
        cls.store.autopilot.ready = lambda pilot, job: [
            turn for turn in ready(pilot, job) if turn["task"] != cls.task]
        try:
            return super().worked(outcome, task, **more)
        finally:
            cls.store.autopilot.ready = ready

    def test_they_have_headings_of_their_own_in_their_place(self):
        self.assertEqual(self.seen["heads"],
                         ["Needs you", "Later", "Workstreams", "Today", "The log"])

    def test_what_is_for_later_says_when_and_can_be_taken_away(self):
        [later] = self.seen["later"]
        self.assertEqual((later["says"], later["buttons"]), (
            ["It begins Saturday 2026-03-14 15:00 UTC, in 1 hour."], ["Not for the agent"]))
        self.assertEqual(self.seen["kept"], [[["autopilot/keep", {"task": self.task}]], None])

    def test_an_open_workstream_leads_to_its_newest_tasks(self):
        self.assertEqual(self.seen["streams"], [[
            "The <b>returns</b>", ["Sheets of the north."],
            ["Task 9, Task 8, Task 7, Task 5, Task 4 and 1 more",
             "Its chat in Hermes: JobOS acme, workstream 1, 2026-03-14 10:30:00"], 0,
            [f"#job=acme&view=tasks&task={task}" for task in (9, 8, 7, 5, 4)]]])

    def test_nothing_is_wider_than_the_window(self):
        has, window, wide = self.seen["wide"]
        self.assertEqual((has, wide), (window, []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OfANewerServer(Overseen):
    """A page that stayed open while its server was brought up to date, and is given what its
    scripts were not made for."""

    STEPS = VIEW + """
    let newer = null;       // what the newer server does to an answer for this view
    const gives = window.fetch;
    window.fetch = async function (address, more) {
      const answer = await gives.call(window, address, more);
      if (!newer || address.indexOf("/autopilot/view") < 0) {
        return answer;
      }
      const found = await answer.json();
      newer(found);
      return new Response(JSON.stringify(found));
    };
    function waiting() {
      return entries("Waits").map(function (one) { return [one.head, one.buttons]; });
    }
    newer = function (found) {
      found.needs[0].can.push("lend");
      found.waits[0].can.unshift("lend");
    };
    await go();
    seen.known = [heads(), entries("Needs you").map(function (one) { return one.buttons; }),
                  waiting()];

    /* What cannot be shown at all comes in the answer to something that was pressed. */
    newer = function (found) { delete found.waits[0].can; };
    await press_("Waits", <low>, "First");
    delete seen.fault;      // the browser's word about it
    seen.half = waiting();
    await minute();
    seen.whole = waiting();
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.worked(STEP, cls.task)
        cls.store.taking.set("acme", "by-itself")
        cls.clock.now += 60
        cls.high, cls.low = cls.due(urgency="high"), cls.due(urgency="low")

    def test_a_word_that_it_does_not_know_has_no_button_and_costs_no_other(self):
        self.assertEqual(self.seen["known"], [
            ["Needs you", "Waits", "The log"], [["Answer", "Yes, to this step", "No"]],
            [[f"Task {task} Dee Sample", ["First", "Not for the agent"]]
             for task in (self.high, self.low)]])

    def test_a_list_that_did_not_come_about_comes_with_the_next_answer(self):
        """That one is the same as the one before it, and nothing else would bring the order in
        which the tasks begin now."""
        first, last = (f"Task {task} Dee Sample" for task in (self.high, self.low))
        self.assertEqual([[head for head, _ in self.seen[when]] for when in ("half", "whole")],
                         [[first, last], [last, first]])


if __name__ == "__main__":
    unittest.main()
