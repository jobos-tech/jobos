"""The view of what a day of a job went to, in a headless Chrome.

The day is the invented Tuesday of `tests/work_case.py`, and its times are called here as in that
module. No browser knows the time zone that its job has there, so the job goes by UTC here and the
page writes every time an hour earlier. What a time looks like the browser itself says
(`Working.clock`).

What the view shows is read as a person reads it: the lines of text in the order in which they stand
(`stands` in the steps). A state that the Tuesday does not have is an answer of the test's own, in
the form that the server gives (`Answered`).

The page is driven as in `tests/test_page_views_browser.py`. Where no Chrome is found, or the one
found does not start, the tests are skipped.
"""

import json
import re
import subprocess
import types
import unittest
from datetime import date
from unittest import mock

from jobos import ring
from jobos.server import app, clock, engines, page, text_engines, work, work_names
from jobos.server.store import Store
from tests import test_page_browser, work_case
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BEHIND, MADE_UP
from tests.test_page_tasks_browser import UNREACHABLE
from tests.test_page_views_browser import Viewed
from tests.work_case import DESK, RACK, at

HOUR, MINUTE, WHOLE_DAY = 3600, 60, 86400
MARKUP = '<img src=x onerror="document.title=1">'

SIGHT = """
    /* The lines of text of an element, as they stand under each other. A browser can write another
       kind of space into a time. */
    function plain(text) {
      return text.replace(/[\\u202f\\u00a0]/g, " ");
    }
    function stands(selector) {
      return Array.from(document.querySelectorAll(selector)).filter(function (one) {
        return one.getClientRects().length;
      }).flatMap(function (one) {
        return plain(one.innerText).split("\\n").map(function (row) {
          return row.trim();
        }).filter(Boolean);
      });
    }
    /* Where the links of an element lead: what each says, and the words of its address. */
    function leads(selector) {
      return Array.from(document.querySelectorAll(selector + " a")).filter(function (link) {
        return link.getClientRects().length;
      }).map(function (link) {
        return [plain(link.innerText), Object.fromEntries(new URLSearchParams(link.hash.slice(1)))];
      });
    }
    /* What stands on the page. */
    function shown() {
      return Object.assign(sight(), {
        all: stands("#view-work > :not(.days)"), day: byId("work-day") && byId("work-day").value,
        links: leads("#view-work > :not(.days)"), above: leads("#view-work > .days")
      });
    }
    /* The two buttons that lead to the day before and to the day after. */
    function arrows() {
      return Array.from(document.querySelectorAll("#view-work .days button[aria-label]"));
    }
    async function then(act) {
      await after(act);
      return shown();
    }
    /* What the view asked for since this was asked last, or sent. `held` keeps the answers back. */
    const asked = [];
    let held = null;
    window.fetch = async function (address, more) {
      const url = new URL(address, location.href);
      asked.push([url.pathname.split("/work").pop(), more && more.body ? JSON.parse(more.body)
        : Object.fromEntries(url.searchParams)]);
      const works = /\\/work(\\/|$)/.test(url.pathname);
      if (works && (!answers || !lists && !(more && more.body))) {
        throw new TypeError("no answer");
      }
      const answer = real.call(window, address, more);
      if (held && works) {
        await held;
      }
      return answer;
    };
    function works() {
      return asked.splice(0).filter(function (one) {
        return !/^\\/v1/.test(one[0]);
      });
    }
    /* Have the class do something on the server that no page asked for. */
    async function does(name) {
      const answer = await real.call(window, "/v1/owner/does/" + name, {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" }, body: "{}"
      });
      if (!answer.ok) {
        throw new Error(name + " went wrong: " + await answer.text());
      }
    }
    /* Whether the server answers what the view sends, and whether it answers with a day. */
    let answers = true;
    let lists = true;
    /* What went wrong on the page without anybody seeing it. */
    const broken = [];
    window.addEventListener("unhandledrejection", function (event) {
      broken.push(String(event.reason));
    });
    /* What the browser writes for each minute of the Tuesday, by what `tests/work_case.py` calls
       it. */
    const format = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit",
                                                        hourCycle: "h23", timeZone: /*ZONE*/ });
    seen.writes = {};
    for (let minute = 0; minute < 1440; minute += 1) {
      const name = [minute / 60, minute % 60].map(function (number) {
        return String(Math.floor(number)).padStart(2, "0");
      }).join(":");
      seen.writes[name] = plain(format.format((/*BEGINS*/ + minute * 60) * 1000));
    }
    /*BEFORE*/
    await begun();
    await sleep(500);
"""


