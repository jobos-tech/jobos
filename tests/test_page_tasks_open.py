"""A task opened in place on the page, as a headless Chrome shows it against a server of
this test: the message whole, what was said before it and after it, its earlier drafts with what
became of each, and the command that dismisses it. The reply that awaits the person stands in
`tests/test_page_tasks_reply.py`.

The server, the Chrome and the lines of the test's own that press the page's buttons are
those of `tests/test_page_tasks_browser.py`. Every conversation here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest

from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import (ADA, DRAFT, MARKUP, REFUSED, ROUND, UNBROKEN,
                                           WRITTEN, Tasked, raw)
from tests.test_server_tasks import SINCE, delivery, own, read, said

ASKED = ("Please send the report by Friday.\n\nThe board meets on Monday and wants the figures "
         "first: <b>all</b> of them.<script>document.title = 5</script>\n" + UNBROKEN)
QUOTE = ('User Name: Good morning. <img src=x onerror="document.title=6">\nI am on it. '
         + UNBROKEN)
# The second name turns its letters, and the third is wider than a small screen.
FILES = ["figures <b>March</b>.xlsx", "agenda\u202efdp.exe", UNBROKEN + ".pdf"]
THURSDAY = "Does Thursday at ten suit you for going through it?"
ONLY_READS = ("This page only reads. To dismiss this task, run the command below on the "
              "server's computer.")
NO_TASK = "The server answered: this job has no task of that number."

# What the lines of the test's own say first: the moments of the test as the page writes
# them, in the browser's own language.
MOMENTS = """
    const format = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
    seen.moments = TIMES.map(function (time) { return format.format(new Date(time)); });
