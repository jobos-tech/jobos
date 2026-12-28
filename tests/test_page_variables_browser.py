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
UNREACHABLE = ("The JobOS server does not answer. Start it with jobos server run, then load this "
               "page again.")
HINT = ("Passwords, keys, addresses and settings that the job's programs read. Each belongs to an "
        "environment: Default, which every environment has, or one that you name, such as dev or "
        "prod.")
ONLY_READS = "This sign-in only reads, so no value is shown."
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

    @classmethod
    def sent(cls, name, data):
        data = super().sent(name, data)
        if name == "variables.js":
            data += (b"\nwindow.handed = Object.assign(window.handed || {}, "
                     b"{ variables: function () { return page; } });\n")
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
      String(window.getSelection())];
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
        self.assertEqual(self.seen["kept"], [True, True, "where the records are"])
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
    const press = button(byId("view-variables"), "Copy the command");
    seen.alone = how();
    press.click();
    await sleep(20);
    seen.copied = [press.textContent, byId("copied").textContent];
    refuses = true;
    press.click();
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
    function place() {
      return document.activeElement.textContent;
    }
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