class Working(Viewed):
    """The server of the invented Tuesday, whose page opens on that day. Its names are given by an
    agent in a chat, where a class does not say with `NAMED` that nobody has given any."""

    START = "job=acme&view=work&date=2026-03-10"
    ZONE = "UTC"
    READ_ONLY = True    # this module looks at a day with a key that changes nothing
    SECOND = False      # whether the computer `rack` recorded as well
    NAMED = True
    READS = True        # whether the server has something that reads the words of the screens
    BEFORE = ""         # steps before the page asks for anything

    @classmethod
    def records(cls):
        cls.store.close()
        cls.now = float(work_case.NOW)
        cls.store = Store(work_case.records(cls.root / "tuesday" / "server.db", cls.SECOND),
                          clock=lambda: cls.now)
        cls.addClassCleanup(cls.store.close)
        cls.store.add_job("globex")
        for job in ("acme", "globex"):
            cls.store.job_settings.change(job, {"zone": cls.ZONE, "name_work": True}, "command")
        cls.who = {client.name: client.id for client in cls.store.clients()}
        # This server has a recognizer, as that of `work_case.Case`.
        cls.instead(engines, "_importable", lambda name: cls.READS)
        cls.instead(text_engines, "_version", lambda package: "3.10.1")
        cls.pieces = cls.names() if cls.NAMED else []
        whole = page.file
        cls.instead(page, "file", lambda name: cls.sent(name, whole(name)))
        cls.instead(app, "OWNERS", (cls.done, *app.OWNERS))

    @classmethod
    def done(cls, handler, method, path, query):
        """The request of `does` in the steps: the function of the class with that name."""
        name = path.removeprefix("/v1/owner/does/")
        if name == path:
            return None
        getattr(cls, name)()
        return 200, {}

    @classmethod
    def beside(cls, first, last, day=0, client=DESK):
        """Record more of a computer than the Tuesday has, of which no word was read. The times are
        those of the day that is so many days later."""
        begin, end = (at(time) + day * WHOLE_DAY for time in (first, last))
        for start in range(begin, end, ring.PERIOD):
            cls.store.record_segment(client, "acme", ring.segment_name("v", start), "v", start, 10,
                                     f"{start:064x}", min(end, start + ring.PERIOD) - 1)

    @classmethod
    def names(cls):
        """Name the day as `work_case.PIECES` has it. Returns the numbers of the pieces."""
        return cls.named(work_case.DAY, *(
            {"title": title, "sentence": sentence,
             "times": [one for span in spans for one in work_case.times(*span.split(), cls.SECOND)]}
            for title, sentence, spans in work_case.PIECES))

    @classmethod
    def named(cls, day, *names, writer="chat", left=()):
        answers = work_names.name(cls.store, "acme", writer, day, list(names), list(left),
                                  clock.of(cls.store, "acme"), {}, cls.now, "program")
        if any("named" not in one for one in answers):
            raise AssertionError(f"a name was refused: {answers}")
        return [one["named"] for one in answers]

    @classmethod
    def load(cls):
        cls.service.clock = lambda: cls.now
        super().load()

    @classmethod
    def steps(cls):
        steps = (SIGHT.replace("/*BEFORE*/", cls.BEFORE) + cls.STEPS +
                 "if (broken.length) { throw new Error(broken.join()); }")
        for name, value in {"BEGINS": at("00:00"), "ZONE": cls.ZONE, **cls.given()}.items():
            steps = steps.replace(f"/*{name}*/", json.dumps(value))
        return steps

    @classmethod
    def given(cls):
        """What else the steps are given, by the name that stands for it in them."""
        return {}

    # What the tests expect

    def written(self, text):
        """A text in which each time is written as the browser writes it, with the page's word in
        the place of a line between two."""
        spans = re.sub(r"(\d\d:\d\d)-(\d\d:\d\d)", r"\1 to \2", text)
        return re.sub(r"\d\d:\d\d", lambda time: self.seen["writes"][time[0]], spans)

    def lines(self, text):
        """The lines of the view, from a text in which each stands on one of its own."""
        return [self.written(line.strip()) for line in text.strip().splitlines()]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Tuesday(Working):
    """The day after an agent has named it. The booking rules were worked on the day before too."""

    STEPS = """
    seen.day = shown();
    seen.buttons = document.querySelectorAll("#view-work .worked button").length;
    seen.asked = works();
    seen.row = links().map(function (link) { return link.textContent; });
    seen.opened = [];
    /* Each link of the list, and what the Timeline shows once it is followed. */
    const all = document.querySelectorAll("#view-work > :not(.days) a").length;
    for (let one = 0; one < all; one += 1) {
      const link = document.querySelectorAll("#view-work > :not(.days) a")[one];
      if (/view=timeline/.test(link.hash)) {
        const text = plain(link.innerText);
        await after(function () { link.click(); });
        seen.opened.push([text, words(), plain(byId("stretched").textContent),
                          byId("day").value]);
        seen.back = await after(function () { history.back(); });
      }
    }
    works();
    seen.film = await after(function () {
      document.querySelector("#view-work > .days a").click();
    });
    seen.there = leads("#view-timeline .recorded");
    seen.again = await then(function () {
      document.querySelector("#view-timeline .recorded a").click();
    });
    await chosen("Timeline");
    await after(function () { byId("last").click(); });
    seen.lately = leads("#view-timeline .recorded");
    """

    @classmethod
    def names(cls):
        cls.beside("13:20", "15:00", -1)
        monday = [[DESK, at("13:20") - WHOLE_DAY, at("15:00") - WHOLE_DAY]]
        [rules] = cls.named(date(2026, 3, 9), {
            "title": work_case.PIECES[0][0], "times": monday,
            "sentence": "Collected how returns are booked today."}, writer="pass")
        first, *others = work_case.PIECES
        return cls.named(work_case.DAY, *(
            {**({"piece": rules} if one is first else {"title": one[0]}), "sentence": one[1],
             "times": [each for span in one[2] for each in work_case.times(*span.split())]}
            for one in [first, *others]))

    def test_the_day_is_its_sum_and_its_pieces_and_what_is_in_none(self):
        """The longest piece first, each length the sum of the times below it. A length stands
        beside a time that is longer than what counts of it, and why is said at the end."""
        self.assertEqual(self.seen["day"]["all"], self.lines("""
            6 h 10 min of work in 6 pieces, between 09:02 and 16:30
            Each time opens its place in the Timeline.
            Booking rules for returns
            goes on from Monday, March 9 · named by the daily pass
            2 h 50 min
            Wrote the exception for damaged goods into the rules and sent it to be reviewed.
            09:02-10:25 (1 h 15 min) · 11:00-11:40 · 14:10-15:05
            Update of the test server
            new · named by the agent in a chat
            1 h 07 min
            Moved the test server to the new release; the nightly import still fails on one table.
            15:05-16:12
            Count of the north shelves
            new · named by the agent in a chat
            55 min
            Entered the count into the ledger; two shelves are still open.
            12:25-13:20
            Weekly planning
            new · named by the agent in a chat
            35 min
            Agreed on who counts which shelves this week.
            10:25-11:00
            Photographs of the shelves
            new · named by the agent in a chat
            25 min
            Sorted the photographs of the count by aisle.
            13:20-13:45
            Mail and small requests
            new · named by the agent in a chat
            18 min
            Answered three requests about delivery notes.
            16:12-16:30
            Without a name
            9 min
            13:45-13:54
            Mail - user@example.com
            Not counted
            13:54-14:10
            nothing changed on the screen
            Not recorded: 09:48-09:56, 11:40-12:25"""))

    def test_the_view_stands_behind_the_timeline_and_names_its_day_in_the_head(self):
        day = self.seen["day"]
        self.assertEqual(self.seen["row"][:3], ["Timeline", "Work", "Search"])
        self.assertEqual((day["views"], day["current"], day["day"]),
                         (["view-work"], ["Work"], "2026-03-10"))
        self.assertEqual((day["title"], day["tab"]),
                         ("Acme Ltd, Work on Tuesday, March 10, 2026",
                          "JobOS: Acme Ltd, Work on Tuesday, March 10, 2026"))
        self.assertEqual(day["words"], {"job": "acme", "view": "work", "date": "2026-03-10"})
        self.assertEqual(self.seen["asked"], [["", {"day": "2026-03-10"}]])

    def test_a_key_that_changes_nothing_has_no_button_in_the_list(self):
        self.assertEqual(self.seen["buttons"], 0)

    def test_every_time_opens_its_place_in_the_timeline(self):
        """The Timeline shows the day with that time as the chosen stretch. The day of this view
        stays in the address, so that the way back leads to it."""
        spans = [("09:02", "10:25"), ("11:00", "11:40"), ("14:10", "15:05"), ("15:05", "16:12"),
                 ("12:25", "13:20"), ("10:25", "11:00"), ("13:20", "13:45"), ("16:12", "16:30"),
                 ("13:45", "13:54"), ("13:54", "14:10")]
        self.assertEqual([text for text, *_ in self.seen["opened"]],
                         [self.written("-".join(span)) for span in spans])
        for (first, last), (text, words, chosen, day) in zip(spans, self.seen["opened"]):
            with self.subTest(time=text):
                self.assertEqual({name: words.get(name) for name in (
                    "view", "day", "date", "clients", "from", "to")}, {
                        "view": "timeline", "day": "2026-03-10", "date": "2026-03-10",
                        "clients": DESK, "from": str(at(first)), "to": str(at(last))})
                self.assertIn(self.written(f"{first}-{last}"), chosen)
                self.assertEqual(day, "2026-03-10")
        self.assertEqual(self.seen["back"]["views"], ["view-work"])

    def test_a_piece_that_goes_on_leads_to_the_piece(self):
        [link] = [words for text, words in self.seen["day"]["links"] if words["view"] == "work"]
        self.assertEqual(link, {"job": "acme", "view": "work", "date": "2026-03-10",
                                "piece": str(self.pieces[0])})

    def test_the_day_and_the_timeline_lead_to_each_other(self):
        self.assertEqual(self.seen["day"]["above"], [["This day in the Timeline", {
            "job": "acme", "view": "timeline", "day": "2026-03-10", "date": "2026-03-10"}]])
        self.assertEqual((self.seen["film"]["views"], self.seen["film"]["title"]),
                         (["view-timeline"], "Acme Ltd, Tuesday, March 10, 2026"))
        self.assertEqual(self.seen["there"], [["The work of this day", {
            "job": "acme", "view": "work", "day": "2026-03-10", "date": "2026-03-10"}]])
        self.assertEqual(self.seen["again"]["all"], self.seen["day"]["all"])
        self.assertEqual(self.seen["lately"], [], "the last hours are no day")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Nameless(Working):
    """The day before anybody has named anything, and the days beside it."""

    NAMED = False
    START = "job=acme&view=work"

    STEPS = """
    seen.today = shown();
    seen.asked = [works()];
    const [before, after_] = arrows();
    seen.called = [before, after_].map(function (one) { return one.getAttribute("aria-label"); });
    before.focus();
    seen.monday = await then(function () { before.click(); });
    seen.sunday = await then(function () { before.click(); });
    seen.asked.push(works());
    seen.place = document.activeElement === before;
    seen.along = await then(function () {
      document.querySelector("#view-work .beside a").click();
    });
    seen.asked.push(works());
    seen.next = await then(function () { after_.click(); });
    seen.field = await then(function () {
      byId("work-day").value = "2026-03-10";
      byId("work-day").dispatchEvent(new Event("change", { bubbles: true }));
    });
    works();
    seen.emptied = await then(function () {
      byId("work-day").value = "";
      byId("work-day").dispatchEvent(new Event("change", { bubbles: true }));
    });
    seen.asked.push(works());
    await opened("job=acme&view=work&date=2026-02-30");
    seen.none = shown();
    seen.asked.push(works());
    seen.tasks = await chosen("Tasks");
    seen.gone = byId("view-work").childElementCount;
    seen.back = await then(function () { history.back(); });
    await opened("job=acme&view=work&date=2026-03-08");
    seen.other = await then(function () {
      byId("job").value = "globex";
      byId("job").dispatchEvent(new Event("change"));
    });
    """

    def test_a_day_that_nobody_has_named_is_its_stretches_with_what_stood_on_the_screen(self):
        """Without a date in the address it is today by the clock of the job. The view says how the
        day gets its names."""
        day = self.seen["today"]
        self.assertEqual(day["all"], self.lines("""
            6 h 19 min without a name.
            Each time opens its place in the Timeline.
            Without a name
            6 h 19 min
            09:02-10:09 (59 min)
            booking-rules.md - Editor
            10:09-10:25
            Pull request 118: Exception for damaged goods - Browser
            10:25-11:00
            Weekly planning
            11:00-11:40
            booking-rules.md - Editor
            12:25-13:20
            north-shelves.csv - Table
            13:20-13:45
            Photographs of the shelves - Files
            13:45-13:54
            Mail - user@example.com
            14:10-15:05
            booking-rules.md - Editor
            15:05-15:48
            user@testserver: ~ - Terminal
            15:48-16:12
            nightly-import.log - Terminal
            16:12-16:30
            Re: Delivery note of Tuesday - Mail
            Nobody has named this day yet. Your agent does when you ask it, and its daily pass \
does by itself.
            Not counted
            13:54-14:10
            nothing changed on the screen
            Not recorded: 09:48-09:56, 11:40-12:25"""))
        self.assertEqual((day["day"], day["title"], day["words"]),
                         ("2026-03-10", "Acme Ltd, Work on Tuesday, March 10, 2026",
                          {"job": "acme", "view": "work"}))
        self.assertEqual(self.seen["asked"][0], [["", {}]])

    def test_a_day_without_a_recording_says_so_and_has_the_days_beside_it_as_links(self):
        self.assertEqual(self.seen["monday"]["all"], [
            "Nothing was recorded on Monday, March 9, 2026.", "Sunday, March 8",
            "Tuesday, March 10"])
        self.assertEqual(self.seen["monday"]["links"], [
            [text, {"job": "acme", "view": "work", "date": day}]
            for text, day in (("Sunday, March 8", "2026-03-08"),
                              ("Tuesday, March 10", "2026-03-10"))])
        self.assertEqual(self.seen["along"]["title"], "Acme Ltd, Work on Saturday, March 7, 2026")
        other = self.seen["other"]
        self.assertEqual((other["title"], other["all"]), (
            "globex, Work on Tuesday, March 10, 2026",
            ["Nothing was recorded on Tuesday, March 10, 2026.", "Monday, March 9"]),
            "another job has a day of its own, and tomorrow has nothing yet")

    def test_the_arrows_and_the_field_lead_from_day_to_day(self):
        self.assertEqual(self.seen["called"], ["The day before", "The day after"])
        for name, day in (("monday", "2026-03-09"), ("sunday", "2026-03-08"),
                          ("along", "2026-03-07"), ("next", "2026-03-08"),
                          ("field", "2026-03-10")):
            with self.subTest(step=name):
                self.assertEqual((self.seen[name]["words"], self.seen[name]["day"]),
                                 ({"job": "acme", "view": "work", "date": day}, day))
        self.assertEqual(self.seen["asked"][1:3], [
            [["", {"day": "2026-03-09"}], ["", {"day": "2026-03-08"}]],
            [["", {"day": "2026-03-07"}]]])
        self.assertTrue(self.seen["place"], "the keyboard's place stays on the arrow")

    def test_what_is_no_day_asks_for_nothing_in_the_field_and_for_today_in_the_address(self):
        self.assertEqual(self.seen["asked"][3:], [[], [["", {}]]])
        self.assertEqual((self.seen["none"]["day"], self.seen["none"]["words"]),
                         ("2026-03-10", {"job": "acme", "view": "work"}))

    def test_nothing_of_the_view_stays_while_another_one_is_shown(self):
        self.assertEqual((self.seen["tasks"]["views"], self.seen["gone"]), (["view-tasks"], 0))
        self.assertEqual(self.seen["back"]["all"], self.seen["none"]["all"])


