"""The page's search for words in one application, in a headless Chrome: the choice of the
applications that the log of the windows has, what is asked with the one that is chosen, and what
the view says of it.

The page is driven as in `tests/test_page_search_browser.py`. Which applications there are is held
by `tests/test_front_names.py`, and what a search in one finds by `tests/test_front_search.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from types import SimpleNamespace

from jobos.server import text_api, text_cli
from jobos.server.front import Stretch
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_bars import DAY
from tests.test_page_browser import MARKUP, chrome
from tests.test_page_search_browser import Several, met
from tests.test_page_settings_browser import HOUR

ANY = "Any application"
SHEET, BROWSER, MAIL = "LibreOffice Calc", "Firefox", "Mail"
AT = DAY + 8 * HOUR
NEXT = AT + 24 * HOUR

SEEN = """
    function application() {
      const holder = one(".application");
      const list = holder && holder.querySelector("select");
      return holder && !holder.hidden ? {
        label: document.querySelector("label[for=" + list.id + "]").textContent,
        chosen: list.selectedOptions[0].textContent, value: list.value,
        all: Array.from(list.options).map(function (option) { return option.textContent; })
      } : null;
    }
    function looks() {
      return Object.assign({ application: application() }, stands());
    }
    async function settled() {
      await sleep(500);
      return looks();
    }
    async function pick(name) {
      const list = one(".application select");
      list.value = name;
      list.dispatchEvent(new Event("change", { bubbles: true }));
      return settled();
    }
    async function linked(more) {
      location.hash = new URLSearchParams(Object.assign({}, own, more)).toString();
      return settled();
    }
    const own = { job: "acme", view: "search" };
    const at = /*AT*/;
