"""What the page changes, in a headless Chrome, and that the page of a sign-in which only reads
changes nothing.

The page sends a change to a real server here, which holds it against its own list, so these tests
hold the two together. What the server lets through and what it refuses is in
`tests/test_page_changes.py`, and how a view sends a change in `tests/test_page_views_browser.py`,
whose way of driving the page this module uses.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import itertools
import re
import unittest

from jobos.server import page
from jobos.server.tasks import TasksError
from tests.autopilot_case import Agent
from tests.taking_case import CAME, overseen
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNREACHABLE, filed
from tests.test_page_views_browser import SIGNED_OUT, Viewed
from tests.test_server_tasks import Clock

# What the buttons of an open task say, and what they say while the first of them asks.
BUTTONS = ["No reply needed", "Done", "I do it myself", "I wait for somebody", "The same as ..."]
ASKS = ["No reply needed?", *BUTTONS[1:]]

LIST = """
    /* Every request that is no read, with its address and its body. Its answer waits for `hold`. */
    const sent = [];
    let hold = null;
    window.fetch = async function (address, more) {
      const answer = await real.call(window, address, more);
      if (more && more.method && more.method !== "GET") {
        sent.push([more.method + " " + address, JSON.parse(more.body)]);
        await hold;
      }
      return answer;
    };
    function tasks() {
      return Array.from(document.querySelectorAll("#open .task"));
    }
    function number(task) {
      return task.querySelector(".number").textContent;
    }
    function line(task) {
      return tasks().filter(function (one) { return number(one) === task; })[0]
        .querySelector(".line");
    }
    function button() {
      return document.querySelector("#open .dismiss button");
    }
    /* What of the controls of the open task is in sight. */
    function controls(kind) {
      return Array.from(document.querySelectorAll("#open .dismiss " + kind)).filter(
        function (one) { return one.checkVisibility(); });
    }
    /* What stands in the view of the tasks, and what was sent since the last look at it. */
    function stands() {
      const place = document.activeElement;
      const within = place.closest(".task");
      const trouble = document.querySelector("#open .dismiss .trouble");
      return {
        tasks: tasks().map(number),
        open: tasks().filter(function (one) { return one.querySelector(".whole"); }).map(number),
        named: words().task || null,
        says: controls("button").map(function (one) { return one.textContent; }),
        looks: controls("button").map(function (one) { return one.className; }),
        grayed: document.querySelectorAll("#view-tasks button:disabled").length,
        command: controls("code").length,
        trouble: trouble && [trouble.textContent, trouble.getAttribute("role")],
        link: links().find(function (one) { return /view=tasks/.test(one.hash); }).textContent,
        place: within ? [number(within), place.className] : place.id,
        sent: sent.splice(0)
      };
    }
    async function opens(task) {
      line(task).click();
      await sleep(300);
      return stands();
    }
    /* The two clicks that dismiss the task which is open. The button takes the second one half a
       second after the first. */
    async function meant() {
      button().click();
      await sleep(500);
      button().click();
    }
    async function confirmed() {
      button().focus();
      await meant();
      await sleep(500);
      return stands();
    }
    async function dismissed(task) {
      await opens(task);
      return confirmed();
    }
    await begun();
    await until("the tasks", function () { return tasks().length; });
