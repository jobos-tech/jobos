"""The page goes by the clock of the job that is shown, in a headless Chrome.

The browser of these tests is on UTC, and the job's clock is that of the one zone that a test may
name (`NOBODYS_ZONE`), twelve hours behind it. So no time of the job is the same by both, and the
day of a moment often is another one. What a time looks like the browser itself says: the steps have
it write each moment by both zones, in the forms of the page (`WRITES`).

How the clock reckons is held by `tests/test_page_clock_browser.py`, whose stand-in has the browser
show a made-up clock for that zone where the hours of a day are looked at. The page is driven as in
`tests/test_page_views_browser.py`. The steps change settings beside the page with a request of the
test's own, which writes them as a command does.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from dataclasses import replace
from unittest import mock

from jobos.server import app, clock
from tests.clock_case import CASES, NOBODYS_ZONE, Hour, signed
from tests.test_page2_bars import DAY
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BEHIND, MADE_UP
from tests.test_page_views_browser import SIGNED_OUT, Viewed
from tests.test_server_tasks import delivery

HOUR = 3600
AT = DAY + 8 * HOUR + 15 * 60       # 2026-03-14 08:15 UTC, and 20:15 of the day before by the job's
UNKNOWN = "Nowhere/Town"            # a zone that the browser does not know

BY_THE_JOB = f"Times are acme's clock ({NOBODYS_ZONE})."
WITHOUT = "Times are this browser's clock: {} has no time zone yet."
NOT_KNOWN = f"Times are this browser's clock, because it does not know the time zone {UNKNOWN}."

WRITES = """
    /* What the browser writes of a moment by a zone, in the forms of the page. */
    function writes(moment, zone) {
      function by(form) {
        return new Intl.DateTimeFormat(undefined, Object.assign({ timeZone: zone }, form))
          .format(moment * 1000);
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
    (`handed`), and steps that can change settings beside the page (`command`)."""

    SET = {}

    BEGIN = WRITES + """
    const ZONE = /*ZONE*/;
    /* The requests of the page: the last word of each address, with what it asks for. */
    const asked = [];
    let hold = null;
    window.fetch = function (address, more) {
      const url = new URL(address, location.href);
      asked.push([url.pathname.split("/").pop(), Object.fromEntries(url.searchParams)]);
      return hold ? new Promise(function () { }) : real.call(window, address, more);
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
        if name in ("timeline.js", "tasks.js"):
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
    /* An address without a day leads to today. */
    function today() {
      return new Date(Date.now() - /*BEHIND*/ * 1000).toISOString().slice(0, 10);
    }
    seen.today = [today()];
    await job("globex");
    await opened("job=acme");
    seen.today = seen.today.concat(today(), byId("day").value);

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
        """The hours under the bars and the meetings, the moment that is chosen in words, for a
        screen reader and under the picture, the lines of a transcript, and in the view of the tasks
        the messages, the drafts and what the readers reported."""
        day, chosen, tasks = (self.seen[name] for name in ("day", "chosen", "tasks"))
        self.assertEqual(day["hours"], [self.writes(f"hour {number}", "hour")
                                        for number in range(24)])
        self.assertEqual(day["meetings"], [f"{self.writes('begins', 'minute')} to "
                                           f"{self.writes('ends', 'minute')}"])
        moment = self.writes("begins", "time")
        self.assertEqual((chosen["moment"], self.seen["value"], self.seen["picture"]),
                         (f"laptop, {moment}", moment, f"The screen of laptop at {moment}"))
        self.assertEqual(chosen["turns"], [self.writes("turn", "time")])
        for found, name in ((tasks["by"][0], "sent"), (tasks["by"][1], "drafted"),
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
                         [["timeline", {"start": str(begins), "end": str(ends)}],
                          ["meetings", {"start": str(begins - 12 * HOUR), "end": str(ends)}]])
        self.assertEqual(day["stretches"], [[20 * HOUR, HOUR]])
        self.assertEqual(self.seen["moments"], ["2026-03-13", "2026-03-14"])
        before, after, shown = self.seen["today"]
        self.assertIn(shown, (before, after))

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


def within_an_hour():
    """The clock that is put forward at 2:00, put forward at 2:45 of the next day instead. That day
    has three quarters of the hour from 2:00 on, and one quarter of the hour from 3:00 on."""
    (case,) = (one for one in CASES if one.name == "forward at 2:00")
    begins, ends = case.begins + 24 * HOUR, case.ends + 24 * HOUR
    change = case.change + 24 * HOUR + 45 * 60
    return replace(case, name="forward at 2:45", change=change, day="2026-03-30", begins=begins,
                   ends=ends, hours=(
        *(Hour(begins + number * HOUR, number, False) for number in range(3)),
        Hour(change, 3, False),
        *(Hour(change + 15 * 60 + number * HOUR, number + 4, False) for number in range(20))))


def the_day_before():
    """The day that ends when the clock is put forward from 23:30 to 0:30: its last hour is half of
    one."""
    (case,) = (one for one in CASES if one.name == "forward from 23:30 to 0:30")
    begins = case.begins - 23 * HOUR - 30 * 60
    return replace(case, name="the day before", day="2026-05-08", begins=begins, ends=case.begins,
                   hours=tuple(Hour(begins + number * HOUR, number, False) for number in range(24)))


DAYS = (*CASES, within_an_hour(), the_day_before())


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Hours(Settled):
    """The hours under the bars on the day of each made-up clock and on two more of theirs. On each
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
        Two hours that the clock shows alike have their offsets behind them."""
        self.assertEqual({len(case.hours) for case in DAYS}, {23, 24, 25})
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
        within an hour."""
        for case in DAYS:
            seen = self.seen[case.name]
            left, right, *_ = seen["bar"]
            with self.subTest(case=case.name):
                for one, hour in zip(case.hours, seen["hours"], strict=True):
                    part = (one.start - case.begins) / (case.ends - case.begins)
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


if __name__ == "__main__":
    unittest.main()
