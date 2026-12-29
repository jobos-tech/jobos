"""Whose each task is, on the page's view of tasks, as a headless Chrome shows it: the headings with
their tasks, what a line says of its task, and the way to the chat.

The server, the Chrome and the lines of the test's own that press the page's buttons are those of
`tests/test_page_tasks_browser.py`. Every message here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import ADA, MARKUP, PLANS, TITLE, Tasked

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
    seen.heads = heads("#open");
    seen.tags = all("#open > :not(.task) > *").map(function (part) { return part.tagName; });
    ["who", "where", "words", "stands", "came"].forEach(function (name) {
      seen[name] = told(name);
    });
    seen.isolated = all("#open .line .who, #open .line .where, #open .line .words").every(
      function (part) { return part.tagName === "BDI"; });
    seen.buttons = all("#open .line").every(function (part) { return part.tagName === "BUTTON"; });

    /* A clock on which the last of the messages came a minute ago. */
    const now = Date.now;
    Date.now = function () { return <last> * 1000 + 60000; };
    one("#again").click();
    await sleep(300);
    Date.now = now;
    seen.today = told("came");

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
        put(cls.tasks, cls.thanks, "aside", why="short")
        cls.tasks.draft("acme", cls.build, "I will, this afternoon.")
        cls.tasks.card("acme", cls.shelves, "card-1", "working")
        put(cls.tasks, cls.taken, "yours")
        cls.tasks.close("acme", cls.old, "dismissed")
        cls.other = cls.ask(5, "For globex.", job="globex")
        cls.newer = cls.ask(6, "And this.", job="globex")
        cls.back = cls.ask(7, "And that.", job="globex")
        put(cls.tasks, cls.back, "yours")

    def test_each_heading_has_its_tasks_in_their_order(self):
        """What is the person's stands first: what is due soonest before all, and then who has
        waited longest. Under the others the newest message stands first. A heading says how many
        tasks it has, and nothing stands there of what is set aside or closed."""
        self.assertEqual(self.seen["heads"], [
            ["Yours · 6", *self.named("invoice", "report", "late", "build", "minutes", "taken")],
            ["With your agent · 1", *self.named("shelves")],
            ["You wait for · 1", *self.named("access")],
            ["New · 2", *self.named("second", "first")]])
        self.assertEqual(set(self.seen["tags"]), {"H3"}, "a heading to a screen reader too")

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
        self.assertEqual(self.seen["today"][str(self.second)], "01:56 PM")
        self.assertEqual(self.seen["today"][str(self.late)], "01:47 PM")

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



if __name__ == "__main__":
    unittest.main()
