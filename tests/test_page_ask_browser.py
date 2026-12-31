"""The view Ask of the server's page, in a headless Chrome: a question and its answer, what becomes
of an answer that a model wrote, and what stands there where nothing can be asked.

The questions are held by `jobos.server.asking` as in a server that runs. In the place of the agent
the steps say what it answers and when. The page is driven as in
`tests/test_page_computers_browser.py`. The clock of the job is twelve hours behind the one of the
browser, so a moment that was read by the wrong one is seen.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, files, paths
from jobos.hermes_plugin import section
from jobos.server import asking
from tests.test_page2_bars import DAY
from tests.test_page_browser import chrome
from tests.test_page_computers_browser import Paired
from tests.test_page_files import read
from tests.test_page_settings_browser import HOUR

LINK = "[20:17](jobos:2026-03-13T20:17)"
AT = DAY + 8 * HOUR + 17 * 60       # the same moment, of which the browser says 8:17 on the 14th

ANSWER = f"""You had **one call** and wrote `pilot.txt`.
It was short.

- **{LINK}**: the pilot
- {LINK} and [20:20](jobos:2026-03-13T20:21)
  - further in
1. first
2. second

# A heading | a | table
<b>bold</b> <img src=x onerror=alert(1)> [here](https://example.com/a) **open `open

7) seventh

