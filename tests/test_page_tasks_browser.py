"""The page's view of tasks, as a headless Chrome shows it against a server of this test.

Every task here is made up and filed through the server's records. The Chrome is the one of
`tests/test_page_browser.py`, started the same way: no window, a profile and a home in a
temporary directory, loopback only. The page is read once, after its script has run.

A page that is read once shows nothing of what a person does on it: a click, or a minute
that passes. For that the server of the test sends the page's script with lines of the
test's own after it (`DRIVER`). They press the page's buttons as a person would, wait in
the Chrome's own time, in which a minute passes at once, and write what they found into
the page, where the test reads it. The browser's clipboard is replaced there by a stand-in
that keeps what was written to it, so that nothing reaches a real clipboard. The lines
reach the page's script only as a person does, through what the page shows.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import functools
import json
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import page
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests.test_page_browser import chrome, loaded
from tests.test_server_tasks import Clock, delivery, read, said

ROUND = "19:round@thread.v2"   # a conversation of several people, with a title of its own
ADA = "19:ada@thread.v2"       # a conversation with one person, which goes by her name
PLANS = "19:plans@thread.v2"

MARKUP = '<img src=x onerror="document.title=1">'
TITLE = "Plans <b>2027</b>"
ASKED = "Is <script>document.title = 2</script> the tag we use?"
WRITTEN = 'Yes: <script>document.title = 3</script>\nand <img src=x onerror="document.title=4">.'
DRAFT = "It is attached.\nThe chart is on page two.\n\nAsk me for the figures."
LONG = ("Could you check  whether the figures\nin the second table still match the ones we "
        "sent last week, and tell me before the call?")
# As many characters as the line of a task shows, one of them a sign that is two units long
# in the script's own strings.
EIGHTY = ("Can you look at the build? \U0001f642 It has failed since this morning on both the "
          "hosts.")
TURNED = "Dee \u202eFourth"    # a name that turns the direction of writing
UNBROKEN = "a" * 40 + "/" + "b" * 50   # a word that is wider than a small screen
SENTENCE = "Chrome <b>is</b> closed, or the extension is not connected."

UNREAD = "Nothing is read for this job yet: no reader has delivered its chats."
NOTHING = "Nothing awaits you: no task of this job is open."
REFUSED = "The browser did not let this page copy. The text is selected: copy it yourself."
UNREACHABLE = ("The JobOS server does not answer. Start it with jobos server run, then load "
               "this page again.")

DRIVER = """
(function () {
  const seen = {};
  const wrote = [];
  const began = Date.now();
  let refuse = false;
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
    writeText: function (text) {
      if (refuse) {
        return Promise.reject(new Error("not allowed"));
      }
      wrote.push(text);
      return Promise.resolve();
    }
  } });
  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }
  function at(ms) {
    return sleep(Math.max(0, ms - (Date.now() - began)));
  }
  function one(selector) {
    return document.querySelector(selector);
  }
  function all(selector) {
    return Array.from(document.querySelectorAll(selector));
  }
  async function until(found) {
    for (let tries = 0; tries < 200 && !found(); tries += 1) {
      await sleep(50);
    }
  }
  function numbers() {
    return all("#open .task .number").map(function (number) { return number.textContent; });
  }
  function item(number) {
    return all("#open .task").filter(function (task) {
      return task.querySelector(".number").textContent === String(number);
    })[0];
  }
  function view(number) {
    const task = item(number);
    const whole = task.querySelector(".whole");
    return {
      stands: task.querySelector(".stands").textContent,
      open: task.querySelector(".line").getAttribute("aria-expanded"),
      draft: Boolean(task.querySelector(".draft")),
      said: whole && Array.from(whole.querySelectorAll(".said h3, .said p")).map(
        function (part) {
          return part.tagName.toLowerCase() + (part.className ? "." + part.className : "") +
            ": " + part.textContent;
        }),
      dismiss: whole && !whole.querySelector(".dismiss").hidden
        ? whole.querySelector(".dismiss code").textContent : null
    };
  }
  function select(node, from, to) {
    const range = document.createRange();
    range.setStart(node, from);
    range.setEnd(node, to);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
  }
  function selected() {
    return String(window.getSelection());
  }
  async function drive() {
    await until(function () { return one("#open .task"); });
    /*STEPS*/
  }
  drive().catch(function (fault) {
    seen.fault = String(fault && fault.stack || fault);
  }).then(function () {
    const report = document.createElement("pre");
    report.id = "driven";
    report.textContent = JSON.stringify(seen);
    document.body.appendChild(report);
  });
}());
"""


def filed(store, clock, client, number, text, author="Ben Sample", chat=ROUND,
          title="Budget round", job="acme", **more):
    """The number of a task that waits: a message of somebody else, delivered a minute
    after whatever was delivered before it."""
    clock.now += 60
    message = said(number, text, author, **more)
    store.tasks.file(job, client, delivery(read(message, chat=chat, title=title)))
    return next(task["id"] for task in Tasks.tasks(store.tasks, job)
                if (task["conversation"], task["message"]) == (chat, message["id"]))


def raw(element):
    """The text of an element as it stands in the page, with its line breaks."""
    return "".join(element.strings())


class Tasked(unittest.TestCase):
    """A server with the jobs `acme` and `globex`, four paired computers and whatever a
    class files in `records`, and a Chrome that loads its page as `load` says."""

    STEPS = ""        # what the lines of the test's own do in the page, if anything
    BUDGET = 20000    # the milliseconds of the page's own time after which it is read

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.clock = Clock()
        cls.store = Store(root / "server.db", clock=cls.clock)
        cls.addClassCleanup(cls.store.close)
        cls.tasks = cls.store.tasks
        cls.store.add_job("acme", "Acme Ltd")
        cls.store.add_job("globex")
        cls.laptop, _ = cls.store.pair(cls.store.invite("acme"), "laptop", "linux")
        cls.other, _ = cls.store.pair(cls.store.invite("acme"), MARKUP, "windows")
        cls.desk, _ = cls.store.pair(cls.store.invite("acme"), "desk", "linux")
        cls.tower, _ = cls.store.pair(cls.store.invite("globex"), "tower", "linux")
        cls.ask = functools.partial(filed, cls.store, cls.clock, cls.laptop.id)
        cls.records()

        cls.service = Service(cls.store, Archive(root), "owner-token-for-tests",
                              ffmpeg=str(root / "no-ffmpeg"))
        cls.service.settings = {}
        server = make_server(cls.service)
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        cls.port = server.server_address[1]
        # A short path of its own: a Chrome keeps a socket under its profile, and the path
        # of a socket has a limit.
        cls.home = Path(tempfile.mkdtemp(prefix="c"))
        cls.addClassCleanup(shutil.rmtree, cls.home, True)
        if cls.STEPS:
            served, lines = page.file, DRIVER.replace("/*STEPS*/", cls.steps()).encode()
            sent = mock.patch.object(page, "file", lambda name: served(name) + (
                lines if name == "page.js" else b""))
            sent.start()
            cls.addClassCleanup(sent.stop)
        cls.load()

    @classmethod
    def records(cls):
        """File what the class needs before the server listens."""

    @classmethod
    def steps(cls):
        return cls.STEPS

    @classmethod
    def load(cls):
        cls.page = cls.opened("acme")

    @classmethod
    def opened(cls, job, more=""):
        """The page of a job as the Chrome leaves it, signed in with a ticket of its own.
        `more` is what else the address says after the job."""
        address = (f"http://127.0.0.1:{cls.port}/#ticket={cls.service.page.ticket()}"
                   f"&job={job}{more}")
        return loaded(chrome(), cls.home, address, cls.BUDGET)

    def found(self, elements, **wanted):
        """The elements that have these attributes, `tag` and `klass` among them. What is
        searched is a list of elements, or everything inside one element."""
        if not isinstance(elements, list):
            elements = list(elements.walk())

        def has(element):
            return all(element.tag == value if name == "tag" else
                       value in (element.attrs.get("class") or "").split() if name == "klass"
                       else element.attrs.get(name) == value for name, value in wanted.items())
        return [element for element in elements if has(element)]

    def one(self, elements, **wanted):
        (element,) = self.found(elements, **wanted)
        return element

    def driven(self):
        """What the lines of the test's own found in the page."""
        seen = json.loads(raw(self.one(self.page, id="driven")))
        self.assertNotIn("fault", seen)
        return seen


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Shown(Tasked):
    """The page of a job with tasks in every open state, and of a job without any: before
    a reader has delivered for it, and after its reader's only delivery failed."""

    @classmethod
    def records(cls):
        cls.report = cls.ask(5, "Please send the report by Friday.")
        cls.build = cls.ask(6, EIGHTY, "Ada Example", ADA, "Ada Example")
        cls.long = cls.ask(7, LONG, "Ada Example", ADA, "Ada Example")
        cls.invoice = cls.ask(8, "Where is the invoice?", TURNED)
        cls.picture = cls.ask(9, "", images=1)
        cls.tag = cls.ask(10, ASKED, MARKUP, PLANS, TITLE)
        cls.thanks = cls.ask(11, "Thank you.")
        cls.tasks.card("acme", cls.invoice, "card-1", "working")
        cls.tasks.draft("acme", cls.report, DRAFT)
        cls.tasks.draft("acme", cls.tag, WRITTEN)
        cls.tasks.close("acme", cls.thanks, "dismissed")

        # What the readers met, oldest first: twelve events, of which the page lists ten.
        def deliver(client, *reads, **more):
            cls.clock.now += 60
            cls.tasks.file("acme", client.id, delivery(*reads, **more))

        deliver(cls.laptop, *[read(chat=f"19:{number}@thread.v2", title=f"Chat {number}",
                                   mark="lost") for number in range(1, 6)])
        deliver(cls.other, read(chat=ROUND, title="Budget round", mark="lost"))
        for _ in range(3):
            deliver(cls.other, ok=False, error="not_connected", detail=SENTENCE)
        deliver(cls.laptop, read(chat=PLANS, title=TITLE, complete=False))
        for _ in range(3):
            deliver(cls.laptop, {"id": ADA, "ok": False, "error": "not_open"})
        for _ in range(3):
            deliver(cls.desk, ok=False, error="signed_out", detail="It asks for a sign-in.")
        deliver(cls.desk)
        deliver(cls.desk, ok=False, error="busy", detail="Another program has the browser.")
        # A kind of event that a later server may keep and this page does not know, from
        # a computer that the server no longer knows.
        with cls.store._lock:
            cls.store._connection.execute(
                "INSERT INTO reader_events (job, client, source, at, kind) "
                "VALUES ('acme', 'gone', 'teams', ?, 'paused')", (cls.clock.now,))

    @classmethod
    def load(cls):
        cls.page = cls.opened("acme")
        cls.unread = cls.opened("globex")
        cls.tasks.file("globex", cls.tower.id, delivery(
            ok=False, error="signed_out", detail="It asks for a sign-in."))
        cls.failing = cls.opened("globex")

    def lines(self, klass):
        """What stands under `klass` in the line of each task, in the order of the list."""
        return [self.one(self.one(task, klass="line"), klass=klass)
                for task in self.found(self.page, klass="task")]

    def test_the_open_tasks_stand_in_the_order_of_the_command_with_their_words(self):
        """Those whose draft is ready first, then the one an agent has, then those that
        wait for one, and the newest first among each. The closed one is not listed."""
        self.assertNotIn("hidden", self.one(self.page, id="tasks").attrs)
        self.assertEqual([number.text() for number in self.lines("number")],
                         [str(number) for number in (self.tag, self.report, self.invoice,
                                                     self.picture, self.long, self.build)])
        self.assertEqual([stands.text() for stands in self.lines("stands")],
                         ["draft ready to send"] * 2 + ["an agent is working on it"]
                         + ["waiting for an agent"] * 3)
        self.assertEqual([who.text() for who in self.lines("who")],
                         [MARKUP, "Ben Sample", TURNED, "Ben Sample", "Ada Example",
                          "Ada Example"])
        self.assertEqual([where.text() for where in self.lines("where")],
                         [TITLE, "Budget round", "Budget round", "Budget round", "", ""],
                         "a conversation with one person has her name, which the line has")
        self.assertEqual([words.text() for words in self.lines("words")],
                         [ASKED, "Please send the report by Friday.", "Where is the invoice?",
                          "(no words)", " ".join(LONG.split())[:80] + "...", EIGHTY])
        self.assertEqual(len(EIGHTY), 80, "a message of 80 characters is shown whole")
        self.assertEqual(self.one(self.page, id="awaited").text(), "")
        self.assertNotIn("Thank you.", self.one(self.page, id="tasks").text())

    def test_a_draft_that_is_ready_stands_whole_under_its_task_with_its_line_breaks(self):
        tasks = self.found(self.page, klass="task")
        drafts = [self.found(task, klass="draft") for task in tasks]
        self.assertEqual([len(found) for found in drafts], [1, 1, 0, 0, 0, 0])
        for (draft,), text in zip(drafts, (WRITTEN, DRAFT)):
            words = self.one(draft, klass="words")
            self.assertEqual(raw(words), text)
            self.assertEqual(words.attrs.get("dir"), "auto")
            self.assertEqual([button.text() for button in self.found(draft, tag="button")],
                             ["Copy the draft"])
        self.assertEqual(len(self.found(self.one(self.page, id="open"), tag="button")), 6 + 2,
                         "the line of each task, and a button for each draft")
        self.assertEqual([task.attrs["class"] for task in tasks],
                         ["task ready"] * 2 + ["task"] * 4)

    def test_what_people_and_a_model_wrote_is_text_and_made_no_element(self):
        inside = {element.tag for element in self.one(self.page, id="tasks").walk()}
        self.assertEqual(inside & {"img", "script", "b", "i", "a"}, set())
        (title,) = self.found(self.page, tag="title")
        self.assertTrue(title.text().startswith("JobOS: Acme Ltd"), "markup that ran")

    def test_what_is_quoted_stands_in_an_isolation_of_its_own(self):
        """A name that turns the direction of writing does not reorder the page's own
        words around it."""
        for klass in ("who", "where", "words"):
            self.assertEqual({element.tag for element in self.lines(klass)}, {"bdi"}, klass)
        (failing,) = self.found(self.one(self.page, id="failing"), tag="p")
        self.assertEqual([part.text() for part in self.found(failing, tag="bdi")],
                         [MARKUP, "not_connected: " + SENTENCE])
        for event in self.found(self.one(self.page, id="events"), tag="li"):
            quoted = [part.text() for part in self.found(event, tag="bdi")]
            self.assertIn(len(quoted), (1, 2), "a computer, and a conversation where it has one")
            self.assertIn(quoted[0], (MARKUP, "laptop", "desk", "gone"))

    def test_the_top_of_the_page_says_how_many_drafts_are_ready_as_a_link_to_the_tasks(self):
        ready = self.one(self.page, id="ready")
        self.assertNotIn("hidden", ready.attrs)
        self.assertEqual(self.one(self.page, id="ready-count").text(), "2 drafts ready to send")
        link = self.one(ready, tag="a")
        self.assertEqual(link.attrs.get("href"), "#tasks")
        for other in (self.unread, self.failing):
            self.assertIn("hidden", self.one(other, id="ready").attrs)

    def test_a_reader_whose_last_delivery_failed_is_said_above_the_list(self):
        """In the words of `jobos server reader`. The reader that found the browser in use
        did not fail, and the one that works is not named."""
        holder = self.one(self.page, id="failing")
        (said,) = self.found(holder, tag="p")
        self.assertRegex(said.text(), r"^%s, teams: last delivery (.+), last good one (.+); "
                         r"the last one failed, not_connected: %s \(3 failed in a row\)$"
                         % (re.escape(MARKUP), re.escape(SENTENCE)))
        last, good = re.search(r"last delivery (.+), last good one (.+);", said.text()).groups()
        self.assertNotEqual(last, good)
        self.assertRegex(last, r"\d")
        elements = self.one(self.page, id="tasks").children
        self.assertLess(elements.index(holder), elements.index(self.one(self.page, id="open")))

    def test_the_newest_ten_events_stand_under_the_tasks_in_the_words_of_the_command(self):
        reported = self.one(self.page, id="reported")
        self.assertNotIn("hidden", reported.attrs)
        self.assertEqual([heading.text() for heading in self.found(reported, tag="h3")],
                         ["What the readers reported"])
        events = [event.text() for event in self.found(reported, tag="li")]
        expected = [
            "gone: paused", "desk: the reader works again", "desk: the reader keeps failing",
            "laptop: cannot be read, Ada Example", f"laptop: messages may be missing, {TITLE}",
            f"{MARKUP}: the reader keeps failing",
            f"{MARKUP}: an unread mark was lost, Budget round",
            "laptop: an unread mark was lost, Chat 5", "laptop: an unread mark was lost, Chat 4",
            "laptop: an unread mark was lost, Chat 3"]
        self.assertEqual(len(events), len(expected))
        for event, said in zip(events, expected):
            # Each begins with its moment, as the browser's language writes it.
            self.assertTrue(event.endswith(", " + said), (event, said))
            self.assertRegex(event[:-len(said)], r"\d")
        elements = self.one(self.page, id="tasks").children
        self.assertLess(elements.index(self.one(self.page, id="open")), elements.index(reported))

    def test_a_job_without_deliveries_says_that_nothing_is_read_yet(self):
        self.assertNotIn("hidden", self.one(self.unread, id="tasks").attrs)
        self.assertEqual(self.one(self.unread, id="awaited").text(), UNREAD)
        self.assertEqual(self.found(self.unread, klass="task"), [])
        self.assertEqual(self.found(self.one(self.unread, id="failing"), tag="p"), [])
        self.assertIn("hidden", self.one(self.unread, id="reported").attrs)

    def test_a_job_whose_readers_last_delivery_failed_says_so_above_its_empty_list(self):
        (said,) = self.found(self.one(self.failing, id="failing"), tag="p")
        self.assertRegex(said.text(), r"^tower, teams: last delivery (.+), no good one yet; the "
                         r"last one failed, signed_out: It asks for a sign-in\. "
                         r"\(1 failed in a row\)$")
        self.assertEqual(self.one(self.failing, id="awaited").text(), NOTHING)
        self.assertEqual(self.found(self.failing, klass="task"), [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Pressed(Tasked):
    """The buttons of the page, pressed, and the page held to a width of 360 pixels."""

    STEPS = """
    const task = one("#open .task.ready");
    const button = task.querySelector(".draft button");
    const refused = task.querySelector(".draft .trouble");
    seen.label = button.textContent;
    button.click();
    await sleep(20);
    seen.copied = { wrote: wrote.slice(), says: button.textContent,
                    said: one("#copied").textContent };
    await sleep(3000);
    seen.later = { says: button.textContent, said: one("#copied").textContent };
    refuse = true;
    button.click();
    await sleep(20);
    seen.refused = { wrote: wrote.length, says: button.textContent,
                     said: refused.textContent, selected: selected() };
    refuse = false;
    button.click();
    await sleep(20);
    seen.again = { wrote: wrote.length, said: refused.textContent };
    all("#open .task.ready .draft button")[1].click();
    await sleep(20);
    seen.other = wrote[wrote.length - 1];

    button.click();
    await sleep(1500);
    button.click();
    await sleep(1000);
    seen.twice = button.textContent;
    await sleep(1200);
    seen.after = button.textContent;

    window.getSelection().removeAllRanges();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
    button.click();
    await sleep(20);
    seen.none = { says: button.textContent, said: refused.textContent, selected: selected() };

    seen.weights = all("#open .task .line .words").map(function (words) {
      return window.getComputedStyle(words).fontWeight;
    });
    seen.shown = all("#open .task.ready .draft .words").map(function (words) {
      return words.innerText;
    });

    window.scrollTo(0, 0);
    const address = location.hash;
    one("#to-tasks").click();
    seen.link = { address: location.hash === address, place: document.activeElement.id,
                  down: window.scrollY > 0,
                  top: Math.round(one("#tasks").getBoundingClientRect().top) };

    /* The Chrome's window is no narrower than 500 pixels, so the page is given the width
       of a small screen here. No rule of the style sheet asks for a width below 44rem. */
    document.documentElement.style.width = "360px";
    await sleep(20);
    seen.wide = Math.round(one("main").getBoundingClientRect().width);
    seen.outside = all("body *").filter(function (element) {
      const box = element.getBoundingClientRect();
      const within = element.closest("#tasks, #ready");
      return box.width > 1 && (box.left < 0 || box.right > 360.5 ||
        (within && element.scrollWidth > element.clientWidth + 1));
    }).map(function (element) { return element.tagName + "." + element.className; });
    """

    @classmethod
    def records(cls):
        # One conversation in which every text is a word wider than the screen.
        cls.wide = cls.ask(4, UNBROKEN, UNBROKEN, "19:wide@thread.v2", UNBROKEN[::-1])
        cls.report = cls.ask(5, "Please send the report by Friday.")
        cls.long = cls.ask(6, LONG, "Ada Example", ADA, "Ada Example")
        cls.tag = cls.ask(7, ASKED, MARKUP, PLANS, TITLE)
        cls.tasks.draft("acme", cls.wide, UNBROKEN)
        cls.tasks.draft("acme", cls.report, DRAFT)
        cls.tasks.draft("acme", cls.tag, WRITTEN)
        cls.tasks.file("acme", cls.laptop.id, delivery(
            read(chat="19:wide@thread.v2", title=UNBROKEN[::-1], mark="lost")))
        cls.tasks.file("acme", cls.other.id, delivery(
            ok=False, error="not_connected", detail=UNBROKEN))

    def test_the_button_puts_exactly_the_drafts_text_on_the_clipboard(self):
        seen = self.driven()
        self.assertEqual(seen["label"], "Copy the draft")
        self.assertEqual(seen["copied"]["wrote"], [WRITTEN], "with its markup and line breaks")
        self.assertEqual(seen["other"], DRAFT, "each button copies the draft it stands beside")

    def test_the_button_says_for_a_moment_that_it_copied(self):
        seen = self.driven()
        self.assertEqual(seen["copied"]["says"], "Copied")
        self.assertEqual(seen["copied"]["said"], "The text is on the clipboard.")
        self.assertEqual(seen["later"], {"says": "Copy the draft", "said": ""})

    def test_where_the_browser_refuses_the_page_says_so_and_selects_the_draft(self):
        seen = self.driven()
        self.assertEqual(seen["refused"], {"wrote": 1, "says": "Copy the draft",
                                           "said": REFUSED, "selected": WRITTEN})
        self.assertEqual(seen["again"], {"wrote": 2, "said": ""},
                         "the sentence goes when the next copy is made")

    def test_a_second_click_within_the_moment_begins_the_moment_anew(self):
        """The button says that it copied for a whole moment after the last click: the end
        of the first click's moment does not take the word away."""
        seen = self.driven()
        self.assertEqual((seen["twice"], seen["after"]), ("Copied", "Copy the draft"))

    def test_a_browser_that_gives_the_page_no_clipboard_is_one_that_refuses(self):
        self.assertEqual(self.driven()["none"], {"says": "Copy the draft", "said": REFUSED,
                                                 "selected": WRITTEN})

    def test_the_words_of_a_message_look_the_same_whatever_its_task_awaits(self):
        self.assertEqual(self.driven()["weights"], ["400"] * 4)

    def test_a_draft_is_shown_with_its_line_breaks(self):
        """What the page shows of a draft, and not only what its markup holds."""
        self.assertEqual(self.driven()["shown"], [WRITTEN, DRAFT, UNBROKEN])

    def test_the_link_at_the_top_leads_down_to_the_tasks_and_leaves_the_address(self):
        seen = self.driven()
        self.assertEqual(seen["link"]["address"], True)
        self.assertEqual(seen["link"]["place"], "tasks-head", "the keyboard's place")
        self.assertEqual(seen["link"]["down"], True)
        self.assertLess(seen["link"]["top"], 400)

    def test_nothing_of_the_tasks_is_wider_than_a_screen_of_360_pixels(self):
        seen = self.driven()
        self.assertLessEqual(seen["wide"], 360)
        self.assertEqual(seen["outside"], [])
        self.assertEqual(len(self.found(self.page, klass="task")), 4)
        self.assertEqual(len(self.found(self.one(self.page, id="failing"), tag="p")), 1)
        self.assertEqual(len(self.found(self.one(self.page, id="events"), tag="li")), 1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AskedAgain(Tasked):
    """Five minutes on the page of a job whose tasks change on the server meanwhile.

    The server of the test changes its records after each answer with the list, so each
    time the page asks again it is given another list:

    1. after the first answer a new message comes in and a task is dismissed;
    2. after the second the task that an agent had gets its draft, which puts it before
       the tasks whose drafts were ready;
    3. after the third the new task gets a draft, which puts it before all;
    4. after the fourth that task is dismissed and a draft is replaced.

    An item of the list that is taken out of the page and put in again loses the keyboard's
    place and what is selected in it. So each answer comes while one of the two, or each in
    a task of its own, is where a careless page would lose it.
    """

    BUDGET = 330000
    STEPS = """
    const report = item(REPORT);
    const memo = item(MEMO);
    const invoice = item(INVOICE);
    const button = report.querySelector(".draft button");
    function words(task) {
      return task.querySelector(".draft .words");
    }
    function kept() {
      return item(REPORT) === report && item(MEMO) === memo && item(INVOICE) === invoice;
    }
    seen.first = numbers();
    button.focus();
    select(words(memo).firstChild, 13, 19);
    seen.held = [document.activeElement === button, selected()];
    one("#earlier").click();
    await sleep(1000);
    seen.day = { kept: kept(), place: document.activeElement === button,
                 selected: selected() };

    await at(65000);
    seen.second = { numbers: numbers(), place: document.activeElement === button,
                    selected: selected(), count: one("#ready-count").textContent,
                    kept: kept() };
    window.getSelection().removeAllRanges();

    await at(125000);
    seen.third = { numbers: numbers(), place: document.activeElement === button,
                   count: one("#ready-count").textContent,
                   stands: invoice.querySelector(".stands").textContent,
                   draft: words(invoice).textContent, kept: kept() };
    button.blur();
    select(words(report).firstChild, 3, 14);
    seen.heldThen = [document.activeElement === document.body, selected()];
    one("#again").click();

    await at(128000);
    seen.fourth = { numbers: numbers(), selected: selected(),
                    count: one("#ready-count").textContent, kept: kept() };
    const failing = one("#failing p");
    select(failing.childNodes[1], 2, 7);
    seen.heldLast = selected();
    Object.defineProperty(document, "visibilityState", {
      configurable: true, get: function () { return "hidden"; } });

    await at(245000);
    seen.hidden = { numbers: numbers(), draft: words(report).textContent };
    delete document.visibilityState;
    seen.front = document.visibilityState;

    await at(302000);
    seen.fifth = { numbers: numbers(), draft: words(report).textContent,
                   selected: selected(), same: one("#failing p") === failing,
                   kept: kept() };

    const real = window.fetch;
    window.fetch = function () { return Promise.reject(new TypeError("no server")); };
    one("#again").click();
    await sleep(100);
    seen.unreachable = { said: one("#awaited").textContent, numbers: numbers() };
    window.fetch = real;
    button.focus();
    select(words(invoice).firstChild, 3, 11);
    one("#again").click();

    await at(306000);
    seen.sixth = { said: one("#awaited").textContent, numbers: numbers(),
                   place: document.activeElement === button, selected: selected() };
    function choose(job) {
      one("#job").value = job;
      one("#job").dispatchEvent(new Event("change"));
    }
    window.fetch = function () { return Promise.reject(new TypeError("no server")); };
    choose("globex");
    await sleep(100);
    seen.away = { said: one("#awaited").textContent, numbers: numbers(),
                  ready: one("#ready").hidden, failing: all("#failing p").length,
                  reported: one("#reported").hidden };
    window.fetch = real;
    choose("acme");

    await at(312000);
    seen.back = { numbers: numbers(), failing: all("#failing p").length,
                  events: all("#events li").length, reported: one("#reported").hidden };
    one("#again").click();
    choose("globex");

    await at(318000);
    seen.other = { title: one("#title").textContent, said: one("#awaited").textContent,
                   numbers: numbers(), ready: one("#ready").hidden,
                   tasks: one("#tasks").hidden };
    """

    @classmethod
    def records(cls):
        cls.memo = cls.ask(4, "Where do I find the memo?")
        cls.report = cls.ask(5, "Please send the report by Friday.")
        cls.invoice = cls.ask(6, "Where is the invoice?", "Ada Example", ADA, "Ada Example")
        cls.build = cls.ask(7, "Can you look at the build?")
        cls.tasks.draft("acme", cls.memo, "It is in the shared folder.")
        cls.tasks.draft("acme", cls.report, DRAFT)
        cls.tasks.card("acme", cls.invoice, "card-1", "working")
        cls.tasks.file("acme", cls.laptop.id, delivery(read(chat=PLANS, title=TITLE,
                                                             mark="lost")))
        cls.tasks.file("acme", cls.other.id, delivery(
            ok=False, error="not_connected", detail=SENTENCE))

        def first():
            cls.chart = cls.ask(8, "And the chart, please.")
            cls.tasks.close("acme", cls.build, "dismissed")

        def fourth():
            cls.tasks.close("acme", cls.chart, "dismissed")
            cls.tasks.draft("acme", cls.report, "It is attached now.")

        changes = iter((
            first,
            lambda: cls.tasks.draft("acme", cls.invoice, "It was paid on Monday."),
            lambda: cls.tasks.draft("acme", cls.chart, "The chart is attached."),
            fourth))
        cls.asked, other = [], threading.Event()

        def tasks(job, state=None):
            """The list as the records give it. Then the records change. The last answer
            for `acme` is held back until the list of the other job was asked for, so that
            it reaches a page that shows the other job by then."""
            found = Tasks.tasks(cls.tasks, job, state)
            cls.asked.append((job, state))
            if job != "acme":
                other.set()
            elif cls.asked.count((job, state)) == 8:
                other.wait(10)
                time.sleep(0.3)
            else:
                next(changes, lambda: None)()
            return found

        cls.tasks.tasks = tasks
        cls.addClassCleanup(delattr, cls.tasks, "tasks")

    @classmethod
    def steps(cls):
        steps = cls.STEPS
        for name in ("REPORT", "MEMO", "INVOICE"):
            steps = steps.replace(name, str(getattr(cls, name.lower())))
        return steps

    def numbered(self, *names):
        return [str(getattr(self, name)) for name in names]

    def test_the_list_is_asked_for_when_the_page_is_signed_in(self):
        seen = self.driven()
        self.assertEqual(seen["first"], self.numbered("report", "memo", "invoice", "build"))
        self.assertEqual(self.asked[0], ("acme", "open"))

    def test_it_is_asked_for_by_itself_after_a_minute_and_shows_what_changed(self):
        second = self.driven()["second"]
        self.assertEqual(second["numbers"], self.numbered("report", "memo", "invoice", "chart"))
        self.assertEqual(second["count"], "2 drafts ready to send")

    def test_a_list_asked_for_by_itself_keeps_the_keyboards_place_and_what_is_selected(self):
        """The keyboard's place is on the button of one task and a part of another task's
        draft is selected. Neither task changed, and neither is touched."""
        seen = self.driven()
        self.assertEqual(seen["held"], [True, "shared"])
        self.assertEqual((seen["second"]["place"], seen["second"]["selected"]),
                         (True, "shared"))
        self.assertTrue(seen["second"]["kept"], "a task that stays keeps its item")

    def test_the_task_with_the_keyboards_place_stays_where_another_goes_before_it(self):
        """A task gets its draft and belongs before the one whose button has the keyboard's
        place. It is the one that is moved."""
        self.assertEqual(self.driven()["third"], {
            "numbers": self.numbered("invoice", "report", "memo", "chart"), "place": True,
            "count": "3 drafts ready to send", "stands": "draft ready to send",
            "draft": "It was paid on Monday.", "kept": True})

    def test_look_again_asks_at_once_and_what_is_selected_stays_selected(self):
        """The keyboard's place is nowhere in the list now, and a part of a draft is
        selected. The new task gets a draft and belongs before all others: they stay where
        they are, and it is moved."""
        seen = self.driven()
        self.assertEqual(seen["heldThen"], [True, "is attached"])
        self.assertEqual(seen["fourth"], {
            "numbers": self.numbered("chart", "invoice", "report", "memo"),
            "selected": "is attached", "count": "4 drafts ready to send", "kept": True})

    def test_nothing_is_asked_for_while_the_tab_is_hidden(self):
        seen = self.driven()
        self.assertEqual(seen["hidden"], {"numbers": seen["fourth"]["numbers"], "draft": DRAFT},
                         "two minutes passed, and the page shows what it showed")
        self.assertEqual(seen["front"], "visible")
        fifth = seen["fifth"]
        self.assertEqual((fifth["numbers"], fifth["draft"], fifth["kept"]),
                         (self.numbered("invoice", "report", "memo"), "It is attached now.",
                          True), "in front again, it asks at its next minute")
        self.assertEqual(sorted(self.asked), [("acme", "open")] * 8 + [("globex", "open")],
                         "for acme when the page loads, after one, two and five minutes, "
                         "three times when it is told to look again, and when acme is "
                         "chosen anew")

    def test_what_is_selected_in_the_line_of_a_failing_reader_stays_selected(self):
        """A person selects the sentence of a reader's failure to copy it. The line says
        the same after the next answer, and is not written anew."""
        seen = self.driven()
        self.assertEqual(seen["heldLast"], "teams")
        self.assertEqual((seen["fifth"]["selected"], seen["fifth"]["same"]), ("teams", True))

    def test_where_no_answer_comes_the_page_says_so_and_keeps_what_it_shows(self):
        seen = self.driven()
        self.assertEqual(seen["unreachable"], {"said": UNREACHABLE,
                                               "numbers": seen["fifth"]["numbers"]})
        self.assertEqual((seen["sixth"]["said"], seen["sixth"]["numbers"]),
                         ("", seen["fifth"]["numbers"]), "the sentence goes with the next answer")

    def test_a_task_before_the_one_with_the_keyboards_place_keeps_what_is_selected_in_it(self):
        sixth = self.driven()["sixth"]
        self.assertEqual((sixth["place"], sixth["selected"]), (True, "was paid"))

    def test_another_day_of_the_same_job_leaves_the_tasks_as_they_are(self):
        """Tasks belong to the job and to no day: the list is neither asked for nor
        written anew."""
        self.assertEqual(self.driven()["day"], {"kept": True, "place": True,
                                                "selected": "shared"})

    def test_the_tasks_of_one_job_do_not_stay_under_another_that_gives_no_answer(self):
        self.assertEqual(self.driven()["away"], {"said": UNREACHABLE, "numbers": [],
                                                 "ready": True, "failing": 0,
                                                 "reported": True})

    def test_a_job_that_is_chosen_again_is_shown_whole_again(self):
        """The other job gave no answer. The failing reader and the events of this one
        say what they said before, and they are written again all the same."""
        seen = self.driven()
        self.assertEqual(seen["back"], {"numbers": seen["fifth"]["numbers"], "failing": 1,
                                        "events": 1, "reported": False})

    def test_the_list_of_another_job_is_asked_for_when_that_job_is_chosen(self):
        """The list of the first job is asked for once more just before, and its answer
        comes last: it is dropped, because the page shows the other job by then."""
        other = self.driven()["other"]
        self.assertTrue(other["title"].startswith("globex, "))
        self.assertEqual(other, {"title": other["title"], "said": UNREAD, "numbers": [],
                                 "ready": True, "tasks": False})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SignedInAgain(Tasked):
    """A page whose key the server has forgotten, as it does when it starts again, and
    which is then given a new ticket in its address."""

    STEPS = """
    seen.first = numbers();
    seen.count = one("#ready-count").textContent;
    await fetch("/v1/page/session", { method: "POST",
                                      body: JSON.stringify({ ticket: "forget" }) });
    one("#again").click();
    await sleep(500);
    seen.out = { tasks: one("#tasks").hidden, ready: one("#ready").hidden,
                 day: one("#shown").hidden, said: one("#said").textContent };
    location.hash = "#ticket=TICKET&job=acme";
    await sleep(500);
    seen.again = { tasks: one("#tasks").hidden, ready: one("#ready").hidden,
                   day: one("#shown").hidden, numbers: numbers(),
                   kept: location.hash.indexOf("ticket") < 0 };
    """

    @classmethod
    def records(cls):
        cls.report = cls.ask(5, "Please send the report by Friday.")
        cls.tasks.draft("acme", cls.report, DRAFT)

    @classmethod
    def steps(cls):
        access = cls.service.page
        exchange = access.exchange

        def forgetful(ticket):
            """The exchange of a ticket. The word of the test makes the server forget
            every key first."""
            if ticket == "forget":
                with access._lock:
                    access._keys.clear()
            return exchange(ticket)

        access.exchange = forgetful
        return cls.STEPS.replace("TICKET", access.ticket())

    def test_a_page_that_is_signed_out_shows_no_tasks(self):
        seen = self.driven()
        self.assertEqual(seen["first"], [str(self.report)])
        self.assertEqual(seen["count"], "1 draft ready to send")
        self.assertEqual(seen["out"], {"tasks": True, "ready": True, "day": True,
                                       "said": seen["out"]["said"]})
        self.assertIn("no longer signed in", seen["out"]["said"])

    def test_the_tasks_are_asked_for_when_the_page_is_signed_in_again(self):
        self.assertEqual(self.driven()["again"], {
            "tasks": False, "ready": False, "day": False, "numbers": [str(self.report)],
            "kept": True})


if __name__ == "__main__":
    unittest.main()