"""


class Noted(Several):
    """Two computers, one of which keeps a log of its windows: from 8:00 to 8:10 and on the next
    day, with recordings before, between and after them of which it has none. The clock of the job
    is twelve hours behind UTC, so that its days begin at noon there."""

    SET = {"zone": NOBODYS_ZONE}

    @classmethod
    def words(cls):
        cls.recorded("laptop", "07:00", "07:05")
        cls.recorded("laptop", "32:00", "32:05")
        cls.read("laptop", "07:00", (0, "nothing"))
        cls.read("studio", "08:00", (0, ["Notes", "a budget of studio"]))
        cls.read("laptop", "08:00", (0, ["Notes", "a budget of calc"]), (60, "nothing"),
                 (120, ["Notes", "a budget of firefox"]), (180, "nothing"))
        cls.read("laptop", "08:05", (0, "nothing"), (60, ["Notes", "another budget of firefox"]),
                 (120, "nothing"))
        cls.read("laptop", "08:10", (0, "nothing"), (60, ["Notes", "a budget without a log"]))
        cls.read("laptop", "32:00", (0, ["Notes", "a budget of mail"]))
        sheet, browser, mail, marked = ((name.lower(), name, "A title")
                                        for name in (SHEET, BROWSER, MAIL, MARKUP))
        cls.store.front.take(cls.who["laptop"], [
            Stretch(AT, AT + 300, [(AT, *sheet), (AT + 120, *browser)]),
            Stretch(AT + 300, AT + 600, [(AT + 300, *browser)]),
            Stretch(NEXT, NEXT + 200, [(NEXT, *mail), (NEXT + 199, *marked)])])

    @classmethod
    def said(cls):
        return [met(cls.who["studio"], (AT, "them", "the budget"))]

    @classmethod
    def given(cls):
        return {"AT": AT, "NEXT": NEXT, "STUDIO": cls.who["studio"], "LAPTOP": cls.who["laptop"]}

    def found(self, step):
        return sorted(place["lines"][0].replace("[budget]", "budget")
                      for place in self.places(step))

    def choice(self, step):
        return self.seen[step]["application"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ThePageItself(Noted):
    """The laptop showed this page last, with the word that is looked for in its field."""

    STEPS = SEEN + """
    seen.all = await asks("budget");
    """

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a budget of calc"]), (60, "nothing"),
                 (120, ["Search", "budget"]))
        cls.store.front.take(cls.who["laptop"], [Stretch(AT, AT + 300, [
            (AT, "calc", SHEET, "A title"),
            (AT + 119, "firefox", BROWSER, "JobOS: Acme Ltd, Search")])])

    def test_it_comes_behind_the_others_and_says_why(self):
        titles = [place["title"] for place in self.places("all")]
        self.assertEqual(len(titles), 2)
        self.assertIn(SHEET, titles[0])
        self.assertNotIn("itself", titles[0])
        self.assertEqual(self.seen["all"]["count"],
                         "\u201cbudget\u201d stood on the screen 2 times, the newest first, "
                         "this page last.")
        self.assertTrue(titles[1].endswith("JobOS: Acme Ltd, Search itself"), titles[1])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Chosen(Noted):
    STEPS = SEEN + """
    seen.first = looks();
    seen.all = await asks("budget");
    seen.lasts = [[600, 3600], [0, 300]].map(function (ends) {
      return lasts(at + ends[0], at + ends[1], ZONE); });
    seen.inside = every(".application b, .application script").length;
    seen.browser = await pick("Firefox");
    seen.none = await (async function () { await asks("nowhere"); return looks(); })();
    await asks("budget");
    seen.day = (await onDay("2026-03-13"), await settled());
    seen.next = (await onDay("2026-03-14"), await settled());
    seen.mail = await pick("Mail");
    seen.any = await pick("");

    /* A place leads to the timeline, and the link of the row leads back with the application. */
    await pick("Mail");
    await after(function () { every(".place")[0].click(); });
    seen.led = words();
    await chosen("Search");
    seen.back = await settled();

    /* An address that names an application, also one that is not in the list. */
    seen.link = await linked({ app: "Firefox" });
    seen.far = await linked({ app: "Elsewhere", since: at, until: at + 300 });
    seen.whole = await linked({ since: at, until: at + 600, of: /*LAPTOP*/, app: "Firefox" });
    seen.taken = await linked({});

    /* One computer alone has a log, and another job has none. */
    seen.studio = await linked({ since: at, until: at + 300, of: /*STUDIO*/ });
    await pick("Firefox");
    await job("globex");
    seen.other = await settled();
    await linked({ job: "globex", app: "Firefox" });
    seen.kept = await settled();
    """

    def test_the_choice_has_every_application_that_the_log_has(self):
        first = self.choice("first")
        self.assertEqual((first["label"], first["chosen"], first["value"]),
                         ("Application", ANY, ""))
        self.assertEqual(sorted(first["all"][1:]), sorted((MARKUP, BROWSER, SHEET, MAIL)))
        self.assertEqual(self.seen["inside"], 0, "a name is text")

    def test_at_first_every_application_is_searched(self):
        self.assertEqual(len(self.found("all")), 6)
        self.assertNotIn("app=", json.dumps(self.seen["all"]["requests"]))
        self.assertNotIn("app", self.seen["all"]["words"])
        self.assertNotIn("noted", " ".join(self.seen["all"]["read"]))

    def test_the_one_that_is_chosen_is_searched_at_once_and_stands_in_the_address(self):
        seen = self.seen["browser"]
        self.assertEqual(self.found("browser"), ["a budget of firefox",
                                                 "another budget of firefox"])
        self.assertEqual(self.queries("browser", "search"), ["words=budget&app=Firefox"])
        self.assertEqual(seen["words"]["app"], "Firefox")
        self.assertEqual((seen["application"]["chosen"], seen["field"]), (BROWSER, "budget"))

    def test_the_sentence_on_the_places_names_it(self):
        self.assertEqual(self.seen["browser"]["count"],
                         "\u201cbudget\u201d stood on the screen 2 times with "
                         "\u201cFirefox\u201d in front, the newest first.")
        self.assertEqual(self.seen["none"]["count"],
                         "No screen showed \u201cnowhere\u201d with \u201cFirefox\u201d in front.")
        self.assertEqual(self.seen["mail"]["count"],
                         "\u201cbudget\u201d stood on the screen once with \u201cMail\u201d in "
                         "front in that time.")

    def test_of_a_time_without_a_log_one_sentence_says_so_as_the_command_does(self):
        """The longest such time of each computer, and how many others there are."""
        reading = text_api.found(self.store, "acme", {}, "budget", app="Firefox")["reading"]
        for name, span in zip(("laptop", "studio"), self.seen["lasts"]):
            (unnoted,) = [one["unnoted"] for one in reading["computers"]
                          if one["client"] == self.who[name]]
            said = text_cli._without_a_log(name, unnoted, SimpleNamespace(
                span=lambda first, last, written=span: written))
            with self.subTest(said):
                self.assertIn(said.replace("`--app`", "a search in an application"),
                              self.seen["browser"]["read"])
        self.assertIn(" and for 2 other times, so ", " ".join(self.seen["browser"]["read"]))
        self.assertIn(" and for 1 other time, so ", " ".join(self.seen["day"]["read"]))
        self.assertEqual(len(self.found("whole")), 2)
        self.assertNotIn("noted", " ".join(self.seen["whole"]["read"]),
                         "the log has all of that time")

    def test_what_was_said_has_no_application_and_is_not_searched(self):
        said = self.seen["browser"]["said"]
        self.assertEqual(self.queries("browser", "said"), [])
        self.assertEqual((said["shown"], said["places"], said["read"], said["count"]),
                         (1, [], [], "An application is about the screens. With \u201cAny "
                                     "application\u201d the meetings are searched as well."))
        self.assertEqual(len(self.seen["any"]["said"]["places"]), 1)

    def test_the_choice_is_that_of_the_time_that_is_searched(self):
        self.assertEqual(self.choice("day")["all"], [ANY, BROWSER, SHEET])
        self.assertEqual(self.found("day"), ["a budget of firefox", "another budget of firefox"])
        self.assertEqual(self.seen["day"]["words"]["app"], "Firefox")

    def test_one_that_is_chosen_stays_where_the_time_does_not_have_it(self):
        choice = self.choice("next")
        self.assertEqual((choice["chosen"], sorted(choice["all"][1:])),
                         (BROWSER, sorted((MARKUP, BROWSER, MAIL))))
        self.assertEqual(self.found("next"), [])
        self.assertNotIn(BROWSER, self.choice("mail")["all"], "it is not chosen any more")

    def test_every_application_can_be_searched_again(self):
        self.assertEqual(self.found("any"), ["a budget of mail"])
        self.assertNotIn("app", self.seen["any"]["words"])
        self.assertEqual(self.choice("any")["chosen"], ANY)

    def test_the_way_back_from_the_timeline_leads_to_the_application(self):
        self.assertEqual((self.seen["led"]["view"], self.seen["led"]["app"]), ("timeline", MAIL))
        self.assertEqual((self.choice("back")["chosen"], self.found("back")),
                         (MAIL, ["a budget of mail"]))

    def test_an_address_names_an_application(self):
        self.assertEqual((self.choice("link")["chosen"], self.found("link")),
                         (BROWSER, ["a budget of firefox", "another budget of firefox"]))
        self.assertEqual((self.choice("far")["chosen"], self.found("far")), ("Elsewhere", []))
        self.assertEqual((self.choice("taken")["chosen"], len(self.found("taken"))), (ANY, 6))

    def test_the_field_is_there_where_a_computer_of_the_job_has_a_log(self):
        self.assertEqual(self.choice("studio")["all"], [ANY], "that computer has none")
        self.assertIsNone(self.choice("other"))
        self.assertNotIn("app", self.seen["other"]["words"])

    def test_one_that_an_address_names_can_be_taken_away_where_no_computer_has_a_log(self):
        self.assertEqual(self.choice("kept"), {"label": "Application", "chosen": BROWSER,
                                               "value": BROWSER, "all": [ANY, BROWSER]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Told(Noted):
    """The text of a stretch in one application, and answers that do not come or come late."""

    STEPS = SEEN + """
    await linked({ since: at, until: at + 600, of: /*LAPTOP*/ });
    one(".then summary").click();
    seen.all = await settled();
    seen.browser = await pick("Firefox");
    seen.unnoted = await linked({ since: at - 3600, until: at - 3300, of: /*LAPTOP*/,
                                  app: "Firefox" });

    /* The list for the day before comes after another one was chosen. */
    await linked({});
    let release = null;
    late.front = new Promise(function (resolve) { release = resolve; });
    await onDay("2026-03-14");
    late.front = null;
    await onDay("2026-03-13");
    release();
    seen.newer = await settled();
    instead.front = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    seen.failed = (await onDay("2026-03-14"), await settled());
    """

    def then(self, step):
        return self.seen[step]["then"]

    def test_the_text_is_that_of_the_application_and_says_so(self):
        head, _, text = self.then("browser")["text"].partition("\n")
        self.assertEqual(head, "2026-03-13 20:00:00 -12:00 to 2026-03-13 20:09:59 -12:00, with "
                               "\u201cFirefox\u201d in front:")
        self.assertEqual(text, text_api.told(
            self.store, "acme", {}, AT, AT + 600, self.NOW, -720, [self.who["laptop"]],
            "Firefox")["text"])
        self.assertIn("budget of firefox", text)
        self.assertNotIn("budget of calc", text)
        self.assertNotIn("in front:", self.then("all")["text"].partition("\n")[0])

    def test_where_the_log_does_not_reach_the_text_is_not_called_unread(self):
        self.assertIsNone(self.then("unnoted")["text"])
        (line,) = self.then("unnoted")["says"]
        self.assertRegex(line, "^Nothing is noted of the windows of laptop from .* finds nothing ")

    def test_a_list_that_a_later_one_has_overtaken_is_dropped(self):
        self.assertEqual(self.choice("newer")["all"], [ANY, BROWSER, SHEET])

    def test_where_the_list_does_not_come_the_view_goes_on(self):
        self.assertEqual(self.seen["failed"]["trouble"], "")
        self.assertEqual(self.choice("failed")["all"], [ANY, BROWSER, SHEET])


if __name__ == "__main__":
    unittest.main()