"""


class Conversations(Tasked):
    """A job with a task in the middle of a conversation, a task alone in its own, one
    whose message the records no longer hold, and tasks that are closed in every way."""

    READ_ONLY = True        # where the button stands otherwise, this page has the command

    @classmethod
    def now(cls):
        """The number of a message that is sent at this moment of the test's clock."""
        return int(cls.clock.now * 1000) - SINCE

    @classmethod
    def records(cls):
        cls.times = {}

        def message(name, made, *args, **more):
            """A message that is sent now, a minute after the one before it."""
            cls.clock.now += 60
            cls.times[name] = SINCE + cls.now()
            return made(cls.now(), *args, **more)

        def deliver(found, chat, title):
            cls.tasks.file("acme", cls.laptop.id, delivery(read(found, chat=chat, title=title)))
            return next((task["id"] for task in cls.tasks.tasks("acme") if
                         (task["conversation"], task["message"]) == (chat, found["id"])), None)

        def moment(name):
            cls.clock.now += 60
            cls.times[name] = cls.clock.now * 1000

        deliver(message("morning", said, "Good morning.\nThe board meets on Monday.",
                        context=True), ROUND, "Budget round")
        deliver(message("mine", own, "Good morning. <i>I am on it.</i>", context=True),
                ROUND, "Budget round")
        cls.report = deliver(message("asked", said, ASKED, quote=QUOTE, files=FILES, images=2),
                             ROUND, "Budget round")
        cls.chart = deliver(message("chart", said, "And the chart, please.", "Ada Example"),
                            ROUND, "Budget round")
        moment("first")
        cls.tasks.draft("acme", cls.report, "It is attached.")
        moment("second")
        cls.tasks.draft("acme", cls.report, WRITTEN)

        cls.lone = deliver(message("lone", said, "", "Dee Sample", images=1),
                           "19:lone@thread.v2", "Dee Sample")
        # A message without words is set aside when it is filed. This one waits.
        with cls.store.transaction() as db:
            cls.tasks.put(db, cls.lone, "new", cls.clock.now)
        cls.lost = deliver(message("lost", said, "And the minutes?"), "19:lost@thread.v2",
                           "Minutes")
        with cls.store._lock:
            cls.store._connection.execute(
                "DELETE FROM messages WHERE job = 'acme' AND conversation = '19:lost@thread.v2'")

        def answered(name, draft, text, **more):
            """The number of a task whose draft was there when the person wrote `text`."""
            chat, title = f"19:{name}@thread.v2", f"About {name}"
            task = deliver(message(name, said, THURSDAY), chat, title)
            moment(name + " drafted")
            cls.tasks.draft("acme", task, draft)
            deliver(message(name + " answered", own, text, **more), chat, title)
            return task

        cls.same = answered("same", "It was paid on Monday.", "It was paid on Monday.")
        cls.respaced = answered("respaced", "It was paid on Monday.", "it was  paid\non monday.")
        cls.changed = answered(
            "changed", "The figures of March are in the second table of the report.",
            "Yes. The figures of March are in the second table.")
        cls.quoted = answered("quoted", "Thursday at ten suits me.", "I will call you about it.",
                              quote="Ben Sample: " + THURSDAY)
        # A way of sending and a way of closing that a later server may know and this page
        # does not.
        cls.pasted = answered("pasted", "It was paid on Monday.", "It was paid on Monday.")
        with cls.store._lock:
            cls.store._connection.execute("UPDATE drafts SET how = 'pasted' WHERE task = ?",
                                          (cls.pasted,))
            cls.store._connection.execute("UPDATE tasks SET why = 'expired' WHERE id = ?",
                                          (cls.pasted,))
        cls.dismissed = deliver(message("dismissed", said, "And the old minutes?"),
                                "19:old@thread.v2", "Old minutes")
        moment("dismissed drafted")
        cls.tasks.draft("acme", cls.dismissed, "They follow tomorrow.")
        moment("dismissed closed")
        cls.tasks.close("acme", cls.dismissed, "dismissed")

    @classmethod
    def load(cls):
        cls.page = cls.opened("acme", f"&task={cls.report}")

    @classmethod
    def steps(cls):
        names = sorted(cls.times)
        cls.order = {name: index for index, name in enumerate(names)}
        steps = (MOMENTS + cls.STEPS).replace(
            "TIMES", json.dumps([cls.times[name] for name in names]))
        for name in ("REPORT", "CHART", "LONE", "LOST", "SAME", "RESPACED", "CHANGED",
                     "QUOTED", "PASTED", "DISMISSED"):
            steps = steps.replace(name, str(getattr(cls, name.lower())))
        return steps

    def at(self, name):
        """A moment of the test as the page writes it."""
        return self.driven()["moments"][self.order[name]]

    def said(self):
        """What stands in the open view of the report's task, as the server gave it when
        the page was loaded: one line for each heading and paragraph."""
        return [
            "h3: The message",
            f"p.by: {self.at('asked')}, from Ben Sample",
            "p.words: " + ASKED,
            "p.label: it quotes:",
            "p.quote: " + QUOTE,
            "p.files: files: " + ", ".join(FILES),
            "p.pictures: pictures: 2",
            "h3: Before it",
            f"p.by: {self.at('morning')}, from Ben Sample",
            "p.words: Good morning.\nThe board meets on Monday.",
            f"p.by: {self.at('mine')}, your own, as User Name",
            "p.words: Good morning. <i>I am on it.</i>",
            "h3: After it",
            f"p.by: {self.at('chart')}, from Ada Example",
            "p.words: And the chart, please.",
            "h3: Drafts",
            f"p.by: {self.at('first')}, replaced by a newer draft, {self.at('second')}",
            "p.words: It is attached."]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Named(Conversations):
    """The page of an address that names a task, read once after its script has run: no
    line of the test's own touches the page."""

    STEPS = """
    await until("the task of the address", function () {
      return one("#open .whole .said h3");
    });
    seen.place = document.activeElement === item(REPORT).querySelector(".line");
    seen.address = location.hash;
    """

    def task(self, number):
        (found,) = [task for task in self.found(self.page, klass="task")
                    if self.one(task, klass="number").text() == str(number)]
        return found

    def stands(self):
        """What stands in the view of the report's task of the messages and the earlier drafts."""
        return [part for klass in ("said", "drafts")
                for part in self.one(self.task(self.report), klass=klass).walk()]

    def test_the_task_that_the_address_names_is_open_and_no_other(self):
        lines = [self.one(task, klass="line") for task in self.found(self.page, klass="task")]
        self.assertEqual([line.tag for line in lines], ["button"] * 4)
        self.assertEqual([self.one(line, klass="number").text() for line in lines],
                         [str(number) for number in (self.report, self.lost, self.lone,
                                                     self.chart)])
        self.assertEqual([line.attrs.get("aria-expanded") for line in lines],
                         ["true", "false", "false", "false"])
        self.assertEqual([line.attrs.get("type") for line in lines], ["button"] * 4)
        self.assertEqual(len(self.found(self.page, klass="whole")), 1)
        self.assertEqual(len(self.found(self.task(self.report), klass="whole")), 1)

    def test_the_address_keeps_the_task_and_the_keyboards_place_is_on_its_line(self):
        seen = self.driven()
        self.assertIn(f"task={self.report}", seen["address"].split("&"))
        self.assertNotIn("ticket", seen["address"])
        self.assertTrue(seen["place"], "a link to a task leads to it")

    def test_it_shows_the_message_whole_what_was_said_around_it_and_its_drafts(self):
        """In the words of `jobos server task`. A message of the person's own says so in
        words."""
        said = self.stands()
        shown = [(f"{part.tag}.{part.attrs['class']}" if "class" in part.attrs else part.tag)
                 + ": " + raw(part) for part in said if part.tag in ("h3", "p")]
        self.assertEqual(shown, self.said())
        self.assertEqual([block.attrs["class"] for block in self.found(said, tag="div")],
                         ["message", "message", "message own", "message", "message"])

    def test_what_people_and_a_model_wrote_there_is_text_and_made_no_element(self):
        inside = {element.tag for element in self.one(self.page, id="view-tasks").walk()}
        self.assertEqual(inside & {"img", "script", "b", "i", "a"}, set())
        (title,) = self.found(self.page, tag="title")
        self.assertTrue(title.text().startswith("JobOS: Acme Ltd"), "markup that ran")

    def test_what_is_quoted_there_stands_in_an_isolation_of_its_own(self):
        said = self.stands()
        for klass in ("words", "quote"):
            for part in self.found(said, klass=klass):
                self.assertEqual(part.attrs.get("dir"), "auto", raw(part))
        self.assertEqual([[name.text() for name in self.found(by, tag="bdi")]
                          for by in self.found(said, klass="by")],
                         [["Ben Sample"], ["Ben Sample"], ["User Name"], ["Ada Example"], []])
        (files,) = self.found(said, klass="files")
        self.assertEqual([raw(name) for name in self.found(files, tag="bdi")], FILES)

    def test_under_the_task_stands_the_command_that_dismisses_it_with_a_button(self):
        controls = self.one(self.task(self.report), klass="dismiss")
        self.assertNotIn("hidden", controls.attrs)
        (dismiss,) = [part for part in self.found(controls, tag="div")
                      if "hidden" not in part.attrs]
        self.assertEqual(self.found(dismiss, tag="p")[0].text(), ONLY_READS)
        self.assertEqual([code.text() for code in self.found(dismiss, tag="code")],
                         [f"jobos server dismiss acme {self.report}"])
        self.assertEqual([button.text() for button in self.found(dismiss, tag="button")],
                         ["Copy the command"])
        buttons = self.found(self.one(self.page, id="open"), tag="button")
        self.assertEqual(len(buttons), 4 + 4, "a line for each task, the one that copies the "
                         "reply, the one that puts away what was typed, and one for each of the "
                         "two commands")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Walked(Conversations):
    """The same page with its tasks opened and closed one after the other: with a click on
    a line, and by an address that names a task."""

    STEPS = """
    await until("the task of the address", function () {
      return one("#open .whole .said h3");
    });
    function line(number) {
      return item(number).querySelector(".line");
    }
    function wholes() {
      return all("#open .whole").length;
    }
    async function named(number) {
      location.hash = "#job=acme&task=" + number;
      await sleep(300);
    }
    seen.named = { numbers: numbers(), view: view(REPORT) };

    const command = item(REPORT).querySelector(".dismiss button");
    command.click();
    await sleep(20);
    seen.command = { wrote: wrote.slice(), says: command.textContent };
    refuse = true;
    command.click();
    await sleep(20);
    seen.refused = { said: item(REPORT).querySelector(".dismiss .trouble").textContent,
                     selected: selected() };
    refuse = false;

    line(REPORT).click();
    await sleep(300);
    seen.closed = { address: location.hash, view: view(REPORT), wholes: wholes() };
    line(LONE).click();
    await sleep(300);
    seen.lone = { address: location.hash, view: view(LONE) };
    line(LOST).click();
    await sleep(300);
    seen.lost = { address: location.hash, view: view(LOST), other: view(LONE).open,
                  wholes: wholes() };

    seen.ended = {};
    for (const number of [SAME, RESPACED, CHANGED, QUOTED, PASTED, DISMISSED]) {
      await named(number);
      seen.ended[number] = { numbers: numbers(), view: view(number), wholes: wholes(),
                             place: document.activeElement === line(number) };
    }
    one("#again").focus();
    one("#again").click();
    await sleep(300);
    seen.again = document.activeElement === one("#again");
    line(DISMISSED).click();
    await sleep(300);
    seen.left = { numbers: numbers(), address: location.hash, wholes: wholes() };

    function followed(hash) {
      location.hash = hash;
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    }
    followed("#job=acme&task=" + SAME);
    followed("#job=acme&view=tasks");
    await sleep(300);
    seen.quick = { numbers: numbers(), wholes: wholes() };

    await named(999999);
    seen.none = { said: one("#unopened").textContent, address: location.hash,
                  numbers: numbers(), wholes: wholes() };
    await named("0" + CHART);
    seen.zero = { said: one("#unopened").textContent, address: location.hash,
                  open: view(CHART).open };
    await named("12x");
    seen.word = { address: location.hash, wholes: wholes(),
                  said: one("#unopened").textContent };

    /* To the timeline, to another day there, and back. */
    line(REPORT).click();
    await sleep(300);
    all("#views a")[0].click();
    await sleep(300);
    one("#later").click();
    await sleep(300);
    one("#views a[href*='view=tasks']").click();
    await sleep(300);
    seen.day = { address: location.hash, open: view(REPORT).open };
    item(REPORT).querySelector(".dismiss button").focus();
    line(LONE).click();
    await sleep(300);
    seen.moved = document.activeElement === line(REPORT);
    line(REPORT).click();
    await sleep(300);
    one("#job").value = "globex";
    one("#job").dispatchEvent(new Event("change"));
    await sleep(300);
    seen.other = { address: location.hash, wholes: wholes(), numbers: numbers(),
                   said: one("#unopened").textContent };
    location.hash = "#job=globex&task=" + REPORT;
    await sleep(300);
    seen.foreign = { said: one("#unopened").textContent, address: location.hash,
                     wholes: wholes() };
    location.hash = "#job=acme&task=" + LONE;
    await sleep(300);
    seen.across = { address: location.hash, open: view(LONE).open,
                    said: one("#unopened").textContent };

    /* The Chrome's window is no narrower than 500 pixels, so the page is given the width
       of a small screen here, with the task of the long words open. */
    line(REPORT).click();
    await sleep(300);
    document.documentElement.style.width = "360px";
    await sleep(20);
    seen.outside = all("#view-tasks *").filter(function (element) {
      const box = element.getBoundingClientRect();
      return box.width > 1 && (box.left < 0 || box.right > 360.5 ||
        element.scrollWidth > element.clientWidth + 1);
    }).map(function (element) { return element.tagName + "." + element.className; });
    seen.parts = all("#open .whole .said > *").length;
    """

    def hash(self, address):
        return dict(part.split("=") for part in address.lstrip("#").split("&"))

    def test_the_view_the_script_reads_is_the_one_the_page_holds(self):
        """The lines of the test's own read a task's view as `Named` reads it from the
        markup."""
        seen = self.driven()
        self.assertEqual(seen["named"]["numbers"], [str(number) for number in (
            self.report, self.lost, self.lone, self.chart)])
        self.assertEqual(seen["named"]["view"], {
            "stands": "a reply is ready", "open": "true", "reply": True,
            "said": self.said(), "dismiss": f"jobos server dismiss acme {self.report}"})

    def test_the_button_under_a_task_copies_the_command_that_dismisses_it(self):
        seen = self.driven()
        self.assertEqual(seen["command"], {"wrote": [f"jobos server dismiss acme {self.report}"],
                                           "says": "Copied"})
        self.assertEqual(seen["refused"], {"said": REFUSED, "selected":
                                           f"jobos server dismiss acme {self.report}"})

    def test_a_click_on_the_line_of_the_open_task_closes_it(self):
        closed = self.driven()["closed"]
        self.assertEqual(closed["view"], {"stands": "a reply is ready", "open": "false",
                                          "reply": False, "said": None, "dismiss": None})
        self.assertEqual(closed["wholes"], 0)
        self.assertNotIn("task", self.hash(closed["address"]), "taken out of the address")
        self.assertEqual(self.hash(closed["address"])["job"], "acme")

    def test_a_click_on_a_line_opens_its_task_and_writes_it_into_the_address(self):
        lone = self.driven()["lone"]
        self.assertEqual(self.hash(lone["address"])["task"], str(self.lone))
        self.assertEqual(lone["view"], {
            "stands": "", "open": "true", "reply": False,
            "said": ["h3: The message", f"p.by: {self.at('lone')}, from Dee Sample",
                     "p.pictures: pictures: 1",
                     "p.none: Nothing is stored of what was said before it.",
                     "p.none: Nothing was said after it.", "p.none: It has no draft yet."],
            "dismiss": f"jobos server dismiss acme {self.lone}"})

    def test_one_task_is_open_at_a_time(self):
        lost = self.driven()["lost"]
        self.assertEqual((lost["other"], lost["wholes"]), ("false", 1))
        self.assertEqual(self.hash(lost["address"])["task"], str(self.lost))

    def test_a_task_whose_message_the_records_no_longer_hold_says_so(self):
        self.assertEqual(self.driven()["lost"]["view"]["said"], [
            "h3: The message", "p.none: It is no longer in the records.",
            "p.none: Nothing is stored of what was said before it.",
            "p.none: Nothing was said after it.", "p.none: It has no draft yet."])

    def ended(self, name):
        """The view of a closed task that an address named, which stands last in the list,
        and the line of its draft after the moment the draft was written."""
        number = getattr(self, name)
        found = self.driven()["ended"][str(number)]
        self.assertEqual(found["numbers"], [str(open) for open in (
            self.report, self.lost, self.lone, self.chart, number)])
        self.assertEqual((found["wholes"], found["place"]), (1, True),
                         "one task is open, and the keyboard's place is on its line")
        view = found["view"]
        self.assertEqual((view["open"], view["reply"], view["dismiss"]),
                         ("true", False, f"jobos server task acme {number} --mine"),
                         "a closed task has no reply to copy, and can be opened again")
        by = [line for line in view["said"] if line.startswith("p.by: ")][-1]
        start = f"p.by: {self.at(name + ' drafted')}, "
        self.assertTrue(by.startswith(start), by)
        return view["stands"], by[len(start):], view["said"]

    def test_a_closed_task_that_the_address_names_is_shown_with_what_became_of_its_draft(self):
        for name, stands, became in (
                ("same", "closed: its draft was sent", "sent as it was written"),
                ("respaced", "closed: its draft was sent",
                 "sent with other spaces, line breaks or capitals"),
                ("changed", "closed: its draft was sent",
                 "sent with changes (89% of its words are in the message)"),
                ("quoted", "closed: you answered it in your own words",
                 "not sent: the message was answered in other words"),
                ("pasted", "closed: expired", "sent (pasted)"),
                ("dismissed", "closed: it was dismissed",
                 "set aside when the task was closed, " + self.at("dismissed closed"))):
            with self.subTest(name=name):
                self.assertEqual(self.ended(name)[:2], (stands, became))

    def test_the_persons_answer_stands_after_the_message_as_their_own(self):
        said = self.ended("quoted")[2]
        self.assertEqual(said[said.index("h3: After it"):said.index("h3: Drafts")], [
            "h3: After it", f"p.by: {self.at('quoted answered')}, your own, as User Name",
            "p.words: I will call you about it.", "p.label: it quotes:",
            "p.quote: Ben Sample: " + THURSDAY])

    def test_a_closed_task_leaves_the_list_when_it_is_closed_on_the_page(self):
        left = self.driven()["left"]
        self.assertEqual(left["numbers"], [str(number) for number in (
            self.report, self.lost, self.lone, self.chart)])
        self.assertEqual(left["wholes"], 0)
        self.assertNotIn("task", self.hash(left["address"]))

    def test_an_answer_for_a_task_that_was_closed_meanwhile_does_not_open_it(self):
        """The address names a closed task and at once none: the answer for the task comes
        when nothing is open."""
        quick = self.driven()["quick"]
        self.assertEqual((len(quick["numbers"]), quick["wholes"]), (4, 0))

    def test_the_keyboards_place_goes_to_the_line_of_a_task_whose_view_goes(self):
        """It was on the button that copies the command when another task was opened."""
        self.assertTrue(self.driven()["moved"])

    def test_the_keyboards_place_is_brought_to_a_task_once(self):
        """The address named a task, and the keyboard's place went to it. An answer that
        comes later leaves the place where the person has put it since."""
        self.assertTrue(self.driven()["again"])

    def test_nothing_of_an_open_task_is_wider_than_a_screen_of_360_pixels(self):
        seen = self.driven()
        self.assertEqual(seen["outside"], [])
        self.assertEqual(seen["parts"], 7, "three headings and four blocks")

    def test_a_number_that_is_no_task_of_the_job_is_said_and_leaves_the_address(self):
        none = self.driven()["none"]
        self.assertEqual((none["said"], none["wholes"]), (NO_TASK, 0))
        self.assertNotIn("task", self.hash(none["address"]))
        self.assertEqual(len(none["numbers"]), 4)

    def test_a_number_is_a_number_however_the_address_writes_it(self):
        seen = self.driven()
        self.assertEqual(seen["zero"]["open"], "true")
        self.assertEqual(seen["zero"]["said"], "", "the sentence goes when a task is opened")
        self.assertEqual(self.hash(seen["zero"]["address"])["task"], str(self.chart))
        self.assertNotIn("task", self.hash(seen["word"]["address"]), "what is no number")
        self.assertEqual((seen["word"]["wholes"], seen["word"]["said"]), (0, ""),
                         "and the server is not asked for it")

    def test_a_task_stays_open_on_another_day_and_is_closed_with_its_job(self):
        """Also while the timeline is shown, in which the day is chosen."""
        seen = self.driven()
        self.assertEqual(seen["day"]["open"], "true")
        self.assertEqual(self.hash(seen["day"]["address"])["task"], str(self.report))
        self.assertEqual(self.hash(seen["other"]["address"]).get("task"), None)
        self.assertEqual(self.hash(seen["other"]["address"])["job"], "globex")
        self.assertEqual((seen["other"]["wholes"], seen["other"]["numbers"],
                          seen["other"]["said"]), (0, [], ""))

    def test_a_task_is_looked_for_in_the_job_of_the_address(self):
        seen = self.driven()
        self.assertEqual((seen["foreign"]["said"], seen["foreign"]["wholes"]), (NO_TASK, 0))
        self.assertNotIn("task", self.hash(seen["foreign"]["address"]))
        self.assertEqual(seen["across"], {"address": seen["across"]["address"], "open": "true",
                                          "said": ""})
        self.assertEqual(self.hash(seen["across"]["address"])["task"], str(self.lone))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OpenWhileAskedAgain(Tasked):
    """Three minutes on the page with a task open, while the server's records change:

    1. the answers after the first minute say what the ones before them said;
    2. in the second minute another message follows in the conversation and a newer draft
       takes the place of the first;
    3. in the third minute the task is dismissed.

    The lines of the test's own say when the records change: they ask the server for the
    closed tasks, which the page never asks for, and the server of the test changes its
    records before it answers that.
    """

    READ_ONLY = True
    BUDGET = 200000
    STEPS = """
    const task = item(REPORT);
    task.querySelector(".line").click();
    await until("the task that was clicked", function () {
      return task.querySelector(".whole .said h3");
    });
    const whole = task.querySelector(".whole");
    const words = whole.querySelector(".said .words");
    const command = whole.querySelector(".dismiss button");
    function change() {
      return fetch("/v1/owner/jobs/acme/tasks?state=closed", { headers: {
        Authorization: "Bearer " + JSON.parse(sessionStorage.getItem("jobos-page-key")).key } });
    }
    command.focus();
    select(words.firstChild, 7, 11);
    seen.held = [document.activeElement === command, selected()];

    await at(65000);
    seen.second = { open: view(REPORT).open, place: document.activeElement === command,
                    selected: selected(), address: location.hash,
                    same: task.querySelector(".whole") === whole &&
                          whole.querySelector(".said .words") === words };
    await change();

    await at(125000);
    seen.third = { view: view(REPORT), place: document.activeElement === command,
                   reply: task.querySelector("textarea").value,
                   same: item(REPORT) === task && task.querySelector(".whole") === whole };
    await change();

    await at(185000);
    seen.fourth = { numbers: numbers(), view: view(REPORT), address: location.hash,
                    place: document.activeElement === task.querySelector(".line"),
                    same: item(REPORT) === task && task.querySelector(".whole") === whole,
                    link: link() };
    task.querySelector(".line").click();
    await sleep(100);
    seen.gone = { numbers: numbers(), address: location.hash };
    """

    @classmethod
    def records(cls):
        cls.report = cls.ask(5, "Please send the report by Friday.")
        cls.memo = cls.ask(6, "Where do I find the memo?", "Ada Example", ADA, "Ada Example")
        cls.tasks.draft("acme", cls.report, DRAFT)

        def third():
            cls.chart = cls.ask(7, "And the chart, please.", MARKUP)
            cls.tasks.draft("acme", cls.report, "It is attached now.")

        changes = iter((third, lambda: cls.tasks.close("acme", cls.report, "dismissed")))
        listing, one = cls.tasks.tasks, cls.tasks.task
        cls.asked = []

        def tasks(job, state=None):
            """The list as the records give it. Before the list of the closed tasks is
            given, the records change."""
            if state == "closed":
                next(changes)()
            return listing(job, state)

        def task(job, identifier):
            cls.asked.append(str(identifier))
            return one(job, identifier)

        cls.tasks.tasks, cls.tasks.task = tasks, task
        cls.addClassCleanup(delattr, cls.tasks, "tasks")
        cls.addClassCleanup(delattr, cls.tasks, "task")

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("REPORT", str(cls.report))

    def test_a_list_asked_for_by_itself_leaves_the_open_task_open_and_untouched(self):
        """The keyboard's place is on the button that copies the command and a part of the
        message is selected. The task says what it said, and nothing of it is written
        anew."""
        seen = self.driven()
        self.assertEqual(seen["held"], [True, "send"])
        self.assertEqual(seen["second"], {
            "open": "true", "place": True, "selected": "send", "same": True,
            "address": seen["second"]["address"]})
        self.assertIn(f"task={self.report}", seen["second"]["address"].split("&"))

    def test_the_open_task_is_asked_for_again_with_the_list(self):
        self.assertEqual(self.asked, [str(self.report)] * 4,
                         "when it is opened, and after one, two and three minutes")

    def test_what_changed_of_the_open_task_is_shown_and_the_keyboards_place_stays(self):
        third = self.driven()["third"]
        self.assertEqual((third["place"], third["same"]), (True, True))
        said = third["view"]["said"]
        self.assertEqual(said[said.index("h3: After it") + 2], "p.words: And the chart, please.")
        self.assertTrue(said[said.index("h3: After it") + 1].endswith(", from " + MARKUP))
        self.assertEqual(said[-1], "p.words: " + DRAFT)
        self.assertIn(", replaced by a newer draft, ", said[-2])
        self.assertEqual(third["reply"], "It is attached now.")

    def test_a_task_that_is_closed_while_it_is_open_stays_and_says_that_it_is_closed(self):
        """It is no longer among the open tasks, so it stands last. Its draft and the
        command that dismisses are gone, and the keyboard's place, which was on the
        command's button, is on the task's line. The command that opens it again is there."""
        fourth = self.driven()["fourth"]
        self.assertEqual(fourth["numbers"], [str(self.chart), str(self.memo), str(self.report)])
        view = fourth["view"]
        self.assertEqual((view["stands"], view["open"], view["reply"], view["dismiss"]),
                         ("closed: it was dismissed", "true", False,
                          f"jobos server task acme {self.report} --mine"))
        self.assertEqual((fourth["place"], fourth["same"], fourth["link"]), (True, True, "Tasks"))
        self.assertIn(f"task={self.report}", fourth["address"].split("&"))
        self.assertIn(", set aside when the task was closed, ", view["said"][-2])

    def test_it_leaves_the_list_when_the_person_closes_it(self):
        gone = self.driven()["gone"]
        self.assertEqual(gone["numbers"], [str(self.chart), str(self.memo)])
        self.assertNotIn("task=", gone["address"])


if __name__ == "__main__":
    unittest.main()
