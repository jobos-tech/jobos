"""The last twelve hours on the server's page, in a headless Chrome: what an address without a day
shows, how a person goes from there to a day and back, and how what is recorded meanwhile comes in.

The steps set the clock of the browser, and the server of the tests has the same one. The browser is
on UTC, and the job's clock is twelve hours behind it where a test does not make up another
(`tests/test_page_settings_browser.py`, whose way of driving the page this module uses). So midnight
of the job is noon of the browser, and a page that went by the clock of the browser would show other
hours. A recording comes in while the page is open through a request of the test's own, which writes
it as a computer's does.

Where the last hours begin and end by a clock that is changed is held to the second by
`tests/test_page_clock_browser.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest
from pathlib import Path

from jobos import ring
from tests.clock_case import NOBODYS_ZONE, signed
from tests.test_page2_bars import DAY
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, CASE, MADE_UP, OVER
from tests.test_page_settings_browser import HOUR, Settled
from tests.test_page_sound_browser import HOW
from tests.test_page_tasks_browser import UNREACHABLE

NOTHING = "Nothing was recorded for this job in the last 12 hours."
UNCHOSEN = "No moment is chosen."
SOON = "What is recorded now shows here within about ten minutes."


class Lately(Settled):
    """A page that is opened at the moment `NOW`. It is half past midnight of the 14th by the clock
    of the job. The computer recorded from 20:00 to 21:00 of the evening before and had a meeting
    from 20:10 to 20:30."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme"
    NOW = DAY + 12 * HOUR + 30 * 60

    BEGIN = Settled.BEGIN + """
    /* The clock of the browser: the moment that `now` got last, and the time that has passed. */
    let stood = 0;
    let since = 0;
    function now(moment) {
      stood = moment * 1000;
      since = performance.now();
    }
    Date.now = function () { return stood + performance.now() - since; };
    now(/*NOW*/);
    /* Have a computer record from one time of the 14th to another, both by UTC. */
    async function record(first, after, key, job) {
      const answer = await real.call(window, "/v1/owner/recorded", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ key: key || "laptop", first: first, after: after,
                               job: job || "acme" })
      });
      if (!answer.ok) {
        throw new Error("the recording was refused: " + await answer.text());
      }
    }
    function shows(element) {
      return element.getClientRects().length > 0;
    }
    /* What stands in the view, with what the last hours have beside a day. */
    function view() {
      const line = document.querySelector("#bars .now");
      return Object.assign(day(), {
        tab: document.title, said: byId("said").textContent, met: byId("met").textContent,
        soon: shows(byId("soon")) ? byId("soon").textContent : null,
        under: byId("under").textContent,
        hours: Array.from(document.querySelectorAll("#bars .hours li")).map(function (hour) {
          return hour.firstChild.textContent;
        }),
        dates: Array.from(document.querySelectorAll("#bars .hours li")).map(function (hour) {
          const date = hour.querySelector("time");
          return date && [date.dateTime, date.textContent];
        }),
        arrows: ["earlier", "later"].map(function (name) {
          return byId(name).getAttribute("aria-label");
        }),
        bar: document.querySelector(".bar") &&
          document.querySelector(".bar").getAttribute("aria-label"),
        now: line && line.getAttribute("visibility") === "visible"
          ? Number(line.getAttribute("x1")) : null
      });
    }
    /* What the page asked for since the last call, of that which a view asks for by itself, but for
       the six pictures of a stretch, each of which is 320 pixels wide. */
    function questions() {
      return asked.splice(0).filter(function (one) {
        return ["timeline", "meetings", "frame"].indexOf(one[0]) >= 0 && one[1].width !== "320";
      });
    }
    /* Press a button of the row above the bars, and say what stands there then. */
    async function pressed(name) {
      await after(function () { byId(name).click(); });
      return view();
    }
    async function led(address) {
      await opened(address);
      return view();
    }
    /* The page asks once a minute. */
    async function minute() {
      await sleep(60000);
      return view();
    }
    """

    @classmethod
    def commanded(cls, handler, method, path, query):
        """The requests of `command` and of `record` in the steps."""
        if path == "/v1/owner/recorded":
            cls.recorded(**handler._json())
            return 200, {}
        return super().commanded(handler, method, path, query)

    @classmethod
    def load(cls):
        cls.service.clock = lambda: cls.NOW
        super().load()

    @classmethod
    def steps(cls):
        return super().steps().replace("/*NOW*/", str(cls.NOW))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class HalfPastMidnight(Lately):
    STEPS = """
    /* The question of the minute is asked when the view comes into sight. Here its answer comes
       after that of the bars. */
    let answer = null;
    late.tasks = new Promise(function (resolve) { answer = resolve; });
    await begun();
    await sleep(500);
    answer();
    await sleep(500);
    seen.first = view();
    seen.asked = asked.splice(0);
    seen.below = byId("soon").getBoundingClientRect().top >=
      document.querySelector("#bars .hours").getBoundingClientRect().bottom;
    const range = (await import("/page/timeline.js")).range;
    seen.range = [range()];

    seen.before = await pressed("earlier");
    seen.range.push(range());
    seen.back = await pressed("last");
    seen.today = await pressed("later");
    seen.tomorrow = await pressed("later");
    seen.yesterday = [await pressed("earlier"), await pressed("earlier")][1];
    await pressed("last");
    byId("day").value = "2026-03-12";
    await after(function () { byId("day").dispatchEvent(new Event("change")); });
    seen.typed = view();

    /* From one job to another, and to the view beside and back. */
    await pressed("last");
    await job("globex");
    seen.other = view();
    await job("acme");
    await chosen("Tasks");
    asked.length = 0;
    late.tasks = new Promise(function (resolve) { answer = resolve; });
    await chosen("Timeline");
    answer();
    await sleep(500);
    seen.again = view();
    seen["asked again"] = questions();

    seen.writes = {};
    Object.entries(/*MOMENTS*/).forEach(function (one) {
      seen.writes[one[0]] = writes(one[1], ZONE);
    });
    seen.date = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short",
      day: "numeric", timeZone: "UTC" }).format(Date.parse("2026-03-14"));
    """

    BEGINS, ENDS = DAY, DAY + 13 * HOUR     # 12:00 to 1:00 by the clock of the job

    @classmethod
    def given(cls):
        return {"MOMENTS": {"begins": DAY + 8 * HOUR + 600, "ends": DAY + 8 * HOUR + 1800,
                            **{f"hour {number}": DAY + number * HOUR for number in range(13)}}}

    def test_half_past_midnight_shows_the_call_of_the_evening(self):
        """An address without a day leads to the last hours. The range ends with the hour that runs
        by the clock of the job, and the evening before is in it."""
        first = self.seen["first"]
        self.assertEqual((first["title"], first["tab"], first["field"], first["said"]),
                         ("Acme Ltd, Last 12 hours", "JobOS: Acme Ltd, Last 12 hours", "", ""))
        self.assertEqual(first["stretches"], [[8 * HOUR, HOUR]])
        writes = self.seen["writes"]
        self.assertEqual(first["meetings"],
                         [f"{writes['begins']['minute']} to {writes['ends']['minute']}"])
        self.assertEqual(first["bar"], "The last 12 hours of laptop")
        self.assertEqual(first["words"], {"job": "acme", "view": "timeline"})

    def test_midnight_is_a_mark_within_the_range_and_has_its_date_under_it(self):
        first = self.seen["first"]
        self.assertEqual(first["hours"],
                         [self.seen["writes"][f"hour {number}"]["hour"] for number in range(13)])
        self.assertEqual(first["dates"], [None] * 12 + [["2026-03-14", self.seen["date"]]])
        self.assertEqual(self.seen["before"]["dates"], [None] * 24, "a day that is chosen has none")

    def test_the_server_is_asked_for_the_range_once(self):
        """Also when the view comes into sight again. The question of the minute, which the page
        asks at the same time, is no reason to ask for the bars a second time."""
        wanted = [["meetings", {"start": str(self.BEGINS - 12 * HOUR), "end": str(self.ENDS),
                                "open": "1"}],
                  ["timeline", {"start": str(self.BEGINS), "end": str(self.ENDS), "sound": "1"}]]
        for name in ("asked", "asked again"):
            with self.subTest(name=name):
                self.assertEqual(sorted(one for one in self.seen[name]
                                        if one[0] in ("timeline", "meetings")), wanted)

    def test_the_day_before_and_today_are_reached_from_the_last_hours(self):
        """By the clock of the job. From a day the arrows lead to the days beside it, as before."""
        for name, day in (("before", "2026-03-13"), ("today", "2026-03-14"),
                          ("tomorrow", "2026-03-15"), ("yesterday", "2026-03-13"),
                          ("typed", "2026-03-12")):
            with self.subTest(step=name):
                seen = self.seen[name]
                self.assertEqual((seen["field"], seen["words"]),
                                 (day, {"job": "acme", "view": "timeline", "day": day}))
                self.assertEqual(seen["tab"], f"JobOS: Acme Ltd, {day}")
        self.assertEqual(self.seen["before"]["title"], "Acme Ltd, Friday, March 13, 2026")
        self.assertEqual(self.seen["before"]["bar"], "The day of laptop")
        self.assertEqual(self.seen["back"], self.seen["first"])
        self.assertEqual([self.seen[name]["arrows"] for name in ("first", "before", "back")],
                         [["The day before", "Today"], ["The day before", "The day after"],
                          ["The day before", "Today"]])

    def test_the_last_hours_and_today_say_that_a_recording_takes_some_minutes(self):
        """What is recorded now belongs to both. An earlier day has nothing of it."""
        self.assertTrue(self.seen["below"], "it stands under the bars")
        self.assertEqual([self.seen[name]["soon"] for name in ("first", "before", "today", "back")],
                         [SOON, None, SOON, SOON])

    def test_the_last_hours_stay_with_another_job_and_through_a_change_of_view(self):
        other = self.seen["other"]
        self.assertEqual((other["title"], other["words"], other["met"]),
                         ("globex, Last 12 hours", {"job": "globex", "view": "timeline"},
                          "No meeting was found in the last 12 hours."))
        self.assertEqual(self.seen["again"], self.seen["first"])
        self.assertEqual((self.seen["typed"]["met"], self.seen["typed"]["said"]),
                         ("No meeting was found on this day.",
                          "Nothing was recorded for this job on this day."))

    def test_the_view_gives_the_stretch_that_it_shows(self):
        """What is built on this view calls `range`."""
        self.assertEqual(self.seen["range"], [
            {"first": self.BEGINS, "last": self.ENDS},
            {"first": DAY - 12 * HOUR, "last": DAY + 12 * HOUR}])


