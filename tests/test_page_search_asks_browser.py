"""A question that is typed into the page's search, in a headless Chrome: what stands under the two
lists where nothing was found, how the words get into the field of the view Ask, and what becomes
of those that stood there.

The page is driven as in `tests/test_page_search_browser.py`, and the agent is held as in
`tests/test_page_ask_browser.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import tempfile
import unittest
from pathlib import Path

from jobos import accounts, files, paths
from jobos.server import asking
from jobos.server.front import Stretch
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_bars import DAY, clock
from tests.test_page_ask_browser import Played
from tests.test_page_browser import chrome
from tests.test_page_search_browser import WAITS, Searched, met
from tests.test_page_settings_browser import HOUR

QUESTION = "what did I do yesterday"
MARKED = "is <b>\"this\"</b> & 'that' <img src=x onerror=alert(1)> here?"
HEBREW = "מה עשיתי אתמול?"

ANSWERS = "Search finds words, not answers."
THE_DAY = f"{ANSWERS} What was done on a day stands in Work."
AGENT = {"role": "status", "says": [ANSWERS], "buttons": ["Ask your agent"], "commands": [],
         "links": []}
WORK = {"role": "status", "says": [THE_DAY], "buttons": [], "commands": [],
        "links": [["Work", "#job=acme&view=work"]]}


class Leads(Searched):
    """A computer whose recordings are all read, with one line on its screens and one in a call."""

    HAS = ("acme",)     # the jobs that a Hermes agent has

    BEGIN = Searched.BEGIN + """
    const room = byId("view-ask");
    const QUESTION = /*QUESTION*/;
    /* A stand-in for the clipboard, which no real one is written to. */
    const wrote = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) {
        wrote.push(text);
        return Promise.resolve();
      }
    } });
    function texts(holder, selector) {
      return Array.from(holder.querySelectorAll(selector)).map(function (one) {
        return one.textContent;
      });
    }
    /* What stands under the two lists, or null. */
    function line() {
      const block = one(".further");
      return block && block.getClientRects().length ? {
        role: block.getAttribute("role"), says: texts(block, "p:not(.command):not(.trouble)"),
        buttons: texts(block, "button"), commands: texts(block, "code"),
        links: Array.from(block.querySelectorAll("a")).map(function (link) {
          return [link.textContent, link.getAttribute("href")];
        })
      } : null;
    }
    /* Search for a text: what stands there then, and what the page asked the server for. */
    async function tried(text) {
      asked.splice(0);
      const found = await asks(text);
      return { line: line(), counts: [found.count, found.said.count],
               asked: asked.map(function (one) { return one[0]; }) };
    }
    /* What stands in the view Ask. */
    function asking() {
      const place = document.activeElement;
      return { text: byId("asked-about").value, stood: texts(room, ".stood p"),
               asked: texts(room, ".asked h2"), place: place.id || place.textContent };
    }
    /* A button takes no press within half a second after another one, and has the keyboard's place
       when it is pressed. */
    async function press(holder, label) {
      const button = Array.from(holder.querySelectorAll("button")).filter(function (one) {
        return one.textContent === label;
      })[0];
      await sleep(600);
      button.focus();
      await after(function () { button.click(); });
      return asking();
    }
    function toTheAgent() {
      return press(byId("view-search"), "Ask your agent");
    }
    async function askIt() {
      byId("asked-about").dispatchEvent(new KeyboardEvent("keydown",
        { key: "Enter", bubbles: true, cancelable: true }));
      await sleep(1600);
      return asking();
    }
    /* Have the answers to a request wait, by the last word of its address, until the function that
       this gives is called. */
    function held(name) {
      let release;
      late[name] = new Promise(function (resolve) { release = resolve; });
      return function () {
        late[name] = null;
        release();
        return rested();
      };
    }
    """

    @classmethod
    def words(cls):
        for minute in range(0, 60, 5):
            cls.read("laptop", f"08:{minute:02}", (0, ["Notes", "a budget stands here"]))

    @classmethod
    def said(cls):
        return [met(cls.who["laptop"], (DAY + 8 * HOUR, "them", "we talk of the pilot"))]

    @classmethod
    def load(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(files.patiently, tmp.cleanup)
        dirs = paths._under(Path(tmp.name))
        paths.prepare(dirs)
        files.write_json(dirs.config / "agents.json",
                         [{"home": tmp.name, "profile": None, "job": job} for job in cls.HAS])
        cls.instead(accounts, "hermes_command", lambda: ["hermes"])
        cls.service.asking = Played(cls.store, dirs)
        cls.addClassCleanup(cls.service.asking.end)
        super().load()

    @classmethod
    def given(cls):
        return {"QUESTION": QUESTION, "MARKED": MARKED, "HEBREW": HEBREW}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ToTheAgent(Leads):
    """An agent has the job."""

    TEXTS = {
        "a word": "nowhere", "two words": "not anywhere", "three words": "not anywhere either",
        "a mark": "nowhere?", "a mark alone": "not anywhere ?", "Chinese": "昨天我做了什么？",
        "Arabic": "أين؟", "on the screens": "a budget here", "in a call": "talk of the pilot"}

    BUDGET = 300_000

    STEPS = """
    seen.first = line();
    seen.tried = {};
    for (const [name, text] of Object.entries(/*TEXTS*/)) {
      seen.tried[name] = await tried(text);
    }
    seen.emptied = (await tried("")).line;

    await chosen("Ask");
    byId("asked-about").value = "  ";
    await chosen("Search");
    await tried(QUESTION);
    const entries = history.length;
    sent.splice(0);
    seen.opens = await toTheAgent();
    seen.sent = sent.length;
    seen.entries = history.length - entries;
    seen.address = location.hash;
    seen.keeps = JSON.stringify([location.href, history.state, document.title,
      Object.assign({}, sessionStorage), Object.assign({}, localStorage)]);
    byId("title").focus();
    asked.splice(0);
    await sleep(61000);
    seen.later = [asking().place, asked.some(function (one) { return one[0] === "questions"; })];
    asked.splice(0);
    await after(function () { history.back(); });
    seen.back = { line: line(), field: field().value,
                  asked: asked.filter(function (one) { return one[0] === "questions"; }).length };

    await chosen("Ask");
    seen.stays = asking();
    byId("asked-about").value = "half a question";
    await chosen("Search");
    await tried(/*MARKED*/);
    seen.marked = await toTheAgent();
    seen.returned = await press(room, "Put it back");
    await chosen("Search");
    await tried(/*HEBREW*/);
    seen.hebrew = await toTheAgent();
    await chosen("Search");
    seen.again = await toTheAgent();
    seen.markup = document.querySelectorAll("main b, #view-ask img, .further img").length;
    seen.unsent = sent.length;
    seen.pressed = Object.assign({ sent: sent }, await askIt());
    seen.emptied = [seen.emptied, await press(room, "Put it back")];
    await chosen("Search");
    await onDay("2026-03-14");
    await toTheAgent();
    seen.day = words();
    await chosen("Search");
    seen.day.when = when()[0];
    await job("globex");
    await chosen("Ask");
    seen.other = asking();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TEXTS": cls.TEXTS}

    def test_the_line_comes_where_nothing_was_found_and_the_words_read_like_a_question(self):
        self.assertIsNone(self.seen["first"])
        for name in ("three words", "a mark", "a mark alone", "Chinese", "Arabic"):
            with self.subTest(text=self.TEXTS[name]):
                self.assertEqual(self.seen["tried"][name]["line"], AGENT)

    def test_nothing_changes_for_other_words_and_where_a_place_was_found(self):
        for name in ("a word", "two words", "on the screens", "in a call"):
            with self.subTest(text=self.TEXTS[name]):
                self.assertIsNone(self.seen["tried"][name]["line"])
                self.assertNotIn("questions", self.seen["tried"][name]["asked"])
        self.assertIsNone(self.seen["emptied"][0], "the line goes with the question")
        self.assertEqual([count.partition(" ")[0] for name in ("on the screens", "in a call")
                          for count in self.seen["tried"][name]["counts"]],
                         ["“a”,", "No", "No", "“talk”,"], "one list has a place, the other none")

    def test_the_server_is_asked_for_the_agent_last_and_once(self):
        asked = self.seen["tried"]["three words"]["asked"]
        self.assertEqual((sorted(asked[:3]), asked[3:]),
                         (["said", "search", "text"], ["questions"]))

    def test_the_button_brings_the_words_into_the_field_and_sends_nothing(self):
        opens = self.seen["opens"]
        self.assertEqual(opens, {"text": QUESTION, "stood": [], "asked": [],
                                 "place": "asked-about"}, "blanks alone are no text to keep")
        self.assertEqual((self.seen["sent"], self.seen["unsent"]), (0, 0))

    def test_the_field_gets_the_keyboards_place_once(self):
        self.assertEqual(self.seen["later"], ["title", True], "the view asks every minute")

    def test_the_stretch_that_is_searched_stays_for_the_way_back(self):
        day = self.seen["day"]
        self.assertEqual((day["view"], day["when"]), ("ask", "One day"))
        self.assertEqual(int(day["until"]) - int(day["since"]), 24 * HOUR)

    def test_the_words_are_in_no_address_and_in_nothing_that_the_browser_keeps(self):
        self.assertEqual((self.seen["address"], self.seen["entries"]), ("#job=acme&view=ask", 1))
        self.assertIn("jobos-page-key", self.seen["keeps"])
        self.assertNotIn("yesterday", self.seen["keeps"])

    def test_the_way_back_leads_to_the_words_and_their_line(self):
        self.assertEqual(self.seen["back"], {"line": AGENT, "field": QUESTION, "asked": 1})
        self.assertEqual(self.seen["stays"], {"text": QUESTION, "stood": [], "asked": [],
                                              "place": "title"}, "nothing is handed over twice")

    def test_what_stood_in_the_field_makes_way_and_can_be_put_back(self):
        marked = self.seen["marked"]
        self.assertEqual((marked["text"], marked["stood"]),
                         (MARKED, ["In the field stood “half a question”."]))
        returned = self.seen["returned"]
        self.assertEqual((returned["text"], returned["stood"], returned["place"]),
                         ("half a question", [f"In the field stood “{MARKED}”."], "asked-about"))

    def test_words_that_stand_there_already_push_nothing_out(self):
        self.assertEqual(self.seen["again"], self.seen["hebrew"])
        self.assertEqual((self.seen["again"]["text"], self.seen["again"]["stood"]),
                         (HEBREW, ["In the field stood “half a question”."]))

    def test_words_are_text_wherever_they_stand(self):
        self.assertEqual(self.seen["markup"], 0)

    def test_the_person_asks_it_and_the_other_text_stays_to_be_put_back(self):
        pressed = self.seen["pressed"]
        self.assertEqual((pressed["sent"], pressed["text"], pressed["asked"], pressed["stood"]),
                         ([{"question": HEBREW}], "", [HEBREW],
                          ["In the field stood “half a question”."]))
        returned = self.seen["emptied"][1]
        self.assertEqual((returned["text"], returned["stood"]), ("half a question", []))

    def test_nothing_of_it_stays_with_another_job(self):
        other = self.seen["other"]
        self.assertEqual((other["text"], other["stood"]), ("", []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnItsWay(Leads):
    """The view Ask was left before the server had answered to a question."""

    STEPS = """
    await chosen("Ask");
    const answer = held("questions");
    byId("asked-about").value = "Who called?";
    await askIt();
    await chosen("Search");
    await answer();
    await tried(QUESTION);
    seen.opens = await toTheAgent();
    byId("asked-about").value = "Who called?";
    await sleep(1600);
    seen.typed = asking().text;
    await chosen("Search");
    hold = true;        /* no request gets an answer */
    await after(function () { one(".further button").click(); });
    await chosen("Timeline");
    hold = null;
    seen.left = await chosen("Ask").then(asking);
    """

    def test_a_question_that_the_server_has_is_not_offered_to_be_put_back(self):
        self.assertEqual(self.seen["opens"], {"text": QUESTION, "stood": [],
                                              "asked": ["Who called?"], "place": "asked-about"})

    def test_the_same_question_can_be_typed_again(self):
        self.assertEqual(self.seen["typed"], "Who called?")

    def test_a_view_that_was_left_meanwhile_opens_as_ever_and_has_the_words(self):
        left = self.seen["left"]
        self.assertEqual((left["text"], left["place"]), (QUESTION, "title"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ToTheDay(Leads):
    """No agent has the job."""

    HAS = ()
    SET = {"zone": NOBODYS_ZONE}

    STEPS = """
    seen.line = (await tried(QUESTION)).line;
    seen.colors = [".further p", ".further a"].map(function (part) {
      return getComputedStyle(one(part)).color;
    });
    await after(function () { one(".further button").click(); });
    seen.wrote = [wrote, one(".further button").textContent, byId("copied").textContent];
    await onDay("2026-03-13");
    seen.day = line();
    await after(function () { one(".further a").click(); });
    seen.work = [sight().current[0], words().date];
    await after(function () { history.back(); });
    seen.back = [field().value, words().since === undefined, line().links];
    instead.questions = [200, JSON.stringify({ questions: [], chats: false, forget: "",
      hindered: { says: "Another one has this job. Ask <b>there</b>.", does: "" } })];
    seen.another = (await tried(QUESTION)).line;
    """

    def test_the_line_names_the_work_and_how_an_agent_gets_the_job(self):
        self.assertEqual(self.seen["line"], {
            **WORK, "says": [THE_DAY, asking.SAYS["no_agent"][0]],
            "buttons": ["Copy the command"], "commands": ["jobos hermes install acme"]})
        self.assertEqual(self.seen["wrote"],
                         [["jobos hermes install acme"], "Copied", "The text is on the clipboard."])

    def test_the_link_has_the_color_of_the_words_around_it(self):
        """A browser's own blue is hardly to be read on a dark page."""
        words, link = self.seen["colors"]
        self.assertEqual(link, words)

    def test_the_link_leads_to_the_day_that_is_searched_and_back_to_the_search(self):
        [[label, address]] = self.seen["day"]["links"]
        self.assertEqual(label, "Work")
        self.assertTrue(address.startswith("#job=acme&view=work&date=2026-03-13&since="), address)
        self.assertEqual(self.seen["work"], ["Work", "2026-03-13"])
        self.assertEqual(self.seen["back"], [QUESTION, False, self.seen["day"]["links"]])

    def test_an_agent_that_cannot_be_asked_from_here_is_named_in_the_servers_words(self):
        self.assertEqual(self.seen["another"]["says"],
                         [THE_DAY, "Another one has this job. Ask <b>there</b>."])
        self.assertEqual((self.seen["another"]["buttons"], self.seen["another"]["commands"]),
                         ([], []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyReads(Leads):
    """A sign-in that only reads, for a job that an agent has."""

    READ_ONLY = True

    STEPS = """
    seen.tried = await tried(QUESTION);
    """

    def test_the_line_names_the_work_alone_and_nobody_is_asked_for(self):
        self.assertEqual(self.seen["tried"]["line"], WORK)
        self.assertNotIn("questions", self.seen["tried"]["asked"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Late(Leads):
    """Answers that are late, or that do not come."""

    STEPS = """
    seen.late = {};
    for (const name of ["search", "said", "text", "questions"]) {
      const comes = held(name);
      const before = await tried(QUESTION);
      await comes();
      seen.late[name] = [before.line, line()];
      seen.counts = Object.assign({ [name]: before.counts[0] }, seen.counts);
    }
    const reads = held("text");
    seen.word = (await tried("nowhere")).counts[0];
    await reads();
    let comes;
    seen.overtaken = {};
    for (const text of ["a budget here", "nowhere"]) {
      comes = held("questions");
      await tried(QUESTION);
      await tried(text);
      await comes();
      seen.overtaken[text] = line();
    }
    seen.back = {};
    for (const name of ["text", "questions"]) {
      comes = held(name);
      await tried(QUESTION);
      await chosen("Timeline");
      await comes();
      await chosen("Search");
      seen.back[name] = line();
    }
    instead.said = null;
    seen.failed = await tried(QUESTION);
    delete instead.said;
    instead.questions = null;
    seen.unknown = (await tried(QUESTION)).line;
    """

    def test_the_line_waits_for_every_answer(self):
        for name, stood in self.seen["late"].items():
            with self.subTest(request=name):
                self.assertEqual(stood, [None, AGENT])

    def test_a_question_is_not_answered_before_it_is_known_how_far_the_screens_are_read(self):
        nowhere = "No screen showed “what”, “did”, “I”, “do” and “yesterday” together."
        self.assertEqual(self.seen["counts"], {"search": "Looking.", "text": "Looking.",
                                               "said": nowhere, "questions": nowhere})
        self.assertEqual(self.seen["word"], "No screen showed “nowhere”.", "other words are")

    def test_an_answer_that_another_question_has_overtaken_writes_nothing(self):
        self.assertEqual(self.seen["overtaken"], {"a budget here": None, "nowhere": None})

    def test_what_was_waited_for_is_asked_for_again_when_the_view_is_chosen_again(self):
        self.assertEqual(self.seen["back"], {"text": AGENT, "questions": AGENT})

    def test_where_a_list_fails_nobody_knows_whether_there_is_a_place(self):
        self.assertIsNone(self.seen["failed"]["line"])
        self.assertNotIn("questions", self.seen["failed"]["asked"])

    def test_where_nobody_knows_of_the_agent_the_line_names_the_work(self):
        self.assertEqual(self.seen["unknown"], WORK)


class Reading(Leads):
    """Recordings wait of which no picture is read, as they do on a slow computer on every day, and
    the view stays in sight while the server reads on. The question was typed into this page before,
    so it is a place itself."""

    BUDGET = 900_000

    BEGIN = Leads.BEGIN + """
    /* The parts of the view into which something was put or out of which something was taken. */
    const changed = new Set();
    new MutationObserver(function (all) {
      all.forEach(function (one) {
        const part = one.target.closest(".further, .count, .places, .read");
        changed.add(part ? part.className : one.target.className);
      });
    }).observe(byId("view-search"), { childList: true, subtree: true });
    /* What the server is asked for in the next minute, what stands there after it, what of it has
       changed, and whether the keyboard's place is where it was. */
    async function minute() {
      const place = document.activeElement;
      requests.splice(0);
      changed.clear();
      await sleep(61000);
      const found = stands();
      return { line: line(), count: found.count, places: found.places.length, read: found.read,
               changed: Array.from(changed).sort(), placed: placed(),
               watched: watching[0].seen.size,
               stays: place.isConnected && document.activeElement === place,
               asked: found.requests.map(function (one) {
                 return one.split("?")[0].split("/").pop();
               }).filter(function (name) { return name !== "tasks" && name !== "clients"; }) };
    }
    async function happens(what, at) {
      const answer = await real.call(window, "/v1/owner/happens", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ what: what, at: at })
      });
      if (!answer.ok) {
        throw new Error(what + " did not happen: " + await answer.text());
      }
    }
    """

    @classmethod
    def words(cls):
        cls.itself("08:00")
        for minute in range(5, 55, 5):
            cls.read("laptop", f"08:{minute:02}", (0, ["Notes", "a budget stands here"]))

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/happens":
            asked = handler._json()
            getattr(cls, asked["what"])(asked["at"])
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def comes(cls, at):
        """Another recording of five minutes comes, and waits."""
        hour, minute = map(int, at.split(":"))
        cls.recorded("laptop", at, f"{hour:02}:{minute + 5:02}")

    @classmethod
    def itself(cls, at):
        """A recording is read that shows the question in the field of this page."""
        begins = DAY + clock(at)
        cls.read("laptop", at, (0, ["Search", QUESTION]))
        cls.store.front.take(cls.who["laptop"], [Stretch(begins, begins + 300, [
            (begins, "firefox", "Firefox", "JobOS: Acme Ltd, Search")])])

    @classmethod
    def in_part(cls, at):
        cls.read("laptop", at, (0, ["Notes", "another one"]), (60, WAITS))

    @classmethod
    def other(cls, at):
        cls.read("laptop", at, (0, ["Notes", "nothing of it"]))

    @classmethod
    def plan(cls, at):
        cls.read("laptop", at, (0, ["Notes", "who wrote the plan"]))

    @classmethod
    def pilot(cls, at):
        cls.read("laptop", at, (0, ["Notes", "where was the pilot"]))


PLAN = "“who”, “wrote”, “the” and “plan” together."


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhileSomeWait(Reading):
    """The line and what stands above it, over the minutes in which nothing is found."""

    STEPS = """
    await happens("comes", "09:00");
    seen.word = await tried("nowhere");
    seen.words = await minute();
    await tried("a budget here");
    seen.there = await minute();
    seen.first = await tried("who wrote the plan");
    seen.read = stands().read;
    one(".further button").focus();
    seen.still = await minute();
    await happens("in_part", "08:55");
    seen.other = await minute();
    instead.text = null;
    seen.silent = await minute();
    delete instead.text;
    await happens("other", "09:00");
    seen.all = await minute();
    seen.after = await minute();
    """

    def test_the_line_comes_with_the_first_answers_though_recordings_wait(self):
        first = self.seen["first"]
        self.assertEqual(first["line"], AGENT)
        self.assertEqual((sorted(first["asked"][:3]), first["asked"][3:]),
                         (["said", "search", "text"], ["questions"]))

    def test_nothing_says_that_the_answer_is_final_while_recordings_wait(self):
        self.assertEqual(self.seen["first"]["counts"][0],
                         f"No screen that was read so far showed {PLAN}")
        self.assertIn("but for 2 recordings that wait.", self.seen["read"][0])
        self.assertEqual(self.seen["other"]["count"], self.seen["first"]["counts"][0])
        self.assertIn("but for 1 recording that waits and 1 that is read in part.",
                      self.seen["other"]["read"][0])

    def test_once_none_waits_the_answer_is(self):
        self.assertEqual(self.seen["all"]["count"], f"No screen showed {PLAN}")
        self.assertEqual((self.seen["after"]["asked"], self.seen["after"]["changed"]), ([], []),
                         "and nobody looks again")

    def test_the_page_looks_every_minute_and_searches_again_where_more_is_read(self):
        self.assertEqual([self.seen[step]["asked"] for step in ("still", "other", "all")],
                         [["text"], ["text", "search"], ["text", "search"]])

    def test_the_line_and_the_keyboards_place_on_its_button_stay_over_these_minutes(self):
        for step, changed in (("still", []), ("other", ["read"]), ("silent", []),
                              ("all", ["count", "read"])):
            with self.subTest(step=step):
                self.assertEqual((self.seen[step]["line"], self.seen[step]["stays"],
                                  self.seen[step]["changed"]), (AGENT, True, changed))

    def test_other_words_and_an_answer_with_a_place_stay_as_they_are(self):
        self.assertEqual((self.seen["word"]["counts"][0], self.seen["word"]["line"]),
                         ("No screen showed “nowhere”.", None))
        for step in ("words", "there"):
            with self.subTest(step=step):
                self.assertEqual((self.seen[step]["asked"], self.seen[step]["changed"]), ([], []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ReadMeanwhile(Reading):
    """Places that come because their recordings are read while the answer stands there."""

    STEPS = """
    await happens("comes", "09:00");
    await tried("who wrote the plan");
    one(".further button").focus();
    instead.search = null;
    await happens("plan", "09:00");
    seen.fails = await minute();
    delete instead.search;
    seen.comes = await minute();
    seen.after = await minute();

    /* The one that comes is this page itself. */
    await happens("comes", "09:05");
    seen.itself = await tried(QUESTION);
    one(".further button").focus();
    await happens("itself", "09:05");
    seen.twice = await minute();
    await happens("comes", "09:10");
    await tried(QUESTION);
    every(".place")[1].focus();
    await happens("itself", "09:10");
    seen.longer = await minute();
    instead.search = [200, JSON.stringify({ places: [], next: null })];
    await happens("comes", "09:15");
    seen.gone = await minute();
    delete instead.search;

    /* The answer about the agent comes after the place. */
    await happens("comes", "09:20");
    const agent = held("questions");
    await tried("where was the pilot");
    await happens("pilot", "09:20");
    seen.pilot = await minute();
    await agent();
    seen.late = line();

    /* Another question is asked while the words are looked for once more. */
    await tried("who called from the north");
    await happens("other", "09:15");
    let release;
    late.search = new Promise(function (resolve) { release = resolve; });
    await sleep(61000);
    late.search = null;
    await tried("a budget here");
    release();
    seen.overtaken = await rested();
    """

    def test_the_place_comes_and_the_line_goes_though_another_recording_waits(self):
        comes = self.seen["comes"]
        self.assertEqual((comes["count"], comes["places"], comes["line"]),
                         ("“who”, “wrote”, “the” and “plan” stood on the screen together once.", 1,
                          None))
        self.assertIn("but for 1 recording that waits.", comes["read"][0])
        self.assertEqual((self.seen["after"]["asked"], self.seen["after"]["changed"]), ([], []))

    def test_the_keyboards_place_goes_from_the_button_to_the_place(self):
        self.assertEqual(self.seen["comes"]["placed"], 0)

    def test_where_the_words_cannot_be_looked_for_all_stays_until_the_next_minute(self):
        fails = self.seen["fails"]
        self.assertEqual((fails["asked"], fails["changed"], fails["stays"], fails["line"]),
                         (["text", "search"], [], True, AGENT))

    def test_a_place_that_is_this_page_leaves_the_line_and_its_button_alone(self):
        self.assertEqual((self.seen["itself"]["line"],
                          self.seen["itself"]["counts"][0].rpartition("”")[2]),
                         (AGENT, " stood on the screen together once."))
        twice = self.seen["twice"]
        self.assertEqual((twice["places"], twice["line"], twice["stays"]), (2, AGENT, True))
        self.assertNotIn("further", twice["changed"])
        self.assertEqual(twice["watched"], 2, "no picture is asked for a place that is gone")

    def test_the_keyboards_place_is_not_lost_with_a_place_that_is_written_anew(self):
        self.assertEqual((self.seen["longer"]["places"], self.seen["longer"]["placed"]), (2, 0),
                         "the place of 9:05 goes on at 9:10")
        self.assertEqual((self.seen["gone"]["places"], self.seen["gone"]["placed"]), (0, "field"))

    def test_an_answer_about_the_agent_that_comes_after_a_place_writes_no_line(self):
        self.assertEqual((self.seen["pilot"]["places"], self.seen["late"]), (1, None))

    def test_another_question_keeps_its_own_places(self):
        overtaken = self.seen["overtaken"]
        self.assertEqual((len(overtaken["places"]), overtaken["count"]),
                         (1, "“a”, “budget” and “here” stood on the screen together once."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NothingReads(Leads):
    """The recordings wait, and the server lacks what it would read them with."""

    LACKS = "No text recognition is installed."

    STEPS = """
    seen.tried = await tried(QUESTION);
    asked.splice(0);
    await sleep(61000);
    seen.asked = asked.map(function (one) { return one[0]; });
    instead.text = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    seen.refused = await tried(QUESTION);
    """

    @classmethod
    def words(cls):
        """No recording is read."""

    def test_nothing_is_waited_for_that_does_not_come(self):
        tried = self.seen["tried"]
        self.assertEqual(tried["line"], AGENT)
        self.assertEqual(tried["counts"][0],
                         "No screen showed “what”, “did”, “I”, “do” and “yesterday” together.")
        self.assertNotIn("text", self.seen["asked"])
        self.assertIn("tasks", self.seen["asked"], "a minute has passed")

    def test_a_server_that_cannot_say_how_far_it_is_holds_nothing_up(self):
        self.assertEqual(self.seen["refused"]["line"], AGENT)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Itself(Leads):
    """The question was typed into this page before, and the screen was recorded then."""

    STEPS = """
    seen.itself = await tried(QUESTION);
    seen.elsewhere = await tried("who wrote the plan");
    """

    @classmethod
    def words(cls):
        super().words()
        at = DAY + 9 * HOUR
        cls.recorded("laptop", "09:00", "09:05")
        cls.read("laptop", "09:00", (0, ["Search", QUESTION, "who wrote the plan"]),
                 (120, ["Mail", "who wrote the plan"]))
        cls.store.front.take(cls.who["laptop"], [Stretch(at, at + 300, [
            (at, "firefox", "Firefox", "JobOS: Acme Ltd, Search"),
            (at + 120, "mail", "Mail", "")])])

    def test_a_place_that_is_this_page_is_no_answer(self):
        self.assertEqual(self.seen["itself"]["counts"][0].rpartition("”")[2],
                         " stood on the screen together once.")
        self.assertEqual(self.seen["itself"]["line"], AGENT)

    def test_a_place_beside_it_is_one(self):
        self.assertIsNone(self.seen["elsewhere"]["line"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Telephone(Leads):
    """A window as wide as a telephone, and words without a place at which a line can break."""

    STEPS = """
    document.documentElement.style.width = "390px";
    function wide(holder) {
      return Array.from(holder.querySelectorAll("*")).filter(function (one) {
        return one.getBoundingClientRect().right > 390;
      }).map(function (one) { return one.localName + "." + one.className; });
    }
    const long = "w".repeat(300) + "?";
    await tried(long);
    seen.read = stands().read[0];
    seen.above = [every(".found")[1], one(".further")].map(function (part) {
      return part.getBoundingClientRect();
    }).map(function (box) { return [box.top, box.bottom]; });
    const button = one(".further button");
    button.focus();
    seen.button = [document.activeElement === button, button.getBoundingClientRect().height,
      Boolean(field().compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING)];
    seen.search = wide(byId("view-search"));
    await toTheAgent();
    await chosen("Search");
    await tried(QUESTION);
    await toTheAgent();
    seen.stood = texts(room, ".stood p").length;
    seen.ask = wide(room);
    instead.questions = [200, JSON.stringify({ questions: [], chats: false, forget: "",
      hindered: { says: "It has no agent:", does: "jobos hermes install " + "x".repeat(300) } })];
    await chosen("Search");
    await tried(QUESTION);
    seen.command = [texts(one(".further"), "code").length, wide(one(".further"))];
    """

    @classmethod
    def words(cls):
        """The last recording waits."""
        for minute in range(0, 55, 5):
            cls.read("laptop", f"08:{minute:02}", (0, ["Notes", "a budget stands here"]))

    def test_nothing_is_wider_than_the_window(self):
        self.assertEqual((self.seen["search"], self.seen["ask"], self.seen["command"]),
                         ([], [], [1, []]))
        self.assertEqual(self.seen["stood"], 1)

    def test_the_line_stands_below_all_that_is_said_of_the_two_lists(self):
        self.assertIn("but for 1 recording that waits.", self.seen["read"])
        (_, ends), (begins, _) = self.seen["above"]
        self.assertGreater(begins, ends)

    def test_the_keyboard_and_a_finger_reach_the_button(self):
        reached, height, behind = self.seen["button"]
        self.assertTrue(reached and behind)
        self.assertGreaterEqual(height, 40)


if __name__ == "__main__":
    unittest.main()
