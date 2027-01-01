"""What the server's page shows of the records that an agent wrote, in a headless Chrome: the title
of a meeting in the list and over its words, the record of it there, and the record of a day over
what the day went to.

The page, its clock and the requests by which a test changes what the server has are those of
`tests/test_so_far_page.py`. The page is open at 12:21 of the 14th by UTC, the clock of the job is
twelve hours behind, and the meetings of these tests were on another computer in the hours before.
The days are those of `tests/work_case.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import re
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from jobos import ring
from jobos.server import deletion, meetings, transcribe
from jobos.server.archive import Archive
from tests import test_page_browser
from tests.test_page2_bars import DAY
from tests.test_page_browser import MARKUP, chrome
from tests.test_page_settings_browser import HOUR
from tests.test_page_work_browser import Working
from tests.test_page_work_browser import at as on_tuesday
from tests.test_so_far_page import Call, turn

SPANS = {"markup": ("04:00", "04:20"), "long": ("05:00", "05:20"), "hebrew": ("06:00", "06:20"),
         "none": ("07:00", "07:20"), "older": ("09:00", "09:20")}
"""The meetings of the other computer, by what is special about the record of each."""

TITLES = {"markup": f"Weekly <b>planning</b> {MARKUP}", "long": "W" * 200,
          "hebrew": "תכנון שבועי", "older": "Returns"}


SCRIPT = "<script>document.title = 'it ran'</script>"
ADDRESS = "https://example.com/list"

LONG = " ".join(f"Sentence {number:04} of a long record." for number in range(1000))[:30_000]

HEADED = "\n".join([
    "# What it was about", "The returns.", "", "## Decided **now**", "- Booked at once.",
    "### Open", "", "## At [16:07](jobos:2026-03-13T16:07) the shelves",
    "#5 is a shelf, #returns a channel.",
    "## In C#", "", "```", "# not a heading", "```", "## ", "The end."])

TEXTS = {
    "markup": "\n".join([
        "Decided:",
        f"- **Returns** are booked by <b>nobody</b> {SCRIPT}",
        f"- {MARKUP} [the list]({ADDRESS}), {ADDRESS} and <a href='{ADDRESS}'>here</a>",
        "- At [16:07](jobos:2026-03-13T16:07) the shelves, and [16:07](jobos:2026-03-13T16:09)",
        "- On [Monday](jobos:2026-03-16T10:00) the rest, `as it says`"]),
    "long": LONG,
    "hebrew": "הוחלט:\n- המדפים ב-16:07\n- Returns",
    "older": "They spoke about the returns."}


def at(time: str) -> int:
    """A time of the 14th by UTC."""
    hours, minutes = map(int, time.split(":"))
    return DAY + hours * HOUR + minutes * 60


class Kept(Call):
    """The meetings of `SPANS` with their words, and a record of each but one. After that of the
    last one was written, its sound became another one."""

    TEXTS = TEXTS
    WROTE = at("10:12")         # when the agent wrote them

    STEPS = """
    await begun();
    await until("the meetings", function () { return tower().length > 5; });
    """

    BEGIN = Call.BEGIN + """
    function shows(element) {
      return element.getClientRects().length > 0;
    }
    /* What the page says of the meetings and over the words of the chosen one. */
    function over() {
      return {
        titles: Object.fromEntries(Array.from(tower()).map(function (one, index) {
          const title = one.querySelector(".titled");
          return [NAMES[index], title && title.textContent];
        })),
        over: shows(byId("told")) ? byId("told").textContent : null,
        words: Array.from(document.querySelectorAll("#turns .words")).map(function (one) {
          return one.textContent;
        }),
        markup: document.querySelectorAll("#view-timeline :is(b, script, img[onerror])").length,
        tab: document.title
      };
    }
    async function pick(name) {
      await after(function () { tower()[NAMES.indexOf(name)].click(); });
      await until("the answers of the server", function () { return !waits; });
      return over();
    }
    async function next() {
      await later();
      return over();
    }
    const tower = document.querySelectorAll.bind(document, "#meetings button");
    /* The laptop had a meeting between the last two. */
    const NAMES = ["markup", "long", "hebrew", "none", "laptop", "older"];
    """

    @classmethod
    def began(cls):
        cls.paired("tower", "tower", "f00000")
        cls.recorded("tower", "04:00", "09:30")
        cls.recorded("laptop", "04:00", "04:20")
        for start in range(at("04:00"), at("04:20"), ring.PERIOD):
            name = ring.segment_name("a", start)
            cls.store.record_segment(cls.who["tower"], "acme", name, "a", start, 1000, "0" * 64,
                                     ended=start + ring.PERIOD - 1)
            cls.store.note_sound(cls.who["tower"], "acme", name, start, "0" * 64,
                                 {"far": 900_000, "near": 60_000, "seconds": 299.2})
        sounds = {name: "1" * 64 for name in SPANS}
        cls.meets(sounds)
        for name, title in TITLES.items():
            cls.writes(name, title, cls.TEXTS[name], sounds[name])
        cls.meets({**sounds, "older": "2" * 64})

    @classmethod
    def meets(cls, sounds):
        """Have the server know the meetings as made of these sounds, with a turn in each."""
        tower = cls.who["tower"]
        cls.store.set_meetings("acme", tower, 0, [
            {"start": at(first), "end": at(after), "sound": sounds[name]}
            for name, (first, after) in SPANS.items()])
        cls.ids = dict(zip(SPANS, [one["id"] for one in cls.store.meetings("acme")
                                   if one["client"] == tower], strict=True))
        for name, identifier in cls.ids.items():
            kept = transcribe.kept(cls.root, "acme", identifier)[0]
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps({"input": sounds[name], "turns": [
                turn(at(SPANS[name][0]) + 420, f"The words of {name}.")]}), encoding="utf-8")
            cls.store.mark_meeting("acme", identifier, "ready")

    @classmethod
    def writes(cls, name, title, text, sound="1" * 64, wrote=None):
        cls.store.notes.clock = lambda: wrote or cls.WROTE
        cls.store.notes.write("acme", {"kind": "meeting", "title": title, "text": text,
                                       "meeting": cls.ids[name], "input": sound})

    @classmethod
    def removes(cls, name):
        [note] = cls.store.notes.listed("acme", meeting=cls.ids[name])[0]
        cls.store.notes.remove("acme", note["id"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Records(Kept):
    """The record of each meeting over its words, and what becomes of it while the page is open."""

    BUDGET = 1_200_000

    BEGIN = Kept.BEGIN + """
    const place = byId("record");
    function read() {
      const text = place.querySelector(".answer");
      const more = place.querySelector("button");
      return Object.assign(over(), {
        shown: shows(place), line: shows(place) ? place.querySelector(".hint").textContent : null,
        text: text && text.textContent, html: text && text.innerHTML,
        more: more && shows(more) ? [more.textContent, more.getAttribute("aria-expanded")] : null,
        links: Array.from(place.querySelectorAll("a")).map(function (one) {
          return [one.textContent, one.getAttribute("href")];
        }),
        order: [byId("told"), place, byId("turns")].map(function (one) {
          return one.getBoundingClientRect().top;
        }),
        within: place.closest("section").querySelector("h2").textContent,
        heads: place.querySelectorAll("h2").length
      });
    }
    async function record(name) {
      await pick(name);
      return read();
    }
    const ONES = "1".repeat(64);
    const MANY = Array.from({ length: 20 }, function (_, index) { return "line " + (index + 1); });
    async function press() {
      await sleep(600);
      place.querySelector("button").click();
      return read();
    }
    """

    STEPS = Kept.STEPS + """
    seen.unchosen = read();
    asked.length = 0;
    seen.markup = await record("markup");
    seen.asked = asked.filter(function (one) { return one[0] === "record"; });
    seen.long = await record("long");
    seen.whole = await press();
    seen.less = await press();
    await press();
    seen.hebrew = await record("hebrew");
    seen.ways = Array.from(place.querySelectorAll(".answer > *")).map(function (one) {
      return getComputedStyle(one).direction;
    });
    seen.anew = (await record("long")).more;
    asked.length = 0;
    seen.none = await record("none");
    seen["asked for none"] = asked.filter(function (one) { return one[0] === "record"; });
    seen.older = await record("older");

    /* A moment leads to it, on the bar of the computer of the meeting. */
    await record("markup");
    await after(function () { place.querySelector("a").click(); });
    seen.led = read();
    seen.words = words();
    seen.moment = byId("moment").textContent;

    /* What is there already stays the element that it is, with what is marked in it. */
    const item = place.querySelector("strong").firstChild;
    getSelection().setBaseAndExtent(item, 1, item, 4);
    await next();
    seen.marked = [getSelection().toString(), place.contains(item)];

    /* The agent writes it anew. */
    await call("writes", "markup", "Weekly planning", "It was planned anew.", ONES, /*NOW*/);
    seen.anew_written = await next().then(read);
    await call("writes", "markup", "Many lines", MANY.join("\\n"));
    seen.lines = await next().then(read);
    await call("writes", "markup", "Many items", "- " + MANY.join("\\n- "));
    seen.items = await next().then(read);
    await call("writes", "markup", "No blank", "One " + "W".repeat(1000));
    seen.unbroken = await next().then(read);
    await call("writes", "markup", "Three lines", Array(3).fill("word ".repeat(80)).join("\\n"));
    seen.several = await next().then(read);
    await call("writes", "markup", "With headings", /*HEADED*/);
    seen.headed = await next().then(read);
    await call("writes", "markup", "Nearly whole", "word ".repeat(180));
    seen.nearly = await next().then(read);
    await call("writes", "markup", "Weekly planning", /*LONG*/);
    await next();
    await press();
    byId("turns").scrollIntoView();
    await press();
    seen.top = [place.getBoundingClientRect().top, innerHeight];
    await press();
    await call("writes", "markup", "Weekly planning", /*LONG*/ .slice(1000));
    seen.stays = await next().then(read);

    /* An answer that comes when another meeting was chosen is passed over. */
    let answer = null;
    late.record = new Promise(function (resolve) { answer = resolve; });
    tower()[NAMES.indexOf("older")].click();
    await sleep(500);
    const slow = late.record;
    late.record = null;
    await sleep(100);
    seen.waiting = read();
    tower()[NAMES.indexOf("hebrew")].click();
    await sleep(500);
    answer();
    await slow;
    await sleep(500);
    seen.crossed = read();
    seen.spoken = await record("markup");

    /* No answer comes for a while, and what stands there stays. */
    const real_fetch = window.fetch;
    window.fetch = function (address, more) {
      return String(address).indexOf("/record") > 0 ? Promise.reject(new TypeError("gone"))
        : real_fetch(address, more);
    };
    seen.silent = await next().then(read);
    seen.failed = await record("older");
    window.fetch = real_fetch;

    /* The view is left and comes again. The browser keeps nothing of it. */
    await record("older");
    await chosen("Tasks");
    seen.left = [place.querySelector(".hint").textContent, read().html, place.hidden];
    seen.kept = JSON.stringify(Object.assign({}, sessionStorage)) + localStorage.length;
    await chosen("Timeline");
    await until("the meetings", function () { return tower().length > 5; });
    """

    @classmethod
    def given(cls):
        given = super().given()
        given["MOMENTS"].update({str(moment): moment for moment in (cls.WROTE, cls.NOW)})
        return {**given, "LONG": LONG, "NOW": cls.NOW, "HEADED": HEADED}

    def test_the_record_stands_between_the_title_and_the_words_of_its_meeting(self):
        self.assertEqual((self.seen["unchosen"]["shown"], self.seen["unchosen"]["text"]),
                         (False, ""))
        seen = self.seen["markup"]
        self.assertEqual((seen["shown"], seen["within"]), (True, "Transcript"))
        self.assertEqual(seen["heads"], 0, "the title stands over it already")
        self.assertEqual(seen["order"], sorted(seen["order"]))
        self.assertEqual(self.seen["asked"], [["record", {"meeting": self.ids["markup"]}]])
        self.assertEqual(self.seen["hebrew"]["text"], TEXTS["hebrew"].replace("\n- ", ""))

    def test_a_line_says_that_the_agent_wrote_it_and_when(self):
        when = self.seen["writes"][str(self.WROTE)]["when"]
        for name in ("markup", "long", "hebrew"):
            self.assertEqual(self.seen[name]["line"], f"Your agent wrote this on {when}.")
        self.assertEqual(self.seen["older"]["line"],
                         f"Your agent wrote this on {when}. More of the meeting's words have come "
                         "since.")

    def test_what_is_no_link_and_no_markup_there_stays_text(self):
        seen = self.seen["markup"]
        self.assertEqual((seen["markup"], seen["tab"][:15]), (0, "JobOS: Acme Ltd"))
        for text in ("<b>nobody</b>", SCRIPT, MARKUP, f"[the list]({ADDRESS}), {ADDRESS} and ",
                     f"<a href='{ADDRESS}'>here</a>", "On Monday the rest"):
            self.assertIn(text, seen["text"])
        self.assertIn("<strong>Returns</strong>", seen["html"])
        self.assertIn("<code>as it says</code>", seen["html"])
        self.assertEqual([words for words, _ in seen["links"]], ["16:07"],
                         "nothing but a moment that has been, with the time that it says")

    def test_a_moment_leads_to_it_on_the_timeline(self):
        [[_, address]] = self.seen["markup"]["links"]
        self.assertRegex(address, r"\A[^/]*#")
        self.assertEqual((self.seen["words"]["at"], self.seen["words"]["client"]),
                         (str(at("04:07")), self.who["tower"]))
        self.assertEqual(self.seen["words"].get("day"), None, "the last hours stay")
        self.assertTrue(self.seen["moment"].startswith("tower, "), self.seen["moment"])
        self.assertEqual(self.seen["led"]["text"], self.seen["markup"]["text"], "it stays")

    def test_a_long_one_shows_its_first_lines_and_all_of_it_when_that_is_asked_for(self):
        first, whole, less = (self.seen[name] for name in ("long", "whole", "less"))
        self.assertEqual((first["more"], whole["more"], less["more"]), (
            ["Show all", "false"], ["Show less", "true"], ["Show all", "false"]))
        self.assertEqual(whole["text"], LONG)
        text, sign = first["text"][:-2], first["text"][-2:]
        self.assertEqual(sign, " \N{HORIZONTAL ELLIPSIS}")
        self.assertTrue(LONG.startswith(text + " "), text[-60:])
        self.assertTrue(550 < len(text) <= 600, len(text))
        self.assertEqual(less["text"], first["text"])
        self.assertEqual(self.seen["anew"], ["Show all", "false"], "another choice begins anew")
        for name in ("markup", "hebrew", "older"):
            self.assertIsNone(self.seen[name]["more"], name)

    def test_eight_lines_are_the_first_ones_too_and_a_few_more_are_no_reason_to_hide_any(self):
        lines = [f"line {number}" for number in range(1, 9)]
        for name, between in (("lines", "\n"), ("items", "")):
            seen = self.seen[name]
            self.assertEqual((seen["text"], seen["more"]),
                             (between.join(lines), ["Show all", "false"]), name)
        self.assertNotIn("<li></li>", self.seen["items"]["html"])
        self.assertEqual(self.seen["unbroken"]["text"],
                         "One " + "W" * 596 + " \N{HORIZONTAL ELLIPSIS}")
        self.assertEqual(self.seen["several"]["text"],
                         "\n".join([("word " * 80).strip(), ("word " * 40).strip()])
                         + " \N{HORIZONTAL ELLIPSIS}", "all lines before count")
        nearly = self.seen["nearly"]
        self.assertEqual((nearly["text"], nearly["more"]), (("word " * 180).strip(), None))

    def test_a_heading_is_a_line_in_bold_and_shows_none_of_its_signs(self):
        """No agent is told to write a record without them, and `blocks` would show the signs."""
        seen = self.seen["headed"]
        self.assertEqual(re.findall("<strong>(.*?)</strong>", seen["html"]),
                         ["What it was about", "Decided now", "Open", "In C#"])
        self.assertIn("OpenAt 16:07 the shelves#5 is a shelf, #returns a channel.In C#",
                      seen["text"], "each is a paragraph of its own")
        self.assertEqual([words for words, _ in seen["links"]], ["16:07"], "a form in it stays one")
        self.assertIn("# not a heading", seen["text"], "in a block of code nothing is a heading")
        self.assertNotIn("*", seen["text"], "nor is a line without a word")

    def test_whoever_shows_less_again_has_the_beginning_in_sight(self):
        # A browser on macOS came to rest a sixteenth of a pixel beyond the edge.
        top, height = self.seen["top"]
        self.assertTrue(-1 < top < height, (top, height))

    def test_an_answer_for_another_meeting_is_passed_over(self):
        self.assertEqual((self.seen["waiting"]["shown"], self.seen["waiting"]["text"]), (False, ""))
        crossed = self.seen["crossed"]
        self.assertEqual((crossed["over"], crossed["text"]),
                         (TITLES["hebrew"], self.seen["hebrew"]["text"]))

    def test_the_question_of_the_minute_leaves_alone_what_is_the_same(self):
        self.assertEqual(self.seen["marked"], ["etu", True])

    def test_one_that_is_written_from_the_right_reads_so(self):
        self.assertEqual(self.seen["ways"], ["rtl", "rtl"])

    def test_a_meeting_without_one_has_nothing_there_and_nothing_is_asked(self):
        self.assertEqual((self.seen["none"]["shown"], self.seen["none"]["text"]), (False, ""))
        self.assertEqual(self.seen["asked for none"], [])

    def test_a_record_that_is_written_anew_takes_the_place_of_the_one_before(self):
        seen = self.seen["anew_written"]
        self.assertEqual((seen["text"], seen["over"]), ("It was planned anew.", "Weekly planning"))
        self.assertEqual(seen["line"], "Your agent wrote this at "
                         f"{self.seen['writes'][str(self.NOW)]['minute']}.", "it is of today")
        stays = self.seen["stays"]
        self.assertEqual((stays["text"], stays["more"]),
                         (LONG[1000:].strip(), ["Show less", "true"]),
                         "whoever reads all of it goes on doing so")

    def test_without_an_answer_the_record_stays_and_a_new_one_says_why_it_is_not_there(self):
        self.assertEqual({**self.seen["silent"], "order": None},
                         {**self.seen["spoken"], "order": None})
        failed = self.seen["failed"]
        self.assertEqual((failed["text"], failed["more"]), ("", None))
        self.assertTrue(failed["line"].startswith("The JobOS server does not answer."), failed)

    def test_the_page_keeps_nothing_of_it(self):
        self.assertEqual(self.seen["left"], ["", "", True])
        self.assertNotIn("returns", self.seen["kept"])
        self.assertTrue(self.seen["kept"].endswith("0"), "nothing in the lasting store")


SAYS = ("You and Owen went through what is left to do before the café opens, and most of it is on "
        "its way. The countertop becomes oak. It has to be ordered tomorrow morning so that it is "
        "there on the first day, the 14th of January. The painters begin once the walls are dry.")


def tasks(number, sign="-"):
    return [f"{sign} You: send Owen the papers of the insurance for shelf {one:02}, with the price."
            for one in range(1, number + 1)]


def flat(lines):
    """What the page has of these lines: each is an item or a paragraph, and its sign is away. One
    that is further in goes on with the item before it."""
    return "".join(re.sub(r"^(?:#+|-|\d+\.) ", "", re.sub("^  ", "\n", line)).replace("**", "")
                   for line in lines)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Shortened(Kept):
    """What stands there of a long record with headings before the person asks for all of it."""

    BUDGET = 1_500_000

    PARAGRAPH = ("The walls of the front room have been dry since Tuesday. " * 4).strip()
    LATER = ["## Decided", "- The countertop is oak, for $3,680 with delivery.", "## Said", SAYS]
    FORMS = {
        # What is to be done, whatever the language and the signs of the list.
        "nine tasks": ([SAYS, "## To do", *tasks(9)], LATER),
        "in French": ([SAYS, "## À faire", *tasks(9, "1.")], LATER),
        "fourteen": ([SAYS, "## To do", *tasks(14)], LATER),
        "of several calls": (["# 15:11 to 15:13: menus", SAYS, "## To do", *tasks(9)],
                             ["# 15:22 to 15:29: Martin", SAYS, "## To do", *tasks(2)]),
        "behind long sentences": ([" ".join([SAYS] * 3), "## To do", *tasks(3)], LATER),
        "an item of two lines": ([SAYS, "## To do", *tasks(4), "  And ask whether the price of "
                                  "last year still holds for them."], LATER),
        # No other line is begun that has no room, and no heading stands there alone.
        "a heading at the end": ([SAYS, "## To do", *tasks(4)], [*LATER, SAYS]),
        "fifteen": ([SAYS, "## To do", *tasks(4)], [*tasks(15)[4:], *LATER]),
        "short lines": (["## To do", *tasks(3), "## Open", "- One.", "- Two.", "- Three."],
                        ["- Four.", *LATER]),
        "paragraphs": (["## Said", PARAGRAPH, PARAGRAPH], [PARAGRAPH, PARAGRAPH]),
        "a bold word": (["## Said", PARAGRAPH, "It is **oak**. " + PARAGRAPH], [PARAGRAPH, SAYS]),
        "a long one under a heading": (["## Said", " ".join([SAYS] * 3)], [PARAGRAPH, SAYS]),
        "a list far below": (["## Said", PARAGRAPH, PARAGRAPH],
                             [PARAGRAPH, PARAGRAPH, "## To do", *tasks(3)]),
        "a list over the heading": ([SAYS, *tasks(4)], [*tasks(12)[4:], *LATER])}
    """The lines that stand there of each, and those that come when they are asked for."""
    WHOLE = [SAYS, "## To do", *tasks(9)]
    EDGES = {
        "of a whole one": (898, [SAYS, "## To do", *tasks(8), f"- You: ask {'w' * 43}"],
                           "- Eda: call Owen.", "- Eda: call Owen.", LATER),
        "for no word": (599, [PARAGRAPH, PARAGRAPH, "w" * 145], "Eda: call Owen.", "",
                        [PARAGRAPH] * 3),
        "for some words": (580, [PARAGRAPH, PARAGRAPH, "w" * 126],
                           "Eda: call Owen about the price.", "Eda: call Owen about \u2026",
                           [PARAGRAPH] * 3),
        "for a part of a word": (454, [PARAGRAPH, PARAGRAPH], "w" * 500, "w" * 146 + " \u2026",
                                 [PARAGRAPH] * 3)}
    """Records in which the room ends in a line: how many characters stand before it, the lines with
    them, that line, what the page has of it, and the lines behind it."""

    STEPS = Kept.STEPS + """
    const place = byId("record");
    const button = place.querySelector("button");
    await pick("markup");
    function shown() {
      const text = place.querySelector(".answer").textContent;
      return [text, shows(button) ? button.textContent : null];
    }
    async function written(text) {
      await call("writes", "markup", "Last steps", text);
      return next().then(shown);
    }
    seen.forms = {};
    for (const [name, text] of Object.entries(/*FORMS*/)) {
      seen.forms[name] = await written(text);
    }
    async function pressed() {
      await sleep(600);
      button.click();
      return shown();
    }
    seen.all = await pressed();
    seen.less = await pressed();
    seen.whole = await written(/*WHOLE*/);
    seen.apart = await written(/*APART*/);
    seen.close = await written(/*CLOSE*/);
    seen.bare = await written(/*BARE*/);
    seen.endless = await written(/*ENDLESS*/);
    seen.edges = {};
    for (const [name, text] of Object.entries(/*EDGES*/)) {
      await pick("markup");
      await call("writes", "hebrew", "Last steps", text);
      await next();
      await pick("hebrew");
      seen.edges[name] = [shows(place)].concat(shown());
    }
    """

    @classmethod
    def given(cls):
        def text(lines):
            return "".join(("\n" if re.match(r"-|\d|  ", line) else "\n\n") + line
                           for line in lines)
        return {**super().given(), "WHOLE": text(cls.WHOLE),
                "APART": "\n\n".join(cls.WHOLE + cls.LATER),
                "CLOSE": "\n".join(cls.WHOLE + cls.LATER),
                "BARE": "\n".join(sum(cls.FORMS["a heading at the end"], [])),
                "ENDLESS": "word " * 400 + "\n\n## To do\n- One.",
                "EDGES": {name: text([*before, line, *behind]) for name, (_, before, line, _, behind)
                          in cls.EDGES.items()},
                "FORMS": {name: text(first + later) for name, (first, later) in cls.FORMS.items()}}

    def test_what_is_to_be_done_is_there_to_its_end_and_no_line_is_there_in_part(self):
        for name, (first, _) in self.FORMS.items():
            with self.subTest(name):
                self.assertEqual(self.seen["forms"][name], [flat(first), "Show all"])

    def test_all_of_it_comes_when_it_is_asked_for(self):
        first, later = self.FORMS["a list over the heading"]
        self.assertEqual((self.seen["all"], self.seen["less"]), (
            [flat(first + later), "Show less"], [flat(first), "Show all"]))

    def test_where_nothing_comes_behind_that_there_is_nothing_to_ask_for(self):
        self.assertGreater(len(flat(self.WHOLE)), 900)
        self.assertEqual(self.seen["whole"], [flat(self.WHOLE), None])

    def test_empty_lines_make_no_difference(self):
        """Those between two items, nor those beside a heading, where an agent can leave them out."""
        for name in ("apart", "close"):
            self.assertEqual(self.seen[name], [flat(self.WHOLE), "Show all"], name)
        first, _ = self.FORMS["a heading at the end"]
        self.assertEqual(self.seen["bare"], [flat(first), "Show all"],
                         "no heading stands there without its text")

    def test_where_the_room_ends_in_a_line_it_is_cut_at_a_blank_or_not_begun(self):
        for name, (many, before, _, shown, _) in self.EDGES.items():
            with self.subTest(name):
                self.assertEqual(len(flat(before)), many)
                self.assertEqual(self.seen["edges"][name],
                                 [True, flat([*before, shown]), "Show all"])

    def test_a_first_line_that_is_longer_than_a_whole_record_ends_within(self):
        self.assertEqual(self.seen["endless"], [
            ("word " * 180).strip() + " \N{HORIZONTAL ELLIPSIS}", "Show all"])


PASS = {"stands": "comes", "does": "", "at": float(at("12:00"))}
OFF = {"stands": "none", "does": "jobos hermes install acme --evening 18:30", "at": None}
TURNS_ON = "jobos hermes install acme --records on"
GIVES = "jobos hermes install acme"
STARTS = "hermes -p default gateway install"
SIGNS_IN = "jobos hermes sign-in"
MAKES, ITS_OWN = "hermes profile create acme", "jobos hermes install acme --profile acme"
AWAY = {"stands": "no_account", "does": SIGNS_IN, "at": None}
REMOVED = "You removed the record of this meeting."
YET = "This meeting has no record yet. Your agent writes one "
NO_ACCOUNT = ("This meeting has no record yet, because no account is signed in for your agent. "
              "This signs one in: ")


def stands(meetings="comes", does="", daily=OFF, has="hermes"):
    """How the agent of the job stands, in the form in which the server tells the page."""
    return {"has": has, "meetings": {"stands": meetings, "does": does}, "daily": daily}


def lost(ran, because="", then="`jobos hermes status` says why.", **more):
    """How it stands with what an agent does by itself whose last run failed at this moment."""
    return {"stands": "failed", "does": "", **more,
            "failed": {"at": float(ran), "because": because, "then": then}}


MOON = lost(at("12:16"), "the provider does not have the model gpt-6-moon", (
    "Hermes's scheduled jobs have a model of their own: `hermes config get cron.model` shows "
    "which, and `hermes config unset cron.model` has them use the agent's own."))
MORE = "the provider's limit was reached", "`jobos hermes status` says more."
FAILED = {"has": "hermes", "meetings": MOON, "daily": OFF}
OVER = {"began": None, "again": None}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unwritten(Kept):
    """The line on a meeting that has its words and no record. What the server says of the agent is
    put into its answers here, one case after the other, and what it says of the meeting."""

    BUDGET = 1_200_000

    CASES = {
        "nobody": stands("none", GIVES, has=None), "other": stands("none", GIVES, has="other"),
        "second": {**stands("none", ITS_OWN, has=None), "makes": MAKES},
        "off": stands("none", TURNS_ON), "comes": stands(), "waits": stands("no_gateway", STARTS),
        "away": stands("no_account", SIGNS_IN), "away, pass": stands("none", TURNS_ON, AWAY),
        "unknown": stands("unknown"), "daily": stands("none", TURNS_ON, PASS),
        "both": stands(daily=PASS), "sometime": stands("unknown", daily={**PASS, "at": None}),
        "in time": stands("unknown", daily={**PASS, "at": PASS["at"] + 11 * 86_400}),
        "late": stands("unknown", daily={**PASS, "at": PASS["at"] + 12 * 86_400}),
        "failed": FAILED, "failed before": {**FAILED, "meetings": lost(at("09:00"))},
        "failed, pass": {**FAILED, "daily": PASS}, "next": FAILED, "soon": FAILED,
        "at work": FAILED, "over": FAILED, "over, last": FAILED,
        "over, pass": {**FAILED, "daily": PASS}, "over, nothing failed": stands(),
        "first at work": stands(), "last at work": stands(), "over, off": stands("none", TURNS_ON),
        "pass failed": stands("none", TURNS_ON, lost(at("09:00"), *MORE, at=PASS["at"])),
        "pass failed, off": stands("unknown", daily=lost(at("09:00"), *MORE, at=None)),
        "pass failed, late": stands("unknown", daily=lost(
            at("09:00"), *MORE, at=PASS["at"] + 12 * 86_400)),
        "both failed": {**FAILED, "daily": lost(at("09:00"), *MORE, at=PASS["at"])}}

    HANDED = {
        "next": {"began": at("12:15"), "again": at("12:30")},
        "soon": {"began": None, "again": at("12:21")},
        "at work": {"began": at("12:20"), "again": at("12:35")},
        "over": OVER, "over, pass": OVER, "over, nothing failed": OVER, "over, off": OVER,
        "over, last": {"began": at("12:15"), "again": None},
        "first at work": {"began": at("12:20"), "again": at("12:35")},
        "last at work": {"began": at("12:20"), "again": None}}
    """What becomes of the record of the meeting (`Records.handed`), where it was handed out."""

    BEGIN = Kept.BEGIN + """
    let agent = null;
    let differs = {};
    const server = window.fetch;
    window.fetch = async function (address, more) {
      const answer = await server(address, more);
      if (!agent || !/[/]meetings[/]/.test(String(address)) || !answer.ok) {
        return answer;
      }
      const body = Object.assign(await answer.json(), { agent: agent });
      Object.assign(body.meeting, differs.meeting);
      return new Response(JSON.stringify(Object.assign(body, differs.turns)),
        { status: answer.status, headers: answer.headers });
    };
    /* What stands between the title of the transcript and the words, but for the record. */
    function line() {
      const hints = Array.from(document.querySelectorAll(".transcript > .hint")).filter(shows);
      return hints.map(function (one) {
        return [one.textContent, Array.from(one.querySelectorAll("code")).map(function (code) {
          return code.textContent;
        })];
      });
    }
    async function says(name) {
      await pick("laptop");
      await pick(name);
      return line();
    }
    """

    STEPS = Kept.STEPS + """
    seen.silent = await says("none");
    for (const [name, one] of Object.entries(/*CASES*/)) {
      agent = one;
      differs = { meeting: { handed: /*HANDED*/[name] || null } };
      seen[name] = await says("none");
    }
    differs = {};
    agent = /*CASES*/.off;
    seen.written = await says("markup");
    differs = { meeting: { so_far: true } };
    seen["may go on"] = await says("none");
    differs = { meeting: { transcript: "waiting" } };
    seen["more to come"] = await says("none");
    differs = { turns: { turns: [] } };
    seen["nothing said"] = await says("none");
    differs = {};

    /* The command is marked, and the page asks again. */
    await says("none");
    const code = document.querySelector(".transcript > .hint code").firstChild;
    getSelection().setBaseAndExtent(code, 0, code, 5);
    await next();
    seen.marked = [getSelection().toString(), document.contains(code)];
    seen.list = byId("meetings").textContent;
    await call("writes", "none", "Late", "It came late.");
    await next();
    seen.came = line();
    await call("removes", "none");
    await next();
    seen.gone = line();
    agent = /*CASES*/.nobody;
    seen["gone, nobody"] = await says("none");
    agent = /*CASES*/.off;
    await opened("job=acme&view=timeline&day=2026-03-10");
    seen.elsewhere = line();

    /* A day that is over, of which nothing else is asked for by itself. */
    await opened("job=acme&view=timeline&day=2026-03-13");
    await until("the meetings", function () { return tower().length > 5; });
    seen.past = await says("none");
    const reached = window.fetch;
    window.fetch = function (address, more) {
      return String(address).indexOf("/record") > 0 ? Promise.reject(new TypeError("gone"))
        : reached(address, more);
    };
    await next();
    seen.alone = [line(), shows(byId("record"))];
    window.fetch = reached;
    await call("writes", "none", "Asked for", "The agent was asked for it.");
    const written = await next();
    seen.asked = [line(), written.over, written.titles.none,
      byId("record").querySelector(".answer").textContent];
    """

    @classmethod
    def given(cls):
        given = super().given()
        given["MOMENTS"].update({str(one["daily"]["at"]): one["daily"]["at"]
                                 for one in cls.CASES.values() if one["daily"]["at"]})
        given["MOMENTS"].update({str(at(time)): at(time) for time in (
            "09:00", "12:16", "12:20", "12:30")})
        return {**given, "CASES": cls.CASES, "HANDED": cls.HANDED}

    def test_it_says_how_one_comes_to_a_record_as_far_as_that_is_true(self):
        noon, last = (self.seen["writes"][str(self.CASES[name]["daily"]["at"])]["when"]
                      for name in ("daily", "in time"))
        asked = "when you ask it to."
        spoke = "by itself a few minutes after a meeting in which you spoke, and of any other "
        daily = f"in its daily pass, next on {noon}, or {asked}"
        turns_on = " This has it write one by itself after each meeting in which you spoke: "
        expected = {
            "nobody": ("This meeting has no record. An agent writes it, and none has this job. "
                       "This gives the job to your Hermes agent: ", GIVES),
            "second": ("This meeting has no record. An agent writes it, and none has this job. "
                       f"Your Hermes agent works for another job. With {MAKES} you make one for "
                       "this job, and this gives it the job: ", MAKES, ITS_OWN),
            "other": (YET + asked, None),
            "off": (YET + asked + turns_on, TURNS_ON),
            "comes": (YET + spoke + asked, None),
            "waits": (YET + asked + " By itself it writes none, because no gateway of Hermes runs. "
                      "This has one start by itself: ", STARTS),
            "away": (NO_ACCOUNT, SIGNS_IN), "away, pass": (NO_ACCOUNT, SIGNS_IN),
            "unknown": (YET + asked, None),
            "daily": (YET + daily + turns_on, TURNS_ON),
            "both": (YET + spoke + daily, None),
            "sometime": (YET + "in its daily pass or " + asked, None),
            "in time": (YET + f"in its daily pass, next on {last}, or {asked}", None),
            "late": (YET + asked, None)}
        self.assertEqual(set(expected), {name for name in self.CASES
                                         if not re.search("failed|next|soon|work|over", name)})
        for name, (text, *commands) in expected.items():
            with self.subTest(case=name):
                commands = [command for command in commands if command]
                self.assertEqual(self.seen[name], [[text + "".join(commands[-1:]), commands]])

    def test_it_says_that_the_last_run_failed_and_what_becomes_of_the_meeting(self):
        when = {time: self.seen["writes"][str(at(time))]
                for time in ("09:00", "12:16", "12:20", "12:30")}
        noon, late = (self.seen["writes"][str(self.CASES[name]["daily"]["at"])]["when"]
                      for name in ("pass failed", "pass failed, late"))
        get, unset = "hermes config get cron.model", "hermes config unset cron.model"
        moon = (f" The last run for a record failed at {when['12:16']['minute']}, because the "
                "provider does not have the model gpt-6-moon. Hermes's scheduled jobs have a model "
                f"of their own: {get} shows which, and {unset} has them use the agent's own.")
        before = (f" The last daily pass failed on {when['09:00']['when']}, because the provider's "
                  "limit was reached. jobos hermes status says more.")
        asked = "when you ask it to."
        spoke = "by itself a few minutes after a meeting in which you spoke, and of any other "
        daily = f"in its daily pass, next on {noon}, or {asked}"
        turns_on = " This has it write one by itself after each meeting in which you spoke: "
        none, writes = "This meeting has no record", " Your agent writes one "
        over = f"{none}, and no other try follows.{writes}"
        for name, text, *commands in (
                ("failed", YET + spoke + asked + moon, get, unset),
                ("failed before", f"{YET}{spoke}{asked} The last run for a record failed on "
                 f"{when['09:00']['when']}. jobos hermes status says why.", "jobos hermes status"),
                ("failed, pass", YET + spoke + daily + moon, get, unset),
                ("next", f"{none} yet, and the next try comes at about {when['12:30']['minute']}."
                 + moon, get, unset),
                ("soon", f"{none} yet, and another try follows.{moon}", get, unset),
                ("at work", f"{none} yet. Your agent has been at work on it since "
                 f"{when['12:20']['minute']}.{moon}", get, unset),
                ("over", over + asked + moon, get, unset),
                ("over, last", over + asked + moon, get, unset),
                ("over, pass", over + daily + moon, get, unset),
                ("over, nothing failed", over + asked),
                ("over, off", YET + asked + turns_on + TURNS_ON, TURNS_ON),
                ("first at work", YET + spoke + asked), ("last at work", YET + spoke + asked),
                ("pass failed", YET + daily + before + turns_on + TURNS_ON, "jobos hermes status",
                 TURNS_ON),
                ("pass failed, off", f"{YET}in its daily pass or {asked}{before}",
                 "jobos hermes status"),
                ("pass failed, late", YET + asked), ("both failed", YET + spoke + daily + moon, get,
                                                     unset)):
            with self.subTest(case=name):
                self.assertEqual(self.seen[name], [[text, commands]])

    def test_nothing_is_claimed_where_the_server_does_not_say_how_the_agent_stands(self):
        self.assertEqual(self.seen["silent"], [])

    def test_only_a_meeting_that_is_over_and_has_all_its_words_and_no_record_has_the_line(self):
        self.assertEqual(self.seen["written"], [])
        for name in ("may go on", "more to come", "nothing said"):
            self.assertNotIn("record", str(self.seen[name]), name)
        self.assertEqual(self.seen["came"], [])
        self.assertNotIn("record", str(self.seen["elsewhere"]))

    def test_of_a_record_that_the_person_removed_it_says_so(self):
        self.assertEqual(self.seen["gone"], [[REMOVED + " Your agent writes one again when you "
                                              "ask it to.", []]])
        self.assertEqual(self.seen["gone, nobody"], [[REMOVED, []]])

    def test_the_list_says_nothing_of_it(self):
        self.assertNotIn("record", self.seen["list"])

    def test_a_record_that_was_asked_for_comes_by_itself_also_on_a_day_that_is_over(self):
        self.assertEqual(self.seen["past"], self.seen["gone"])
        self.assertEqual(self.seen["alone"], [self.seen["gone"], False],
                         "no word of an answer that did not come")
        self.assertEqual(self.seen["asked"],
                         [[], "Asked for", "Asked for", "The agent was asked for it."])

    def test_the_command_can_be_marked_while_the_page_asks_again(self):
        self.assertEqual(self.seen["marked"], ["jobos", True])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Titles(Kept):
    STEPS = Kept.STEPS + """
    seen.first = over();
    for (const name of NAMES) {
      seen[name] = await pick(name);
    }
    await opened("job=acme&view=timeline&client=" + WHO.tower + "&at=" + /*OUTSIDE*/);
    seen.outside = over();
    await pick("older");
    await opened("job=acme&view=timeline&day=2026-03-10");
    seen.unchosen = over();
    await opened("job=acme&view=timeline");
    await until("the meetings", function () { return tower().length > 5; });
    await pick("markup");
    await call("removes", "markup");
    await call("removes", "hebrew");
    seen.gone = await next();
    await pick("none");
    await call("writes", "none", "Late <i>title</i>", "It came late.");
    seen.came = await next();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "OUTSIDE": at("04:30")}

    def test_the_list_has_the_title_of_each_record_and_nothing_for_a_meeting_without_one(self):
        self.assertEqual(self.seen["first"]["titles"],
                         {**TITLES, "none": None, "laptop": None})

    def test_over_the_words_of_a_meeting_stands_its_title(self):
        self.assertIsNone(self.seen["first"]["over"])
        for name in SPANS:
            with self.subTest(meeting=name):
                seen = self.seen[name]
                self.assertEqual((seen["over"], seen["words"]),
                                 (TITLES.get(name), [f"The words of {name}."]))
        self.assertIsNone(self.seen["laptop"]["over"])

    def test_no_title_stands_there_where_no_meeting_is_chosen(self):
        for name in ("outside", "unchosen"):
            self.assertEqual((self.seen[name]["over"], self.seen[name]["words"]), (None, []), name)

    def test_a_title_is_text_and_not_markup(self):
        for name in ("first", "markup", "came"):
            self.assertEqual(self.seen[name]["markup"], 0, name)
            self.assertTrue(self.seen[name]["tab"].startswith("JobOS: Acme Ltd"), "it ran")

    def test_a_record_that_is_removed_takes_its_title_along_with_the_next_answer(self):
        gone = self.seen["gone"]
        self.assertEqual(gone["titles"], {**TITLES, "markup": None, "hebrew": None, "none": None,
                                          "laptop": None})
        self.assertEqual((gone["over"], gone["words"]), (None, ["The words of markup."]))

    def test_a_record_that_is_written_meanwhile_brings_its_title(self):
        came = self.seen["came"]
        self.assertEqual((came["titles"]["none"], came["over"]), ("Late <i>title</i>",) * 2)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Deleted(Kept):
    """The page is open on the day before, which is over, and is asked nothing of by itself."""

    BUDGET = 1_200_000

    STEPS = Kept.STEPS + """
    function stands() {
      return {
        titles: Array.from(tower()).map(function (one) {
          const title = one.querySelector(".titled");
          return title && title.textContent;
        }),
        over: over().over, words: over().words, record: byId("record").textContent,
        shown: shows(byId("record"))
      };
    }
    async function passes() {
      asked.length = 0;
      await later();
      return Object.assign(stands(), {
        asked: Array.from(new Set(asked.map(function (one) { return one[0]; }))).sort()
      });
    }
    await opened("job=acme&view=timeline&day=2026-03-13");
    await until("the meetings", function () { return tower().length > 5; });
    seen.unchosen = await passes();
    await pick("older");
    seen.before = await passes();
    await call("removes", "older");
    seen.removed = await passes();
    seen.after = await passes();

    await pick("markup");
    await after(function () { byId("record").querySelector("a").click(); });
    seen.day = [byId("day").value, words().at];
    byId("record").querySelector("a").focus();
    await call("deletes", "04:00", "04:20");
    seen.deleted = await passes();
    seen.focus = document.activeElement.id;
    seen.text = document.body.textContent.indexOf("nobody") >= 0;
    """

    @classmethod
    def deletes(cls, first, after):
        """The owner deletes what was recorded from one time to another."""
        archive, state = Archive(cls.root), cls.root / "state"
        made = deletion.Deletions(
            cls.store, archive,
            meetings.Pass(cls.store, archive,
                          maker=transcribe.Maker(cls.store, archive, state, {})),
            state, clock=lambda: cls.NOW)
        asked = {"from": at(first), "to": at(after)}
        # It looks for pictures of the job in the temporary directory as well.
        with mock.patch.object(tempfile, "tempdir", str(cls.root)):
            removed = made.by_owner("acme", {**asked, "dry": True})["removed"]
            made.by_owner("acme", {**asked, "within": removed})

    LISTED = [TITLES["markup"], TITLES["long"], TITLES["hebrew"], None, None, TITLES["older"]]

    def test_a_record_that_is_removed_is_gone_within_the_minute_with_its_title(self):
        before, removed = self.seen["before"], self.seen["removed"]
        self.assertEqual((before["titles"], before["over"]), (self.LISTED, TITLES["older"]))
        self.assertIn(TEXTS["older"], before["record"])
        self.assertEqual((removed["titles"], removed["over"]), ([*self.LISTED[:5], None], None))
        self.assertNotIn(TEXTS["older"], removed["record"])
        self.assertEqual((removed["shown"], removed["words"]), (False, ["The words of older."]))

    def test_one_that_a_deletion_takes_goes_with_the_meeting_and_its_words(self):
        deleted = self.seen["deleted"]
        self.assertEqual(deleted["titles"], [*self.LISTED[1:5], None])
        self.assertEqual((deleted["over"], deleted["words"], deleted["shown"]), (None, [], False))
        self.assertFalse(self.seen["text"], "a word of it is somewhere on the page")
        self.assertEqual(self.seen["focus"], "title", "the keyboard's place was in it")

    def test_a_moment_leads_to_it_in_the_day_that_is_shown(self):
        self.assertEqual(self.seen["day"], ["2026-03-13", str(at("04:07"))])

    def test_a_day_that_is_over_is_asked_for_only_once_its_record_is_another_one(self):
        """Every minute the page asks for the open tasks and the computers, whatever it shows, and
        for the downloads."""
        always = ["clients", "downloads", "tasks"]
        for name in ("unchosen", "after"):
            self.assertEqual(self.seen[name]["asked"], always, name)
        self.assertEqual(self.seen["before"]["asked"], sorted([*always, "record"]))
        self.assertLessEqual({"meetings", "timeline", self.ids["older"]},
                             set(self.seen["removed"]["asked"]))


