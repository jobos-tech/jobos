"""Whose each task is, on the page's view of tasks, as a headless Chrome shows it: the headings with
their tasks, what a line says of its task, what was set aside and why, the ways out and back, and
what the person says of one chat.

The server, the Chrome and the lines of the test's own that press the page's buttons are those of
`tests/test_page_tasks_browser.py`. Every message here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import ADA, MARKUP, PLANS, ROUND, TITLE, Tasked
from tests.test_server_tasks import delivery, read, said

CHAT = "https://chat.example/l/chat/19:round@thread.v2/0"

HEADS = """
    /* The headings of a list, each with the numbers of the tasks under it. */
    function heads(selector) {
      const found = [];
      Array.from(one(selector).children).forEach(function (item) {
        if (item.matches(".task")) {
          found[found.length - 1].push(item.querySelector(".number").textContent);
        } else {
          found.push([item.textContent.replace(/\\u00a0/g, " ")]);
        }
      });
      return found;
    }
    /* What stands in the line of each task, by the number of the task. */
    function told(name) {
      return Object.fromEntries(all("#open .task").map(function (task) {
        return [task.querySelector(".number").textContent,
                task.querySelector(".line ." + name).textContent];
      }));
    }
"""


def put(tasks, task, state, **columns):
    """Bring a task into a state, with what the records keep of it there."""
    with tasks._write() as db:
        tasks.put(db, task, state, tasks.clock(), **columns)


def linked(tasks, chat, **columns):
    """Keep of a conversation what its reader said of it."""
    names = ", ".join(f"{name} = ?" for name in columns)
    with tasks._write() as db:
        db.execute(f"UPDATE conversations SET {names} WHERE id = ?", (*columns.values(), chat))


class Shown(Tasked):
    """A view of tasks with the steps that read its headings before a class takes its own."""

    @classmethod
    def steps(cls):
        steps = HEADS + cls.STEPS
        for name in sorted(vars(cls), key=len, reverse=True):
            value = getattr(cls, name)
            if isinstance(value, int) and name.islower():
                steps = steps.replace(f"<{name}>", str(value))
        return steps

    def named(self, *names):
        return [str(getattr(self, name)) for name in names]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Headed(Shown):
    """The list of a job with tasks in every state, on whose list an agent works, and that of a job
    on which none does."""

    STEPS = """
    /* The page's clock: a minute after the last of the messages came, or some days later. */
    const real = Date.now;
    async function after(days) {
      Date.now = function () { return (<last> + 60 + days * 86400) * 1000; };
      one("#again").click();
      await sleep(300);
    }
    await after(0);
    seen.heads = heads("#open");
    seen.tags = all("#open > :not(.task) > *").map(function (part) { return part.tagName; });
    ["who", "where", "words", "stands"].forEach(function (name) {
      seen[name] = told(name);
    });
    seen.today = told("came");
    seen.isolated = all("#open .line .who, #open .line .where, #open .line .words").every(
      function (part) { return part.tagName === "BDI"; });
    seen.buttons = all("#open .line").every(function (part) { return part.tagName === "BUTTON"; });

    await after(7);
    seen["when it is due"] = heads("#open")[0].slice(1);
    seen.came = told("came");
    await after(9);
    seen["when it is late"] = heads("#open")[0].slice(1);
    Date.now = real;

    item(<late>).querySelector(".line").click();
    await sleep(300);
    seen.missing = one("#open .whole .needs").textContent;
    item(<invoice>).querySelector(".line").click();
    await sleep(300);
    seen["to do"] = one("#open .whole .needs").textContent;
    item(<first>).querySelector(".line").click();
    await sleep(300);
    seen.none = all("#open .whole .needs").length;

    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    await sleep(500);
    seen.alone = heads("#open");
    """

    @classmethod
    def records(cls):
        cls.late = cls.ask(5, "Which release is on the test server?")
        cls.report = cls.ask(6, "Please send the report by Friday.")
        cls.invoice = cls.ask(7, "Where is the invoice?")
        cls.build = cls.ask(8, "Can you look at the build?", "Ada Example", ADA, "Ada Example")
        cls.first = cls.ask(9, "When are the\nshelves free?")
        cls.minutes = cls.ask(10, "Can you take the minutes?", MARKUP, PLANS, TITLE)
        cls.shelves = cls.ask(11, "And the shelves in the north?")
        cls.access = cls.ask(12, "Who has access to the test server?")
        cls.taken = cls.ask(13, "Can you come at ten?")
        cls.second = cls.ask(14, "", images=1)
        cls.thanks = cls.ask(15, "Thank you.")
        cls.old = cls.ask(16, "Never mind.")
        cls.last = int(cls.clock.now)
        put(cls.tasks, cls.late, "yours", missing="Which of the <b>two</b> servers he means.")
        put(cls.tasks, cls.report, "yours", to_do="Send the report on the returns.",
            what="the report on the returns", deadline="2027-01-08")
        put(cls.tasks, cls.invoice, "yours", to_do="Look for the invoice.", deadline="2026-12-31")
        put(cls.tasks, cls.minutes, "yours", to_do="Take the minutes.")
        put(cls.tasks, cls.access, "waiting", whom="Dee Sample")
        put(cls.tasks, cls.second, "new")       # one without words is set aside when it is filed
        put(cls.tasks, cls.thanks, "aside", why="short")
        cls.tasks.draft("acme", cls.build, "I will, this afternoon.")
        cls.tasks.card("acme", cls.shelves, "card-1", "working")
        put(cls.tasks, cls.taken, "yours")
        cls.tasks.close("acme", cls.old, "dismissed")
        cls.other = cls.ask(5, "Is this for globex?", job="globex")
        cls.newer = cls.ask(6, "And is this one?", job="globex")
        cls.back = cls.ask(7, "Can you take that?", job="globex")
        put(cls.tasks, cls.back, "yours")

    def test_each_heading_has_its_tasks_in_their_order(self):
        """What is the person's stands first, and there who has waited longest, before what is due
        on a later day. Under the others the newest message stands first. A heading says how many
        tasks it has, and nothing stands there of what is set aside or closed."""
        self.assertEqual(self.seen["heads"], [
            ["Yours · 6", *self.named("late", "build", "minutes", "taken", "invoice", "report")],
            ["With your agent · 1", *self.named("shelves")],
            ["You wait for · 1", *self.named("access")],
            ["New · 2", *self.named("second", "first")]])
        self.assertEqual(set(self.seen["tags"]), {"H3"}, "a heading to a screen reader too")

    def test_what_is_due_today_waits_with_the_others_and_what_is_overdue_stands_first(self):
        self.assertEqual(self.seen["when it is due"], self.named(
            "late", "invoice", "build", "minutes", "taken", "report"))
        self.assertEqual(self.seen["when it is late"], self.named(
            "invoice", "late", "build", "minutes", "taken", "report"))

    def test_without_an_agent_the_new_ones_stand_first(self):
        """No task of the list is with an agent and none has a reply, so the new ones are the
        person's as well."""
        self.assertEqual(self.seen["alone"], [["New · 2", *self.named("newer", "other")],
                                              ["Yours · 1", *self.named("back")]])

    def said(self, name, **wanted):
        found = self.seen[name]
        self.assertEqual({key: found[str(getattr(self, key))] for key in wanted}, wanted, name)

    def test_a_line_says_what_the_person_has_to_do_with_the_task(self):
        """The heading says whose a task is, so its lines do not say it again."""
        self.said("stands", late="something is missing", report="to do by Friday, January 8",
                  invoice="to do by Thursday, December 31", minutes="to do",
                  build="a reply is ready", taken="", shelves="", access="", first="", second="")

    def test_a_line_has_what_is_asked_and_before_that_the_words_of_the_message(self):
        """The words of the message stand between quotation marks, and what an agent wrote of it
        does not."""
        self.said("words", report="the report on the returns", late='"Which release is on the '
                  'test server?"', first='"When are the shelves free?"', second="(no words)")

    def test_a_line_names_who_asks_and_the_chat_and_under_you_wait_for_whom(self):
        self.said("who", late="Ben Sample", minutes=MARKUP, access="Dee Sample",
                  build="Ada Example")
        self.said("where", late="Budget round", minutes=TITLE, build="")
        self.assertTrue(self.seen["isolated"], "a name that turns the letters turns its own alone")
        self.assertTrue(self.seen["buttons"])

    def test_a_line_has_the_time_of_a_message_of_today_and_the_day_of_an_older_one(self):
        """The messages of the test came on one afternoon in December."""
        self.assertEqual(set(self.seen["came"].values()), {"Thu, Dec 24"})
        self.assertEqual(self.seen["today"][str(self.second)], "13:56")
        self.assertEqual(self.seen["today"][str(self.late)], "13:47")

    def test_an_open_task_says_whole_what_is_missing_or_to_be_done(self):
        self.assertEqual((self.seen["missing"], self.seen["to do"], self.seen["none"]),
                         ("Something is missing: Which of the <b>two</b> servers he means.",
                          "To do by Thursday, December 31: Look for the invoice.", 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Linked(Shown):
    """Tasks of chats of which the reader gave an address, a wrong one, or none."""

    READ_ONLY = True
    STEPS = """
    seen.heads = heads("#open");
    for (const number of [<round>, <plain>, <script>, <broken>, <none>]) {
      item(number).querySelector(".line").click();
      await sleep(300);
      seen[number] = all("#view-tasks a").map(function (link) {
        const looks = getComputedStyle(link);
        seen.readable = looks.color !== looks.backgroundColor;
        return [link.textContent, link.getAttribute("href"), link.target, link.rel];
      });
    }
    """

    @classmethod
    def records(cls):
        for number, (name, link) in enumerate((
                ("round", CHAT), ("plain", CHAT.replace("https", "http")),
                ("script", "javascript:document.title=7"), ("broken", "no address"),
                ("none", ""))):
            chat = f"19:{name}@thread.v2"
            setattr(cls, name, cls.ask(5 + number, f"About {name}?", chat=chat, title=name))
            linked(cls.tasks, chat, link=link)
        cls.tasks.card("acme", cls.none, "card-1", "working")

    def test_where_an_agent_is_at_work_the_new_ones_stand_last(self):
        """Also while it has no reply ready yet."""
        self.assertEqual(self.seen["heads"], [
            ["With your agent · 1", *self.named("none")],
            ["New · 4", *self.named("broken", "script", "plain", "round")]])

    def test_an_open_task_leads_to_its_chat(self):
        """In a tab of its own, which learns nothing of the page that opened it. A page that only
        reads has the link too: it changes nothing."""
        self.assertEqual(self.seen[str(self.round)],
                         [["Open the chat", CHAT, "_blank", "noopener noreferrer"]])
        self.assertTrue(self.seen["readable"], "it has the looks of a button, and of no link")

    def test_what_is_no_address_of_the_web_makes_no_link(self):
        """The address comes from another computer."""
        for name in ("plain", "script", "broken", "none"):
            with self.subTest(address=name):
                self.assertEqual(self.seen[str(getattr(self, name))], [])




CHANGING = """
    /* Every change that the page sends, with its body. Its answer waits for `hold`. */
    const sent = [];
    const fetched = window.fetch;
    let hold = null;
    let refuses = null;
    window.fetch = async function (address, more) {
      if (!more || more.method !== "POST") {
        return fetched.call(window, address, more);
      }
      sent.push([address.split("/tasks/")[1], JSON.parse(more.body)]);
      if (refuses) {
        return new Response(JSON.stringify(refuses), { status: 409 });
      }
      const answer = await fetched.call(window, address, more);
      await hold;
      return answer;
    };
    function away(number) {
      return all("#aside-tasks .task").filter(function (task) {
        return task.querySelector(".number").textContent === String(number);
      })[0];
    }
    function again(number) {
      return away(number).querySelector(".again button");
    }
    function show() {
      return one("#aside .show");
    }
    /* What stands of the part with the tasks that are set aside. */
    function aside() {
      return { hidden: one("#aside").hidden, says: one("#aside-says").textContent,
               button: [show().textContent, show().getAttribute("aria-expanded")],
               heads: heads("#aside-tasks") };
    }
    /* Where the keyboard's place is: the list, the task and the part of it. */
    function place() {
      const here = document.activeElement;
      const task = here.closest(".task");
      return task ? [task.parentNode.id, task.querySelector(".number").textContent,
                     here.textContent && here.matches(".line") ? "line" : here.textContent]
        : [here.id || here.textContent];
    }
    /* The buttons for a task itself, those that are in sight. */
    function buttons(number) {
      const task = item(number) || away(number);
      return Array.from(task.querySelectorAll("button:not(.line, .follows button)")).filter(
        function (button) { return button.checkVisibility(); }).map(
        function (button) { return button.textContent; });
    }
    async function press(button) {
      button.focus();
      button.click();
      await sleep(600);
    }
    async function open(number) {
      (item(number) || away(number)).querySelector(".line").click();
      await sleep(600);
    }
    function button(number, says) {
      return Array.from((item(number) || away(number)).querySelectorAll("button")).filter(
        function (one) { return one.checkVisibility() && one.textContent.indexOf(says) === 0; })[0];
    }
"""

REASONS = ("own_words", "no_reply", "short", "not_named")


class Aside(Shown):
    """A job of whose tasks JobOS has set some aside, for each reason that there is."""

    @classmethod
    def records(cls):
        cls.front = cls.ask(5, "Please send the report by Friday.")
        cls.group = cls.ask(6, "Shelf 9 is counted.")
        cls.thanks = cls.ask(7, "Thanks!", "Ada Example", ADA, "Ada Example")
        cls.settled = cls.ask(8, "That works for me.")
        cls.moves = cls.ask(9, "When does the server move?", "Ada Example", ADA, "Ada Example")
        cls.plan = cls.ask(10, "Can you send the plan?", "Ada Example", ADA, "Ada Example")
        cls.shelf = cls.ask(11, "Shelf 11 is counted.")
        cls.own = said(12, "sure,\n<b>later</b> today", "User Name")
        cls.tasks.file("acme", cls.laptop.id, delivery(
            read(cls.own, chat=ADA, title="Ada Example")))
        for task, why, more in (
                (cls.group, "not_named", {}), (cls.thanks, "short", {}),
                (cls.settled, "no_reply", {}), (cls.plan, "own_words", {"own_message": None}),
                (cls.moves, "own_words", {"own_message": cls.own["id"]}),
                (cls.shelf, "not_named", {})):
            put(cls.tasks, task, "aside", why=why, **more)

    def state(self, name):
        return self.tasks.task("acme", getattr(self, name))["state"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SetAside(Aside):
    """What was set aside is counted under the list, shown when the person asks for it, and brought
    back."""

    STEPS = CHANGING + """
    seen.before = aside();
    seen.front = heads("#open");
    await press(show());
    seen.shown = aside();
    seen.own = away(<moves>).querySelector(".stands").textContent;
    seen.quoted = away(<moves>).querySelector(".stands bdi").textContent;
    seen.others = [<plan>, <settled>, <thanks>, <group>].map(function (number) {
      return away(number).querySelector(".stands").textContent;
    });

    refuses = { error: "not_allowed", message: "it is not to be had" };
    await press(again(<moves>));
    seen.refused = [away(<moves>).querySelector(".again .trouble").textContent,
                    away(<moves>).querySelector(".again .trouble").getAttribute("role"), place()];
    refuses = null;
    sent.splice(0);

    let answer;
    hold = new Promise(function (come) { answer = come; });
    again(<moves>).focus();
    again(<moves>).click();
    again(<moves>).click();
    await sleep(700);
    again(<moves>).click();
    await sleep(100);
    seen["on its way"] = sent.length;
    answer();
    await sleep(600);
    seen.back = { sent: sent.splice(0), front: heads("#open"), aside: aside(), place: place(),
                  aloud: one("#copied").textContent };

    /* The last one of the list, on a slow computer, while the page still looks as the person has
       asked for. Then one that is open. */
    const quick = window.fetch;
    window.fetch = async function (address, more) {
      if (!more || more.method !== "POST") {
        await sleep(300);
      }
      return quick.call(window, address, more);
    };
    one("#again").click();
    again(<group>).focus();
    await press(again(<group>));
    await sleep(1500);
    window.fetch = quick;
    seen.last = [heads("#aside-tasks"), place(), one("#copied").textContent];
    await open(<settled>);
    seen.opened = [away(<settled>).querySelector(".line").getAttribute("aria-expanded"),
                   buttons(<settled>), location.hash.indexOf("task=<settled>") > 0];
    seen["front then"] = heads("#open").map(function (head) { return head[0]; });
    await press(button(<settled>, "Open again"));
    seen.follows = [heads("#open"), place(), Boolean(item(<settled>).querySelector(".whole")),
                    buttons(<settled>)];
    await open(<settled>);

    await press(show());
    seen.hidden = aside();
    await press(show());
    await open(<thanks>);
    await press(show());
    seen["hidden while one was open"] = [location.hash.indexOf("task=") < 0, heads("#open").length];

    location.hash = "#job=acme&view=tasks&task=<thanks>";
    await sleep(600);
    seen.address = [heads("#open").slice(-1)[0],
                    item(<thanks>).querySelector(".stands").textContent, aside().button];

    await press(show());
    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    await sleep(600);
    seen.other = [one("#aside").hidden, all("#aside .show").length, one("#aside-says").textContent,
                  all("#aside-tasks > *").length];
    """

    def test_what_was_set_aside_says_why_and_comes_back_with_one_click(self):
        seen = self.seen
        self.assertEqual(seen["before"], {
            "hidden": False, "button": ["Show", "false"], "heads": [],
            "says": "Set aside: 2 you answered in your own words, 1 needs no reply, 1 is only a "
                    "word or two, 2 do not name you."})
        self.assertEqual(seen["shown"], {**seen["before"], "button": ["Hide", "true"], "heads": [
            ["You answered in your own words · 2", *self.named("plan", "moves")],
            ["No reply needed · 1", *self.named("settled")],
            ["Only a word or two · 1", *self.named("thanks")],
            ["You are not named · 2", *self.named("shelf", "group")]]})
        self.assertEqual(seen["back"]["sent"], [[f"{self.moves}/mine", {}]], "one click")
        self.assertEqual(seen["back"]["front"][-1], ["Yours · 1", *self.named("moves")])
        self.assertEqual(seen["back"]["aside"]["heads"][0],
                         ["You answered in your own words · 1", *self.named("plan")])
        self.assertIn("1 you answered in your own words, 1 needs", seen["back"]["aside"]["says"])

    def test_the_line_has_what_the_person_wrote_after_the_message(self):
        """It stands beside the question, so the person sees whether it was the answer. The other
        reasons are in the headings, and one whose message is not known has its heading too."""
        self.assertEqual(self.seen["own"], "You wrote here on Wednesday, December 23 at 04:26, "
                                           'after the question: "sure, <b>later</b> today"')
        self.assertEqual(self.seen["quoted"], "sure, <b>later</b> today")
        self.assertEqual(self.seen["others"], [""] * 4)

    def test_nothing_of_it_stands_on_the_front(self):
        self.assertEqual(self.seen["front"], [["New · 1", *self.named("front")]])

    def test_a_click_while_the_answer_is_on_its_way_sends_nothing(self):
        self.assertEqual(self.seen["on its way"], 1)

    def test_what_the_server_refuses_is_said_beside_the_task(self):
        self.assertEqual(self.seen["refused"], [
            "The server answered: it is not to be had.", "alert",
            ["aside-tasks", str(self.moves), "Open again"]])

    def test_the_keyboards_place_goes_on_in_the_list_of_what_is_set_aside(self):
        """The person goes through that list, and the task that was brought back is at the top of
        the page. A task that is open is the one that the person works on, so the place goes
        along."""
        self.assertEqual(self.seen["back"]["place"], ["aside-tasks", str(self.settled), "line"])
        self.assertEqual(self.seen["back"]["aloud"], f"Task {self.moves} is yours.")
        self.assertEqual(self.seen["last"][1:],
                         [["aside-tasks", str(self.shelf), "line"], f"Task {self.group} is yours."])
        front, place, whole, buttons = self.seen["follows"]
        self.assertEqual(front[-1], ["Yours · 3", *self.named("group", "settled", "moves")])
        self.assertEqual((place, whole), (["open", str(self.settled), "line"], True))
        self.assertEqual(buttons, ["No reply needed", "Done", "I wait for somebody",
                                   "The same as ..."], "it is the person's already")

    def test_one_that_is_open_there_has_the_button_and_no_other(self):
        self.assertEqual(self.seen["opened"], ["true", ["Open again"], True])
        self.assertEqual(self.seen["front then"], ["New · 1", "Yours · 2"],
                         "it stands in its own list alone")

    def test_hide_takes_the_list_away_and_closes_what_was_open_in_it(self):
        self.assertEqual((self.seen["hidden"]["button"], self.seen["hidden"]["heads"]),
                         (["Show", "false"], []))
        self.assertEqual(self.seen["hidden while one was open"], [True, 2])

    def test_one_that_the_address_names_stands_on_the_front_with_its_reason(self):
        self.assertEqual(self.seen["address"], [["Set aside", str(self.thanks)],
                                                "it is only a word or two", ["Show", "false"]])

    def test_nothing_of_it_stays_when_another_job_is_chosen(self):
        self.assertEqual(self.seen["other"], [True, 0, "", 0])

    def test_the_records_have_what_the_page_shows(self):
        self.assertEqual([self.state(name) for name in ("moves", "group", "settled", "plan")],
                         ["yours", "yours", "yours", "aside"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SetAsideMeanwhile(Aside):
    """The page asks for the two lists one after the other, and a task can go from the one to the
    other in between. Here the server sets one aside when it is asked for those that are."""

    STEPS = CHANGING + """
    seen.before = heads("#open");
    await press(show());
    seen.after = [heads("#open"), heads("#aside-tasks")[0], aside().says];
    """

    @classmethod
    def records(cls):
        super().records()
        listed = cls.tasks.tasks

        def tasks(job, state=None):
            if state == "aside":
                put(cls.tasks, cls.front, "aside", why="own_words")
            return listed(job, state)

        cls.tasks.tasks = tasks
        cls.addClassCleanup(delattr, cls.tasks, "tasks")

    def test_a_task_that_is_set_aside_between_the_two_questions_stands_once(self):
        self.assertEqual(self.seen["before"], [["New · 1", *self.named("front")]])
        front, first, says = self.seen["after"]
        self.assertEqual(front, [])
        self.assertEqual(first, ["You answered in your own words · 3",
                                 *self.named("plan", "moves", "front")])
        self.assertIn("Set aside: 3 you answered", says, "as many as there are under the heading")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Settled(Shown):
    """The buttons under a task that is open: each of them pressed on a task of its own."""

    STEPS = CHANGING + """
    await open(<ready>);
    seen.ready = buttons(<ready>);
    await press(button(<ready>, "I do it myself"));
    seen.mine = { sent: sent.splice(0), heads: heads("#open"), buttons: buttons(<ready>),
                  place: place(), draft: all("#open .task .draft").length,
                  became: all("#open .whole .by").slice(-1)[0].textContent };

    await open(<needless>);
    seen.new = buttons(<needless>);
    await press(button(<needless>, "No reply needed"));
    seen.asks = [buttons(<needless>), sent.length];
    await press(button(<needless>, "No reply needed"));
    seen.needless = { sent: sent.splice(0), heads: heads("#open") };

    await open(<done>);
    await press(button(<done>, "Done"));
    seen["asks too"] = [buttons(<done>), sent.length];
    await press(button(<done>, "Done"));
    seen.done = { sent: sent.splice(0), heads: heads("#open"), open: all(".whole").length };

    location.hash = "#job=acme&view=tasks&task=<done>";
    await sleep(600);
    seen.closed = [heads("#open").slice(-1)[0], item(<done>).querySelector(".stands").textContent,
                   buttons(<done>), all("#open .whole .needs").length];
    await press(button(<done>, "Open again"));
    seen.reopened = { sent: sent.splice(0), heads: heads("#open"), buttons: buttons(<done>) };
    """

    @classmethod
    def records(cls):
        cls.ready = cls.ask(5, "Please send the report by Friday.")
        cls.needless = cls.ask(6, "I have found it.")
        cls.done = cls.ask(7, "Can you count shelf 9?")
        cls.tasks.draft("acme", cls.ready, "It is attached.")
        put(cls.tasks, cls.done, "new", to_do="Count shelf 9.")

    def test_a_task_that_is_not_the_persons_has_five_buttons(self):
        for state in ("ready", "new"):
            self.assertEqual(self.seen[state][-5:], ["No reply needed", "Done", "I do it myself",
                                                     "I wait for somebody", "The same as ..."])

    def test_i_do_it_myself_makes_a_task_the_persons_and_its_draft_waits_no_longer(self):
        mine = self.seen["mine"]
        self.assertEqual(mine["sent"], [[f"{self.ready}/mine", {}]])
        self.assertEqual(mine["heads"], [["New · 2", *self.named("done", "needless")],
                                         ["Yours · 1", *self.named("ready")]])
        self.assertEqual((mine["buttons"], mine["draft"]), (
            ["This was wrong", "No reply needed", "Done", "I wait for somebody",
             "The same as ..."], 0))
        self.assertEqual(mine["place"], ["open", str(self.ready), "line"],
                         "the button that had the keyboard's place is gone")
        self.assertRegex(mine["became"], "^.+, no longer offered since .+$")

    def test_no_reply_needed_and_done_ask_before_they_close_a_task(self):
        self.assertEqual(self.seen["asks"], [["No reply needed?", "Done", "I do it myself",
                                              "I wait for somebody", "The same as ..."], 0])
        self.assertEqual(self.seen["needless"], {
            "sent": [[f"{self.needless}/close", {"why": "dismissed"}]],
            "heads": [["New · 1", *self.named("done")], ["Yours · 1", *self.named("ready")]]})
        self.assertEqual(self.seen["asks too"], [["No reply needed", "Done?", "I do it myself",
                                                  "I wait for somebody", "The same as ..."], 0])
        self.assertEqual(self.seen["done"], {
            "sent": [[f"{self.done}/close", {"why": "done"}]], "open": 0,
            "heads": [["Yours · 1", *self.named("ready")]]})

    def test_a_task_that_was_closed_comes_back_as_well(self):
        """The address of the page still leads to it."""
        self.assertEqual(self.seen["closed"], [["Closed", str(self.done)], "closed: it is done",
                                               ["Open again"], 0], "nothing is to do any more")
        self.assertEqual(self.seen["reopened"], {
            "sent": [[f"{self.done}/mine", {}]],
            "buttons": ["No reply needed", "Done", "I wait for somebody", "The same as ..."],
            "heads": [["Yours · 2", *self.named("ready", "done")]]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooked(Aside):
    """The same page with a sign-in that changes nothing."""

    READ_ONLY = True
    STEPS = CHANGING + """
    await press(show());
    seen.shown = heads("#aside-tasks");
    seen.buttons = all("#aside-tasks button:not(.line)").length;
    for (const number of [<front>, <thanks>]) {
      await open(number);
      const task = item(number) || away(number);
      seen[number] = [buttons(number)].concat(Array.from(task.querySelectorAll(
        ".dismiss p:not(.command, .trouble), .dismiss code")).filter(
        function (part) { return part.checkVisibility(); }).map(
        function (part) { return part.textContent; }));
      await press(button(number, "Copy the command"));
      seen["copied " + number] = wrote.slice(-1)[0];
    }
    seen.sent = sent.length;
    """

    def test_it_shows_what_is_set_aside_and_has_no_button_that_brings_it_back(self):
        self.assertEqual(len(self.seen["shown"]), len(REASONS))
        self.assertEqual((self.seen["buttons"], self.seen["sent"]), (0, 0))

    def test_it_says_that_it_only_reads_and_has_the_command_in_the_place_of_the_button(self):
        for name, does, command in (
                ("front", "dismiss this task", f"jobos server dismiss acme {self.front}"),
                ("thanks", "open this task again",
                 f"jobos server task acme {self.thanks} --mine")):
            with self.subTest(task=name):
                number = str(getattr(self, name))
                self.assertEqual(self.seen[number], [
                    ["Copy the command"], f"This page only reads. To {does}, run the command below "
                    "on the server's computer.", command])
                self.assertEqual(self.seen["copied " + number], command)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Empty(Shown):
    """A job on whose list nothing waits, and one of whose chats nothing was read."""

    STEPS = """
    function looked() {
      return [one("#looked").textContent, one("#copied").textContent];
    }
    seen.looked = [looked()];
    item(<thanks>).querySelector(".line").click();
    await sleep(600);
    Array.from(one("#open .whole").querySelectorAll("button")).filter(function (button) {
      return button.textContent === "Done";
    }).forEach(function (button) {
      button.click();
      setTimeout(function () { button.click(); }, 600);
    });
    await sleep(1500);
    seen.nothing = [one("#awaited").textContent, all("#open > *").length, one("#aside").hidden];
    seen.looked.push(looked());
    const now = Date.now;
    for (const second of [31, 32]) {
      Date.now = function () { return Date.UTC(2026, 11, 24, 15, 46, second); };
      one("#again").click();
      await sleep(600);
      seen.looked.push(looked());
    }
    Date.now = now;
    seen.channels = [one("#channels").checkVisibility()];
    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    seen.channels.push(one("#channels").checkVisibility());
    await sleep(500);
    seen.unread = one("#awaited").textContent;
    seen.channels.push(one("#channels").checkVisibility());
    """

    @classmethod
    def records(cls):
        cls.thanks = cls.ask(5, "Are you there?")

    def test_where_nothing_waits_the_page_says_until_when_the_chats_were_read(self):
        says, items, hidden = self.seen["nothing"]
        self.assertRegex(says, r"^Nothing waits for you\. The last message was read on Thursday, "
                               r"December 24 at 13:4\d\.$")
        self.assertEqual((items, hidden), (0, True), "and nothing is said of what is set aside")

    def test_where_nothing_waits_it_says_when_the_page_has_looked(self):
        """Otherwise a press on "Look again" would change nothing. A screen reader says it of a
        press alone, because the page looks once a minute by itself."""
        listed, empty, *pressed = self.seen["looked"]
        self.assertEqual(listed, ["", ""], "the list shows it itself")
        self.assertRegex(empty[0], r"^This page looked at \d\d:\d\d:\d\d\.$")
        self.assertEqual(empty[1], "")
        self.assertEqual(pressed, [2 * [f"This page looked at 15:46:{second}."]
                                   for second in (31, 32)])

    def test_where_nothing_was_read_it_says_what_switches_the_reader_on(self):
        self.assertIn("no reader has delivered its chats", self.seen["unread"])
        self.assertIn("jobos client reader on --name NAME", self.seen["unread"])
        self.assertEqual(self.seen["channels"], [True, False, False],
                         "JobOS reads the chats of the first job and not those of the second")



COUNTS = """
    /* What an open task says of its chat: the buttons, which of them holds, and the sentence. */
    function counts(number) {
      const part = (item(number) || away(number)).querySelector(".follows");
      const all = Array.from(part.querySelectorAll("button"));
      return { says: all.map(function (one) { return one.textContent; }),
               holds: all.filter(function (one) {
                 return one.getAttribute("aria-pressed") === "true";
               }).map(function (one) { return one.textContent; }),
               means: Array.from(part.querySelectorAll("p:not(.controls)")).map(
                 function (one) { return one.textContent; }).filter(Boolean) };
    }
"""
EVERY = "Every message in this chat is for you."
NAMED = "Only a message that names you is for you in this chat."
NONE = "No message in this chat becomes a task."
FROM_THEN = "What you choose holds for the messages that come from then on."


class Chats(Aside):
    """Tasks of chats of each kind, and of chats of which the reader could not tell the kind."""

    @classmethod
    def records(cls):
        super().records()
        cls.two = cls.ask(20, "Are you there?", "Dee Sample", "19:two@thread.v2", "Release 4.2")
        cls.meeting = cls.ask(21, "User, who begins?", chat="19:meeting@thread.v2", title="Figures")
        cls.unknown = cls.ask(22, "User, is it you?", chat="19:unknown@thread.v2", title="Hall")
        cls.set = cls.ask(23, "User, look here.", chat="19:set@thread.v2", title="Builds")
        linked(cls.tasks, "19:two@thread.v2", kind="two")
        linked(cls.tasks, "19:unknown@thread.v2", kind="")
        linked(cls.tasks, "19:meeting@thread.v2", kind="meeting")
        linked(cls.tasks, ROUND, kind="group")
        linked(cls.tasks, "19:set@thread.v2", kind="group", follow="none")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Followed(Chats):
    """What the person says of one chat, under a task of it that is open."""

    STEPS = CHANGING + COUNTS + """
    for (const number of [<two>, <meeting>, <unknown>, <set>, <front>]) {
      await open(number);
      seen[number] = counts(number);
    }
    await press(button(<front>, "Every message is for me"));
    seen.every = { sent: sent.splice(0), counts: counts(<front>), place: place(),
                   aloud: one("#copied").textContent };
    refuses = { error: "bad_request", message: "it is not to be had" };
    await press(button(<front>, "Nothing"));
    refuses = null;
    seen.refused = [one("#open .follows .trouble").textContent, counts(<front>).holds];
    sent.splice(0);

    /* Another task of the same chat, one that is set aside. */
    await press(show());
    await open(<shelf>);
    seen.same = counts(<shelf>);
    await press(button(<shelf>, "Nothing"));
    seen.nothing = { sent: sent.splice(0), counts: counts(<shelf>), heads: heads("#open") };
    await open(<thanks>);
    seen.titled = counts(<thanks>).holds;

    let answer;
    hold = new Promise(function (come) { answer = come; });
    await press(button(<thanks>, "Only when I am named"));
    await press(button(<thanks>, "Nothing"));
    seen["on its way"] = sent.length;
    answer();
    await sleep(600);
    seen.channels = one("#channels").checkVisibility() && one("#channels").textContent;
    """

    def test_an_open_task_says_what_counts_in_its_chat(self):
        """Without the person's word every message of a chat with one other person does, and in any
        other chat those that name the person. Where the reader could not tell the kind, every
        message does too."""
        for name, holds, means in (
                ("two", "Every message is for me", EVERY),
                ("meeting", "Only when I am named", NAMED),
                ("front", "Only when I am named", NAMED), ("set", "Nothing", NONE),
                ("unknown", "Every message is for me", EVERY)):
            with self.subTest(chat=name):
                self.assertEqual(self.seen[str(getattr(self, name))], {
                    "says": ["Every message is for me", "Only when I am named", "Nothing"],
                    "holds": [holds], "means": [means, FROM_THEN]})
        self.assertEqual(self.seen["titled"], ["Every message is for me"])

    def test_one_click_sets_it_for_the_chat_and_every_task_of_it(self):
        every = self.seen["every"]
        self.assertEqual(every["sent"], [[f"{self.front}/chat", {"follow": "all"}]])
        self.assertEqual((every["counts"]["holds"], every["counts"]["means"]),
                         (["Every message is for me"], [EVERY, FROM_THEN]))
        self.assertEqual(every["place"], ["open", str(self.front), "Every message is for me"])
        self.assertEqual(every["aloud"], EVERY)
        self.assertEqual(self.seen["same"]["holds"], ["Every message is for me"])
        self.assertEqual(self.seen["nothing"]["sent"], [[f"{self.shelf}/chat", {"follow": "none"}]])
        self.assertEqual(self.seen["nothing"]["counts"]["holds"], ["Nothing"])
        self.assertEqual([self.tasks.task("acme", task)["follow"] for task in (
            self.front, self.shelf, self.two)], ["none", "none", None])

    def test_a_press_while_the_answer_is_on_its_way_sends_nothing(self):
        self.assertEqual(self.seen["on its way"], 1)

    def test_the_tasks_that_are_there_stay_as_they_are(self):
        self.assertEqual(self.seen["nothing"]["heads"], [["New · 5", *self.named(
            "set", "unknown", "meeting", "two", "front")]])

    def test_what_the_server_refuses_is_said_there_and_the_word_stays(self):
        self.assertEqual(self.seen["refused"], ["The server answered: it is not to be had.",
                                                ["Every message is for me"]])

    def test_the_view_says_that_channels_are_not_read(self):
        self.assertEqual(self.seen["channels"], "JobOS reads your chats. Channels are not read.")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FollowedOnlyLooked(Chats):
    """The same on a page that only reads."""

    READ_ONLY = True
    STEPS = CHANGING + COUNTS + """
    for (const number of [<two>, <front>, <set>]) {
      await open(number);
      seen[number] = counts(number);
    }
    """

    def test_it_says_what_counts_and_has_no_button(self):
        for name, means in (("two", EVERY), ("front", NAMED), ("set", NONE)):
            with self.subTest(chat=name):
                self.assertEqual(self.seen[str(getattr(self, name))],
                                 {"says": [], "holds": [], "means": [means]})


if __name__ == "__main__":
    unittest.main()