# What the page shows once a range is opened, with what it asked for on the way of the recordings
# themselves and by how many steps the way back of the browser has grown.
OPENS = """
    const steps = history.length;
    function opens() {
      return Object.assign(view(), {
        asked: asked.splice(0).filter(function (one) {
          return ["pieces", "frame", "play"].indexOf(one[0]) >= 0 && one[1].width !== "320";
        }).map(function (one) { return [one[0], one[1].client, Number(one[1].at) || null]; }),
        marks: Array.from(document.querySelectorAll("#bars .row")).filter(function (row) {
          return row.querySelector(".now").getAttribute("visibility") === "visible";
        }).map(function (row) {
          return [row.querySelector(".computer").textContent.split(" ")[0],
                  Number(row.querySelector(".bar").getAttribute("aria-valuenow"))];
        }),
        picture: !byId("picture").hidden, player: !byId("player").hidden,
        says: byId("trouble").textContent, steps: history.length - steps
      });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Opens(Lately):
    """A page whose address names no moment. The studio recorded last, from 9:30 to 9:35, and its
    picture ended three seconds before its sound. The laptop recorded two days before as well, and
    its last file was closed as long after its last picture as a client lets it be
    (`uploader.recording_end`). Of what it recorded from 10:00 to 10:05 only the sound has come so
    far, as of the day three days before. The desk had a meeting and has no recording."""

    MOMENT = DAY + 9 * HOUR + 34 * 60 + 56
    SOUNDS = DAY + 10 * HOUR, DAY - 72 * HOUR
    BUDGET = 600_000

    STEPS = OPENS + """
    await begun();
    await sleep(1000);
    seen.last = opens();
    const kept = location.hash.slice(1);
    await pressed("earlier");
    seen.day = opens();
    await pressed("earlier");
    seen.before = opens();
    await pressed("earlier");
    seen.none = opens();
    await pressed("earlier");
    seen.sound = opens();
    await pressed("last");
    seen.back = opens();

    /* New recordings come in. */
    await record("12:20", "12:25");
    await minute();
    seen.grown = opens();

    /* The person chooses the moment that is there already, by a key and by an address. */
    document.querySelectorAll("#bars .bar")[2].dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(600);
    seen.key = opens();
    async function anew(address) {
      await opened("job=acme&view=tasks");
      asked.length = 0;
      await opened(address);
      return opens();
    }
    await anew("job=acme&view=timeline&day=2026-03-13");
    await opened("job=acme&view=timeline&day=2026-03-13&client=" + WHO.studio + "&at=/*MOMENT*/");
    seen.address = opens();

    /* An address that names a stretch, or a moment of a computer that has no bar. */
    seen.stretch = await anew("job=acme&view=timeline&from=/*FROM*/&to=/*TO*/&clients=" +
      WHO.laptop);
    seen.nobody = await anew("job=acme&view=timeline&client=c_0&at=/*FROM*/");
    await minute();
    await record("12:25", "12:30");
    await minute();
    seen["nobody, later"] = opens();

    /* The address of the first page, on the next day. */
    now(/*NOW*/ + 24 * 3600);
    seen.next = await anew(kept);
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("studio", "studio", "0e0000")
        begin = DAY + 9 * HOUR + 30 * 60
        for track, ended in (("v", cls.MOMENT + 1), ("a", cls.MOMENT + 4)):
            name = ring.segment_name(track, begin)
            cls.store.record_segment(cls.who["studio"], "acme", name, track, begin, 1000,
                                     "0" * 64, ended=ended)
        cls.store.note_sound(cls.who["studio"], "acme", ring.segment_name("a", begin), begin,
                             "0" * 64, {"far": 0, "near": 0, "seconds": 300})
        for begin in cls.SOUNDS:
            name = ring.segment_name("a", begin)
            cls.store.record_segment(cls.who["laptop"], "acme", name, "a", begin, 1000, "0" * 64,
                                     ended=begin + 300)
            cls.store.note_sound(cls.who["laptop"], "acme", name, begin, "0" * 64,
                                 {"far": 0, "near": 0, "seconds": 300})
        cls.recorded("laptop", "00:00", "00:10", day=-1)
        cls.paired("desk", "desk", "0d0000")
        cls.met("desk", "9:00", "9:20", "Good evening.")

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        if Path(path).name == ring.segment_name("v", DAY - 24 * HOUR + 300) \
                and offset >= 300 - ring.LATE_SECONDS:
            return b""
        return super().cut(path, offset, width, ffmpeg)

    @classmethod
    def given(cls):
        return {"FROM": DAY + 8 * HOUR, "TO": DAY + 8 * HOUR + 600, "MOMENT": cls.MOMENT}

    def chooses(self, seen, key, moment, *before):
        """That this moment of a computer is chosen, with its picture, which was asked for once,
        after these moments which have none. The address does not name it."""
        self.assertEqual(seen["marks"], [[key, moment]])
        self.assertTrue(seen["moment"].startswith(f"{key}, "))
        self.assertEqual((seen["picture"], seen["player"], seen["says"]), (True, False, ""))
        self.assertEqual(seen["asked"], [["pieces", self.who[key], None]] + [
            ["frame", self.who[key], one] for one in (*before, moment)])
        self.assertEqual(set(seen["words"]) - {"day"}, {"job", "view"})

    def test_the_page_opens_with_the_newest_moment_that_has_a_picture(self):
        """On the bar of the computer that recorded it. A recording of which only the sound has come
        is passed over. Nothing plays. The line under the bars goes on saying how a moment is
        chosen."""
        for name in ("last", "back"):
            with self.subTest(step=name):
                self.chooses(self.seen[name], "studio", self.MOMENT)
                self.assertEqual(self.seen[name]["title"], "Acme Ltd, Last 12 hours")
                self.assertEqual(self.seen[name]["under"], HOW)

    def test_a_day_opens_with_its_own_newest_moment(self):
        self.chooses(self.seen["day"], "studio", self.MOMENT)
        last = DAY - 24 * HOUR + 599
        self.chooses(self.seen["before"], "laptop", last - ring.LATE_SECONDS,
                     *(last - back for back in range(ring.LATE_SECONDS)))
        self.assertEqual([self.seen[name]["field"] for name in ("day", "before")],
                         ["2026-03-13", "2026-03-12"])

    def test_where_nothing_has_a_picture_the_page_says_why(self):
        seen, last = self.seen["sound"], self.SOUNDS[1] + 299
        self.assertEqual((seen["field"], seen["marks"], seen["picture"]),
                         ("2026-03-10", [["laptop", last]], False))
        self.assertEqual(seen["asked"], [["pieces", self.who["laptop"], None],
                                         ["frame", self.who["laptop"], last]])
        self.assertTrue(seen["says"])

    def test_a_range_without_a_recording_says_so_and_no_more(self):
        seen = self.seen["none"]
        self.assertTrue(seen["said"].startswith("Nothing was recorded for this job on this day."))
        self.assertEqual((seen["moment"], seen["asked"], seen["picture"], seen["says"]),
                         (UNCHOSEN, [], False, ""))

    def test_the_way_back_of_the_browser_has_no_step_for_it(self):
        self.assertEqual({self.seen[name]["steps"] for name in ("last", "day", "before", "none",
                                                               "back")}, {0})

    def test_what_comes_in_moves_no_moment_that_is_chosen(self):
        grown, back = self.seen["grown"], self.seen["back"]
        self.assertEqual(len(grown["stretches"]), len(back["stretches"]) + 1)
        for name in ("moment", "marks", "words", "picture"):
            self.assertEqual(grown[name], back[name])
        self.assertEqual(grown["asked"], [])

    def test_the_address_names_the_moment_once_a_person_has_chosen_it(self):
        """Also where it is the one that the page chose by itself, and an address that names that
        one keeps it."""
        for name in ("key", "address"):
            with self.subTest(by=name):
                seen = self.seen[name]
                self.assertEqual((seen["words"].get("client"), seen["words"].get("at")),
                                 (self.who["studio"], str(self.MOMENT)))
                self.assertEqual(seen["marks"], [["studio", self.MOMENT]])
                self.assertNotEqual(seen["under"], HOW)

    def test_what_an_address_names_goes_before_it(self):
        """Also when a recording comes in later."""
        for name in ("stretch", "nobody", "nobody, later"):
            with self.subTest(names=name):
                seen = self.seen[name]
                self.assertEqual((seen["moment"], seen["asked"], seen["picture"]),
                                 (UNCHOSEN, [], False))

    def test_the_same_address_shows_the_last_hours_of_the_next_day(self):
        """As it does in a tab that is loaded anew the next morning. The laptop's new recording
        is in them no more."""
        seen = self.seen["next"]
        self.assertEqual((seen["title"], seen["field"], seen["stretches"]),
                         ("Acme Ltd, Last 12 hours", "", []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OpensElsewhere(Lately):
    """A page that opens with the tasks, and goes to the timeline then."""

    START = "job=acme&view=tasks"

    STEPS = OPENS + """
    await begun();
    await sleep(1000);
    seen.tasks = opens();

    /* The person goes back while the timeline still waits for what was recorded. */
    const through = window.fetch;
    let give = null;
    window.fetch = async function (address, more) {
      const answer = await through.call(window, address, more);
      if (String(address).includes("/timeline?")) {
        await new Promise(function (resolve) { give = resolve; });
      }
      return answer;
    };
    const links = Array.from(document.querySelectorAll("#views a"));
    links.find(function (link) { return link.textContent === "Timeline"; }).click();
    await until("the question for the recordings", function () { return give; });
    await chosen("Tasks");
    window.fetch = through;
    give();
    await sleep(500);
    seen.left = opens();

    await chosen("Timeline");
    seen.timeline = opens();
    """

    def test_no_picture_is_asked_for_beside_another_view(self):
        """Also where the person was in the timeline and has left it before the server answered."""
        for name in ("tasks", "left"):
            with self.subTest(step=name):
                seen = self.seen[name]
                self.assertEqual((seen["asked"], seen["words"]),
                                 ([], {"job": "acme", "view": "tasks"}))

    def test_the_timeline_chooses_its_moment_when_it_is_shown(self):
        seen = self.seen["timeline"]
        self.assertEqual([kind for kind, *_ in seen["asked"]], ["pieces", "frame"])
        self.assertEqual(seen["marks"], [["laptop", DAY + 9 * HOUR - 1]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Today(Lately):
    """The browser is on the 15th already, and the job is not."""

    NOW = DAY + 30 * HOUR

    STEPS = """
    await begun();
    await sleep(500);
    seen.days = [(await pressed("later")).field];
    await pressed("last");
    seen.days.push((await pressed("earlier")).field);
    """

    def test_today_is_that_of_the_job(self):
        self.assertEqual(self.seen["days"], ["2026-03-14", "2026-03-13"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Addresses(Lately):
    """An address that names a moment, with a day and without one."""

    STEPS = """
    await begun();
    await sleep(500);
    for (const [name, words] of Object.entries(/*WORDS*/)) {
      await opened("job=acme&view=tasks");
      seen[name] = await led("job=acme&view=timeline" + words.replace("CLIENT", WHO.laptop));
    }
    /* The bar of the last hours stays the same element where only another moment is named. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*FIRST*/");
    const bar = document.querySelector(".bar");
    seen.moved = await led("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*SECOND*/");
    seen.kept = document.querySelector(".bar") === bar;
    """

    BEGINS, ENDS = HalfPastMidnight.BEGINS, HalfPastMidnight.ENDS
    AT = DAY + 8 * HOUR + 15 * 60       # 20:15 of the 13th by the clock of the job
    SECOND = AT + 60

    # What the address says beside the job and the view, and the day that is shown for it: none for
    # the last hours.
    SAYS = {
        "nothing": ("", None),
        "a day that is none": ("&day=2026-02-30", None),
        "a moment of the last hours": (f"&client=CLIENT&at={AT}", None),
        "their first moment": (f"&client=CLIENT&at={BEGINS}", None),
        "the moment before them": (f"&client=CLIENT&at={BEGINS - 1}", "2026-03-13"),
        "their last moment": (f"&client=CLIENT&at={ENDS - 1}.999", None),
        "the moment behind them": (f"&client=CLIENT&at={ENDS}", "2026-03-14"),
        "a moment and its day": (f"&day=2026-03-13&client=CLIENT&at={AT}", "2026-03-13"),
        "a moment and another day": (f"&day=2026-03-20&client=CLIENT&at={AT}", "2026-03-13"),
        "a moment and a day that is none": (f"&day=2026-02-30&client=CLIENT&at={AT}", None),
        "a moment two days before": (f"&client=CLIENT&at={AT - 48 * HOUR}", "2026-03-11")}

    @classmethod
    def given(cls):
        return {"WORDS": {name: words for name, (words, _) in cls.SAYS.items()},
                "FIRST": cls.AT, "SECOND": cls.SECOND}

    def test_a_moment_of_the_last_hours_is_shown_in_them_where_the_address_has_no_day(self):
        """Any other moment is shown on the day on which it lies, whatever day stands beside it."""
        for name, (_, day) in self.SAYS.items():
            with self.subTest(address=name):
                seen = self.seen[name]
                self.assertEqual((seen["field"] or None, seen["words"].get("day")), (day, day))
                self.assertEqual(seen["title"] == "Acme Ltd, Last 12 hours", day is None)

    def test_the_moment_is_chosen_and_stays_in_the_address(self):
        for name, mark in (("a moment of the last hours", self.AT - self.BEGINS),
                           ("a moment and its day", self.AT - self.BEGINS + 12 * HOUR)):
            with self.subTest(address=name):
                self.assertEqual(self.seen[name]["now"], mark)
                self.assertEqual((self.seen[name]["words"]["client"],
                                  self.seen[name]["words"]["at"]),
                                 (self.who["laptop"], str(self.AT)))

    def test_another_moment_of_the_last_hours_draws_nothing_anew(self):
        self.assertTrue(self.seen["kept"])
        self.assertEqual(self.seen["moved"]["now"], self.SECOND - self.BEGINS)
        self.assertNotIn("day", self.seen["moved"]["words"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ComesIn(Lately):
    """A computer records on while the page is open with a moment chosen on it. The hour ends in the
    fourth minute."""

    NOW = DAY + 12 * HOUR + 56 * 60 + 30
    BUDGET = 900_000

    STEPS = """
    await begun();
    await sleep(500);
    await after(function () { document.querySelector("#meetings button").click(); });
    seen.chosen = view();
    const bar = document.querySelector(".bar");
    const picture = byId("picture").src;
    bar.focus({ preventScroll: true });
    scrollTo(0, document.body.scrollHeight);
    const down = scrollY;
    asked.length = 0;
    seen.same = await minute();
    seen["asked at the same"] = questions();
    seen.still = document.querySelector(".bar") === bar;

    /* The pointer stands on the bar when it is drawn anew. */
    bar.dispatchEvent(new PointerEvent("pointermove", { bubbles: true,
      clientX: bar.getBoundingClientRect().left + 5 }));
    seen.pointed = byId("under").textContent;
    await record("12:50", "12:55");
    asked.length = 0;
    seen.grown = await minute();
    seen["asked at the grown"] = questions();
    const other = document.querySelector(".bar");
    seen.place = [other !== bar, document.activeElement === other, scrollY - down, down > 0];
    seen.picture = byId("picture").src === picture && !byId("picture").hidden;

    /* The place on the meeting in the list, and one on nothing that is drawn anew. */
    const listed = document.querySelector("#meetings button");
    listed.focus({ preventScroll: true });
    await record("12:55", "12:57");
    await minute();
    seen.listed = [document.activeElement === document.querySelector("#meetings button"),
                   document.activeElement !== listed];
    byId("later").focus();
    seen.hour = await minute();
    seen["asked in the next hour"] = questions().slice(-2);
    seen.arrow = document.activeElement.id;

    /* The moment is left of the range now. Its picture stays, and the keys of a bar go on. */
    now(/*NOW*/ + 9 * 3600);
    seen.left = await minute();
    document.querySelector(".bar").dispatchEvent(new KeyboardEvent("keydown",
      { key: "ArrowRight", bubbles: true, cancelable: true }));
    await sleep(500);
    seen.right = view();
    document.querySelector(".bar").dispatchEvent(new KeyboardEvent("keydown",
      { key: "ArrowLeft", bubbles: true, cancelable: true }));
    await sleep(500);
    seen["and back"] = view();
    """

    MOMENT = DAY + 8 * HOUR + 10 * 60       # the first of the meeting

    def moment(self, name):
        """What the page says of the chosen moment, with the transcript that belongs to it."""
        seen = self.seen[name]
        return seen["moment"], seen["turns"], seen["words"]

    def test_a_new_recording_comes_into_the_last_hours_and_the_moment_stays(self):
        """With its picture, which is not asked for again, its transcript and its address."""
        chosen, grown = self.seen["chosen"], self.seen["grown"]
        self.assertEqual((chosen["now"], chosen["words"]["at"]),
                         (8 * HOUR + 10 * 60, str(self.MOMENT)))
        self.assertEqual(len(chosen["turns"]), 1)
        self.assertEqual(chosen["stretches"], [[8 * HOUR, HOUR]])
        self.assertEqual(grown["stretches"],
                         [[8 * HOUR, HOUR], [12 * HOUR + 50 * 60, 5 * 60]])
        self.assertEqual((self.moment("grown"), grown["now"], grown["under"]),
                         (self.moment("chosen"), chosen["now"], chosen["under"]))
        self.assertIn("no recording", self.seen["pointed"])
        self.assertTrue(self.seen["picture"])
        self.assertEqual([name for name, _ in self.seen["asked at the grown"]],
                         ["timeline", "meetings"])

    def test_the_bars_are_drawn_anew_only_where_the_answer_differs(self):
        self.assertEqual([name for name, _ in self.seen["asked at the same"]],
                         ["timeline", "meetings"])
        self.assertEqual((self.seen["same"], self.seen["still"]), (self.seen["chosen"], True))

    def test_the_keyboards_place_stays_and_the_page_does_not_move(self):
        """On a bar, on a meeting of the list, and on a button that is not drawn anew."""
        self.assertEqual(self.seen["place"], [True, True, 0, True])
        self.assertEqual(self.seen["listed"], [True, True])
        self.assertEqual(self.seen["arrow"], "later")

    def test_the_range_goes_on_with_the_hour(self):
        """Also where nothing else has changed."""
        first, last = DAY + HOUR, DAY + 14 * HOUR
        self.assertEqual(self.seen["asked in the next hour"], [
            ["timeline", {"start": str(first), "end": str(last), "sound": "1"}],
            ["meetings", {"start": str(first - 12 * HOUR), "end": str(last), "open": "1"}]])
        hour = self.seen["hour"]
        self.assertEqual((len(hour["hours"]), hour["hours"][:12]),
                         (13, self.seen["chosen"]["hours"][1:]))
        self.assertEqual((hour["stretches"][0], hour["now"]),
                         ([7 * HOUR, HOUR], self.MOMENT - first))
        self.assertEqual(self.moment("hour"), self.moment("chosen"))

    def test_a_moment_that_has_left_the_range_stays_chosen_and_is_on_no_bar(self):
        """A key on a bar leads from it into the range. The range begins where the recording of the
        evening ended."""
        begins = DAY + 9 * HOUR
        self.assertEqual((self.seen["left"]["now"], self.moment("left")[:1]),
                         (None, self.moment("chosen")[:1]))
        self.assertEqual(self.seen["left"]["under"], HOW)
        self.assertEqual(self.seen["left"]["words"], self.seen["chosen"]["words"])
        first = DAY + 12 * HOUR + 50 * 60 - begins
        self.assertEqual(self.seen["left"]["stretches"], [[first, 7 * 60]])
        self.assertEqual(self.seen["right"]["now"], first)
        self.assertEqual(self.seen["and back"]["now"], self.seen["right"]["now"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoRecording(Lately):
    """Two days later. The other job never had a recording."""

    NOW = DAY + 60 * HOUR + 30 * 60
    BUDGET = 300_000

    STEPS = """
    await begun();
    await sleep(500);
    seen.nothing = view();
    const link = byId("said").querySelector("a");
    seen.link = [link.textContent, link.getAttribute("href")];
    link.focus();
    await minute();
    seen.kept = byId("said").querySelector("a") === link && document.activeElement === link;
    await after(function () { link.click(); });
    seen.led = [view(), document.activeElement.id];
    await after(function () { history.back(); });
    seen.back = view();
    await job("globex");
    seen.never = view();
    byId("last").focus();
    await record("60:10", "60:15", "globex", "globex");
    seen.comes = await minute();
    seen.place = document.activeElement.id;
    seen.newest = writes(/*NOW*/ - 15 * 60 - 1, "UTC").time;

    /* Thirteen hours later the last hours are empty again, and then they are not. */
    now(/*NOW*/ + 13 * 3600);
    seen.gone = await minute();
    await record("73:10", "73:15", "globex", "globex");
    seen.anew = await minute();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("globex", "studio", "0e0000", "globex")

    def test_a_range_without_a_recording_names_the_day_of_the_newest(self):
        """By the clock of the job, by which its newest recording is of the evening before. The day
        is a link to it, and the page has a word on it in the way back of the browser."""
        nothing = self.seen["nothing"]
        self.assertEqual(nothing["said"],
                         f"{NOTHING} The newest recording is of Friday, March 13, 2026.")
        self.assertEqual((nothing["stretches"], nothing["hours"], nothing["soon"]), ([], [], SOON))
        self.assertEqual(self.seen["link"], ["Friday, March 13, 2026",
                                             "#job=acme&view=timeline&day=2026-03-13"])
        led, place = self.seen["led"]
        self.assertEqual((led["field"], led["said"], place), ("2026-03-13", "", "title"))
        self.assertEqual(led["stretches"], [[20 * HOUR, HOUR]])
        self.assertEqual(self.seen["back"], nothing)

    def test_the_sentence_stays_as_it_is_while_the_answer_is_the_same(self):
        """Or it would take the keyboard's place with it every minute."""
        self.assertTrue(self.seen["kept"])

    def test_the_first_recording_that_comes_is_chosen(self):
        """The page had none to choose from when it was opened."""
        comes = self.seen["comes"]
        self.assertEqual(self.seen["never"]["moment"], UNCHOSEN)
        self.assertEqual(comes["moment"], f"studio, {self.seen['newest']}")
        self.assertEqual(comes["words"], self.seen["never"]["words"])

    def test_the_moment_stays_when_the_last_hours_were_empty_meanwhile(self):
        comes, gone, anew = (self.seen[name] for name in ("comes", "gone", "anew"))
        self.assertEqual((gone["stretches"], len(anew["stretches"])), ([], 1))
        self.assertEqual({seen["moment"] for seen in (comes, gone, anew)}, {comes["moment"]})

    def test_a_job_that_was_never_recorded_has_the_first_sentence_alone(self):
        """It goes with the first recording."""
        self.assertEqual((self.seen["never"]["said"], self.seen["never"]["soon"]), (NOTHING, SOON))
        self.assertEqual((self.seen["comes"]["said"], len(self.seen["comes"]["stretches"])),
                         ("", 1))
        self.assertEqual(self.seen["place"], "last")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ByTheMinute(Lately):
    """What the question of the minute leads to on a day that is chosen, and where the server does
    not answer or answers late."""

    BUDGET = 1_500_000

    STEPS = """
    let gone = null;
    const through = window.fetch;
    window.fetch = function (address, more) {
      return gone && String(address).indexOf(gone) >= 0
        ? Promise.reject(new TypeError("no answer")) : through(address, more);
    };
    await begun();
    await sleep(500);
    seen.first = view();
    /* Neither question has an answer, and then only the second one has none. */
    for (const [name, address] of [["the minute's", "/clients"], ["the timeline's", "/timeline"]]) {
      gone = address;
      seen[name] = [await minute()];
      gone = null;
      seen[name].push(await minute());
    }

    await pressed("earlier");
    asked.length = 0;
    await minute();
    seen.day = [questions(), view()];
    gone = "/clients";
    seen.day.push((await minute()).said);
    gone = null;

    /* The answer of the last hours is on its way when a day is chosen. */
    await pressed("last");
    let come = null;
    late.timeline = new Promise(function (resolve) { come = resolve; });
    await record("9:00", "9:05");
    await sleep(60000);
    late = {};
    seen.today = await pressed("later");
    come();
    await sleep(500);
    seen["today still"] = view();

    /* An answer that comes after a later one. */
    await pressed("last");
    late.timeline = new Promise(function (resolve) { come = resolve; });
    await sleep(60000);
    late = {};
    await record("9:05", "9:10");
    seen.later = await minute();
    come();
    await sleep(500);
    seen["later still"] = view();

    /* The question of the minute is answered while a moment of the last hours is on its way. */
    await pressed("earlier");
    late.timeline = new Promise(function (resolve) { come = resolve; });
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*AT*/");
    late = {};
    asked.length = 0;
    await sleep(60000);
    seen.waits = questions();
    come();
    await sleep(500);
    seen.moment = view();

    /* The view is left while an answer is on its way, and no error comes of it. */
    late.timeline = new Promise(function (resolve) { come = resolve; });
    await sleep(60000);
    late = {};
    await chosen("Tasks");
    come();
    seen.elsewhere = await after(function () { });
    """

    @classmethod
    def given(cls):
        return {"AT": cls.NOW - 4 * HOUR}

    def test_a_question_of_the_minute_takes_nothing_from_an_address_that_is_opened(self):
        self.assertEqual(self.seen["waits"], [])
        self.assertEqual((self.seen["moment"]["now"], self.seen["moment"]["words"].get("at")),
                         (8 * HOUR + 30 * 60, str(self.NOW - 4 * HOUR)))

    def test_a_day_that_is_chosen_is_not_asked_for_again_by_the_minute(self):
        """And says nothing where the question of the minute has no answer, as before."""
        questions, day, said = self.seen["day"]
        self.assertEqual((questions, day["field"], said), ([], "2026-03-13", ""))

    def test_where_no_answer_comes_the_page_says_so_and_keeps_what_it_shows(self):
        """Until the next answer comes, also where that says the same as the one before."""
        first = self.seen["first"]
        for name in ("the minute's", "the timeline's"):
            with self.subTest(question=name):
                without, after = self.seen[name]
                self.assertEqual(without, {**first, "said": UNREACHABLE})
                self.assertEqual(after, first)

    def test_an_answer_that_comes_late_draws_nothing_over_what_came_after_it(self):
        for name in ("today", "later"):
            with self.subTest(step=name):
                self.assertEqual(self.seen[f"{name} still"], self.seen[name])
        self.assertEqual(self.seen["today"]["field"], "2026-03-14")
        self.assertEqual(self.seen["later"]["stretches"], [[8 * HOUR, HOUR + 10 * 60]])
        self.assertEqual(self.seen["elsewhere"]["views"], ["view-tasks"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unanswered(Lately):
    """The server gives no answer when the last hours are asked for, and does so later."""

    BUDGET = 700_000

    STEPS = """
    let gone = true;
    const through = window.fetch;
    window.fetch = function (address, more) {
      return gone && String(address).indexOf("/timeline") >= 0
        ? Promise.reject(new TypeError("no answer")) : through(address, more);
    };
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*AT*/");
    seen.without = [view(), await minute()];
    gone = false;
    seen.after = await minute();
    /* The page was not opened with this address, but the last hours are asked for once more. */
    await opened("job=acme&view=tasks");
    seen.usual = await led("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*AT*/");

    gone = true;
    seen.day = [await pressed("earlier")];
    gone = false;
    asked.length = 0;
    seen.day.push(await minute());
    seen.asked = questions();
    seen.named = await led("job=acme&view=timeline&day=2026-03-13&client=" + WHO.laptop +
      "&at=/*AT*/");
    """

    @classmethod
    def given(cls):
        return {"AT": cls.NOW - 4 * HOUR}

    def test_the_last_hours_come_by_themselves_once_the_server_answers(self):
        """With the moment that the address names."""
        moment = {"job": "acme", "view": "timeline", "client": self.who["laptop"],
                  "at": str(self.NOW - 4 * HOUR)}
        for without in self.seen["without"]:
            self.assertEqual((without["shown"], without["said"], without["words"]),
                             (False, UNREACHABLE, moment))
        after = self.seen["after"]
        self.assertEqual((after["shown"], after["said"], after["words"]), (True, "", moment))
        self.assertEqual(after, self.seen["usual"])

    def test_a_day_comes_when_it_is_asked_for_again(self):
        """And not by the minute."""
        for without in self.seen["day"]:
            self.assertEqual((without["field"], without["shown"], without["said"]),
                             ("2026-03-13", False, UNREACHABLE))
        self.assertEqual(self.seen["asked"], [])
        self.assertEqual((self.seen["named"]["shown"], self.seen["named"]["said"]), (True, ""))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Transcribed(Lately):
    """The meeting that is open gets its transcript while the last hours are shown."""

    STEPS = """
    await begun();
    await sleep(500);
    await after(function () { document.querySelector("#meetings button").click(); });
    seen.failed = [view(), byId("heard").textContent];
    await real.call(window, "/v1/owner/transcribed", {
      method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" }, body: "{}" });
    await minute();
    seen.ready = [view(), byId("heard").textContent];
    """

    @classmethod
    def records(cls):
        super().records()
        (cls.meeting,) = cls.store.meetings("acme")
        cls.store.mark_meeting("acme", cls.meeting["id"], "failed", "the recognizer stopped.")

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/transcribed":
            handler._json()
            cls.store.mark_meeting("acme", cls.meeting["id"], "ready")
            return 200, {}
        return super().commanded(handler, method, path, query)

    def test_the_transcript_of_the_open_meeting_comes_in_too(self):
        (failed, says), (ready, said) = self.seen["failed"], self.seen["ready"]
        self.assertEqual((failed["turns"], says),
                         ([], "This meeting has no transcript: the recognizer stopped."))
        self.assertEqual((len(ready["turns"]), said), (1, ""))
        self.assertEqual((ready["moment"], ready["words"]), (failed["moment"], failed["words"]))


LIES = """
    /* Where an element lies: its left, its right, its top and its bottom. */
    function lies(element) {
      const box = element.getBoundingClientRect();
      return [box.left, box.right, box.top, box.bottom];
    }
    /* The words of an element, where they lie. */
    function written(element) {
      const words = document.createRange();
      words.selectNodeContents(element);
      return lies(words);
    }
    /* What stands under the bars and has something over it at a whole pixel of its width, or is
       cut. */
    function covered() {
      document.querySelector("#bars .hours").scrollIntoView({ block: "center" });
      return Array.from(document.querySelectorAll("#bars .hours li > *")).filter(function (one) {
        if (!shows(one)) {
          return false;
        }
        const [left, right, top, bottom] = written(one);
        for (let place = Math.ceil(left); place < Math.floor(right); place += 1) {
          if (document.elementFromPoint(place + 0.5, (top + bottom) / 2) !== one) {
            return true;
          }
        }
        return false;
      }).map(function (one) { return one.textContent; });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Lately, Sized):
    """A window in which an hour is narrower than its number, as in German, which writes 0 Uhr. The
    last one of the range is the first of a day."""

    WINDOW = (500, 900)

    STEPS = LIES + """
    await begun();
    await sleep(500);
    document.querySelectorAll("#bars .hours li").forEach(function (hour) {
      hour.firstElementChild.append(" Uhr");
    });
    seen.covered = covered();
    const last = document.querySelector("#bars .hours li:last-child");
    seen.ends = [last, ...last.children].map(function (one) { return written(one); });
    seen.row = lies(document.querySelector("#bars .hours"));
    seen.width = lies(last)[1] - lies(last)[0];
    """

    def test_the_end_of_the_row_cuts_neither_the_last_number_nor_the_date(self):
        self.assertEqual(self.seen["covered"], [])
        for _, right, _, _ in self.seen["ends"]:
            self.assertLessEqual(right, self.seen["row"][1] + 0.5)
        _, (left, right, *_), _ = self.seen["ends"]
        self.assertGreater(right - left, self.seen["width"] - 4, "the number needs the whole hour")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NotSoWide(Lately, Sized):
    """A window that has just the room for the title and the row of buttons beside it."""

    WINDOW = (1000, 768)

    STEPS = LIES + """
    function head() {
      return Object.fromEntries(["title", "last", "earlier", "day", "later"].map(function (name) {
        return [name, lies(byId(name))];
      }));
    }
    await begun();
    await sleep(500);
    seen.head = [head()];
    await opened("job=acme&view=timeline&day=2026-09-30");
    seen.head.push(head());
    """

    def test_the_buttons_stand_in_one_row_beside_the_title(self):
        """In the last hours, and on a day with a long name."""
        for head in self.seen["head"]:
            with self.subTest(title=head["title"]):
                row = [head[name] for name in ("last", "earlier", "day", "later")]
                self.assertEqual(len({top for _, _, top, _ in row}), 1, row)
                for one, other in zip([head["title"], *row], row):
                    self.assertLess(one[1], other[0])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class JustWide(NotSoWide):
    """One in which the line on the clock stands between the two."""

    WINDOW = (1215, 768)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FourBars(Lately, Sized):
    """The last hours of four computers, in a window that is wide and not high."""

    WINDOW = (1366, 768)

    STEPS = LIES + """
    await begun();
    await sleep(500);
    await after(function () {
      const box = document.querySelector(".bar svg").getBoundingClientRect();
      document.querySelector(".bar").dispatchEvent(new MouseEvent("click",
        { bubbles: true, clientX: box.left + box.width * 0.75 }));
    });
    seen.moved = scrollY;
    seen.high = document.documentElement.clientHeight;
    for (const name of ["picture", "play", "under", "soon"]) {
      seen[name] = lies(byId(name));
    }
    """

    @classmethod
    def records(cls):
        super().records()
        for number, name in enumerate(("desk", "kiosk", "tower")):
            cls.paired(name, name, f"{number * 40:02x}8080")
            cls.recorded(name, "08:00", "12:00")

    def test_the_picture_and_its_button_are_in_sight_and_the_page_did_not_move(self):
        """As on a day, although the date and the sentence of the last hours stand above them."""
        self.assertEqual(self.seen["moved"], 0)
        _, _, top, bottom = self.seen["picture"]
        self.assertGreater(bottom - top, 140)
        self.assertLessEqual(self.seen["play"][3], self.seen["high"])

    def test_the_two_sentences_under_the_bars_share_a_line(self):
        """The second one has smaller type."""
        (_, ends, top, bottom), (begins, _, over, under) = self.seen["under"], self.seen["soon"]
        self.assertTrue(top <= over < under <= bottom, (top, over, under, bottom))
        self.assertLess(ends, begins)


def looked(case, now):
    """The last hours before the moment `now` by the clock of a case, found by looking at each of
    their seconds: the first and the last, and for each hour its first second, the hour that the
    clock shows then, whether it shows it before the change and after it, and the date where that is
    another one than an hour before."""
    end = next(at for at in range(now + 1, now + HOUR + 1)
               if (at + case.offset(at)) % HOUR == 0 or case.offset(at) != case.offset(at - 1))
    start = end - 13 * HOUR
    before, after = ({(at + case.offset(at)) // HOUR for at in seconds} for seconds in (
        range(case.change - 5 * HOUR, case.change), range(case.change, case.change + 5 * HOUR)))
    hours, date = [], None
    for at in range(start, end):
        if at == start or (at + case.offset(at)) % HOUR == 0 or at == case.change:
            hour = (at + case.offset(at)) // HOUR
            day = case.written(at, "%Y-%m-%d ").split()[0]
            hours.append((at, hour % 24, hour in before & after,
                          day if date not in (None, day) else None))
            date = day
    return start, end, hours


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changed(Lately):
    """The last hours by a made-up clock that is changed within them. On each the computer recorded
    the hour before the change."""

    # Each clock, and how many seconds after its change the page is opened.
    OPENED = ((BACK, 7 * HOUR + 1200), (BACK, 600), (OVER, 4 * HOUR), (OVER, 1200),
              (CASE["forward at midnight"], 2 * HOUR), (CASE["back at midnight"], 5 * HOUR),
              (CASE["back at midnight"], 2 * HOUR + 1800),
              (CASE["back by half an hour at 2:00"], 3 * HOUR))

    STEPS = MADE_UP + LIES + """
    await begun();
    await sleep(500);
    seen.cases = [];
    for (const one of /*CASES*/) {
      made = function (moment) { return moment < one.change ? one.before : one.after; };
      now(one.now);
      asked.length = 0;
      const found = await pressed("last");
      found.asked = questions();
      found.covered = covered();
      found.row = lies(document.querySelector("#bars .hours"));
      found.dated = Array.from(document.querySelectorAll("#bars time")).map(function (date) {
        return { date: written(date), number: written(date.parentNode.firstChild),
                 shown: shows(date.parentNode.firstChild), hour: lies(date.parentNode) };
      });
      seen.cases.push(found);
    }
    seen.labels = Array.from({ length: 24 }, function (_, number) {
      return writes(number * 3600, "UTC").hour;
    });
    seen.written = Object.fromEntries(/*DAYS*/.map(function (day) {
      return [day, new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short",
        day: "numeric", timeZone: "UTC" }).format(Date.parse(day))];
    }));
    """

    @classmethod
    def records(cls):
        super().records()
        for case in {case.name: case for case, _ in cls.OPENED}.values():
            day, second = divmod(case.change - HOUR - DAY, 24 * HOUR)
            first, after = (f"{at // HOUR}:{at // 60 % 60}:{at % 60}"
                            for at in (second, second + HOUR))
            cls.recorded("laptop", first, after, day=day)

    @classmethod
    def ranges(cls):
        return [(case, *looked(case, case.change + away)) for case, away in cls.OPENED]

    @classmethod
    def given(cls):
        return {"CASES": [{"before": case.before, "change": case.change, "after": case.after,
                           "now": case.change + away} for case, away in cls.OPENED],
                "DAYS": sorted({date for *_, hours in cls.ranges() for *_, date in hours if date})}

    def test_the_range_is_thirteen_hours_of_the_clock_that_is_put_back_inside_it(self):
        """The server is asked for the thirteen hours up to the end of the hour that runs, and an
        hour that comes twice stands there twice, each time with its offset."""
        for (case, start, end, hours), seen in zip(self.ranges(), self.seen["cases"], strict=True):
            with self.subTest(case=case.name, start=start):
                self.assertEqual([query for name, query in seen["asked"] if name == "timeline"],
                                 [{"start": str(start), "end": str(end), "sound": "1"}])
                self.assertEqual(seen["hours"], [
                    self.seen["labels"][hour] + (f" {signed(case.offset(at))}" if twice else "")
                    for at, hour, twice, _ in hours])
                self.assertEqual(seen["stretches"], [[case.change - HOUR - start, HOUR]])
        self.assertEqual({sum(twice for *_, twice, _ in hours) for *_, hours in self.ranges()},
                         {0, 2, 3, 4}, "more than two where the clock passes midnight again")

    def test_the_first_hour_of_a_day_has_its_date_under_it_by_that_clock(self):
        """That is the hour 0, and the hour 1 where the clock is put forward over it. A clock that
        is put back over midnight is on the day before once more."""
        for (case, start, _, hours), seen in zip(self.ranges(), self.seen["cases"], strict=True):
            with self.subTest(case=case.name, start=start):
                self.assertEqual(seen["dates"], [date and [date, self.seen["written"][date]]
                                                 for *_, date in hours])
        self.assertTrue(all(any(date for *_, date in hours) for *_, hours in self.ranges()))

    def test_the_date_stands_under_its_number_and_neither_is_cut_or_covered(self):
        """Within the row, also at its end, and at its hour. The clock that is left out here goes
        back over midnight, which no place does: three dates within two hours have no room."""
        for (case, start, *_), seen in zip(self.ranges(), self.seen["cases"], strict=True):
            if case is OVER:
                continue
            left, right, top, bottom = seen["row"]
            with self.subTest(case=case.name, start=start):
                self.assertEqual(seen["covered"], [])
                self.assertEqual(len(seen["dated"]), 1)
                for one in seen["dated"]:
                    date, number, hour = one["date"], one["number"], one["hour"]
                    self.assertTrue(one["shown"], "the number of its hour")
                    self.assertGreaterEqual(date[0], left)
                    self.assertLessEqual(date[1], right + 0.5)
                    self.assertGreaterEqual(date[2], number[3])
                    self.assertLessEqual(date[3], bottom)
                    self.assertLessEqual(date[0], hour[1])
                    self.assertGreaterEqual(date[1], hour[0])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ChangedOnANarrowScreen(Changed, Sized):
    WINDOW = (500, 900)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ChangedInAWideWindow(Changed, Sized):
    WINDOW = (1366, 768)


if __name__ == "__main__":
    unittest.main()