"""


class Dismissing(Viewed):
    """The view of the tasks of a job. A class names the tasks that it files (`FILED`), each by the
    key under which the steps and the tests have its number, and with a draft where it says so."""

    START = "job=acme&view=tasks"
    FILED = ()

    @classmethod
    def records(cls):
        super().records()
        clock = Clock()
        for number, (key, drafted) in enumerate(cls.FILED):
            task = filed(cls.store, clock, cls.who["laptop"], 20 + number, f"About the {key}?")
            if drafted:
                cls.store.tasks.draft("acme", task, "It is attached.")
            cls.who[key] = str(task)

    @classmethod
    def steps(cls):
        return LIST + cls.STEPS

    def numbers(self, *keys):
        return [self.who[key] for key in keys]

    def stands(self, step, **wanted):
        found = self.seen[step]
        self.assertEqual({name: found[name] for name in wanted}, wanted, step)

    def change(self, key):
        return [f"POST /v1/owner/jobs/acme/tasks/{self.who[key]}/close", {"why": "dismissed"}]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Dismissed(Dismissing):
    """Four tasks, two of them with a draft. They stand in the order invoice, report, chart, task,
    and all of them are dismissed: one from the middle, the last, one while the keyboard's place is
    elsewhere, and the only one."""

    FILED = (("invoice", True), ("report", True), ("chart", False))

    STEPS = """
    window.stamp = "the first document";
    seen.before = stands();
    seen.opened = await opens(WHO.report);
    button().focus();
    /* Whether the browser is left to do what a key is for: one that goes down on the button, and
       one that is held there and repeats. */
    seen.keys = [["Enter", false], ["Enter", true], ["Tab", true]].map(function (key) {
      return button().dispatchEvent(new KeyboardEvent("keydown",
        { key: key[0], repeat: key[1], bubbles: true, cancelable: true }));
    });
    button().click();
    seen.asks = stands();
    await sleep(2900);
    seen["asks still"] = stands();
    await sleep(200);
    seen["asks no more"] = stands();

    /* A double click, and a third click just before the half second is over. */
    button().click();
    button().click();
    seen.double = stands();
    await sleep(490);
    button().click();
    await sleep(2410);
    seen["double still"] = stands();
    await sleep(200);
    seen["double no more"] = stands();

    /* Three quick clicks, one just after the half second, and one more while the answer to the
       change is on its way, at once and later. */
    let answer;
    hold = new Promise(function (come) { answer = come; });
    button().click();
    button().click();
    button().click();
    await sleep(510);
    seen.quick = stands();
    button().click();
    button().click();
    await sleep(500);
    seen["on its way"] = stands();
    await sleep(3000);
    button().click();
    await sleep(100);
    seen["still on its way"] = stands();
    answer();
    await sleep(500);
    seen.middle = stands();

    seen.last = await dismissed(WHO.task);
    await opens(WHO.chart);
    byId("again").focus();
    await meant();
    await sleep(500);
    seen.elsewhere = stands();
    seen.only = await dismissed(WHO.invoice);
    seen.awaited = byId("awaited").textContent;
    /* When the test's own clock stood, as the page writes it. */
    const read = new Date((await (await real.call(window, "/v1/owner/jobs/acme/tasks",
      { headers: { Authorization: "Bearer " + JSON.parse(kept()).key } })).json()).last * 1000);
    seen.read = [{ weekday: "long", month: "long", day: "numeric" },
                 { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }].map(function (form) {
      return new Intl.DateTimeFormat(undefined, form).format(read);
    }).join(" at ");
    seen.stamp = window.stamp;
    """

    def test_a_task_that_is_open_has_the_button_and_no_command(self):
        self.stands("before", tasks=self.numbers("invoice", "report", "chart", "task"),
                    link="Tasks · 2 ready", says=[], sent=[])
        self.stands("opened", open=self.numbers("report"), named=self.who["report"],
                    says=BUTTONS, grayed=0, command=0, trouble=["", "alert"], sent=[])

    def test_no_reply_needed_takes_the_task_out_of_the_list_without_a_reload(self):
        self.stands("middle", tasks=self.numbers("invoice", "chart", "task"), open=[], named=None,
                    link="Tasks · 1 ready")
        self.stands("last", tasks=self.numbers("invoice", "chart"), named=None,
                    link="Tasks · 1 ready")
        self.stands("only", tasks=[], named=None, link="Tasks")
        self.assertEqual(self.seen["awaited"], "Nothing waits for you. The last message was read "
                         f"on {self.seen['read']}.")
        self.assertEqual(self.seen["stamp"], "the first document")

    def test_the_record_of_changes_has_one_line_for_each_that_names_the_page(self):
        self.assertEqual([(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("acme")],
                         [("page", "task_closed", number)
                          for number in self.numbers("invoice", "chart", "task", "report")])

    def test_one_click_closes_nothing_and_neither_does_a_second_one_after_three_seconds(self):
        for step, says in (("asks", ASKS), ("asks still", ASKS), ("asks no more", BUTTONS),
                           ("double", ASKS)):
            self.stands(step, says=says, open=self.numbers("report"), sent=[],
                        tasks=self.numbers("invoice", "report", "chart", "task"))

    def test_a_double_click_asks_and_does_not_confirm(self):
        """No click in the half second after the first one does anything. The button goes on asking
        until three seconds after the first."""
        for step, says in (("double", ASKS), ("double still", ASKS), ("double no more", BUTTONS),
                           ("quick", ASKS)):
            self.stands(step, says=says, open=self.numbers("report"), sent=[],
                        tasks=self.numbers("invoice", "report", "chart", "task"))

    def test_enter_that_is_held_down_on_the_button_is_one_click(self):
        """A browser clicks anew each time that Enter repeats, so one long press would both ask and
        confirm. Tab leads on from the button while it is held."""
        self.assertEqual(self.seen["keys"], [True, False, True])

    def test_three_quick_clicks_and_one_after_the_half_second_send_one_change(self):
        """And a click sends none while the answer is on its way, however long that takes."""
        self.stands("on its way", sent=[self.change("report")], grayed=0,
                    open=self.numbers("report"))
        self.stands("still on its way", sent=[], grayed=0, open=self.numbers("report"))
        self.stands("middle", sent=[])

    def test_the_keyboards_place_goes_to_the_task_beside_the_one_that_is_gone(self):
        """To the next one, and to the one before where the last one is gone. Where the list is
        empty it goes to the heading of the page."""
        self.stands("on its way", place=[self.who["report"], "quiet"])
        self.stands("middle", place=[self.who["chart"], "line"])
        self.stands("last", place=[self.who["chart"], "line"])
        self.stands("only", place="title")

    def test_the_keyboards_place_stays_where_it_is_outside_the_task(self):
        self.stands("elsewhere", place="again")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Refused(Dismissing):
    """Changes that go wrong. The server refuses the first two, as it does for a task that its
    records no longer have."""

    FILED = (("report", True), ("chart", False))
    REFUSED = "this job has no task of that number"

    STEPS = """
    seen.refused = await dismissed(WHO.report);
    button().click();
    seen["asks again"] = stands();
    await sleep(2900);
    seen["asks still"] = stands();
    button().click();
    await sleep(500);
    seen["refused again"] = stands();
    /* The question of the minute is asked in between. */
    await sleep(61000);
    seen.later = stands();

    /* The person looks at another view while the answer is on its way, which never comes. */
    const answers = window.fetch;
    window.fetch = function (address, more) {
      if (more && more.method === "POST") {
        sent.push("a change without an answer");
        return new Promise(function () { });
      }
      return answers(address, more);
    };
    await meant();
    await chosen("Timeline");
    await chosen("Tasks");
    await sleep(3000);
    seen.left = stands();
    await meant();
    seen.anew = stands();
    await sleep(3100);

    /* The person opens another task while the answer is on its way. */
    window.fetch = answers;
    await chosen("Timeline");
    await chosen("Tasks");
    let answer;
    hold = new Promise(function (come) { answer = come; });
    await meant();
    await sleep(300);
    seen.meanwhile = await opens(WHO.chart);
    line(WHO.chart).focus();
    answer();
    await sleep(500);
    seen.another = stands();

    /* The server closes the task, and its answer is lost. */
    window.fetch = async function (address, more) {
      const answer = await answers(address, more);
      if (more && more.method === "POST") {
        throw new TypeError("Failed to fetch");
      }
      return answer;
    };
    seen.lost = await confirmed();
    seen.stated = line(WHO.chart).querySelector(".stands").textContent;
    seen.hidden = document.querySelector("#open .dismiss").hidden;

    window.fetch = answers;
    await opens(WHO.task);
    window.fetch = async function (address, more) {
      return more && more.method === "POST"
        ? new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 })
        : answers(address, more);
    };
    await meant();
    await sleep(500);
    seen.out = Object.assign(sight(), { kept: kept(), tasks: tasks().length });
    """

    @classmethod
    def records(cls):
        super().records()
        close, refusals = cls.store.tasks.close, [TasksError("not_found", cls.REFUSED)] * 2

        def closed(*args, **more):
            if refusals:
                raise refusals.pop()
            return close(*args, **more)
        cls.instead(cls.store.tasks, "close", closed)

    def test_a_change_that_is_refused_leaves_the_task_open_and_says_so_in_its_block(self):
        """The sentence is the server's, and it is announced. It stands there until the person
        tries again."""
        said = [f"The server answered: {self.REFUSED}.", "alert"]
        for step in ("refused", "refused again", "later"):
            self.stands(step, open=self.numbers("report"), named=self.who["report"],
                        says=BUTTONS, trouble=said, place=[self.who["report"], "quiet"],
                        tasks=self.numbers("report", "chart", "task"))

    def test_after_a_refusal_the_button_asks_anew_for_three_seconds(self):
        for step in ("asks again", "asks still"):
            self.stands(step, says=ASKS, trouble=["", "alert"], sent=[])

    def test_a_button_whose_answer_never_came_takes_a_click_when_the_view_is_chosen_again(self):
        self.stands("left", says=BUTTONS, sent=["a change without an answer"])
        self.stands("anew", sent=["a change without an answer"])

    def test_a_task_that_was_opened_meanwhile_stays_open(self):
        self.stands("meanwhile", sent=[self.change("report")])
        self.stands("another", tasks=self.numbers("chart", "task"), open=self.numbers("chart"),
                    named=self.who["chart"], says=BUTTONS,
                    place=[self.who["chart"], "line"])

    def test_a_change_whose_answer_was_lost_is_shown_as_the_server_has_it(self):
        """The page asks for the list after a trouble too, because the server can have made the
        change before the answer was lost."""
        self.stands("lost", trouble=[UNREACHABLE, "alert"], open=self.numbers("chart"))
        self.assertEqual((self.seen["stated"], self.seen["hidden"]),
                         ("closed: it was dismissed", True))

    def test_a_key_that_the_server_does_not_know_signs_the_page_out(self):
        out = self.seen["out"]
        self.assertEqual((out["said"], out["views"], out["row"], out["kept"], out["tasks"]),
                         (SIGNED_OUT, [], None, None, 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class BothKinds(Dismissing):
    """One tab, in which the addresses of `jobos server page` and of `jobos server page
    --read-only` are opened by turns, each with the same task open."""

    START = "job=acme&view=tasks&task=TASK"

    STEPS = """
    await until("the open task", function () { return document.querySelector("#open .whole h3"); });
    /* The name in the head as it is shown, with what stands beside it. */
    function head() {
      return document.querySelector("header .name").innerText.split(/\\s+/).join(" ").trim();
    }
    function next(address) {
      return ticket("ticket=" + address + "&job=acme&view=tasks&task=" + WHO.task);
    }
    seen.at = (seen.at || 0) + 1;
    const step = ["", "changes", "reads", "changes again", "reads again"][seen.at];
    seen[step] = Object.assign(stands(), { head: head(),
      reads: document.body.innerText.match(/reads only|only reads/g) || [] });
    if (seen.at < 4) {
      await next(["/*READS*/", "/*CHANGES*/", "/*READS AGAIN*/"][seen.at - 1]);
    }
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    byId("again").click();
    await sleep(500);
    seen.out = { head: head(), said: byId("said").textContent };
    """

    @classmethod
    def records(cls):
        super().records()
        cls.START = cls.START.replace("TASK", cls.who["task"])

    @classmethod
    def steps(cls):
        steps = super().steps()
        for name, read_only in (("READS", True), ("CHANGES", False), ("READS AGAIN", True)):
            steps = steps.replace(f"/*{name}*/", cls.service.page.ticket(read_only))
        return steps

    COMMAND = {"says": ["Copy the command"], "looks": ["button"], "command": 1,
               "head": "JobOS reads only", "reads": ["reads only", "only reads"]}
    # There is no other task here that could be the same thing.
    BUTTON = {"says": BUTTONS[:-1], "looks": ["quiet"] * 4, "command": 0, "head": "JobOS",
              "reads": []}

    def test_a_read_only_ticket_after_one_that_changes_takes_every_control_away(self):
        """The command stands in the place of the button, and the head says why. A page that may
        change something says nowhere that it reads only."""
        self.stands("changes", open=self.numbers("task"), **self.BUTTON)
        for step in ("reads", "reads again"):
            self.stands(step, open=self.numbers("task"), grayed=0, **self.COMMAND)

    def test_a_ticket_that_changes_after_a_read_only_one_brings_them(self):
        self.stands("changes again", open=self.numbers("task"), **self.BUTTON)

    def test_a_button_that_takes_something_away_stands_back(self):
        """It has the lighter style of Look again. The dark one is for what the person is meant to
        press, as the button that copies the command is."""
        self.assertEqual([self.seen[step]["looks"] for step in ("changes", "reads")],
                         [["quiet"] * 4, ["button"]])

    def test_a_page_that_is_signed_out_does_not_say_that_it_reads(self):
        self.assertEqual(self.seen["out"], {"head": "JobOS", "said": SIGNED_OUT})


class Walked(Dismissing):
    """Every view of the page, each opened from the row, and in it every button and every box that
    is there or that comes while the others are pressed. A view that is added to `VIEWS` is walked
    as well. The autopilot of the job is on, because its view has no link where it is off, and each
    list of that view has something.

    It presses what is out of sight as well, and some of that is for a turn of the agent. So the
    agent was at the two tasks that are there from the beginning."""

    FILED = (("report", True),)
    BUDGET = 300_000
    START = f"job=acme&view=tasks&task=TASK&day=2026-03-14&client=CLIENT&at={DAY + 8 * 3600 + 900}"

    STEPS = """
    /* What a person can press. A box can act at once, as a button does, and so can a line that
       opens something. */
    const PRESSED = ["button", "[role=button]", "input[type=checkbox]", "input[type=radio]",
                     "summary"].map(function (kind) {
      return "header " + kind + ", main > .view:not([hidden]) " + kind;
    }).join(", ");
    /* From the last to the first, so that what is within something that is open is pressed before
       the button that closes it. A button that says something else afterward can be one that asks
       whether it is meant, and is pressed again once it takes a click, after half a second. */
    async function pressed() {
      const done = new Set();
      const names = [];
      for (;;) {
        const button = Array.from(document.querySelectorAll(PRESSED)).reverse().find(
          function (one) { return !done.has(one); });
        if (!button) {
          return names;
        }
        if (names.length === 200) {
          throw new Error("there is no end of buttons: " + names.slice(-5).join(", "));
        }
        const says = button.textContent;
        done.add(button);
        names.push(says);
        button.click();
        if (button.isConnected && button.textContent !== says) {
          await sleep(500);
          button.click();
        }
        /* No button takes a press in the half second after another one. */
        await sleep(600);
      }
    }
    await until("the open task", function () { return document.querySelector("#open .whole h3"); });
    seen.sent = {};
    seen.pressed = {};
    for (const link of links()) {
      link.click();
      await sleep(1000);
      const view = words().view;
      if (view === "autopilot") {
        const lists = Array.from(byId("view-autopilot").querySelectorAll(".part"));
        seen.lists = lists.filter(function (part) { return part.querySelector(".entry"); }).map(
          function (part) { return part.querySelector("h2").textContent; });
        seen.fields = byId("view-autopilot").querySelectorAll("input, select").length;
      }
      seen.pressed[view] = await pressed();
      seen.sent[view] = sent.splice(0);
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.START = cls.START.replace("TASK", cls.who["task"]).replace(
            "CLIENT", cls.who["laptop"])
        clock, numbers = Clock(), itertools.count(60)
        cls.overseen = overseen(cls, lambda: filed(
            cls.store, clock, cls.who["laptop"], next(numbers), "Can you count the shelves?"))
        agent = Agent(cls.store, cls.root)
        for task in map(int, cls.numbers(cls, "task", "report")):
            cls.store.autopilot.hand_over("acme", task, None, "page")
            agent.will(task, CAME["undone"])
            agent.work()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ReadsOnly(Walked):
    """The walk on a page whose sign-in changes nothing."""

    READ_ONLY = True

    def test_a_read_only_page_has_no_control_that_changes_something(self):
        """The page sends no request but reads from the sign-in on, whatever is pressed."""
        self.assertEqual({view: sent for view, sent in self.seen["sent"].items() if sent}, {})

    def test_the_walk_is_through_every_view_and_presses_what_is_in_it(self):
        views = re.findall(r'\{ name: "(\w+)",', page.file("page.js").decode())
        self.assertEqual(list(self.seen["pressed"]), views)
        self.assertLessEqual({"Play from here", "Keys"}, set(self.seen["pressed"]["timeline"]))
        self.assertEqual(self.seen["pressed"]["tasks"].count("Copy the command"), 2 * 2,
                         "two for each task, which the walk opens, and one of the two is hidden")
        self.assertEqual(self.seen["pressed"]["computers"], ["Copy the command"] * 3)

    def test_each_list_of_the_autopilot_has_something_and_nothing_to_change_it_with(self):
        self.assertEqual(self.seen["lists"],
                         ["Needs you", "Being worked", "Waits", "Today", "The log"])
        self.assertEqual((self.seen["pressed"]["autopilot"], self.seen["fields"]),
                         (["Copy"] * 4 + ["Commands that change this"], 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class MayChange(Walked):
    """The same walk on a page that may change something. It meets the control that does, so it
    would meet one on a page that only reads."""

    def test_the_walk_meets_the_controls_that_change_something(self):
        """It leaves the keyboard's place in the field for a name, and with that a task stays open
        that is done. So it comes to the button that calls a reply wrong as well."""
        self.assertEqual(self.addresses("tasks"), {
            *(f"tasks/{self.who[key]}/{change}" for key in ("task", "report")
              for change in ("mine", "chat", "close", "wrong", "same")),
            "autopilot/work", "autopilot/stop", "autopilot/answer", "autopilot/workstreams/move"})

    def test_it_meets_those_of_the_autopilot_in_each_of_its_lists(self):
        """From the last to the first: a button that takes a task out of a list takes the others of
        that task along. That each of them does what it says is in
        `tests/test_page_autopilot_browser.py`."""
        self.assertEqual(self.addresses("autopilot"), {
            f"tasks/{self.overseen['done']}/mine", f"tasks/{self.overseen['undone']}/close",
            f"tasks/{self.overseen['reply']}/close",
            "autopilot/keep", "autopilot/stop", "autopilot/answer"})
        self.assertGreater(self.seen["fields"], 0)

    def addresses(self, view):
        """Where the walk sent something from a view."""
        return {address.removeprefix("POST /v1/owner/jobs/acme/")
                for address, _ in self.seen["sent"][view]}

    def test_the_view_of_the_computers_has_no_more_controls_than_with_the_other_key(self):
        self.assertEqual((self.seen["pressed"]["computers"], self.seen["sent"]["computers"]),
                         (["Copy the command"] * 3, []))


if __name__ == "__main__":
    unittest.main()
