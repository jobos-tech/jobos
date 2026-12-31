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
from tests.test_page2_bars import DAY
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
      const before = (await tried(QUESTION)).line;
      await comes();
      seen.late[name] = [before, line()];
    }
    let comes = held("questions");
    await tried(QUESTION);
    await tried("a budget here");
    await comes();
    seen.overtaken = line();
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

    def test_an_answer_that_another_question_has_overtaken_writes_nothing(self):
        self.assertIsNone(self.seen["overtaken"])

    def test_what_was_waited_for_is_asked_for_again_when_the_view_is_chosen_again(self):
        self.assertEqual(self.seen["back"], {"text": AGENT, "questions": AGENT})

    def test_where_a_list_fails_nobody_knows_whether_there_is_a_place(self):
        self.assertIsNone(self.seen["failed"]["line"])
        self.assertNotIn("questions", self.seen["failed"]["asked"])

    def test_where_nobody_knows_of_the_agent_the_line_names_the_work(self):
        self.assertEqual(self.seen["unknown"], WORK)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unread(Leads):
    """The last recording waits to be read, and the view stays in sight."""

    BUDGET = 500_000

    STEPS = """
    /* What the server is asked for in the next minute, and the line that stands there then. */
    async function minute() {
      asked.splice(0);
      await sleep(61000);
      return { line: line(), places: stands().count,
               asked: asked.map(function (one) { return one[0]; }).filter(function (name) {
                 return name !== "tasks" && name !== "clients";
               }) };
    }
    async function happens(what) {
      const answer = await real.call(window, "/v1/owner/happens", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ what: what })
      });
      if (!answer.ok) {
        throw new Error(what + " did not happen: " + await answer.text());
      }
    }
    seen.others = {};
    for (const text of ["nowhere", "a budget here"]) {
      await tried(text);
      seen.others[text] = (await minute()).asked;
    }
    seen.waits = await tried(QUESTION);
    seen.still = await minute();
    await happens("reads_in_part");
    seen.comes = await minute();
    seen.stays = await minute();
    await happens("records_on");
    seen.anew = await tried("who wrote the plan");
    await happens("reads_the_plan");
    seen.found = await minute();
    await happens("records_more");
    await tried(QUESTION);
    const comes = held("text");
    await sleep(61000);
    await happens("reads_more");
    field().value = "a budget here";
    enter();
    await comes();
    await sleep(1000);
    seen.overtaken = stands();
    """

    @classmethod
    def words(cls):
        """The question was typed into this page before, so it is a place itself."""
        at = DAY + 8 * HOUR
        cls.read("laptop", "08:00", (0, ["Search", QUESTION]))
        cls.store.front.take(cls.who["laptop"], [Stretch(at, at + 300, [
            (at, "firefox", "Firefox", "JobOS: Acme Ltd, Search")])])
        for minute in range(5, 55, 5):
            cls.read("laptop", f"08:{minute:02}", (0, ["Notes", "a budget stands here"]))

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/happens":
            getattr(cls, handler._json()["what"])()
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def reads_in_part(cls):
        cls.read("laptop", "08:55", (0, ["Notes", "another one"]), (60, WAITS))

    @classmethod
    def records_on(cls):
        cls.recorded("laptop", "09:00", "09:05")

    @classmethod
    def reads_the_plan(cls):
        cls.read("laptop", "09:00", (0, ["Notes", "who wrote the plan"]))

    @classmethod
    def records_more(cls):
        cls.recorded("laptop", "09:05", "09:10")

    @classmethod
    def reads_more(cls):
        cls.read("laptop", "09:05", (0, ["Notes", "nothing new"]))

    def test_the_line_waits_while_no_picture_of_a_recording_is_read(self):
        for step in ("waits", "anew"):
            with self.subTest(step=step):
                self.assertIsNone(self.seen[step]["line"])
                self.assertNotIn("questions", self.seen[step]["asked"])

    def test_the_page_looks_every_minute_how_far_the_reading_is_and_no_further(self):
        self.assertEqual((self.seen["still"]["asked"], self.seen["still"]["line"]),
                         (["text"], None))

    def test_the_line_comes_by_itself_once_some_of_each_recording_is_read(self):
        self.assertEqual(self.seen["comes"]["line"], AGENT)
        self.assertEqual(self.seen["comes"]["asked"], ["text", "search", "text", "questions"],
                         "the words can stand in what was read meanwhile")
        self.assertEqual(self.seen["comes"]["places"].rpartition("”")[2],
                         " stood on the screen together once.", "this page itself, and not twice")
        self.assertEqual((self.seen["stays"]["line"], self.seen["stays"]["asked"]), (AGENT, []))

    def test_where_the_words_were_read_meanwhile_the_place_comes_and_no_line(self):
        self.assertEqual(self.seen["found"]["places"].rpartition("”")[2],
                         " stood on the screen together once.")
        self.assertIsNone(self.seen["found"]["line"])

    def test_a_question_that_comes_meanwhile_is_not_looked_for_twice(self):
        overtaken = self.seen["overtaken"]
        self.assertEqual((len(overtaken["places"]), overtaken["count"].rpartition("”")[2]),
                         (1, " stood on the screen together once."))

    def test_nothing_is_asked_again_for_other_words_and_where_there_is_a_place(self):
        self.assertEqual(self.seen["others"], {"nowhere": [], "a budget here": []})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NothingReads(Leads):
    """The recordings wait, and the server lacks what it would read them with."""

    LACKS = "No text recognition is installed."

    STEPS = """
    seen.tried = await tried(QUESTION);
    instead.text = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    seen.refused = await tried(QUESTION);
    """

    @classmethod
    def words(cls):
        """No recording is read."""

    def test_nothing_is_waited_for_that_does_not_come(self):
        self.assertEqual(self.seen["tried"]["line"], AGENT)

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
    const button = one(".further button");
    button.focus();
    seen.button = [document.activeElement === button, button.getBoundingClientRect().height,
      Boolean(field().compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING)];
    seen.search = wide(one(".further"));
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

    def test_nothing_is_wider_than_the_window(self):
        self.assertEqual((self.seen["search"], self.seen["ask"], self.seen["command"]),
                         ([], [], [1, []]))
        self.assertEqual(self.seen["stood"], 1)

    def test_the_keyboard_and_a_finger_reach_the_button(self):
        reached, height, behind = self.seen["button"]
        self.assertTrue(reached and behind)
        self.assertGreaterEqual(height, 40)


if __name__ == "__main__":
    unittest.main()
