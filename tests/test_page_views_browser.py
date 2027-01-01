"""The page's views in a headless Chrome: how an address leads to them, what the entry module gives
them, and what it keeps.

`tests/test_page_modules.py` reads how the page's script is divided into files. Here the script
runs. The steps of a test go from view to view as a person does: by the links of the row, by an
address that is opened in the tab, and by the browser's way back.

A view gets the object `page`, and with it everything that it may do outside its own section. Where
that object is what a test is about, a file of the test stands in the place of a view, takes it and
hands it to the steps.

The Chrome is the one of `tests/test_page_browser.py`, and the page is driven as in
`tests/test_page2_bars.py`. What the steps found is kept in the storage of the tab as well, so that
they go on where the page is loaded again.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import app, page
from tests.test_page2_bars import DAY, Driven
from tests.test_page_browser import chrome
from tests.test_page_modules import row, views
from tests.test_page_tasks_browser import UNREACHABLE, filed
from tests.test_server_tasks import Clock

UNLOADED = ("This view could not be loaded. Load the page again, and if that does not help, start "
            "the server again: jobos server run")
ICON = "hoose \"Open the page of today\" in the menu of JobOS's icon, if there is one, or run "
USED = ("This address was used already, or is older than two minutes. C" + ICON + "jobos server "
        "page again and use the address that it prints.")
SIGN_IN = ("This page shows what a JobOS server has recorded. To open it on this computer, c" +
           ICON + "jobos server page and use the address that it prints.")
SIGNED_OUT = ("This browser is no longer signed in. A sign-in lasts twelve hours and ends when the "
              "server starts again. C" + ICON + "jobos server page and use the address that it "
              "prints.")

LINES = """
(function () {
  const WHO = /*WHO*/;
  const seen = JSON.parse(sessionStorage.getItem("seen") || "{}");
  /*UNTIL*/
  const real = window.fetch;
  function byId(name) {
    return document.getElementById(name);
  }
  /* The words of the address. */
  function words() {
    return Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
  }
  /* What stands on the page: the view, the links of the row, and the lines above the view. */
  function sight() {
    const place = document.activeElement;
    return {
      words: words(),
      views: Array.from(document.querySelectorAll("main > .view")).filter(function (view) {
        return !view.hidden;
      }).map(function (view) { return view.id; }),
      row: byId("views").hidden ? null : links().map(function (link) { return link.textContent; }),
      current: links().filter(function (link) {
        return link.getAttribute("aria-current") === "page";
      }).map(function (link) { return link.textContent; }),
      title: byId("title").textContent,
      tab: document.title,
      said: byId("said").textContent,
      place: place === document.body ? null
        : place.id || place.className + " " + place.textContent.split(" ")[0]
    };
  }
  function links() {
    return Array.from(byId("views").querySelectorAll("a:not([hidden])"));
  }
  /* Do something that leads to another view or to other words, and say what stands there once
     every question that it asked is answered. */
  async function after(act) {
    act();
    await sleep(500);
    return sight();
  }
  /* A click on the link of the row that begins with this word. */
  function chosen(label) {
    return after(function () {
      links().filter(function (link) { return link.textContent.indexOf(label) === 0; })[0].click();
    });
  }
  function opened(address) {
    return after(function () { location.hash = address; });
  }
  /* What this tab keeps of the sign-in, as the page wrote it. */
  function kept() {
    return sessionStorage.getItem("jobos-page-key");
  }
  /* Wait until the page is signed in, or says why it is not. */
  function begun() {
    return until("the end of the sign-in", function () {
      return !byId("choose").hidden || byId("said").textContent.indexOf("needs its script") < 0 &&
        byId("said").textContent;
    });
  }
  /* Load the page again, and take the steps from their beginning there. */
  async function again() {
    sessionStorage.setItem("seen", JSON.stringify(seen));
    location.reload();
    await sleep(60000);
  }
  /* Open an address that has a ticket in this tab. The page loads itself again for it, and the
     steps are taken from their beginning there. `leaving` is what the tab keeps of the sign-in
     when this document goes. */
  async function ticket(address) {
    window.addEventListener("pagehide", function () {
      seen.leaving = kept();
      sessionStorage.setItem("seen", JSON.stringify(seen));
    });
    location.hash = address;
    await sleep(60000);
  }
  run(async function () {
    /*STEPS*/
  });
}());
"""

STAND_IN = b"""
export function init(page) { window.page = page; }
export function show(words) { }
export function leave(over) { }
"""
"""A view that hands the object it gets to the steps."""


class Viewed(Driven):
    """A server with a job on which a computer recorded an hour, had a meeting and has a task."""

    LINES = LINES

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "09:00")
        cls.met("laptop", "08:10", "08:30", "Good morning.")
        cls.task = filed(cls.store, Clock(), cls.who["laptop"], 5, "Please send the report.")
        cls.who["task"] = str(cls.task)
        whole = page.file
        cls.instead(page, "file", lambda name: cls.sent(name, whole(name)))

    @classmethod
    def instead(cls, holder, name, stand_in):
        """Have `stand_in` in the place of what `holder` calls `name`, until the class ends."""
        patch = mock.patch.object(holder, name, stand_in)
        patch.start()
        cls.addClassCleanup(patch.stop)

    @classmethod
    def sent(cls, name, data):
        """What the server sends as the page's file `name`, which holds `data`."""
        return data


