"""The page's view that finds words, in a headless Chrome.

What the server finds is held by the tests of its two searches. Here the view asks for it and shows
it: the places with their times, the words marked in them, the way to the timeline and back, and
what the server has not searched. The words of the recorded screens are written into the records of
a class, as the server's own reading writes them. What was said is answered by a function of the
tests (`saying`), in the form that the request `said` has.

The page is driven as in `tests/test_page_settings_browser.py`. Where a sentence of the view is one
that a command prints as well, the test holds the two against each other.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import itertools
import re
import subprocess
import tempfile
import threading
import time
import types
import unittest
from unittest import mock
from urllib.parse import parse_qs

from jobos import ring
from jobos.server import (app, deletion, meetings, notes, page, text_api, text_cli, text_engines,
                          text_search, transcribe)
from jobos.server.archive import Archive
from tests import test_page_browser
from tests.clock_case import NOBODYS_ZONE
from tests.taking_case import overseen
from tests.test_page2_bars import DAY, clock, painted
from tests.test_page2_sight import Sized
from tests.test_page_browser import MARKUP, chrome
from tests.test_page_clock_browser import BEHIND, MADE_UP
from tests.test_page_settings_browser import HOUR, Settled
from tests.test_page_tasks_browser import filed
from tests.test_picture_to_come import report
from tests.test_server_tasks import Clock

ENGINE = "example 1.0"
SIZE = [1920, 1080]
WAITS, FAILED = "waits", "failed"

LACKS = "No text recognition is installed. Install it with: example-installer <b>rapidocr</b>"
UNREACHABLE = ("The JobOS server does not answer. Start it with jobos server run, then choose "
               "\"Open the page of today\" in the menu of JobOS's icon, if there is one, or run "
               "jobos server page and use the address that it prints.")


def line(text, top=100, left=100, width=90, height=18):
    return {"text": text, "left": left, "top": top, "width": width, "height": height}


def lines(texts):
    """The lines of a picture. Those that are given as their text stand below each other."""
    return [line(one, 40 * place) if isinstance(one, str) else one
            for place, one in enumerate([texts] if isinstance(texts, str) else texts)]


def met(client, *turns, more=0):
    """A place in a meeting as the request `said` gives it. Each turn has its moment, who spoke and
    what was said, and lasts for four seconds."""
    given = [{"start": at, "end": at + 4, "side": side, "text": text} for at, side, text in turns]
    return {"client": client, "meeting": "20260314T0800-3fa2b1", "from": given[0]["start"],
            "to": given[-1]["end"], "at": given[0]["start"], "turns": given, "more_turns": more}


def saying(places, missing):
    """What answers the request `said`, in the place of the server's own function: those of these
    places, the newest first, whose turns have every word, twenty at a time. `missing` has what it
    says of the meetings that are not searched, by the question."""
    def owner(handler, method, path, query):
        if method != "GET" or not path.endswith("/said"):
            return None
        asked = {key: values[0] for key, values in parse_qs(query).items()}
        words = notes.compared(asked["words"]).split()
        found = [place for place in places if all(
            word in notes.compared("\n".join(turn["text"] for turn in place["turns"]))
            for word in words)] if "/jobs/acme/" in path else []
        first = int(asked.get("next", 0))
        return 200, {"places": found[first:first + 20],
                     "next": str(first + 20) if len(found) > first + 20 else None,
                     "missing": missing.get(asked["words"], NO_MEETINGS)}
    return owner


NO_MEETINGS = {"meetings": 0, "without": 0, "open": 0, "sentence": None}


class Searched(Settled):
    """A computer that recorded from 8:00 to 9:00, with the words that a class writes (`words`) and
    those that it has said in meetings (`said`), and the view that finds them."""

    START = "job=acme&view=search"
    MISSING = {}        # what the request `said` says of the meetings, by the question
    SETTINGS = {}       # those of the server
    LACKS = None        # the sentence that says what the reading of the screens lacks
    NOW = DAY + 10 * HOUR

    BEGIN = Settled.BEGIN + """
    /* Every address that the page asked for, and what stands in the place of an answer, by the last
       word of the address: the status and the body of one, or null where none comes. */
    const requests = [];
    const instead = {};
    const before = window.fetch;
    window.fetch = function (address, more) {
      const url = new URL(address, location.href);
      const name = url.pathname.split("/").pop();
      requests.push(url.pathname + url.search);
      if (name in instead) {
        return instead[name]
          ? Promise.resolve(new Response(instead[name][1], { status: instead[name][0] }))
          : Promise.reject(new TypeError("no answer"));
      }
      return before.call(window, address, more);
    };
    /* A browser says which elements are in sight when it draws a frame, and this one draws none
       while the time of the page runs ahead. A class that needs to know it has `frame` say so. */
    const watching = [];
    window.IntersectionObserver = class {
      constructor(heard) {
        this.heard = heard;
        this.seen = new Map();
        watching.push(this);
      }
      observe(element) {
        this.seen.set(element, null);
      }
      disconnect() {
        this.seen.clear();
      }
    };
    function inSight(element) {
      const box = element.getBoundingClientRect();
      return box.width > 0 && box.bottom > 0 && box.top < document.documentElement.clientHeight;
    }
    function frame() {
      watching.forEach(function (one) {
        const news = Array.from(one.seen.keys()).map(function (element) {
          return { target: element, isIntersecting: inSight(element) };
        }).filter(function (entry) {
          return one.seen.get(entry.target) !== entry.isIntersecting;
        });
        news.forEach(function (entry) { one.seen.set(entry.target, entry.isIntersecting); });
        if (news.length) {
          one.heard(news);
        }
      });
    }
    function one(selector) {
      return byId("view-search").querySelector(selector);
    }
    function every(selector) {
      return Array.from(byId("view-search").querySelectorAll(selector));
    }
    function field() {
      return one("input[type=text]");
    }
    /* When is searched: the choices that are there with the one that is chosen first, and the day
       that stands in its field. */
    function when() {
      const all = every(".period label").filter(function (label) { return !label.hidden; });
      const texts = all.map(function (label) { return label.textContent.trim(); });
      const chosen = all.findIndex(function (label) { return label.firstChild.checked; });
      return [texts[chosen]].concat(texts, one("input[type=date]").value);
    }
    function choose(text) {
      every(".period label").filter(function (label) {
        return !label.hidden && label.textContent.trim().indexOf(text) === 0;
      })[0].firstChild.click();
      return rested();
    }
    function onDay(day) {
      one("input[type=date]").value = day;
      one("input[type=date]").dispatchEvent(new Event("change", { bubbles: true }));
      return rested();
    }
    /* A text of the view with its marked words between brackets. */
    function marks(element) {
      return element && Array.from(element.childNodes).map(function (part) {
        return part.nodeType === Node.TEXT_NODE ? part.data
          : part.tagName === "MARK" ? "[" + part.textContent + "]" : marks(part);
      }).join("");
    }
    /* From when to when, as the reader's language writes it, with the page's word between. */
    function lasts(from, to, zone) {
      return new Intl.DateTimeFormat(undefined,
        { dateStyle: "medium", timeStyle: "short", timeZone: zone, hourCycle: "h23" })
        .formatRange(from * 1000, to * 1000).replace(/\\s*\\u2013\\s*/u, " to ");
    }
    /* What has the keyboard's place: the field, a place by its number, or an id or a text. */
    function placed() {
      const place = document.activeElement;
      return place === field() ? "field" : every(".place").indexOf(place) >= 0
        ? every(".place").indexOf(place) : place.id || place.textContent;
    }
    /* What stands in one of the two lists. */
    function stood(list) {
      return {
        head: list.querySelector("h2").textContent,
        count: list.querySelector(".count").textContent,
        places: Array.from(list.querySelectorAll(".place")).map(function (place) {
          return {
            words: Object.fromEntries(new URLSearchParams(place.getAttribute("href").slice(1))),
            when: place.querySelector(".when").textContent,
            computer: place.querySelector(".computer").textContent,
            title: marks(place.querySelector(".title")),
            lines: Array.from(place.querySelectorAll(".lines li")).map(marks),
            more: place.querySelector(".more").textContent
          };
        }),
        older: list.querySelectorAll(".older:not([hidden])").length,
        trouble: list.querySelector(".trouble").textContent,
        read: Array.from(list.querySelectorAll(".read p")).map(
          function (one) { return one.textContent; }),
        shown: list.hidden ? 0 : 1
      };
    }
    /* What stands in the section on a day or on another stretch, and null where none is chosen. */
    function then() {
      const block = one(".then");
      const text = block.querySelector("pre");
      return block.hidden ? null : {
        open: block.open, text: block.open && !text.parentNode.hidden ? text.textContent : null,
        says: Array.from(block.querySelectorAll("[role=status] p")).map(
          function (one) { return one.textContent; }),
        trouble: block.querySelector(".trouble").textContent
      };
    }
    /* What stands in the view, and what was asked for since the last look at it: the list of the
       screens, and that of the meetings as `said`. */
    function stands() {
      const lists = every(".found").map(stood);
      return Object.assign({}, lists[0], {
        said: lists[1], then: field() && then(), field: field() && field().value,
        when: field() && when(),
        placed: placed(), words: words(), title: byId("title").textContent, tab: document.title,
        requests: requests.splice(0)
      });
    }
    async function rested() {
      await sleep(500);
      return stands();
    }
    /* Enter in the field. `more` has what else is so when the key is pressed. */
    function enter(more) {
      field().dispatchEvent(new KeyboardEvent("keydown", Object.assign(
        { key: "Enter", bubbles: true, cancelable: true }, more)));
    }
    async function asks(text) {
      field().value = text;
      enter();
      return rested();
    }
    await begun();
    await until("the field", field);
    await sleep(300);
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(text_engines, "choose", lambda settings: (None, cls.LACKS))
        # The first answer holds, also where the server has a function of its own for it.
        cls.instead(app, "OWNERS", (saying(cls.said(), cls.MISSING), *app.OWNERS))
        cls.words()

    @classmethod
    def words(cls):
        """Write what stood on the screens."""

    @classmethod
    def said(cls):
        """The places in meetings, the newest first (`met`)."""
        return []

    @classmethod
    def read(cls, key, begins, *pictures):
        """Have the pictures of a recording read, which began at a time of the day. Each is a tuple:
        the second of the recording at which its stretch begins, and its lines, `WAITS` or `FAILED`.
        A third value is the second at which it was taken, where that is another one. The last
        stretch goes to the end of the recording's five minutes."""
        start = DAY + clock(begins)
        begun = {"client": cls.who[key], "name": ring.segment_name("v", start), "sha256": "0" * 64}
        since = [round(1000 * picture[0]) for picture in pictures]
        taken = [round(1000 * picture[2]) if len(picture) > 2 else at
                 for picture, at in zip(pictures, since)]
        chosen = [[at, first, last, 2 if picture[1] == WAITS else 1] for at, first, last, picture
                  in zip(taken, since, [*since[1:], 300_000], pictures)]
        read = [[at, None if picture[1] == FAILED else lines(picture[1])]
                for at, picture in zip(taken, pictures) if picture[1] != WAITS]
        if not cls.store.screen_text.write(begun, ENGINE, size=SIZE, chosen=chosen, read=read):
            raise AssertionError(f"the records have no recording of {key} at {begins}")

    @classmethod
    def load(cls):
        cls.service.settings = cls.SETTINGS
        cls.service.clock = lambda: cls.NOW
        super().load()

    def places(self, step):
        return self.seen[step]["places"]

    def queries(self, step, name):
        """What the page asked the request `name` for in a step."""
        return [address.partition("?")[2] for address in self.seen[step]["requests"]
                if address.partition("?")[0] == f"/v1/owner/jobs/acme/{name}"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Asking(Searched):
    """The question, and the places that answer it."""

    SET = {"zone": NOBODYS_ZONE}

    STEPS = """
    seen.first = stands();
    seen.attributes = ["autocomplete", "spellcheck", "autocapitalize", "name"].map(
      function (name) { return field().getAttribute(name); });
    seen.label = [document.querySelector("label[for=" + field().id + "]").textContent,
                  byId(field().getAttribute("aria-describedby")).textContent];
    const entries = history.length;

    field().value = "budget";
    enter({ isComposing: true });
    field().dispatchEvent(new KeyboardEvent("keydown", { key: "t", bubbles: true }));
    seen.composing = await rested();
    seen.found = await asks("  Budget ");
    field().value = "north\\tBUDGET";
    one("button").click();
    seen.both = await rested();
    seen.none = await asks("budget nowhere");
    seen.alone = await asks("nowhere");
    seen.once = await asks("title-only");
    seen.fourth = await asks("fourfold");
    seen.markup = await asks("onerror");
    seen.inside = every("b, script, .words img").length;
    seen.empty = await asks("   ");
    seen.last = await asks("budget");
    seen.entries = history.length - entries;
    seen.kept = JSON.stringify(Object.assign({}, sessionStorage, localStorage));
    seen.lasts = [[300, 480], [0, 60]].map(function (ends) {
      return lasts(/*FIRST*/ + ends[0], /*FIRST*/ + ends[1], ZONE); });
    seen.short = writes(/*FIRST*/ + 600, ZONE).when;
    """

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["north.md - Notes", "The BUDGET of the north", "Nothing"]),
                 (60, ["north.md - Notes", "An empty page"]))
        cls.read("laptop", "08:05", (0, ["ledger.csv - Table", "budget 1", "budgets 2",
                                         "a (budget) 3", "budget 4", "budget 5"], 7.204),
                 (180.5, "An empty page"))
        cls.read("laptop", "08:10", (0, ["title-only.txt"]), (10, [MARKUP, f"a {MARKUP} b"]),
                 (20, "An empty page"), (30, ["Notes", *(f"fourfold {one}" for one in range(4))]),
                 (40, "An empty page"))

    @classmethod
    def given(cls):
        return {"FIRST": DAY + 8 * HOUR}

    def test_the_field_has_the_keyboards_place_when_the_view_comes_into_sight_without_places(self):
        first = self.seen["first"]
        self.assertEqual((first["placed"], first["field"], first["shown"]), ("field", "", 0))
        self.assertEqual(first["title"], "Acme Ltd, Search")

    def test_nothing_is_asked_for_before_the_first_question(self):
        """But for the applications among which a person can choose."""
        asked = {address.partition("?")[0] for address in self.seen["first"]["requests"]}
        self.assertEqual(asked, {"/v1/owner/jobs", "/v1/owner/jobs/acme/tasks",
                                 "/v1/owner/clients", "/v1/owner/jobs/acme/front"} & asked)
        self.assertEqual(self.queries("first", "front"), ["applications=1"])

    def test_the_field_says_what_it_is_for_and_the_browser_keeps_and_checks_nothing_of_it(self):
        """A browser can offer what was typed before, and send what it checks for its spelling to
        its maker."""
        self.assertEqual(self.seen["attributes"], ["off", "false", "none", None])
        label, hint = self.seen["label"]
        self.assertIn("within a minute", hint)
        self.assertEqual(label, "Words to look for")
        self.assertIn("inside of a longer one, whatever its case", hint)

    def test_enter_and_the_button_ask_and_the_words_are_cut_at_their_blanks(self):
        self.assertEqual(self.queries("found", "search"), ["words=Budget"])
        self.assertEqual(self.queries("both", "search"), ["words=north+BUDGET"])

    def test_another_key_or_enter_that_ends_a_composition_asks_nothing(self):
        """With an input method Enter takes over the word that it proposes."""
        self.assertEqual(self.seen["composing"]["requests"], [])

    def test_the_places_come_with_the_newest_first_and_with_their_number(self):
        found = self.seen["found"]
        self.assertEqual(found["count"], "“Budget” stood on the screen 2 times, the newest first.")
        self.assertEqual([place["title"] for place in found["places"]],
                         ["ledger.csv - Table", "north.md - Notes"])
        self.assertEqual((found["older"], found["trouble"]), (0, ""))

    def test_a_place_has_its_day_and_its_time_by_the_clock_of_the_job(self):
        self.assertEqual([place["when"] for place in self.places("found")], self.seen["lasts"])

    def test_what_stood_there_for_less_than_a_minute_has_one_time(self):
        self.assertEqual([place["when"] for place in self.places("once")], [self.seen["short"]])

    def test_the_words_are_marked_in_the_lines_and_in_the_title(self):
        self.assertEqual([place["lines"] for place in self.places("found")],
                         [["[budget] 1", "[budget]s 2", "a ([budget]) 3"],
                          ["The [BUDGET] of the north"]])
        self.assertEqual([(place["title"], place["lines"]) for place in self.places("both")],
                         [("[north].md - Notes", ["The [BUDGET] of the [north]"])])
        self.assertEqual([(place["title"], place["lines"]) for place in self.places("once")],
                         [("[title-only].txt", [])])

    def test_the_lines_that_are_not_given_are_counted(self):
        self.assertEqual([place["more"] for place in self.places("found")], ["2 more lines", ""])
        self.assertEqual([place["more"] for place in self.places("fourth")], ["1 more line"])

    def test_the_number_is_said_in_a_sentence_also_where_nothing_was_found(self):
        for step, sentence in (
                ("both", "“north” and “BUDGET” stood on the screen together once."),
                ("once", "“title-only” stood on the screen once."),
                ("none", "No screen showed “budget” and “nowhere” together."),
                ("alone", "No screen showed “nowhere”.")):
            with self.subTest(step=step):
                self.assertEqual(self.seen[step]["count"], sentence)
        self.assertEqual((self.places("none"), self.places("alone")), ([], []))

    def test_what_stood_on_a_screen_is_text_and_not_markup(self):
        marked = MARKUP.replace("onerror", "[onerror]")
        [place] = self.places("markup")
        self.assertEqual((place["title"], place["lines"]), (marked, [f"a {marked} b"]))
        self.assertEqual(self.seen["inside"], 0)
        self.assertEqual(self.seen["markup"]["tab"], "JobOS: Acme Ltd, Search")

    def test_a_place_is_a_link_to_the_very_moment_of_its_picture(self):
        """The timeline shows the picture that was read, which the whole second need not give."""
        self.assertEqual([place["words"] for place in self.places("found")], [
            {"job": "acme", "view": "timeline", "client": self.who["laptop"], "at": f"{at}"}
            for at in (f"{DAY + 8 * HOUR + 307}.204", f"{DAY + 8 * HOUR}.000")])

    def test_an_empty_field_asks_for_nothing_and_takes_the_places_away(self):
        empty = self.seen["empty"]
        self.assertEqual((empty["requests"], empty["places"], empty["shown"]), ([], [], 0))
        self.assertEqual((len(self.places("last")), self.seen["last"]["shown"]), (2, 1))

    def test_what_was_searched_for_is_in_no_address_and_in_nothing_that_the_browser_keeps(self):
        self.assertEqual(self.seen["entries"], 0)
        for step in ("found", "both", "none", "last"):
            with self.subTest(step=step):
                self.assertEqual(self.seen[step]["words"], {"job": "acme", "view": "search"})
                self.assertNotRegex(self.seen[step]["tab"].lower(), "budget|north")
        self.assertNotRegex(self.seen["kept"].lower(), "budget|north|nowhere")

    def test_everything_that_was_recorded_is_searched_at_first(self):
        self.assertEqual(self.seen["first"]["when"],
                         ["All that was recorded", "All that was recorded", "One day", ""])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Marked(Searched):
    """What is marked is what the server compares: a word inside of a longer one, whatever its case
    and in whichever form a letter with an accent is written."""

    # A line of a screen, the words that are looked for, and the line as it is marked.
    CASES = [
        ("Straße 7 and STRASSE 8", "strasse", "[Straße] 7 and [STRASSE] 8"),
        ("a Maß of it", "s", "a Ma[ß] of it"),
        ("Cafe\u0301 and caf\u00e9 and cafe", "CAF\u00c9", "[Cafe\u0301] and [caf\u00e9] and cafe"),
        ("Cafe\u0301 or cafe", "cafe", "Cafe\u0301 or [cafe]"),
        ("the \ufb01le of the FILE", "file", "the [\ufb01le] of the [FILE]"),
        ("\u039f\u0394\u039f\u03a3 and \u03bf\u03b4\u03cc\u03c2", "\u03bf\u03b4\u03bf\u03c2",
         "[\u039f\u0394\u039f\u03a3] and \u03bf\u03b4\u03cc\u03c2"),
        ("\u0130zmir and izmir", "\u0130zmir", "[\u0130zmir] and izmir"),
        ("s\u0131f\u0131r, SIFIR", "sifir", "s\u0131f\u0131r, [SIFIR]"),
        ("\u1e9e and ss", "ss", "[\u1e9e] and [ss]"),
        ("\u1112\u1161\u11ab\u1100\u1173\u11af", "\ud55c",
         "[\u1112\u1161\u11ab]\u1100\u1173\u11af"),
        ("x\u0301 is x", "x", "[x\u0301] is [x]"),
        ("aaaa banana", "ana aaa", "[aaaa] b[anana]"),
        ("one\u00a0two \U0001f600one", "one", "[one]\u00a0two \U0001f600[one]"),
        ("100% of a_b (c) [d] \\w", "% _ (c) \\w", "100[%] of a[_]b [(c)] [d] [\\w]"),
    ]

    STEPS = """
    seen.cases = [];
    for (const words of /*CASES*/) {
      seen.cases.push((await asks(words)).places.map(function (place) { return place.lines; }));
    }
    seen.found = (await asks("found-by-the-server")).places.map(
      function (place) { return place.lines; });
    """

    @classmethod
    def words(cls):
        # Each line is in a picture of its own, below a title that no other picture has and between
        # two that have neither, so that it is alone in a place of its own.
        titles = ("".join(one) for one in itertools.permutations("jkqv"))
        cls.read("laptop", "08:00", *(
            picture for number, (text, *_) in enumerate([*cls.CASES, ("a line that is found",)])
            for picture in ((10 * number, [next(titles), text]), (10 * number + 5, "..."))))
        shown = text_search._shown

        def given(texts, job, place, words, pairings):
            """The server's answer, with a line that has none of the words as the page sees it."""
            answer = shown(texts, job, place, words, pairings)
            if "found-by-the-server" in cls.asked_for:
                answer["lines"] = [{"text": "a line that is found", "box": [0, 0, 9, 9]}]
            return answer
        cls.instead(text_search, "_shown", given)
        search = text_search.search
        cls.asked_for = ""

        def asked(store, job, question, *more):
            cls.asked_for = question
            return search(store, job, "found" if question == "found-by-the-server" else question,
                          *more)
        cls.instead(text_search, "search", asked)

    @classmethod
    def given(cls):
        return {"CASES": [words for _, words, _ in cls.CASES]}

    def test_a_word_is_marked_wherever_the_server_compares_it_as_the_same(self):
        for (text, words, marked), found in zip(self.CASES, self.seen["cases"], strict=True):
            with self.subTest(words=words):
                self.assertTrue(all(notes.compared(word) in notes.compared(text)
                                    for word in words.split()), "the server finds it")
                self.assertIn([marked], found)

    def test_a_line_in_which_the_page_marks_nothing_is_there_all_the_same(self):
        self.assertEqual(self.seen["found"], [["a line that is found"]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Older(Searched):
    """Forty-five places, twenty of which come with an answer."""

    STEPS = """
    function counts(step) {
      return Object.assign(step, { titles: step.places.map(function (place) {
        return place.lines[0]; }) });
    }
    seen.newest = counts(await asks("page"));
    const older = one(".older");
    seen.says = older.textContent;
    older.focus();
    older.click();
    seen.further = counts(await rested());
    /* With a mouse, in a browser that gives a button that is clicked no keyboard's place. */
    field().focus();
    instead.search = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    older.click();
    seen.refused = counts(await rested());
    delete instead.search;
    older.click();
    older.click();
    seen.last = counts(await rested());
    seen.anew = counts(await asks("page"));
    """

    @classmethod
    def words(cls):
        for number, begins in enumerate(("08:00", "08:05")):
            cls.read("laptop", begins, *(
                (5 * second, ["Notes", f"page {30 * number + second // 2 + 1}"]
                 if second % 2 == 0 and 30 * number + second // 2 < 45 else "nothing")
                for second in range(60)))

    def numbers(self, step):
        return [int(re.search(r"\d+", title)[0]) for title in self.seen[step]["titles"]]

    def test_an_answer_has_twenty_places_and_the_button_brings_the_older_ones(self):
        self.assertEqual(self.numbers("newest"), list(range(45, 25, -1)))
        self.assertEqual(self.numbers("further"), list(range(45, 5, -1)))
        self.assertEqual(self.numbers("last"), list(range(45, 0, -1)), "each of them once")
        self.assertEqual([self.seen[step]["older"] for step in ("newest", "further", "last")],
                         [1, 1, 0])
        self.assertEqual(self.seen["says"], "Older ones")

    def test_the_number_says_that_there_are_more(self):
        self.assertEqual([self.seen[step]["count"] for step in ("newest", "further", "last")], [
            "“page” stood on the screen more than 20 times. These are the newest 20.",
            "“page” stood on the screen more than 40 times. These are the newest 40.",
            "“page” stood on the screen 45 times, the newest first."])

    def test_the_keyboards_place_goes_to_the_first_older_place_where_the_button_had_it(self):
        self.assertEqual(self.seen["further"]["placed"], 20)
        self.assertEqual(self.seen["last"]["placed"], "field")

    def test_where_the_older_ones_do_not_come_the_others_stay_and_the_button_too(self):
        refused = self.seen["refused"]
        self.assertEqual(self.numbers("refused"), self.numbers("further"))
        self.assertEqual((refused["trouble"], refused["older"], refused["count"]),
                         ("The server answered: the disk is full.", 1,
                          self.seen["further"]["count"]))
        self.assertEqual(self.seen["last"]["trouble"], "")

    def test_a_question_begins_with_the_newest_again(self):
        self.assertEqual(self.numbers("anew"), self.numbers("newest"))
        self.assertEqual(self.queries("anew", "search"), ["words=page"])

    def test_how_far_the_screens_are_read_is_asked_for_once_and_stays(self):
        read = self.seen["newest"]["read"]
        self.assertTrue(read)
        for step in ("further", "refused", "last"):
            with self.subTest(step=step):
                self.assertEqual(self.seen[step]["read"], read)
                self.assertEqual(self.queries(step, "text"), [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Waiting(Searched):
    """Answers that are late, refused, broken off or not wanted any more."""

    STEPS = """
    let release = null;
    function held() {
      late.search = new Promise(function (resolve) { release = resolve; });
    }
    held();
    seen.looking = await asks("budget");
    late.search = null;
    seen.second = await asks("page");
    release();
    seen.overtaken = await rested();
    held();
    await asks("budget");
    late.search = null;
    seen.emptied = await asks("");
    release();
    seen.gone = await rested();

    instead.search = null;
    seen.unreachable = await asks("budget");
    instead.search = [200, "{\\"places\\": ["];
    seen.broken = await asks("budget");
    delete instead.search;
    seen.again = await asks("budget");

    /* The view is left before its answer has come, and chosen again. */
    held();
    seen.waits = await asks("page");
    await chosen("Tasks");
    late.search = null;
    release();
    await chosen("Search");
    seen.returned = await rested();

    /* Nothing of a question stays with another job. */
    await job("globex");
    seen.other = stands();
    seen.sentences = every(".read p, .count p").length;
    await job("acme");
    seen.back = stands();

    await asks("budget");
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    await asks("page");
    seen.out = [byId("view-search").childNodes.length, byId("view-search").hidden];
    """

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a budget"]), (60, ["Notes", "a page"]))

    def test_the_view_says_that_it_looks_until_the_answer_comes(self):
        self.assertEqual((self.seen["looking"]["count"], self.places("looking")), ("Looking.", []))

    def test_an_answer_that_a_later_question_has_overtaken_is_dropped(self):
        for step in ("second", "overtaken"):
            with self.subTest(step=step):
                self.assertEqual([place["lines"] for place in self.places(step)], [["a [page]"]])
        self.assertEqual(self.seen["overtaken"]["count"], "“page” stood on the screen once.")
        for step in ("emptied", "gone"):
            with self.subTest(step=step):
                self.assertEqual((self.places(step), self.seen[step]["shown"]), ([], 0))

    def test_where_no_answer_comes_or_one_breaks_off_the_list_says_so(self):
        for step in ("unreachable", "broken"):
            with self.subTest(step=step):
                found = self.seen[step]
                self.assertEqual((found["trouble"], found["count"], found["places"]),
                                 (UNREACHABLE, "", []))
        self.assertEqual((self.seen["again"]["trouble"], len(self.places("again"))), ("", 1))

    def test_what_was_waited_for_is_asked_for_again_when_the_view_is_chosen_again(self):
        self.assertEqual(self.seen["waits"]["count"], "Looking.")
        returned = self.seen["returned"]
        self.assertEqual([place["lines"] for place in returned["places"]], [["a [page]"]])
        self.assertEqual(returned["field"], "page")

    def test_nothing_of_a_question_stays_with_another_job_or_without_the_sign_in(self):
        for step in ("other", "back"):
            with self.subTest(step=step):
                found = self.seen[step]
                self.assertEqual((found["field"], found["places"], found["shown"], found["count"]),
                                 ("", [], 0, ""))
                self.assertEqual(found["placed"], "field")
        self.assertEqual(self.seen["sentences"], 0)
        self.assertEqual(self.seen["out"], [0, True])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Led(Searched):
    """The way from a place to the timeline and back."""

    STEPS = """
    const found = await asks("budget");
    seen.found = found;
    seen.led = await after(function () { every(".place")[1].click(); });
    seen.moment = [byId("moment").textContent, byId("day").value];
    seen.frames = requests.splice(0).filter(function (address) {
      return address.indexOf("/frame?") > 0; });
    history.back();
    seen.back = await rested();
    /* By the link of the row instead. */
    await after(function () { every(".place")[0].click(); });
    await chosen("Search");
    seen.row = stands();
    /* The view is in sight already when the address changes. */
    field().focus();
    await after(function () { location.hash += "&more=1"; });
    seen.still = placed();
    /* A new question forgets which place was opened. */
    await asks("nowhere");
    await chosen("Tasks");
    await chosen("Search");
    seen.empty = stands();
    await asks("budget");
    await chosen("Tasks");
    await chosen("Search");
    seen.anew = stands();
    """

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a budget"], 2.5), (60, ["Notes", "a page"]))
        cls.read("laptop", "08:05", (0, ["Notes", "a page"]), (60, ["Notes", "the budget"]))

    def test_a_place_leads_to_its_moment_on_the_timeline(self):
        led = self.seen["led"]
        self.assertEqual(led["views"], ["view-timeline"])
        self.assertEqual((led["words"]["client"], led["words"]["at"]),
                         (self.who["laptop"], f"{DAY + 8 * HOUR + 2}.500"))
        moment, day = self.seen["moment"]
        self.assertTrue(moment.startswith("laptop, "), moment)
        self.assertEqual(day, "2026-03-14")
        [frame] = self.seen["frames"]
        self.assertIn(f"at={DAY + 8 * HOUR + 2}.500&", frame)

    def test_the_way_back_leads_to_the_places_and_to_the_one_that_was_opened(self):
        """Nothing is asked for again."""
        for step, place in (("back", 1), ("row", 0)):
            with self.subTest(step=step):
                found = self.seen[step]
                self.assertEqual((found["field"], found["places"], found["count"]),
                                 ("budget", self.places("found"), self.seen["found"]["count"]))
                self.assertEqual(found["placed"], place)
                self.assertEqual(self.queries(step, "search"), [])

    def test_with_places_that_nobody_opened_the_keyboards_place_is_the_heading(self):
        self.assertEqual((self.seen["anew"]["placed"], len(self.places("anew"))), ("title", 2))
        self.assertEqual((self.seen["empty"]["placed"], self.places("empty")), ("field", []))

    def test_the_keyboards_place_stays_where_the_view_is_in_sight_already(self):
        self.assertEqual(self.seen["still"], "field")


class Several(Searched):
    """The same for a job with more than one computer."""

    @classmethod
    def records(cls):
        cls.paired("studio", "studio", "a10000")
        cls.recorded("studio", "08:00", "08:05")
        super().records()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Computers(Several):
    """Whose screen it was, where the job has more than one computer, and times that are written
    anew when the clock of the job changes."""

    STEPS = """
    /* The computers of the job that is chosen are known after its places are. */
    let release = null;
    function held() {
      late.clients = new Promise(function (resolve) { release = resolve; });
    }
    held();
    await job("globex");
    seen.lone = await asks("budget");
    late.clients = null;
    release();
    await chosen("Tasks");
    await chosen("Search");
    seen.alone = stands();
    held();
    await job("acme");
    seen.early = await asks("budget");
    late.clients = null;
    release();
    seen.named = await rested();
    await chosen("Tasks");
    await command({ zone: ZONE });
    await handed.tasks().renew();
    await sleep(500);
    held();
    await chosen("Search");
    seen.zoned = stands();
    seen.asked = requests.splice(0);
    seen.lasts = ["UTC", ZONE].map(function (zone) { return lasts(/*AT*/, /*AT*/ + 90, zone); });
    """
    AT = DAY + 8 * HOUR

    @classmethod
    def records(cls):
        # A second computer of one name, and the only one of another job.
        cls.paired("other", "laptop", "b20000")
        cls.recorded("other", "08:00", "08:05")
        cls.paired("lone", "lone", "c30000", job="globex")
        cls.recorded("lone", "08:00", "08:05", job="globex")
        super().records()

    @classmethod
    def words(cls):
        for key in ("studio", "other", "laptop", "lone"):
            cls.read(key, "08:00", (0, ["Notes", f"a budget of {key}"]), (90, "nothing"))

    @classmethod
    def said(cls):
        return [met(cls.who["studio"], (cls.AT, "them", "the budget"),
                    (cls.AT + 86, "me", "a budget"))]

    @classmethod
    def given(cls):
        return {"AT": cls.AT}

    def named(self, step):
        return {place["lines"][0].rpartition(" ")[2]: place["computer"]
                for place in self.places(step)}

    def test_the_only_computer_of_a_job_is_not_named_whatever_another_job_has(self):
        for step in ("lone", "alone"):
            with self.subTest(step=step):
                self.assertEqual(self.named(step), {"lone": ""})

    def test_the_computer_is_named_as_soon_as_it_is_known(self):
        self.assertEqual(self.named("early"), {"studio": "", "other": "", "laptop": ""})
        self.assertEqual(self.named("named")["studio"], "studio")
        self.assertEqual([self.seen[step]["said"]["places"][0]["computer"]
                          for step in ("early", "named")], ["", "studio"])

    def test_two_computers_of_one_name_are_told_apart_by_their_pairings(self):
        """As the command tells them apart."""
        names = text_cli._names(self.store, "acme")
        self.assertEqual(self.named("named"),
                         {key: names[self.who[key]] for key in ("studio", "other", "laptop")})
        self.assertNotEqual(names[self.who["other"]], names[self.who["laptop"]])

    def test_the_times_are_written_anew_by_another_clock_of_the_job(self):
        utc, zoned = self.seen["lasts"]
        self.assertNotEqual(utc, zoned)
        for step, when in (("named", utc), ("zoned", zoned)):
            with self.subTest(step=step):
                self.assertEqual({place["when"] for place in self.places(step)}, {when})
                self.assertEqual([place["when"] for place in self.seen[step]["said"]["places"]],
                                 [when])
        self.assertEqual([address for address in self.seen["asked"] if "/search?" in address], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OneComputer(Searched):
    """A computer that was paired anew has two pairings and is one. It recorded over midnight."""

    STEPS = """
    seen.found = await asks("budget");
    seen.night = [/*AT*/, /*AT*/ + 480].map(function (at) { return writes(at, "UTC").when; });
    """
    AT = DAY + 24 * HOUR - 240
    NOW = AT + HOUR

    @classmethod
    def records(cls):
        cls.paired("before", "laptop", "a10000", end="revoke")
        cls.recorded("before", "07:00", "07:05")
        super().records()

    @classmethod
    def words(cls):
        cls.recorded("laptop", "23:55", "24:05")
        cls.read("before", "07:00", (0, ["Notes", "an old budget"]))
        cls.read("laptop", "23:55", (0, "nothing"), (60, ["Notes", "a budget"]))
        cls.read("laptop", "24:00", (0, ["Notes", "a budget"]), (240, "nothing"))

    @classmethod
    def given(cls):
        return {"AT": cls.AT}

    def test_it_is_not_named(self):
        self.assertEqual([(place["lines"], place["computer"]) for place in self.places("found")],
                         [(["a [budget]"], ""), (["an old [budget]"], "")])

    def test_what_lasted_over_midnight_has_the_day_of_both_its_ends(self):
        self.assertEqual(self.places("found")[0]["when"], " to ".join(self.seen["night"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class When(Several):
    """One day, and a stretch that the address names. The clock of the job is twelve hours behind
    UTC, so that its days begin at noon there."""

    SET = {"zone": NOBODYS_ZONE}
    MISSING = {"budget": {"meetings": 14, "without": 2, "sentence": None}}

    STEPS = """
    const at = /*AT*/;
    const own = Object.assign({}, words());
    /* Have the address name this, as a link does. */
    async function linked(more) {
      location.hash = new URLSearchParams(Object.assign({}, own, more)).toString();
      return rested();
    }
    /* Choose one day, and say whether that is today. */
    async function onToday() {
      const writes = new Intl.DateTimeFormat("en-CA",
        { timeZone: ZONE, year: "numeric", month: "2-digit", day: "2-digit" });
      const before = writes.format(new Date());
      const found = await choose("One day");
      return [before, writes.format(new Date())].includes(found.when.slice(-1)[0]);
    }
    seen.all = await asks("budget");
    seen.is_today = [await onToday()];
    seen.day = await onDay("2026-03-13");
    seen.next = await onDay("2026-03-14");
    seen.typing = [await onDay("0202-03-14"), await onDay("1970-01-01"), await onDay(""),
                   await onDay("2999-12-31"), await onDay("9999-12-31")];
    seen.bounds = [await onDay("1970-01-02"), await onDay("2999-12-30")];
    await onDay("2026-03-14");
    /* The minute's answer comes while a day is typed. */
    let release = null;
    late.clients = new Promise(function (resolve) { release = resolve; });
    await chosen("Tasks");
    await chosen("Search");
    one("input[type=date]").value = "";
    late.clients = null;
    release();
    seen.typed = await rested();
    seen.anything = await choose("All that was recorded");
    seen.mistyped = await onDay("0226-03-14");
    seen.is_today.push(await onToday());
    await choose("All that was recorded");

    seen.stretch = await linked({ since: at, until: at + 300, of: /*STUDIO*/ });
    seen.lasts = lasts(at, at + 300, ZONE);
    seen.without = await choose("All that was recorded");
    seen.again = await choose(seen.lasts);
    seen.two = await linked({ since: at, until: at + 300, of: /*STUDIO*/ + "," + /*LAPTOP*/ });
    seen.everybody = await linked({ since: at, until: at + 300 });
    seen.unmet = await asks("a word that nobody said");
    await asks("budget");
    seen.link = await linked({ since: /*DAY*/ - 43200, until: /*DAY*/ + 43200 });
    seen.wrong = [];
    for (const wrong of [{ since: at }, { until: at }, { since: at + 300, until: at },
                         { since: at, until: at }, { since: "noon", until: at },
                         { since: "-5", until: at }, { since: at + ".5", until: at + 300 },
                         { since: 999999999998, until: 999999999999 }]) {
      const found = await linked(wrong);
      seen.wrong.push([found.when[0], found.places.length]);
    }
    seen.nobody = await linked({ since: at, until: at + 300, of: "c_000000000000" });

    /* To a place and back by the link of the row, which leads to the same stretch. */
    seen.before = await linked({ since: at, until: at + 300, of: /*LAPTOP*/ });
    await after(function () { every(".place")[0].click(); });
    seen.led = words();
    requests.length = 0;
    await chosen("Search");
    seen.back = stands();
    await job("globex");
    seen.other = stands();
    """
    AT = DAY + 8 * HOUR

    @classmethod
    def words(cls):
        cls.recorded("laptop", "32:00", "32:05")
        cls.read("studio", "08:00", (0, ["Notes", "a budget of studio"]))
        cls.read("laptop", "08:00", (0, ["Notes", "a budget of laptop"]))
        cls.read("laptop", "32:00", (0, ["Notes", "a budget of the next day"]))

    @classmethod
    def given(cls):
        return {"AT": cls.AT, "DAY": DAY, "STUDIO": cls.who["studio"],
                "LAPTOP": cls.who["laptop"]}

    def found(self, step):
        return sorted(place["lines"][0].partition(" of ")[2] for place in self.places(step))

    def asked(self, step, more):
        """That a step asked all three requests about the same stretch."""
        for name, first in (("search", "words=budget&"), ("said", "words=budget&"), ("text", "")):
            with self.subTest(step=step, name=name):
                self.assertEqual(self.queries(step, name), [first + more])

    def test_a_day_is_that_of_the_clock_of_the_job(self):
        noon = DAY - 12 * HOUR
        self.asked("day", f"start={noon}&end={noon + 24 * HOUR}")
        self.asked("next", f"start={noon + 24 * HOUR}&end={noon + 48 * HOUR}")
        self.assertEqual([self.found(step) for step in ("all", "day", "next")], [
            ["laptop", "studio", "the next day"], ["laptop", "studio"], ["the next day"]])
        self.assertEqual(self.seen["day"]["when"],
                         ["One day", "All that was recorded", "One day", "2026-03-13"])
        self.assertEqual(self.seen["is_today"], [True, True],
                         "with no day in the field, and with one long ago, the choice is today")

    def test_the_address_has_the_stretch_and_not_the_words(self):
        noon = DAY - 12 * HOUR
        for step, more in (
                ("all", {}), ("day", {"since": str(noon), "until": str(noon + 24 * HOUR)}),
                ("anything", {}), ("again", {"since": str(self.AT), "until": str(self.AT + 300),
                                             "of": self.who["studio"]})):
            with self.subTest(step=step):
                self.assertEqual(self.seen[step]["words"],
                                 {"job": "acme", "view": "search", **more})

    def test_a_day_that_is_not_typed_to_its_end_or_that_the_server_does_not_take_is_no_day(self):
        for step in self.seen["typing"]:
            self.assertEqual([one for one in step["requests"] if "/acme/" in one], [])
            self.assertEqual(step["words"], self.seen["next"]["words"])
        self.assertEqual((self.seen["mistyped"]["when"][0], self.seen["mistyped"]["words"]),
                         ("All that was recorded", self.seen["anything"]["words"]))
        for step in self.seen["bounds"]:
            self.assertEqual((step["trouble"], step["places"]), ("", []))
            self.assertIn("in that time", step["count"])
        self.assertEqual(self.seen["typed"]["when"][-1], "", "what is typed stays as it is")
        self.assertEqual(self.seen["typed"]["when"][0], "One day")

    def test_a_stretch_of_the_address_is_searched_and_can_be_chosen_again(self):
        at, whole = self.AT, "All that was recorded"
        label = f"{self.seen['lasts']}, studio"
        only = f"start={at}&end={at + 300}&client={self.who['studio']}"
        self.asked("stretch", only)
        self.assertEqual(self.found("stretch"), ["studio"])
        for step in ("stretch", "again"):
            with self.subTest(step=step):
                self.assertEqual(self.seen[step]["when"][:4], [label, whole, "One day", label])
        self.assertEqual(self.seen["without"]["when"][:4], [whole, whole, "One day", label])
        self.assertEqual(len(self.found("without")), 3)
        self.asked("again", only)

    def test_the_stretch_of_a_link_can_be_that_of_several_pairings_or_of_all(self):
        at = self.AT
        self.asked("two", f"start={at}&end={at + 300}&client={self.who['studio']}"
                          f"&client={self.who['laptop']}")
        self.assertEqual(self.seen["two"]["when"][0], f"{self.seen['lasts']}, studio, laptop")
        self.asked("everybody", f"start={at}&end={at + 300}")
        self.assertEqual(self.seen["everybody"]["when"][0], self.seen["lasts"])

    def test_a_stretch_that_is_a_day_is_one_day(self):
        self.assertEqual((self.seen["link"]["when"][0], self.seen["link"]["when"][-1]),
                         ("One day", "2026-03-13"))

    def test_an_address_that_names_no_stretch_is_about_everything(self):
        self.assertEqual(self.seen["wrong"], [["All that was recorded", 3]] * 8)

    def test_a_link_that_names_no_computer_of_the_job_says_so(self):
        self.assertEqual(self.seen["nobody"]["read"], ["The link names no computer of acme."])
        self.assertEqual(self.places("nobody"), [])

    def test_the_sentences_are_about_that_time(self):
        found = self.seen["stretch"]
        self.assertEqual(found["count"], "“budget” stood on the screen once in that time.")
        self.assertEqual(self.seen["everybody"]["count"],
                         "“budget” stood on the screen 2 times in that time, the newest first.")
        self.assertEqual(found["read"],
                         ["All that was recorded of the screens in that time is read."])
        self.assertEqual(found["said"]["count"], "No transcript has “budget” in that time.")
        self.assertEqual(found["said"]["read"], [
            "2 of 14 meetings in that time have no transcript. Why: jobos server meetings acme"])
        self.assertEqual(self.seen["unmet"]["said"]["read"],
                         ["No meetings are found for acme in that time."])

    def test_a_place_leads_back_to_the_stretch_in_which_it_was_found(self):
        stretch = {"since": str(self.AT), "until": str(self.AT + 300), "of": self.who["laptop"]}
        self.assertLessEqual(stretch.items(), self.seen["led"].items())
        back = self.seen["back"]
        self.assertEqual((back["words"], back["places"], back["placed"]),
                         ({"job": "acme", "view": "search", **stretch,
                           **{key: self.seen["led"][key] for key in ("client", "at", "day")
                              if key in self.seen["led"]}}, self.places("before"), 0))
        self.assertEqual(self.queries("back", "search"), [])

    def test_nothing_of_the_stretch_stays_with_another_job(self):
        """The day of the timeline does."""
        self.assertEqual((self.seen["other"]["when"], self.seen["other"]["words"]),
                         (["All that was recorded", "All that was recorded", "One day", ""],
                          {"job": "globex", "view": "search", "day": "2026-03-13"}))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Linked(Searched):
    """The page is opened by a link that names a stretch of a computer that was paired anew."""

    STEPS = """
    seen.first = stands();
    seen.lasts = lasts(/*AT*/, /*AT*/ + 300, "UTC");
    seen.found = await asks("budget");
    """
    AT = DAY + 8 * HOUR

    @classmethod
    def records(cls):
        cls.paired("before", "laptop", "a10000", end="revoke")
        super().records()
        cls.START = (f"job=acme&view=search&since={cls.AT}&until={cls.AT + 300}"
                     f"&of={cls.who['before']},{cls.who['laptop']}")

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a budget"]))
        cls.read("laptop", "08:10", (0, ["Notes", "a budget"]))

    @classmethod
    def given(cls):
        return {"AT": cls.AT}

    def test_the_stretch_is_chosen_and_has_the_name_of_its_computer_once(self):
        first = self.seen["first"]
        self.assertEqual((first["when"][0], first["placed"], first["shown"]),
                         (f"{self.seen['lasts']}, laptop", "field", 0))
        self.assertEqual(len(self.places("found")), 1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Then(Several):
    """What stood on the screens in a day or another stretch, in one text. The clock of the job is
    twelve hours behind UTC."""

    SET = {"zone": NOBODYS_ZONE}

    STEPS = """
    /* A stand-in for the clipboard, which no real one is written to. */
    const wrote = [];
    let refuses = false;
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) {
        wrote.push(text);
        return refuses ? Promise.reject(new Error("not allowed")) : Promise.resolve();
      }
    } });
    let release = null;
    function held() {
      late.activity = new Promise(function (resolve) { release = resolve; });
    }
    function opens() {
      one(".then summary").click();
      return rested();
    }
    const at = /*AT*/;
    const own = Object.assign({}, words());
    async function linked(more) {
      location.hash = new URLSearchParams(Object.assign({}, own, more)).toString();
      return rested();
    }

    seen.all = stands();
    seen.head = one(".then summary").textContent;
    seen.offered = await onDay("2026-03-13");
    seen.day = await opens();
    seen.drawn = { inside: every(".then b, .then script").length,
                   space: getComputedStyle(one("pre")).whiteSpace,
                   role: one("pre").getAttribute("role"), tab: one("pre").tabIndex,
                   label: one("pre").getAttribute("aria-label") };
    one(".then button").click();
    await sleep(100);
    seen.copied = [wrote.splice(0), one(".then button").textContent, byId("copied").textContent];
    refuses = true;
    one(".then button").click();
    await sleep(100);
    seen.refused = [one(".then .controls + .trouble").textContent, String(getSelection())];

    /* Another stretch while the text is there, and the same one after other views. */
    seen.stretch = await linked({ since: at, until: at + 600, of: /*STUDIO*/ });
    await chosen("Tasks");
    await chosen("Search");
    seen.back = await rested();
    seen.closed = await opens();
    seen.again = await opens();

    /* Another one is chosen, and the one before again before that has its answer. */
    held();
    seen.waits = await linked({ since: at, until: at + 300, of: /*LAPTOP*/ });
    late.activity = null;
    seen.first = await linked({ since: at, until: at + 600, of: /*STUDIO*/ });
    release();
    seen.still = await rested();

    /* The answer for the stretch before comes after another one was chosen. */
    held();
    await linked({ since: at, until: at + 300, of: /*LAPTOP*/ });
    const first = release;
    late.activity = null;
    const newer = await linked({ since: at + 300, until: at + 600, of: /*LAPTOP*/ });
    first();
    seen.newer = [newer.then, (await rested()).then];

    /* The same with a refusal, of a stretch that is too long. */
    held();
    await linked({ since: at - 90001, until: at });
    late.activity = null;
    await linked({ since: at + 300, until: at + 600, of: /*LAPTOP*/ });
    release();
    seen.newer.push((await rested()).then);

    /* The view is left before the answer comes, and shown again. */
    held();
    await linked({ since: at, until: at + 300, of: /*LAPTOP*/ });
    await chosen("Tasks");
    late.activity = null;
    release();
    await chosen("Search");
    seen.returned = await rested();

    seen.deleted = await linked({ since: at + 5400, until: at + 5700, of: /*LAPTOP*/ });
    seen.meeting = await linked({ since: at + 7200, until: at + 7500, of: /*STUDIO*/ });
    seen.nothing = await linked({ since: at + 7000, until: at + 7100 });
    seen.unread = await linked({ since: at + 2470, until: at + 2600, of: /*LAPTOP*/ });
    seen.future = await linked({ since: at + 40000, until: at + 41000 });
    seen.nobody = await linked({ since: at, until: at + 300, of: "c_000000000000" });
    seen.long = await linked({ since: at - 90001, until: at });
    instead.activity = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    seen.fails = await linked({ since: at, until: at + 300, of: /*LAPTOP*/ });
    delete instead.activity;
    await chosen("Tasks");
    await chosen("Search");
    seen.after = await rested();
    seen.none = await choose("All that was recorded");
    await job("globex");
    seen.other = stands();
    """
    AT = DAY + 8 * HOUR
    HALF = -12 * HOUR           # how far the clock of the job is from UTC
    NOW = DAY + 11 * HOUR       # an hour before the end of the day that is chosen

    @classmethod
    def words(cls):
        cls.read("studio", "08:00", (0, ["Notes", "a budget of studio"]))
        cls.read("laptop", "08:00", (0, ["Notes", "a budget of laptop", MARKUP]),
                 (120, ["ledger.csv - Table", "Freight | 4,812"]))
        cls.read("laptop", "08:05", (0, ["mail", "The photographs follow today."]))
        cls.read("laptop", "08:15", (0, WAITS), (200, WAITS))
        cls.read("laptop", "08:40", (0, "one"), (60, WAITS))
        cls.recorded("laptop", "09:30", "09:35")
        cls.delete("laptop", cls.AT + 5400, cls.AT + 5700)
        cls.met("studio", "10:00", "10:20", "It has no recording of the screen.")

    @classmethod
    def delete(cls, key, first, last):
        """Have a stretch deleted, as the owner does it."""
        archive, state, now = Archive(cls.root), cls.root / "state", lambda: cls.NOW
        maker = transcribe.Maker(cls.store, archive, state, {})
        made = deletion.Deletions(
            cls.store, archive, meetings.Pass(cls.store, archive, clock=now, maker=maker), state,
            clock=now)
        asked = {"from": first, "to": last, "clients": [cls.who[key]]}
        # A deletion looks for pictures of the job in the temporary directory, and this account's
        # may hold some of a real job of that name.
        with mock.patch.object(tempfile, "tempdir", str(cls.root)):
            removed = made.by_owner("acme", {**asked, "dry": True})["removed"]
            made.by_owner("acme", {**asked, "within": removed})

    @classmethod
    def given(cls):
        return {"AT": cls.AT, "STUDIO": cls.who["studio"], "LAPTOP": cls.who["laptop"]}

    def told(self, start, end, *keys):
        """The text as the server gives it, below the line that says from when to when it goes."""
        clients = [self.who[key] for key in keys] or None
        answer = text_api.told(self.store, "acme", self.SETTINGS, start, end, self.NOW,
                               self.HALF // 60, clients)
        return f"{self.moment(start)} to {self.moment(min(end, self.NOW) - 1)}:\n{answer['text']}"

    def moment(self, seconds):
        return time.strftime("%Y-%m-%d %H:%M:%S -12:00", time.gmtime(seconds + self.HALF))

    def then(self, step):
        return self.seen[step]["then"]

    def test_a_day_has_it_and_all_that_was_recorded_has_not(self):
        self.assertEqual(self.seen["head"], "What stood on the screens then")
        for step in ("all", "none", "other"):
            with self.subTest(step=step):
                self.assertIsNone(self.then(step))
        self.assertEqual(self.then("offered"),
                         {"open": False, "text": None, "says": [], "trouble": ""})

    def test_it_is_asked_for_when_it_is_opened_and_not_before(self):
        noon = DAY - 12 * HOUR
        self.assertEqual(self.queries("offered", "activity"), [])
        self.assertEqual(self.queries("day", "activity"),
                         [f"start={noon}&end={noon + 24 * HOUR}&offset=-720"])
        self.assertEqual(self.queries("closed", "activity"), [])
        self.assertEqual(self.queries("again", "activity"), self.queries("stretch", "activity"))
        self.assertEqual(self.then("closed")["open"], False)
        self.assertEqual(self.then("again"), self.then("stretch"))

    def test_it_is_the_servers_text_below_its_day_its_times_and_their_offset(self):
        """A day that is not over goes up to now."""
        text = self.told(DAY - 12 * HOUR, DAY + 12 * HOUR)
        self.assertEqual(self.then("day"), {"open": True, "text": text, "says": [], "trouble": ""})
        self.assertTrue(text.startswith("2026-03-13 00:00:00 -12:00 to 2026-03-13 22:59:59 -12:00:"
                                        "\nstudio:\n"), text[:90])
        for told in ("a budget of studio", MARKUP, "Freight", "recorded, not read"):
            self.assertIn(told, text)

    def test_it_is_text_with_its_line_breaks_in_a_place_that_the_keyboard_reaches(self):
        self.assertEqual(self.seen["drawn"], {
            "inside": 0, "space": "pre-wrap", "role": "region", "tab": 0,
            "label": "What stood on the screens then"})

    def test_the_button_copies_what_stands_there(self):
        self.assertEqual(self.seen["copied"], [
            [self.then("day")["text"]], "Copied", "The text is on the clipboard."])
        said, selected = self.seen["refused"]
        self.assertIn("The browser did not let this page copy.", said)
        self.assertEqual(selected.split(), self.then("day")["text"].split())

    def test_another_stretch_has_its_own_text_while_the_section_is_open(self):
        self.assertEqual(self.queries("stretch", "activity"), [
            f"start={self.AT}&end={self.AT + 600}&offset=-720&client={self.who['studio']}"])
        text = self.told(self.AT, self.AT + 600, "studio")
        self.assertEqual(self.then("stretch")["text"], text)
        self.assertIn("a budget of studio", text)
        self.assertNotIn("laptop", text)

    def test_it_stays_while_another_view_is_shown(self):
        self.assertEqual(self.then("back"), self.then("stretch"))
        self.assertEqual(self.queries("back", "activity"), [])

    def test_a_time_with_nothing_but_a_deletion_or_a_meeting_has_its_text(self):
        for step, key, start, told in (("deleted", "laptop", 5400, "(deleted)"),
                                       ("meeting", "studio", 7200, "(a meeting, ")):
            with self.subTest(step=step):
                text = self.told(self.AT + start, self.AT + start + 300, key)
                self.assertIn(told, text)
                self.assertEqual(self.then(step),
                                 {"open": True, "text": text, "says": [], "trouble": ""})

    def test_the_stretch_before_has_its_text_again_when_it_is_chosen_again(self):
        for step in ("first", "still"):
            with self.subTest(step=step):
                self.assertEqual(self.then(step), self.then("stretch"))

    def test_the_text_of_a_stretch_that_is_no_longer_chosen_does_not_come(self):
        self.assertEqual(self.then("waits"),
                         {"open": True, "text": None, "says": ["Looking."], "trouble": ""})
        text = self.told(self.AT + 300, self.AT + 600, "laptop")
        self.assertIn("The photographs follow today.", text)
        self.assertEqual([(one["text"], one["trouble"]) for one in self.seen["newer"]],
                         [(text, "")] * 3)

    def test_one_that_did_not_come_is_asked_for_again_with_the_view(self):
        text = self.told(self.AT, self.AT + 300, "laptop")
        for step in ("returned", "after"):
            with self.subTest(step=step):
                self.assertEqual(self.then(step),
                                 {"open": True, "text": text, "says": [], "trouble": ""})

    def test_where_there_is_no_text_a_sentence_says_why(self):
        for step, sentence in (
                ("nothing", "Nothing was recorded in that time."),
                ("future", "Nothing was recorded in that time."),
                ("unread", "What was recorded in that time is not read yet."),
                ("nobody", "The link names no computer of acme.")):
            with self.subTest(step=step):
                self.assertEqual(self.then(step),
                                 {"open": True, "text": None, "says": [sentence], "trouble": ""})

    def test_a_failure_is_said_in_its_place(self):
        for step, sentence in (
                ("long", "The server answered: one text covers 25 hours at the most."),
                ("fails", "The server answered: the disk is full.")):
            with self.subTest(step=step):
                self.assertEqual(self.then(step),
                                 {"open": True, "text": None, "says": [], "trouble": sentence})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ThenChanged(Searched):
    """The same for a day on which the clock is put forward by an hour at 8:30 UTC, where the server
    lacks what reads the screens."""

    SET = {"zone": NOBODYS_ZONE}
    LACKS = LACKS

    STEPS = MADE_UP + """
    made = function (moment) { return moment < /*CHANGE*/ ? -43200 : -39600; };
    await onDay("2026-03-13");
    one(".then summary").click();
    seen.day = await rested();
    """
    CHANGE = DAY + 8 * HOUR + 1800

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "before the change"]))
        cls.read("laptop", "08:30", (0, ["Notes", "after the change"]))

    @classmethod
    def given(cls):
        return {"CHANGE": cls.CHANGE, "ZONE": NOBODYS_ZONE, "BEHIND": BEHIND}

    def test_it_is_asked_for_in_two_each_with_the_offset_that_holds_then(self):
        noon, change = DAY - 12 * HOUR, self.CHANGE
        self.assertEqual(self.queries("day", "activity"), [
            f"start={noon}&end={change}&offset=-720",
            f"start={change}&end={noon + 23 * HOUR}&offset=-660"])
        text = self.seen["day"]["then"]["text"]
        first, second = (text_api.told(self.store, "acme", {}, start, end, self.NOW, offset)["text"]
                         for start, end, offset in ((noon, change, -720),
                                                    (change, noon + 23 * HOUR, -660)))
        self.assertEqual(text, "2026-03-13 00:00:00 -12:00 to 2026-03-13 20:29:59 -12:00:\n"
                               f"{first}\n"
                               "2026-03-13 21:30:00 -11:00 to 2026-03-13 22:59:59 -11:00:\n"
                               f"{second}")
        self.assertIn("before the change", first)
        self.assertIn("after the change", second)

    def test_what_the_server_lacks_is_said_beside_the_text(self):
        self.assertEqual(self.seen["day"]["then"]["says"], [LACKS])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Key(Searched):
    """The key that leads to the search from every view."""

    STEPS = """
    function press(sign, held) {
      const event = new KeyboardEvent("keydown",
        Object.assign({ key: sign, bubbles: true, cancelable: true }, held));
      document.activeElement.dispatchEvent(event);
      return event.defaultPrevented;
    }
    /* Whether the page took the key, and where the person is then. */
    async function pressed(sign, held) {
      const taken = press(sign, held);
      const at_once = [words().view, placed()];
      await sleep(300);
      return [taken].concat(at_once, words().view, placed());
    }
    const from = links().map(function (link) { return link.textContent; });
    seen.views = {};
    for (const label of from) {
      await chosen(label);
      document.activeElement.blur();
      const view = words().view;
      seen.views[view] = await pressed("/");
      history.back();
      await sleep(300);
      seen.views[view].push(words().view);
    }
    await chosen("Tasks");
    byId("job").focus();
    seen.field = await pressed("/");
    document.activeElement.blur();
    seen.held = [await pressed("/", { ctrlKey: true }), await pressed("/", { metaKey: true })];
    seen.other = await pressed("7", { shiftKey: true });
    seen.shift = await pressed("/", { shiftKey: true });
    await asks("budget");
    every(".place")[0].focus();
    seen.letter = await pressed("x");
    seen.within = await pressed("/");
    seen.selected = [field().selectionStart, field().selectionEnd, every(".place").length];
    every(".period input")[0].focus();
    seen.choice = await pressed("/");
    one("input[type=date]").focus();
    seen.date = await pressed("/");
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    await asks("budget");
    document.activeElement.blur();
    seen.out = await pressed("/");
    """

    @classmethod
    def words(cls):
        """The view of the autopilot has a link where that is on."""
        cls.read("laptop", "08:00", (0, ["Notes", "a budget"]))
        now, numbers = Clock(), itertools.count(60)
        overseen(cls, lambda: filed(
            cls.store, now, cls.who["laptop"], next(numbers), "Can you count the shelves?"))

    def test_the_key_leads_to_the_field_from_every_view_and_the_way_back_leads_there_again(self):
        views = re.findall(r'\{ name: "(\w+)",', page.file("page.js").decode())
        self.assertEqual(list(self.seen["views"]), views)
        for view, found in self.seen["views"].items():
            with self.subTest(view=view):
                self.assertEqual(found[:-1], [True, "search", "field", "search", "field"])
                if view != "search":
                    self.assertEqual(found[-1], view)

    def test_in_a_field_with_ctrl_or_the_command_key_the_key_is_the_browsers(self):
        for found in (self.seen["field"], *self.seen["held"], self.seen["other"]):
            self.assertEqual((found[0], found[3]), (False, "tasks"))
        self.assertEqual(self.seen["shift"][0], True, "some keyboards have the sign with Shift")

    def test_no_other_key_moves_the_keyboards_place(self):
        self.assertEqual(self.seen["letter"], [False, "search", 0, "search", 0])

    def test_with_places_it_has_the_question_of_before_ready_to_be_typed_over(self):
        self.assertEqual(self.seen["within"], [True, "search", "field", "search", "field"])
        self.assertEqual(self.seen["selected"], [0, len("budget"), 1])

    def test_a_choice_is_no_field_in_which_a_person_types(self):
        self.assertEqual(self.seen["choice"], [True, "search", "field", "search", "field"])
        self.assertEqual(self.seen["date"][0], False)

    def test_it_leads_nowhere_once_the_page_is_signed_out(self):
        self.assertEqual(self.seen["out"][0], False)


class Pictures(Searched):
    """The pictures of the places, in a window that shows some of them. The server cuts a stand-in
    for each, and a class sees how many it cut at the same time."""

    WINDOW = "--window-size=1200,1000"

    BEGIN = Searched.BEGIN + """
    setInterval(frame, 20);
    /* The addresses that were made for pictures and not given back, and what ends each request. */
    const files = new Set();
    const makes = URL.createObjectURL;
    const gives = URL.revokeObjectURL;
    URL.createObjectURL = function (blob) {
      const file = makes.call(URL, blob);
      files.add(file);
      return file;
    };
    URL.revokeObjectURL = function (file) {
      files.delete(file);
      gives.call(URL, file);
    };
    const signals = [];
    const asks_for = window.fetch;
    window.fetch = function (address, more) {
      if (address.indexOf("/frame?") > 0) {
        signals.push(more.signal);
      }
      return asks_for.call(window, address, more);
    };
    /* Of each place whether its picture is there, whether there is room for one, and whether the
       window shows something of the place. */
    function shots() {
      return every(".place").map(function (place) {
        const image = place.querySelector("img");
        return { there: image.getClientRects().length > 0 && image.naturalWidth > 0,
                 room: place.querySelector(".shot").getClientRects().length > 0,
                 sight: inSight(place) };
      });
    }
    """

    @classmethod
    def records(cls):
        cls.now, cls.most, cls.watch = 0, 0, threading.Lock()
        super().records()

    @classmethod
    def words(cls):
        for number, begins in enumerate(("08:00", "08:05")):
            cls.read("laptop", begins, *(
                (5 * second, ["Notes", f"page {30 * number + second // 2 + 1}"]
                 if second % 2 == 0 else "nothing", 5 * second + 0.204) for second in range(60)))
        cls.read("laptop", "08:10", (0, ["Notes", "a budget"]), (60, "nothing"))

    @classmethod
    def opened(cls):
        """In a window of that size, as `Sized` of `tests/test_page2_sight.py` opens one."""
        def started(words, **more):
            return subprocess.Popen([words[0], cls.WINDOW, *words[1:]], **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        with cls.watch:
            cls.now += 1
            cls.most = max(cls.most, cls.now)
        time.sleep(0.02)
        with cls.watch:
            cls.now -= 1
        return painted(16, 9, (180, 60, 40))

    def moments(self, step):
        """The moments of the pictures that a step asked for, in this order."""
        return [re.fullmatch(rf"client={self.who['laptop']}&at=([0-9.]+)&width=640", query)[1]
                for query in self.queries(step, "frame")]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InSight(Pictures):
    """Which pictures are asked for, and in which order."""

    STEPS = """
    seen.first = await asks("page");
    seen.top = shots();
    window.scrollTo(0, document.documentElement.scrollHeight);
    seen.scrolled = await rested();
    seen.bottom = shots();
    window.scrollTo(0, 0);
    seen.again = await rested();
    one(".older").click();
    seen.older = await rested();
    seen.kept = [files.size, signals.some(function (signal) { return signal.aborted; })];
    seen.words = every("img").map(function (image) { return image.getAttribute("alt"); });
    """

    def test_a_picture_is_asked_for_when_its_place_comes_into_sight(self):
        """By the moment as the server wrote it, and the ones between are never asked for."""
        at = [place["words"]["at"] for place in self.places("first")]
        self.assertRegex(at[0], r"\.204$")
        top = [moment for moment, shot in zip(at, self.seen["top"], strict=True) if shot["sight"]]
        bottom = [moment for moment, shot in zip(at, self.seen["bottom"], strict=True)
                  if shot["sight"]]
        self.assertEqual(self.moments("first"), top)
        self.assertEqual(self.moments("scrolled"), [one for one in bottom if one not in top])
        self.assertLess(len(top) + len(bottom), len(at), "the window is not as high as the list")
        self.assertGreater(min(len(top), len(bottom)), 1)

    def test_it_stands_at_its_place_from_then_on(self):
        for step in ("top", "bottom"):
            with self.subTest(step=step):
                self.assertTrue(all(shot["there"] for shot in self.seen[step] if shot["sight"]))
        self.assertEqual([shot["there"] for shot in self.seen["top"]],
                         [shot["sight"] for shot in self.seen["top"]])

    def test_none_is_asked_for_twice_and_none_of_a_place_that_is_not_in_sight(self):
        self.assertEqual((self.moments("again"), self.moments("older")), ([], []))

    def test_they_are_asked_for_one_after_the_other(self):
        self.assertEqual(self.most, 1)

    def test_a_picture_gives_its_address_back_and_needs_no_words(self):
        self.assertEqual(self.seen["kept"], [0, False])
        self.assertEqual(set(self.seen["words"]), {""})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Late(Pictures):
    """Pictures that are late, do not come, or are not wanted any more."""

    STEPS = """
    let release = null;
    function held() {
      late.frame = new Promise(function (resolve) { release = resolve; });
    }
    held();
    seen.waits = await asks("page");
    seen.room = shots();
    await chosen("Tasks");
    seen.left = signals.map(function (signal) { return signal.aborted; });
    late.frame = null;
    release();
    seen.away = await rested();
    await chosen("Search");
    seen.back = await rested();
    seen.there = shots();

    signals.length = 0;
    held();
    await asks("page");
    late.frame = null;
    seen.other = await asks("budget");
    seen.ended = signals.map(function (signal) { return signal.aborted; });
    release();
    seen.released = await rested();
    seen.one = shots();

    instead.frame = [404, JSON.stringify({ error: "nothing", message: "nothing" })];
    seen.none = await asks("page");
    seen.bare = shots();
    instead.frame = [200, "this is no picture"];
    seen.damaged = await asks("page");
    seen.hidden = shots();
    seen.kept = files.size;
    delete instead.frame;
    await chosen("Tasks");
    requests.length = 0;
    await chosen("Search");
    seen.retried = await rested();
    seen.shown = shots();

    /* The person scrolls down and up again while a picture is on its way. */
    held();
    seen.one_way = await asks("page");
    window.scrollTo(0, document.documentElement.scrollHeight);
    await sleep(100);
    window.scrollTo(0, 0);
    await sleep(100);
    late.frame = null;
    release();
    seen.scrolled = await rested();

    /* The answer of the question before comes while a picture of the next one is on its way. */
    held();
    await asks("page");
    const before_that = release;
    held();
    await asks("page");
    requests.length = 0;
    before_that();
    seen.stale = await rested();

    /* Another job is chosen while a picture is on its way. */
    late.frame = null;
    await job("globex");
    release();
    seen.globex = (await rested()).requests.concat(requests);
    """

    def test_a_place_keeps_its_room_while_its_picture_is_on_its_way(self):
        self.assertEqual({(shot["there"], shot["room"]) for shot in self.seen["room"]},
                         {(False, True)})
        self.assertEqual(len(self.moments("waits")), 1)

    def test_the_request_ends_when_the_view_is_left_and_is_made_anew_with_the_view(self):
        self.assertEqual((self.seen["left"], self.moments("away")), ([True], []))
        in_sight = [place["words"]["at"] for place, shot in zip(
            self.places("back"), self.seen["there"], strict=True) if shot["sight"]]
        self.assertEqual(self.moments("back"), in_sight)
        self.assertEqual(self.moments("back")[0], self.moments("waits")[0])
        self.assertTrue(all(shot["there"] for shot in self.seen["there"] if shot["sight"]))

    def test_another_question_ends_the_request_for_a_place_that_is_gone(self):
        self.assertEqual(self.seen["ended"], [True, False])
        self.assertEqual(self.moments("other"), [f"{DAY + 8 * HOUR + 600}.000"])
        self.assertEqual((self.moments("released"), self.moments("stale")), ([], []))
        self.assertEqual([one for one in self.seen["globex"] if "/frame?" in one], [])
        self.assertEqual([shot["there"] for shot in self.seen["one"]], [True])

    def test_where_a_picture_does_not_come_the_words_stay_and_the_next_one_is_asked_for(self):
        for step, shots in (("none", "bare"), ("damaged", "hidden")):
            with self.subTest(step=step):
                self.assertEqual(len(self.places(step)), 20)
                rooms = [shot["room"] for shot in self.seen[shots]]
                asked = len(self.moments(step))
                self.assertGreater(asked, 1)
                self.assertEqual(rooms, [False] * asked + [True] * (20 - asked))
        self.assertEqual(self.seen["kept"], 0)

    def test_scrolling_asks_for_no_second_one_at_a_time_and_for_none_twice(self):
        first, then = self.moments("one_way"), self.moments("scrolled")
        self.assertEqual(len(first), 1)
        self.assertGreater(len(then), 0)
        self.assertEqual(len({*first, *then}), 1 + len(then))

    def test_one_that_did_not_come_is_asked_for_again_with_the_view(self):
        self.assertGreater(len(self.moments("retried")), 1)
        self.assertTrue(self.seen["shown"][0]["there"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Anew(Pictures):
    """Another clock for the job has the page leave the view and show it again in one moment, so
    that no frame is drawn between and nothing says that the places are in sight."""

    SET = {"zone": NOBODYS_ZONE}

    STEPS = """
    let release = null;
    await chosen("Tasks");
    await chosen("Search");
    late.frame = new Promise(function (resolve) { release = resolve; });
    await asks("page");
    await command({ zone: "UTC" });
    late.frame = null;
    requests.length = 0;
    handed.tasks().renew();
    seen.anew = await rested();
    release();
    seen.clock = byId("clock").textContent;
    seen.shots = shots();
    """

    def test_the_pictures_that_were_waited_for_are_asked_for_again(self):
        self.assertIn("(UTC)", self.seen["clock"])
        in_sight = [place["words"]["at"] for place, shot in zip(
            self.places("anew"), self.seen["shots"], strict=True) if shot["sight"]]
        self.assertGreater(len(in_sight), 1)
        self.assertEqual(self.moments("anew"), in_sight)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Framed(Pictures):
    """The frames lie over the picture where the lines stood on the screen, whatever its size."""

    STEPS = """
    seen.found = await asks("budget");
    seen.shares = every(".place").map(function (place) {
      const image = place.querySelector("img").getBoundingClientRect();
      return Array.from(place.querySelectorAll("rect")).map(function (rect) {
        const box = rect.getBoundingClientRect();
        return [rect.getAttribute("class"), (box.left - image.left) / image.width,
                (box.top - image.top) / image.height, box.width / image.width,
                box.height / image.height];
      });
    });
    const images = every("img").map(function (image) { return image.getBoundingClientRect(); });
    seen.shape = images.map(function (box) { return box.width / box.height; });
    seen.width = images.map(function (box) { return box.width; });
    """
    LINES_AT = {(1920, 1080): [(400, 300, 250, 20), (1500, 900, 300, 30)],
                (1280, 1024): [(20, 1000, 640, 18)]}

    @classmethod
    def words(cls):
        for number, (size, boxes) in enumerate(cls.LINES_AT.items()):
            begun = {"client": cls.who["laptop"], "sha256": "0" * 64,
                     "name": ring.segment_name("v", DAY + 8 * HOUR - 300 * number + 300)}
            cls.store.screen_text.write(
                begun, ENGINE, size=list(size),
                chosen=[[0, 0, 60_000, 1], [60_000, 60_000, 300_000, 1]],
                read=[[0, [line("Notes"), *(line("budget", top, left, width, height)
                                            for left, top, width, height in boxes)]],
                      [60_000, [line("nothing")]]])

    def test_each_frame_lies_around_its_line(self):
        self.assertEqual(len(self.places("found")), len(self.LINES_AT))
        for (size, boxes), shares in zip(self.LINES_AT.items(), self.seen["shares"], strict=True):
            around = size[0] / 80
            wanted = [(name, (left - around) / size[0], (top - around) / size[1],
                       (width + 2 * around) / size[0], (height + 2 * around) / size[1])
                      for left, top, width, height in boxes for name in ("under", "over")]
            for (name, *share), (called, *found) in zip(wanted, shares, strict=True):
                with self.subTest(size=size, name=name):
                    self.assertEqual(called, name)
                    for one, other in zip(share, found, strict=True):
                        self.assertAlmostEqual(one, other, delta=0.01)

    def test_a_frame_does_not_hide_its_line(self):
        """Its two strokes reach two pixels inward."""
        for ((wide, _), boxes), shares, width in zip(self.LINES_AT.items(), self.seen["shares"],
                                                     self.seen["width"], strict=True):
            self.assertGreater(width, 180)
            for (left, _, across, _), share in zip(boxes, shares[::2], strict=True):
                self.assertGreater((left / wide - share[1]) * width, 2)
                self.assertGreater((share[1] + share[3] - (left + across) / wide) * width, 2)

    def test_the_picture_has_the_proportions_of_the_recorded_one(self):
        for (width, height), shape in zip(self.LINES_AT, self.seen["shape"], strict=True):
            self.assertAlmostEqual(shape, width / height, delta=0.02)


SPEECH = "No speech recognizer is installed. Install it with: example-installer <b>speech</b>"


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Said(Several):
    """What was said in the meetings, beside what stood on the screens."""

    MISSING = {"budget": {"meetings": 14, "without": 2, "sentence": SPEECH},
               "one": {"meetings": 14, "without": 1, "sentence": None},
               "monday": {"meetings": 1, "without": 1, "sentence": None},
               "nowhere": {"meetings": 3, "without": 0, "sentence": None},
               "today": {**NO_MEETINGS, "open": 1}, "now": {**NO_MEETINGS, "open": 2},
               "lately": {"meetings": 3, "without": 0, "open": 1, "sentence": None},
               "since": {"meetings": 3, "without": 2, "open": 1, "sentence": None},
               "just": {"meetings": 3, "without": 1, "in_part": 1, "open": 0, "sentence": None},
               "slow": {"meetings": 4, "without": 3, "in_part": 2, "open": 1, "sentence": None},
               "call": {**NO_MEETINGS, "open": 1, "open_until": [DAY + 9 * HOUR - 12]},
               "calls": {**NO_MEETINGS, "open": 3,
                         "open_until": [DAY + 9 * HOUR - 12, DAY + 9 * HOUR + 300]}}

    STEPS = """
    seen.today = await asks("today");
    seen.now = await asks("now");
    seen.lately = await asks("lately");
    seen.since = await asks("since");
    seen.just = await asks("just");
    seen.slow = await asks("slow");
    seen.call = await asks("call");
    seen.calls = await asks("calls");
    seen.found = await asks("Budget");
    seen.lacks = await asks("budget");
    seen.both = await asks("budget friday");
    seen.once = await asks("monday");
    seen.none = await asks("nowhere");
    seen.apart = await asks("budget nowhere");
    seen.one = await asks("one");
    seen.long = await asks("harbor");
    seen.lasts = [lasts(/*AT*/ + 605.2, /*AT*/ + 659, "UTC"), writes(/*AT*/ + 100.9, "UTC").when];
    seen.inside = every("b, script, .words img").length;
    /* A place in a meeting that is the only one: there and back. */
    seen.only = await asks("only-said");
    await chosen("Tasks");
    await chosen("Search");
    seen.unopened = stands();
    await after(function () { every(".place")[0].click(); });
    seen.led = [words(), byId("moment").textContent];
    history.back();
    seen.back = await rested();
    """
    AT = DAY + 8 * HOUR
    BEFORE, AFTER = "said before " * 100, " said after" * 100

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a budget"]))

    @classmethod
    def said(cls):
        return [
            met(cls.who["laptop"], (cls.AT + 900, "them", f"{cls.BEFORE}the harbor{cls.AFTER}"),
                (cls.AT + 910, "me", f"{cls.BEFORE}harbor"),
                (cls.AT + 920, "them", f"harbor{cls.AFTER}")),
            met(cls.who["laptop"], (cls.AT + 800, "me", "-" * 494 + "harbor")),
            met(cls.who["laptop"], (cls.AT + 605.2, "them", "The budget is due by Friday."),
                (cls.AT + 620, "me", "The BUDGET? Not before Monday."),
                (cls.AT + 655, "them", f"A {MARKUP} for the budget"), more=2),
            met(cls.who["studio"], (cls.AT + 100.9, "me", "one budget"), more=1),
            met(cls.who["laptop"], (cls.AT + 60.75, "them", "only-said")),
        ]

    @classmethod
    def given(cls):
        return {"AT": cls.AT}

    def heard(self, step):
        return self.seen[step]["said"]

    def test_each_list_has_its_head_and_asks_for_itself_with_the_same_words(self):
        self.assertEqual([self.seen["found"]["head"], self.heard("found")["head"]],
                         ["On the screens", "Said in meetings"])
        for name in ("search", "said"):
            with self.subTest(name=name):
                self.assertEqual(self.queries("both", name), ["words=budget+friday"])

    def test_a_place_has_its_times_its_computer_and_who_said_what_with_the_words_marked(self):
        marked = MARKUP
        found = self.heard("found")["places"]
        self.assertEqual([place["lines"] for place in found], [
            ["them The [budget] is due by Friday.", "me The [BUDGET]? Not before Monday.",
             f"them A {marked} for the [budget]"], ["me one [budget]"]])
        self.assertEqual([place["when"] for place in found], self.seen["lasts"])
        self.assertEqual([place["computer"] for place in found], ["laptop", "studio"])
        self.assertEqual([place["more"] for place in found], ["2 more turns", "1 more turn"])
        self.assertEqual([place["more"] for place in self.heard("only")["places"]], [""])
        self.assertEqual(self.seen["inside"], 0, "what was said is text")

    def test_of_a_long_turn_the_part_around_the_first_word_is_shown(self):
        """A recognizer of the person's own can give a whole meeting as one turn."""
        long, whole = self.heard("long")["places"]
        self.assertEqual(long["lines"], [
            f"them \u2026{self.BEFORE[-121:]}the [harbor]{self.AFTER[:369]}\u2026",
            f"me \u2026{self.BEFORE[-494:]}[harbor]",
            f"them [harbor]{self.AFTER[:494]}\u2026"])
        self.assertEqual(whole["lines"], ["me " + "-" * 494 + "[harbor]"])

    def test_a_place_is_a_link_to_the_second_in_which_its_first_turn_began(self):
        """As a press on that turn in the transcript leads there."""
        self.assertEqual([place["words"] for place in self.heard("found")["places"]], [
            {"job": "acme", "view": "timeline", "client": self.who["laptop"],
             "at": str(self.AT + 605)},
            {"job": "acme", "view": "timeline", "client": self.who["studio"],
             "at": str(self.AT + 100)}])
        address, moment = self.seen["led"]
        self.assertEqual((address["client"], address["at"]),
                         (self.who["laptop"], str(self.AT + 60)))
        self.assertTrue(moment.startswith("laptop, "), moment)

    def test_the_number_is_said_in_a_sentence_also_where_nothing_was_found(self):
        for step, sentence in (
                ("found", "“Budget” came up in meetings 2 times, the newest first."),
                ("both", "“budget” and “friday” came up in meetings together once."),
                ("once", "“monday” came up in meetings once."),
                ("none", "No transcript has “nowhere”."),
                ("apart", "No transcript has “budget” and “nowhere” together.")):
            with self.subTest(step=step):
                self.assertEqual(self.heard(step)["count"], sentence)

    def test_what_was_not_searched_is_said_and_what_the_server_lacks(self):
        """By the server's own words for that, as text."""
        why = " Why: jobos server meetings acme"
        begins, silent = "of acme may still be going on, and", (
            "words are there yet. They are searched once they are. What they wait for: jobos "
            "server meetings acme")
        goes_on = f"A meeting {begins} none of its {silent}"
        later = "Later words are searched once they are there."
        to_come = (" are not there yet, and are searched once they are. What they wait for: jobos "
                   "server meetings acme")
        for step, sentences in (
                ("just", ["Some words of 1 meeting" + to_come]),
                ("slow", ["1 of 4 meetings has no transcript." + why,
                          "Some words of 2 meetings" + to_come, goes_on]),
                ("lacks", [SPEECH, "2 of 14 meetings have no transcript." + why]),
                ("one", ["1 of 14 meetings has no transcript." + why]),
                ("once", ["1 of 1 meeting has no transcript." + why]),
                ("none", ["Every meeting has a transcript."]),
                ("both", ["No meetings are found for acme yet."]),
                ("today", [goes_on]), ("lately", [goes_on]),
                ("since", ["2 of 3 meetings have no transcript." + why, goes_on]),
                ("now", [f"2 meetings {begins} none of their {silent}"]),
                ("call", [f"A meeting {begins} is searched up to 09:00. {later}"]),
                ("calls", [f"2 meetings {begins} are searched up to 09:00 at "
                           f"least. {later}", goes_on])):
            with self.subTest(step=step):
                self.assertEqual(self.heard(step)["read"], sentences)

    def test_places_in_meetings_are_places_to_come_back_to(self):
        self.assertEqual((self.places("only"), len(self.heard("only")["places"])), ([], 1))
        self.assertEqual(self.seen["unopened"]["placed"], "title")
        self.assertEqual(self.seen["back"]["placed"], 0)
        self.assertEqual(self.heard("back")["places"], self.heard("only")["places"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Apart(Searched):
    """One list that is late, that fails or that has older places leaves the other one alone."""

    STEPS = """
    let release = null;
    function held(name) {
      late[name] = new Promise(function (resolve) { release = resolve; });
    }
    for (const name of ["search", "said"]) {
      held(name);
      seen[name] = await asks("page");
      late[name] = null;
      release();
      seen[name + "Then"] = await rested();
      instead[name] = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
      seen[name + "Fails"] = await asks("page");
      delete instead[name];
    }
    held("said");
    await asks("page");
    await chosen("Tasks");
    late.said = null;
    release();
    await chosen("Search");
    seen.returned = await rested();
    seen.newest = await asks("page");
    every(".older")[1].click();
    seen.further = await rested();
    seen.empty = await asks("nothing");
    """

    @classmethod
    def words(cls):
        cls.read("laptop", "08:00", (0, ["Notes", "a page"]), (60, "nothing"))

    @classmethod
    def said(cls):
        return [met(cls.who["laptop"], (DAY + 9 * HOUR - 60 * number, "them", f"page {number}"))
                for number in range(1, 24)]

    def test_a_list_that_is_late_does_not_hold_up_the_other_one(self):
        for late, other in (("search", "said"), ("said", "search")):
            with self.subTest(late=late):
                first, then = self.lists(late), self.lists(late + "Then")
                self.assertEqual((first[late]["count"], first[late]["places"]), ("Looking.", []))
                self.assertGreater(len(first[other]["places"]), 0)
                self.assertGreater(len(then[late]["places"]), 0)
                self.assertEqual(then[other], first[other])

    def lists(self, step):
        found = self.seen[step]
        return {"said": found["said"], "search": {key: found[key] for key in found["said"]}}

    def test_a_list_that_fails_says_so_in_its_own_place(self):
        for fails, other in (("search", "said"), ("said", "search")):
            with self.subTest(fails=fails):
                found = self.lists(fails + "Fails")
                self.assertEqual((found[fails]["trouble"], found[fails]["count"],
                                  found[fails]["places"], found[fails]["read"]),
                                 ("The server answered: the disk is full.", "", [], []))
                self.assertEqual(found[other]["trouble"], "")
                self.assertGreater(len(found[other]["places"]), 0)

    def test_what_was_waited_for_is_asked_for_again_when_the_view_is_chosen_again(self):
        returned = self.lists("returned")["said"]
        self.assertEqual((len(returned["places"]), returned["trouble"]), (20, ""))

    def test_another_question_takes_the_places_of_both_lists_away(self):
        """The word is that of a screen, and nobody said it."""
        empty = self.lists("empty")
        self.assertEqual((len(empty["search"]["places"]), empty["said"]["places"]), (1, []))

    def test_each_list_brings_its_own_older_places(self):
        newest, further = self.lists("newest"), self.lists("further")
        self.assertEqual((newest["said"]["older"], newest["search"]["older"]), (1, 0))
        self.assertEqual([place["lines"] for place in further["said"]["places"]],
                         [[f"them [page] {number}"] for number in range(1, 24)])
        self.assertEqual(further["said"]["older"], 0)
        self.assertEqual(further["search"], newest["search"])
        self.assertEqual(self.queries("further", "said"), ["words=page&next=20"])
        self.assertEqual(self.queries("further", "search"), [])
        self.assertEqual(newest["said"]["count"], "“page” came up in meetings more than 20 times. "
                                                  "These are the newest 20.")


class HowFar(Searched):
    """Under the places stands how far the screens are read. A class has the computers with what
    became of their recordings, and the sentences are those of `jobos server search`."""

    STEPS = """
    seen.found = await asks("budget");
    seen.lasts = {};
    /*TIMES*/.forEach(function (from, place, all) {
      all.slice(place + 1).forEach(function (to) {
        seen.lasts[from + " " + to] = lasts(from, to, "UTC");
      });
    });
    """

    COMPUTERS = {}      # by the name: the minutes recorded, and what was read of each file
    SKIPPED = ()

    @classmethod
    def records(cls):
        for number, (name, (minutes, _)) in enumerate(cls.COMPUTERS.items()):
            cls.paired(name, name, f"{number + 10}0000")
            if minutes:
                cls.recorded(name, "08:00", f"08:{minutes:02}")
        super().records()
        cls.SETTINGS = {"screen_text": {"skip_computers": list(cls.SKIPPED)}}

    @classmethod
    def words(cls):
        for name, (_, files) in cls.COMPUTERS.items():
            for number, pictures in enumerate(files):
                if pictures:
                    cls.read(name, f"08:{5 * number:02}", *pictures)

    @classmethod
    def given(cls):
        return {"TIMES": [DAY + 8 * HOUR + 300 * number for number in range(13)]}

    def sentences(self, within=False, start=0, end=None):
        """What the command says of the same records, with the times as the browser writes them."""
        def span(first, last, *_):
            return self.seen["lasts"][f"{first:.0f} {last:.0f}"]
        read = text_search.progress(self.store, "acme", self.SETTINGS, self.NOW, start, end)
        return [text_cli._how_far(name, numbers, its, "acme", self.SETTINGS,
                                  types.SimpleNamespace(span=span), within)
                for name, numbers, its in text_cli._by_name(
                    read, text_cli._names(self.store, "acme"))]


READ = [(0, ["Notes", "a budget"])]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NotAllRead(HowFar):
    COMPUTERS = {
        "atlas": (30, [READ, [(0, "a"), (60, WAITS)], None, None, [(0, "a"), (60, FAILED)], READ]),
        "desk": (10, [None, READ]),
        "kiosk": (10, []),
        "nook": (5, []),
        "quiet": (0, []),
        "tower": (10, []),
    }
    SKIPPED = ("kiosk",)

    def test_each_computer_has_the_sentence_that_the_command_prints(self):
        """Of one that the settings leave out the command names the setting, which the page does not
        know."""
        sentences = self.sentences()
        self.assertEqual(len(sentences), 7)
        left_out = [one for one in sentences if "skip_computers" in one]
        self.assertEqual(len(left_out), 1)
        self.assertEqual(self.seen["found"]["read"], [
            "The screen of kiosk is not read: the server's settings leave it out "
            "(screen_text.skip_jobs or screen_text.skip_computers)."
            if one in left_out else one for one in sentences])
        said = " ".join(sentences)
        for part in ("2 recordings that wait", "1 that is read in part", "1 that could not be read",
                     "there is 1 recording that waits", "there are 2 recordings that wait",
                     "Nothing is recorded of quiet yet."):
            self.assertIn(part, said, "the records of this class have each kind")

    def test_the_question_how_far_is_about_all_that_was_ever_recorded(self):
        """Without a beginning the answer would be about the last days alone."""
        self.assertEqual(self.queries("found", "text"), ["start=0"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InThatTime(HowFar):
    """How far the screens of a stretch are read."""

    SINCE, UNTIL = DAY + 8 * HOUR + 300, DAY + 8 * HOUR + 1200
    START = f"job=acme&view=search&since={SINCE}&until={UNTIL}"
    COMPUTERS = {"atlas": (30, [READ, READ, None, READ, None, None]), "desk": (5, [READ]),
                 "quiet": (0, [])}

    def test_each_computer_has_the_sentence_that_the_command_prints_for_the_stretch(self):
        sentences = self.sentences(True, self.SINCE, self.UNTIL)
        self.assertEqual(self.seen["found"]["read"], sentences)
        self.assertIn("Nothing was recorded of desk in that time.", sentences)
        self.assertIn("but for 1 recording that waits.", " ".join(sentences))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PassedOver(HowFar):
    """The recordings are older than those that the server reads by itself."""

    NOW = DAY + 30 * 24 * HOUR
    COMPUTERS = {"atlas": (15, [READ, None, None])}

    def test_a_recording_that_will_not_be_read_is_said_to_be_one(self):
        sentences = self.sentences()
        self.assertIn("2 recordings that will not be read", sentences[0])
        self.assertEqual(self.seen["found"]["read"], sentences)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NothingRecorded(HowFar):
    """Everything is read, and one computer has recorded nothing yet."""

    COMPUTERS = {"atlas": (10, [READ, READ]), "quiet": (0, [])}

    @classmethod
    def words(cls):
        super().words()
        for minute in range(0, 60, 5):
            cls.read("laptop", f"08:{minute:02}", *READ)

    def test_a_computer_without_a_recording_is_not_said_to_be_read(self):
        sentences = self.sentences()
        self.assertEqual(self.seen["found"]["read"], sentences)
        self.assertEqual(sentences[-1], "Nothing is recorded of quiet yet.")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class RecordedNow(NothingRecorded):
    """The first recording of `quiet` goes on, and nothing of it is here yet."""

    STEPS = HowFar.STEPS + """
    location.hash = new URLSearchParams(Object.assign(words(), {
      since: /*SINCE*/, until: /*SINCE*/ + 60, of: /*QUIET*/ })).toString();
    await rested();
    one(".then summary").click();
    seen.lately = await rested();
    """

    @classmethod
    def words(cls):
        super().words()
        cls.store.report(cls.who["quiet"], report(open_=int(cls.NOW) - 120))
        with cls.store.transaction() as db:     # it was paired some minutes ago
            db.execute("UPDATE clients SET created_at = ?, seen_at = ? WHERE id = ?",
                       (cls.NOW - 600, cls.NOW - 30, cls.who["quiet"]))

    @classmethod
    def given(cls):
        return {**super().given(), "SINCE": int(cls.NOW) - 65, "QUIET": cls.who["quiet"]}

    def test_a_computer_without_a_recording_is_not_said_to_be_read(self):
        sentences = self.sentences()
        self.assertEqual(self.seen["found"]["read"], sentences)
        self.assertEqual(sentences[-1],
                         "What quiet records now shows here within about ten minutes.")

    def test_a_time_of_which_nothing_is_here_yet_does_not_say_that_nothing_was_recorded(self):
        self.assertEqual(self.seen["lately"]["then"], {
            "open": True, "text": None, "trouble": "",
            "says": ["What is recorded now shows here within about ten minutes."]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AllRead(Searched):
    """Everything is read, and the engine is gone since."""

    LACKS = LACKS

    STEPS = """
    seen.found = await asks("budget");
    instead.text = [500, JSON.stringify({ error: "server", message: "the disk is full" })];
    seen.refused = await asks("budget");
    """

    @classmethod
    def words(cls):
        for minute in range(0, 60, 5):
            cls.read("laptop", f"08:{minute:02}", (0, ["Notes", "a budget"]))

    def test_one_sentence_says_that_all_is_read(self):
        self.assertEqual(self.seen["found"]["read"][1:],
                         ["All that was recorded of the screens is read."])

    def test_what_the_server_lacks_is_said_in_its_words_with_the_command_that_helps(self):
        """As text, whatever a package of somebody else says of itself."""
        self.assertEqual(self.seen["found"]["read"][0], LACKS)

    def test_where_the_answer_does_not_come_the_places_stay_and_the_view_says_so(self):
        refused = self.seen["refused"]
        self.assertEqual((len(refused["places"]), refused["trouble"]), (1, ""))
        self.assertEqual(refused["read"], ["The server answered: the disk is full."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Nobody(Searched):
    """A job without a computer."""

    START = "job=globex&view=search"

    STEPS = """
    seen.found = await asks("budget");
    """

    def test_the_view_says_how_a_computer_is_paired(self):
        found = self.seen["found"]
        self.assertEqual(found["count"], "No screen showed “budget”.")
        self.assertEqual(found["read"], [text_cli._nobody("globex")])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    """The view in a window of the size of a class, with lines and names that are longer than it is
    wide and have no place at which a line can break."""

    LONG = "budget" + "ofthenorthshelves" * 30

    STEPS = """
    function lies(element) {
      const box = element.getBoundingClientRect();
      return { left: box.left, top: box.top, right: box.right, bottom: box.bottom,
               width: box.width, height: box.height };
    }
    location.hash = "job=acme&view=search&since=/*SINCE*/&until=/*UNTIL*/&of=/*LONG*/";
    await until("the field", function () { return one("#view-search input"); });
    const field = one("#view-search input");
    field.value = "budget";
    field.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await until("the places", function () { return all("#view-search .place").length; });
    one("#view-search .then summary").click();
    await until("the text", function () { return one("#view-search .then pre").textContent; });
    await sleep(500);
    const root = document.documentElement;
    seen.view = [root.clientWidth, root.scrollWidth];
    seen.boxes = {};
    ["input[type=text]", ".asks button", ".period label", "input[type=date]", ".then summary",
     ".then pre", ".then button", ".found", ".place", ".shot", ".words", ".when", ".computer",
     ".title", ".lines li", ".count", ".read p"].forEach(function (name) {
      seen.boxes[name] = all("#view-search " + name).map(lies);
    });
    const text = one("#view-search .then pre");
    const fits = [text.scrollWidth - text.clientWidth, lies(text).height];
    text.textContent += "\\na line".repeat(500);
    text.scrollTop = 400;
    seen.text = fits.concat(lies(text).height, text.scrollTop,
      parseFloat(getComputedStyle(root).fontSize));
    /* As narrow as the smallest telephones are. */
    one("#view-search").style.width = "18rem";
    seen.small = ["#view-search", "#view-search input", "#view-search .asks button"].map(
      function (name) { return lies(one(name)); });
    """

    @classmethod
    def steps(cls):
        start = DAY + 8 * HOUR
        return (super().steps().replace("/*SINCE*/", str(start))
                .replace("/*UNTIL*/", str(start + HOUR)).replace("/*LONG*/", cls.who["long"]))

    @classmethod
    def records(cls):
        super().records()
        cls.paired("long", "aname" * 40, "d00000")
        cls.recorded("long", "08:00", "08:05")
        begun = {"client": cls.who["long"], "sha256": "0" * 64,
                 "name": ring.segment_name("v", DAY + 8 * HOUR)}
        cls.store.screen_text.write(begun, ENGINE, size=SIZE, chosen=[[0, 0, 300_000, 1]],
                                    read=[[0, lines([cls.LONG, cls.LONG + " again"])]])
        said = saying([met(cls.who["long"], (DAY + 8 * HOUR, "them", cls.LONG))], {
            "budget": {**NO_MEETINGS, "open": 2, "open_until": [DAY + 9 * HOUR]}})
        for_said = mock.patch.object(app, "OWNERS", (said, *app.OWNERS))
        for_said.start()
        cls.addClassCleanup(for_said.stop)

    def test_nothing_is_wider_than_the_window(self):
        width, scrolled = self.seen["view"]
        self.assertLessEqual(scrolled, width)
        for name, boxes in self.seen["boxes"].items():
            self.assertTrue(boxes, name)
            for box in boxes:
                with self.subTest(element=name):
                    self.assertGreater(box["width"], 0)
                    self.assertGreaterEqual(box["left"], -0.5)
                    self.assertLessEqual(box["right"], width + 0.5)

    def test_the_text_of_the_stretch_scrolls_in_its_place(self):
        too_wide, height, highest, scrolled, rem = self.seen["text"]
        self.assertEqual(too_wide, 0)
        self.assertLess(height, highest)
        self.assertAlmostEqual(highest, 32 * rem, delta=1)
        self.assertEqual(scrolled, 400)

    def test_the_field_and_its_button_are_in_one_line_and_as_high_as_each_other(self):
        (field,), (button,) = (self.seen["boxes"][name]
                               for name in ("input[type=text]", ".asks button"))
        self.assertLess(field["right"], button["left"])
        self.assertAlmostEqual(field["top"], button["top"], delta=1)
        self.assertAlmostEqual(field["height"], button["height"], delta=1)
        self.assertGreater(field["width"], 200)
        view, field, button = self.seen["small"]
        self.assertLessEqual(button["right"], view["right"] + 0.5)
        self.assertGreater(field["width"], 100)

    def test_the_day_stands_beside_its_choice_and_a_choice_that_fits_is_one_line(self):
        [every, one, _], [day] = (self.seen["boxes"][name]
                                  for name in (".period label", "input[type=date]"))
        self.assertLess(every["height"], 40)
        self.assertLess(one["right"], day["left"])
        self.assertLess(day["top"], one["top"] + one["height"] / 2)
        self.assertGreater(day["bottom"], one["top"] + one["height"] / 2)

    def test_the_lists_are_beside_each_other_or_below_each_other_in_a_narrow_window(self):
        screens, meetings = self.seen["boxes"][".found"]
        if self.WINDOW[0] > 992:
            self.assertLess(screens["right"], meetings["left"])
            self.assertAlmostEqual(screens["top"], meetings["top"], delta=1)
            self.assertGreater(screens["width"], meetings["width"])
        else:
            self.assertLess(screens["bottom"], meetings["top"])
            self.assertAlmostEqual(screens["left"], meetings["left"], delta=1)

    def test_a_picture_is_beside_its_words_or_above_them_in_a_narrow_window(self):
        [shot], [words, _] = self.seen["boxes"][".shot"], self.seen["boxes"][".words"]
        if self.WINDOW[0] > 704:
            self.assertLess(shot["right"], words["left"])
            self.assertAlmostEqual(shot["width"], 192 if 992 <= self.WINDOW[0] < 1280 else 256,
                                   delta=1)
        else:
            self.assertLess(shot["bottom"], words["top"])
            self.assertAlmostEqual(shot["width"], words["width"], delta=1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Wide):
    WINDOW = (500, 900)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Between(Wide):
    """The lists are below each other here, and each picture is beside its words."""

    WINDOW = (800, 900)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Beside(Wide):
    """The lists are beside each other as soon as there is room, and the pictures are smaller."""

    WINDOW = (1040, 800)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Middle(Wide):
    WINDOW = (1366, 768)


class Sheet(unittest.TestCase):
    def test_the_view_has_no_color_of_its_own(self):
        """So it holds in the light and in the dark, as `tests/test_page_files.py` holds the colors
        of the page."""
        sheet = re.sub(r"/\*.*?\*/", "", page.file("search.css").decode(), flags=re.DOTALL)
        self.assertNotRegex(sheet, r"#[0-9a-fA-F]{3,8}\s*[;,)]|rgb|hsl|color-mix|prefers-color")
        self.assertEqual(set(re.findall(r"var\(--(\w+)\)", sheet))
                         - {"paper", "surface", "ink", "muted", "line", "accent", "sans", "serif",
                            "mono", "pad"}, set())


if __name__ == "__main__":
    unittest.main()
