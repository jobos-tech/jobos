"""The page goes by the clock of the job that is shown, and its view of the job's settings changes
them, in a headless Chrome.

The browser of these tests is on UTC, and the job's clock is that of the one zone that a test may
name (`NOBODYS_ZONE`), twelve hours behind it. So no time of the job is the same by both, and the
day of a moment often is another one. What a time looks like the browser itself says: the steps have
it write each moment by both zones, in the forms of the page (`WRITES`).

How the clock reckons is held by `tests/test_page_clock_browser.py`, whose stand-in has the browser
show a made-up clock for that zone where the hours of a day are looked at. The page is driven as in
`tests/test_page_views_browser.py`. The steps change settings beside the page with a request of the
test's own, which writes them as a command does. The words of the view that the server has too, as
the sentence under a setting and what a line of the record of changes says, are held against the
server's.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from dataclasses import replace
from unittest import mock

from jobos.server import app, changes, changes_cli, clock, tasks_cli
from jobos.server.job_settings import KINDS
from tests.clock_case import CASES, NOBODYS_ZONE, Hour, signed
from tests.test_job_settings import CALENDAR, NAMING, PICTURES, READING
from tests.test_page2_bars import DAY
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BEHIND, MADE_UP
from tests.test_page_views_browser import SIGNED_OUT, Viewed
from tests.test_server_tasks import delivery

HOUR = 3600
AT = DAY + 8 * HOUR + 15 * 60       # 2026-03-14 08:15 UTC, and 20:15 of the day before by the job's
UNKNOWN = "Nowhere/Town"            # a zone that the browser does not know
# The server's words for a switch, as a label.
BOX, NAMES, WEEK, SHOWN = (words[0].upper() + words[1:]
                           for words in (READING, NAMING, CALENDAR, PICTURES))

BY_THE_JOB = f"Times are acme's clock ({NOBODYS_ZONE})."
WITHOUT = "Times are this browser's clock: {} has no time zone yet. Set it"
NOT_KNOWN = f"Times are this browser's clock, because it does not know the time zone {UNKNOWN}."

WRITES = """
    /* What the browser writes of a moment by a zone, in the forms of the page. */
    function writes(moment, zone) {
      function by(form) {
        return new Intl.DateTimeFormat(undefined,
          Object.assign({ timeZone: zone, hourCycle: "h23" }, form)).format(moment * 1000);
      }
      return {
        time: by({ hour: "2-digit", minute: "2-digit", second: "2-digit" }),
        minute: by({ hour: "2-digit", minute: "2-digit" }),
        when: by({ dateStyle: "medium", timeStyle: "short" }),
        hour: by({ hour: "numeric" }),
        day: by({ weekday: "long", year: "numeric", month: "long", day: "numeric" })
      };
    }