DAYLONG = "Acme Ltd, Saturday, March 14, 2026"


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Addresses(Viewed):
    """The view, the job and the words of a view, as an address names them."""

    AT = DAY + 8 * 3600 + 20 * 60
    ELSEWHERE = DAY + 86400 + 9 * 3600      # a moment of the day after

    STEPS = """
    const at = /*AT*/;
    const moment = "&client=" + WHO.laptop + "&at=" + at;
    await begun();
    await sleep(500);
    seen.alone = sight();
    seen.task = await opened("job=acme&task=" + WHO.task);
    seen.moment = await opened("job=acme&day=2026-03-14" + moment);
    seen.both = await opened("job=acme&day=2026-03-14&task=" + WHO.task + moment);
    seen.closed = document.querySelector("#open .whole") === null;
    seen.timeline = await chosen("Timeline");
    seen.chosen = byId("moment").textContent;
    seen.tasks = await chosen("Tasks");
    seen.open = document.querySelector("#open .line").getAttribute("aria-expanded");
    seen.back = await after(function () { history.back(); });
    seen.further = await after(function () { history.back(); });
    seen.forward = await after(function () { history.forward(); });

    seen.unknown = await opened("job=acme&view=elsewhere&task=" + WHO.task + "&more=1");
    seen.unread = await opened("job=acme&view=tasks&day=2026-02-30&at=noon&task=first");
    seen.passed = await chosen("Timeline");
    seen.dated = await opened("job=acme&view=timeline&day=2026-03-14&client=" + WHO.laptop +
      "&at=/*ELSEWHERE*/");
    seen.day = byId("day").value;
    seen.unsaid = await chosen("Tasks");
    seen.again = await chosen("Timeline");
    seen.later = await after(function () { byId("later").click(); });
    seen.tomorrow = byId("day").value;
    seen.entry = await after(function () { history.back(); });

    /* The browser changes the address first and says so a little later. In between the timeline
       writes a moment, as it does with every second of a recording. */
    await opened("job=acme&view=timeline&day=2026-03-14" + moment);
    seen.crossed = await after(function () {
      location.hash = "job=acme&view=tasks&day=2026-03-14";
      document.querySelector(".bar").dispatchEvent(
        new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
    });

    /* Another job is chosen in the head, from the timeline and from the tasks. */
    function job(slug) {
      return after(function () {
        byId("job").value = slug;
        byId("job").dispatchEvent(new Event("change"));
      });
    }
    await opened("job=acme&view=timeline&day=2026-03-14&task=" + WHO.task + moment);
    seen["other from the timeline"] = await job("globex");
    seen["its day"] = byId("day").value;
    seen["its tasks"] = await chosen("Tasks");
    seen["its open task"] = document.querySelector("#open .whole");
    await opened("job=acme&view=tasks&day=2026-03-14&task=" + WHO.task + moment);
    seen["other from the tasks"] = await job("globex");
    seen["its timeline"] = await chosen("Timeline");
    seen["its day then"] = byId("day").value;
    seen["its moment"] = byId("moment").textContent;

    /* An address that names another job. */
    await opened("job=acme&view=timeline&day=2026-03-14" + moment);
    seen.begins = await opened("job=globex");
    seen.across = await opened("job=acme&view=timeline&day=2026-03-14");
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*AT*/", str(cls.AT)).replace("/*ELSEWHERE*/", str(cls.ELSEWHERE))

    START = "job=acme&day=2026-03-14"

    def words(self, name):
        return self.seen[name]["words"]

    def shows(self, name, view):
        self.assertEqual((self.seen[name]["views"], self.words(name)["view"]),
                         ([f"view-{view}"], view), name)

    def test_an_address_without_a_view_opens_the_view_it_opened_before(self):
        for name, view in (("alone", "timeline"), ("task", "tasks"), ("moment", "timeline"),
                           ("both", "tasks")):
            with self.subTest(address=name):
                self.shows(name, view)
        self.assertEqual(self.words("alone"),
                         {"job": "acme", "view": "timeline", "day": "2026-03-14"})

    def test_an_address_with_a_task_and_a_moment_keeps_both_through_a_change_of_view(self):
        for name, view in (("both", "tasks"), ("timeline", "timeline"), ("tasks", "tasks")):
            with self.subTest(step=name):
                self.shows(name, view)
                self.assertEqual(self.words(name), {
                    "job": "acme", "view": view, "day": "2026-03-14", "client": self.who["laptop"],
                    "at": str(self.AT), "task": str(self.task)})
        self.assertFalse(self.seen["closed"], "the task of the address is open")
        self.assertTrue(self.seen["chosen"].startswith("laptop, "), self.seen["chosen"])
        self.assertEqual(self.seen["open"], "true", "and again when its view is chosen again")

    def test_back_leads_to_the_view_before(self):
        self.shows("back", "timeline")
        self.shows("further", "tasks")
        self.shows("forward", "timeline")
        self.assertEqual([self.words(name)["at"] for name in ("back", "further", "forward")],
                         [str(self.AT)] * 3)

    def test_what_changes_within_a_view_is_no_step_of_the_way_back(self):
        """Another day was chosen in the timeline, and the view before is the tasks."""
        self.shows("later", "timeline")
        self.shows("entry", "tasks")
        self.assertEqual(self.words("entry"), self.words("unsaid"))

    def test_a_view_that_writes_its_words_does_not_take_back_where_the_person_went(self):
        self.shows("crossed", "tasks")
        self.assertEqual(self.words("crossed"),
                         {"job": "acme", "view": "tasks", "day": "2026-03-14"})

    def test_an_unknown_view_opens_the_timeline(self):
        self.shows("unknown", "timeline")

    def test_a_word_or_a_value_that_no_view_knows_is_passed_over_and_not_written(self):
        """An address without a day leads to the last hours, whatever day was shown before, and so
        does one with a day that there is not."""
        self.assertEqual(self.words("unknown"),
                         {"job": "acme", "view": "timeline", "task": str(self.task)})
        self.shows("unread", "tasks")
        self.assertNotIn("task", self.words("unread"))
        self.assertEqual(self.words("passed"), {"job": "acme", "view": "timeline"})

    def test_a_moment_decides_its_own_date(self):
        self.assertEqual((self.seen["day"], self.words("dated")["day"]), ("2026-03-15",) * 2)
        self.assertEqual((self.seen["tomorrow"], self.words("later")),
                         ("2026-03-16", {"job": "acme", "view": "timeline", "day": "2026-03-16"}))

    def test_when_another_job_is_chosen_the_day_stays_and_every_other_word_goes(self):
        """The view stays, and the job of the address is the one that was chosen. A day is the
        calendar's, while a pairing, a moment and a task are of the job before."""
        for name, view in (("other from the timeline", "timeline"), ("its tasks", "tasks"),
                           ("other from the tasks", "tasks"), ("its timeline", "timeline")):
            with self.subTest(step=name):
                self.shows(name, view)
                self.assertEqual(self.words(name),
                                 {"job": "globex", "view": view, "day": "2026-03-14"})
        for name in ("other from the timeline", "its timeline"):
            self.assertEqual(self.seen[name]["title"], "globex, Saturday, March 14, 2026")
        self.assertEqual((self.seen["its day"], self.seen["its day then"]), ("2026-03-14",) * 2)
        self.assertEqual((self.seen["its moment"], self.seen["its open task"]),
                         ("No moment is chosen.", None))

    def test_an_address_that_names_another_job_is_read_as_it_stands(self):
        """Without a day it leads to the last hours, whatever day of the other job was shown."""
        self.shows("begins", "timeline")
        self.assertEqual(self.words("begins"), {"job": "globex", "view": "timeline"})
        self.assertEqual(self.seen["begins"]["title"], "globex, Last 12 hours")
        self.shows("across", "timeline")
        self.assertEqual(self.words("across"), {"job": "acme", "view": "timeline",
                                                "day": "2026-03-14"})

    def test_the_row_leads_to_the_views_in_this_order(self):
        """As a person reads the row. No other test holds it whole, so a view that is added is given
        its place here."""
        self.assertEqual(self.seen["alone"]["row"], [
            "Timeline", "Work", "Search", "Ask", "Tasks", "Memory", "Environment variables",
            "AI usage", "Read by agents", "Computers", "Telegram", "Settings"])

    def test_the_row_has_a_link_for_each_view_and_marks_the_one_that_is_shown(self):
        for name, label in (("alone", "Timeline"), ("task", "Tasks"), ("back", "Timeline")):
            with self.subTest(step=name):
                self.assertEqual(self.seen[name]["row"], row())
                self.assertEqual(self.seen[name]["current"], [label])

    def test_the_title_says_the_day_in_the_timeline_and_the_view_elsewhere(self):
        self.assertEqual([(self.seen[name]["title"], self.seen[name]["tab"])
                          for name in ("alone", "task", "timeline", "other from the tasks")],
                         [(DAYLONG, "JobOS: Acme Ltd, 2026-03-14"),
                          ("Acme Ltd, Tasks", "JobOS: Acme Ltd, Tasks"),
                          (DAYLONG, "JobOS: Acme Ltd, 2026-03-14"),
                          ("globex, Tasks", "JobOS: globex, Tasks")])

    def test_the_keyboards_place_is_the_heading_of_the_view_or_the_task_that_it_opens(self):
        self.assertIsNone(self.seen["alone"]["place"], "nobody has chosen a view yet")
        self.assertEqual([self.seen[name]["place"] for name in ("timeline", "back", "further")],
                         ["title", "title", f"line {self.task}"])

    def test_what_one_view_says_of_itself_does_not_stay_above_another(self):
        self.assertEqual([self.seen[name]["said"] for name in ("dated", "unsaid", "again")],
                         ["Nothing was recorded for this job on this day.", "",
                          "Nothing was recorded for this job on this day."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ExactMoment(Viewed):
    """A moment to the thousandth of a second, as a place on a screen has it. How it is written
    decides what the server is asked for: `.200` is a picture that was read then, and the same
    number without a fraction the second."""

    AT = str(DAY + 8 * 3600 + 15 * 60) + ".200"

    STEPS = """
    const asked = [];
    window.fetch = function (address, more) {
      asked.push(new URL(address, location.href));
      return real.call(window, address, more);
    };
    async function pictured(act) {
      asked.length = 0;
      const found = await after(act);
      return { at: found.words.at, asked: asked.filter(function (url) {
        return ["frame", "play"].indexOf(url.pathname.split("/").pop()) >= 0;
      }).map(function (url) {
        return url.pathname.split("/").pop() + " " + url.searchParams.get("at");
      }) };
    }
    function pressed(key) {
      document.querySelector(".bar").dispatchEvent(
        new KeyboardEvent("keydown", { key: key, bubbles: true, cancelable: true }));
    }
    await begun();
    await sleep(500);
    const link = "job=acme&view=timeline&client=" + WHO.laptop + "&at=";
    seen.exact = await pictured(function () { location.hash = link + "/*AT*/"; });
    seen.anew = await pictured(function () { pressed("Enter"); });
    seen.played = await pictured(function () { byId("play").click(); });
    seen.step = await pictured(function () { pressed("ArrowRight"); });
    const second = "/*AT*/".slice(0, -4);
    seen.second = await pictured(function () { location.hash = link + second; });
    seen.zero = await pictured(function () { location.hash = link + second + ".000"; });
    seen.finer = await pictured(function () {
      location.hash = link + "/*AT*/1&day=2026-03-14";
    });
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*AT*/", cls.AT)

    def test_a_moment_is_asked_for_and_kept_as_it_is_written(self):
        whole = self.AT[:-4]
        for name, at in (("exact", self.AT), ("anew", self.AT), ("second", whole),
                         ("zero", whole + ".000")):
            with self.subTest(step=name):
                self.assertEqual(self.seen[name], {"at": at, "asked": [f"frame {at}"]})

    def test_the_recording_and_a_step_go_by_the_second(self):
        """The server takes a whole second for a recording."""
        whole = int(self.AT[:-4])
        self.assertEqual(self.seen["played"]["asked"], [f"play {whole}"])
        self.assertEqual(self.seen["step"],
                         {"at": str(whole + 60), "asked": [f"frame {whole + 60}"]})

    def test_a_finer_moment_than_that_is_passed_over(self):
        self.assertEqual(self.seen["finer"], {"at": self.AT[:-4] + ".000", "asked": []})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Row(Viewed):
    """The drafts that are ready and the room of the server are said above every view, and the page
    asks for them whichever view is shown."""

    BUDGET = 300_000

    STEPS = """
    const asked = [];
    let room = null;
    window.fetch = async function (address, more) {
      const name = String(address).split("?")[0].split("/").pop();
      asked.push(name);
      const answer = await real.call(window, address, more);
      if (name !== "clients" || !answer.ok) {
        return answer;
      }
      return new Response(JSON.stringify(Object.assign(await answer.json(), { no_room: room })));
    };
    /* What is said above the view, and whether everything stands under the one before it: the
       row, the sentence about the room, the title and the view. */
    function told() {
      const full = byId("full");
      const parts = [byId("views"), full, byId("title"),
        byId(byId("view-tasks").hidden ? "shown" : "view-tasks")].filter(function (part) {
        return part.textContent;
      }).map(function (part) { return part.getBoundingClientRect(); });
      return { full: full.textContent, row: sight().row, role: full.getAttribute("role"),
               under: parts.every(function (box, index) {
                 return !index || box.top >= parts[index - 1].bottom;
               }) };
    }
    await begun();
    await sleep(500);
    seen.first = told();
    asked.length = 0;
    await after(function () { byId("earlier").click(); });
    seen.day = asked.splice(0).sort();
    await opened("job=acme&view=timeline&day=2026-03-12");
    seen.linked = asked.splice(0).sort();
    room = { free: 3140000000, reserve: 5000000000 };
    await sleep(60000);
    seen.minute = asked.splice(0).sort();
    seen.timeline = told();
    await chosen("Tasks");
    seen.asked = asked.splice(0).sort();
    seen.tasks = told();
    const item = document.querySelector("#open .task");
    await chosen("Timeline");
    await after(function () { byId("earlier").click(); });
    await chosen("Tasks");
    seen.kept = document.querySelector("#open .task") === item;
    await chosen("Timeline");
    asked.length = 0;
    await sleep(60000);
    seen.unseen = asked.splice(0).sort();
    await opened("job=acme&view=tasks&task=" + WHO.task);
    seen.task = asked.splice(0).sort();
    room = null;
    await sleep(60000);
    seen.after = told();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.tasks.draft("acme", cls.task, "It is attached.")

    ROOM = ("The server takes no recordings now: 3.1 GB are free on its disk, and it keeps 5 GB "
            "free. It goes on by itself when there is more room.")

    def test_the_link_of_the_tasks_says_how_many_drafts_are_ready(self):
        for name in ("first", "timeline", "tasks"):
            self.assertEqual(self.seen[name]["row"], row(ready=1), name)

    def test_that_the_server_has_no_room_is_said_under_the_row_in_every_view(self):
        self.assertEqual([self.seen[name]["full"]
                          for name in ("first", "timeline", "tasks", "after")],
                         ["", self.ROOM, self.ROOM, ""])
        self.assertEqual([(self.seen[name]["under"], self.seen[name]["role"])
                          for name in ("first", "timeline", "tasks", "after")],
                         [(True, "status")] * 4)

    def test_the_page_asks_for_both_once_a_minute_and_a_view_for_what_is_its_own(self):
        """Another day asks for nothing of the tasks, which belong to no day. A view that asks
        by itself when it is chosen, as for the task of its address, has the page ask once. The
        timeline asks for its list of the downloads along with that, whichever day it shows."""
        for name in ("day", "linked"):
            self.assertEqual(self.seen[name], ["clients", "meetings", "timeline"], name)
        for name in ("minute", "unseen"):
            self.assertEqual(self.seen[name], ["clients", "downloads", "tasks"],
                             "the timeline is shown")
        self.assertEqual(self.seen["asked"], ["clients", "reader", "tasks"])
        self.assertEqual(self.seen["task"], sorted(["clients", "reader", str(self.task), "tasks"]))
        self.assertTrue(self.seen["kept"], "a task keeps its item while another view is shown")


class Playing(Viewed):
    """The page begins with a picture. Whatever recording is asked for is one that no browser
    plays, but which stands in the player."""

    START = "job=acme&day=2026-03-14&client=CLIENT&at=" + str(DAY + 8 * 3600 + 600)

    @classmethod
    def records(cls):
        super().records()
        cls.START = cls.START.replace("CLIENT", cls.who["laptop"])

    @classmethod
    def load(cls):
        start = DAY + 8 * 3600 + 600

        def played(handler, job, query):
            return page.Answer("video/mp4", b"no recording", headers={
                "X-JobOS-Start": str(start), "X-JobOS-At": "0", "X-JobOS-End": str(start + 60)})
        with mock.patch.object(page, "played", played):
            super().load()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Left(Playing):
    """A view that is left while it shows a picture, plays a recording or waits for one."""

    STEPS = """
    const video = byId("player");
    const picture = byId("picture");
    function shown() {
      return { picture: !picture.hidden, player: !video.hidden, src: video.hasAttribute("src"),
               moment: byId("moment").textContent.split(",")[0] };
    }
    await until("the picture of the address", function () { return !picture.hidden; });
    seen.before = shown();
    await chosen("Tasks");
    seen.left = shown();
    await chosen("Timeline");
    seen.back = shown();
    byId("play").click();
    await until("the player", function () { return !video.hidden; });
    seen.playing = shown();
    await chosen("Tasks");
    seen.stopped = shown();

    /* Now the view is left before the server has said what the day holds. */
    let release = null;
    const held = new Promise(function (resolve) { release = resolve; });
    window.fetch = async function (address, more) {
      if (String(address).indexOf("/timeline?") > 0) {
        await held;
      }
      return real.call(window, address, more);
    };
    await chosen("Timeline");
    seen.waiting = shown();
    seen.gone = (await chosen("Tasks")).words;
    release();
    await chosen("Timeline");
    seen.awaited = shown();
    """

    def test_a_recording_does_not_play_on_and_no_picture_stays_when_the_view_is_left(self):
        empty = {"picture": False, "player": False, "src": False, "moment": "No moment is chosen."}
        self.assertEqual((self.seen["left"], self.seen["stopped"]), (empty, empty))
        self.assertTrue(self.seen["playing"]["src"])

    def test_the_view_shows_the_moment_again_when_it_is_chosen_again(self):
        self.assertEqual(self.seen["back"], self.seen["before"])
        self.assertEqual(self.seen["before"], {"picture": True, "player": False, "src": False,
                                               "moment": "laptop"})

    def test_a_moment_whose_day_had_not_come_when_the_view_was_left_is_not_lost(self):
        self.assertFalse(self.seen["waiting"]["picture"])
        self.assertEqual(self.seen["gone"], {
            "job": "acme", "view": "tasks", "day": "2026-03-14", "client": self.who["laptop"],
            "at": str(DAY + 8 * 3600 + 600)})
        self.assertEqual(self.seen["awaited"], self.seen["before"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Ended(Playing):
    """The end of a job and the end of the sign-in on an open page. What the views held goes, also
    that of the one which is not shown at that moment."""

    STEPS = """
    const sent = new DOMParser().parseFromString(await (await real.call(window, "/")).text(),
      "text/html");
    function text(place, name) {
      return place.getElementById(name).textContent.replace(/\\s+/g, " ").trim();
    }
    /* The views that hold something beside the markup which the server sent. */
    function filled() {
      return ["view-timeline", "view-tasks"].filter(function (name) {
        return text(document, name) !== text(sent, name);
      }).concat(byId("day").value ? ["day"] : [], byId("shown").hidden ? [] : ["shown"]);
    }
    await until("the picture of the address", function () { return !byId("picture").hidden; });
    await chosen("Tasks");
    seen.both = filled();

    /* Another job, of which no answer comes. */
    window.fetch = function () { return new Promise(function () { }); };
    await after(function () {
      byId("job").value = "globex";
      byId("job").dispatchEvent(new Event("change"));
    });
    seen.job = filled();

    window.fetch = real;
    await opened("job=acme&view=tasks");
    await chosen("Timeline");
    /* A day of which the page says that it has no meeting. */
    await opened("job=acme&view=timeline&day=2026-03-13");
    seen.again = filled();
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    seen.out = await after(function () { byId("later").click(); });
    seen.over = filled();
    """

    def test_nothing_of_a_job_stays_when_another_one_is_chosen(self):
        """Before the first answer for the other one has come, and in no view."""
        self.assertEqual(self.seen["both"], ["view-timeline", "view-tasks", "day", "shown"])
        self.assertEqual(self.seen["job"], [])

    def test_nothing_of_the_job_stays_when_the_sign_in_has_ended(self):
        self.assertEqual(self.seen["again"], ["view-timeline", "view-tasks", "day", "shown"])
        self.assertEqual((self.seen["out"]["said"], self.seen["out"]["views"]), (SIGNED_OUT, []))
        self.assertEqual(self.seen["over"], [])


class StoodIn(Viewed):
    """The view of the tasks is `STAND_IN` here."""

    START = "job=acme&view=tasks&day=2026-03-14"

    @classmethod
    def sent(cls, name, data):
        return STAND_IN if name == "tasks.js" else data


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Given(StoodIn):
    """The object `page`. The server does not say here whether a key may change something, as one
    from before there were two kinds does not, nor whether it starts at login."""

    STEPS = """
    await until("the object that a view gets", function () { return window.page; });
    const page = window.page;
    const common = await import("/page/common.js");
    async function refused(name) {
      try {
        await page.change(name, { job: "acme", task: WHO.task }, { why: "dismissed" });
        return "not refused";
      } catch (trouble) {
        return { is: trouble instanceof common.Trouble, answer: trouble.answer || null,
                 says: common.sentence(trouble) };
      }
    }
    seen.job = page.job();
    seen.changes = page.changes();
    seen.links = [page.link("timeline", { client: "c_9f2ab01c77de", at: 1773484268 }),
      page.link("tasks", { task: null }, "globex"), page.link("tasks", { task: "", more: "1" }),
      page.link("tasks"), page.link("timeline", { task: "5", at: "1773484268.200" }),
      page.link("elsewhere", {})];
    page.note({ task: "7", more: "1" });
    seen.noted = words();
    page.note({});
    seen.unnoted = words();
    page.title("a title");
    page.say("What it says.");
    page.aloud("What is read out.");
    page.focus(byId("job"));
    seen.texts = [byId("title").textContent, document.title, byId("said").textContent,
      byId("copied").textContent, document.activeElement.id];
    seen.kept = JSON.parse(kept());
    seen.unloaded = common.SAYS.unloaded;
    /* A view that leaves the player as it is, when the job ends and when the sign-in ends. */
    function held() {
      return [byId("picture").hasAttribute("src"), byId("player").hasAttribute("src")];
    }
    page.player.play(new Blob(["no recording"]), { start: 0, from: 0, end: null,
      moved: function () { }, over: function () { }, failed: function () { } });
    seen.player = [held()];
    const place = byId("job");
    seen.silent = [await opened("task=5"), await after(function () {
      place.value = "globex";
      place.dispatchEvent(new Event("change"));
    })].map(function (found) { return found.words; });
    seen.player.push(held());
    page.player.still(new Blob(["no picture"]), "what it shows");
    seen.player.push(held());
    seen.row = links().map(function (link) { return link.getAttribute("href"); });
    await opened("job=acme&view=tasks");
    seen.closed = await page.change("close", { job: "acme", task: WHO.task }, { why: "dismissed" });
    seen.refused = await refused("task");
    window.fetch = function () { return Promise.reject(new TypeError("no answer")); };
    seen.alone = await refused("close");
    seen.still = Boolean(kept());
    window.fetch = function () {
      return Promise.resolve(new Response("{\\"error\\": \\"unauthorized\\"}", { status: 401 }));
    };
    seen.unknown = "nothing";
    refused("close").then(function (found) { seen.unknown = found; });
    await sleep(100);
    seen.after = [kept(), byId("said").textContent, page.changes()];
    seen.player.push(held());
    """

    @classmethod
    def records(cls):
        super().records()
        cls.changed = []
        admits, route = page.admits, page.route

        def admitted(handler, method, path, forwarded):
            if method == "POST" and path.endswith("/close"):
                bearer = app._bearer(handler.headers.get("Authorization"))
                cls.changed.append((path, handler.service.page.holds(bearer),
                                    handler.headers.get("Content-Type"),
                                    handler.headers.get("Origin")))
            return admits(handler, method, path, forwarded)

        def routed(handler, method, path):
            found = route(handler, method, path)
            if path == "/v1/page/session":
                status, answer = found
                for word in ("changes", "at_login"):
                    answer.pop(word, None)
                found = status, {**answer, **cls.ANSWERS}
            return found
        cls.instead(page, "admits", admitted)
        cls.instead(page, "route", routed)

    ANSWERS = {}        # what the server says of that, if anything

    def test_a_change_is_sent_as_json_with_the_key_and_the_pages_own_origin(self):
        self.assertEqual(self.changed, [(f"/v1/owner/jobs/acme/tasks/{self.task}/close", True,
                                         "application/json", f"http://127.0.0.1:{self.port}")])
        self.assertEqual((self.seen["closed"]["task"]["state"], self.seen["closed"]["task"]["why"]),
                         ("closed", "dismissed"), "the JSON of the answer")

    def test_a_change_that_is_refused_raises_a_trouble_with_the_whole_refusal(self):
        refused = self.seen["refused"]
        self.assertTrue(refused["is"])
        self.assertEqual(sorted(refused["answer"]), ["error", "message"])
        self.assertEqual(refused["answer"]["error"], "page_reads")
        self.assertEqual(refused["says"], f"The server answered: {refused['answer']['message']}.")

    def test_a_change_without_an_answer_says_so_and_leaves_the_page_signed_in(self):
        self.assertEqual((self.seen["alone"], self.seen["still"]),
                         ({"is": True, "answer": None, "says": self.named(UNREACHABLE)}, True))

    def named(self, sentence):
        """`sentence`, with the command that starts the server which this one goes by."""
        return sentence.replace("jobos server run", "jobos server autostart on") \
            if self.ANSWERS.get("at_login") else sentence

    def test_a_view_that_could_not_be_loaded_names_the_same_command(self):
        self.assertEqual(self.seen["unloaded"], self.named(UNLOADED))

    def test_a_change_with_a_key_that_the_server_does_not_know_signs_the_page_out(self):
        """And the view hears nothing of the change: it was left with the sign-in."""
        self.assertEqual(self.seen["after"], [None, SIGNED_OUT, False])
        self.assertEqual(self.seen["unknown"], "nothing")

    def test_the_page_empties_the_player_when_the_job_or_the_sign_in_ends(self):
        """This view does not do it by itself."""
        self.assertEqual(self.seen["player"], [[False, True], [False, False],
                                               [True, False], [False, False]])

    def test_a_view_is_told_the_job_and_whether_the_sign_in_may_change_something(self):
        self.assertEqual(self.seen["job"], {"slug": "acme", "name": "Acme Ltd", "zone": None})
        self.assertIs(self.seen["changes"], self.ANSWERS.get("changes") is True)

    def test_a_link_is_the_address_of_a_view_with_the_words_that_it_is_given(self):
        """A word that no view has is left out, and one without a value. A view that this page
        does not have gives no address."""
        self.assertEqual(self.seen["links"], [
            "#job=acme&view=timeline&client=c_9f2ab01c77de&at=1773484268",
            "#job=globex&view=tasks", "#job=acme&view=tasks", "#job=acme&view=tasks",
            "#job=acme&view=timeline&at=1773484268.200&task=5", None])

    def test_a_view_writes_its_own_words_and_leaves_those_of_the_others(self):
        others = {"job": "acme", "view": "tasks", "day": "2026-03-14"}
        self.assertEqual((self.seen["noted"], self.seen["unnoted"]),
                         ({**others, "task": "7"}, others))

    def test_the_page_writes_the_job_and_the_view_for_a_view_that_writes_nothing(self):
        """As one that has no words of its own. The links of the row go by them too."""
        self.assertEqual(self.seen["silent"], [{"job": "acme", "view": "tasks", "task": "5"},
                                               {"job": "globex", "view": "tasks"}])
        self.assertEqual(self.seen["row"], [f"#job=globex&view={name}" for name, *_ in views()
                                            if name != "autopilot"])

    def test_a_view_writes_into_the_head_and_says_where_the_keyboards_place_is(self):
        self.assertEqual(self.seen["texts"], ["Acme Ltd, a title", "JobOS: Acme Ltd, a title",
                                              "What it says.", "What is read out.", "job"])

    def test_the_tab_keeps_the_key_and_whether_it_may_change_something(self):
        self.assertEqual(sorted(self.seen["kept"]), ["at_login", "changes", "key"])
        for word in ("at_login", "changes"):
            self.assertIs(self.seen["kept"][word], self.ANSWERS.get(word) is True)
        self.assertTrue(self.service.page.holds(self.seen["kept"]["key"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class GivenAKeyThatChanges(Given):
    """The same from a server that says of a key that it may change something, and of itself that it
    starts at login."""

    ANSWERS = {"changes": True, "at_login": True}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Late(StoodIn):
    """A view that never looks whether it is still shown, and that asks and changes something. The
    answers come when the test says, whether the page has ended the request or not: one can be on
    its way when that happens. The browser is one from before 2024, which has no function that
    joins two signals."""

    STEPS = """
    delete AbortSignal.any;
    await until("the object that a view gets", function () { return window.page; });
    const page = window.page;
    const JOBS = JSON.stringify({ jobs: [{ slug: "acme", name: "Acme Ltd" },
      { slug: "globex", name: "globex" }] });
    const held = {};
    window.fetch = function (address, more) {
      const name = String(address).split("?")[0].split("/").pop();
      return ["reader", "close", "jobs"].indexOf(name) < 0 ? real.call(window, address, more)
        : new Promise(function (answer) { held[name] = { signal: more.signal, answer: answer }; });
    };
    function asks(signal) {
      return page.ask("reader", { job: "acme" }, {}, signal);
    }
    /* What the view gets to hear. */
    let went = [];
    function goes(name, promise) {
      promise.then(function () { went.push(name + " answered"); },
        function () { went.push(name + " refused"); });
    }
    function asksAll() {
      goes("read", asks());
      goes("changed", page.change("close", { job: "acme", task: "1" }, {}));
      goes("renewed", page.renew());
    }
    function answered(status) {
      held.reader.answer(new Response("{}", { status: status }));
      held.close.answer(new Response("{}", { status: status }));
      held.jobs.answer(new Response(JOBS, { status: status }));
    }
    async function heard() {
      await sleep(100);
      return went.splice(0).sort();
    }
    /* Leave the view and answer then. What it hears, which requests the page has ended, and
       whether anything stands on the page that the other view did not write. */
    async function left(answers) {
      const others = JSON.stringify(await chosen("Timeline"));
      const ended = Object.keys(held).filter(function (name) {
        return held[name].signal && held[name].signal.aborted;
      });
      answers();
      const found = { heard: await heard(), ended: ended };
      found.same = JSON.stringify(sight()) === others;
      await chosen("Tasks");
      return found;
    }

    asksAll();
    await sleep(100);
    answered(200);
    seen.answered = await heard();
    asksAll();
    await sleep(100);
    answered(404);
    seen.refused = await heard();

    asksAll();
    seen["left and answered"] = await left(function () { answered(200); });
    asksAll();
    seen["left and refused"] = await left(function () { answered(404); });

    /* Here the view has each answer and waits for its content, which comes when the test says. */
    const contents = [];
    async function begins() {
      for (const kind of ["json", "text", "blob", "arrayBuffer"]) {
        const asked = asks();
        held.reader.answer(Object.assign(new Response("{}"), { [kind]: function () {
          return new Promise(function (answer, refuse) {
            contents.push({ comes: answer, breaks: refuse });
          });
        } }));
        const response = await asked;
        seen.kind = response instanceof Response;
        goes(kind, response[kind]());
      }
    }
    function content(what) {
      contents.splice(0).forEach(function (one) { one[what](); });
    }
    await begins();
    content("comes");
    seen.whole = await heard();
    await begins();
    seen["left before the end"] = await left(function () { content("comes"); });
    await begins();
    seen["left and broken off"] = await left(function () { content("breaks"); });

    goes("read", asks(new AbortController().signal));
    seen["left with a signal of its own"] = await left(function () { answered(200); });

    /* The view stays, with another word in its address, and is left then. */
    goes("read", asks());
    await opened("job=acme&view=tasks&task=5");
    seen["left after another word"] = await left(function () { answered(200); });

    /* The question of the minute, asked by the view. */
    const again = page.minute(function () { went.push("heard"); });
    seen.again = [again() === undefined, await sleep(300), await heard()];

    /* Whether a request is ended already when it is made. */
    function made(signal) {
      goes("read", asks(signal));
      const ended = held.reader.signal.aborted;
      held.reader.answer(new Response("{}"));
      return ended;
    }

    /* A request that the view gives up by itself, and one that it had given up before. */
    const own = new AbortController();
    goes("given up", asks(own.signal));
    own.abort();
    seen.own = [held.reader.signal.aborted, made(own.signal)];
    await heard();

    /* Requests that it makes when it is not shown. */
    await chosen("Timeline");
    seen.unseen = [made(), made(new AbortController().signal)];
    seen["asked when it was left"] = { heard: await heard(), same: true };
    """

    def test_an_answer_that_comes_while_the_view_is_shown_is_heard(self):
        self.assertEqual(self.seen["answered"],
                         ["changed answered", "read answered", "renewed answered"])
        self.assertEqual(self.seen["refused"],
                         ["changed refused", "read refused", "renewed refused"])
        self.assertTrue(self.seen["kind"], "a view gets a `Response`")
        self.assertEqual(self.seen["whole"], ["arrayBuffer answered", "blob answered",
                                              "json answered", "text answered"])

    def test_the_question_of_the_minute_gives_the_view_nothing_to_wait_for(self):
        """The view hears the answer through the function that it gave."""
        self.assertEqual(self.seen["again"], [True, None, ["heard"]])

    def test_an_answer_that_comes_after_the_view_was_left_changes_nothing_on_the_page(self):
        """No line of the view runs behind its `await`, whether it was answered or refused, and
        also where the view had the answer and waited for its content."""
        for name in ("left and answered", "left and refused", "left before the end",
                     "left and broken off", "left with a signal of its own",
                     "left after another word", "asked when it was left"):
            with self.subTest(step=name):
                self.assertEqual((self.seen[name]["heard"], self.seen[name]["same"]),
                                 ([], True))

    def test_what_a_view_reads_is_ended_when_it_is_left_and_a_change_is_not(self):
        """The server may have made the change by then. The list of the jobs is the page's own."""
        for name in ("left and answered", "left and refused", "left with a signal of its own",
                     "left after another word"):
            self.assertEqual(self.seen[name]["ended"], ["reader"], name)
        self.assertEqual(self.seen["unseen"], [True, True], "asked when the view was not shown")
        self.assertEqual(self.seen["own"], [True, True],
                         "a view can also end what it reads by itself")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Broken(Viewed):
    """A view whose file is missing, does not parse, lacks one of the three functions, or fails in
    one of them or in what it gave to hear the answers of the minute or the keys. Each is tried in a
    page of its own."""

    # It says that it ran, and fails when it hears the first answer.
    MINUTE = ("page.minute(function () { window.hears = (window.hears || 0) + 1;"
              " throw new Error(\"heard\"); });")
    WHOLE = ("export function init(page) { document.body.id = \"ran\"; " + MINUTE + " }\n"
             "export function show(words) {}\nexport function leave(over) {}\n")

    # No answer comes to the question that the page asks once the view is shown.
    UNANSWERED = WHOLE.replace("show(words) {", "show(words) { const asks = window.fetch;"
                               " window.fetch = function () { window.fetch = asks;"
                               " return Promise.reject(new TypeError(\"Failed to fetch\")); };")

    FAULTS = {
        "missing": ("tasks.js", None),
        "damaged": ("tasks.js", "export function init( {"),
        "without init": ("tasks.js", WHOLE.replace("export function init", "function init")),
        "without show": ("tasks.js", WHOLE.replace("export function show", "function show")),
        "without leave": ("tasks.js", WHOLE.replace("export function leave", "function leave")),
        "init fails": ("tasks.js", WHOLE.replace("init(page) {", "init(page) { throw page;")),
        "show fails": ("tasks.js", WHOLE.replace(
            "show(words) {", "show(words) { window.shows = (window.shows || 0) + 1; throw words;")),
        "show fails later": ("tasks.js", WHOLE.replace(
            "function show(words) {", "async function show(words) { await null; throw words;")),
        "heard fails": ("tasks.js", WHOLE),
        "heard fails later": ("tasks.js", WHOLE.replace(
            "minute(function () {", "minute(async function () { await null;")),
        "missed fails": ("tasks.js", UNANSWERED.replace(
            MINUTE, "page.minute(null, function (trouble) { throw trouble; });")),
        "missed fails later": ("tasks.js", UNANSWERED.replace(
            MINUTE, "page.minute(null, async function (trouble) { await null; throw trouble; });")),
        "pressed fails": ("tasks.js", WHOLE.replace(
            MINUTE, MINUTE.replace("page.minute", "page.keys"))),
        "pressed fails later": ("tasks.js", WHOLE.replace(
            MINUTE, MINUTE.replace("page.minute(function () {", "page.keys(async function () {"
                                                                " await null;"))),
        "leave fails": ("tasks.js", WHOLE.replace(MINUTE, "").replace(
            "leave(over) {", "leave(over) { throw over;")),
        "the timeline": ("timeline.js", None),
        "none": ("tasks.js", UNANSWERED.replace(MINUTE, "page.minute(function () {});")),
    }
    SHOWN = [name for name in FAULTS if name not in ("leave fails", "the timeline", "none")]

    STEPS = """
    function broken(name) {
      const section = byId("view-" + name);
      return { says: section.innerText.trim(), role: Array.from(section.children).filter(
        function (part) { return !part.hidden; }).map(function (part) {
          return part.getAttribute("role"); }) };
    }
    await begun();
    await sleep(500);
    seen.first = sight();
    seen.bars = document.querySelectorAll("#bars .bar").length;
    seen.tasks = await chosen("Tasks");
    for (const sign of ["j", "k"]) {
      document.activeElement.dispatchEvent(new KeyboardEvent("keydown",
        { key: sign, bubbles: true }));
      await sleep(100);
    }
    seen["view-tasks"] = broken("tasks");
    seen.ran = document.body.id === "ran";
    seen.listed = document.querySelectorAll("#open .task").length;
    seen.timeline = await chosen("Timeline");
    seen["view-timeline"] = broken("timeline");
    await chosen("Tasks");
    seen.twice = broken("tasks");
    seen.other = await after(function () {
      byId("job").value = "globex";
      byId("job").dispatchEvent(new Event("change"));
    });
    seen.shows = window.shows;
    seen.hears = window.hears || 0;
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.tasks.draft("acme", cls.task, "It is attached.")

    @classmethod
    def load(cls):
        cls.pages = {}
        for cls.fault, (name, text) in cls.FAULTS.items():
            with mock.patch.dict(page.FILES):
                if text is None:
                    del page.FILES[f"/page/{name}"]
                cls.pages[cls.fault] = cls.opened()

    @classmethod
    def sent(cls, name, data):
        broken, text = cls.FAULTS[cls.fault]
        return data if name != broken else text.encode()

    def test_a_view_whose_file_is_missing_says_so_and_the_others_work(self):
        """So does a view with any other fault. The page is signed in, and the row says how many
        drafts are ready."""
        for fault in self.SHOWN:
            seen = self.pages[fault]
            with self.subTest(fault=fault):
                self.assertEqual(seen["view-tasks"], {"says": UNLOADED, "role": ["alert"]})
                self.assertEqual((seen["tasks"]["views"], seen["tasks"]["title"]),
                                 (["view-tasks"], "Acme Ltd, Tasks"))
                self.assertEqual((seen["first"]["views"], seen["bars"]), (["view-timeline"], 1))
                self.assertEqual((seen["timeline"]["views"], seen["timeline"]["title"]),
                                 (["view-timeline"], DAYLONG))
                self.assertEqual(seen["timeline"]["row"], row(ready=1))

    def test_a_file_that_lacks_one_of_the_functions_is_not_run(self):
        for fault, ran in (("without init", False), ("without show", False),
                           ("without leave", False), ("show fails", True)):
            with self.subTest(fault=fault):
                self.assertEqual(self.pages[fault]["ran"], ran)

    def test_the_sentence_stands_there_once_however_often_the_view_is_chosen(self):
        for fault in self.SHOWN:
            seen = self.pages[fault]
            with self.subTest(fault=fault):
                self.assertEqual(seen["twice"], seen["view-tasks"])
                self.assertEqual(seen["other"]["title"], "globex, Tasks")

    def test_a_view_that_has_failed_is_not_called_any_more(self):
        """Neither is it shown again, nor does it hear another answer or another key."""
        self.assertEqual(self.pages["show fails"]["shows"], 1)
        self.assertEqual({fault: seen["hears"] for fault, seen in self.pages.items()
                          if seen["hears"]}, {"heard fails": 1, "heard fails later": 1,
                                              "pressed fails": 1, "pressed fails later": 1})

    def test_a_view_that_gives_nothing_to_hear_that_no_answer_came_is_whole(self):
        self.assertNotIn(UNLOADED, self.pages["none"]["view-tasks"]["says"])
        self.assertNotIn(UNLOADED, self.pages["none"]["twice"]["says"])

    def test_a_view_that_fails_when_it_is_left_does_not_keep_the_person_in_it(self):
        """It says so once it is chosen again."""
        seen = self.pages["leave fails"]
        self.assertNotIn(UNLOADED, seen["view-tasks"]["says"])
        self.assertEqual((seen["timeline"]["views"], seen["timeline"]["title"]),
                         (["view-timeline"], DAYLONG))
        self.assertEqual(seen["twice"], {"says": UNLOADED, "role": ["alert"]})

    def test_the_tasks_are_shown_where_the_timeline_is_missing(self):
        seen = self.pages["the timeline"]
        self.assertEqual((seen["first"]["views"], seen["view-timeline"]["says"]),
                         (["view-timeline"], UNLOADED))
        self.assertEqual((seen["tasks"]["views"], seen["listed"]), (["view-tasks"], 1))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class BrokenWhilePlaying(Playing):
    """The timeline fails while it shows a picture, and in a page that is loaded anew while a
    recording is in the player. Both stand in its section and belong to the page."""

    STEPS = """
    const video = byId("player");
    const picture = byId("picture");
    const start = location.hash;
    function held() {
      return [picture.hasAttribute("src"), video.hasAttribute("src")];
    }
    await until("the picture of the address", function () { return !picture.hidden; });
    if (seen.picture) {
      byId("play").click();
      await until("the player", function () { return !video.hidden; });
    }
    const found = { before: held() };
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=1");
    found.says = byId("view-timeline").innerText.trim();
    found.after = held();
    found.views = (await chosen("Tasks")).views;
    found.listed = document.querySelectorAll("#open .task").length;
    if (!seen.picture) {
      seen.picture = found;
      history.replaceState(null, "", start);
      await again();
    }
    seen.recording = found;
    """

    @classmethod
    def sent(cls, name, data):
        show = b"function show(words) {"
        assert name != "timeline.js" or data.count(show) == 1
        return data.replace(show, show + b' if (words.at === "1") { throw words; }')

    def test_nothing_of_its_picture_and_its_recording_stays_and_the_others_work(self):
        for name, before in (("picture", [True, False]), ("recording", [False, True])):
            with self.subTest(held=name):
                self.assertEqual(self.seen[name], {
                    "before": before, "says": UNLOADED, "after": [False, False],
                    "views": ["view-tasks"], "listed": 1})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class BrokenLater(Playing):
    """The timeline fails in what it gave the player with a recording, at once or behind an
    `await`, and in what its `show` has begun. Each is tried in a page of its own, on which a
    moment is shown, then another one, and then a recording is played."""

    MOVED, OVER, FAILED = ("moved: function (second) {", "over: function () {",
                           "failed: function () {")
    PLAY, CHOOSE, DRAW = ("async function play(clients, at, after) {",
                          "async function choose(named, at, held, back = 0, offered = false, "
                          "calm = offered) {",
                          "function draw(stretches, sound) {")
    FAULTS = {
        "none": ("", ""),
        "moved": (MOVED, MOVED + " throw second;"),
        "moved, later": (MOVED, "moved: async function (second) { await null; throw second;"),
        "over": (OVER, OVER + " throw client;"),
        "over, later": (PLAY, PLAY + " if (after) { throw at; }"),
        "failed": (FAILED, FAILED + " throw client;"),
        "the day": (DRAW, DRAW + " throw stretches;"),
        "the first moment": (CHOOSE, CHOOSE + " throw at;"),
        "another moment": (CHOOSE, CHOOSE + " if (window.another) { throw at; }"),
    }

    STEPS = """
    const section = byId("view-timeline");
    const picture = byId("picture");
    const video = byId("player");
    function unloaded() {
      return section.innerText.indexOf("could not be loaded") >= 0;
    }
    function held() {
      return [picture.hasAttribute("src"), video.hasAttribute("src")];
    }
    await until("the picture", function () { return unloaded() || !picture.hidden; });
    window.another = true;
    await after(function () {
      location.hash = location.hash.replace(/at=(\\d+)/, function (found, at) {
        return "at=" + (Number(at) + 60);
      });
    });
    if (!unloaded()) {
      byId("play").click();
      await until("the player", function () { return unloaded() || !video.hidden; });
      /* No browser plays the recording, and each says so in its own time, which the page's
         clock does not wait for. So the steps say it here, as they say below how far the
         recording is and that it has ended. */
      video.dispatchEvent(new Event("error"));
      await until("a recording that the browser cannot play", function () {
        return unloaded() || byId("trouble").textContent;
      });
    }
    if (!unloaded()) {
      /* The recording is asked for once more. The answer is on its way when the player says how far
         the first one is and that it has ended. */
      byId("play").click();
    }
    video.dispatchEvent(new Event("timeupdate"));
    await null;
    video.dispatchEvent(new Event("ended"));
    await sleep(500);
    seen.says = section.innerText.trim();
    seen.held = held();
    seen.views = (await chosen("Tasks")).views;
    seen.listed = document.querySelectorAll("#open .task").length;
    await chosen("Timeline");
    seen.again = section.innerText.trim();
    """

    @classmethod
    def opened(cls):
        pages = {}
        for cls.fault in cls.FAULTS:
            pages[cls.fault] = super().opened()
        return pages

    @classmethod
    def sent(cls, name, data):
        whole, faulty = (text.encode() for text in cls.FAULTS[cls.fault])
        if name != "timeline.js" or not whole:
            return data
        assert data.count(whole) == 1, whole
        return data.replace(whole, faulty)

    def test_each_fault_is_put_into_a_line_that_the_script_has(self):
        """Otherwise the server fails over the script, and the page says the same of that."""
        script = Path(page.__file__).with_name("pagefiles").joinpath("timeline.js").read_text(
            encoding="utf-8")
        self.assertEqual({whole: script.count(whole) for whole, _ in self.FAULTS.values() if whole},
                         {whole: 1 for whole, _ in self.FAULTS.values() if whole})

    def test_it_says_so_and_does_nothing_more_and_the_others_work(self):
        """An answer that comes once the view has failed puts no recording into the player."""
        for fault in self.FAULTS:
            if fault != "none":
                with self.subTest(fault=fault):
                    self.assertEqual(self.seen[fault], {
                        "says": UNLOADED, "held": [False, False], "views": ["view-tasks"],
                        "listed": 1, "again": UNLOADED})

    def test_a_timeline_without_a_fault_stays_whole_through_the_same_steps(self):
        whole = self.seen["none"]
        self.assertEqual((whole["held"], whole["views"], whole["listed"]),
                         ([False, True], ["view-tasks"], 1))
        for step in ("says", "again"):
            self.assertNotIn(UNLOADED, whole[step])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class BrokenByItself(BrokenLater):
    """The timeline fails over the moment that it chooses by itself, because the address names
    none."""

    START = "job=acme&view=timeline&day=2026-03-14"
    FAULTS = {name: BrokenLater.FAULTS[name] for name in ("none", "the first moment")}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Kept(Viewed):
    """What a tab finds in its storage when it loads the page without a ticket."""

    START = "job=acme&view=tasks"

    # `KEY` stands for a key that the server knows.
    HELD = {
        "both": '{"key": "KEY", "changes": true}',
        "without a word on changes": '{"key": "KEY"}',
        "with another word on changes": '{"key": "KEY", "changes": "true"}',
        "the key alone": "KEY",
        "a text": '"KEY"',
        "a list": '["KEY"]',
        "null": "null",
        "no key": '{"changes": true}',
        "a key that is no text": '{"key": ["KEY"]}',
        "nothing": "",
    }

    STEPS = """
    const held = /*HELD*/;
    await begun();
    if (!seen.key) {
      seen.key = JSON.parse(kept()).key;
    } else {
      seen.said[seen.trying] = byId("choose").hidden ? byId("said").textContent
        : ["signed in", window.page.changes()];
    }
    seen.said = seen.said || {};
    seen.trying = Object.keys(held).filter(function (name) { return !(name in seen.said); })[0];
    if (seen.trying) {
      sessionStorage.setItem("jobos-page-key", held[seen.trying].replace("KEY", seen.key));
      await again();
    }
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*HELD*/", json.dumps(cls.HELD))

    @classmethod
    def sent(cls, name, data):
        return STAND_IN if name == "tasks.js" else data

    def test_what_is_no_key_with_its_word_on_changes_counts_as_no_key(self):
        said = self.seen["said"]
        self.assertEqual(sorted(said), sorted(self.HELD))
        self.assertEqual({name: found for name, found in said.items() if found != SIGN_IN},
                         {"both": ["signed in", True],
                          "without a word on changes": ["signed in", False],
                          "with another word on changes": ["signed in", False]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Tickets(Viewed):
    """A ticket that is opened in a tab in which the page is open already. `seen.at` counts how
    often the page was loaded."""

    START = "job=acme&day=2026-03-14"

    STEPS = """
    const early = kept();      /* before the server has answered to a ticket */
    function found() {
      return Object.assign(sight(), { leaving: seen.leaving, early: early, kept: kept(),
        choose: !byId("choose").hidden, stamp: window.stamp || null,
        tasks: document.querySelectorAll("#open .task").length });
    }
    await begun();
    await sleep(500);
    seen.at = (seen.at || 0) + 1;
    if (seen.at === 1) {
      /* What the page holds here is to be nowhere afterward. */
      await chosen("Tasks");
      window.stamp = "the first document";
      seen.first = found();
      await ticket("ticket=/*SPENT*/&job=acme&view=tasks");
    }
    if (seen.at === 2) {
      seen.spent = found();
      seen.nowhere = await opened("job=acme&view=tasks");
      /* The same in a tab that still keeps a key and loads the page with a ticket. */
      sessionStorage.setItem("jobos-page-key", seen.first.kept);
      history.replaceState(null, "", "#ticket=/*SPENT*/&job=acme&view=tasks");
      await again();
    }
    if (seen.at === 3) {
      seen.held = found();
      await ticket("ticket=/*SECOND*/&job=acme&view=tasks&task=" + WHO.task);
    }
    if (seen.at === 4) {
      seen.second = found();
      window.stamp = "the fourth document";
      await ticket("ticket=/*THIRD*/&job=globex");
    }
    seen.third = found();
    """

    @classmethod
    def steps(cls):
        access = cls.service.page
        spent, second, third = (access.ticket() for _ in range(3))
        assert access.exchange(spent)
        return (cls.STEPS.replace("/*SPENT*/", spent).replace("/*SECOND*/", second)
                .replace("/*THIRD*/", third))

    def test_a_spent_ticket_signs_a_tab_out_that_was_signed_in(self):
        """The page says why, and nothing of the earlier sign-in is on it or in the tab."""
        first = self.seen["first"]
        self.assertEqual((first["choose"], first["tasks"]), (True, 1))
        self.assertTrue(first["kept"])
        for name in ("spent", "held"):
            with self.subTest(step=name):
                self.assertEqual(self.seen[name], {
                    "words": {"job": "acme", "view": "tasks"}, "views": [], "row": None,
                    "current": [], "title": "A day of recording",
                    "tab": "JobOS: a day of recording", "said": USED, "place": None,
                    "leaving": None, "early": None, "kept": None, "choose": False, "stamp": None,
                    "tasks": 0})

    def test_the_page_never_goes_back_to_a_key_that_it_had(self):
        """Not even for an address without a ticket that is opened in the same tab afterward."""
        self.assertEqual((self.seen["nowhere"]["views"], self.seen["nowhere"]["said"]), ([], USED))

    def test_a_ticket_begins_a_clean_page_in_a_tab_that_is_signed_in(self):
        """It is a new document with a key of its own, which shows what the address names."""
        second, third = self.seen["second"], self.seen["third"]
        self.assertEqual(self.seen["at"], 5)
        for found, words in (
                (second, {"job": "acme", "view": "tasks", "task": str(self.task)}),
                (third, {"job": "globex", "view": "timeline"})):
            with self.subTest(words=words):
                self.assertEqual((found["words"], found["views"], found["choose"]),
                                 (words, [f"view-{words['view']}"], True))
                self.assertEqual((found["leaving"], found["early"], found["stamp"]),
                                 (None, None, None))
        self.assertEqual(second["tasks"], 1)
        keys = [json.loads(self.seen[name]["kept"])["key"]
                for name in ("first", "second", "third")]
        self.assertEqual(len(set(keys)), 3)

    def test_no_ticket_stays_in_the_address(self):
        for name in ("spent", "held", "second", "third"):
            self.assertNotIn("ticket", self.seen[name]["words"], name)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Clocks(Viewed):
    """`clock.js` where no job was chosen: by the clock of the browser, which is that of UTC here.
    A test that asks when a clock is changed gives it one that is."""

    TURN = DAY + 3 * 3600 + 1234

    STEPS = """
    const clock = await import("/page/clock.js");
    const day = /*DAY*/;
    const turn = /*TURN*/;
    seen.whose = clock.whose();
    seen.days = [clock.dayOf(day), clock.dayOf(day - 1), clock.dayOf(),
      clock.startOf("2026-03-14"), clock.moved("2026-03-01", -1), clock.moved("2026-12-31", 1)];
    seen.today = new Date().toISOString().slice(0, 10);
    seen.none = [null, "", "2026-02-30", "2026-3-14", "today"].map(clock.startOf);
    seen.steady = [clock.offset(day), clock.turns(day, day + 86400)];
    /* A clock that no place has: at that moment it is put back by one second. */
    function changed(moment) {
      return moment < turn ? 0 : -1;
    }
    seen.turns = [[day, day + 86400], [turn - 1, turn + 1], [turn - 0.5, turn + 0.5],
      [turn, day + 86400], [day, turn]].map(function (stretch) {
        return clock.turns(stretch[0], stretch[1], changed);
      });
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*TURN*/", str(cls.TURN))

    def test_a_day_is_known_by_its_date_and_its_first_second(self):
        self.assertEqual(self.seen["days"], ["2026-03-14", "2026-03-13", self.seen["today"], DAY,
                                             "2026-02-28", "2027-01-01"])
        self.assertEqual(self.seen["none"], [None] * 5, "none of these is a day")

    def test_it_says_whose_clock_it_is(self):
        self.assertEqual(self.seen["whose"], "Times are this browser's clock.")

    def test_a_change_of_the_offset_is_found_to_the_second(self):
        self.assertEqual(self.seen["steady"], [0, []])
        self.assertEqual(self.seen["turns"], [[self.TURN]] * 3 + [[], []],
                         "a stretch that begins or ends with the change has one offset")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoAnswer(Viewed):
    """The server stops answering while one of its earlier answers is still on its way. The page
    asks by itself here, once a minute: at the first minute what the readers reported takes
    seventy seconds, and from then on nothing is answered."""

    START = "job=acme&view=tasks"

    STEPS = """
    await until("the task", function () { return document.querySelector("#open .task"); });
    let late = 0;
    window.fetch = function (address, more) {
      if (late) {
        return Promise.reject(new TypeError("no answer"));
      }
      if (String(address).indexOf("/reader?") < 0) {
        return real.call(window, address, more);
      }
      late = 1;
      return sleep(70000).then(function () {
        late = 2;
        return real.call(window, address, more);
      });
    };
    seen.said = [];
    for (const wait of [60000, 60000, 15000]) {
      await sleep(wait);
      seen.said.push([late, byId("awaited").textContent]);
    }
    """

    BUDGET = 180_000

    def test_an_answer_from_before_does_not_take_the_sentence_away(self):
        self.assertEqual(self.seen["said"], [[1, ""], [1, UNREACHABLE], [2, UNREACHABLE]])


if __name__ == "__main__":
    unittest.main()
