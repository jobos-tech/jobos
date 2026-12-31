"""The view of a job's environment variables on the server's page, in a headless Chrome.

The page can stand on a screen that is recorded. So what the view shows and when is what these
tests hold as much as what it does: no value is on the page and none is asked for before a person
presses a button for it, and none stays when the view, the job or the sign-in ends.

The page is driven as in `tests/test_page_settings_browser.py`, whose browser is on UTC with a job
whose clock is another one. The steps change variables beside the page with the requests that a
program of the owner sends (`beside`). Every value here is made up by the tests. The sentences of
the view that a command prints too are held against those of the command.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import re
import unittest
from unittest import mock

from jobos.server import page, variables_cli
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_files import read
from tests.test_page_settings_browser import Settled
from tests.test_page_views_browser import SIGNED_OUT

AT = DAY + 8 * 3600 + 15 * 60       # 2026-03-14 08:15 UTC, and 20:15 of the day before by the job's
LATER = AT + 26 * 3600              # and a moment of another day by both

MARKUP = "<b>the</b> address & <i>more</i>"
UNREACHABLE = ("The JobOS server does not answer. Start it with jobos server run, then choose "
               "\"Open the page of today\" in the menu of JobOS's icon, if there is one, or run "
               "jobos server page and use the address that it prints.")
HINT = ("Passwords, keys, addresses and settings that the job's programs read. Each belongs to an "
        "environment: Default, which every environment has, or one that you name, such as dev or "
        "prod.")
ONLY_READS = "This sign-in only reads, so no value is shown."
RECORDED = ("The recorder records this screen, so what you see here is in the recording, if this "
            "computer is one that JobOS records.")
BY_ACCIDENT = ("Shown by accident? Change the value where it is used. jobos server delete removes "
               "it only from the recording of this job and of the time that you name.")
NOT_COPIED = "This browser did not let the page copy it. Show it to copy it yourself."
EXACTLY = "Kept exactly as written, quotes and spaces included."
WITHOUT = "The value is kept without the line break at its end."
ANY_LINES = "One line or several, such as a key. Enter begins a new line. " + WITHOUT
ONE_LINE = ("One line. For a value of several lines, such as a key, open the other field: this one "
            "takes the line breaks out.")
SEEN = ("What you type or paste here can be seen, and is in the recording if this computer is "
        "recorded. To add it without showing it: ")
REMOVED = "{} was removed since you looked at it."
NOTHING = " Nothing was changed now."
STAYS = "The value stays unless you write another one."
REPLACES = ("{} has a value already. Put the new one in its place? The old one cannot be brought "
            "back.")
REMOVES = "Remove {}? The programs that read it no longer get it. This cannot be undone."
OF_DEFAULT = "A program that asks for no environment gets these."
OF_ANOTHER = ("A program that asks for {} gets these and those of Default. Where both have a name, "
              "the one here counts.")


class InVariables(Settled):
    """A page that shows the view of the variables, of a job that has those of `HAS`: the
    environment, the name, the value and the description of each. They were all set at `AT`."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme&view=variables"
    HAS = ()

    REACHED = """
    const VALUES = /*VALUES*/;
    function inner(selector) {
      return Array.from(byId("view-variables").querySelectorAll(selector));
    }
    function texts(elements) {
      return elements.map(function (one) { return one.textContent; });
    }
    function visible(element) {
      return element.getClientRects().length > 0;
    }
    /* What is seen of the elements of this kind in a part of the view. */
    function sees(holder, selector) {
      return texts(Array.from(holder.querySelectorAll(selector)).filter(visible));
    }
    /* A variable as it stands in the list. */
    function lineOf(item) {
      return { name: sees(item, ".called").join(), empty: sees(item, ".empty").join(),
               about: sees(item, ".about").join(), day: sees(item, ".day").join() };
    }
    /* Press a button once the view takes a press again, and wait for what comes of it. One that
       says for a moment what it did is given itself in the place of what it says. */
    async function press(holder, says) {
      await sleep(500);
      (typeof says === "string" ? button(holder, says) : says).click();
      await sleep(300);
    }
    /* What can be pressed in the line of a variable, and what stands under its buttons. */
    function under(item) {
      const value = item.querySelector(".value pre");
      return { buttons: sees(item, "button"), value: value && value.innerText,
               says: sees(item, ".hint"), trouble: sees(item, ".trouble") };
    }
    /* What stands in the view: its own sentences, each card, and the parts under them. */
    function view() {
      return {
        title: byId("title").textContent, tab: document.title, words: words(),
        clock: byId("clock").textContent, said: byId("said").textContent,
        says: texts(Array.from(byId("view-variables").children).filter(function (one) {
          return one.tagName === "P" && visible(one);
        })),
        cards: inner(".environment").map(function (card) {
          return { head: sees(card, "h2").join(), says: sees(card, ":scope > p"),
                   lines: Array.from(card.querySelectorAll(".variable")).map(lineOf) };
        }),
        parts: sees(byId("view-variables"), ":scope > .part > h2")
      };
    }
    /* The line of a variable. */
    function item(environment, name) {
      return inner(".environment").filter(function (card) {
        return card.querySelector("h2").textContent.split(",")[0] === environment;
      }).map(function (card) {
        return Array.from(card.querySelectorAll(".variable")).filter(function (one) {
          return one.querySelector(".called").textContent === name;
        })[0];
      })[0];
    }
    /* A button in a part of the view, by what it says. */
    function button(holder, says) {
      return Array.from(holder.querySelectorAll("button")).filter(function (one) {
        return visible(one) && one.textContent === says;
      })[0];
    }
    /* A part of the view by its heading, a field in it by its label, and what a screen reader reads
       out with the field. */
    function part(heading) {
      return inner(".part").filter(function (one) {
        return one.querySelector("h2").textContent === heading;
      })[0];
    }
    function fieldOf(holder, label) {
      const found = Array.from(holder.querySelectorAll("label")).filter(function (one) {
        return visible(one) && one.textContent === label;
      })[0];
      return found && byId(found.htmlFor);
    }
    function described(field) {
      return (field.getAttribute("aria-describedby") || "").split(" ").filter(Boolean).map(
        function (id) { return byId(id).textContent; });
    }
    /* Write into a field as a person does, or choose in a list. */
    function type(holder, label, text) {
      const field = fieldOf(holder, label);
      field.value = text;
      ["input", "change"].forEach(function (kind) {
        field.dispatchEvent(new Event(kind, { bubbles: true }));
      });
    }
    /* The question that stands in a part of the view: its words and its buttons. */
    function question(holder) {
      const asks = holder.querySelector(".question:not(:empty)");
      return asks && [asks.querySelector("p").textContent, sees(asks, "button")];
    }
    /* Press one of its buttons, and wait for what comes of it. */
    function answer(holder, says) {
      return press(holder.querySelector(".question:not(:empty)"), says);
    }
    /* What has the keyboard's place: a button or a field by its words, a line by its name. */
    function place() {
      const at = document.activeElement;
      if (byId("view-variables").contains(at)) {
        return at.className === "variable" ? lineOf(at).name
          : (at.labels && at.labels[0] || at).textContent;
      }
      return at.id;
    }
    /* What the fields say by their labels, and what else there is to press and to read. */
    function form(holder) {
      const found = {};
      Array.from(holder.querySelectorAll("label")).filter(visible).forEach(function (label) {
        found[label.textContent] = byId(label.htmlFor).value;
      });
      return { fields: found, buttons: sees(holder, "button"), trouble: sees(holder, ".trouble") };
    }
    /* Ask the server beside the page, as a program of the owner does. */
    async function beside(what, body, job) {
      const answer = await real.call(window,
        "/v1/owner/jobs/" + (job || "acme") + "/variables" + (what && "/" + what), {
          method: body ? "POST" : "GET", body: body && JSON.stringify(body),
          headers: { Authorization: "Bearer owner-token-for-tests" }
        });
      if (!answer.ok) {
        throw new Error("beside the page it was refused: " + await answer.text());
      }
      return answer.json();
    }
    /* The revision that a variable has on the server now. */
    async function revision(environment, name) {
      const found = (await beside("")).environments.filter(function (one) {
        return one.name === environment;
      })[0].variables;
      return found.filter(function (one) { return one.name === name; })[0].revision;
    }
    /* Remove a variable beside the page, or change it (`more`). */
    async function elsewhere(environment, name, more) {
      const body = { environment: environment, name: name,
                     revision: await revision(environment, name) };
      return beside(more ? "" : "remove", Object.assign(body, more));
    }
    /* Whether a text is anywhere in the page, in what it holds or in a field, or is selected. */
    function anywhere(text) {
      return document.documentElement.outerHTML.indexOf(text) >= 0 ||
        document.documentElement.textContent.indexOf(text) >= 0 ||
        String(window.getSelection()).indexOf(text) >= 0 ||
        Array.from(document.querySelectorAll("input, textarea, select")).some(function (one) {
          return one.value.indexOf(text) >= 0;
        });
    }
    /* The clipboard is a stand-in that keeps what was written to it, or refuses. */
    const wrote = [];
    let refuses = false;
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) {
        if (refuses) {
          return Promise.reject(new Error("not allowed"));
        }
        wrote.push(text);
        return Promise.resolve();
      }
    } });
    function reached() {
      return until("the variables", function () { return inner(".environment").length; });
    }
    await begun();
    await reached();
    await sleep(300);
    """

    @classmethod
    def records(cls):
        super().records()
        cls.now = AT
        cls.instead(cls.store, "clock", lambda: cls.now)
        for environment, name, value, about in cls.HAS:
            cls.store.variables.set("acme", environment, name, "command", 0, value, about)

    # Whether the browser says that it has the style that hides what stands in a field.
    HIDES = True

    @classmethod
    def sent(cls, name, data):
        data = super().sent(name, data)
        if name == "variables.js":
            data += (b"\nwindow.handed = Object.assign(window.handed || {}, "
                     b"{ variables: function () { return page; } });\n")
            if not cls.HIDES:
                data += b"CSS.supports = function () { return false; };\n"
        return data

    @classmethod
    def steps(cls):
        whole = cls.STEPS
        with mock.patch.object(cls, "STEPS", cls.REACHED + whole):
            return super().steps()

    @classmethod
    def given(cls):
        return {"VALUES": [value for _, _, value, _ in cls.HAS if value]}