def span(times, clients=(DESK,), gaps=(), **more):
    """A stretch in the form of the answer, from its times on the Tuesday, `09:02-10:25`. Each gap
    is given in the same way with its reason behind it, `09:48-09:56 still`."""
    first, last = map(at, times.split("-"))
    lost = [[*map(at, gap.split()[0].split("-")), gap.split()[1]] for gap in gaps]
    return work._readable({
        "from": first, "to": last, "clients": list(clients), "gaps": lost,
        "minutes": (last - first - sum(end - begin for begin, end, _ in lost)) // MINUTE,
        **more}, "gaps")


def loose(times, head=None, words="read", meeting=None, left=False, **more):
    """A stretch without a name."""
    one = span(times, **more)
    return {**one, "times": [[one["clients"][0], one["from"], one["to"]]], "meeting": meeting,
            "words": words, "left": left, "head": head, "rows": []}


def titled(title, *stretches, number=14, counts=True, writer="chat", before=None, told=()):
    """A piece of work."""
    return {"id": number, "title": title, "counts": counts, "writer": writer, "before": before,
            "minutes": sum(one["minutes"] for one in stretches), "stretches": list(stretches),
            "sentences": [{"text": text, "writer": "chat", "at": stretches[0]["from"],
                           "piece": number + place} for place, text in enumerate(told)]}


