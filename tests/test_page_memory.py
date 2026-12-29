"""The view of a job's memory on the server's page, in a headless Chrome: the statements of what was
decided, promised and left open, each with the words that it rests on.

The page is driven as in `tests/test_page_settings_browser.py`. Its browser is on UTC, and the job's
clock is twelve hours behind it, so that a view which went by the wrong one would show another day.
The statements are written into the records as an agent and the person write them
(`Statements.write`), from meetings with a transcript, from documents and for days, all with made-up
names. `tests/test_statements_store.py` holds what the server does with one.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import itertools
import unittest
from datetime import datetime
from unittest import mock
from urllib.parse import parse_qsl

from jobos import files
from jobos.server import clock, transcribe
from jobos.server.statements import KINDS, wording_of
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BEHIND
from tests.test_page_settings_browser import Settled
from tests.test_page_tasks_browser import UNREACHABLE

CHECKED = ("JobOS has checked that the quoted words stand in their source. It has not checked that "
           "a statement follows from them, or whose it is: an unread one is an agent's, and nobody "
           "has read it yet.")
READS = "The daily pass reads this job's meetings for statements. Settings"
READS_NOT = "The daily pass does not read this job's meetings for statements. Settings"
BEGIN = ("Nothing is in the memory of this job yet. The daily pass writes statements after a "
         "meeting once you turn that on under Settings, and an agent writes them in a chat when "
         "you ask it to. You can write one yourself: "
         "jobos server statement add {} --kind fact TEXT")


def at(text):
    """A moment by the clock of the job, such as `2026-03-14 10:15`."""
    return int(datetime.fromisoformat(f"{text}+00:00").timestamp()) + BEHIND


def says(kind, text, quote=None, **more):
    """A statement as an agent gives it."""
    return {"kind": kind, "text": text, **({"quote": quote} if quote else {}), **more}


class InMemory(Settled):
    """A page that shows the memory of a job. A class writes what is in it with `remembers`. The
    server takes a statement of the daily pass only while the pass is to read the job's meetings."""

    SET = {"zone": NOBODYS_ZONE, "read_meetings": True}
    START = "job=acme&view=memory"
    BUDGET = 300_000

    BEGIN = Settled.BEGIN + """
    const holder = byId("view-memory");
    /* A request whose address has this in it gets no answer. */
    let gone = "";
    /* What an answer waits for before the page is given it, or null. */
    let waits = null;
    const through = window.fetch;
    window.fetch = function (address, more) {
      if (gone && String(address).indexOf(gone) >= 0) {
        return Promise.reject(new TypeError("no answer"));
      }
      const wait = waits;
      const answer = through(address, more);
      answer.catch(function () { });
      return wait ? wait.then(function () { return answer; }) : answer;
    };
    /* Have the test do something beside the page (`beside`). */
    async function beside(what) {
      const answer = await real.call(window, "/v1/owner/beside", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ what: what })
      });
      if (!answer.ok) {
        throw new Error("beside the page it was refused: " + await answer.text());
      }
    }
    function visible(element) {
      return element.getClientRects().length > 0;
    }
    /* What is seen of the elements of this kind in a part of the view. */
    function sees(within, selector) {
      return Array.from(within.querySelectorAll(selector)).filter(visible).map(function (one) {
        return one.textContent;
      });
    }
    /* Where the links of this kind lead: their words, and those of their addresses. */
    function leads(within, selector) {
      return Array.from(within.querySelectorAll(selector)).filter(visible).map(function (one) {
        return [one.textContent, one.getAttribute("href")];
      });
    }
    /* A statement as it stands in the list. Its first line has parts that are hidden where there is
       nothing to say, so this is what is seen of it. */
    function stated(one) {
      return { about: one.querySelector(".about").innerText.split(/\\s+/).filter(Boolean).join(" "),
               text: sees(one, ".text").join(),
               at: leads(one, ".about a"), marks: sees(one, ".marks") };
    }
    /* The list: each day with its sources, and each source with its statements. */
    function list() {
      return Array.from(holder.querySelectorAll(".remembered > li")).map(function (day) {
        return [sees(day, "h2").join(), Array.from(day.querySelectorAll(".source")).map(
          function (source) {
            return [sees(source, "h3").join(),
                    Array.from(source.querySelectorAll(".statement")).map(stated)];
          })];
      });
    }
    /* The same with the texts of the statements alone. */
    function texts() {
      return list().map(function (day) {
        return [day[0], day[1].map(function (source) {
          return [source[0], source[1].map(function (one) { return one.text; })];
        })];
      });
    }
    /* What stands in the view beside the list. */
    function memory() {
      return {
        title: byId("title").textContent, tab: document.title, clock: byId("clock").textContent,
        said: byId("said").textContent, words: words(),
        tally: sees(holder, ".tally").join(), checked: sees(holder, ".checked").join(),
        reads: leads(holder, ".reads a").concat(sees(holder, ".reads")),
        kinds: sees(holder, ".kinds button"), pressed: sees(holder, ".kinds [aria-pressed=true]"),
        begin: sees(holder, ".begin").join(), none: sees(holder, ".none").join(),
        more: sees(holder, ".more").join(), trouble: sees(holder, ".trouble"),
        statements: sees(holder, ".statement .text")
      };
    }
    /* The questions for the list since the last call: what each asked for. */
    function questions() {
      return asked.splice(0).filter(function (one) { return one[0] === "statements"; }).map(
        function (one) { return one[1]; });
    }
    function button(says, within) {
      return Array.from((within || holder).querySelectorAll("button")).filter(function (one) {
        return visible(one) && one.textContent.indexOf(says) === 0;
      })[0];
    }
    async function press(says, within) {
      await after(function () { button(says, within).click(); });
      return memory();
    }
    async function led(address) {
      await opened(address);
      return memory();
    }
    /* The statement with this text. */
    function item(text) {
      return Array.from(holder.querySelectorAll(".statement")).filter(function (one) {
        return one.querySelector(".text").textContent === text;
      })[0];
    }
    function box() {
      return byId("memory-withdrawn");
    }
    /* Press the key that leads to the search: whether the page took it, the view that is shown
       then, and where the keyboard's place is. */
    async function slash() {
      const event = new KeyboardEvent("keydown", { key: "/", bubbles: true, cancelable: true });
      document.activeElement.dispatchEvent(event);
      await sleep(300);
      return [event.defaultPrevented, words().view, document.activeElement.id];
    }
    /* What opens below a statement: "quote" or "before". */
    function below(text, what) {
      return item(text).querySelector("details." + what);
    }
    /* Press its first line, and say what is seen of it then. */
    async function unfold(text, what) {
      await after(function () { below(text, what).querySelector("summary").click(); });
      return within(below(text, what));
    }
    function within(block) {
      const marks = Array.from(block.querySelectorAll("mark"));
      return { says: sees(block, "summary").join(), from: sees(block, ".hint").join(),
               words: sees(block, ".words").join(), trouble: sees(block, ".trouble"),
               marked: marks.map(function (mark) {
                 return [mark.previousSibling.textContent, mark.textContent];
               }),
               was: Array.from(block.querySelectorAll(".was")).filter(visible).map(function (one) {
                 return [one.querySelector(".about").innerText.split(/\\s+/).filter(Boolean)
                   .join(" "), sees(one, ".words").join()];
               }) };
    }
    /* Type into a field as a person does, a key every hundred milliseconds. */
    async function types(text, field) {
      const into = field || byId("memory-words");
      for (const sign of text) {
        into.value += sign;
        into.dispatchEvent(new Event("input", { bubbles: true }));
        await sleep(100);
      }
    }
    function cleared(field) {
      const into = field || byId("memory-words");
      into.value = "";
      into.dispatchEvent(new Event("input", { bubbles: true }));
    }
    /* What stands below the statements: the heading, the line under it, and the title, the text and
       the last line of each fact. */
    function facts() {
      return [sees(holder, ".facts h2").join(), sees(holder, ".facts > .hint").join(),
              Array.from(holder.querySelectorAll(".facts li")).filter(visible).map(function (one) {
                return [sees(one, "h3").join(), one.querySelector(".text").innerText,
                        sees(one, ".hint").join()];
              })];
    }
    /* What the browser writes of these moments by the job's clock. */
    seen.writes = Object.fromEntries(/*MOMENTS*/.map(function (moment) {
      return [moment, writes(moment, ZONE)];
    }));
    await begun();
    await sleep(500);
    """

    MOMENTS = ()        # those that a test writes as the page does

    @classmethod
    def given(cls):
        return {"MOMENTS": list(cls.MOMENTS)}

    @classmethod
    def records(cls):
        super().records()
        cls.numbers = itertools.count(1)
        cls.paired("desk", "desk", "d00000")
        cls.paired("tower", "tower", "c00000")
        cls.remembers()

    @classmethod
    def remembers(cls):
        """Write what is in the memory before the server listens."""

    @classmethod
    def beside(cls, what):
        """What the steps have done beside the page."""
        raise ValueError(f"nobody knows how to do this: {what}")

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/beside":
            cls.beside(handler._json()["what"])
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def meeting(cls, key, when, minutes, *said):
        """A meeting of a computer that began then by the clock of the job. `said` has the turns of
        its transcript: the second after its beginning, the side and the words. Its identifier."""
        start = at(when)
        [identifier] = cls.store.set_meetings(
            "acme", cls.who[key], start, [{"start": start, "end": start + 60 * minutes,
                                           "sound": "0" * 64}], until=start + 1)["added"]
        cls.said(identifier, *said)
        return identifier

    @classmethod
    def said(cls, identifier, *said):
        """Have a meeting have this transcript from now on."""
        start = cls.store.meeting("acme", identifier)["start"]
        files.write_json(transcribe.kept(cls.root, "acme", identifier)[0], {
            "input": "0" * 64, "turns": [
                {"start": start + second, "end": start + second + 5, "side": side, "text": text}
                for second, side, text in said]})
        cls.store.mark_meeting("acme", identifier, "ready")

    @classmethod
    def document(cls, title, text, when):
        with mock.patch.object(cls.store.notes, "clock", lambda: at(when)):
            return cls.store.notes.write("acme", {"kind": "document", "title": title,
                                                  "text": text})[0]["id"]

    @classmethod
    def stated(cls, when, *given, writer="chat", job="acme", **source):
        """Have an agent write statements of one source at that time by the clock of the job, or the
        person where `writer` is None. Their identifiers, which count up."""
        body = {**source, "statements": list(given), **({"writer": writer} if writer else {})}
        if "meeting" in source:
            body["wording"] = transcribe.wording(
                cls.store, cls.root, cls.store.meeting("acme", source["meeting"]))
        if "document" in source:
            body["wording"] = wording_of(cls.store.notes.note("acme", source["document"])["text"])
        by = clock.Clock("acme", NOBODYS_ZONE, True, lambda seconds: -BEHIND)
        with (mock.patch.object(cls.store, "clock", lambda: at(when)),
              mock.patch("jobos.server.statements.secrets.token_hex",
                         lambda size: f"{next(cls.numbers):0{2 * size}x}")):
            answers = cls.store.statements.write(job, body, cls.root, by, writer is None)
        return [answer["written"]["id"] for answer in answers["answers"]]

    @classmethod
    def done(cls, when, what, identifier, *said, job="acme"):
        """Have the person correct, withdraw or restore a statement at that time."""
        with mock.patch.object(cls.store, "clock", lambda: at(when)):
            getattr(cls.store.statements, what)(job, identifier, *said, "command")

    @classmethod
    def points(cls, key, when, minutes, name, seconds):
        """A meeting in which a point was settled at each of these seconds after its beginning, and
        an unread statement for each. Its identifier."""
        meeting = cls.meeting(key, when, minutes, *(
            (second, "them", f"Point number {number} of {name} is settled now.")
            for number, second in enumerate(seconds, 1)))
        given = [says(KINDS[number % 6], f"{name} {number}", f"point number {number} of {name}")
                 for number in range(1, len(seconds) + 1)]
        for first in range(0, len(given), 20):
            cls.stated("2026-03-14 18:00", *given[first:first + 20], meeting=meeting, writer="pass")
        return meeting

    def day(self, text):
        """A day as the page writes it, which the steps have by its noon."""
        return self.seen["writes"][str(at(f"{text} 12:00"))]["day"]

    def minute(self, text):
        return self.seen["writes"][str(at(text))]["minute"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Listed(InMemory):
    """Fifty-five statements: of two meetings that went on at the same time on two computers, of a
    document and for a day, of a meeting the day before, of a document that holds from a day on, and
    of a meeting twelve days before."""

    NOON = ("2026-03-14", "2026-03-13", "2026-03-12", "2026-03-02")
    MOMENTS = tuple(at(f"{day} {time}") for day in NOON for time in ("12:00", "10:15", "10:20",
                                                                     "15:00", "10:18"))

    @classmethod
    def remembers(cls):
        cls.points("desk", "2026-03-14 10:15", 60, "gates", range(180, 180 + 9 * 200, 200))
        cls.points("tower", "2026-03-14 10:20", 30, "lamps", range(60, 60 + 4 * 200, 200))
        cls.points("desk", "2026-03-13 15:00", 60, "roofs", range(30, 30 + 24 * 60, 60))
        cls.points("desk", "2026-03-02 10:15", 60, "doors", range(30, 30 + 10 * 60, 60))
        yards = cls.document("Yards", "The two northern yards.", "2026-03-14 09:00")
        cls.stated("2026-03-14 18:00", *(
            says("fact", f"yard {number}", "the two northern yards", whose=f"team {number}")
            for number in (1, 2, 3)), document=yards)
        for day, number in (("2026-03-14", 2), ("2026-03-12", 1)):
            cls.stated("2026-03-14 18:00", *(says("fact", f"own {day} {one}")
                                             for one in range(1, number + 1)),
                       day=day, writer=None)
        rules = cls.document("Rules", "No delivery on a Friday.", "2026-03-14 09:30")
        cls.stated("2026-03-14 18:00", says("constraint", "rule 1", "no delivery on a Friday",
                                            day="2026-03-12"),
                   says("constraint", "rule 2", "delivery on a Friday", day="2026-03-12"),
                   document=rules)

    STEPS = """
    seen.first = memory();
    seen.asked = questions();
    seen.list = texts();
    seen.whole = list();
    seen.titles = holder.getAttribute("aria-labelledby");
    button("More").focus();
    seen.second = await press("More");
    seen.then = [questions(), texts(), document.activeElement === button("More")];
    seen.last = await press("More");
    seen.end = [questions(), texts(), stated(document.activeElement).text];
    seen.named = await led("job=acme&view=memory&kind=question");
    seen.named.asked = questions();
    seen.link = list()[0][1][0][1][0].at[0];
    seen.lines = leads(holder, "h3 a");
    for (const name of ["Unread", "Constraints", "All"]) {
      seen[name] = await press(name);
      seen[name].asked = questions();
    }
    await press("Decisions");
    seen.unknown = await led("job=acme&view=memory&kind=wishes");
    questions();
    await sleep(150000);
    seen["by itself"] = questions();
    byId("title").focus();
    await press("More");
    await press("More");
    seen.elsewhere = [document.activeElement.id, texts().length];
    await press("Decisions");
    await job("globex");
    seen.other = memory();
    questions();
    await after(function () { holder.querySelector(".more").click(); });
    seen.other.asked = questions();
    """

    FIRST = [
        ["2026-03-14", [["2026-03-14 10:15", [f"gates {number}" for number in range(9, 0, -1)]],
                        ["2026-03-14 10:20", [f"lamps {number}" for number in range(4, 0, -1)]],
                        ["Yards", ["yard 3", "yard 2", "yard 1"]],
                        ["", ["own 2026-03-14 2", "own 2026-03-14 1"]]]],
        ["2026-03-13", [["2026-03-13 15:00", ["roofs 24", "roofs 23"]]]]]

    def as_the_page(self, days):
        """A list as it stands here, with its days and times as the page writes them."""
        return [[self.day(day), [[f"{self.minute(name)}, a meeting" if name[:2] == "20" else name,
                                  statements] for name, statements in sources]]
                for day, sources in days]

    def test_twenty_statements_and_then_thirty_more_stand_under_their_days_and_sources(self):
        """The newest first. The statements of one source stand together, also where two meetings
        went on at the same time, and what comes later goes to the day and the source that are
        there."""
        self.assertEqual(self.seen["list"], self.as_the_page(self.FIRST))
        whole = [self.FIRST[0],
                 ["2026-03-13", [["2026-03-13 15:00", [f"roofs {number}"
                                                       for number in range(24, 0, -1)]]]],
                 ["2026-03-12", [["Rules", ["rule 2", "rule 1"]], ["", ["own 2026-03-12 1"]]]]]
        doors = [f"doors {number}" for number in range(10, 0, -1)]
        for name, there in (("then", doors[:5]), ("end", doors)):
            with self.subTest(step=name):
                self.assertEqual(self.seen[name][1], self.as_the_page([
                    *whole, ["2026-03-02", [["2026-03-02 10:15", there]]]]))
        self.assertEqual([self.seen[name]["more"] for name in ("first", "second", "last")],
                         ["More", "More", ""])

    def test_the_keyboards_place_goes_on_to_what_came_with_the_last_press(self):
        """Where it was on the button. Not every browser gives it to one that was clicked."""
        self.assertTrue(self.seen["then"][2], "it stays on the button while that is there")
        self.assertEqual(self.seen["end"][2], "doors 5")
        self.assertEqual(self.seen["elsewhere"], ["title", 4])

    def test_the_list_is_asked_for_twenty_at_a_time_and_then_thirty_behind_the_last_one(self):
        self.assertEqual(self.seen["asked"], [{"limit": "20"}])
        for name, text in (("then", "roofs 23"), ("end", "doors 6")):
            [last] = [one for one in self.store.statements.every("acme") if one["text"] == text]
            self.assertEqual(self.seen[name][0], [
                {"limit": "30", "before": f"{last['at']:.0f},{last['id']}"}])
        self.assertEqual(self.seen["by itself"], [], "it does not ask again by itself")

    def test_the_heading_says_what_the_memory_holds_and_what_was_checked(self):
        """The heading is the page's, which says whose clock it is under it."""
        first = self.seen["first"]
        self.assertEqual((first["title"], first["tab"], self.seen["titles"]),
                         ("Acme Ltd, Memory", "JobOS: Acme Ltd, Memory", "title"))
        self.assertEqual(first["clock"], f"Times are acme's clock ({NOBODYS_ZONE}).")
        self.assertEqual(first["tally"], "55 statements from 4 meetings, 2 documents and 2 days. "
                                         "52 are unread.")
        self.assertEqual(first["checked"], CHECKED)
        self.assertEqual(first["reads"], [["Settings", "#job=acme&view=settings"], READS])
        self.assertEqual((first["begin"], first["none"], first["said"]), ("", "", ""))

    def test_eight_buttons_say_how_many_each_shows_and_one_is_chosen(self):
        """Whichever is chosen, each says the number of its own."""
        kinds = ["All 55", "Unread 52", "Decisions 6", "Constraints 11", "Commitments 9",
                 "Open questions 9", "Next actions 8", "Facts 12"]
        for name in ("first", "Unread", "Constraints", "All", "named"):
            self.assertEqual(self.seen[name]["kinds"], kinds, name)
        for name, pressed, asked, words in (
                ("Unread", "Unread 52", {"standing": "unread"}, {"kind": "unread"}),
                ("Constraints", "Constraints 11", {"kind": "constraint"}, {"kind": "constraint"}),
                ("All", "All 55", {}, {}),
                ("named", "Open questions 9", {"kind": "question"}, {"kind": "question"})):
            with self.subTest(button=name):
                self.assertEqual(self.seen[name]["pressed"], [pressed])
                self.assertEqual(self.seen[name]["words"],
                                 {"job": "acme", "view": "memory", **words})
                self.assertEqual(self.seen[name]["asked"][-1], {"limit": "20", **asked})
        self.assertEqual(self.seen["Constraints"]["statements"][-4:],
                         ["rule 2", "rule 1", "doors 7", "doors 1"])
        self.assertEqual(self.seen["All"]["statements"], self.seen["first"]["statements"])

    def test_an_address_with_another_word_shows_all(self):
        self.assertEqual(self.seen["unknown"], self.seen["first"])

    def test_the_moment_and_the_meeting_lead_to_the_timeline(self):
        """At the moment at which the words were said, on the computer that heard them, and at the
        beginning of the meeting. Statements of a document and of a day have no time."""
        day = dict(self.seen["whole"])[self.day("2026-03-14")]
        (gates, statements), _, (yards, theirs), (none, own) = day
        self.assertEqual(statements[-1]["at"], [[self.minute("2026-03-14 10:18"), mock.ANY]])
        self.assertEqual(self.address(statements[-1]["at"][0][1]), {
            "job": "acme", "view": "timeline", "client": self.who["desk"],
            "at": str(at("2026-03-14 10:18"))})
        self.assertEqual([one["at"] for one in (*theirs, *own)], [[]] * 5)
        lines = [(words, self.address(link)) for words, link in self.seen["lines"][:2]]
        self.assertEqual(lines, [
            (f"{self.minute(f'2026-03-14 {time}')}, a meeting", {
                "job": "acme", "view": "timeline", "client": self.who[computer],
                "at": str(at(f"2026-03-14 {time}")), "kind": "question"})
            for time, computer in (("10:15", "desk"), ("10:20", "tower"))])

    @staticmethod
    def address(link):
        return dict(parse_qsl(link.removeprefix("#")))

    def test_a_link_to_the_timeline_keeps_what_is_chosen_here(self):
        """As the links of the row do, so that the view finds it again."""
        self.assertEqual(self.address(self.seen["link"][1])["kind"], "question")

    def test_another_job_begins_with_all_of_its_own(self):
        other = self.seen["other"]
        self.assertEqual(other["words"], {"job": "globex", "view": "memory"})
        self.assertEqual((other["statements"], other["begin"]), ([], BEGIN.format("globex")))
        self.assertEqual((other["tally"], other["checked"], other["kinds"]), ("", "", []))
        self.assertEqual(other["reads"], [["Settings", "#job=globex&view=settings"], READS_NOT])

    def test_behind_an_empty_list_nothing_is_asked_for(self):
        """Its button is hidden, and does nothing when something presses it all the same."""
        self.assertEqual(self.seen["other"]["asked"], [])


MARKUP = "<b>Ada</b> & <i>more</i>"
OPENS = {"kind": "fact", "quote": "the gate opens at seven"}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Marked(InMemory):
    """A statement for each thing that can be said under one. Each says in its text which it is."""

    MOMENTS = tuple(at(text) for text in (
        "2026-03-14 12:00", "2026-03-13 12:00", "2026-03-12 12:00", "2026-03-14 10:16",
        "2026-03-14 10:15"))

    @classmethod
    def remembers(cls):
        cls.store.add_job("beta")
        today, again, gone, late, early = (
            cls.meeting("desk", when, 5, (60, "them", "The gate opens at seven."))
            for when in ("2026-03-14 10:15", "2026-03-14 11:15", "2026-03-14 12:15",
                         "2026-03-06 23:50", "2026-03-07 00:05"))
        for writer in ("pass", "chat", "mcp"):
            cls.stated("2026-03-14 18:00", {**OPENS, "text": f"by {writer}", "whose": "Ada"},
                       meeting=today, writer=writer)
        [robot, wish] = cls.stated("2026-03-14 18:00", {**OPENS, "text": "by a later writer"},
                                   {**OPENS, "text": "of a later kind"}, meeting=today)
        # Seven days by the calendar of the job, though fewer than seven times 24 hours, and six of
        # them, though that is nearly as long.
        cls.stated("2026-03-13 00:10", {**OPENS, "text": "seven days"}, meeting=late)
        cls.stated("2026-03-13 23:55", {**OPENS, "text": "six days"}, meeting=early)
        cls.stated("2026-03-14 18:00", {**OPENS, "text": "changed meeting"}, meeting=again)
        cls.stated("2026-03-14 18:00", {**OPENS, "text": "no meeting"}, meeting=gone)
        cls.said(again, (60, "them", "The gate opens at eight."))
        start = at("2026-03-14 12:15")
        cls.store.set_meetings("acme", cls.who["desk"], start, [], until=start + 1)
        old, other, removed = (cls.document(title, "The gate opens at seven.", "2026-01-02 09:00")
                               for title in ("Old", MARKUP, "Removed"))
        cls.stated("2026-03-14 18:00", {**OPENS, "text": "old document"}, document=old)
        cls.stated("2026-03-14 18:00", {**OPENS, "text": "changed document"}, document=other)
        cls.stated("2026-03-14 18:00", {**OPENS, "text": "no document"}, document=removed)
        cls.store.notes.write("acme", {"kind": "document", "id": other, "title": MARKUP,
                                       "text": "The gate opens at eight."})
        cls.store.notes.remove("acme", removed)
        [_, corrected, back, *_] = cls.stated(
            "2026-03-12 09:00", says("fact", MARKUP, whose=MARKUP), says("fact", "corrected"),
            says("fact", "withdrawn"), day="2026-03-12", writer=None)
        for when, what, one, *said in (
                ("2026-03-12 10:00", "withdraw", back),
                ("2026-03-13 09:00", "correct", corrected, {"text": "was corrected"}),
                ("2026-03-14 09:00", "withdraw", corrected),
                ("2026-03-14 09:10", "restore", corrected)):
            cls.done(when, what, one, *said)
        for job, writer in (("globex", "chat"), ("beta", None)):
            cls.stated("2026-03-12 09:00", says("fact", "one"), day="2026-03-12", writer=writer,
                       job=job)
        for job, number in (("gamma", 1), ("delta", 2)):
            cls.store.add_job(job)
            for one in cls.stated("2026-03-12 09:00", *(says("fact", f"{job} {n}")
                                                        for n in range(number)),
                                  day="2026-03-12", job=job):
                cls.done("2026-03-13 09:00", "withdraw", one, job=job)
        with cls.store.transaction() as db:
            db.execute("UPDATE statements SET writer = 'robot' WHERE id = ?", (robot,))
            db.execute("UPDATE statements SET kind = 'wish' WHERE id = ?", (wish,))
            # As one that was written before the job got its time zone of now.
            db.execute("UPDATE statements SET at = at - 7200 WHERE day IS NOT NULL")

    STEPS = """
    seen.without = memory();
    questions();
    const label = holder.querySelector("label[for=" + box().id + "]");
    seen.box = [box().checked, label.textContent];
    await after(function () { label.click(); });
    seen.with = memory();
    seen.asked = questions();
    seen.list = list();
    seen.markup = holder.querySelectorAll(".remembered b, .remembered i").length;
    seen.no = [await press("Decisions"), holder.querySelector(".none").getAttribute("role")];
    for (const slug of ["globex", "beta", "gamma", "delta"]) {
      await job(slug);
      seen[slug] = [memory(), box().checked];
    }
    await after(function () { box().click(); });
    seen.withdrawn = memory();
    """

    def statement(self, text):
        """What stands of a statement, with the line of its source."""
        [found] = [(source, one) for _, sources in self.seen["list"]
                   for source, statements in sources for one in statements if one["text"] == text]
        return found

    def test_each_says_who_wrote_it_and_what_became_of_its_source(self):
        """Nothing is said of who wrote what the person wrote, and nothing of when it was written
        down before seven days have passed by the calendar of the job. That is said of the words of
        a meeting alone, because nobody said what stands in a document."""
        chat, corrected = "Written by the agent in a chat.", self.day("2026-03-13")
        withdrawn = self.day("2026-03-12")
        for text, marks in {
                "by pass": "Written by the daily pass.", "by chat": chat,
                "by mcp": "Written by an agent over MCP.",
                "by a later writer": "Written by robot.", MARKUP: None,
                "seven days": f"{chat} Written down 7 days after it was said.", "six days": chat,
                "changed meeting": f"{chat} The transcript of this meeting was made again since; "
                                   "the quote is of the earlier one.",
                "no meeting": f"{chat} There is no meeting at that time any more; the quote is of "
                              "the transcript that was there.",
                "old document": chat,
                "changed document": f"{chat} This document was changed since; the quote is of its "
                                    "earlier text.",
                "no document": f"{chat} This document was removed since; the quote is of its text.",
                "was corrected": f"Corrected on {corrected}.",
                "withdrawn": f"Withdrawn on {withdrawn}."}.items():
            with self.subTest(statement=text):
                self.assertEqual(self.statement(text)[1]["marks"], [marks] if marks else [])

    def test_each_says_whether_it_is_unread_and_its_kind_and_whose_it_is(self):
        """A kind that a later JobOS wrote stands there by its word."""
        minute = self.minute("2026-03-14 10:16")
        for text, about in {
                "by pass": f"Unread Fact whose: Ada {minute}",
                "of a later kind": f"Unread wish {minute}",
                "old document": "Unread Fact", MARKUP: f"Fact whose: {MARKUP}"}.items():
            with self.subTest(statement=text):
                self.assertEqual(self.statement(text)[1]["about"], about)

    def test_a_source_that_is_gone_has_no_name_and_no_link(self):
        """The moment leads to the timeline all the same, because the recording is there."""
        for text, line in (("no meeting", "a meeting"), ("no document", "a document"),
                           ("changed document", MARKUP), ("was corrected", ""),
                           ("by pass", f"{self.minute('2026-03-14 10:15')}, a meeting")):
            with self.subTest(statement=text):
                self.assertEqual(self.statement(text)[0], line)
        self.assertEqual(len(self.statement("no meeting")[1]["at"]), 1)

    def test_one_that_is_for_a_day_stands_under_that_day(self):
        """Also where it begins at another moment by the clock that the job has now."""
        days = [day for day, sources in self.seen["list"] for _, statements in sources
                for one in statements if one["text"] == "was corrected"]
        self.assertEqual(days, [self.day("2026-03-12")])

    def test_where_there_is_none_of_a_kind_the_view_says_so(self):
        view, role = self.seen["no"]
        self.assertEqual((view["none"], view["statements"], role),
                         ("acme has no such statement.", [], "status"))
        self.assertEqual(self.seen["with"]["none"], "")

    def test_what_a_person_or_a_model_wrote_is_no_markup(self):
        self.assertEqual(self.seen["markup"], 0)

    def test_the_withdrawn_ones_are_listed_where_the_box_is_ticked(self):
        """In their place, and in the numbers of the buttons. It is no part of the address, and
        another job begins without them."""
        self.assertEqual(self.seen["box"], [False, "Also withdrawn ones"])
        without, shown = self.seen["without"], self.seen["with"]
        self.assertEqual(set(shown["statements"]) - set(without["statements"]), {"withdrawn"})
        self.assertEqual(self.seen["asked"], [{"limit": "20", "withdrawn": "1"}])
        one, other = ({name: int(count) for name, count in (
            text.rsplit(" ", 1) for text in view["kinds"])} for view in (without, shown))
        self.assertEqual({name for name in one if other[name] != one[name]}, {"All", "Facts"})
        self.assertEqual((other["All"] - one["All"], other["Facts"] - one["Facts"]), (1, 1))
        self.assertEqual(shown["tally"], without["tally"])
        self.assertEqual(shown["words"], {"job": "acme", "view": "memory"})
        self.assertFalse(self.seen["globex"][1])

    def test_a_job_whose_statements_were_all_withdrawn_can_list_them(self):
        """It has a memory, though nothing of it is left."""
        self.assertEqual([self.seen[slug][0]["tally"] for slug in ("gamma", "delta")],
                         ["The only statement of this job was withdrawn.",
                          "All 2 statements of this job were withdrawn."])
        for slug in ("gamma", "delta"):
            view = self.seen[slug][0]
            self.assertEqual((view["begin"], view["none"], view["statements"]),
                             ("", f"{slug} has no such statement.", []))
        self.assertEqual(self.seen["withdrawn"]["statements"], ["delta 1", "delta 0"])

    def test_one_statement_and_none_that_is_unread_have_words_of_their_own(self):
        self.assertEqual([self.seen[slug][0]["tally"] for slug in ("globex", "beta")],
                         ["1 statement from 1 day. 1 is unread.",
                          "1 statement from 1 day. None is unread."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LeftAndUnanswered(InMemory):
    """The view when no answer comes, and when a person follows a link and comes back."""

    @classmethod
    def remembers(cls):
        cls.points("desk", "2026-03-14 10:15", 60, "gates", range(60, 60 + 56 * 60, 60))
        cls.points("desk", "2026-03-13 10:15", 60, "lamps", range(60, 60 + 56 * 60, 60))

    @classmethod
    def beside(cls, what):
        """Withdraw the statements that the page has not listed yet."""
        for one in cls.store.statements.every("acme"):
            if one["text"] in ("lamps 2", "lamps 1"):
                cls.store.statements.withdraw("acme", one["id"], "command")

    STEPS = """
    function current() {
      const statement = document.activeElement.closest(".statement");
      return statement ? stated(statement).text : document.activeElement.id;
    }
    function moment(text) {
      return item(text).querySelector(".about a");
    }
    await press("More");
    questions();
    /* The keyboard's place stays in a list that grows. */
    moment("gates 40").focus();
    await press("More");
    seen.grown = [current(), questions().length];
    await press("More");
    questions();
    await after(function () { moment("gates 6").click(); });
    seen.elsewhere = [byId("title").textContent, holder.childElementCount, words().at];
    asked.splice(0);
    await after(function () { history.back(); });
    seen.back = [memory(), questions(), current()];
    await chosen("Tasks");
    await chosen("Memory");
    seen.chosen = [current(), questions()];
    /* The line of a source leads there too, and back to its first statement. */
    await after(function () { holder.querySelector("h3 a").click(); });
    await chosen("Memory");
    seen.source = current();
    /* A link that was opened in another tab leaves the view and the keyboard's place alone. */
    byId("title").focus();
    moment("gates 6").addEventListener("click", function (event) {
      event.preventDefault();
    }, { once: true });
    moment("gates 6").click();
    await led("job=acme&view=memory&kind=decision");
    seen.beside = [current(), item("gates 6") !== undefined];
    questions();
    await chosen("Tasks");
    await chosen("Memory");
    seen.few = questions();
    /* Another job was chosen in between, in the view that the link led to. */
    await press("All");
    await press("More");
    await after(function () { moment("gates 40").click(); });
    await job("globex");
    await chosen("Memory");
    seen.other = questions().slice(-1);
    await job("acme");
    seen.anew = [current(), questions()];
    /* The same, and the way back only then. */
    await after(function () { moment("gates 40").click(); });
    await job("globex");
    await job("acme");
    await chosen("Memory");
    seen.later = [current(), questions()];

    gone = "/statements";
    button("More").focus();
    seen.more = [await press("More"), questions().length];
    seen.none = await press("Unread");
    gone = "";
    seen.again = await press("All");
    questions();
    gone = "/statements";
    await press("More");
    gone = "";
    button("More").click();
    button("More").click();
    await sleep(500);
    seen.twice = [memory(), questions().length];
    /* The answers to earlier questions come late. */
    await press("All");
    questions();
    for (const name of ["More", "Unread"]) {
      let come = null;
      waits = new Promise(function (resolve) { come = resolve; });
      button(name).click();
      waits = null;
      const shown = await press("Open questions");
      come();
      await sleep(500);
      seen["late " + name] = [shown, memory(), questions()];
      await press("All");
      questions();
    }
    /* What is behind the last one goes before it is asked for. */
    for (let times = 0; times < 3; times += 1) {
      await press("More");
    }
    await beside("");
    button("More").focus();
    seen.last = [await press("More"), current()];
    box().focus();
    seen.key = await slash();
    """

    def test_the_way_back_leads_to_the_statement_that_a_person_came_from(self):
        """With as many as there were, and at the most as many as the server gives at once."""
        title, left, moment = self.seen["elsewhere"]
        self.assertEqual((title[:9], left, moment), ("Acme Ltd,", 0, str(at("2026-03-14 10:21"))))
        view, asked, statement = self.seen["back"]
        self.assertEqual((len(view["statements"]), statement), (100, "gates 6"))
        self.assertEqual(asked, [{"limit": "100"}])
        self.assertEqual(self.seen["source"], "gates 56")

    def test_a_view_that_is_chosen_in_the_row_begins_at_its_heading(self):
        """With twenty statements at the least."""
        self.assertEqual(self.seen["chosen"], ["title", [{"limit": "100"}]])
        self.assertEqual(self.seen["few"], [{"limit": "20", "kind": "decision"}])

    def test_a_link_that_was_opened_elsewhere_moves_nothing_here(self):
        self.assertEqual(self.seen["beside"], ["title", True])

    def test_another_job_and_the_way_back_from_it_begin_anew(self):
        self.assertEqual(self.seen["other"], [{"limit": "20"}])
        for name in ("anew", "later"):
            with self.subTest(way=name):
                self.assertEqual(self.seen[name], ["title", [{"limit": "20"}]])

    def test_the_keyboards_place_stays_in_a_list_that_grows(self):
        self.assertEqual(self.seen["grown"], ["gates 40", 1])

    def test_more_without_an_answer_says_so_and_can_be_pressed_again(self):
        view, asked = self.seen["more"]
        self.assertEqual((view["trouble"], asked, len(view["statements"]), view["more"],
                          view["said"]), ([UNREACHABLE], 0, 20, "More", ""))
        self.assertEqual(self.seen["again"]["trouble"], [])
        view, asked = self.seen["twice"]
        self.assertEqual((view["trouble"], asked, len(view["statements"])), ([], 1, 50),
                         "a second press while the first one waits asks for nothing")

    def test_a_list_without_an_answer_shows_nothing_of_the_one_before(self):
        """The buttons stay, so that it can be asked for again."""
        none, again = self.seen["none"], self.seen["again"]
        self.assertEqual((none["said"], none["statements"], none["none"], none["more"]),
                         (UNREACHABLE, [], "", ""))
        self.assertEqual((none["pressed"], none["kinds"]), (["Unread 112"], again["kinds"]))
        self.assertEqual((again["said"], len(again["statements"]), again["more"]), ("", 20, "More"))

    def test_an_answer_that_comes_after_another_list_is_dropped(self):
        for name in ("late More", "late Unread"):
            shown, later, asked = self.seen[name]
            with self.subTest(question=name):
                self.assertEqual(later, shown)
                self.assertEqual((later["said"], later["trouble"]), ("", []))
                self.assertEqual((len(asked), asked[1].get("kind")), (2, "question"))

    def test_more_that_finds_nothing_more_ends_the_list(self):
        """The keyboard's place goes from the button to the last statement."""
        view, place = self.seen["last"]
        self.assertEqual((len(view["statements"]), view["more"], place), (110, "", "lamps 3"))

    def test_the_key_of_the_search_works_from_the_box(self):
        """Nobody types into a box, so the key is the page's there."""
        self.assertEqual(self.seen["key"], [True, "search", "looked-for"])


BRICKS = "\U0001F9F1 " * 30
"""Signs outside the first 65,536, which a text of the script counts twice."""

HANDBOOK = (f"{BRICKS}\n\nDeliveries\n\nNo delivery is taken after 16:00 on a Friday.\n"
            "Whoever comes later waits outside until Monday. "
            + "Every truck is weighed twice. " * 40)
TAKEN = "No delivery is taken after 16:00 on a Friday"


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Opened(InMemory):
    """What a statement rests on: the words that were checked, the passage of the document around
    them, the moment on the timeline, and what the statement said before it was corrected."""

    MOMENTS = tuple(at(text) for text in ("2026-03-14 19:00", "2026-03-15 08:10"))

    @classmethod
    def remembers(cls):
        cls.recorded("desk", "22:00", "23:30")
        meeting = cls.meeting(
            "desk", "2026-03-14 10:15", 60, (60, "them", "We start with the two northern yards."),
            (968, "me", "I'll send you the crew list by Friday noon."), (1200, "me", MARKUP + " x"))
        cls.stated("2026-03-14 18:00",
                   says("decision", "yards", "we start with the two northern yards"),
                   says("action", "crew", "i'll send you the crew list by friday noon",
                        whose="me"),
                   says("fact", "markup", "b Ada b i more i x"), meeting=meeting)
        texts = {"handbook": HANDBOOK, "changes": HANDBOOK, "changed": HANDBOOK,
                 "marked": f"One {MARKUP} two.", "removed": HANDBOOK}
        cls.notes = {name: cls.document(name, text, "2026-03-14 23:00")
                     for name, text in texts.items()}
        for name, identifier in cls.notes.items():
            quote = "b Ada b i more i" if name == "marked" else TAKEN.lower()
            cls.stated("2026-03-14 23:10", says("constraint", name, quote), document=identifier)
        cls.changed("changed")
        cls.store.notes.remove("acme", cls.notes["removed"])
        cls.who["note"] = cls.notes["handbook"]
        [one] = cls.stated("2026-03-14 18:00", says("fact", "first"), day="2026-03-12", writer=None)
        for when, what, *said in (
                ("2026-03-14 19:00", "correct", {"text": MARKUP, "whose": MARKUP}),
                ("2026-03-14 20:00", "withdraw"), ("2026-03-14 21:00", "restore"),
                ("2026-03-15 08:10", "correct",
                 {"text": "third", "kind": "decision", "whose": ""})):
            cls.done(when, what, one, *said)

    @classmethod
    def changed(cls, name):
        cls.store.notes.write("acme", {"kind": "document", "id": cls.notes[name], "title": name,
                                       "text": HANDBOOK + " And one more line."})

    @classmethod
    def beside(cls, what):
        cls.changed("changes")

    STEPS = """
    asked.splice(0);
    seen.closed = ["yards", "handbook", "third"].map(function (text) {
      return [within(below(text, "quote")), within(below(text, "before"))];
    });
    seen.yards = await unfold("yards", "quote");
    seen.crew = await unfold("crew", "quote");
    seen.markup = await unfold("markup", "quote");
    seen.unasked = asked.splice(0);

    /* A passage below the lower edge of the window. */
    const line = below("handbook", "quote").querySelector("summary");
    line.scrollIntoView({ block: "end" });
    seen.edge = line.getBoundingClientRect().bottom <= innerHeight + 1;
    seen.handbook = await unfold("handbook", "quote");
    const [lies] = Array.from(below("handbook", "quote").querySelectorAll("mark")).map(
      function (mark) { return mark.getBoundingClientRect(); });
    seen.sight = [lies.top, lies.bottom - innerHeight];
    seen.asked = asked.splice(0);
    seen.marked = await unfold("marked", "quote");
    for (const name of ["changed", "removed"]) {
      seen[name] = await unfold(name, "quote");
    }
    await beside("");
    seen.before = stated(item("changes")).marks;
    seen.changes = [await unfold("changes", "quote"), stated(item("changes")).marks];
    const answer = await real.call(window, "/v1/owner/jobs/acme/notes/" + WHO.note,
      { headers: { Authorization: "Bearer " + JSON.parse(kept()).key } });
    seen.note = answer.status;

    /* No answer comes, and one at the next press. */
    await unfold("handbook", "quote");
    gone = "/source";
    seen.none = await unfold("handbook", "quote");
    gone = "";
    await unfold("handbook", "quote");
    seen.again = await unfold("handbook", "quote");

    asked.splice(0);
    gone = "/statements/s_";
    seen.unknown = await unfold("third", "before");
    gone = "";
    await unfold("third", "before");
    seen.wordings = await unfold("third", "before");
    seen.asks = asked.splice(0).length;
    seen.tags = holder.querySelectorAll(".remembered b, .remembered i").length;
    seen.alerts = holder.querySelectorAll("details .trouble:not([role=alert])").length;

    /* The list comes again, and what is open stays so. */
    await press("Next actions");
    await press("All");
    seen.open = [below("crew", "quote").open, below("handbook", "quote").open];
    await after(function () { item("crew").querySelector(".about a").click(); });
    const turn = document.querySelector("#turns [aria-current]");
    seen.timeline = [words(), turn && turn.textContent, asked.filter(function (one) {
      return one[0] === "frame";
    }).slice(-1)];
    """

    def test_the_words_of_a_meeting_open_and_say_on_which_side_they_were_heard(self):
        """They were given with the statement, so nothing is asked for."""
        for name, side, words in (
                ("yards", "From what the computer played", "We start with the two northern yards"),
                ("crew", "From the computer's microphone",
                 "I'll send you the crew list by Friday noon")):
            with self.subTest(statement=name):
                self.assertEqual(self.seen[name], {
                    "says": "The quote", "from": side, "words": words, "trouble": [],
                    "marked": [], "was": []})
        self.assertEqual(self.seen["unasked"], [])

    def test_a_statement_opens_what_it_has_and_nothing_else(self):
        """One for a day has no quote, and one that nobody corrected no earlier wording."""
        self.assertEqual([[one["says"] for one in pair] for pair in self.seen["closed"]], [
            ["The quote", ""], ["The quote", ""], ["", "The earlier wordings"]])
        self.assertEqual([one["words"] for pair in self.seen["closed"] for one in pair], [""] * 6)

    def test_the_passage_of_a_document_opens_with_the_quote_marked(self):
        """And brings it into sight. The server cuts the passage where white space is."""
        seen, first = self.seen["handbook"], HANDBOOK.index(TAKEN)
        self.assertEqual(seen["marked"], [[HANDBOOK[:first], TAKEN]])
        self.assertTrue(HANDBOOK.startswith(seen["words"]))
        self.assertTrue(250 < len(seen["words"]) - first - len(TAKEN) <= 300, seen["words"])
        self.assertEqual((seen["from"], seen["trouble"]), ("From the document", []))
        self.assertEqual(self.seen["asked"], [["source", {}]])
        self.assertTrue(self.seen["edge"], "the line that was pressed stood at the lower edge")
        above, below = self.seen["sight"]
        self.assertTrue(above > -1 and below < 1, self.seen["sight"])

    def test_a_document_of_another_wording_shows_the_quote_alone_and_a_page_key_reads_no_note(self):
        for name in ("changed", "removed"):
            with self.subTest(document=name):
                seen = self.seen[name]
                self.assertEqual((seen["words"], seen["marked"], seen["trouble"]), (TAKEN, [], []))
        self.assertEqual(self.seen["note"], 403)

    def test_a_document_that_was_changed_since_the_list_came_is_said_to_be_another_one(self):
        chat = "Written by the agent in a chat."
        self.assertEqual(self.seen["before"], [chat])
        seen, marks = self.seen["changes"]
        self.assertEqual((seen["words"], seen["marked"]), (TAKEN, []))
        self.assertEqual(marks, [
            f"{chat} This document was changed since; the quote is of its earlier text."])

    def test_a_passage_without_an_answer_shows_the_quote_and_is_asked_for_at_the_next_press(self):
        none = self.seen["none"]
        self.assertEqual((none["words"], none["marked"], none["trouble"]),
                         (TAKEN, [], [UNREACHABLE]))
        self.assertEqual(self.seen["again"], self.seen["handbook"])
        self.assertEqual(self.seen["alerts"], 0, "a screen reader reads out what went wrong")

    def test_the_earlier_wordings_are_asked_for_and_stand_below_the_newest_first(self):
        """Each with the kind and the name that it had until then. That the statement was withdrawn
        and brought back in between gave it no other wording."""
        until = [f"Until {self.seen['writes'][str(moment)]['when']}" for moment in self.MOMENTS]
        self.assertEqual((self.seen["unknown"]["trouble"], self.seen["unknown"]["was"]),
                         ([UNREACHABLE], []))
        self.assertEqual(self.seen["wordings"]["was"], [
            [f"{until[1]} Fact whose: {MARKUP}", MARKUP], [f"{until[0]} Fact", "first"]])
        self.assertEqual(self.seen["wordings"]["trouble"], [])
        self.assertEqual(self.seen["asks"], 1, "closing them asks for nothing")

    def test_markup_is_shown_as_it_was_written(self):
        """In a quote, in a passage and in an earlier wording."""
        self.assertEqual(self.seen["markup"]["words"], MARKUP[1:] + " x")
        self.assertEqual(self.seen["marked"]["words"], f"One {MARKUP} two.")
        self.assertEqual(self.seen["tags"], 0)

    def test_what_is_open_stays_open_where_the_statement_stays(self):
        self.assertEqual(self.seen["open"], [True, False])

    def test_the_source_of_a_meeting_opens_the_timeline_at_its_moment(self):
        """With the screen of that computer, and what was said then among the rest."""
        address, turn, frames = self.seen["timeline"]
        moment = str(at("2026-03-14 10:15") + 968)
        self.assertEqual((address["view"], address["client"], address["at"]),
                         ("timeline", self.who["desk"], moment))
        self.assertIn("I'll send you the crew list by Friday noon.", turn)
        self.assertEqual([(name, asked["client"], asked["at"]) for name, asked in frames],
                         [("frame", self.who["desk"], moment)])


NOTE = "A note, not a statement."


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Searched(InMemory):
    """Words that somebody looks for. They stand in statements, in their quotes, in the names of
    whose these are, and in facts among the notes."""

    # A little more than is given of a note, with signs outside the first 65,536.
    LONG = "The yard has one wall. " + "\U0001F9F1 is counted. " * 150

    @classmethod
    def remembers(cls):
        meeting = cls.meeting(
            "desk", "2026-03-14 10:15", 60, (60, "them", "The crew comes at six."),
            (90, "me", "The gate opens at seven."))
        cls.stated("2026-03-14 18:00",
                   says("decision", "They begin early.", "the crew comes at six"),
                   says("fact", "The gate opens.", "the gate opens at seven", whose="Crew office"),
                   meeting=meeting)
        cls.stated("2026-03-14 18:00", says("fact", "The crew has a list."),
                   says("action", "Paint the gate."), day="2026-03-14", writer=None)
        for number, (title, text) in enumerate((
                ("Crew list", MARKUP + "\nThe crew list lies in the folder."), ("Wall", cls.LONG),
                *((f"Lamp {number}", "A lamp of the yard.") for number in range(1, 20)))):
            with mock.patch.object(cls.store.notes, "clock",
                                   lambda: at("2026-03-01 09:00") + number):
                cls.store.notes.write("acme", {"kind": "fact", "title": title, "text": text})
        cls.document("Crew", "The crew stands in a document as well.", "2026-03-14 09:00")

    STEPS = """
    const field = byId("memory-words");
    seen.field = [holder.querySelector("label[for=memory-words]").textContent, field.type,
                  field.autocomplete, field.getAttribute("spellcheck")];
    seen.all = [memory(), facts(), questions()];
    await types("crew");
    await sleep(190);
    seen.early = questions();
    await sleep(500);
    seen.crew = [memory(), facts(), questions()];
    seen.markup = holder.querySelectorAll(".facts b, .facts i").length;
    for (const name of ["Decisions", "Unread", "Facts"]) {
      seen[name] = [await press(name), facts(), questions()];
    }
    /* A button that is pressed at once after a key asks for the words with it, and once. */
    await types(" list");
    seen["at once"] = [await press("All"), facts(), questions()];
    await sleep(500);
    seen["and then"] = questions();
    async function looked(text) {
      cleared();
      await types(text);
      await sleep(500);
      return [memory(), facts(), questions()];
    }
    seen.blank = await looked("  ");
    seen.nothing = await looked("zebra");
    seen["nothing of a kind"] = [await press("Decisions"), await press("Facts")];
    await press("All");
    seen.notes = await looked("folder");
    seen.yard = await looked("yard");
    cleared();
    await sleep(500);
    questions();
    seen.facts = [await press("Facts"), facts(), questions()];
    await press("All");

    /* What was typed stays while another view is shown, which it does not keep waiting. */
    await looked("crew");
    await types(" l");
    await chosen("Tasks");
    await sleep(1000);
    seen.away = questions();
    await chosen("Memory");
    seen.back = [byId("memory-words").value, memory(), questions()];
    await types("x");
    await job("globex");
    await sleep(1000);
    seen.other = [byId("memory-words").value, questions(), words()];
    await job("acme");
    seen.anew = [byId("memory-words").value, questions()];

    /* The answers come late: to an earlier word, and after the view was left. */
    let come = null;
    waits = new Promise(function (resolve) { come = resolve; });
    await looked("gate");
    waits = null;
    const now = await looked("crew");
    come();
    await sleep(500);
    seen.late = [now, [memory(), facts(), questions()]];
    waits = new Promise(function (resolve) { come = resolve; });
    await looked("gate");
    waits = null;
    await chosen("Tasks");
    come();
    await sleep(500);
    seen.left = [holder.childElementCount, byId("title").textContent, byId("said").textContent];
    """

    def test_a_word_is_asked_for_once_three_tenths_of_a_second_after_the_last_key(self):
        """The field asks the browser neither to keep nor to check what is typed."""
        self.assertEqual(self.seen["field"], ["Find words", "text", "off", "false"])
        self.assertEqual(self.seen["early"], [])
        view, _, asked = self.seen["crew"]
        self.assertEqual(asked, [{"limit": "20", "words": "crew", "facts": "1"}])
        self.assertEqual(view["statements"], ["The gate opens.", "They begin early.",
                                              "The crew has a list."])
        view, _, asked = self.seen["at once"]
        self.assertEqual(asked, [{"limit": "20", "words": "crew list", "facts": "1"}])
        self.assertEqual(view["statements"], ["The crew has a list."])
        self.assertEqual(self.seen["and then"], [])

    def test_the_buttons_say_how_many_hold_the_words_and_the_heading_says_what_there_is(self):
        view = self.seen["crew"][0]
        self.assertEqual(view["kinds"], ["All 3", "Unread 2", "Decisions 1", "Constraints 0",
                                         "Commitments 0", "Open questions 0", "Next actions 0",
                                         "Facts 2"])
        self.assertEqual(view["tally"], "4 statements from 1 meeting and 1 day. 2 are unread.")
        self.assertEqual(self.seen["Decisions"][0]["statements"], ["They begin early."])

    def test_the_facts_among_the_notes_stand_below_the_statements(self):
        """Where words are looked for among all statements, and with the kind Facts. A document that
        holds the words is none of them."""
        self.assertEqual(self.seen["all"][1:], [["", "", []], [{"limit": "20"}]])
        crew = ["Facts among the notes", "", [
            ["Crew list", MARKUP + "\nThe crew list lies in the folder.", NOTE]]]
        self.assertEqual(self.seen["crew"][1], crew)
        self.assertEqual(self.seen["markup"], 0)
        for name, asked in (("Decisions", {"kind": "decision"}),
                            ("Unread", {"standing": "unread"})):
            self.assertEqual(self.seen[name][1:], [
                ["", "", []], [{"limit": "20", "words": "crew", **asked}]])
        self.assertEqual(self.seen["Facts"][1:], [crew, [
            {"limit": "20", "words": "crew", "kind": "fact", "facts": "1"}]])

    def test_the_kind_facts_shows_the_newest_of_them_without_a_word(self):
        """Twenty at the most, which the view says, because there can be more."""
        view, (head, hint, facts), asked = self.seen["facts"]
        self.assertEqual(asked, [{"limit": "20", "kind": "fact", "facts": "1"}])
        self.assertEqual(view["statements"], ["The gate opens.", "The crew has a list."])
        self.assertEqual((head, hint, len(facts)),
                         ("Facts among the notes", "The 20 that were changed last.", 20))
        self.assertEqual((facts[0][0], facts[-1][0]), ("Lamp 19", "Wall"))

    def test_of_a_long_note_its_beginning_is_shown_and_that_is_said(self):
        self.assertEqual(self.seen["facts"][1][2][-1], [
            "Wall", self.LONG[:2000],
            f"{NOTE} These are the first 2,000 of its {len(self.LONG.rstrip()):,} characters."])

    def test_where_nothing_holds_the_words_the_view_says_so(self):
        """A fact among the notes that holds them is something."""
        view, facts, asked = self.seen["nothing"]
        self.assertEqual((view["none"], view["statements"], facts[2]),
                         ("Nothing in the memory of acme holds these words.", [], []))
        self.assertEqual([one["none"] for one in self.seen["nothing of a kind"]],
                         ["acme has no such statement."] * 2)
        view, facts, _ = self.seen["notes"]
        self.assertEqual((view["none"], view["statements"], len(facts[2])), ("", [], 1))
        self.assertEqual(self.seen["blank"], self.seen["all"], "blanks are no word")
        self.assertEqual((self.seen["all"][0]["none"], self.seen["all"][1][2]), ("", []),
                         "statements without a fact are something, too")

    def test_what_is_looked_for_stays_on_the_page_and_out_of_the_address(self):
        """Until another job is chosen."""
        for name in ("crew", "Facts"):
            self.assertEqual(self.seen[name][0]["words"].keys() - {"kind"}, {"job", "view"})
        self.assertEqual(self.seen["away"], [], "nobody asks while another view is shown")
        text, view, asked = self.seen["back"]
        self.assertEqual((text, asked), ("crew l", [{"limit": "20", "words": "crew l",
                                                     "facts": "1"}]))
        self.assertEqual(self.seen["other"], ["", [{"limit": "20"}],
                                              {"job": "globex", "view": "memory"}])
        self.assertEqual(self.seen["anew"], ["", [{"limit": "20"}]])

    def test_the_answer_to_an_earlier_search_and_one_after_the_view_was_left_are_dropped(self):
        now, later = self.seen["late"]
        self.assertEqual(later[:2], now[:2])
        self.assertEqual(self.seen["left"], [0, "Acme Ltd, Tasks", ""])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Typed(InMemory):
    """How words get from the field into a question: after a rest, by Enter, and out of an input
    method, which composes a word in several steps."""

    @classmethod
    def remembers(cls):
        cls.stated("2026-03-14 18:00", says("fact", "The crew comes."),
                   says("fact", "The crew has a list."), day="2026-03-14", writer=None)

    STEPS = """
    const field = byId("memory-words");
    function enter(more) {
      field.dispatchEvent(new KeyboardEvent("keydown",
        Object.assign({ key: "Enter", bubbles: true, cancelable: true }, more)));
    }
    function changes(text, composing) {
      field.value = text;
      field.dispatchEvent(new InputEvent("input", { bubbles: true, isComposing: composing }));
    }
    function ends() {
      field.dispatchEvent(new CompositionEvent("compositionend", { bubbles: true }));
    }
    questions();
    await types("list");
    enter();
    await sleep(100);
    seen.enter = [questions(), memory().statements];
    await sleep(500);
    seen["and then"] = questions();
    enter();
    await sleep(100);
    seen["once more"] = questions();
    enter({ key: "ArrowLeft" });
    await sleep(100);
    seen.arrow = questions();

    /* The first letters come before the rest of the question before is over. */
    changes("list ", false);
    await sleep(100);
    changes("list c", true);
    await sleep(500);
    changes("list cr", true);
    enter({ isComposing: true });
    await sleep(500);
    seen.composing = questions();
    ends();
    await sleep(500);
    seen.ended = [questions(), memory().statements];
    /* A browser that tells of the change behind the end. */
    changes("c", true);
    changes("comes", true);
    ends();
    changes("comes", false);
    await sleep(500);
    seen.behind = [questions(), memory().statements];
    """

    def test_enter_asks_at_once_and_the_rest_asks_for_nothing_more(self):
        """Pressed again, it asks again. Another key asks for nothing by itself."""
        asked = [{"limit": "20", "words": "list", "facts": "1"}]
        self.assertEqual(self.seen["enter"], [asked, ["The crew has a list."]])
        self.assertEqual([self.seen[name] for name in ("and then", "once more", "arrow")],
                         [[], asked, []])

    def test_a_word_that_is_composed_only_in_part_is_no_question(self):
        """Nor does the Enter ask that takes over what an input method proposes."""
        self.assertEqual(self.seen["composing"], [])
        for name, words, found in (("ended", "list cr", "The crew has a list."),
                                   ("behind", "comes", "The crew comes.")):
            with self.subTest(way=name):
                self.assertEqual(self.seen[name], [
                    [{"limit": "20", "words": words, "facts": "1"}], [found]])


UNBROKEN = "a_word_that_has_no_place_to_break_" * 3


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Placed(InMemory, Sized):
    """The view with all that can stand in it, in a window of the size `WINDOW`."""

    WINDOW = (1366, 768)

    @classmethod
    def remembers(cls):
        early = cls.meeting("desk", "2026-02-14 23:50", 5, (60, "them", f"One {UNBROKEN} two."))
        [long] = cls.stated("2026-03-14 18:00", says("fact", "x", f"one {UNBROKEN} two"),
                            meeting=early)
        cls.done("2026-03-14 19:00", "correct", long, {"text": "y", "whose": UNBROKEN[:80]})
        cls.done("2026-03-14 20:00", "correct", long, {"text": UNBROKEN})
        cls.said(early, (60, "them", "The gate opens at eight."))
        title = cls.document(UNBROKEN, "The gate opens at seven.", "2026-03-14 09:00")
        [identifier] = cls.stated("2026-03-14 18:00", {**OPENS, "text": "The gate opens. " * 30},
                                  document=title)
        cls.store.statements.withdraw("acme", identifier, "command")
        cls.points("desk", "2026-03-14 10:15", 60, "gates", range(60, 60 + 24 * 60, 60))
        cls.store.notes.write("acme", {"kind": "fact", "title": UNBROKEN, "text": UNBROKEN})

    STEPS = """
    function lies(element) {
      const box = element.getBoundingClientRect();
      return [box.left, box.top, box.right, box.bottom];
    }
    /* Where the words of an element lie, which can be wider than its box. */
    function written(element) {
      const words = document.createRange();
      words.selectNodeContents(element);
      return lies(words);
    }
    /* What of the view has not the room that it needs, or lies outside the window, and which words
       lie over a control that they are not in. */
    function placed() {
      const all = Array.from(holder.querySelectorAll("*")).filter(visible);
      const words = all.filter(function (one) {
        return Array.from(one.childNodes).some(function (node) {
          return node.nodeType === 3 && node.textContent.trim();
        });
      });
      const width = document.documentElement.clientWidth;
      function says(one) {
        return one.textContent.slice(0, 60);
      }
      return {
        wide: document.documentElement.scrollWidth > width,
        cut: words.filter(function (one) {
          return written(one)[0] < lies(one)[0] - 1 || written(one)[2] > lies(one)[2] + 1;
        }).map(says),
        outside: all.concat(words).filter(function (one) {
          return lies(one)[0] < 0 || lies(one)[2] > width + 0.5 || written(one)[2] > width + 0.5;
        }).map(says),
        over: all.filter(function (one) { return one.matches("button, input, textarea"); }).flatMap(
          function (control) {
            const [left, top, right, bottom] = lies(control);
            return words.filter(function (one) {
              const [from, above, to, below] = written(one);
              return !control.contains(one) && from < right - 1 && to > left + 1 &&
                above < bottom - 1 && below > top + 1;
            }).map(says);
          }),
        controls: all.filter(function (one) { return one.matches("button, input"); }).length
      };
    }
    await after(function () { box().click(); });
    seen.list = placed();
    seen.holds = [holder.querySelectorAll(".statement").length, sees(holder, ".marks").length];
    await press("More");
    seen.more = placed();
    await after(function () {
      Array.from(holder.querySelectorAll("details")).forEach(function (one) { one.open = true; });
    });
    seen.opened = placed();
    seen.holds.push(sees(holder, ".words").length);
    await types("break");
    await sleep(500);
    seen.facts = placed();
    seen.holds.push(facts()[2].length);
    await job("globex");
    seen.begin = placed();
    """

    def test_nothing_is_cut_and_nothing_lies_outside_the_window_or_over_a_control(self):
        self.assertEqual(self.seen["holds"], [20, 20, 28, 1])
        for name in ("list", "more", "opened", "facts", "begin"):
            with self.subTest(step=name):
                seen = self.seen[name]
                self.assertFalse(seen["wide"], "the page cannot be moved to the side")
                self.assertEqual((seen["cut"], seen["outside"], seen["over"]), ([], [], []))
        self.assertGreater(self.seen["list"]["controls"], 9)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InANarrowWindow(Placed):
    WINDOW = (500, 900)


if __name__ == "__main__":
    unittest.main()