SOME = (("default", "API_URL", "http:8080/made-up", "the address of the interface"),
        ("default", "LOG_LEVEL", "", ""),
        ("prod", "DB_HOST", "a made-up host", ""),
        ("dev", "DB_HOST", "another made-up host", "where the records are"),
        ("dev", "DB_NAME", "a made-up name", ""))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Listed(InVariables):
    """The variables of a job with three environments, of one that has none, and of one whose names
    are such as a script could trip over."""

    HAS = SOME
    BUDGET = 400_000

    STEPS = """
    seen.view = view();
    seen.under = byId("view-variables").previousElementSibling.id;
    seen.writes = writes(/*AT*/, ZONE).day;
    seen.own = writes(/*AT*/, "UTC").day;
    seen.asked = asked.map(function (one) { return one[0]; });
    seen.sent = sent.slice();
    seen.held = VALUES.filter(anywhere);

    await job("globex");
    seen.none = view();
    await job("beta");
    seen.names = view();
    seen.markup = inner("b, i").length;
    seen.apart = texts(inner(".environment bdi"));
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.add_job("beta")
        # A name with markup in it is refused, so these are written past the rules.
        with cls.store.transaction() as db:
            for number, (environment, name) in enumerate((
                    ("<b>dev</b>", "<i>DB_HOST</i>"), ("constructor", "__proto__"),
                    ("constructor", "constructor"))):
                db.execute("INSERT INTO variables VALUES (?, ?, ?, ?, ?, ?, ?)",
                           ("beta", environment, name, "made up", MARKUP, AT, 900 + number))

    def test_the_title_and_the_hint_say_what_the_view_is_for(self):
        view = self.seen["view"]
        self.assertEqual((view["title"], view["tab"]), (
            "Acme Ltd, Environment variables", "JobOS: Acme Ltd, Environment variables"))
        self.assertEqual((view["says"], view["said"]), ([HINT], ""))

    def test_each_environment_has_a_card_that_says_which_programs_get_its_variables(self):
        """Default is the first, and the others are in the order of their names."""
        cards = self.seen["view"]["cards"]
        self.assertEqual([(card["head"], card["says"]) for card in cards], [
            ("Default, 2 variables", [OF_DEFAULT]),
            ("dev, 2 variables", [OF_ANOTHER.format("dev")]),
            ("prod, 1 variable", [OF_ANOTHER.format("prod")])])

    def test_default_has_its_card_also_when_it_is_empty_and_says_so(self):
        self.assertEqual(self.seen["none"]["cards"], [
            {"head": "Default", "says": [OF_DEFAULT, "No variables yet."], "lines": []}])

    def test_a_line_has_the_name_the_description_whether_it_is_empty_and_the_day_of_its_change(
            self):
        """The day is the one by the job's clock, which is another one by the browser's."""
        self.assertNotEqual(self.seen["writes"], self.seen["own"])
        day = f"changed on {self.seen['writes']}"
        self.assertEqual([card["lines"] for card in self.seen["view"]["cards"]], [
            [{"name": "API_URL", "empty": "", "about": "the address of the interface", "day": day},
             {"name": "LOG_LEVEL", "empty": "empty", "about": "", "day": day}],
            [{"name": "DB_HOST", "empty": "", "about": "where the records are", "day": day},
             {"name": "DB_NAME", "empty": "", "about": "", "day": day}],
            [{"name": "DB_HOST", "empty": "", "about": "", "day": day}]])

    def test_a_name_a_description_and_an_environment_with_markup_in_them_are_text(self):
        """And a name that every object of a script has is one like any other."""
        self.assertEqual([(card["head"], [(line["name"], line["about"]) for line in card["lines"]])
                          for card in self.seen["names"]["cards"]], [
            ("Default", []), ("<b>dev</b>, 1 variable", [("<i>DB_HOST</i>", MARKUP)]),
            ("constructor, 2 variables", [("__proto__", MARKUP), ("constructor", MARKUP)])])
        self.assertEqual(self.seen["markup"], 0)
        self.assertEqual(self.seen["apart"], [
            "<i>DB_HOST</i>", MARKUP, "__proto__", MARKUP, "constructor", MARKUP],
            "each in an isolation of its own")

    def test_the_view_opens_without_a_value_and_asks_for_none(self):
        self.assertEqual((self.seen["held"], self.seen["sent"]), ([], []))
        self.assertIn("variables", self.seen["asked"])
        self.assertNotIn("value", self.seen["asked"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ListedAgain(InVariables):
    """The list is asked for with the question of the minute, and what a command or a program
    changed meanwhile comes into it."""

    HAS = SOME
    BUDGET = 900_000

    STEPS = """
    function minute() {
      return sleep(60000);
    }
    const kept = item("dev", "DB_HOST");
    const card = kept.closest(".environment");
    button(kept, "Show").focus();
    window.getSelection().selectAllChildren(kept.querySelector(".about"));
    asked.length = 0;
    await beside("", { environment: "dev", name: "A_NEW_ONE", revision: 0, value: "x" });
    await beside("", { environment: "constructor", name: "__proto__", revision: 0, value: "x" });
    await elsewhere("prod", "DB_HOST");
    seen.before = view().cards;
    await minute();
    seen.after = view().cards;
    seen.asked = asked.splice(0).map(function (one) { return one[0]; }).sort();
    seen.kept = [item("dev", "DB_HOST") === kept, kept.closest(".environment") === card,
      document.activeElement === button(kept, "Show"), String(window.getSelection())];
    await elsewhere("dev", "DB_HOST", { value: "", description: "somewhere else" });
    await minute();
    seen.changed = lineOf(kept);
    seen.day = writes(/*LATER*/, ZONE).day;

    /* No answer comes: to the question of the minute, and then to that for the list. */
    const works = window.fetch;
    function silent(word) {
      window.fetch = async function (address, more) {
        if (String(address).split("?")[0].endsWith(word)) {
          throw new TypeError("no answer");
        }
        return works(address, more);
      };
    }
    seen.silent = [];
    for (const word of ["/tasks", "/variables"]) {
      silent(word);
      await minute();
      seen.silent.push(view().said);
      window.fetch = works;
      await minute();
      seen.silent.push(view().said);
    }

    /* The answer to a question comes after the one to a later question. */
    let comes = null;
    late = { variables: new Promise(function (go) { comes = go; }) };
    await minute();
    await beside("", { environment: "dev", name: "LAST", revision: 0, value: "x" });
    late = {};
    await minute();
    seen.last = view().cards[2].head;
    comes();
    await sleep(300);
    seen.overtaken = view().cards[2].head;

    /* The view is left before the answer comes. */
    late = { variables: new Promise(function (go) { comes = go; }) };
    await chosen("Timeline");
    await chosen("Environment");
    await chosen("Timeline");
    comes();
    await sleep(300);
    seen.left = byId("view-variables").childNodes.length;
    late = {};
    """

    @classmethod
    def given(cls):
        return {**super().given(), "LATER": LATER}

    @classmethod
    def records(cls):
        super().records()
        # The five were set at one moment, and everything after them at another.
        cls.now = LATER

    def lines(self, step):
        return {card["head"]: [line["name"] for line in card["lines"]] for card in self.seen[step]}

    def test_the_list_comes_again_with_the_question_of_the_minute(self):
        self.assertEqual(self.lines("before"), {
            "Default, 2 variables": ["API_URL", "LOG_LEVEL"],
            "dev, 2 variables": ["DB_HOST", "DB_NAME"], "prod, 1 variable": ["DB_HOST"]})
        self.assertEqual(self.lines("after"), {
            "Default, 2 variables": ["API_URL", "LOG_LEVEL"],
            "constructor, 1 variable": ["__proto__"],
            "dev, 3 variables": ["A_NEW_ONE", "DB_HOST", "DB_NAME"]})
        self.assertEqual(self.seen["asked"], ["clients", "tasks", "variables"])

    def test_a_line_that_is_there_already_is_changed_in_place(self):
        """So neither the keyboard's place nor what is selected is lost to a list that comes
        again."""
        self.assertEqual(self.seen["kept"], [True, True, True, "where the records are"])
        self.assertEqual(self.seen["changed"], {
            "name": "DB_HOST", "empty": "empty", "about": "somewhere else",
            "day": f"changed on {self.seen['day']}"})

    def test_where_no_answer_comes_the_page_says_so_until_one_does(self):
        self.assertEqual(self.seen["silent"], [UNREACHABLE, "", UNREACHABLE, ""])

    def test_an_answer_that_a_later_one_has_overtaken_is_dropped(self):
        self.assertEqual((self.seen["last"], self.seen["overtaken"]), ("dev, 4 variables",) * 2)

    def test_an_answer_that_comes_after_the_view_was_left_makes_no_view(self):
        self.assertEqual(self.seen["left"], 0)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Handed(InVariables):
    """What the view says of how a program gets the variables, and of the files of the records."""

    HAS = SOME[:2]
    BUDGET = 400_000

    STEPS = """
    function how() {
      const part = inner(".part").filter(function (one) {
        return one.querySelector("h2").textContent === "How a program gets them";
      })[0];
      return { says: sees(part, "p.hint"), command: sees(part, "code") };
    }
    const copying = button(byId("view-variables"), "Copy the command");
    seen.alone = how();
    copying.click();
    await sleep(20);
    seen.copied = [copying.textContent, byId("copied").textContent];
    refuses = true;
    copying.click();
    await sleep(20);
    seen.refused = [sees(byId("view-variables"), ".trouble"), String(window.getSelection())];
    refuses = false;
    await beside("", { environment: "test", name: "DB_HOST", revision: 0, value: "x" });
    await beside("", { environment: "dev", name: "DB_HOST", revision: 0, value: "x" });
    await sleep(60000);
    seen.others = how();
    button(byId("view-variables"), "Copy the command").click();
    await sleep(20);
    seen.wrote = wrote.slice();

    seen.settled = view().says;
    await real.call(window, "/v1/owner/unsettled?yes",
      { headers: { Authorization: "Bearer owner-token-for-tests" } });
    await sleep(60000);
    seen.unsettled = view().says;
    seen.last = byId("view-variables").lastElementChild.getAttribute("role");
    await real.call(window, "/v1/owner/unsettled",
      { headers: { Authorization: "Bearer owner-token-for-tests" } });
    await sleep(60000);
    seen.again = view().says;
    """

    @classmethod
    def records(cls):
        super().records()
        cls.open = False
        cls.instead(cls.store, "unsettled", lambda: cls.open)

    @classmethod
    def commanded(cls, handler, method, path, query):
        """Beside what this answers for every class: whether the log of the records was emptied."""
        if path != "/v1/owner/unsettled":
            return super().commanded(handler, method, path, query)
        cls.open = query == "yes"
        return 200, {}

    def test_the_command_that_starts_a_program_names_an_environment_that_is_there(self):
        self.assertEqual(self.seen["alone"]["command"],
                         ["jobos server env run acme -- PROGRAM"])
        self.assertTrue(self.seen["alone"]["says"][0].startswith(
            "A program that is started with this line finds the variables of Default in its "
            "environment."))
        self.assertEqual(self.seen["others"]["command"],
                         ["jobos server env run acme --env dev -- PROGRAM"])
        self.assertTrue(self.seen["others"]["says"][0].startswith(
            "A program that is started with this line finds the variables of dev and those of "
            "Default in its environment."))

    def test_the_command_is_copied_and_selected_where_the_browser_refuses(self):
        self.assertEqual(self.seen["copied"], ["Copied", "The text is on the clipboard."])
        said, selected = self.seen["refused"]
        self.assertIn("did not let this page copy", said[0])
        self.assertEqual(selected, self.seen["alone"]["command"][0])
        self.assertEqual(self.seen["wrote"], [
            "jobos server env run acme -- PROGRAM",
            "jobos server env run acme --env dev -- PROGRAM"])

    def test_the_view_says_who_can_read_a_value(self):
        """Every reader that the help of the commands names is named here too."""
        said = " ".join(self.seen["alone"]["says"])
        for reader in ("every program that runs under your account",
                       "an agent that has a terminal or can read files",
                       "whoever holds the owner token of this server",
                       "an administrator of the computer",
                       "a recording of a screen on which a value was shown"):
            with self.subTest(reader=reader):
                self.assertIn(reader, " ".join(variables_cli.WHO.split()))
                self.assertIn(reader, said)
        for rule in ("JobOS gives the agent no tool that reads a value.",
                     "That is a rule of its tools and no wall."):
            self.assertIn(rule, " ".join(variables_cli.WHO.split()))
            self.assertIn(rule, said)

    def test_a_value_that_can_still_be_read_in_the_files_is_said_at_the_end_of_the_view(self):
        """In the sentence of `jobos server env list`, and for as long as that is so."""
        self.assertEqual(self.seen["settled"], [HINT])
        self.assertEqual(self.seen["unsettled"], [HINT, variables_cli.UNSETTLED])
        self.assertEqual((self.seen["last"], self.seen["again"]), ("status", [HINT]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Named(InVariables):
    """The word `environment` of the address."""

    HAS = SOME
    START = "job=acme&view=variables&environment=prod"
    BUDGET = 200_000

    STEPS = """
    seen.led = [place(), words()];
    byId("job").focus();
    await sleep(60000);
    seen.once = document.activeElement.id;
    await chosen("Timeline");
    seen.left = words();
    await chosen("Environment");
    seen.back = [place(), words()];
    byId("job").focus();
    await opened("job=acme&view=variables&environment=dev");
    seen.other = [place(), words()];
    byId("job").focus();
    await opened("job=acme&view=variables&environment=nowhere");
    seen.unknown = [document.activeElement.id, words()];
    await opened("job=acme&view=variables&environment=dev");
    await job("globex");
    seen.job = words();
    """

    @classmethod
    def records(cls):
        super().records()
        # An environment of the same name, so that the word would lead somewhere there too.
        cls.store.variables.set("globex", "dev", "DB_HOST", "command", 0, "made up", "")

    def test_an_address_leads_to_the_environment_that_it_names(self):
        """Each time that it is opened, and by the link of the row, which keeps the word. The words
        that another view wrote meanwhile stay beside it."""
        words, left = {"job": "acme", "view": "variables", "environment": "prod"}, self.seen["left"]
        self.assertEqual(self.seen["led"], ["prod, 1 variable", words])
        self.assertEqual(self.seen["once"], "job", "and not with the next list")
        self.assertEqual((left["view"], left["environment"]), ("timeline", "prod"))
        self.assertEqual(self.seen["back"], ["prod, 1 variable", {**left, "view": "variables"}])
        self.assertEqual(self.seen["other"], ["dev, 2 variables", {**words, "environment": "dev"}])

    def test_an_environment_that_is_not_there_is_passed_over_and_not_written(self):
        self.assertEqual(self.seen["unknown"], ["job", {"job": "acme", "view": "variables"}])

    def test_the_word_goes_with_the_job(self):
        self.assertEqual(self.seen["job"], {"job": "globex", "view": "variables"})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ByAnotherClock(InVariables):
    """The job gets another time zone while the view is shown."""

    HAS = SOME[:1]

    STEPS = """
    seen.before = [view().clock, view().cards[0].lines[0].day];
    await command({ zone: "UTC" });
    handed.variables().renew();
    await sleep(500);
    seen.after = [view().clock, view().cards[0].lines[0].day];
    seen.days = [writes(/*AT*/, ZONE).day, writes(/*AT*/, "UTC").day];
    """

    def test_the_days_are_written_anew_by_the_clock_that_the_job_has_now(self):
        job, own = self.seen["days"]
        self.assertNotEqual(job, own)
        self.assertEqual([self.seen["before"], self.seen["after"]], [
            [f"Times are acme's clock ({NOBODYS_ZONE}).", f"changed on {job}"],
            ["Times are acme's clock (UTC).", f"changed on {own}"]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyReads(InVariables):
    """The view on a page whose sign-in changes nothing."""

    HAS = SOME
    READ_ONLY = True

    STEPS = """
    seen.view = view();
    seen.controls = inner("button, input, textarea, select, a, label").length;
    seen.commands = inner("code").length;
    seen.held = VALUES.filter(anywhere);
    seen.sent = sent.slice();
    """

    def test_the_names_and_the_descriptions_are_text_and_there_is_no_control(self):
        view = self.seen["view"]
        self.assertEqual(view["says"], [HINT, ONLY_READS])
        self.assertEqual([(card["head"], card["lines"]) for card in view["cards"]], [
            (head, [{"name": name, "empty": "", "about": about, "day": ""}
                    for name, about in lines]) for head, lines in (
                ("Default, 2 variables", (("API_URL", "the address of the interface"),
                                          ("LOG_LEVEL", ""))),
                ("dev, 2 variables", (("DB_HOST", "where the records are"), ("DB_NAME", ""))),
                ("prod, 1 variable", (("DB_HOST", ""),)))])
        self.assertEqual((self.seen["controls"], self.seen["commands"], view["parts"]), (0, 0, []))
        self.assertEqual((self.seen["held"], self.seen["sent"]), ([], []))


SHOWS = ["Copy", "Show", "Change", "Remove"]
HIDES = ["Copy", "Hide", "Change", "Remove"]
"""The buttons of a line whose value is not shown, and of one whose value is."""

LINES = " a value of 'two' lines, \"quoted\"\n\tand the second one  \n"
"""A value with quotes, blanks at its ends and line breaks."""

SECRETS = (("default", "API_URL", "http:8080/made-up", ""),
           ("dev", "DB_HOST", "a made-up host", ""),
           ("dev", "TLS_KEY", LINES, "a key"),
           ("dev", "UNUSED", "", ""))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Shown(InVariables):
    """A value that a person asks to see."""

    HAS = SECRETS
    BUDGET = 900_000

    STEPS = """
    const key = item("dev", "TLS_KEY");
    const host = item("dev", "DB_HOST");
    /* How often a value was asked for, and with which bodies since the last look. */
    function values() {
      return [asked.filter(function (one) { return one[0] === "value"; }).length, sent.splice(0)];
    }
    seen.before = [under(key), under(host), values()];
    await press(key, "Show");
    seen.shown = [under(key), under(host), values()];
    seen.looks = getComputedStyle(key.querySelector("pre")).whiteSpace;
    await press(host, "Show");
    await press(item("dev", "UNUSED"), "Show");
    seen.others = [under(host), under(item("dev", "UNUSED")), under(key).buttons, values()];
    await press(key, "Hide");
    seen.hidden = [under(key), anywhere("the second one"), values()];

    /* The list comes again: first as it was, and then with another revision of one that is open. */
    await press(key, "Show");
    const block = key.querySelector(".value");
    await sleep(60000);
    seen.stays = [key.querySelector(".value") === block, under(host).value];
    await elsewhere("dev", "TLS_KEY", { description: "of the page" });
    await sleep(60000);
    seen.closes = [under(key), under(host).value, anywhere("the second one")];

    /* The answer has a revision that the list has not said yet. */
    await elsewhere("dev", "TLS_KEY", { value: "a newer one" });
    await press(key, "Show");
    await sleep(60000);
    seen.newer = under(key).value;

    /* Hide is pressed before the value has come, and then Show once more. */
    await press(key, "Hide");
    let comes = null;
    late = { value: new Promise(function (go) { comes = go; }) };
    await press(key, "Show");
    late = {};
    await press(key, "Show");
    seen.twice = [under(key).value];
    await press(key, "Hide");
    comes();
    await sleep(300);
    seen.twice.push(under(key).value, under(key).buttons);
    """

    def test_no_value_is_asked_for_before_a_press(self):
        """And with a press that of the one variable whose button it is."""
        (_, _, before), (_, _, shown) = self.seen["before"], self.seen["shown"]
        self.assertEqual((before, shown), ([0, []], [1, [
            {"environment": "dev", "name": "TLS_KEY"}]]))
        self.assertEqual(self.seen["hidden"][2], [3, []], "to hide one asks for nothing")

    def test_show_opens_the_value_under_its_line_with_its_line_breaks_and_becomes_hide(self):
        before, other, _ = self.seen["before"]
        self.assertEqual(before, {"buttons": SHOWS, "value": None, "says": [], "trouble": []})
        shown, still, _ = self.seen["shown"]
        self.assertEqual(shown, {"buttons": HIDES, "value": LINES,
                                 "says": [RECORDED, BY_ACCIDENT], "trouble": []})
        self.assertEqual((still, self.seen["looks"]), (other, "pre-wrap"))
        host, unused, buttons, _ = self.seen["others"]
        self.assertEqual((host["value"], unused["value"], buttons),
                         ("a made-up host", "", HIDES), "each by itself")

    def test_hide_takes_the_value_out_of_the_page(self):
        hidden, there, _ = self.seen["hidden"]
        self.assertEqual((hidden, there), (self.seen["before"][0], False))

    def test_a_value_that_is_open_closes_when_the_list_says_another_revision_of_it(self):
        """The others stay open, and so does one that is newer than the list was."""
        self.assertEqual(self.seen["stays"], [True, "a made-up host"])
        closed, host, there = self.seen["closes"]
        self.assertEqual((closed["value"], closed["buttons"], host, there),
                         (None, SHOWS, "a made-up host", False))
        self.assertEqual(self.seen["newer"], "a newer one")

    def test_an_answer_that_a_later_press_has_overtaken_opens_nothing(self):
        self.assertEqual(self.seen["twice"], ["a newer one", None, SHOWS])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PressedTwice(InVariables):
    """The second half of a double click, and Enter that is held down. The one can fall on another
    button than the first half, because what was pressed opens or closes something."""

    HAS = SECRETS

    STEPS = """
    const host = item("dev", "DB_HOST");
    function twice(first, second) {
      first.click();
      second.click();
      return sleep(300);
    }
    await twice(button(host, "Show"), button(host, "Show"));
    seen.shown = under(host).buttons;
    await sleep(200);
    await twice(button(host, "Hide"), button(item("dev", "TLS_KEY"), "Show"));
    seen.hidden = [under(host).buttons, VALUES.filter(anywhere)];
    await sleep(190);
    button(host, "Show").click();
    await sleep(300);
    seen.within = under(host).buttons;
    await press(host, "Show");
    seen.after = under(host).buttons;

    function held(key, repeat) {
      const event = new KeyboardEvent("keydown",
        { key: key, repeat: repeat, bubbles: true, cancelable: true });
      return !button(host, "Hide").dispatchEvent(event);
    }
    seen.held = [held("Enter", false), held("Enter", true), held("Tab", true)];
    """

    def test_the_second_half_of_a_double_click_does_nothing_on_whichever_button_it_falls(self):
        """So a value that is shown stays shown, and no other one is shown by accident."""
        self.assertEqual(self.seen["shown"], HIDES)
        self.assertEqual(self.seen["hidden"], [SHOWS, []])
        self.assertEqual(self.seen["within"], SHOWS, "until half a second is over")
        self.assertEqual(self.seen["after"], HIDES)

    def test_enter_that_is_held_down_is_one_press(self):
        """The browser clicks at each repetition that nobody prevents. Every other key stays."""
        self.assertEqual(self.seen["held"], [False, True, False])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Copied(InVariables):
    """A value that a person copies. All that comes into the page meanwhile is looked at, in an
    element, in an attribute and in what is selected."""

    HAS = SECRETS

    STEPS = """
    const came = [];
    function keeps(text) {
      came.push(text || "");
    }
    /* It is told a moment later, when what came can have gone again, so it is given the old values
       and what was removed as well. */
    new MutationObserver(function (records) {
      records.forEach(function (record) {
        keeps(record.target.textContent);
        keeps(record.oldValue);
        keeps(record.attributeName && record.target.getAttribute(record.attributeName));
        [record.addedNodes, record.removedNodes].forEach(function (nodes) {
          nodes.forEach(function (node) { keeps(node.textContent); });
        });
      });
    }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true,
                           attributeOldValue: true, characterDataOldValue: true });
    document.addEventListener("selectionchange", function () {
      keeps(String(window.getSelection()));
    });
    const key = item("dev", "TLS_KEY");
    const host = item("dev", "DB_HOST");
    const copying = button(key, "Copy");
    await press(key, "Copy");
    seen.copied = [copying.textContent, byId("copied").textContent, under(key), sent.splice(0)];
    await sleep(2000);
    seen.later = [copying.textContent, byId("copied").textContent];
    refuses = true;
    await press(key, "Copy");
    seen.refused = [copying.textContent, under(key), String(window.getSelection())];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
    await press(host, "Copy");
    seen.none = under(host).trouble;
    seen.wrote = wrote.slice();
    seen.came = [came.length > 5, came.filter(function (text) {
      return VALUES.some(function (value) { return text.indexOf(value.trim()) >= 0; });
    }), VALUES.filter(anywhere)];
    """

    def test_copy_writes_the_value_to_the_clipboard_and_says_so_for_a_moment(self):
        says, aloud, line, sent = self.seen["copied"]
        self.assertEqual((says, aloud), ("Copied", "The value is on the clipboard."))
        self.assertEqual((line["value"], line["trouble"]), (None, []))
        self.assertEqual(sent, [{"environment": "dev", "name": "TLS_KEY"}])
        self.assertEqual(self.seen["later"], ["Copy", ""])
        self.assertEqual(self.seen["wrote"], [LINES], "byte for byte, and once")

    def test_copy_never_puts_the_value_into_the_page_also_when_it_is_refused(self):
        looked, came, there = self.seen["came"]
        self.assertTrue(looked, "what came into the page was seen")
        self.assertEqual((came, there), ([], []))

    def test_where_the_browser_refuses_the_line_says_how_to_copy_it_by_hand(self):
        """Also where it gives the page no clipboard. Nothing is selected."""
        says, line, selected = self.seen["refused"]
        self.assertEqual((says, line["trouble"], line["value"], selected),
                         ("Copy", [NOT_COPIED], None, ""))
        self.assertEqual(self.seen["none"], [NOT_COPIED])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Forgotten(InVariables):
    """What stays of a value when the view, the job or the sign-in ends: nothing."""

    HAS = SECRETS
    BUDGET = 400_000

    STEPS = """
    function there() {
      return ["a made-up host", "a drafted value", "A_DRAFT"].filter(anywhere);
    }
    /* The variables of the job are shown, with the value of one of them and with one that is
       typed. */
    async function open() {
      await opened("job=acme&view=variables");
      await reached();
      await press(item("dev", "DB_HOST"), "Show");
      type(part("Add a variable"), "Value", "a drafted value\\nof two lines");
      type(part("Add a variable"), "Name", "A_DRAFT");
      return there();
    }
    seen.view = [await open()];
    await chosen("Timeline");
    seen.view.push(there());
    await chosen("Environment");
    seen.view.push(there(), under(item("dev", "DB_HOST")).buttons);
    seen.job = [await open()];
    await job("globex");
    seen.job.push(there());
    await job("acme");
    seen.job.push(there());

    /* The answers come after the view was left, and once more after it was shown again. */
    seen.late = [];
    for (const back of [false, true]) {
      let comes = null;
      late = { value: new Promise(function (go) { comes = go; }) };
      await press(item("dev", "DB_HOST"), "Show");
      await press(item("dev", "TLS_KEY"), "Copy");
      await chosen("Timeline");
      if (back) {
        await chosen("Environment");
      }
      comes();
      await sleep(500);
      seen.late.push(VALUES.filter(anywhere), wrote.slice());
      late = {};
      await opened("job=acme&view=variables");
    }

    /* The view is there, and what was asked for is not wanted any more. */
    let comes = null;
    late = { value: new Promise(function (go) { comes = go; }) };
    await press(item("dev", "TLS_KEY"), "Copy");
    late = {};
    await press(item("dev", "DB_HOST"), "Copy");
    comes();
    await sleep(300);
    seen.last = [wrote.splice(0), inner(".variable").map(function (one) {
      return button(one, "Copied") !== undefined;
    })];

    seen.out = [await open()];
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    await press(item("dev", "TLS_KEY"), "Show");
    seen.out.push(there(), byId("said").textContent, byId("view-variables").childNodes.length);
    """
    OPEN = ["a made-up host", "a drafted value", "A_DRAFT"]

    def test_a_value_is_gone_from_the_page_with_the_view_the_job_and_the_sign_in(self):
        """One that was shown, and one that was typed and not added."""
        self.assertEqual(self.seen["view"], [self.OPEN, [], [], SHOWS])
        self.assertEqual(self.seen["job"], [self.OPEN, [], []])
        self.assertEqual(self.seen["out"], [self.OPEN, [], SIGNED_OUT, 0])

    def test_a_value_that_comes_after_the_view_was_left_is_nowhere_on_the_page(self):
        """Nor on the clipboard, and not in a view that was shown anew by then either."""
        self.assertEqual(self.seen["late"], [[], [], [], []])

    def test_of_two_values_that_are_copied_the_later_press_counts(self):
        """Whichever is answered first. The button of the other does not say that it copied."""
        self.assertEqual(self.seen["last"], [["a made-up host"], [False, True, False, False]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NotGiven(InVariables):
    """A value that the server does not give: no answer comes, or the variable is gone."""

    HAS = SECRETS
    BUDGET = 400_000

    STEPS = """
    const works = window.fetch;
    const host = item("dev", "DB_HOST");
    window.fetch = async function (address, more) {
      if (String(address).endsWith("/value")) {
        throw new TypeError("no answer");
      }
      return works(address, more);
    };
    for (const name of ["Show", "Copy"]) {
      await press(host, name);
      seen[name] = under(host);
    }
    window.fetch = works;
    await press(host, "Show");
    seen.after = under(host);

    function gone() {
      return sees(byId("view-variables"), ":scope > .trouble");
    }
    /* A line on which a press finds that its variable is gone. */
    await elsewhere("dev", "TLS_KEY");
    button(item("dev", "TLS_KEY"), "Copy").focus();
    await press(item("dev", "TLS_KEY"), "Copy");
    seen.pressed = [gone(), item("dev", "TLS_KEY") === undefined, wrote.slice()];
    seen.places = [place()];
    await press(item("dev", "UNUSED"), "Copy");
    seen.next = gone();

    /* One with an open value, which the list no longer has, and those with nothing open. */
    await elsewhere("dev", "DB_HOST");
    byId("job").focus();
    await sleep(60000);
    seen.open = [gone(), anywhere("a made-up host"), view().cards.map(function (card) {
      return card.head;
    })];
    seen.places.push(place());
    await press(item("Default", "API_URL"), "Copy");
    await beside("", { environment: "dev", name: "DB_HOST", revision: 0, value: "x" });
    await sleep(60000);
    for (const name of ["UNUSED", "DB_HOST"]) {
      button(item("dev", name), "Show").focus();
      await elsewhere("dev", name);
      await sleep(60000);
      seen.places.push(place());
    }
    button(item("Default", "API_URL"), "Show").focus();
    await elsewhere("default", "API_URL");
    await sleep(60000);
    seen.places.push(place());
    seen.silent = [gone(), view().cards.length];

    /* The environment went with its last variable, and a press on another line finds that. */
    await beside("", { environment: "dev", name: "DB_HOST", revision: 0, value: "x" });
    await sleep(60000);
    await elsewhere("dev", "DB_HOST");
    await press(item("dev", "DB_HOST"), "Show");
    seen.last = [gone(), view().cards.length];
    """

    def test_where_no_answer_comes_the_line_says_so_until_the_next_press(self):
        for name in ("Show", "Copy"):
            with self.subTest(button=name):
                self.assertEqual(self.seen[name], {"buttons": SHOWS, "value": None, "says": [],
                                                   "trouble": [UNREACHABLE]})
        self.assertEqual((self.seen["after"]["value"], self.seen["after"]["trouble"]),
                         ("a made-up host", []))

    def test_the_view_says_that_a_variable_is_gone_on_which_something_was_pressed(self):
        """The line is not there any more to say it. The sentence goes with the next press."""
        self.assertEqual(self.seen["pressed"], [[REMOVED.format("TLS_KEY in dev")], True, []])
        self.assertEqual(self.seen["next"], [])
        self.assertEqual(self.seen["last"], [[REMOVED.format("DB_HOST in dev")], 1])

    def test_the_view_says_that_a_variable_is_gone_whose_value_was_open(self):
        """And nothing of one on which nothing was pressed."""
        self.assertEqual(self.seen["open"], [[REMOVED.format("DB_HOST in dev")], False, [
            "Default, 1 variable", "dev, 1 variable"]])
        self.assertEqual(self.seen["silent"], [[], 1])

    def test_the_keyboards_place_goes_from_a_line_that_goes_to_the_nearest_one(self):
        """To the next line, to the one before where there is none, to the heading of the page where
        the card has gone with its last line, and to that of the card where it stays. A place that
        is elsewhere is left alone."""
        self.assertEqual(self.seen["places"], ["UNUSED", "job", "DB_HOST", "title", "Default"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Fields(InVariables):
    """The fields in which a new variable is written, before one is sent."""

    HAS = SOME
    BUDGET = 400_000

    STEPS = """
    const adding = part("Add a variable");
    function entries() {
      return Array.from(fieldOf(adding, "Environment").options).map(function (one) {
        return one.textContent;
      });
    }
    seen.begins = form(adding);
    seen.entries = entries();
    seen.kinds = Array.from(adding.querySelectorAll("input, select, textarea")).filter(visible).map(
      function (one) { return [one.type, one.autocomplete, described(one)]; });
    seen.spelled = fieldOf(adding, "Name").spellcheck;
    seen.looks = Array.from(adding.querySelectorAll("button")).map(function (one) {
      return [one.textContent, one.className];
    });
    seen.alike = Array.from(adding.querySelectorAll("input, select, textarea")).filter(visible).map(
      function (one) {
        const style = getComputedStyle(one);
        return [style.width, style.height, style.display, style.borderTopColor,
                style.borderTopLeftRadius, style.backgroundColor, style.marginTop].join();
      });
    const blocks = Array.from(adding.querySelectorAll(".field")).filter(visible).map(
      function (one) { return one.getBoundingClientRect(); });
    seen.apart = blocks.slice(1).map(function (one, before) {
      return Math.round(one.top - blocks[before].bottom);
    });
    type(adding, "Environment", "");
    seen.another = form(adding);
    type(adding, "Environment", "prod");
    seen.back = form(adding);

    /* The field for a value, empty, with several lines and with one. */
    const field = fieldOf(adding, "Value");
    function looks() {
      return [getComputedStyle(field).webkitTextSecurity, field.rows];
    }
    seen.hides = [looks()];
    type(adding, "Value", "made up\\nof two lines");
    seen.hides.push(looks());
    type(adding, "Value", "made up");
    seen.hides.push(looks());
    seen.corrects = ["autocapitalize", "autocorrect", "spellcheck"].map(function (one) {
      return field.getAttribute(one);
    });
    type(adding, "Value", "");
    type(adding, "Name", "TLS_KEY");
    type(adding, "Environment", "");
    type(adding, "Name of the new environment", "stage");

    /* The list comes again while something is typed. The environment that is chosen goes, and
       another one comes. */
    type(adding, "Environment", "prod");
    await elsewhere("prod", "DB_HOST");
    await beside("", { environment: "test", name: "DB_HOST", revision: 0, value: "x" });
    const option = fieldOf(adding, "Environment").options[1];
    await sleep(60000);
    seen.gone = [entries(), fieldOf(adding, "Environment").value];
    type(adding, "Environment", "dev");
    await sleep(60000);
    seen.left = [entries(), fieldOf(adding, "Environment").value];
    const same = fieldOf(adding, "Environment").options[1];
    type(adding, "Environment", "");
    await sleep(60000);
    seen.kept = [form(adding).fields, same === fieldOf(adding, "Environment").options[1]];
    """

    def test_the_part_has_the_four_fields_and_one_dark_button(self):
        self.assertEqual(self.seen["begins"], {
            "fields": {"Environment": "default", "Name": "", "Value": "", "Description": ""},
            "buttons": ["Add"], "trouble": []})
        self.assertEqual(self.seen["entries"], ["Default", "dev", "prod", "New environment…"])
        self.assertEqual(self.seen["looks"], [["Add", "button"]])

    def test_the_field_for_a_value_is_none_for_a_password_and_no_field_is_completed(self):
        """A browser offers to keep what is typed into a field for a password, and can type it into
        the next one by itself. A text field that the style hides is such a one to Safari. One of
        several lines is not."""
        self.assertEqual(self.seen["kinds"], [
            ["select-one", "off", []], ["text", "off", []],
            ["textarea", "off", [EXACTLY, ANY_LINES]], ["text", "off", []]])
        self.assertIs(self.seen["spelled"], False, "a name is no word of a language")

    def test_the_field_for_a_value_hides_every_line_and_is_one_row_high_for_one(self):
        self.assertEqual(self.seen["hides"], [["disc", 1], ["disc", 6], ["disc", 1]])

    def test_no_browser_corrects_what_is_typed_there(self):
        self.assertEqual(self.seen["corrects"], ["off", "off", "false"])

    def test_the_fields_look_the_same_and_are_equally_far_apart(self):
        self.assertEqual(len(self.seen["alike"]), 4)
        self.assertEqual(len(set(self.seen["alike"])), 1, self.seen["alike"])
        self.assertEqual(self.seen["apart"], [20, 20, 20])

    def test_a_new_environment_has_a_field_for_its_name(self):
        self.assertEqual(self.seen["another"]["fields"], {
            "Environment": "", "Name of the new environment": "", "Name": "", "Value": "",
            "Description": ""})
        self.assertEqual(self.seen["back"]["fields"], {
            "Environment": "prod", "Name": "", "Value": "", "Description": ""})

    def test_the_environment_that_is_chosen_stays_so_when_the_list_comes_again(self):
        """Also where it has gone with its last variable: what is added makes it anew. With another
        one in its place a value would come to where nobody meant it to be."""
        self.assertEqual(self.seen["gone"], [
            ["Default", "dev", "test", "prod", "New environment…"], "prod"])
        self.assertEqual(self.seen["left"], [
            ["Default", "dev", "test", "New environment…"], "dev"])
        self.assertEqual(self.seen["kept"], [
            {"Environment": "", "Name of the new environment": "stage", "Name": "TLS_KEY",
             "Value": "", "Description": ""}, True], "and a list that is the same is left alone")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class QuickBlanks(InVariables):
    """macOS makes a period and a blank of two blanks that are typed quickly. The steps type with
    the events that Chrome 159 and Firefox 162 gave there: the browser selects the range that is to
    be replaced, which can be that of an earlier pair, and announces both characters at once."""

    HAS = SOME

    STEPS = """
    const field = fieldOf(part("Add a variable"), "Value");
    let heard = 0;
    field.parentNode.addEventListener("input", function () { heard += 1; });
    /* A key, or several that come as one: their text, and the range that it takes the place of. */
    function key(text, from, to) {
      field.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true }));
      if (to) {
        field.setSelectionRange(from, to);
      }
      if (field.dispatchEvent(new InputEvent("beforeinput", {
        inputType: "insertText", data: text, bubbles: true, cancelable: true }))) {
        document.execCommand("insertText", false, text);
      }
    }
    function keys(...typed) {
      field.value = "";
      field.focus();
      heard = 0;
      typed.forEach(function (one) { key(...one); });
      return [field.value, field.selectionStart, field.selectionEnd, heard];
    }
    seen.two = keys(["a"], [" "], [". ", 1, 2], ["b"]);
    seen.three = keys(["a"], [" "], [". ", 1, 2], [". ", 1, 2], ["b"]);
    seen.four = keys(["a"], [" "], [". ", 1, 2], [" "], [" "], ["b"]);
    seen.pairs = keys(["a"], [" "], [". ", 1, 2], ["b"], [" "], [". ", 1, 2], ["c"]);

    keys(["a"], [" "], ["b"]);
    field.setSelectionRange(2, 2);
    key(". ", 1, 2);
    seen.moved = [field.value, field.selectionStart];

    seen.meant = keys(["a"], [". "], ["b"]);
    seen.single = keys(["a"], [" "], ["."], [" "], ["b"]);
    keys(["a"], [" "]);
    const paste = new InputEvent("beforeinput", { inputType: "insertFromPaste", data: ". ",
      bubbles: true, cancelable: true });
    field.dispatchEvent(paste);
    seen.pasted = [paste.defaultPrevented, field.value];
    """

    def test_two_blanks_and_more_stay_what_was_typed(self):
        """In a field that hides them nobody would see that the value is another one. The form hears
        of each as it hears of a key."""
        self.assertEqual(self.seen["two"], ["a  b", 4, 4, 4])
        self.assertEqual(self.seen["three"], ["a   b", 5, 5, 5])
        self.assertEqual(self.seen["four"], ["a    b", 6, 6, 6])
        self.assertEqual(self.seen["pairs"], ["a  b  c", 7, 7, 7])

    def test_the_blank_goes_to_where_the_caret_was_at_the_key(self):
        self.assertEqual(self.seen["moved"], ["a  b", 3])

    def test_a_period_and_a_blank_that_were_meant_are_left_alone(self):
        self.assertEqual(self.seen["meant"], ["a. b", 4, 4, 3], "as one that is dictated")
        self.assertEqual(self.seen["single"], ["a . b", 5, 5, 5])
        self.assertEqual(self.seen["pasted"], [False, "a "])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WithoutTheStyle(InVariables):
    """A browser that cannot hide what stands in a field of several lines. Its field for a value is
    one for a password, and at a press one of several lines comes in its place, which shows them."""

    HAS = SOME
    BUDGET = 400_000
    HIDES = False

    STEPS = """
    const adding = part("Add a variable");
    let field = fieldOf(adding, "Value");
    function instead() {
      return adding.querySelector(".warning code").textContent;
    }
    seen.begins = { kind: field.type, described: described(field), complete: field.autocomplete,
                    buttons: Array.from(adding.querySelectorAll("button")).map(function (one) {
                      return [one.textContent, one.className]; }) };
    seen.alike = Array.from(adding.querySelectorAll("input, select")).filter(visible).map(
      function (one) {
        const style = getComputedStyle(one);
        return [style.width, style.height, style.display, style.borderTopColor,
                style.borderTopLeftRadius, style.backgroundColor, style.marginTop].join();
      });

    /* What stands at the field of several lines before a key is pressed. */
    type(adding, "Environment", "prod");
    type(adding, "Value", "typed while it was hidden");
    await press(adding, "Several lines");
    field = fieldOf(adding, "Value");
    const warning = adding.querySelector(".warning");
    seen.several = {
      kind: field.type, holds: field.value, place: document.activeElement === field,
      above: warning.getBoundingClientRect().bottom <= field.getBoundingClientRect().top,
      seen: visible(warning), described: described(field), spelled: field.spellcheck,
      complete: field.autocomplete, rows: field.rows, buttons: form(adding).buttons
    };
    seen.moved = [anywhere("typed while it was hidden")];
    seen.commands = [instead()];
    type(adding, "Name", "TLS_KEY");
    seen.commands.push(instead());
    type(adding, "Environment", "default");
    seen.commands.push(instead());
    type(adding, "Environment", "");
    seen.commands.push(instead());
    type(adding, "Name of the new environment", "stage");
    seen.commands.push(instead());
    type(adding, "Value", "seen while\\nit was typed");
    seen.moved.push(anywhere("seen while"));
    await press(adding, "One line");
    field = fieldOf(adding, "Value");
    seen.one = [field.type, field.value, document.activeElement === field,
      adding.querySelector(".warning") === null, form(adding).buttons];
    seen.moved.push(anywhere("seen while"));
    seen.sent = sent.slice();

    await press(adding, "Several lines");
    type(adding, "Value", /*LINES*/ + "\\n");
    await press(adding, "Add");
    seen.added = [sent.splice(0)[0].value, fieldOf(adding, "Value").type, anywhere(/*LINES*/)];

    const host = item("dev", "DB_HOST");
    await press(host, "Change");
    seen.change = [fieldOf(host, "Value").type, described(fieldOf(host, "Value")),
                   sees(host, ".change button")];
    type(host, "Value", "one");
    await press(host, "Save");
    seen.asks = question(host) !== null;
    await press(host, "Several lines");
    seen.gone = [question(host), form(host).fields.Value,
                 host.querySelector(".warning code").textContent];
    """

    @classmethod
    def given(cls):
        return {**super().given(), "LINES": LINES}

    def test_the_field_is_one_for_a_password_and_leads_to_the_other_one(self):
        begins = self.seen["begins"]
        self.assertEqual((begins["kind"], begins["complete"], begins["described"]),
                         ("password", "off", [EXACTLY, ONE_LINE]))
        self.assertEqual(begins["buttons"], [["Several lines", "quiet"], ["Add", "button"]])
        self.assertEqual((len(self.seen["alike"]), len(set(self.seen["alike"]))), (4, 1))

    def test_the_warning_stands_above_the_field_of_several_lines_before_a_key_is_pressed(self):
        command = "jobos server env set acme NAME --env prod --file FILE"
        self.assertEqual(self.seen["several"], {
            "kind": "textarea", "holds": "", "place": True, "above": True, "seen": True,
            "described": [SEEN + command, EXACTLY, WITHOUT], "spelled": False, "complete": "off",
            "rows": 6, "buttons": ["One line", "Add"]})

    def test_the_command_that_shows_nothing_is_for_what_the_other_fields_say(self):
        """A word in capitals stands where nothing is typed yet. Default needs no option."""
        self.assertEqual(self.seen["commands"], [
            f"jobos server env set acme {rest} --file FILE" for rest in (
                "NAME --env prod", "TLS_KEY --env prod", "TLS_KEY", "TLS_KEY --env ENVIRONMENT",
                "TLS_KEY --env stage")])

    def test_what_was_typed_in_one_field_does_not_go_into_the_other(self):
        """What the one hid the other would show, and the way back would take line breaks out."""
        self.assertEqual(self.seen["moved"], [False, True, False])
        self.assertEqual(self.seen["one"], ["password", "", True, True, ["Several lines", "Add"]])
        self.assertEqual(self.seen["sent"], [], "nothing of it was sent")

    def test_the_field_that_shows_what_is_typed_closes_when_the_value_is_sent(self):
        self.assertEqual(self.seen["added"], [LINES, "password", False])

    def test_a_change_has_the_same_two_fields(self):
        """The question that was asked about what stood in the one goes with it."""
        self.assertEqual(self.seen["change"], [
            "password", [STAYS, EXACTLY, ONE_LINE],
            ["Several lines", "Make it empty", "Save", "Cancel"]])
        self.assertIs(self.seen["asks"], True)
        self.assertEqual(self.seen["gone"], [
            None, "", "jobos server env set acme DB_HOST --env dev --file FILE"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Added(InVariables):
    """Variables that a person adds: one with a value of one line, one with several, and the first
    one of an environment that is new with it."""

    HAS = SOME
    BUDGET = 400_000
    ONE = " 'one' line, \"quoted\" \t "

    STEPS = """
    const adding = part("Add a variable");
    const adds = button(adding, "Add");
    /* The button says for a moment that it has added one, and can be pressed all the same. */
    async function add() {
      await sleep(500);
      adds.click();
      await sleep(300);
    }
    seen.narrowed = [view().says];

    /* The question of the minute gets no answer meanwhile, so what stands in the list is what the
       answer to the change said. */
    type(adding, "Environment", "dev");
    type(adding, "Name", "DB_PORT");
    type(adding, "Value", /*ONE*/);
    type(adding, "Description", "a port");
    late = { tasks: new Promise(function () { }) };
    asked.length = 0;
    await add();
    seen.one = { sent: sent.splice(0), says: [adds.textContent, byId("copied").textContent],
                 line: lineOf(item("dev", "DB_PORT")), head: view().cards[1].head,
                 form: form(adding).fields, asked: asked.map(function (one) { return one[0]; }),
                 there: [/*ONE*/, /*LINES*/].filter(anywhere) };
    late = {};
    seen.narrowed.push(view().says);
    await sleep(2000);
    seen.rests = [adds.textContent, byId("copied").textContent];

    /* With one more line break, because the one at the end of what is typed is not kept. */
    type(adding, "Name", "OTHER_KEY");
    type(adding, "Value", /*LINES*/ + "\\n");
    await add();
    seen.several = { sent: sent.splice(0), form: form(adding), rows: fieldOf(adding, "Value").rows,
                     there: [/*ONE*/, /*LINES*/].filter(anywhere) };

    type(adding, "Environment", "");
    type(adding, "Name of the new environment", "stage");
    type(adding, "Name", "DB_HOST");
    asked.length = 0;
    await add();
    seen.another = { sent: sent.splice(0), form: form(adding).fields,
                     asked: asked.map(function (one) { return one[0]; }),
                     cards: view().cards.map(function (one) { return one.head; }),
                     line: lineOf(item("stage", "DB_HOST")).empty };
    type(adding, "Environment", "");
    seen.emptied = form(adding).fields;
    seen.narrowed.push(view().says);
    seen.role = byId("view-variables").querySelector(":scope > [role=status]").textContent;

    seen.values = [];
    for (const name of ["DB_PORT", "OTHER_KEY"]) {
      seen.values.push((await beside("value", { environment: "dev", name: name })).value);
    }

    /* An older question for the list is answered after the change was. */
    let comes = null;
    late = { variables: new Promise(function (go) { comes = go; }) };
    await sleep(60000);
    late = { tasks: new Promise(function () { }) };
    type(adding, "Environment", "stage");
    type(adding, "Name", "LAST");
    await add();
    comes();
    await sleep(300);
    seen.overtaken = view().cards.slice(-1)[0].head;
    """

    @classmethod
    def given(cls):
        return {**super().given(), "ONE": cls.ONE, "LINES": LINES}

    @classmethod
    def records(cls):
        super().records()
        # The directory was opened up before the second of the changes.
        told = iter((False, True))
        cls.instead(cls.store.variables, "narrowed", lambda: next(told, False))

    def body(self, name, value, description="", environment="dev"):
        return {"environment": environment, "name": name, "value": value,
                "description": description, "revision": 0}

    def test_a_variable_is_added_and_stands_in_the_list_with_the_answer(self):
        one = self.seen["one"]
        self.assertEqual(one["sent"], [self.body("DB_PORT", self.ONE, "a port")])
        self.assertEqual((one["line"]["about"], one["line"]["empty"], one["head"]),
                         ("a port", "", "dev, 3 variables"))
        self.assertEqual(one["says"], ["Added", "The variable is added."])
        self.assertEqual(self.seen["rests"], ["Add", ""])

    def test_a_value_with_quotes_blanks_at_its_ends_and_several_lines_arrives_byte_for_byte(self):
        self.assertEqual(self.seen["values"], [self.ONE, LINES])
        self.assertEqual(self.seen["several"]["sent"], [self.body("OTHER_KEY", LINES)])

    def test_the_fields_are_empty_afterward_and_the_environment_stays(self):
        """And the one for a value is one row high again."""
        kept = {"Environment": "dev", "Name": "", "Value": "", "Description": ""}
        self.assertEqual((self.seen["one"]["form"], self.seen["one"]["there"]), (kept, []))
        several = self.seen["several"]
        self.assertEqual((several["form"], several["rows"], several["there"]), (
            {"fields": kept, "buttons": ["Added"], "trouble": []}, 1, []))

    def test_an_environment_is_made_with_its_first_variable_and_is_the_chosen_one_then(self):
        another = self.seen["another"]
        self.assertEqual(another["sent"], [self.body("DB_HOST", "", environment="stage")])
        self.assertEqual(another["cards"], ["Default, 2 variables", "dev, 4 variables",
                                            "prod, 1 variable", "stage, 1 variable"])
        self.assertEqual(another["line"], "empty", "a value may be empty")
        self.assertEqual(another["form"], {"Environment": "stage", "Name": "", "Value": "",
                                           "Description": ""})
        self.assertEqual(self.seen["emptied"]["Name of the new environment"], "")

    def test_the_list_is_asked_for_after_each_change(self):
        """Because the answer to a change does not say whether a value that went can still be
        read."""
        self.assertEqual(self.seen["another"]["asked"], ["variables", "tasks", "clients",
                                                         "variables"])

    def test_an_older_answer_does_not_bring_the_list_of_before_back(self):
        self.assertEqual(self.seen["overtaken"], "stage, 2 variables")

    def test_the_view_says_that_the_records_were_open_to_other_accounts(self):
        """In the words of the command. The server says it once, so it stays there."""
        self.assertEqual(self.seen["narrowed"], [[HINT], [HINT], [HINT, variables_cli.NARROWED]])
        self.assertEqual(self.seen["role"], variables_cli.NARROWED)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LineBreakAtTheEnd(InVariables):
    """A value is kept without the line break at its end, as `jobos server env set --file` keeps
    that of a file. Enter after a password is no part of it, and neither is what an editor puts
    behind the last line of a key. In a field that hides the value nobody would see it."""

    HAS = SOME
    BUDGET = 400_000
    KEPT = (("made up\n", "made up"), ("made up\n\n", "made up\n"), ("made up", "made up"),
            ("one\ntwo\n", "one\ntwo"), ("one\n\ntwo\n", "one\n\ntwo"), ("\nmade up", "\nmade up"),
            (" made up \n", " made up "), ("\n", ""))

    STEPS = """
    const adding = part("Add a variable");
    const adds = button(adding, "Add");
    let count = 0;
    /* Add a variable whose value `puts` brings into the field, and give what stood there, what was
       sent and what the server has. */
    async function added(puts) {
      const field = fieldOf(adding, "Value");
      count += 1;
      type(adding, "Environment", "dev");
      type(adding, "Name", "N" + count);
      field.focus();
      puts(field);
      const stood = field.value;
      await press(adding, adds);
      const asks = { environment: "dev", name: "N" + count };
      return [stood, sent.splice(0)[0].value, (await beside("value", asks)).value];
    }
    seen.kept = [];
    for (const text of /*TYPED*/) {
      seen.kept.push(await added(function () { type(adding, "Value", text); }));
    }

    /* What a browser makes of Enter, of a paste, and of each kind of line break. */
    function inserts(command, text) {
      document.execCommand(command, false, text);
    }
    seen.browser = [];
    for (const puts of [
      function () { inserts("insertText", "made up"); inserts("insertLineBreak"); },
      function () { inserts("insertText", "made up\\r\\n"); },
      function (field) { field.value = "made up\\r\\n"; },
      function (field) { field.value = "made up\\r"; }
    ]) {
      seen.browser.push(await added(puts));
    }

    /* A change, and a line break alone in it. */
    const host = item("dev", "DB_HOST");
    const changes = button(host, "Change");
    async function now() {
      return (await beside("value", { environment: "dev", name: "DB_HOST" })).value;
    }
    await press(host, changes);
    type(host, "Value", "a newer host\\n");
    await press(host, "Save");
    await answer(host, "Replace");
    seen.changed = [sent.splice(0)[0].value, await now()];
    await press(host, changes);
    type(host, "Value", "\\n");
    await press(host, "Save");
    seen.alone = [question(host), "value" in sent.splice(0)[0], await now()];
    await press(host, "Show");
    seen.shown = under(host).value;
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TYPED": [typed for typed, _ in cls.KEPT]}

    def test_a_value_is_kept_without_the_line_break_at_its_end_and_with_every_other(self):
        self.assertEqual(self.seen["kept"], [[typed, kept, kept] for typed, kept in self.KEPT])

    def test_each_kind_of_line_break_is_the_same_sign_when_the_page_gets_it(self):
        """Enter, a paste from a file of Windows, and what a script may put there."""
        self.assertEqual(self.seen["browser"], [["made up\n", "made up", "made up"]] * 4)

    def test_a_change_is_kept_without_it_as_well(self):
        self.assertEqual(self.seen["changed"], ["a newer host", "a newer host"])
        self.assertEqual(self.seen["shown"], "a newer host")

    def test_a_line_break_alone_is_no_other_value(self):
        """The value stays, as it does where nothing is typed. A button of its own empties it."""
        self.assertEqual(self.seen["alone"], [None, False, "a newer host"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NotAdded(InVariables):
    """What the server refuses, and a change that is not answered."""

    HAS = SOME
    BUDGET = 400_000
    WRONG = {
        "a name": ({"Name": "3DB"},
                   "3DB is no name for a variable: it takes letters, digits and underscores, 128 "
                   "at the most, and no digit in front"),
        "no name": ({"Name": ""},
                    '"" is no name for a variable: it takes letters, digits and underscores, 128 '
                    "at the most, and no digit in front"),
        "capitals": ({"Environment": "prod", "Name": "db_name"},
                     "db_name differs from DB_NAME in dev by its capitals alone, and Windows takes "
                     "the two for one"),
        "an environment": ({"Environment": "", "Name of the new environment": "Dev"},
                           "Dev is no name for an environment: it takes lower-case letters, digits "
                           "and hyphens, 32 at the most, and no hyphen in front"),
        "a value": ({"Value": "x" * (12 * 1024 + 1)},
                    "the value of TLS_KEY has 12,289 bytes, and 12,288 are the most"),
        "a long one": ({"Value": "x" * 100_000}, "this request is at most 96 KiB"),
        "a sign that was pasted": ({"Value": "made\0up"}, "the value of TLS_KEY holds a NUL "
                                   "character, which no environment can hold"),
        "a description": ({"Description": "x" * 501},
                          "a description is one line of 500 characters at the most")}
    TYPED = {"Environment": "dev", "Name": "TLS_KEY", "Value": "made up", "Description": "a key"}

    STEPS = """
    const adding = part("Add a variable");
    const adds = button(adding, "Add");
    async function add() {
      await sleep(500);
      adds.click();
      await sleep(300);
    }
    function write(fields) {
      Object.keys(fields).forEach(function (label) { type(adding, label, fields[label]); });
    }
    seen.refused = {};
    for (const [what, fields] of Object.entries(/*WRONG*/)) {
      write(/*TYPED*/);
      write(fields);
      const before = form(adding).fields;
      await add();
      const after = form(adding);
      seen.refused[what] = [after.trouble, JSON.stringify(after.fields) === JSON.stringify(before),
                            after.buttons];
    }
    seen.under = [adding.lastElementChild.className, adding.lastElementChild.getAttribute("role")];
    seen.cards = view().cards.map(function (one) { return one.head; });

    const works = window.fetch;
    write(/*TYPED*/);
    window.fetch = async function (address, more) {
      if (more.method === "POST") {
        throw new TypeError("no answer");
      }
      return works(address, more);
    };
    await add();
    seen.silent = form(adding);
    window.fetch = works;

    /* A second press while the first is not answered yet. */
    let comes = null;
    sent.length = 0;
    late = { variables: new Promise(function (go) { comes = go; }) };
    await add();
    late = {};
    seen.asks = form(adding).trouble;
    await add();
    seen.twice = sent.splice(0).length;
    comes();
    await sleep(300);
    seen.done = form(adding).buttons;
    write({ Name: "ANOTHER" });
    await add();
    seen.next = sent.splice(0).length;
    write({ Name: "3DB" });
    await add();
    seen.corrected = form(adding).buttons;
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TYPED": cls.TYPED,
                "WRONG": {what: fields for what, (fields, _) in cls.WRONG.items()}}

    def test_what_the_server_refuses_is_said_under_the_button_and_the_fields_are_kept(self):
        for what, (_, sentence) in self.WRONG.items():
            with self.subTest(what=what):
                self.assertEqual(self.seen["refused"][what], [
                    [f"The server answered: {sentence}."], True, ["Add"]])
        self.assertEqual(self.seen["under"], ["trouble", "alert"])
        self.assertEqual(self.seen["cards"], ["Default, 2 variables", "dev, 2 variables",
                                              "prod, 1 variable"])

    def test_where_no_answer_comes_the_fields_are_kept_until_the_next_press(self):
        self.assertEqual(self.seen["silent"], {
            "fields": self.TYPED, "buttons": ["Add"], "trouble": [UNREACHABLE]})
        self.assertEqual(self.seen["asks"], [], "and it is not said any more")

    def test_a_press_while_the_one_before_is_not_answered_sends_nothing(self):
        self.assertEqual((self.seen["twice"], self.seen["next"]), (1, 1))
        self.assertEqual(self.seen["done"], ["Added"])

    def test_the_button_does_not_say_that_it_added_when_the_next_one_is_refused(self):
        self.assertEqual(self.seen["corrected"], ["Add"])


HELD = (("default", "API_URL", "http:8080/made-up", "the address"),
        ("dev", "DB_HOST", "a made-up host", "where the records are"),
        ("dev", "DB_NAME", "a made-up name", ""),
        ("dev", "TLS_KEY", LINES, "a key"),
        ("dev", "UNUSED", "", ""))


class Held(InVariables):
    """The variables `HELD`, in whose lines and beside which the steps change something. What they
    change is of another day."""

    HAS = HELD
    BUDGET = 400_000

    @classmethod
    def records(cls):
        super().records()
        cls.now = LATER

    @classmethod
    def given(cls):
        return {**super().given(), "LINES": LINES, "LATER": LATER}

    def since(self, what):
        """The sentence for one that was changed meanwhile, which the steps have written."""
        return (f"{what} was changed since you looked at it, on {self.seen['when']['day']} at "
                f"{self.seen['when']['minute']}.")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changes(Held):
    """The fields that Change opens under the line of a variable."""

    STEPS = """
    const key = item("dev", "TLS_KEY");
    const host = item("dev", "DB_HOST");
    const changes = button(host, "Change");
    async function value(name) {
      return (await beside("value", { environment: "dev", name: name })).value;
    }

    /* The old value is shown when Change is pressed. */
    await press(key, "Show");
    sent.length = 0;
    await press(key, "Change");
    const group = key.querySelector("[role=group]");
    seen.opened = { value: under(key).value, there: VALUES.filter(anywhere), form: form(key),
                    head: group.querySelector("h3").textContent, sent: sent.slice(),
                    label: group.getAttribute("aria-label"), place: place(),
                    kinds: [fieldOf(key, "Value").type, fieldOf(key, "Description").type],
                    described: described(fieldOf(key, "Value")),
                    alert: group.lastElementChild.getAttribute("role"),
                    looks: Array.from(group.querySelectorAll("button")).map(function (one) {
                      return one.className; }) };

    /* Change once more, with something typed, and Cancel. */
    type(key, "Value", "half typed");
    byId("job").focus();
    await press(key, "Change");
    seen.again = [form(key).fields, place()];
    await press(key, "Show");
    seen.beside = [under(key).value, form(key).fields.Value];
    await press(key, "Hide");
    await press(key, "Cancel");
    seen.canceled = [form(key).fields, anywhere("half typed"), place()];
    await press(key, "Change");
    seen.anew = form(key).fields;
    await press(key, "Cancel");

    /* The description alone. */
    sent.length = 0;
    await press(host, changes);
    type(host, "Description", "somewhere else");
    await press(host, "Save");
    seen.about = { sent: sent.splice(0), asks: question(host), form: form(host).fields,
                   line: lineOf(host).about, value: await value("DB_HOST"), place: place(),
                   says: [changes.textContent, byId("copied").textContent] };

    /* A value in the place of another. */
    await sleep(2000);
    await press(host, changes);
    type(host, "Value", " a newer host ");
    button(host, "Save").focus();
    await sleep(500);
    button(host, "Save").click();
    await sleep(490);
    seen.asks = question(host);
    host.querySelector(".question button").click();
    await sleep(100);
    seen.early = [question(host) !== null, sent.length];
    await answer(host, "Cancel");
    seen.kept = [question(host), form(host).fields.Value, sent.length, place()];
    await press(host, "Save");
    host.querySelector(".question button").focus();
    await answer(host, "Replace");
    seen.replaced = { sent: sent.splice(0), form: form(host).fields, value: await value("DB_HOST"),
                      place: place(), there: anywhere("a newer host") };

    /* What is typed after the question was asked is not what the question was about. */
    await press(host, changes);
    seen.gone = [];
    type(host, "Value", "one");
    await press(host, "Save");
    type(host, "Description", "another one");
    seen.gone.push(question(host));
    await press(host, "Save");
    type(host, "Value", /*LINES*/ + "\\n");
    seen.gone.push(question(host));
    await press(host, "Save");
    await answer(host, "Replace");
    seen.lines = [sent.splice(0)[0].value, await value("DB_HOST")];

    /* The empty value, by its own button, and a value for one that is empty. */
    await press(host, changes);
    await press(host, "Make it empty");
    seen.emptying = [question(host), sent.length];
    await answer(host, "Replace");
    seen.emptied = [sent.splice(0)[0].value, lineOf(host).empty, await value("DB_HOST")];
    await press(host, changes);
    type(host, "Value", "a first one");
    await press(host, "Save");
    seen.first = [question(host), sent.splice(0)[0].value, lineOf(host).empty];

    /* Save once more while the first is not answered. */
    await press(host, changes);
    type(host, "Description", "once");
    let comes = null;
    late = { variables: new Promise(function (go) { comes = go; }) };
    await press(host, "Save");
    late = {};
    await press(host, "Save");
    seen.twice = sent.splice(0).length;
    comes();
    await sleep(300);
    seen.once = [form(host).fields, lineOf(host).about];
    """

    def test_the_fields_open_under_the_line_without_the_old_value(self):
        """One that was shown is hidden, so that it is on no screen while the new one is written."""
        opened = self.seen["opened"]
        self.assertEqual((opened["value"], opened["there"], opened["sent"]), (None, [], []))
        self.assertEqual((opened["head"], opened["label"]), ("Change TLS_KEY in dev",) * 2)
        self.assertEqual(opened["form"], {
            "fields": {"Value": "", "Description": "a key"}, "trouble": [],
            "buttons": [*SHOWS, "Make it empty", "Save", "Cancel"]})
        self.assertEqual(opened["looks"], ["quiet", "button", "quiet"])
        self.assertEqual((opened["kinds"], opened["place"]), (["textarea", "text"], "Value"))
        self.assertEqual(opened["described"], [STAYS, EXACTLY, ANY_LINES])
        self.assertEqual(opened["alert"], "alert", "the part in which a refusal is said")

    def test_change_leads_to_the_fields_that_are_open_and_keeps_what_was_typed(self):
        """Also while Show has the old value above them, because the person asked for it."""
        self.assertEqual(self.seen["again"], [
            {"Value": "half typed", "Description": "a key"}, "Value"])
        self.assertEqual(self.seen["beside"], [LINES, "half typed"])

    def test_cancel_closes_the_fields_and_forgets_what_was_typed(self):
        self.assertEqual(self.seen["canceled"], [{}, False, "Change"])
        self.assertEqual(self.seen["anew"], {"Value": "", "Description": "a key"})

    def test_a_change_of_the_description_leaves_the_value(self):
        about = self.seen["about"]
        self.assertEqual(about["sent"], [
            {"environment": "dev", "name": "DB_HOST", "description": "somewhere else",
             "revision": self.revision("DB_HOST")}], "without a value, and nobody was asked")
        self.assertEqual((about["asks"], about["value"], about["line"], about["form"]),
                         (None, "a made-up host", "somewhere else", {}))
        self.assertEqual(about["says"], ["Saved", "The variable is saved."])
        self.assertEqual(about["place"], "Saved", "the button that opened the fields")

    def revision(self, name):
        """That of a variable before the steps changed anything: the job's settings have the first
        line of the record of changes."""
        return 2 + [name for _, name, _, _ in HELD].index(name)

    def test_the_page_asks_before_a_value_takes_the_place_of_another(self):
        """In the first half second the question takes no press."""
        words = REPLACES.format("DB_HOST in dev")
        self.assertEqual(self.seen["asks"], [words, ["Replace", "Cancel"]])
        self.assertEqual(self.seen["early"], [True, 0])
        self.assertEqual(self.seen["kept"], [None, " a newer host ", 0, "Save"])
        replaced = self.seen["replaced"]
        self.assertEqual([(one["value"], one["description"]) for one in replaced["sent"]],
                         [(" a newer host ", "somewhere else")])
        self.assertEqual((replaced["value"], replaced["form"], replaced["place"],
                          replaced["there"]), (" a newer host ", {}, "Saved", False))

    def test_a_question_goes_when_something_else_is_typed(self):
        self.assertEqual(self.seen["gone"], [None, None])

    def test_a_value_of_several_lines_takes_the_place_of_another(self):
        self.assertEqual(self.seen["lines"], [LINES, LINES])

    def test_a_value_is_made_empty_by_a_button_of_its_own(self):
        """Because an empty field leaves it as it is. An empty one is none, so nobody is asked
        before another comes in its place."""
        self.assertEqual(self.seen["emptying"], [
            [REPLACES.format("DB_HOST in dev"), ["Replace", "Cancel"]], 0])
        self.assertEqual(self.seen["emptied"], ["", "empty", ""])
        self.assertEqual(self.seen["first"], [None, "a first one", ""])

    def test_a_press_while_the_one_before_is_not_answered_saves_nothing_again(self):
        self.assertEqual((self.seen["twice"], self.seen["once"]), (1, [{}, "once"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Faster(Held):
    """A change and a removal from a line that is not what the server has any more, because another
    tab or a command was faster."""

    STEPS = """
    seen.when = writes(/*LATER*/, ZONE);
    const host = item("dev", "DB_HOST");
    const changes = button(host, "Change");
    const key = item("dev", "TLS_KEY");
    function says(holder) {
      return [form(holder).trouble, question(holder), lineOf(holder).about];
    }
    function above() {
      return sees(byId("view-variables"), ":scope > .trouble");
    }

    /* The fields were opened before the other one was faster. The list says so before Save. */
    await press(host, changes);
    type(host, "Value", "mine");
    await elsewhere("dev", "DB_HOST", { value: "the other one", description: "by another tab" });
    await sleep(60000);
    await press(host, "Save");
    await answer(host, "Replace");
    seen.changed = [says(host), form(host).fields, sent.splice(0).length,
      (await beside("value", { environment: "dev", name: "DB_HOST" })).value];
    await press(host, "Save");
    seen.anew = [question(host)[0], form(host).trouble];
    await answer(host, "Replace");
    seen.done = [form(host).fields,
      (await beside("value", { environment: "dev", name: "DB_HOST" })).value];

    /* The list cannot be read again, so nothing has the time of the change. */
    await press(host, changes);
    type(host, "Description", "mine");
    await elsewhere("dev", "DB_HOST", { description: "by another tab" });
    const works = window.fetch;
    window.fetch = async function (address, more) {
      if (more.method !== "POST") {
        throw new TypeError("no answer");
      }
      return works(address, more);
    };
    await press(host, "Save");
    seen.unread = form(host).trouble;
    window.fetch = works;
    await press(host, "Save");
    seen.read = form(host).trouble;
    await press(host, "Cancel");

    /* A removal: the variable has another value by now, and then it is gone. */
    await elsewhere("dev", "TLS_KEY", { value: "the other one" });
    await press(key, "Remove");
    await answer(key, "Remove");
    seen.removal = [says(key), key.isConnected];
    await press(key, "Remove");
    seen.asks = question(key);
    await elsewhere("dev", "TLS_KEY");
    await answer(key, "Remove");
    seen.removed = [above(), key.isConnected];

    /* The same for a change, and for a line that goes with the list while its fields are open or
       while the page asks. */
    const name = item("dev", "DB_NAME");
    await press(name, "Change");
    seen.cleared = above();
    type(name, "Description", "mine");
    await elsewhere("dev", "DB_NAME");
    await press(name, "Save");
    seen.lost = [above(), name.isConnected];
    seen.went = [];
    for (const [what, environment, one] of [["Change", "dev", "UNUSED"],
                                            ["Remove", "default", "API_URL"]]) {
      const there = environment === "default" ? "Default" : environment;
      await press(item(there, one), what);
      await elsewhere(environment, one);
      await sleep(60000);
      seen.went.push(above());
    }
    """

    def test_a_change_from_an_older_revision_changes_nothing_and_says_when_it_was_changed(self):
        """What was typed stays, and the list has what is there now. The next press is about
        that."""
        self.assertEqual(self.seen["changed"], [
            [[self.since("DB_HOST in dev") + NOTHING], None, "by another tab"],
            {"Value": "mine", "Description": "where the records are"}, 1, "the other one"])
        self.assertEqual(self.seen["anew"], [REPLACES.format("DB_HOST in dev"), []])
        self.assertEqual(self.seen["done"], [{}, "mine"])

    def test_without_the_list_the_sentence_has_no_time(self):
        self.assertEqual(self.seen["unread"], [
            "DB_HOST in dev was changed since you looked at it." + NOTHING])
        self.assertEqual(self.seen["read"], [self.since("DB_HOST in dev") + NOTHING])

    def test_a_removal_of_another_revision_removes_nothing(self):
        self.assertEqual(self.seen["removal"], [
            [[self.since("TLS_KEY in dev") + NOTHING], None, "a key"], True])
        self.assertEqual(self.seen["asks"], [REMOVES.format("TLS_KEY from dev"),
                                             ["Remove", "Cancel"]])

    def test_what_was_removed_meanwhile_is_said_above_the_cards(self):
        """The line that could say it is gone."""
        self.assertEqual(self.seen["removed"], [[REMOVED.format("TLS_KEY in dev") + NOTHING],
                                                False])
        self.assertEqual(self.seen["lost"], [[REMOVED.format("DB_NAME in dev") + NOTHING], False])

    def test_a_line_that_goes_under_open_fields_or_a_question_is_told_of(self):
        self.assertEqual(self.seen["went"], [[REMOVED.format("UNUSED in dev")],
                                             [REMOVED.format("API_URL in Default")]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Removes(Held):
    """The removal of a variable, and the two questions of the page."""

    STEPS = """
    const host = item("dev", "DB_HOST");
    const removing = button(host, "Remove");
    removing.focus();
    removing.click();
    const first = host.querySelector(".question button");
    first.click();
    await sleep(490);
    seen.asks = [question(host), first.className,
      host.querySelector(".question").getAttribute("role")];
    host.querySelector(".question button").click();
    await sleep(100);
    seen.early = [question(host) !== null, sent.length];
    host.querySelectorAll(".question button")[1].focus();
    await answer(host, "Cancel");
    seen.canceled = [question(host), host.isConnected, sent.length, place()];
    byId("job").focus();
    await press(host, "Remove");
    await answer(host, "Cancel");
    seen.elsewhere = place();

    /* No answer comes, and then one that takes its time. */
    const works = window.fetch;
    window.fetch = async function (address, more) {
      if (String(address).endsWith("/remove")) {
        throw new TypeError("no answer");
      }
      return works(address, more);
    };
    await press(host, "Remove");
    await answer(host, "Remove");
    seen.silent = [form(host).trouble, question(host), host.isConnected];
    await press(host, "Remove");
    seen.cleared = [form(host).trouble];
    await answer(host, "Remove");
    await press(host, "Change");
    seen.cleared.push(form(host).trouble);
    window.fetch = works;
    await press(host, "Show");
    sent.length = 0;
    type(host, "Value", "half typed");
    await press(host, "Save");
    seen.replaces = [question(host), sent.length];
    await answer(host, "Cancel");
    let comes = null;
    late = { remove: new Promise(function (go) { comes = go; }) };
    await press(host, "Remove");
    host.querySelector(".question button").focus();
    await answer(host, "Remove");
    seen.waits = [question(host), host.isConnected, form(host).trouble, place()];
    late = {};
    await press(host, "Remove");
    await answer(host, "Remove");
    seen.twice = sent.splice(0);
    comes();
    await sleep(300);
    seen.done = { there: host.isConnected, above: view().says, place: place(),
                  head: view().cards[1].head, typed: anywhere("half typed"),
                  trouble: sees(byId("view-variables"), ".trouble") };

    /* Another one, whose fields were never open. */
    await press(item("dev", "DB_NAME"), "Remove");
    await answer(item("dev", "DB_NAME"), "Remove");
    seen.next = [sent.splice(0), view().cards[1].head];
    """

    def test_the_page_asks_before_it_replaces_and_before_it_removes(self):
        """In the first half second a question takes no press, so a double click only asks."""
        self.assertEqual(self.seen["replaces"], [
            [REPLACES.format("DB_HOST in dev"), ["Replace", "Cancel"]], 0])
        words, role = [REMOVES.format("DB_HOST from dev"), ["Remove", "Cancel"]], "alert"
        self.assertEqual(self.seen["asks"], [words, "quiet", role])
        self.assertEqual(self.seen["early"], [True, 0])
        self.assertEqual(self.seen["canceled"], [None, True, 0, "Remove"])
        self.assertEqual(self.seen["elsewhere"], "job", "where the place was not in the question")

    def test_where_no_answer_comes_the_line_says_so(self):
        self.assertEqual(self.seen["silent"], [[UNREACHABLE], None, True])
        self.assertEqual(self.seen["cleared"], [[], []], "until Remove or Change is pressed")

    def test_a_variable_is_removed_once_with_all_that_stood_under_its_line(self):
        """Nothing is said of what was open there, because it went at this press. The keyboard's
        place goes to the next line."""
        self.assertEqual(self.seen["waits"], [None, True, [], "Remove"])
        self.assertEqual(self.seen["twice"], [
            {"environment": "dev", "name": "DB_HOST", "revision": 3}])
        self.assertEqual(self.seen["done"], {
            "there": False, "above": [HINT], "place": "DB_NAME", "head": "dev, 3 variables",
            "typed": False, "trouble": []})
        self.assertEqual(self.seen["next"], [
            [{"environment": "dev", "name": "DB_NAME", "revision": 4}], "dev, 2 variables"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AddedOver(Held):
    """The name of a variable that is there already, in the fields of a new one."""

    STEPS = """
    seen.when = writes(/*LATER*/, ZONE);
    const adding = part("Add a variable");
    const adds = button(adding, "Add");
    async function add(name, value, description) {
      type(adding, "Environment", "dev");
      type(adding, "Name", name);
      type(adding, "Value", value);
      type(adding, "Description", description);
      await sleep(500);
      adds.click();
      await sleep(300);
    }
    async function value(name) {
      return (await beside("value", { environment: "dev", name: name })).value;
    }
    adds.focus();
    await add("TLS_KEY", "another key", "");
    seen.asks = [question(adding), sent.length, form(adding).fields.Value];
    await sleep(60000);
    seen.stays = question(adding) !== null;
    type(adding, "Name", "TLS_KEYS");
    seen.typed = question(adding);
    await add("TLS_KEY", "another key", "");
    adding.querySelectorAll(".question button")[1].focus();
    await answer(adding, "Cancel");
    seen.canceled = [question(adding), form(adding).fields.Value, sent.length, place()];
    await add("TLS_KEY", "another key", "");
    await answer(adding, "Replace");
    seen.replaced = { sent: sent.splice(0), says: [adds.textContent, byId("copied").textContent],
                      about: lineOf(item("dev", "TLS_KEY")).about, value: await value("TLS_KEY"),
                      form: form(adding).fields };
    await add("TLS_KEY", "one more", "another text");
    await answer(adding, "Replace");
    seen.about = lineOf(item("dev", "TLS_KEY")).about;

    /* One is added while the button says that it saved one, and one is saved while it says that it
       added one. An empty value is none that would go. */
    await add("ANOTHER", "a new one", "");
    await sleep(1000);
    seen.last = [adds.textContent];
    sent.length = 0;
    await add("UNUSED", "a first one", "");
    seen.last.push(adds.textContent);
    seen.empty = [question(adding), sent.splice(0).length, await value("UNUSED")];
    await add("3DB", "wrong", "");
    seen.refused = [form(adding).trouble.length, adds.textContent];

    /* Another tab has added one of the name since the list came. */
    await beside("", { environment: "dev", name: "DB_PORT", revision: 0, value: "the other one" });
    await add("DB_PORT", "mine", "");
    seen.faster = [form(adding).trouble, form(adding).fields.Value, await value("DB_PORT")];
    await add("DB_PORT", "mine", "");
    seen.then = [question(adding)[0], form(adding).trouble];
    await answer(adding, "Replace");
    seen.mine = await value("DB_PORT");

    /* The same, and the list cannot be read again. */
    await beside("", { environment: "dev", name: "DB_USER", revision: 0, value: "the other one" });
    const works = window.fetch;
    window.fetch = async function (address, more) {
      if (more.method !== "POST") {
        throw new TypeError("no answer");
      }
      return works(address, more);
    };
    await add("DB_USER", "mine", "");
    seen.unread = form(adding).trouble;
    """

    def test_the_page_asks_before_a_new_one_takes_the_place_of_one_that_is_there(self):
        words = REPLACES.format("TLS_KEY in dev")
        self.assertEqual(self.seen["asks"], [[words, ["Replace", "Cancel"]], 0, "another key"])
        self.assertIs(self.seen["stays"], True, "also when the list comes again")
        self.assertIsNone(self.seen["typed"], "and not when another name is typed")
        self.assertEqual(self.seen["canceled"], [None, "another key", 0, "Add"])

    def test_one_that_is_replaced_keeps_its_description_unless_another_one_is_typed(self):
        replaced = self.seen["replaced"]
        self.assertEqual(replaced["sent"], [{"environment": "dev", "name": "TLS_KEY",
                                             "value": "another key", "revision": 5}])
        self.assertEqual((replaced["value"], replaced["about"]), ("another key", "a key"))
        self.assertEqual(replaced["says"], ["Saved", "The variable is saved."])
        self.assertEqual(replaced["form"], {"Environment": "dev", "Name": "", "Value": "",
                                            "Description": ""})
        self.assertEqual(self.seen["about"], "another text")

    def test_the_button_says_what_it_did_last_for_as_long_as_ever(self):
        self.assertEqual(self.seen["last"], ["Added", "Saved"])
        self.assertEqual(self.seen["refused"], [1, "Add"], "and not when the next is refused")

    def test_nobody_is_asked_before_an_empty_value_is_replaced(self):
        self.assertEqual(self.seen["empty"], [None, 1, "a first one"])

    def test_one_that_somebody_else_added_meanwhile_is_not_replaced(self):
        self.assertEqual(self.seen["faster"], [[self.since("DB_PORT in dev") + NOTHING], "mine",
                                               "the other one"])
        self.assertEqual(self.seen["then"], [REPLACES.format("DB_PORT in dev"), []])
        self.assertEqual(self.seen["mine"], "mine")
        self.assertEqual(self.seen["unread"], [
            "DB_USER in dev was changed since you looked at it." + NOTHING])


class Sheet(unittest.TestCase):
    """The style sheet of the view, read as `tests/test_page_files.py` reads that of the page."""

    def test_it_loads_nothing_and_nothing_in_it_moves(self):
        sheet = read("variables.css")
        for word in ("@import", "url(", "transition", "animation", "scroll-behavior", "smooth"):
            with self.subTest(word=word):
                self.assertNotIn(word, sheet)

    def test_its_colors_are_those_of_the_page(self):
        """Whose contrast is measured."""
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(",
                                    read("variables.css")), [])
        self.assertIn("/page/variables.css", page.FILES)


if __name__ == "__main__":
    unittest.main()