def answer(pieces=(), unnamed=(), out=(), small=(), aside=(), sentence=None, unread=(), **more):
    """A day in the form that the server gives. The parts have the times of the Tuesday, whatever
    day is asked for. What was not counted is given as `13:54-14:10 still`, with the computer behind
    it where that is not `DESK`."""
    def minutes(those):
        return sum(one["minutes"] for one in those)
    small = [[*map(at, one.split("-")), DESK] for one in small]
    crumbs = sum(end - begin for begin, end, _ in small) // MINUTE
    return work._readable({
        "sums": {"work": minutes(one for one in pieces if one["counts"]),
                 "no_work": minutes(one for one in pieces if not one["counts"]),
                 "unnamed": minutes(unnamed) + crumbs, "out": minutes(out)},
        "pieces": list(pieces), "unnamed": list(unnamed),
        "out": [{"head": None, **one} for one in out], "small": small,
        "aside": [[*map(at, times.split("-")), why, *(who or [DESK])]
                  for times, why, *who in map(str.split, aside)],
        "known": [], "open": [], "naming": False,
        "reading": {"engine": "example 1.0", "sentence": sentence, "computers": [
            {"client": DESK, "unread": list(unread), "failed": []}]}, **more}, "aside")


class Answered(Working):
    """A server that answers for each day of `DAYS` what stands there, and that nothing was
    recorded on any other day."""

    DAYS = {}

    @classmethod
    def records(cls):
        super().records()
        cls.instead(type(cls.store.work), "day", cls.day)

    @classmethod
    def day(cls, job, day, by, settings, now, words=0):
        """In the place of `Work.day`. The times are moved to the day that is asked for."""
        given = cls.DAYS.get(str(day)) or answer()
        apart = (day - work_case.DAY).days * WHOLE_DAY

        def moved(value):
            if isinstance(value, dict):
                return {key: moved(one) for key, one in value.items()}
            if isinstance(value, list):
                return [moved(one) for one in value]
            return value + apart if type(value) is int and value > WHOLE_DAY * 366 else value

        first, last = by.day(day)
        return {"day": str(day), "from": first, "to": last, "until": last, **moved(given)}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class States(Answered):
    """What a day can be beside the Tuesday."""

    NAMED = False
    SECOND = True
    MISSING = "No text recognition is installed. Install it with: pip install example"
    LONG = "Rules for returns that were damaged, opened or never ordered"     # 60 characters

    DAYS = {
        "2026-03-01": answer(unnamed=[
            loose("08:00-09:00", "booking-rules.md - Editor", words="in_part"),
            loose("09:00-11:00", words="failed"), loose("11:00-12:00", words="failed"),
             loose("12:00-13:00"),       # what was read there has no word that names it
             loose("13:00-13:30", meeting="m_1", words="unread", about=True),
            loose("13:30-14:00", "Weekly planning", meeting="m_2"),
            loose("14:00-14:20", "Mail - user@example.com", left=True),
            loose("17:40-18:25", words="unread")],
            windows="The names of the windows come later."),
        "2026-03-02": answer(unnamed=[loose("08:00-09:00", words="unread"),
                                      loose("09:00-09:30", meeting="m_1", words="unread")],
                             sentence=MISSING, unread=[[0, 1]]),
        "2026-03-03": answer([titled("Booking rules", span("08:00-10:00"))], sentence=MISSING),
        "2026-03-04": answer(
            [titled("News and private mail", span("08:00-08:12"), number=7, counts=False),
             titled("Training", span("09:00-09:30"), number=8, counts=False, writer="person")],
            out=[span("10:00-10:20", head="Shop - Browser")], aside=["08:12-09:00 not_recorded"]),
        "2026-03-05": answer(small=[
            *(f"{8 + number // 3:02}:{number % 3 * 20:02}-{8 + number // 3:02}:"
              f"{number % 3 * 20 + (3 if number < 5 else 2):02}" for number in range(23))]),
        "2026-02-26": answer(reading={"engine": "example 1.0", "sentence": None, "computers": [
            {"client": DESK, "unread": [], "failed": [], "coming": [[0, 1]]}]}),
        "2026-02-27": answer(
            [titled("Mail", span("08:00-08:10"), number=3),
             titled("Booking rules", span("09:00-11:00", gaps=["09:30-09:40 still"]), number=4),
             titled("Training", span("11:00-14:00", [RACK]), number=5, counts=False),
             titled("Stock report", span("14:00-15:00"), number=6)],
            unnamed=[loose("15:00-15:30", meeting="m_1", words="failed", about=True)],
            aside=[f"15:30-15:40 still {RACK}"]),
        "2026-02-28": answer(
            [titled("News and private mail", span("08:00-08:12"), number=7, counts=False)],
            unnamed=[loose("09:00-11:00", "Mail")]),
        "2026-03-06": answer([titled("Booking rules", span("08:00-10:00")),
                              titled("Mail", span("10:00-10:01"), number=9)],
                             small=["11:00-11:04"]),
        "2026-03-07": answer(
            [titled("Booking rules", span("12:00-15:00", gaps=[
                "12:20-12:32 still", "13:30-14:15 deleted"]), before="2025-12-31")],
            aside=["15:00-15:30 not_recorded", "15:30-15:50 still"],
            unnamed=[loose("15:50-16:00", "Mail")]),
        "2026-03-08": answer(
            [titled("Booking rules", span("08:00-09:00"), span("09:00-09:30", [RACK]),
                    span("09:30-10:00", [DESK, RACK]))],
            unnamed=[loose("10:00-10:10", "Mail", clients=[RACK]),
                     loose("10:10-10:20", "News", clients=["c_unknown"])]),
        "2026-03-09": answer(
            [titled("Count of the north shelves", span("08:00-09:00"), writer="person",
                    told=["Entered the count.", "Sorted the photographs."]),
             titled("Mail", span("09:00-09:05"), number=9, writer="mcp"),
             titled("Stock report", span("09:10-09:40"), number=12, writer="pass",
                    before="2026-03-06"),
             titled("Later words", span("09:40-09:45"), number=13, writer="somebody")]),
        "2026-03-11": answer(
            [titled(MARKUP, span("08:00-09:00"), told=[MARKUP])],
            unnamed=[loose("09:00-09:20", MARKUP)]),
        "2026-03-13": answer(unnamed=[
            loose("08:00-09:00", "booking-rules.md - Editor", words="in_part", checked=True),
            loose("09:00-10:00", words="failed", checked=True),
            loose("10:00-11:00", words="failed")]),
        "2026-03-14": answer(unnamed=[
            loose("08:00-09:00", "booking-rules.md, Editor, 48 min", words="unread", checked=True),
            loose("09:00-09:20", words="unread", left_out=True),
            loose("09:20-10:00", words="unread")], sentence=MISSING, unread=[[0, 1]]),
        "2026-03-15": answer(
            [titled("Booking rules", span("12:00-15:00", gaps=["12:20-12:32 untouched"]))],
            aside=["15:00-15:30 still", "15:30-16:20 untouched"],
            unnamed=[loose("16:20-16:40", "Mail")]),
        "2026-03-12": answer([titled(LONG, span("08:00-18:05"))],
                             unnamed=[loose(f"{hour:02}:{minute:02}-{hour:02}:{minute + 10:02}",
                                            f"Window {hour}{minute}")
                                      for hour in range(8, 18) for minute in (0, 10, 20, 30)]),
    }

    STEPS = """
    for (const day of /*DATES*/) {
      seen[day] = await then(function () {
        location.hash = "job=acme&view=work&date=" + day;
      });
      if (day === "2026-03-05") {
        document.querySelector(".crumbs summary").click();
        await sleep(100);
        seen.places = stands(".crumbs p");
        seen.leads = leads(".crumbs");
      }
      if (day === "2026-03-04") {
        const ink = getComputedStyle(byId("title")).color;
        seen.inks = Array.from(document.querySelectorAll("#view-work h2, .took")).map(
          function (one) { return [one.innerText, getComputedStyle(one).color === ink]; });
      }
    }
    """

    @classmethod
    def given(cls):
        return {"DATES": sorted(cls.DAYS)}

    def day_is(self, day, text):
        self.assertEqual(self.seen[day]["all"], self.lines(text))

    def test_a_day_that_has_just_begun_says_that_what_is_recorded_now_comes(self):
        """And not that nothing was recorded, as a day does without a recording."""
        self.assertEqual(self.seen["2026-02-26"]["all"][0],
                         "Nothing of Thursday, February 26, 2026 is here yet. "
                         "What is recorded now shows here within about ten minutes.")

    def test_a_stretch_of_which_no_words_are_known_says_why(self):
        """The time of a meeting without a transcript is about right. What may have stood still
        counts whole, because nobody could see that."""
        self.day_is("2026-03-01", """
            7 h 05 min without a name.
            Each time opens its place in the Timeline.
            Without a name
            7 h 05 min
            08:00-09:00
            booking-rules.md - Editor
            09:00-11:00
            could not be read
            11:00-12:00
            could not be read
            12:00-13:00
            no words on the screen
            13:00-13:30 (about 30 min)
            a meeting
            13:30-14:00
            Weekly planning
            14:00-14:20
            Mail - user@example.com
            the daily pass did not say what this was
            17:40-18:25
            recorded, not read yet
            09:00-11:00, 11:00-12:00 count whole, because their words were not read.
            08:00-09:00 counts whole, because its words were read only in part.
            The names of the windows come later.
            Nobody has named this day yet. Your agent does when you ask it, and its daily pass \
would by itself, but the naming of each day's work is off under Settings.""")

    def test_what_the_log_of_the_windows_shows_to_have_been_used_is_not_in_doubt(self):
        self.assertEqual([one for one in self.seen["2026-03-13"]["all"] if "whole" in one],
                         [self.written("10:00-11:00 counts whole, because its words were not "
                                       "read.")])

    def test_where_nothing_reads_the_words_the_log_of_the_windows_says_what_was_there(self):
        self.day_is("2026-03-14", f"""
            2 h 00 min without a name.
            Each time opens its place in the Timeline.
            The words of the screens are not read: {self.MISSING}
            Without a name
            2 h 00 min
            08:00-09:00
            booking-rules.md, Editor, 48 min
            09:00-09:20
            something that is not recorded could be seen
            09:20-10:00
            Nobody has named this day yet. Your agent does when you ask it, and its daily pass \
would by itself, but the naming of each day's work is off under Settings.""")

    def test_where_nothing_reads_the_words_the_view_says_so_once(self):
        self.day_is("2026-03-02", f"""
            1 h 30 min without a name.
            Each time opens its place in the Timeline.
            The words of the screens are not read: {self.MISSING}
            Without a name
            1 h 30 min
            08:00-09:00
            09:00-09:30
            a meeting
            Nobody has named this day yet. Your agent does when you ask it, and its daily pass \
would by itself, but the naming of each day's work is off under Settings.""")
        self.assertNotIn("not read", " ".join(self.seen["2026-03-03"]["all"]),
                         "the words of this day were read before that came up")

    def test_what_is_no_work_and_what_was_taken_out_are_in_no_sum(self):
        """They stand below in the muted ink."""
        self.day_is("2026-03-04", """
            No work on this day.
            Each time opens its place in the Timeline.
            No work
            42 min
            Training
            new
            30 min
            09:00-09:30
            News and private mail
            new · named by the agent in a chat
            12 min
            08:00-08:12
            In no piece
            20 min
            10:00-10:20
            Shop - Browser
            This was taken out by hand and is in no sum.
            Not counted
            Not recorded: 08:12-09:00""")
        self.assertEqual([one for one, ink in self.seen["inks"] if ink], [])
        self.assertEqual(self.seen["2026-02-28"]["all"][0], "2 h 00 min without a name.",
                         "a day of which only the news have a name")

    def test_the_longest_piece_stands_first_and_what_is_no_work_behind_the_work(self):
        """The sum has the first and the last minute of the work, whichever piece they are in."""
        self.day_is("2026-02-27", """
            3 h 00 min of work in 3 pieces, between 08:00 and 15:00
            Each time opens its place in the Timeline.
            Booking rules
            new · named by the agent in a chat
            1 h 50 min
            09:00-11:00 (1 h 50 min) on desk
            Stock report
            new · named by the agent in a chat
            1 h 00 min
            14:00-15:00 on desk
            Mail
            new · named by the agent in a chat
            10 min
            08:00-08:10 on desk
            No work
            3 h 00 min
            Training
            new · named by the agent in a chat
            3 h 00 min
            11:00-14:00 on rack
            Without a name
            30 min
            15:00-15:30 (about 30 min) on desk
            a meeting
            Not counted
            09:30-09:40
            nothing changed on the screen
            15:30-15:40
            nothing changed on the screen""")
        self.assertEqual([words["clients"] for _, words in self.seen["2026-02-27"]["links"]],
                         [DESK, DESK, DESK, RACK, DESK, DESK, RACK])

    def test_what_is_too_short_to_be_listed_opens_in_one_line(self):
        self.day_is("2026-03-05", """
            51 min without a name.
            Each time opens its place in the Timeline.
            Without a name
            51 min
            51 min in 23 places of less than 5 minutes
            Nobody has named this day yet. Your agent does when you ask it, and its daily pass \
would by itself, but the naming of each day's work is off under Settings.""")
        self.assertEqual(len(self.seen["leads"]), 23)
        self.assertTrue(self.seen["places"][0].startswith(self.written("08:00-08:03 · 08:20")))
        self.assertEqual(self.seen["leads"][0][1], {
            "job": "acme", "view": "timeline", "day": "2026-03-05", "date": "2026-03-05",
            "clients": DESK, "from": str(at("08:00") - 5 * WHOLE_DAY),
            "to": str(at("08:03") - 5 * WHOLE_DAY)})
        self.day_is("2026-03-06", """
            2 h 01 min of work in 2 pieces, between 08:00 and 10:01
            Each time opens its place in the Timeline.
            Booking rules
            new · named by the agent in a chat
            2 h 00 min
            08:00-10:00
            Mail
            new · named by the agent in a chat
            1 min
            10:00-10:01
            Without a name
            4 min
            4 min in 1 place of less than 5 minutes""")

    def test_what_was_deleted_and_what_stood_still_is_named_wherever_it_lies(self):
        """Also within a stretch, whose length is without it. The piece that lost time has no
        sentence any more. What stood still can be looked at, and what was deleted cannot."""
        self.day_is("2026-03-07", """
            2 h 03 min of work in 1 piece, between 12:00 and 15:00
            Each time opens its place in the Timeline.
            Booking rules
            goes on from Wednesday, December 31 · named by the agent in a chat
            2 h 03 min
            12:00-15:00 (2 h 03 min)
            Without a name
            10 min
            15:50-16:00
            Mail
            Not counted
            12:20-12:32
            nothing changed on the screen
            15:30-15:50
            nothing changed on the screen
            Not recorded: 15:00-15:30
            Deleted: 13:30-14:15""")
        self.assertEqual([text for text, _ in self.seen["2026-03-07"]["links"]], [
            "Wednesday, December 31", *map(self.written, (
                "12:00-15:00", "15:50-16:00", "12:20-12:32", "15:30-15:50"))])

    def test_time_in_which_nobody_touched_the_computer_stands_there_with_its_reason(self):
        """Whoever watched a film then can look at it, and can say that it counts."""
        self.day_is("2026-03-15", """
            2 h 48 min of work in 1 piece, between 12:00 and 15:00
            Each time opens its place in the Timeline.
            Booking rules
            new · named by the agent in a chat
            2 h 48 min
            12:00-15:00 (2 h 48 min)
            Without a name
            20 min
            16:20-16:40
            Mail
            Not counted
            12:20-12:32
            nobody touched the computer
            15:00-15:30
            nothing changed on the screen
            15:30-16:20
            nobody touched the computer""")

    def test_on_a_day_of_two_computers_each_time_names_the_one_that_recorded_it(self):
        """One of which the page has no name is not called by its identifier."""
        self.day_is("2026-03-08", """
            2 h 00 min of work in 1 piece, between 08:00 and 10:00
            Each time opens its place in the Timeline.
            Booking rules
            new · named by the agent in a chat
            2 h 00 min
            08:00-09:00 on desk · 09:00-09:30 on rack · 09:30-10:00 on desk and rack
            Without a name
            20 min
            10:00-10:10 on rack
            Mail
            10:10-10:20
            News""")
        self.assertEqual([words["clients"] for _, words in self.seen["2026-03-08"]["links"]],
                         [DESK, RACK, f"{DESK},{RACK}", RACK, "c_unknown"])

    def test_a_piece_has_a_sentence_of_each_that_was_joined_and_says_who_named_it(self):
        """Nothing is said of a title that the person gave, or of a writer that this page does not
        know."""
        self.day_is("2026-03-09", """
            1 h 40 min of work in 4 pieces, between 08:00 and 09:45
            Each time opens its place in the Timeline.
            Count of the north shelves
            new
            1 h 00 min
            Entered the count.
            Sorted the photographs.
            08:00-09:00
            Stock report
            goes on from Friday, March 6 · named by the daily pass
            30 min
            09:10-09:40
            Mail
            new · named by an agent over MCP
            5 min
            09:00-09:05
            Later words
            new
            5 min
            09:40-09:45""")

    def test_what_an_agent_wrote_and_what_stood_on_a_screen_is_text(self):
        self.assertEqual(self.seen["2026-03-11"]["all"].count(MARKUP), 3)
        self.assertEqual(self.seen["2026-03-11"]["tab"],
                         "JobOS: Acme Ltd, Work on Wednesday, March 11, 2026", "markup that ran")

    def test_a_day_of_many_things_is_listed_as_it_is(self):
        lines = self.seen["2026-03-12"]["all"]
        self.assertEqual(sum(line.startswith("Window ") for line in lines), 40)
        self.assertIn(self.LONG, lines)
        self.assertIn("10 h 05 min", lines)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changing(Answered):
    """A day on which the clock is put back, so that an hour of it comes twice."""

    CASE = next(case for case in CASES if case.name == "back at 3:00")
    ZONE = NOBODYS_ZONE
    NAMED = False
    START = f"job=acme&view=work&date={CASE.day}"

    STEPS = """
    seen.day = shown();
    """

    @classmethod
    def steps(cls):
        case = cls.CASE
        made = (f"made = function (moment) {{ return moment < {case.change} ? {case.before} "
                f": {case.after}; }};")
        steps = MADE_UP.replace("/*ZONE*/", json.dumps(cls.ZONE)).replace("/*BEHIND*/",
                                                                          str(BEHIND))
        return steps + made + super().steps()

    @classmethod
    def day(cls, job, day, by, settings, now, words=0):
        case, turn = cls.CASE, cls.CASE.change
        one = {"from": turn - 1800, "to": turn + 1800, "minutes": 60, "clients": [DESK], "gaps": []}
        whole = {"from": case.begins, "to": case.ends, "minutes": (case.ends - case.begins) // 60,
                 "clients": [DESK], "gaps": []}
        return {"day": case.day, "from": case.begins, "to": case.ends, "until": case.ends,
                **answer([titled("Watch", whole, number=15), titled("Booking rules", one)])}

    def test_a_time_that_comes_twice_has_its_offset_and_the_length_is_the_true_one(self):
        case, turn = self.CASE, self.CASE.change
        lines = self.seen["day"]["all"]
        first, last = (signed(case.offset(moment)) for moment in (turn - 1800, turn + 1800))
        [time] = [line for line in lines if first in line]
        self.assertRegex(time, rf"^\S+( \S+)? {re.escape(first)} to \S+( \S+)? {re.escape(last)}$")
        hours, minutes = divmod((case.ends - case.begins) // 60, 60)
        self.assertGreater(hours, 24)
        self.assertIn(f"{hours} h {minutes:02} min", lines)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Today(Working):
    """Today, on which the person goes on with the last piece after the page was opened."""

    START = "job=acme&view=work"
    BUDGET = 4_000_000

    STEPS = """
    seen.opened = works();
    document.querySelector(".crumbs").open = true;
    const first = document.querySelector(".piece");
    const last = byId("work-" + /*LAST*/);
    last.focus();
    await does("goes_on");
    await sleep(270000);
    seen.early = works();
    await sleep(70000);
    seen.asked = works();
    seen.then = shown();
    seen.kept = [first.isConnected, last.isConnected, document.activeElement.id,
                 document.querySelector(".crumbs").open];

    /* Somebody begins to type another day. */
    byId("work-day").value = "";
    await sleep(600000);
    seen.typing = byId("work-day").value;
    byId("work-day").value = "2026-03-10";
    works();

    /* The list stays while something in it is marked, and is asked for behind that. */
    const range = document.createRange();
    range.selectNodeContents(document.querySelector(".told"));
    getSelection().addRange(range);
    await sleep(600000);
    seen.marked = works();
    getSelection().collapseToStart();
    await sleep(61000);
    seen.unmarked = works();

    answers = false;
    await sleep(400000);
    seen.vain = shown();
    answers = true;
    works();
    await does("midnight");
    await sleep(400000);
    seen.midnight = [works(), shown()];
    await sleep(700000);
    seen.past = works();
    seen.before = await then(function () { arrows()[0].click(); });
    await opened("job=acme&view=work");
    seen.next = shown();
    """

    @classmethod
    def names(cls):
        cls.beside("08:00", "08:03")
        return super().names()

    @classmethod
    def given(cls):
        return {"LAST": at("16:12")}

    @classmethod
    def goes_on(cls):
        cls.now += 600
        cls.beside("16:30", "16:40")
        cls.beside("08:20", "08:22")
        cls.named(work_case.DAY, {"piece": cls.pieces[-1], "times": [[DESK, at("16:30"),
                                                                     at("16:40")]]})

    @classmethod
    def midnight(cls):
        cls.now = float(at("00:00") + WHOLE_DAY + HOUR)

    def test_today_is_asked_for_again_after_five_minutes(self):
        self.assertEqual((self.seen["opened"], self.seen["early"], self.seen["asked"]),
                         ([["", {}]], [], [["", {"day": "2026-03-10"}]]))
        lines = self.seen["then"]["all"]
        self.assertEqual(lines[0], self.written(
            "6 h 20 min of work in 6 pieces, between 09:02 and 16:40"))
        self.assertIn(self.written("16:12-16:40"), lines)
        self.assertEqual(self.seen["then"]["words"], {"job": "acme", "view": "work"})

    def test_what_did_not_change_stays_and_so_does_the_keyboards_place(self):
        self.assertEqual(self.seen["kept"][:3], [True, False, f"work-{at('16:12')}"])
        self.assertTrue(self.seen["kept"][3], "a line that was opened is made anew, and stays open")

    def test_nothing_changes_under_what_the_person_has_marked_or_types(self):
        self.assertEqual((self.seen["marked"], self.seen["unmarked"]),
                         ([], [["", {"day": "2026-03-10"}]]))
        self.assertEqual(self.seen["typing"], "")

    def test_the_list_stays_where_no_answer_comes_to_that(self):
        self.assertEqual((self.seen["vain"]["all"], self.seen["vain"]["said"]),
                         (self.seen["then"]["all"], ""))

    def test_the_day_that_is_shown_stays_beyond_midnight_and_is_asked_for_no_more(self):
        """The arrows go on from it. Whoever comes to the view then gets the new day."""
        asked, then = self.seen["midnight"]
        self.assertEqual((asked, then["day"], then["all"]),
                         ([["", {"day": "2026-03-10"}]], "2026-03-10", self.seen["then"]["all"]))
        self.assertEqual(self.seen["past"], [])
        self.assertEqual(self.seen["before"]["day"], "2026-03-09")
        self.assertEqual((self.seen["next"]["day"], self.seen["next"]["all"][0]),
                         ("2026-03-11", "Nothing was recorded on Wednesday, March 11, 2026."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Crossing(Working):
    """Questions that get no answer, or a late one, and a job that gets another clock."""

    STEPS = """
    const [before, behind] = arrows();
    answers = false;
    seen.vain = await then(function () { before.click(); });
    seen.further = await then(function () { before.click(); });
    answers = true;
    seen.back = await then(function () { behind.click(); });
    seen.again = await then(function () { behind.click(); });

    /* The answer to the first of two questions comes behind that to the second. */
    let release;
    held = new Promise(function (resolve) { release = resolve; });
    before.click();
    await sleep(100);
    held = null;
    behind.click();
    await sleep(500);
    release();
    await sleep(500);
    seen.last = shown();

    /* The view is left before the answer comes. */
    held = new Promise(function (resolve) { release = resolve; });
    before.click();
    await sleep(100);
    await chosen("Tasks");
    held = null;
    release();
    await sleep(500);
    seen.left = [sight().views, byId("view-work").childElementCount];
    await chosen("Work");
    const [, later] = arrows();
    await after(function () { later.click(); });

    await does("moves");
    seen.moved = await then(function () { later.click(); });
    seen.whose = byId("clock").textContent;
    seen.there = await then(function () { arrows()[0].click(); });
    seen.time = plain(new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit",
      hourCycle: "h23", timeZone: /*OTHER*/ }).format(/*TURN*/ * 1000));
    """

    @classmethod
    def given(cls):
        return {"OTHER": NOBODYS_ZONE, "TURN": at("15:05")}

    @classmethod
    def moves(cls):
        cls.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")

    def test_without_an_answer_the_view_has_no_list_and_says_why(self):
        for name, day in (("vain", "2026-03-09"), ("further", "2026-03-08")):
            with self.subTest(step=name):
                step = self.seen[name]
                self.assertEqual((step["said"], step["all"], step["day"]), (UNREACHABLE, [], day))
        self.assertEqual(self.seen["further"]["title"], "Acme Ltd, Work on Sunday, March 8, 2026")
        self.assertEqual((self.seen["back"]["said"], self.seen["back"]["day"]), ("", "2026-03-09"))
        self.assertIn("Booking rules for returns", self.seen["again"]["all"])

    def test_the_day_that_was_asked_for_last_is_shown(self):
        self.assertEqual((self.seen["last"]["day"], self.seen["last"]["words"]["date"]),
                         ("2026-03-10", "2026-03-10"))
        self.assertEqual(self.seen["last"]["all"], self.seen["again"]["all"])

    def test_an_answer_that_comes_when_the_view_was_left_does_nothing(self):
        self.assertEqual(self.seen["left"], [["view-tasks"], 0])

    def test_the_view_goes_by_the_clock_that_the_job_has_by_now(self):
        """The server's day begins at another moment than the page's then, so the page asks for the
        clock and writes every time by it."""
        self.assertEqual(self.seen["whose"], f"Times are acme's clock ({NOBODYS_ZONE}).")
        self.assertEqual(self.seen["moved"]["day"], "2026-03-11")
        there = self.seen["there"]
        self.assertEqual(there["day"], "2026-03-10")
        self.assertTrue(any(line.startswith(self.seen["time"] + " to ") for line in there["all"]),
                        there["all"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LateNames(Working):
    """A day of two computers whose names come later than the day."""

    SECOND = True

    BEFORE = """
    let named;
    const waits = new Promise(function (resolve) { named = resolve; });
    const through = window.fetch;
    window.fetch = async function (address, more) {
      const answer = through.call(window, address, more);
      if (/clients$/.test(address)) {
        await waits;
      }
      return answer;
    };
    """

    STEPS = """
    seen.first = stands(".times-of")[0];
    named();
    await sleep(300);
    seen.then = stands(".times-of")[0];
    """

    def test_the_names_of_the_computers_are_shown_once_they_are_there(self):
        times = "09:02-10:25 (1 h 15 min){} · 11:00-11:40{} · 14:10-15:05{}"
        self.assertEqual(self.seen["first"], self.written(times.format("", "", "")))
        self.assertEqual(self.seen["then"],
                         self.written(times.format(" on desk", " on desk", " on desk")))


class Sheet(unittest.TestCase):
    def test_every_rule_is_for_this_view_alone(self):
        """The page loads the style sheets of all views at once."""
        rules = re.sub(r"/\*.*?\*/|@media[^{]*\{", "", page.file("work.css").decode(), flags=re.S)
        selectors = [one.strip() for some in re.findall(r"([^{}]+)\{", rules)
                     for one in some.split(",")]
        self.assertGreater(len(selectors), 40)
        self.assertEqual([one for one in selectors
                          if not one.startswith(("#view-work ", "#work-done"))], [])


class Sized(Answered):
    """A day of the longest texts, in a window of the size `WINDOW`. They have no blank, so that a
    browser has no place of its own to break them."""

    NAMED = False
    WINDOW = (500, 800)
    PAGE = None         # how wide the page is made in it, because no Chrome has a narrower window
    LONG = "W" * 60
    DAYS = {"2026-03-10": answer(
        [titled(LONG, span("08:00-12:00", gaps=["09:00-09:12 still"]), span("12:00-18:05"),
                before="2026-03-09", writer="pass", told=["W" * 300]),
         titled("Mail", span("18:05-18:10"), number=9)],
        unnamed=[loose("18:10-18:30", "W" * 80, left=True), loose("18:30-18:40", "Mail")],
        out=[span("18:40-18:50", head="W" * 80)],
        small=[f"{hour:02}:{minute:02}-{hour:02}:{minute + 2:02}" for hour in (19, 20)
               for minute in range(0, 60, 4)],
        aside=["18:50-19:00 still"], sentence="W" * 90, unread=[[0, 1]])}

    LENGTHS = 4         # how many headings have a length

    MEASURED = """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    await sleep(100);
    const wide = /*PAGE*/ || document.documentElement.clientWidth;
    seen.page = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    function box(element) {
      const its = element.getBoundingClientRect();
      return { left: its.left, top: its.top, right: its.right, bottom: its.bottom,
               high: its.height };
    }
    seen.heads = Array.from(document.querySelectorAll("#view-work .head")).map(function (one) {
      const took = one.querySelector(".took");
      return { names: box(one.querySelector("h2")), took: took && box(took),
               line: took && parseFloat(getComputedStyle(took).fontSize) };
    });
    /* What stands beyond the window, or is wider than the element that holds it. The label of the
       day is for a screen reader alone, and a field of one line moves its text within itself. */
    seen.beyond = Array.from(document.querySelectorAll(
      "#view-work :not(.visually-hidden):not(input)")).filter(function (one) {
      const its = box(one);
      return its.high && (its.left < -0.5 || its.right > wide + 0.5 ||
        one.scrollWidth > one.clientWidth + 1 && getComputedStyle(one).display !== "inline");
    }).map(function (one) { return one.className + " " + one.textContent.slice(0, 40); });
    seen.day = box(byId("work-day"));
    seen.film = box(document.querySelector("#view-work .days a"));
    """
    STEPS = """
    document.querySelector(".crumbs summary").click();
    """ + MEASURED

    @classmethod
    def given(cls):
        return {**super().given(), "PAGE": cls.PAGE}

    @classmethod
    def opened(cls):
        width, height = cls.WINDOW

        def started(words, **more):
            return subprocess.Popen([words[0], f"--window-size={width},{height}", *words[1:]],
                                    **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    def lies(self):
        """Nothing is wider than the window, and each length stands on one line at the end of that
        of its title."""
        self.assertEqual(self.seen["beyond"], [])
        self.assertEqual(self.seen["page"], 0, "it can be moved to the side")
        lengths = [one for one in self.seen["heads"] if one["took"]]
        self.assertEqual(len(lengths), self.LENGTHS)
        for one in lengths:
            self.assertLessEqual(one["names"]["right"], one["took"]["left"])
            self.assertLess(one["took"]["high"], 2 * one["line"])
            self.assertLess(one["took"]["top"], one["names"]["bottom"])
        self.assertEqual(len({round(one["took"]["right"]) for one in lengths}), 1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    PAGE = 360

    def test_everything_is_in_the_window_at_360_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Enlarged(Sized):
    """A window of 1366 by 768 pixels in which the page is enlarged to 200 percent."""

    WINDOW = (683, 384)

    def test_everything_is_in_the_window_at_200_percent(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    WINDOW = (1366, 768)

    def test_everything_is_in_the_window_at_1366_pixels(self):
        self.lies()
        self.assertLess(self.seen["film"]["top"], self.seen["day"]["bottom"])


if __name__ == "__main__":
    unittest.main()