```
**code** {LINK}

  <i>stays</i>
```
[25:17](jobos:2026-03-14T25:17) [10:17](jobos:2026-02-31T10:17) [now](jobos:2026-03-13T20:17)
[20:17:05](jobos:2026-03-13T20:17) [20:17:05](jobos:2026-03-13T20:17:06)"""


class Played(asking.Asking):
    """The questions of a server whose agent answers what a test gives it."""

    def __init__(self, store, dirs):
        super().__init__(store, dirs)
        self.given, self.outcome = threading.Event(), None

    def _answered(self, job, chat, one):
        while not self.given.wait(0.01):
            if one.stop.is_set():
                return asking.STOPPED, "", asking.STOPPED
        self.given.clear()
        chat.session = "s-1"
        return self.outcome

    def answers(self, *outcome):
        """End the question that is under way with this outcome."""
        [one] = [one for asked in self._asked.values() for one in asked if one.is_under_way()]
        self.outcome = outcome
        self.given.set()
        one.thread.join()


class Asks(Paired):
    """A page on which questions can be asked of `acme`, whose agent is a Hermes."""

    HAS = ("acme",)

    BEGIN = Paired.BEGIN + """
    const room = byId("view-ask");
    function field() {
      return byId("asked-about");
    }
    function visible(selector) {
      return Array.from(room.querySelectorAll(selector)).filter(function (one) {
        return one.getClientRects().length > 0;
      }).map(function (one) { return one.textContent; });
    }
    function button(label) {
      return Array.from(room.querySelectorAll("button")).filter(function (one) {
        return one.textContent === label && one.getClientRects().length > 0;
      })[0];
    }
    /* What stands in the view. */
    function asking() {
      const place = document.activeElement;
      return {
        label: room.querySelector("label").textContent, off: field().disabled,
        text: field().value, first: visible(".first button"), trouble: visible(".trouble"),
        hindered: visible(".hindered > p:not(.command), .hindered code"),
        keeps: visible(".keeps > p:not(.command), .keeps code"),
        asked: Array.from(room.querySelectorAll(".asked > li")).map(function (one) {
          return { question: one.querySelector("h2").textContent,
                   at: one.querySelector(".hint").textContent,
                   comes: texts(one, "div > p:not(.command):not(.controls), .command code")
                     .filter(Boolean),
                   stop: one.contains(button("Stop")) };
        }),
        place: place.id || place.textContent, aloud: byId("copied").textContent
      };
    }
    /* A key as the browser gives it to a field. */
    function enter(more) {
      field().dispatchEvent(new KeyboardEvent("keydown",
        Object.assign({ key: "Enter", bubbles: true, cancelable: true }, more)));
    }
    /* The page takes no second press within half a second, and it asks the server every second. */
    async function later(act) {
      await act();
      await sleep(1600);
      return asking();
    }
    """

    @classmethod
    def load(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(files.patiently, tmp.cleanup)
        dirs = paths._under(Path(tmp.name))
        paths.prepare(dirs)
        files.write_json(dirs.config / "agents.json",
                         [{"home": tmp.name, "profile": None, "job": job} for job in cls.HAS])
        cls.instead(accounts, "hermes_command", lambda: ["hermes"])
        cls.instead(cls.store, "clock", lambda: cls.NOW)
        cls.service.asking = cls.asking = Played(cls.store, dirs)
        cls.addClassCleanup(cls.asking.end)
        cls.before()
        super().load()

    @classmethod
    def before(cls):
        """What was asked before the page is opened."""

    @classmethod
    def answers(cls):
        cls.asking.answers(asking.ANSWERED, ANSWER, "")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Asked(Asks):
    """From the first question on, with the keyboard and with the mouse."""

    BUDGET = 150000

    STEPS = """
    await begun();
    seen.place = (await chosen("Ask")).place;
    seen.opens = asking();
    button("What did I do in the last hour?").focus();
    seen.first = await later(function () { document.activeElement.click(); });
    function stands() {
      return [button("Stop").getBoundingClientRect().top, visible(".comes .hint").length];
    }
    seen.stands = [stands()];
    await happens("reads");
    await later(function () { });
    seen.stands.push(stands());
    field().value = "And before that?";
    seen.busy = await later(function () { enter(); });
    seen.sent = sent.length;
    await happens("answers");
    seen.answered = await later(function () { });
    const answer = room.querySelector(".answer");
    answer.firstChild.marked = true;
    seen.parts = Array.from(answer.children).map(function (one) {
      return [one.localName, one.textContent, one.start || 0, one.dir];
    });
    seen.links = Array.from(answer.querySelectorAll("a")).map(function (one) {
      return [one.textContent, one.getAttribute("href"), Boolean(one.title)];
    });
    seen.bold = texts(answer, "strong");
    seen.code = texts(answer, "code");
    seen.deeper = texts(answer, ".deeper");
    seen.markup = answer.querySelectorAll("b, i, img, h1, h2, table").length;
    seen.composing = await later(function () { enter({ isComposing: true }); });
    seen.second = await later(function () { enter(); });
    seen.stays = Boolean(answer.isConnected && answer.firstChild.marked);
    button("Stop").focus();
    await later(function () { button("Stop").click(); });
    await happens("ends");
    seen.stopped = await later(function () { });
    field().value = "What fails?";
    await later(function () { button("Ask").click(); });
    await happens("fails");
    seen.fails = await later(function () { });
    await later(function () { room.querySelector(".comes button").click(); });
    seen.wrote = wrote.slice();
    field().value = "half a question";
    await chosen("Timeline");
    await chosen("Ask");
    seen.back = asking();
    await after(function () { room.querySelector(".answer a").click(); });
    seen.moment = [byId("moment").textContent].concat(["at", "client"].map(function (word) {
      return new URLSearchParams(location.hash.slice(1)).get(word);
    }));
    await chosen("Ask");
    await happens("elsewhere");
    await sleep(60000);
    seen.elsewhere = asking().asked[0].question;
    await command({ zone: "UTC" });
    await chosen("Timeline");
    await after(function () { handed.timeline().renew(); });
    await chosen("Ask");
    seen.moved = room.querySelector(".asked > li:last-child a").getAttribute("href");
    await job("globex");
    seen.other = await chosen("Ask").then(asking);
    """

    @classmethod
    def records(cls):
        super().records()
        # A computer whose bar stands above the one of the laptop, and that recorded an hour later.
        cls.paired("desk", "desk", "808080")
        cls.recorded("desk", "09:00", "10:00")

    @classmethod
    def reads(cls):
        cls.store.reads.leave("acme", "Hermes", "said", DAY + 22 * HOUR + 120, DAY + 22.5 * HOUR,
                              None)
        cls.store.reads.write()

    @classmethod
    def fails(cls):
        cls.asking.answers(asking.FAILED, "", "nothing")

    @classmethod
    def elsewhere(cls):
        """A question of another tab, with its answer."""
        cls.asking.begin("acme", "Who called?")
        cls.answers()

    @classmethod
    def ends(cls):
        """What was stopped has ended. The time of the page does not wait for that by itself."""
        for one in cls.asking._asked["acme"]:
            one.thread.join()

    def test_the_view_has_a_field_for_the_job_and_questions_to_press(self):
        opens = self.seen["opens"]
        self.assertEqual(self.seen["place"], "title", "as in every view")
        self.assertEqual((opens["label"], opens["off"], opens["asked"], opens["hindered"]),
                         ("Ask about Acme Ltd", False, [], []))
        self.assertEqual(opens["first"], ["What did I do in the last hour?",
                                          "What was said in my last call?",
                                          "Who waits for an answer of mine?"])

    def test_a_question_that_is_pressed_is_asked_and_the_field_has_the_keyboard(self):
        first = self.seen["first"]
        [asked] = first["asked"]
        self.assertEqual((asked["question"], asked["comes"], asked["stop"]),
                         ("What did I do in the last hour?", ["Your agent is looking ..."], True))
        self.assertRegex(asked["at"], r"^Asked at (12:30|00:30|0:30)")
        self.assertEqual((first["first"], first["place"]), ([], "asked-about"))

    def test_it_says_what_the_agent_has_read_by_the_clock_of_the_job(self):
        [asked] = self.seen["busy"]["asked"]
        self.assertRegex(asked["comes"][1],
                         r"^Read so far: what was said in the meeting of .*10:02")

    def test_the_button_stays_in_its_place_when_that_comes(self):
        """The line comes after some seconds, and a click on Stop would miss it."""
        (before, none), (after, line) = self.seen["stands"]
        self.assertEqual((none, line, after), (0, 1, before))

    def test_a_second_question_waits_in_the_field(self):
        busy = self.seen["busy"]
        self.assertEqual((busy["text"], len(busy["asked"])), ("And before that?", 1))
        self.assertEqual(self.seen["sent"], 1, "the server is not asked for what it would refuse")
        self.assertEqual(busy["trouble"], ["Your agent is at the question before this one. "
                                           "Wait for its answer, or stop it."])
        second = self.seen["second"]
        self.assertEqual([one["question"] for one in second["asked"]],
                         ["And before that?", "What did I do in the last hour?"], "newest first")
        self.assertEqual((second["text"], second["trouble"]), ("", []))

    def test_an_input_method_takes_enter_for_itself(self):
        self.assertEqual(len(self.seen["composing"]["asked"]), 1)

    def test_the_answer_is_paragraphs_lists_bold_words_and_code(self):
        self.assertEqual(self.seen["parts"], [
            ["p", "You had one call and wrote pilot.txt.\nIt was short.", 0, "auto"],
            ["ul", "20:17: the pilot" "20:17 and 20:20" "further in", 0, "auto"],
            ["ol", "firstsecond", 1, "auto"],
            ["p", "# A heading | a | table\n<b>bold</b> <img src=x onerror=alert(1)> "
                  "[here](https://example.com/a) **open `open", 0, "auto"],
            ["ol", "seventh", 7, "auto"],
            ["pre", f"**code** {LINK}\n\n  <i>stays</i>", 0, "auto"],
            ["p", "[25:17](jobos:2026-03-14T25:17) [10:17](jobos:2026-02-31T10:17) now\n"
                  "20:17:05 20:17:05", 0, "auto"]])
        self.assertEqual(self.seen["bold"], ["one call", "20:17"])
        self.assertEqual(self.seen["code"], ["pilot.txt", f"**code** {LINK}\n\n  <i>stays</i>"])
        self.assertEqual(self.seen["deeper"], ["further in"])
        self.assertEqual(self.seen["markup"], 0)

    def test_a_moment_is_a_link_to_the_timeline_and_nothing_else_is_one(self):
        self.assertEqual(self.seen["links"], [
            [text, f"#job=acme&view=timeline&at={at}", True]
            for text, at in (("20:17", AT), ("20:17", AT), ("now", AT), ("20:17:05", AT + 5))])

    def test_the_link_leads_to_that_moment_on_the_computer_that_recorded_it(self):
        moment, at, client = self.seen["moment"]
        self.assertRegex(moment, r"^laptop, .*(20:17|8:17)")
        self.assertEqual((at, client), (str(AT), self.who["laptop"]))

    def test_what_has_been_answered_is_not_written_anew(self):
        self.assertTrue(self.seen["stays"], "what is selected in it stays selected")

    def test_a_screen_reader_hears_of_the_answer(self):
        self.assertEqual(self.seen["first"]["aloud"], "Your agent is looking.")
        self.assertEqual(self.seen["answered"]["aloud"], "Your agent has answered.")

    def test_stop_ends_it_and_the_keyboard_goes_to_the_field(self):
        stopped = self.seen["stopped"]
        self.assertEqual((stopped["asked"][0]["comes"], stopped["asked"][0]["stop"]),
                         (["You stopped this question."], False))
        self.assertEqual(stopped["place"], "asked-about")

    def test_a_question_without_an_answer_says_what_to_do_and_copies_the_command(self):
        said = asking.SAYS["nothing"][0]
        self.assertEqual(self.seen["fails"]["asked"][0]["comes"], [said, "hermes -p default chat"])
        self.assertEqual(self.seen["wrote"], ["hermes -p default chat"])

    def test_the_way_to_delete_the_chat_stands_there_once_there_is_one(self):
        self.assertEqual(self.seen["first"]["keeps"], [])
        self.assertEqual(self.seen["answered"]["keeps"], [
            "This deletes the chat in Hermes:", "hermes -p default sessions delete s-1"])

    def test_the_questions_and_the_words_in_the_field_are_there_when_the_view_comes_back(self):
        back = self.seen["back"]
        self.assertEqual([one["question"] for one in back["asked"]],
                         ["What fails?", "And before that?", "What did I do in the last hour?"])
        self.assertEqual(back["text"], "half a question")

    def test_a_question_of_another_tab_comes_in_with_the_minute(self):
        self.assertEqual(self.seen["elsewhere"], "Who called?")

    def test_a_moment_is_read_by_the_clock_that_the_job_has_now(self):
        self.assertTrue(self.seen["moved"].endswith(f"&at={AT - 12 * HOUR}"), self.seen["moved"])

    def test_another_job_has_its_own_questions_and_says_that_no_agent_has_it(self):
        other = self.seen["other"]
        self.assertEqual((other["label"], other["asked"], other["text"], other["off"]),
                         ("Ask about globex", [], "", True))
        self.assertEqual(other["hindered"], [
            asking.SAYS["second_job"][0].replace("JOB", "globex"),
            "jobos hermes install globex --profile globex"], "the agent works for acme")
        self.assertEqual(other["first"], [])

    def test_the_form_of_a_moment_is_the_one_that_the_agent_is_told_of(self):
        [form] = re.findall(r"const MOMENT_OF = /(.*?)/;", read("answer.js"))
        [example] = re.findall(r"\[[^\]]*\]\(jobos:[^)]*\)", section.PAGE)
        self.assertIsNotNone(re.fullmatch(form, example))


def link(words, at=AT, *behind):
    """A piece of a line that is a link with these words, and what stands behind it."""
    return [[words, f"#at={at}", 0], *behind]


TOLD = "jobos:2026-03-13T20:17"
BECOMES = {
    # The words are those of the brackets, and the page's own timeline is where every one leads.
    f"[The meeting]({TOLD})": link("The meeting"),
    f"[20:17 update]({TOLD}), and": link("20:17 update", AT, ", and"),
    f"[18:00 to 20:30]({TOLD})": link("18:00 to 20:30"),
    f"[https://example.com/a]({TOLD})": link("https://example.com/a"),
    f"[one] and [two]({TOLD})": ["[one] and ", *link("two")],
    f"[one [two]({TOLD})": ["[one ", *link("two")],
    # Nothing in them has a form of its own.
    f"[**the** `call`]({TOLD}) `code`": [["**the** `call`", f"#at={AT}", 0], " ", "code"],
    f"[<b>x</b> <img src=x onerror=alert(1)>]({TOLD})":
        link("<b>x</b> <img src=x onerror=alert(1)>"),
    # A time says no more than the moment behind it, or one says the second that the other has not.
    f"[20:17]({TOLD}:45)": link("20:17", AT + 45),
    f"[20:17:05]({TOLD})": link("20:17:05", AT + 5),
    f"[20:17:05]({TOLD}:05)": link("20:17:05", AT + 5),
    f"[ 20:17 ]({TOLD})": link(" 20:17 "),
    "[8:17](jobos:2026-03-13T08:17)": link("8:17", AT - 12 * HOUR),
    f"[8:17 PM]({TOLD})": link("8:17 PM"),
    "[8:17 a.m.](jobos:2026-03-13T08:17)": link("8:17 a.m.", AT - 12 * HOUR),
    "[12:17 am](jobos:2026-03-13T00:17)": link("12:17 am", AT - 20 * HOUR),
    "[12:17pm](jobos:2026-03-13T12:17)": link("12:17pm", AT - 8 * HOUR),
    # Two times that contradict each other are a text.
    f"[20:20]({TOLD})": ["20:20"],
    f"[ 20:20 ]({TOLD})": [" 20:20 "],
    f"[20:17:05]({TOLD}:06)": ["20:17:05"],
    f"[20:17:75]({TOLD})": ["20:17:75"],
    f"[8:17]({TOLD})": ["8:17"],
    f"[8:17 AM]({TOLD})": ["8:17 AM"],
    f"[8:17 PM](jobos:2026-03-13T08:17)": ["8:17 PM"],
    # So is a moment that is still to come.
    "On [the drill](jobos:2999-01-19T10:00).": ["On the drill."],
    "[10:00](jobos:2999-01-19T10:00)": ["10:00"],
    # An address that is no moment, or is not one of the page's own, stays the signs that it is.
    **{signs: [signs] for signs in (
        "[the call](jobos:2026-02-31T10:17)", "[20:20](jobos:2026-03-13T25:17)",
        "[the call](jobos:2026-03-13)", "[the call](jobos:2026-03-13T20)",
        "[the call](jobos:2026-03-13T20:17:5)", "[the call](jobos:2026-03-13T20:17:75)",
        "[the call](jobos:2026-03-13:20:17)", "[the call](https://example.com/2026-03-13T20:17)",
        f"[the call](javascript:{TOLD})", f"[the call]({TOLD}", f"[the call] ({TOLD})",
        f"[]({TOLD})", f"[ ]({TOLD})")}}
"""What the page makes of a line: the texts, and in a list of its own each link with its words, its
address and the number of the elements in it. Code is a text here."""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Moments(Asks):
    """The words before a moment in an answer, and what they become."""

    STEPS = """
    await begun();
    await chosen("Ask");
    const { blocks } = await import("/page/answer.js");
    const clock = await import("/page/clock.js");
    function whole(text) {
      return blocks(text, function (at) { return "#at=" + at; })[0];
    }
    function became(text) {
      const line = whole(text);
      line.normalize();
      return Array.from(line.childNodes).map(function (one) {
        return one.localName === "a"
          ? [one.textContent, one.getAttribute("href"), one.childElementCount] : one.textContent;
      });
    }
    seen.became = Object.fromEntries(/*LINES*/.map(function (line) {
      return [line, became(line)];
    }));
    seen.bold = texts(whole("**[The meeting](jobos:2026-03-13T20:17)**"), "strong > a");
    seen.title = [whole("[The meeting](jobos:2026-03-13T20:17)").querySelector("a").title,
                  writes(/*AT*/, ZONE).when, writes(/*AT*/, "UTC").when];
    /* The moment at which the page is, the second before it and the one after it. */
    const present = Math.floor(Date.now() / 1000);
    const goes = Date.now;
    Date.now = function () { return present * 1000; };
    seen.near = [present - 1, present, present + 1].map(function (at) {
      return became("[this](jobos:" + clock.dayOf(at) + "T" + clock.wall(at) + ")")[0] === "this";
    });
    Date.now = goes;
    """

    @classmethod
    def given(cls):
        return {"LINES": [*BECOMES], "AT": AT}

    def test_every_right_address_is_a_link_with_the_words_before_it(self):
        for line, expected in BECOMES.items():
            with self.subTest(line=line):
                self.assertEqual(self.seen["became"][line], expected)

    def test_a_link_can_stand_in_bold_words(self):
        self.assertEqual(self.seen["bold"], ["The meeting"])

    def test_its_title_is_the_day_and_the_time_by_the_clock_of_the_job(self):
        title, by_the_job, by_the_browser = self.seen["title"]
        self.assertEqual(title, by_the_job)
        self.assertNotEqual(title, by_the_browser)

    def test_a_moment_is_still_to_come_until_the_clock_shows_it(self):
        self.assertEqual(self.seen["near"], [False, False, True], "a text alone")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooks(Asks):
    """A sign-in that only reads. The chats of the job are read, and one question was asked."""

    READ_ONLY = True

    STEPS = """
    await begun();
    seen.opens = await chosen("Ask").then(asking);
    seen.buttons = texts(room, "button:enabled");
    """

    @classmethod
    def before(cls):
        cls.asking.begin("acme", "What was said?")
        cls.answers()
        cls.asking.begin("acme", "And then?")
        cls.instead(cls.store, "clock", lambda: cls.NOW + asking.SILENT)

    def test_the_field_is_off_and_a_sentence_says_why(self):
        opens = self.seen["opens"]
        self.assertEqual((opens["off"], opens["first"]), (True, []))
        self.assertEqual(opens["hindered"][1], "jobos server page")
        self.assertIn("only reads", opens["hindered"][0])

    def test_the_answers_are_there_and_nothing_can_be_stopped(self):
        then, before = self.seen["opens"]["asked"]
        self.assertEqual((then["comes"], before["question"]),
                         (["Your agent is looking ...", asking.SAYS["silent"][0]],
                          "What was said?"))
        self.assertTrue(before["comes"][0].startswith("You had one call"))
        self.assertEqual(set(self.seen["buttons"]), {"Copy the command"}, "also none is hidden")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AnOlderAnswer(Asks):
    """What the server said before a question was asked comes after its answer to the question."""

    STEPS = """
    await begun();
    await chosen("Ask");
    await chosen("Timeline");
    let release;
    const held = new Promise(function (resolve) { release = resolve; });
    window.fetch = async function (address, more) {
      const answer = await real.call(window, address, more);
      if (String(address).indexOf("/questions") > 0 && !(more && more.method === "POST")) {
        await held;
      }
      return answer;
    };
    await chosen("Ask");
    field().value = "What was said?";
    await after(function () { enter(); });
    window.fetch = real;
    seen.asked = asking();
    release();
    await sleep(300);
    seen.then = asking();
    """

    def test_it_takes_no_question_off_the_page(self):
        for moment in ("asked", "then"):
            with self.subTest(moment=moment):
                self.assertEqual([(one["question"], one["stop"])
                                  for one in self.seen[moment]["asked"]],
                                 [("What was said?", True)])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Asks):
    """Long words of a person and of a model, in a window as wide as a telephone."""

    STEPS = """
    await begun();
    const frame = document.documentElement;
    frame.style.width = "360px";
    await chosen("Ask");
    seen.wide = Array.from(room.querySelectorAll("*")).filter(function (one) {
      return one.getBoundingClientRect().right > 360;
    }).map(function (one) { return one.localName + "." + one.className; });
    seen.buttons = Array.from(room.querySelectorAll("button")).filter(function (one) {
      return one.getClientRects().length > 0 && one.getBoundingClientRect().height < 40;
    }).length;
    seen.first = Array.from(room.querySelectorAll(".first button")).map(function (one) {
      return one.hidden;
    });
    """

    @classmethod
    def before(cls):
        cls.instead(cls.store.tasks, "reader", lambda job: None)
        long = "w" * 300
        cls.asking.begin("acme", f"What is {long}?")
        cls.asking.answers(asking.ANSWERED, f"{long}\n- {long}\n\n```\n{long}\n```\n`{long}` "
                                            f"[{long}](jobos:2026-03-13T20:17)", "")
        cls.asking.begin("acme", "And then?")

    def test_nothing_is_wider_than_the_window(self):
        self.assertEqual(self.seen["wide"], [])

    def test_every_button_is_large_enough_for_a_finger(self):
        self.assertEqual(self.seen["buttons"], 0)

    def test_the_question_about_the_chats_is_for_a_job_whose_chats_are_read(self):
        self.assertEqual(self.seen["first"], [False, False, True])


if __name__ == "__main__":
    unittest.main()