class Sized(Kept):
    """The titles and the records in a window of the size `WINDOW`. No Chrome has a window narrower
    than 500 pixels, so the page is made as wide as `PAGE` in one."""

    TEXTS = {**TEXTS, "long": "\n".join(["W" * 700, "- " + "W" * 700, "```", "W" * 700, "```"])}

    WINDOW, PAGE = (1280, 800), None
    BUDGET = 300_000

    MEASURED = """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    const wide = /*PAGE*/ || document.documentElement.clientWidth;
    /* What stands beyond the page, or is wider than what holds it. A title that is cut is. */
    function beyond() {
      return Array.from(document.querySelectorAll("#meetings *, #within *, .transcript *"))
        .filter(function (one) {
          const box = one.getBoundingClientRect();
          return shows(one) && (box.left < -0.5 || box.right > wide + 0.5 ||
            one.scrollWidth > one.clientWidth + 1 && !one.matches(".titled") &&
              getComputedStyle(one).display !== "inline");
        }).map(function (one) { return one.localName + "." + one.className; });
    }
    function lines(element) {
      return element.getBoundingClientRect().height /
        parseFloat(getComputedStyle(element).lineHeight);
    }
    """

    STEPS = Kept.STEPS + MEASURED + """
    seen.list = Array.from(document.querySelectorAll("#meetings .titled")).map(lines);
    seen.cut = Array.from(document.querySelectorAll("#meetings .titled")).map(function (one) {
      return one.scrollWidth > one.clientWidth;
    });
    seen.beyond = {};
    for (const name of ["markup", "long", "hebrew"]) {
      await pick(name);
      seen.beyond[name] = beyond();
      seen[name] = lines(document.querySelector("#told .titled"));
    }
    await pick("long");
    await sleep(600);
    byId("record").querySelector("button").click();
    seen.beyond.whole = beyond();
    seen.page = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    """

    @classmethod
    def given(cls):
        return {**super().given(), "PAGE": cls.PAGE}

    @classmethod
    def opened(cls):
        def started(words, **more):
            return subprocess.Popen(
                [words[0], "--window-size={},{}".format(*cls.WINDOW), *words[1:]], **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    def lies(self):
        self.assertEqual(self.seen["beyond"],
                         dict.fromkeys(("markup", "long", "hebrew", "whole"), []))
        self.assertEqual(self.seen["page"], 0, "it can be moved to the side")
        for each in (*self.seen["list"], *(self.seen[name] for name in ("markup", "long"))):
            self.assertLess(each, 1.5, "a title takes one line")
        self.assertEqual(self.seen["cut"][1:3], [True, False], "and is cut where it is wider")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    WINDOW, PAGE = (500, 844), 390

    def test_all_is_within_the_page_at_390_pixels_and_each_title_has_one_line(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    def test_all_is_within_the_page_at_1280_pixels_and_each_title_has_one_line(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OfADay(Working):
    """The invented Tuesday and the day before have a record each, and so has a day on which nothing
    was recorded. The page goes by UTC, an hour behind the times of the Tuesday, and its sign-in
    only reads."""

    BUDGET = 1_200_000
    WROTE = on_tuesday("18:25")
    TITLE = f"Returns {MARKUP}"
    NOTES = {"2026-03-10": (TITLE, "\n".join([
                 "- From [08:02](jobos:2026-03-10T08:02) the **rules** for the returns",
                 f"- <b>Then</b> the shelves, {ADDRESS}"])),
             "2026-03-09": ("The day before", LONG),
             "2026-03-01": ("A Sunday", "Nothing was done.")}

    STEPS = """
    const view = byId("view-work");
    const steps = window.fetch;
    let questions = [];
    let halted = null;
    window.fetch = async function (address, more) {
      const url = new URL(address, location.href);
      questions.push(url.pathname.split("/").pop() + url.search);
      if (halted && url.pathname.indexOf("/work") > 0) {
        await halted;
      }
      return steps(address, more);
    };
    function read() {
      const place = view.querySelector(".record");
      if (!place || !place.getClientRects().length) {
        return null;
      }
      const more = place.querySelector("button");
      return {
        title: place.querySelector("h2").textContent,
        line: place.querySelector(".hint").textContent,
        text: place.querySelector(".answer").textContent,
        more: more.hidden ? null : more.textContent,
        links: leads("#view-work .record"), markup: place.querySelectorAll("b, img").length,
        top: place.getBoundingClientRect().bottom <=
          view.querySelector(".said").getBoundingClientRect().top,
        high: place.querySelector("h2").getBoundingClientRect().height,
        weights: Array.from(view.querySelectorAll(".record .titled, .worked h2")).map(
          function (one) { return getComputedStyle(one).fontWeight; })
      };
    }
    async function goes(name) {
      await after(function () {
        Array.from(view.querySelectorAll(".days button")).filter(function (one) {
          return one.textContent === name;
        })[0].click();
      });
      return read();
    }
    async function minute() {
      questions = [];
      await sleep(61000);
      return [read(), questions.filter(function (one) { return /^(record|work)/.test(one); })];
    }
    seen.day = read();
    let goOn = null;
    halted = new Promise(function (resolve) { goOn = resolve; });
    Array.from(view.querySelectorAll(".days button")).filter(function (one) {
      return one.textContent === "Week";
    })[0].click();
    await sleep(300);
    seen.awaited = read();
    halted = null;
    goOn();
    await sleep(500);
    await goes("Day");
    seen.week = await goes("Week");
    seen.month = await goes("Month");
    seen.again = await goes("Day");
    seen.before = await goes("\u2190");
    seen.empty = await goes("\u2190");
    await opened("job=acme&view=work&date=2026-03-01");
    seen.sunday = [read(), stands("#view-work .worked")];
    await opened("job=acme&view=work&piece=1&date=2026-03-10");
    seen.piece = [read(), stands("#view-work .worked").length > 0];
    await opened("job=acme&view=work&date=2026-03-10");

    await after(function () { view.querySelector(".record a").click(); });
    seen.led = words();
    seen.moment = byId("moment").textContent;
    seen.there = [byId("record").hidden, byId("turns").children.length];
    await after(function () { history.back(); });
    seen.back = read();

    seen.minute = await minute();
    await does("writes");
    seen.written = await minute();
    view.querySelector(".record a").focus();
    await does("removes");
    seen.removed = await minute();
    seen.focus = document.activeElement.id;
    await opened("job=acme&view=work&date=2026-03-09");
    seen.past = read().title;
    await does("removes");
    seen.gone = await minute();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.notes.clock = lambda: cls.WROTE
        for day, (title, text) in cls.NOTES.items():
            cls.note(day, title, text)

    @classmethod
    def note(cls, day, title, text):
        cls.store.notes.write("acme", {"kind": "day", "day": day, "title": title, "text": text})

    @classmethod
    def writes(cls):
        cls.note("2026-03-10", "Anew", "At [08:03](jobos:2026-03-10T08:03) it began.")

    @classmethod
    def removes(cls):
        cls.store.notes.remove("acme", cls.store.notes.last_day("acme")["id"])

    def test_the_record_of_a_day_stands_over_what_the_day_went_to(self):
        for name in ("day", "again", "back"):
            seen = self.seen[name]
            self.assertEqual((seen["title"], seen["top"], seen["more"]), (self.TITLE, True, None))
            self.assertTrue(seen["line"].startswith("Your agent wrote this on "), seen["line"])
            self.assertIn(self.written("18:25"), seen["line"])
            self.assertLess(seen["high"], 40, "the title takes one line")
            self.assertGreater(len(seen["weights"]), 1)
            self.assertEqual(len(set(seen["weights"])), 1, "it is a heading like the others")
        before = self.seen["before"]
        self.assertEqual((before["title"], before["more"]), ("The day before", "Show all"))
        self.assertTrue(LONG.startswith(before["text"][:-2]))
        self.assertEqual(self.seen["sunday"][0]["text"], "Nothing was done.")
        self.assertTrue(self.seen["sunday"][1], "the view says that nothing was recorded")

    def test_a_week_a_month_a_piece_of_work_and_a_day_without_one_have_none(self):
        for name in ("week", "month", "empty", "awaited"):
            self.assertIsNone(self.seen[name], name)
        self.assertEqual(self.seen["piece"], [None, True])

    def test_it_is_text_but_for_a_moment_that_leads_to_the_timeline(self):
        seen = self.seen["day"]
        self.assertEqual(seen["text"], "From 08:02 the rules for the returns"
                                       f"<b>Then</b> the shelves, {ADDRESS}")
        self.assertEqual((seen["markup"], [says for says, _ in seen["links"]]), (0, ["08:02"]))
        self.assertEqual(seen["links"][0][1]["day"], "2026-03-10", "the link itself names the day")
        led = self.seen["led"]
        self.assertEqual((led["view"], led["day"], led["at"], led["date"]),
                         ("timeline", "2026-03-10", str(on_tuesday("09:02")), "2026-03-10"))
        self.assertIn(self.written("09:02"), self.seen["moment"])

    def test_each_minute_it_is_asked_for_and_the_day_is_not(self):
        day = "record?day=2026-03-10"
        self.assertEqual(self.seen["minute"], [self.seen["day"], [day]])
        self.assertEqual((self.seen["written"][0]["title"], self.seen["written"][0]["text"]),
                         ("Anew", "At 08:03 it began."))

    def test_one_that_is_removed_is_gone_within_the_minute_also_on_a_day_that_is_over(self):
        self.assertIsNone(self.seen["removed"][0])
        self.assertEqual(self.seen["focus"], "title", "the keyboard's place was in it")
        self.assertEqual(self.seen["past"], "The day before")
        self.assertIsNone(self.seen["gone"][0])


if __name__ == "__main__":
    unittest.main()