"""


class Settled(Viewed):
    """A job with the settings `SET`, a page whose views hand the steps the object that they got
    (`handed`), and steps that can change settings beside the page (`command`). The page opens with
    the moment that it chooses, because any other names a day by the clock of the job."""

    SET = {}
    START = "job=acme&day=2026-03-14"

    BEGIN = WRITES + """
    const ZONE = /*ZONE*/;
    /* The requests of the page: the last word of each address, with what it asks for, and the body
       of each that changes something. */
    const asked = [];
    const sent = [];
    let hold = null;
    /* What a request waits for before its answer is given, by the last word of its address. */
    let late = {};
    window.fetch = async function (address, more) {
      const url = new URL(address, location.href);
      asked.push([url.pathname.split("/").pop(), Object.fromEntries(url.searchParams)]);
      if (more && more.method === "POST") {
        sent.push(JSON.parse(more.body));
      }
      const waits = late[url.pathname.split("/").pop()];
      const answer = hold ? new Promise(function () { }) : real.call(window, address, more);
      await waits;
      return answer;
    };
    async function command(settings, job) {
      const answer = await real.call(window, "/v1/owner/command", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ job: job || "acme", settings: settings })
      });
      if (!answer.ok) {
        throw new Error("the settings were refused: " + await answer.text());
      }
    }
    function all(selector) {
      return Array.from(document.querySelectorAll(selector)).map(function (one) {
        return one.textContent;
      });
    }
    /* What stands in the view of the day. */
    function day() {
      return {
        clock: byId("clock").textContent, title: byId("title").textContent,
        field: byId("day").value, shown: !byId("shown").hidden,
        hours: all("#bars .hours li"), meetings: all("#meetings .span"),
        stretches: Array.from(document.querySelectorAll("#bars .stretch")).map(function (one) {
          return [Number(one.getAttribute("x")), Number(one.getAttribute("width"))];
        }),
        moment: byId("moment").textContent, turns: all("#turns .when"), words: words()
      };
    }
    /* What stands in the view of the tasks. */
    function tasks() {
      return { clock: byId("clock").textContent, lines: all("#open .number"), by: all("#open .by"),
               written: all("#open .reply h3 + .hint"), rests: all("#open .rests .place"),
               failing: all("#failing .trouble"), events: all("#events li"), words: words() };
    }
    /* Choose another job in the head. */
    function job(slug) {
      return after(function () {
        byId("job").value = slug;
        byId("job").dispatchEvent(new Event("change"));
      });
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.settings = cls.store.job_settings
        if cls.SET:
            cls.settings.change("acme", cls.SET, "command")
        cls.instead(app, "OWNERS", (cls.commanded, *app.OWNERS))

    @classmethod
    def commanded(cls, handler, method, path, query):
        """The request of `command` in the steps, which has the owner's token."""
        if path != "/v1/owner/command":
            return None
        asked = handler._json()
        return 200, {"changed": cls.settings.change(asked["job"], asked["settings"], "command")}

    @classmethod
    def sent(cls, name, data):
        if name in ("timeline.js", "tasks.js", "settings.js"):
            data += (f"\nwindow.handed = Object.assign(window.handed || {{}}, "
                     f"{{ {name[:-3]}: function () {{ return page; }} }});\n").encode()
        return data

    @classmethod
    def steps(cls):
        steps = cls.BEGIN + cls.STEPS
        for name, value in {"ZONE": NOBODYS_ZONE, "BEHIND": BEHIND, "AT": AT,
                            **cls.given()}.items():
            steps = steps.replace(f"/*{name}*/", json.dumps(value))
        return steps

    @classmethod
    def given(cls):
        """What else the steps are given, by the name that stands for it in them."""
        return {}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Everywhere(Settled):
    """A job with a time zone. The computer recorded from 8:00 to 9:00 by UTC and had a meeting from
    8:10 to 8:30, of which a turn begins at 8:17. That is the evening of the day before by the job's
    clock."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme&view=timeline&day=2026-03-13"

    STEPS = """
    await begun();
    await until("the bars", function () { return document.querySelector(".bar"); });
    await sleep(300);
    seen.day = day();
    seen.asked = asked.splice(0);
    seen.under = byId("title").nextElementSibling.id;
    await after(function () { document.querySelector("#meetings button").click(); });
    seen.chosen = day();
    seen.value = document.querySelector(".bar").getAttribute("aria-valuetext");
    seen.line = byId("under").textContent;
    seen.picture = byId("picture").alt;
    await opened("job=acme&view=tasks&task=" + WHO.task);
    seen.tasks = tasks();

    /* A moment decides its own day. The two are the last second of a day and the first one of the
       next by the job's clock. */
    seen.moments = [];
    for (const at of /*ENDS*/) {
      await opened("job=acme&view=timeline&day=2026-03-20&client=" + WHO.laptop + "&at=" + at);
      seen.moments.push(byId("day").value);
    }
    seen.writes = {};
    Object.entries(/*MOMENTS*/).forEach(function (one) {
      seen.writes[one[0]] = [writes(one[1], ZONE), writes(one[1], "UTC")];
    });
    """

    @classmethod
    def records(cls):
        super().records()
        tasks = cls.store.tasks
        tasks.draft("acme", cls.task, "It is attached.")
        with cls.store.transaction() as db:
            db.execute("UPDATE drafts SET writer = 'chat'")
            db.execute("INSERT INTO draft_sources (task, round, number, job, kind, client, at, "
                       "until, side, quote) VALUES (?, 1, 1, 'acme', 'meeting', ?, ?, ?, 'them', "
                       "'It is attached to the plan.')",
                       (cls.task, cls.who["laptop"], DAY + 8 * HOUR + 1020, DAY + 8 * HOUR + 1025))
        for _ in range(3):
            tasks.file("acme", cls.who["laptop"], delivery(
                ok=False, error="signed_out", detail="It asks for a sign-in."))
        task = tasks.task("acme", cls.task)
        (reader,), (event,) = tasks.reader("acme"), tasks.events("acme", 10)
        cls.moments = {
            "begins": DAY + 8 * HOUR + 600, "ends": DAY + 8 * HOUR + 1800,
            "turn": DAY + 8 * HOUR + 1020, "sent": task["asked"]["sent"] / 1000,
            "drafted": task["drafts"][0]["created"], "last": reader["last"], "event": event["at"],
            **{f"hour {number}": DAY - BEHIND + number * HOUR for number in range(24)}}

    @classmethod
    def given(cls):
        return {"MOMENTS": cls.moments, "ENDS": [DAY + BEHIND - 1, DAY + BEHIND]}

    def writes(self, moment, form):
        """The time as the browser writes it by the job's zone, which has to be another one than by
        its own."""
        job, own = (by[form] for by in self.seen["writes"][moment])
        self.assertNotEqual(job, own)
        return job

    def test_every_time_on_the_page_is_the_jobs(self):
        """The hours under the bars and the meetings, the moment that is chosen in words, under the
        bars, for a screen reader and under the picture, the lines of a transcript, and in the view
        of the tasks the messages, when the reply was written and when that was said which it rests
        on, and what the readers reported."""
        day, chosen, tasks = (self.seen[name] for name in ("day", "chosen", "tasks"))
        self.assertEqual(day["hours"], [self.writes(f"hour {number}", "hour")
                                        for number in range(24)])
        self.assertEqual(day["meetings"], [f"{self.writes('begins', 'minute')} to "
                                           f"{self.writes('ends', 'minute')}"])
        moment = self.writes("begins", "time")
        self.assertEqual((chosen["moment"], self.seen["value"], self.seen["picture"]),
                         (f"laptop, {moment}", f"{moment}, recorded without sound, meeting "
                          + day["meetings"][0], f"The screen of laptop at {moment}"))
        self.assertEqual(self.seen["line"], f"{self.writes('begins', 'minute')}, recorded without "
                                            f"sound, meeting {day['meetings'][0]}")
        self.assertEqual(chosen["turns"], [self.writes("turn", "time")])
        for [found], name in ((tasks["written"], "drafted"), (tasks["rests"], "turn")):
            with self.subTest(time=name):
                self.assertIn(f" at {self.writes(name, 'minute')}", found)
        for found, name in ((tasks["by"][0], "sent"),
                            (tasks["failing"][0].partition("last delivery ")[2], "last"),
                            (tasks["events"][0], "event")):
            with self.subTest(time=name):
                self.assertTrue(found.startswith(self.writes(name, "when")), found)

    def test_the_day_begins_at_the_jobs_midnight(self):
        """The server is asked for the stretch that is this day by the job's clock, once, and what
        was recorded in it stands where it was by that clock."""
        day = self.seen["day"]
        self.assertEqual((day["title"], day["field"]),
                         ("Acme Ltd, Friday, March 13, 2026", "2026-03-13"))
        begins, ends = DAY - 24 * HOUR + BEHIND, DAY + BEHIND
        self.assertEqual([one for one in self.seen["asked"] if one[0] in ("timeline", "meetings")],
                         [["timeline", {"start": str(begins), "end": str(ends), "sound": "1"}],
                          ["meetings", {"start": str(begins - 12 * HOUR), "end": str(ends),
                                        "open": "1"}]])
        self.assertEqual(day["stretches"], [[20 * HOUR, HOUR]])
        self.assertEqual(self.seen["moments"], ["2026-03-13", "2026-03-14"])

    def test_the_page_says_under_the_title_that_the_clock_is_the_jobs(self):
        self.assertEqual(self.seen["under"], "clock")
        self.assertEqual([self.seen[name]["clock"] for name in ("day", "tasks")], [BY_THE_JOB] * 2)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Whose(Settled):
    """A job with a time zone, one without, and one with a zone that the browser does not know. The
    database of the server can be newer than that of the browser."""

    SET = {"zone": NOBODYS_ZONE}

    STEPS = """
    await begun();
    await sleep(500);
    for (const slug of ["globex", "beta", "acme", "beta", "globex"]) {
      await job(slug);
      seen[slug] = day();
    }
    seen.writes = [ZONE, "UTC"].map(function (zone) { return writes(/*AT*/, zone).minute; });
    const link = byId("clock").querySelector("a");
    seen.inks = [getComputedStyle(link).color, getComputedStyle(byId("clock")).color];
    await after(function () { link.click(); });
    seen.led = [byId("title").textContent, document.activeElement.id, words()];
    await chosen("Timeline");
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    seen.out = await after(function () { byId("later").click(); });
    seen.over = [byId("clock").textContent, byId("clock").getClientRects().length];
    """

    @classmethod
    def records(cls):
        cls.store.add_job("beta")
        for number, slug in enumerate(("globex", "beta")):
            cls.paired(slug, slug, f"{number}0e000", slug)
            cls.recorded(slug, "08:00", "09:00", slug)
            cls.met(slug, "08:15", "08:30", "Good morning.", slug)
        super().records()
        with mock.patch.object(clock, "checked", lambda name: (name, False)):
            cls.settings.change("beta", {"zone": UNKNOWN}, "command")

    def test_a_job_without_a_zone_says_that_the_times_are_the_browsers(self):
        self.assertEqual(self.seen["globex"]["clock"], WITHOUT.format("globex"))
        self.browsers("globex")

    def test_the_line_of_a_job_without_a_zone_leads_to_its_settings(self):
        """Like the links of the row it keeps the words of the other views, and the keyboard's place
        goes with it. It has the ink of its line."""
        self.assertEqual(self.seen["led"], ["globex, Settings", "title", {
            "job": "globex", "view": "settings", "day": "2026-03-14"}])
        self.assertEqual(*self.seen["inks"])

    def test_a_zone_that_the_browser_does_not_know_leaves_the_page_on_the_browsers_clock(self):
        self.assertEqual(self.seen["beta"]["clock"], NOT_KNOWN)
        self.browsers("beta")

    def browsers(self, slug):
        """The day of the job begins at midnight by UTC, and the times are by UTC too."""
        day, (job, own) = self.seen[slug], self.seen["writes"]
        self.assertNotEqual(job, own)
        self.assertEqual(day["stretches"], [[8 * HOUR, HOUR]])
        self.assertTrue(day["meetings"][0].startswith(own), day["meetings"])

    def test_the_sentence_and_the_clock_change_with_the_job_that_is_chosen(self):
        """The same day was drawn with the job's own clock in between."""
        self.assertEqual(self.seen["acme"]["clock"], BY_THE_JOB)
        self.assertEqual((self.seen["acme"]["field"], self.seen["acme"]["stretches"]),
                         ("2026-03-14", []), "it was recorded on the day before by this clock")

    def test_no_sentence_stays_when_the_sign_in_has_ended(self):
        self.assertEqual(self.seen["out"]["said"], SIGNED_OUT)
        self.assertEqual(self.seen["over"], ["", 0])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Renewed(Settled):
    """The job gets a time zone while the page is open, and then another one. The page learns of it
    when a view asks for that (`page.renew`)."""

    START = f"job=acme&view=timeline&day=2026-03-14&client=CLIENT&at={AT}"

    STEPS = """
    const picture = byId("picture");
    function pictured() {
      return until("the picture", function () { return !picture.hidden && picture.complete; });
    }
    await pictured();
    seen.before = day();
    await command({ zone: ZONE });
    await after(function () { byId("later").click(); });
    await after(function () { byId("earlier").click(); });
    seen.unasked = day();
    await opened(location.hash.slice(1) + "&client=" + WHO.laptop + "&at=" + /*AT*/);
    await pictured();

    /* The view that asks is the one that is shown. */
    const went = [];
    handed.timeline().renew().then(function () { went.push(byId("clock").textContent); });
    await sleep(500);
    await pictured();
    seen.zoned = day();
    seen.went = went;

    /* Nothing has changed since. */
    const source = picture.src;
    asked.length = 0;
    await handed.timeline().renew();
    await sleep(500);
    seen.same = [asked.splice(0), picture.src === source];

    /* Now the view of the tasks is shown, with a task that is open, and the view that asks was
       left. */
    await chosen("Tasks");
    document.querySelector("#open .line").click();
    await sleep(500);
    seen.tasks = tasks();
    await command({ zone: "UTC" });
    handed.timeline().renew().then(function () { went.push("a view that was left"); });
    await sleep(500);
    seen["tasks anew"] = tasks();

    /* The same with no task that is open. */
    document.querySelector("#open .line").click();
    await sleep(500);
    await command({ zone: ZONE });
    await handed.tasks().renew();
    await sleep(500);
    seen["list anew"] = tasks();

    /* A view that is out of sight while the clock changes, and to which no answer comes when it is
       chosen again. */
    document.querySelector("#open .line").click();
    await sleep(500);
    await chosen("Timeline");
    await command({ zone: "UTC" });
    await handed.timeline().renew();
    await sleep(500);
    hold = true;
    await chosen("Tasks");
    seen["tasks unanswered"] = tasks();
    hold = null;
    await command({ zone: null });
    await handed.tasks().renew();
    hold = true;
    await chosen("Timeline");
    seen["day unanswered"] = day();
    seen.writes = [ZONE, "UTC"].map(function (zone) {
      return [writes(/*AT*/, zone).time, writes(/*SENT*/, zone).when];
    });
    """

    @classmethod
    def records(cls):
        super().records()
        cls.START = cls.START.replace("CLIENT", cls.who["laptop"])

    @classmethod
    def given(cls):
        return {"SENT": cls.store.tasks.task("acme", cls.task)["asked"]["sent"] / 1000}

    def test_a_zone_that_a_command_sets_holds_from_the_next_question_on(self):
        """And not before: the page goes by one clock from one question to the next."""
        for name in ("before", "unasked"):
            self.assertEqual((self.seen[name]["clock"], self.seen[name]["stretches"]),
                             (WITHOUT.format("acme"), [[8 * HOUR, HOUR]]), name)
        self.assertEqual(self.seen["zoned"]["clock"], BY_THE_JOB)

    def test_the_view_is_drawn_anew_by_the_new_clock_with_the_moment_that_was_chosen(self):
        """On the day on which the moment lies by that clock."""
        (job, _), (own, _) = self.seen["writes"]
        before, zoned = self.seen["before"], self.seen["zoned"]
        self.assertEqual((before["moment"], zoned["moment"]), (f"laptop, {own}", f"laptop, {job}"))
        self.assertEqual((zoned["title"], zoned["field"], zoned["stretches"]),
                         ("Acme Ltd, Friday, March 13, 2026", "2026-03-13", [[20 * HOUR, HOUR]]))
        self.assertEqual(zoned["words"], {**before["words"], "day": "2026-03-13"})
        self.assertNotEqual(zoned["meetings"], before["meetings"])

    def test_a_view_that_asks_goes_on_once_the_page_goes_by_the_new_clock(self):
        """One that was left before the answer came does not, and the page takes the zone all the
        same."""
        self.assertEqual(self.seen["went"], [BY_THE_JOB])
        self.assertEqual(self.seen["tasks anew"]["clock"], "Times are acme's clock (UTC).")

    def test_where_the_zone_is_the_same_nothing_is_drawn_anew(self):
        self.assertEqual(self.seen["same"], [[["jobs", {}]], True])

    def test_the_tasks_are_drawn_anew_too_with_the_one_that_is_open(self):
        (_, job), (_, own) = self.seen["writes"]
        self.assertNotEqual(job, own)
        for name, when in (("tasks", job), ("tasks anew", own)):
            with self.subTest(step=name):
                self.assertTrue(self.seen[name]["by"][0].startswith(when), self.seen[name]["by"])
                self.assertEqual((self.seen[name]["lines"], self.seen[name]["words"]["task"]),
                                 ([str(self.task)], str(self.task)))
        self.assertEqual((self.seen["list anew"]["lines"], self.seen["list anew"]["by"]),
                         ([str(self.task)], []), "the list comes also where no task is open")

    def test_no_time_by_the_clock_of_before_stands_under_the_new_sentence(self):
        """A view that was out of sight has none left, also before an answer comes."""
        tasks, day = self.seen["tasks unanswered"], self.seen["day unanswered"]
        self.assertEqual((tasks["clock"], tasks["by"], tasks["events"]),
                         ("Times are acme's clock (UTC).", [], []))
        self.assertEqual((day["clock"], day["shown"], day["moment"]),
                         (WITHOUT.format("acme"), False, "No moment is chosen."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Learned(Settled):
    """The job gets a time zone by a command while the page is open, and no view asks for that. The
    page learns of it with the question of the minute, as it does of the autopilot."""

    BUDGET = 400_000

    STEPS = """
    await begun();
    await sleep(500);
    seen.before = day();
    await command({ zone: ZONE });
    await sleep(60000);
    seen.minute = day();
    asked.length = 0;
    await sleep(60000);
    seen.same = asked.splice(0).map(function (one) { return one[0]; }).sort();

    /* The view that is chosen next has the page ask at once. */
    await command({ zone: "UTC" });
    await chosen("Tasks");
    seen.chosen = tasks();

    /* The person writes a reply meanwhile. */
    document.querySelector("#open .line").click();
    await sleep(500);
    const field = document.querySelector("#open textarea");
    field.focus();
    field.value = "I will send it";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    await command({ zone: ZONE });
    await sleep(60000);
    seen.typing = [byId("clock").textContent, document.activeElement === field, field.value];
    field.blur();
    await sleep(60000);
    seen.after = [byId("clock").textContent, document.querySelector("#open textarea").value];

    /* The view of the variables keeps nothing when it is left. The person has begun to type there
       and looks something up. */
    await chosen("Environment variables");
    const name = document.querySelector("#view-variables div:not([hidden]) > input");
    name.value = "SHOP_KEY";
    name.dispatchEvent(new Event("input", { bubbles: true }));
    await command({ zone: null });
    await sleep(60000);
    seen.held = [byId("clock").textContent, name.isConnected, name.value];
    await chosen("Timeline");
    seen.without = byId("clock").textContent;
    await command({ zone: ZONE });
    await chosen("Environment variables");
    seen.untyped = byId("clock").textContent;
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.tasks.draft("acme", cls.task, "It is attached.")

    def test_it_learns_of_it_within_a_minute_and_shows_the_view_anew(self):
        before, minute = self.seen["before"], self.seen["minute"]
        self.assertEqual((before["clock"], minute["clock"]), (WITHOUT.format("acme"), BY_THE_JOB))
        self.assertEqual(before["stretches"], [[8 * HOUR, HOUR]])
        self.assertNotEqual(minute["stretches"], before["stretches"])
        self.assertNotEqual(minute["meetings"], before["meetings"])

    def test_where_the_zone_is_the_same_nothing_is_shown_anew(self):
        self.assertEqual(self.seen["same"], ["clients", "downloads", "tasks"])

    def test_the_view_that_is_chosen_next_goes_by_it(self):
        self.assertEqual(self.seen["chosen"]["clock"], "Times are acme's clock (UTC).")

    def test_nothing_moves_under_the_hands_of_a_person_who_writes(self):
        self.assertEqual(self.seen["typing"],
                         ["Times are acme's clock (UTC).", True, "I will send it"])
        self.assertEqual(self.seen["after"], [BY_THE_JOB, "I will send it"])

    def test_what_was_typed_in_a_view_that_keeps_nothing_does_not_go_with_it(self):
        self.assertEqual(self.seen["held"], [BY_THE_JOB, True, "SHOP_KEY"])
        self.assertEqual(self.seen["untyped"], BY_THE_JOB, "nothing is typed there any more")

    def test_it_learns_that_there_is_none_any_more(self):
        self.assertEqual(self.seen["without"], WITHOUT.format("acme"))


def the_day_before():
    """The day that ends when the clock is put forward from 23:30 to 0:30: its last hour is half of
    one."""
    (case,) = (one for one in CASES if one.name == "forward from 23:30 to 0:30")
    begins = case.begins - 23 * HOUR - 30 * 60
    return replace(case, name="the day before", day="2026-05-08", begins=begins, ends=case.begins,
                   hours=tuple(Hour(begins + number * HOUR, number, False) for number in range(24)))


DAYS = (*(case for case in CASES if case.hours), the_day_before())


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Hours(Settled):
    """The hours under the bars on the day of each made-up clock and on one more of theirs. On each
    of these days the computer recorded what is the fifth hour of the day by that clock."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme&view=timeline&day=2026-03-13"
    EACH = 3        # which hours of the clock show their number: every third, from 0:00 on
    LINED = 3       # and which have a line, in the same way

    STEPS = MADE_UP + """
    /* Where an element lies: its left, its right, its top and its bottom. */
    function lies(element) {
      const box = element.getBoundingClientRect();
      return [box.left, box.right, box.top, box.bottom];
    }
    /* Whether nothing lies over an element or shows through it, at every whole pixel of its
       width. */
    function above(element) {
      const box = element.getBoundingClientRect();
      const middle = (box.top + box.bottom) / 2;
      for (let place = Math.ceil(box.left); place < Math.floor(box.right); place += 1) {
        if (document.elementFromPoint(place + 0.5, middle) !== element) {
          return false;
        }
      }
      return getComputedStyle(element).backgroundColor === getComputedStyle(document.body)
        .backgroundColor;
    }
    await begun();
    await sleep(300);
    for (const one of /*DAYS*/) {
      made = function (moment) {
        return one.change === null || moment < one.change ? one.before : one.after;
      };
      await opened("job=acme&view=timeline&day=" + one.day);
      document.querySelector("#bars .hours").scrollIntoView({ block: "center" });
      seen[one.name] = {
        hours: Array.from(document.querySelectorAll("#bars .hours li")).map(function (hour) {
          const label = hour.firstChild;
          const shown = label.getClientRects().length > 0;
          return { label: label.textContent, at: lies(hour)[0],
                   line: getComputedStyle(hour).boxShadow !== "none",
                   shows: shown ? lies(label) : null, above: shown && above(label) };
        }),
        row: lies(document.querySelector("#bars .hours")),
        hidden: document.querySelector("#bars .hours").getAttribute("aria-hidden"),
        bar: lies(document.querySelector("#bars .bar svg")),
        fifth: lies(document.querySelector("#bars .stretch"))[0]
      };
    }
    seen.labels = Array.from({ length: 24 }, function (_, number) {
      return writes(number * 3600, "UTC").hour;
    });
    """

    @classmethod
    def records(cls):
        super().records()
        for case in DAYS:
            day, second = divmod(case.hours[4].start - DAY, 24 * HOUR)
            first, after = (f"{at // HOUR}:{at // 60 % 60}:{at % 60}"
                            for at in (second, second + HOUR))
            cls.recorded("laptop", first, after, day=day)

    @classmethod
    def given(cls):
        return {"DAYS": [{name: getattr(case, name) for name in (
            "name", "day", "before", "change", "after")} for case in DAYS]}

    def test_each_hour_that_the_day_has_stands_there_as_the_readers_language_writes_it(self):
        """23 on a day on which the clock is put forward and 25 on one on which it is put back.
        Two hours that the clock shows alike have their offsets behind them. A clock that is put
        back over midnight shows an hour of the day before as well, which makes three such hours in
        a row."""
        self.assertEqual({len(case.hours) for case in DAYS}, {23, 24, 25, 26})
        for case in DAYS:
            with self.subTest(case=case.name):
                self.assertEqual([one["label"] for one in self.seen[case.name]["hours"]], [
                    self.seen["labels"][one.hour] + (
                        f" {signed(case.offset(one.start))}" if one.twice else "")
                    for one in case.hours])
                self.assertEqual(self.seen[case.name]["hidden"], "true",
                                 "a bar says its moment to a screen reader, and no hours")

    def test_each_hour_begins_there_where_it_begins_on_the_bar(self):
        """Also after a change within an hour or by half of one, and on a day that begins or ends
        within an hour. The row has it to the nearest quarter of an hour: one of a minute, before a
        clock is put back at 0:01, takes no room."""
        for case in DAYS:
            seen = self.seen[case.name]
            left, right, *_ = seen["bar"]
            with self.subTest(case=case.name):
                for one, hour in zip(case.hours, seen["hours"], strict=True):
                    after = round((one.start - case.begins) / 900) * 900
                    part = after / (case.ends - case.begins)
                    self.assertAlmostEqual(hour["at"], left + part * (right - left), delta=1.5)
                self.assertAlmostEqual(seen["hours"][4]["at"], seen["fifth"], delta=1.5)

    def test_the_hours_that_have_room_show_their_number_and_so_does_one_that_comes_twice(self):
        """No number lies over another one or is cut, and no line goes through one."""
        for case in DAYS:
            hours = self.seen[case.name]["hours"]
            wanted, lined = ([one.hour % each == 0 or one.twice for one in case.hours]
                             for each in (self.EACH, self.LINED))
            with self.subTest(case=case.name):
                self.assertEqual([hour["shows"] is not None for hour in hours], wanted)
                self.assertEqual([hour["above"] for hour in hours], wanted)
                self.assertEqual([hour["line"] for hour in hours], lined)
                left, right, top, bottom = self.seen[case.name]["row"]
                shows = [hour["shows"] for hour in hours if hour["shows"]]
                for number, box in enumerate(shows):
                    self.assertGreaterEqual(box[0], left)
                    self.assertLessEqual(box[1], right + 0.5)
                    self.assertGreaterEqual(box[2], top)
                    self.assertLessEqual(box[3], bottom)
                    for other in shows[:number]:
                        self.assertTrue(other[1] <= box[0] or box[1] <= other[0] or
                                        other[3] <= box[2] or box[3] <= other[2], (other, box))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class HoursOnANarrowScreen(Hours, Sized):
    """The same where an hour is narrower, so that every sixth one shows its number."""

    WINDOW = (500, 900)
    EACH = LINED = 6


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class HoursInAWideWindow(Hours, Sized):
    """The same where the names of the computers stand beside the bars, so that an hour has no more
    room than a number takes."""

    WINDOW = (1366, 768)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class HoursInALargeWindow(Hours, Sized):
    """The same where an hour is wider than a number, so that every hour has its line."""

    WINDOW = (1500, 1500)
    LINED = 1


class InSettings(Settled):
    """A page that shows the view of the settings, and steps that read it, type in it and save."""

    START = "job=acme&view=settings"
    REACHED = """
    await begun();
    await until("the settings", function () {
      return document.querySelector("#view-settings .field");
    });
    await sleep(300);
    const OWNER = { headers: { Authorization: "Bearer owner-token-for-tests" } };
    async function owner(path) {
      return (await real.call(window, "/v1/owner/jobs/" + path, OWNER)).json();
    }
    function inner(selector) {
      return Array.from(byId("view-settings").querySelectorAll(selector));
    }
    function texts(elements) {
      return elements.map(function (one) { return one.textContent; });
    }
    function visible(element) {
      return element.getClientRects().length > 0 &&
        getComputedStyle(element).visibility !== "hidden";
    }
    /* The field or the box that has this label. */
    function field(label) {
      return byId(inner("label").filter(function (one) {
        return one.textContent === label;
      })[0].htmlFor);
    }
    function button(text) {
      return inner("button").filter(function (one) {
        return visible(one) && one.textContent.indexOf(text) === 0;
      })[0];
    }
    /* What stands in the view. */
    function settings() {
      const fields = {};
      inner("label").forEach(function (label) {
        const one = byId(label.htmlFor);
        fields[label.textContent] = one.type === "checkbox" ? one.checked : one.value;
      });
      return {
        clock: byId("clock").textContent, title: byId("title").textContent, fields: fields,
        heads: texts(inner("h2")), buttons: texts(inner("button").filter(visible)),
        trouble: texts(inner(".trouble").filter(visible)), changed: texts(inner(".events li")),
        aloud: byId("copied").textContent, said: byId("said").textContent,
        unsaved: texts(inner("[role=status]").filter(visible)).join("")
      };
    }
    /* What Enter does in a field of one line: the form is sent by its first button that sends. */
    async function enter(label) {
      const form = field(label).form;
      const sends = Array.from(form.elements).filter(function (one) {
        return one.type === "submit";
      })[0];
      await after(function () { form.requestSubmit(sends); });
      return settings();
    }
    function types(label, text) {
      const one = field(label);
      one.value = text;
      one.dispatchEvent(new Event("input", { bubbles: true }));
    }
    async function save() {
      await after(function () { button("Save").click(); });
      return settings();
    }
    """

    @classmethod
    def steps(cls):
        whole = cls.STEPS
        with mock.patch.object(cls, "STEPS", cls.REACHED + whole):
            return super().steps()

    ZONE, LINE, NAME, OTHERS = ("Time zone", "Description", "Your name",
                                "Other names that colleagues use")
    STYLE, LOOKS = "How you write", "Looks a day"

    @classmethod
    def asks(cls, job):
        """An agent of the job asks for work for the first time."""
        cls.store.looks.next(job, False, cls.store.clock())


MARKUP = "<b>Stock</b> & <i>more</i>"
LACKING = "This computer has no database of time zones."
CHANGED_SINCE = ("The settings were changed since this page read them. Look at them, and press "
                 "Save again.")
UNREACHABLE = ("The JobOS server does not answer. Start it with jobos server run, then choose "
               "\"Open the page of today\" in the menu of JobOS's icon, if there is one, or run "
               "jobos server page and use the address that it prints.")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsShown(InSettings):
    """The settings of a job that has all of them, one of them with markup in it, and those of a job
    that has none. An agent has asked for work of the first alone, so only that one says how many
    looks it has a day. The record of the first has a line of each kind, more lines than are shown,
    and one that a later JobOS wrote. The server lacks a database of time zones."""

    SET = {"zone": NOBODYS_ZONE, "description": MARKUP, "person": "Sam Example",
           "others": ["Sam", "S. Example"]}

    STEPS = """
    seen.view = settings();
    seen.tab = document.title;
    seen.why = inner(":scope > .hint").length;
    seen.about = inner("label").map(function (label) {
      const one = byId(label.htmlFor);
      return [label.textContent, byId(one.getAttribute("aria-describedby")).textContent,
              one.tagName, one.rows || null];
    });
    seen.listed = [inner("option").map(function (one) { return one.value; }),
      Intl.supportedValuesOf("timeZone"), field("Time zone").getAttribute("list"),
      inner("datalist")[0].id];
    seen.markup = inner("b, i").length;
    seen.remembered = inner("input, textarea").filter(function (one) {
      return one.autocomplete !== "off";
    }).length;
    seen.lacking = inner(".trouble").filter(visible)[0].closest(".field").contains(
      field("Time zone"));
    seen.all = texts(inner("p")).filter(function (text) { return text.indexOf("All of") === 0; });
    seen.apart = inner(".events bdi").length;
    seen.record = (await owner("acme/changes?limit=20")).changes.map(function (one) {
      return Object.assign({ when: writes(one.at, ZONE).when }, one);
    });

    await job("globex");
    seen.none = settings();
    asked.length = 0;
    button("Use this").click();
    seen.offered = [settings(), document.activeElement === field("Time zone")];
    await sleep(500);
    seen.sent = [sent.slice(), asked.slice(), (await owner("globex/settings")).settings.zone];
    types("Time zone", "");
    seen.emptied = settings().buttons;
    types("Time zone", "Region");
    seen.typed = settings().buttons;

    /* What the server refuses for another reason says nothing of its database. */
    await job("acme");
    types("Description", "Typed here");
    await command({ person: "Sam Sample" });
    seen.since = await save();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(clock.Clock, "lacking", lambda self: LACKING if self.name else None)
        cls.asks("acme")
        with cls.store.transaction() as db:
            for number in range(20):
                changes.made(db, 1000 + number, "command", "setting_set", "acme", "the name")
            ways = ("page", "command", "program", "server")
            for number, what in enumerate((*changes.WHAT, "moved_on")):
                changes.made(db, 2000 + number, ways[number % 4], what, "acme",
                             f"a  thing\nof two lines, {number}")

    def test_the_settings_stand_in_fields_with_the_sentence_under_each(self):
        """In the order of the page, under its title. The sentences are the server's own."""
        view = self.seen["view"]
        self.assertEqual(self.seen["why"], 0, "it does not only read")
        self.assertEqual((view["title"], self.seen["tab"]),
                         ("Acme Ltd, Settings", "JobOS: Acme Ltd, Settings"))
        self.assertEqual(list(view["fields"].items()), [
            (self.ZONE, NOBODYS_ZONE), (self.LINE, MARKUP), (self.NAME, "Sam Example"),
            (self.OTHERS, "Sam\nS. Example"), (self.STYLE, ""), (self.LOOKS, "20"), (BOX, False),
            (NAMES, False), (WEEK, False), (SHOWN, True)])
        for name, (label, about, *_) in zip(KINDS, self.seen["about"], strict=True):
            with self.subTest(setting=name):
                self.assertTrue(about.startswith(KINDS[name].about), about)
        self.assertEqual([tuple(one[2:]) for one in self.seen["about"]],
                         [("INPUT", None)] * 3 + [("TEXTAREA", 5)] + [("INPUT", None)] * 6)

    def test_a_value_with_markup_in_it_is_shown_as_text(self):
        self.assertEqual((self.seen["view"]["fields"][self.LINE], self.seen["markup"]),
                         (MARKUP, 0))

    def test_the_zone_is_chosen_from_the_names_that_the_browser_lists(self):
        listed, names, field, of = self.seen["listed"]
        self.assertGreater(len(names), 300)
        self.assertEqual((listed, field), (names, of))

    def test_the_sentence_about_a_database_that_is_lacking_stands_under_the_zone(self):
        self.assertEqual((self.seen["view"]["trouble"], self.seen["lacking"]), ([LACKING], True))
        self.assertEqual(self.seen["none"]["trouble"], [])
        self.assertEqual(self.seen["since"]["trouble"], [LACKING, CHANGED_SINCE])

    def test_the_browser_offers_nothing_that_was_typed_for_another_job(self):
        self.assertEqual(self.seen["remembered"], 0)

    def test_the_newest_lines_of_what_was_changed_stand_under_the_settings(self):
        """Each says when it was, by which way, and what, as the command that lists all of them
        does. A name stands in an isolation of its own. There are more kinds of changes than lines,
        and `tests.test_work_changes` holds the words of the others against those of the server."""
        view, record = self.seen["view"], self.seen["record"]
        self.assertEqual(view["heads"], ["What your agents may do", "What was changed"])
        self.assertEqual((len(record), self.seen["apart"]), (20, 20))
        self.assertEqual([one["what"] for one in record], [*changes.WHAT, "moved_on"][:-21:-1])
        self.assertEqual(view["changed"], [
            f"{one['when']}, {one['way']}: {tasks_cli._line(changes_cli._said(one))}"
            for one in record])
        self.assertEqual(self.seen["all"], ["All of them: jobos server changes acme"])
        self.assertEqual(self.seen["none"]["changed"], ["Nothing was changed for globex yet."])

    def test_the_button_for_the_browsers_zone_writes_it_and_saves_nothing(self):
        """It is there where the field is empty, and gives its place to the field."""
        offer = "Use this browser's zone, UTC"
        self.assertEqual(self.seen["view"]["buttons"], ["Save"])
        self.assertEqual(self.seen["none"]["fields"], {
            **dict.fromkeys((self.ZONE, self.LINE, self.NAME, self.OTHERS, self.STYLE), ""),
            BOX: False, NAMES: False, WEEK: False, SHOWN: True})
        self.assertEqual(self.seen["none"]["buttons"], [offer, "Save"])
        view, place = self.seen["offered"]
        self.assertEqual((view["fields"][self.ZONE], view["buttons"]), ("UTC", ["Save"]))
        self.assertTrue(place, "the keyboard's place is in the field")
        self.assertEqual(self.seen["sent"], [[], [], None])
        self.assertEqual((self.seen["emptied"], self.seen["typed"]), ([offer, "Save"], ["Save"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsOfTheLooks(InSettings):
    """The looks a day, which say something only to somebody whose agent looks at the chats by
    itself. An agent asks for work while the page is open."""

    STEPS = """
    seen.before = [settings().fields, byId("view-settings").innerText.includes("look")];
    types("Description", "Typed here");
    await real.call(window, "/v1/owner/jobs/acme/looks/next", {
      method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" }, body: "{}" });
    await chosen("Timeline");
    await chosen("Settings");
    await sleep(300);
    seen.since = settings().fields;
    seen.below = inner(".field label")[5].textContent;
    await save();
    seen.numbers = [];
    for (const number of [" 7 ", "0", "", "101"]) {
      types("Looks a day", number);
      seen.numbers.push(await save());
    }
    seen.sent = sent.splice(0);
    await job("globex");
    seen.other = settings().fields;
    """

    def test_the_looks_have_a_field_from_the_first_question_of_an_agent_on(self):
        """Before that the page has no word of them. What was typed meanwhile stays."""
        fields, told = self.seen["before"]
        self.assertEqual((self.LOOKS in fields, told), (False, False))
        self.assertEqual(self.seen["since"], {**fields, self.LINE: "Typed here", self.LOOKS: "20"})
        self.assertEqual(self.seen["below"], self.LOOKS, "under the other fields")
        self.assertNotIn(self.LOOKS, self.seen["other"], "it is so for each job by itself")

    def test_a_number_is_sent_as_it_was_typed_and_stands_there_as_the_server_has_it(self):
        """Without one the job has the number that it began with. One that cannot be is refused, and
        one that nobody has changed is not sent."""
        self.assertEqual([one["settings"] for one in self.seen["sent"]], [
            {"description": "Typed here"}, *({"looks": one} for one in (" 7 ", "0", "", "101"))])
        self.assertEqual([view["fields"][self.LOOKS] for view in self.seen["numbers"]],
                         ["7", "0", "20", "101"])
        self.assertEqual([len(view["trouble"]) for view in self.seen["numbers"]], [0, 0, 0, 1])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsSaved(InSettings):
    """A person changes the settings of a job on the page."""

    SET = {"person": "Sam Example", "others": ["Sam"]}

    STEPS = """
    seen.before = settings();
    seen.revision = (await owner("acme/settings")).revision;
    types("Description", "Stock of the shelves");
    button("Save").click();
    button("Save").click();
    await sleep(500);
    seen.one = settings();
    seen["one sent"] = sent.splice(0);
    await sleep(1600);
    seen.later = settings();

    types("Time zone", " " + ZONE.toLowerCase() + " ");
    types("Your name", "");
    types("Other names that colleagues use", "Sam\\n\\n   \\n  S. Example \\n");
    asked.length = 0;
    seen.more = await save();
    seen["more sent"] = sent.splice(0);
    seen.asked = asked.splice(0);
    seen.there = await owner("acme/settings");
    seen.record = (await owner("acme/changes?limit=20")).changes.map(function (one) {
      const own = writes(one.at, "UTC").when;
      return Object.assign({ when: writes(one.at, ZONE).when, own: own }, one);
    });
    seen.nothing = await save();
    seen["nothing sent"] = sent.splice(0);
    seen.kept = (await owner("acme/settings")).revision;
    await chosen("Timeline");
    await opened("job=acme&view=timeline&day=2026-03-13");
    seen.day = day();

    await chosen("Settings");
    types("Time zone", "");
    seen.cleared = await save();
    seen.without = (await owner("acme/settings")).settings.zone;
    """

    def test_save_sends_only_what_was_changed(self):
        """With the revision that the page had read, and once for two clicks. A line without a sign
        is no other name."""
        (one,), (more,) = self.seen["one sent"], self.seen["more sent"]
        self.assertEqual(one, {"revision": self.seen["revision"],
                               "settings": {"description": "Stock of the shelves"}})
        self.assertEqual(more, {"revision": self.seen["revision"] + 1, "settings": {
            "zone": f" {NOBODYS_ZONE.lower()} ", "person": "",
            "others": ["Sam", "  S. Example "]}})
        self.assertEqual(self.seen["there"]["settings"], {
            "zone": NOBODYS_ZONE, "description": "Stock of the shelves", "person": "",
            "others": ["Sam", "S. Example"], "style": "", "looks": 20})

    def test_the_fields_have_what_the_server_keeps(self):
        self.assertEqual(self.seen["more"]["fields"], {
            self.ZONE: NOBODYS_ZONE, self.LINE: "Stock of the shelves", self.NAME: "",
            self.OTHERS: "Sam\nS. Example", self.STYLE: "", BOX: False, NAMES: False,
            WEEK: False, SHOWN: True})

    def test_the_button_says_for_two_seconds_that_it_has_saved(self):
        self.assertEqual([(self.seen[name]["buttons"][-1], self.seen[name]["aloud"])
                          for name in ("before", "one", "later")],
                         [("Save", ""), ("Saved", "The settings are saved."), ("Save", "")])
        self.assertEqual(self.seen["one"]["trouble"], [])
        self.assertTrue(self.seen["one"]["changed"][0].endswith(", page: set the description"),
                        "and the change is listed")

    def test_where_nothing_was_changed_save_changes_nothing(self):
        self.assertEqual(self.seen["nothing sent"],
                         [{"revision": self.seen["there"]["revision"], "settings": {}}])
        self.assertEqual((self.seen["kept"], self.seen["nothing"]["buttons"]),
                         (self.seen["there"]["revision"], ["Saved"]))

    def test_the_page_goes_by_the_new_zone_after_it_was_saved(self):
        """At once: the line under the title and the lines of what was changed, among which this
        change stands now, and every other view."""
        self.assertEqual([self.seen[name]["clock"] for name in ("one", "more", "day")],
                         [WITHOUT.format("acme"), BY_THE_JOB, BY_THE_JOB])
        self.assertIn(["jobs", {}], self.seen["asked"])
        record = self.seen["record"]
        self.assertNotEqual(record[0]["when"], record[0]["own"])
        self.assertEqual(self.seen["more"]["changed"], [
            f"{one['when']}, {one['way']}: {changes_cli._said(one)}" for one in record])
        self.assertEqual([one["way"] for one in record], ["page"] * 4 + ["command"] * 2)
        self.assertEqual(self.seen["day"]["stretches"], [[20 * HOUR, HOUR]])

    def test_a_zone_that_is_taken_out_leaves_the_page_on_the_browsers_clock(self):
        view = self.seen["cleared"]
        self.assertEqual((view["trouble"], self.seen["without"], view["clock"]),
                         ([], None, WITHOUT.format("acme")))
        self.assertEqual(view["buttons"], ["Use this browser's zone, UTC", "Saved"])
        self.assertTrue(view["changed"][0].endswith(", page: cleared the time zone"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsNotSavedYet(InSettings, Sized):
    """What was typed and not saved is said to be, there where the person looks: Save is far below
    the first field, and who does not see it takes what they typed for kept."""

    SET = {"person": "Sam Example"}
    WINDOW = (1280, 700)

    STEPS = """
    /* Whether all of an element is within the window, and nothing lies over its middle. */
    function inSight(element) {
      const box = element.getBoundingClientRect();
      const there = document.elementFromPoint((box.left + box.right) / 2,
                                              (box.top + box.bottom) / 2);
      return box.top >= 0 && box.bottom <= window.innerHeight && element.contains(there);
    }
    function row() {
      return { unsaved: settings().unsaved, buttons: settings().buttons,
               button: inSight(button("Save")), top: button("Save").getBoundingClientRect().top };
    }
    function below() {
      return inner(".field").slice(1).map(function (one) {
        return Math.round(one.getBoundingClientRect().top + window.scrollY);
      });
    }
    seen.high = byId("view-settings").getBoundingClientRect().height > window.innerHeight;
    seen.first = row();
    types("Your name", "Sam");
    seen.typed = row();
    types("Your name", "Sam Example");
    seen.back = row();
    const box = field(/*SHOWN*/);
    box.click();
    seen.ticked = row();
    box.click();

    types("Your name", "Sam Sample");
    seen.entered = await enter("Your name");
    seen["entered row"] = row();
    seen.sent = sent.splice(0);
    seen.kept = (await owner("acme/settings")).settings.person;

    types("Time zone", "Nowhere/Town");
    seen.refused = await enter("Time zone");
    seen["trouble there"] = inSight(inner(".trouble").filter(visible)[0]);
    types("Time zone", "");

    /* The keyboard goes through the fields. The first line of each is what is typed in. */
    seen.covered = inner("input, textarea").filter(function (one) {
      window.scrollTo(0, 0);
      document.activeElement.blur();
      one.focus();
      return one.getBoundingClientRect().top + 30 > inner(".saves")[0].getBoundingClientRect().top;
    }).map(function (one) { return one.id; });
    seen.room = [getComputedStyle(document.documentElement).scrollPaddingBottom];
    await chosen("Timeline");
    seen.room.push(getComputedStyle(document.documentElement).scrollPaddingBottom);
    await chosen("Settings");
    window.scrollTo(0, document.documentElement.scrollHeight);
    seen.end = row();
    window.scrollTo(0, 0);

    /* The offer of the browser's zone goes, and what stands below it stays where it is. */
    seen.places = [below()];
    button("Use this").click();
    seen.places.push(below());
    seen.offered = row();
    await enter("Time zone");
    seen.places.push(below());
    await job("globex");
    await command({ zone: "UTC" });
    await job("acme");
    seen.zoned = [below(), inner(".field .quiet").map(function (one) { return one.hidden; })];
    """

    @classmethod
    def given(cls):
        return {"SHOWN": SHOWN}

    NOT_YET = "What you changed is not saved yet."

    def test_it_is_said_while_something_is_not_saved_and_no_longer(self):
        for name, says in (("first", ""), ("typed", self.NOT_YET), ("back", ""),
                           ("ticked", self.NOT_YET), ("entered", ""), ("refused", self.NOT_YET),
                           ("offered", self.NOT_YET)):
            with self.subTest(step=name):
                self.assertEqual(self.seen[name]["unsaved"], says)

    def test_the_button_is_in_sight_from_the_first_field_on(self):
        """The form is higher than the window. At its end the button has its place in it."""
        self.assertTrue(self.seen["high"])
        for name in ("first", "typed", "back", "ticked", "entered row", "end", "offered"):
            with self.subTest(step=name):
                self.assertTrue(self.seen[name]["button"])
        self.assertLess(self.seen["end"]["top"], self.seen["first"]["top"])

    def test_enter_in_a_field_saves(self):
        self.assertEqual([one["settings"] for one in self.seen["sent"]], [{"person": "Sam Sample"}])
        self.assertEqual((self.seen["kept"], self.seen["entered"]["buttons"][-1]),
                         ("Sam Sample", "Saved"))
        self.assertEqual(self.seen["entered row"]["buttons"][-1], "Saved")

    def test_why_it_was_not_saved_stands_in_sight_too(self):
        self.assertEqual(len(self.seen["refused"]["trouble"]), 1)
        self.assertTrue(self.seen["trouble there"])

    def test_the_row_covers_no_field_to_which_the_keyboard_goes(self):
        """The room that the browser keeps for it is that of this view alone."""
        self.assertEqual(self.seen["covered"], [])
        self.assertEqual(self.seen["room"], ["144px", "auto"])

    def test_the_fields_stay_where_they_are_when_the_offer_of_a_zone_goes(self):
        """The next click would land in another field. Where a zone is set from the first, there is
        no offer, and no empty room for one."""
        before, pressed, saved = self.seen["places"]
        self.assertEqual((pressed, saved), (before, before))
        zoned, hidden = self.seen["zoned"]
        self.assertEqual(hidden, [True])
        self.assertLess(zoned[0], before[0] - 40)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsRefused(InSettings):
    """What a person typed is not taken: by the page itself, by the server, or because another tab
    changed the settings in between."""

    SET = {"description": "Stock", "person": "Sam Example", "others": ["Sam"]}
    TYPED = {"six": ["Other names that colleagues use", "A\nB\nC\nD\nE\nF"],
             "twice": ["Other names that colleagues use", "Sam\nSam"],
             "long": ["Description", "x" * 240]}

    STEPS = """
    types("Time zone", "Nowhere/Town");
    types("Your name", "Sam");
    seen.unknown = await save();
    seen.alert = texts(inner("[role=alert]"));
    seen["unknown sent"] = sent.splice(0);
    types("Time zone", "");
    types("Your name", "Sam Example");
    seen.refused = {};
    for (const [name, [label, text]] of Object.entries(/*TYPED*/)) {
      const before = field(label).value;
      types(label, text);
      seen.refused[name] = await save();
      types(label, before);
    }
    seen["refused sent"] = sent.splice(0);
    seen.unchanged = await owner("acme/settings");

    /* Another tab signs in with a ticket of its own and saves three settings. Here something else
       is typed for one of them by then. */
    async function tab(ticket, settings) {
      const json = { "Content-Type": "application/json" };
      function posts(path, headers, body) {
        return real.call(window, path, { method: "POST", headers: Object.assign({}, json, headers),
                                         body: JSON.stringify(body) });
      }
      const key = (await (await posts("/v1/page/session", {}, { ticket: ticket })).json()).key;
      const signed = { Authorization: "Bearer " + key };
      const path = "/v1/owner/jobs/acme/settings";
      const read = await (await real.call(window, path, { headers: signed })).json();
      return (await posts(path, signed, { revision: read.revision, settings: settings })).status;
    }
    types("Description", "Typed here");
    seen.tab = await tab(/*TICKET*/,
      { description: "From the other tab", person: "Sam Sample", zone: "UTC" });
    seen.since = await save();
    seen["since sent"] = sent.splice(0);
    seen.held = await owner("acme/settings");
    seen.again = await save();
    seen["again sent"] = sent.splice(0);

    /* No answer comes: to a save, to the question for the jobs after one, and when the view is
       shown again. */
    const works = window.fetch;
    function silent(word) {
      window.fetch = async function (address, more) {
        if (address.endsWith(word)) {
          throw new TypeError("no answer");
        }
        return works(address, more);
      };
    }
    types("Description", "Typed once more");
    silent("/settings");
    seen.unreachable = await save();
    silent("/jobs");
    seen["no jobs"] = await save();
    silent("");
    await chosen("Timeline");
    await chosen("Settings");
    seen.silent = settings();
    window.fetch = works;
    seen.heard = await save();
    """

    @classmethod
    def given(cls):
        return {"TYPED": cls.TYPED, "TICKET": cls.service.page.ticket()}

    def test_a_zone_that_the_browser_does_not_know_is_refused_before_anything_is_sent(self):
        view = self.seen["unknown"]
        self.assertEqual(view["trouble"], [
            "This browser knows no time zone Nowhere/Town. Names look like UTC or Region/City."])
        self.assertEqual(self.seen["alert"], view["trouble"], "a screen reader reads it at once")
        self.assertEqual(self.seen["unknown sent"], [])
        self.assertEqual((view["fields"][self.ZONE], view["fields"][self.NAME], view["buttons"]),
                         ("Nowhere/Town", "Sam", ["Save"]))

    def test_the_servers_sentence_stands_under_the_button_and_the_fields_keep_what_was_typed(self):
        """Also of a sixth other name and of one that stands there twice, which are sent as they
        were typed."""
        for name, sentence in (
                ("six", "at most 5 other names are kept"),
                ("twice", "Sam is among the other names twice"),
                ("long", "the description has 240 characters, and 200 are the most")):
            view, (label, text) = self.seen["refused"][name], self.TYPED[name]
            with self.subTest(typed=name):
                self.assertEqual(view["trouble"], [f"The server answered: {sentence}."])
                self.assertEqual((view["fields"][label], view["buttons"][-1]), (text, "Save"))
        self.assertEqual([one["settings"] for one in self.seen["refused sent"]],
                         [{"others": list("ABCDEF")}, {"others": ["Sam"] * 2},
                          {"description": "x" * 240}])
        self.assertEqual(self.seen["unchanged"]["settings"],
                         {"zone": None, "style": "", "looks": 20, **self.SET})

    def test_a_save_from_an_older_revision_changes_nothing_and_gives_what_is_there(self):
        """With two tabs. A field in which nothing was typed takes what the other tab saved, and the
        others keep what was typed. The page goes by the zone that was set there, and lists what
        was changed."""
        view = self.seen["since"]
        self.assertEqual((self.seen["tab"], view["trouble"]), (200, [CHANGED_SINCE]))
        self.assertEqual(view["fields"], {self.ZONE: "UTC", self.LINE: "Typed here",
                                          self.NAME: "Sam Sample", self.OTHERS: "Sam",
                                          self.STYLE: "",
                                          BOX: False, NAMES: False, WEEK: False, SHOWN: True})
        self.assertEqual(self.seen["held"]["settings"]["description"], "From the other tab")
        self.assertEqual(view["clock"], "Times are acme's clock (UTC).")
        self.assertTrue(view["changed"][0].endswith(", page: set your name"), view["changed"])

    def test_the_next_press_saves_what_was_typed_over_what_is_there(self):
        self.assertEqual(self.seen["since sent"], [
            {"revision": self.seen["unchanged"]["revision"],
             "settings": {"description": "Typed here"}}])
        self.assertEqual(self.seen["again sent"], [
            {"revision": self.seen["held"]["revision"], "settings": {"description": "Typed here"}}])
        self.assertEqual((self.seen["again"]["trouble"], self.seen["again"]["buttons"]),
                         ([], ["Saved"]))
        self.assertTrue(self.seen["again"]["changed"][0].endswith(", page: set the description"))

    def test_where_no_answer_comes_the_page_says_so_and_the_fields_keep_what_was_typed(self):
        view = self.seen["unreachable"]
        self.assertEqual((view["trouble"], view["fields"][self.LINE], view["buttons"]),
                         ([UNREACHABLE], "Typed once more", ["Save"]))
        self.assertEqual((self.seen["no jobs"]["trouble"], self.seen["no jobs"]["said"],
                          self.seen["no jobs"]["buttons"]), ([], UNREACHABLE, ["Saved"]),
                         "it was saved, and the page does not know the job's zone")
        self.assertEqual((self.seen["silent"]["said"], self.seen["silent"]["fields"][self.LINE]),
                         (UNREACHABLE, "Typed once more"))
        self.assertEqual(self.seen["heard"]["said"], "", "and says no more so once one comes")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsTyped(InSettings):
    """What was typed and not saved."""

    SET = {"description": "Stock", "person": "Sam Example"}

    STEPS = """
    /* Nothing was typed, and the settings are changed elsewhere while another view is shown. */
    await chosen("Timeline");
    await command({ description: "Shelves" });
    await chosen("Settings");
    seen.anew = settings();

    /* Something was. */
    seen.revision = (await owner("acme/settings")).revision;
    types("Description", "Typed for acme");
    await chosen("Timeline");
    await command({ person: "Sam Sample" });
    await chosen("Settings");
    seen.back = settings();
    seen.saved = await save();
    seen.sent = sent.splice(0);

    /* An answer that comes once something was typed does not write over it. */
    await chosen("Timeline");
    await command({ description: "Late" });
    await after(function () {
      links().filter(function (link) { return link.textContent === "Settings"; })[0].click();
      setTimeout(function () { types("Description", "Typed meanwhile"); }, 0);
    });
    seen.meanwhile = settings();

    /* The view is left before the answer to a save has come. */
    hold = true;
    button("Save").click();
    await chosen("Timeline");
    hold = null;
    await chosen("Settings");
    seen.unheard = await save();

    /* An answer that was asked for before a save comes after that one's, while the page still asks
       for the jobs. */
    const comes = {};
    function waits(word) {
      return new Promise(function (go) { comes[word] = go; });
    }
    await chosen("Timeline");
    late = { settings: waits("settings") };
    await chosen("Settings");
    late = { jobs: waits("jobs") };
    types("Description", "Saved since");
    await save();
    comes.settings();
    await sleep(300);
    seen.overtaken = settings();
    late = {};
    comes.jobs();
    await sleep(300);

    /* Something else is typed while a save is on its way. */
    types("Description", "Sent");
    button("Save").click();
    types("Your name", "Typed after it");
    await sleep(500);
    seen.during = settings();
    sent.length = 0;
    await save();
    seen["during sent"] = sent.splice(0);

    /* The clock is another one when the view is shown again, and no answer comes. */
    await chosen("Timeline");
    await command({ zone: ZONE });
    await handed.timeline().renew();
    hold = true;
    await chosen("Settings");
    seen.unanswered = settings();
    hold = null;

    types("Description", "Typed for acme alone");
    await job("globex");
    seen.other = settings();
    await job("acme");
    seen.first = settings();

    types("Description", "Typed before the end");
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    seen.over = await save();
    seen.empty = byId("view-settings").childNodes.length;
    """

    def test_the_settings_are_read_anew_when_the_view_is_shown_again(self):
        self.assertEqual(self.seen["anew"]["fields"][self.LINE], "Shelves")

    def test_what_was_typed_stays_while_another_view_is_shown(self):
        """With the revision that it began from, so a save says what was changed since."""
        back = self.seen["back"]["fields"]
        self.assertEqual((back[self.LINE], back[self.NAME]), ("Typed for acme", "Sam Example"))
        self.assertEqual(self.seen["sent"], [
            {"revision": self.seen["revision"], "settings": {"description": "Typed for acme"}}])
        self.assertEqual(self.seen["saved"]["trouble"], [CHANGED_SINCE])
        self.assertEqual(self.seen["meanwhile"]["fields"][self.LINE], "Typed meanwhile")

    def test_a_view_that_was_left_before_the_answer_saves_again(self):
        self.assertEqual((self.seen["unheard"]["buttons"][-1], self.seen["unheard"]["trouble"]),
                         ("Save", [CHANGED_SINCE]), "it was typed over what a command had set")

    def test_an_answer_that_a_save_has_overtaken_is_dropped(self):
        self.assertEqual(self.seen["overtaken"]["fields"][self.LINE], "Saved since")

    def test_what_is_typed_while_a_save_is_on_its_way_is_saved_with_the_next_one(self):
        fields = self.seen["during"]["fields"]
        self.assertEqual((fields[self.LINE], fields[self.NAME]), ("Sent", "Typed after it"))
        self.assertEqual([one["settings"] for one in self.seen["during sent"]],
                         [{"person": "Typed after it"}])

    def test_no_time_by_the_clock_of_before_stands_under_the_new_sentence(self):
        self.assertEqual((self.seen["unanswered"]["clock"], self.seen["unanswered"]["changed"]),
                         (BY_THE_JOB, []))

    def test_what_was_typed_for_one_job_is_not_there_for_another(self):
        """Nor for the first one when it is chosen again."""
        self.assertEqual(self.seen["other"]["fields"], {
            **dict.fromkeys((self.ZONE, self.LINE, self.NAME, self.OTHERS, self.STYLE), ""),
            BOX: False, NAMES: False, WEEK: False, SHOWN: True})
        self.assertEqual((self.seen["first"]["fields"][self.LINE], self.seen["first"]["trouble"]),
                         ("Sent", []))

    def test_nothing_of_it_stays_when_the_sign_in_has_ended(self):
        self.assertEqual((self.seen["over"]["said"], self.seen["empty"]), (SIGNED_OUT, 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsWithASwitch(InSettings):
    """The setting that is on or off, on the page and saved from it."""

    STEPS = """
    seen.view = settings();
    seen.box = [field(/*WORDS*/).type, byId(field(/*WORDS*/).getAttribute("aria-describedby"))
      .textContent];
    field(/*WORDS*/).click();
    seen.saved = await save();
    seen.sent = sent.splice(0);
    await command({ read_meetings: false });
    await chosen("Timeline");
    await chosen("Settings");
    seen.off = settings();
    """

    @classmethod
    def given(cls):
        return {"WORDS": BOX}

    def test_a_switch_has_a_box_with_its_words_beside_it_and_a_sentence_under_it(self):
        view = self.seen["view"]
        self.assertEqual(view["heads"], ["What your agents may do", "What was changed"])
        self.assertEqual(list(view["fields"].items())[-4:],
                         [(BOX, False), (NAMES, False), (WEEK, False), (SHOWN, True)])
        self.assertEqual(self.seen["box"], ["checkbox", KINDS["read_meetings"].about])

    def test_a_box_that_was_ticked_is_saved_with_the_others(self):
        self.assertEqual([one["settings"] for one in self.seen["sent"]], [{"read_meetings": True}])
        self.assertTrue(self.seen["saved"]["fields"][BOX])
        self.assertTrue(self.seen["saved"]["changed"][0].endswith(f", page: set {READING}: on"))
        self.assertFalse(self.seen["off"]["fields"][BOX])


def without(does, has=None, word="none"):
    """The agent of a job whose daily pass does not come (`agent_state.told`)."""
    return {"has": has, "meetings": {"stands": "unknown", "does": ""},
            "daily": {"stands": word, "does": does, "at": None}}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsOfTheDailyPass(InSettings):
    """What the daily pass is to do is said with what hinders the pass, for as long as it is
    switched on, also before that is saved. What the agent does besides needs no pass."""

    COMES = without("", "hermes", "comes")

    STEPS = """
    /* The lines under a box behind the first one, which says what the setting is. */
    function under(label) {
      return Array.from(field(label).parentNode.querySelectorAll(".hint")).slice(1)
        .filter(visible).map(function (one) { return one.textContent; });
    }
    function all() {
      return /*LABELS*/.map(under);
    }
    seen.off = all();
    field(/*READS*/).click();
    field(/*WEEK*/).click();
    seen.ticked = all();
    seen.command = field(/*READS*/).parentNode.querySelector("code").textContent;
    await save();
    seen.saved = all();
    field(/*NAMES*/).click();
    seen.both = all();
    field(/*READS*/).click();
    field(/*NAMES*/).click();
    seen.unticked = all();
    field(/*READS*/).click();
    field(/*NAMES*/).click();
    seen.again = all();
    await chosen("Timeline");
    await command({ person: "Kim" });
    await chosen("Settings");
    seen.comes = all();
    """

    @classmethod
    def load(cls):
        """The job has no agent until the person has a name, and then one whose pass comes."""
        cls.service.agent = lambda job: cls.COMES if cls.store.job_settings.all(job)["person"] \
            else without("jobos hermes install acme")
        super().load()

    @classmethod
    def given(cls):
        return {"READS": BOX, "NAMES": NAMES, "WEEK": WEEK, "LABELS": [BOX, NAMES, WEEK, SHOWN]}

    def test_a_yes_without_an_agent_is_told_what_is_missing_and_what_changes_that(self):
        but = [("The daily pass is to do that, but no agent has this job. This gives it to your "
                "Hermes agent: jobos hermes install acme")]
        for when, under in (("off", [[]] * 4), ("ticked", [but, [], [], []]),
                            ("saved", [but, [], [], []]), ("both", [but, but, [], []]),
                            ("unticked", [[]] * 4), ("again", [but, but, [], []]),
                            ("comes", [[]] * 4)):
            with self.subTest(when=when):
                self.assertEqual(self.seen[when], under)
        self.assertEqual(self.seen["command"], "jobos hermes install acme")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SettingsOfAPageThatOnlyReads(InSettings):
    """The settings on a page whose sign-in changes nothing, of a job that has some of them and of
    one that has none. An agent has asked for work of the first."""

    READ_ONLY = True
    SET = {"zone": NOBODYS_ZONE, "description": MARKUP, "others": ["Sam", "S. Example"],
           "read_meetings": True}

    @classmethod
    def records(cls):
        super().records()
        cls.asks("acme")

    STEPS = """
    function shown() {
      return { settings: inner("dt").map(function (name) {
                 return [name.textContent, name.nextSibling.innerText,
                         name.nextSibling.nextSibling.textContent];
               }),
               controls: inner("input, textarea, select, button, a, label").length,
               markup: inner("b, i").length, heads: texts(inner("h2")),
               changed: texts(inner(".events li")).length, clock: byId("clock").textContent,
               why: texts(inner(":scope > .hint")) };
    }
    seen.acme = shown();
    await command({ zone: "UTC", others: [] });
    await chosen("Timeline");
    await chosen("Settings");
    seen.anew = shown();
    await job("globex");
    seen.globex = shown();
    seen.sent = sent;
    """

    def test_the_settings_stand_there_as_text_and_there_is_no_control(self):
        """A setting that the job has not is said to be not set."""
        for slug, values in (
                ("acme", [NOBODYS_ZONE, MARKUP, "not set", "Sam\nS. Example", "not set", "20",
                          "on", "off", "off", "on"]),
                ("anew", ["UTC", MARKUP, "not set", "not set", "not set", "20", "on", "off",
                          "off", "on"]),
                ("globex", ["not set"] * 5 + ["off", "off", "off", "on"])):
            seen, looks = self.seen[slug], slug != "globex"
            names = (self.ZONE, self.LINE, self.NAME, self.OTHERS, self.STYLE,
                     *[self.LOOKS] * looks, BOX, NAMES, WEEK, SHOWN)
            with self.subTest(job=slug):
                self.assertEqual([one[:2] for one in seen["settings"]],
                                 [list(one) for one in zip(names, values, strict=True)])
                self.assertEqual([one[2] for one in seen["settings"]],
                                 [kind.about for name, kind in KINDS.items()
                                  if looks or name != "looks"])
                self.assertEqual((seen["controls"], seen["markup"]), (0, 0))
                self.assertEqual(seen["heads"], ["What your agents may do", "What was changed"])
                self.assertEqual(seen["why"], [
                    "This page only reads. To change something here, run jobos server page --open "
                    "on the server's computer."])
        self.assertEqual((self.seen["acme"]["changed"], self.seen["sent"]), (4, []))

    def test_the_line_under_the_title_does_not_lead_to_where_nothing_can_be_set(self):
        self.assertEqual(self.seen["globex"]["clock"],
                         WITHOUT.format("globex").removesuffix(" Set it"))


if __name__ == "__main__":
    unittest.main()
