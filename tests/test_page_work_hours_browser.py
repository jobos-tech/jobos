"""The hours of a week and of a month, and one piece of work over its days, in a headless Chrome.

The week is that of the invented Tuesday (`tests/work_case.py`), with the pieces and the minutes of
an ordinary one. The page is driven as in `tests/test_page_work_browser.py`.
"""

import unittest
from datetime import date, timedelta

from jobos.server import work_names
from tests import work_case
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNREACHABLE
from tests.test_page_work_browser import (
    MARKUP, MINUTE, WHOLE_DAY, Answered, Sized, answer, loose, titled)
from tests.test_page_work_changes_browser import BACK, Changed
from tests.work_case import DESK, at
from tests.work_laid import laid

MONDAY = date(2026, 3, 9)
WAITS = "The hours are being worked out. That can take some seconds."
RULES, PHOTOS = work_case.PIECES[0][0], work_case.PIECES[3][0]

# The minutes of each piece from Monday to Friday, by its number.
WEEK = {
    14: ("Booking rules for returns", (100, 170, 35, 0, 125)),
    16: ("Count of the north shelves", (0, 80, 145, 60, 0)),
    12: ("Stock report for February", (185, 0, 65, 0, 0)),
    19: ("Update of the test server", (0, 67, 48, 0, 90)),
    21: ("Training for the new handsets", (0, 0, 0, 155, 0)),
    9: ("Mail and small requests", (42, 18, 31, 26, 22)),
    22: ("Delivery notes, no number", (0, 0, 0, 95, 0)),
    11: ("Weekly planning", (0, 35, 0, 0, 0)),
    7: ("News and private mail", (12, 0, 15, 0, 0)),
}
NAMELESS = (14, 9, 22, 0, 6)
SAID = {(14, 0): "Collected how returns are booked today.",
        (14, 1): "Wrote the exception for damaged goods into the rules.",
        (9, 1): "Answered three requests."}


def lasting(minutes, start):
    """A stretch of so many minutes from a moment on."""
    return {"from": start, "to": start + minutes * MINUTE, "minutes": minutes, "clients": [DESK],
            "gaps": []}


def old(title, count, words="", film="kept", **more):
    """The answer for a piece that had 20 minutes on each of so many days, the last of them long
    ago. What it says of a day and of the screen is `words`."""
    last = at("08:00") - 400 * WHOLE_DAY
    days = [{"day": str(date(2025, 2, 3) - timedelta(days)), "minutes": 20,
             "sentences": [{"text": words, "writer": "pass", "at": last, "piece": 7}][:bool(words)],
             "stretches": [lasting(20, last - days * WHOLE_DAY)]} for days in range(count)]
    return {"piece": {"id": 7, "title": title, "was": "February numbers", "counts": True,
                      "writer": "person", "minutes": 900, "days": days,
                      "joined": [{"id": 9, "title": title if words else "News"}], **more},
            "stopped": {**lasting(20, last), "at": last + 19 * MINUTE, "client": DESK,
                        "head": words or None, "sentence": words or None, "film": film},
            "others": []}


def week():
    """The days of the week in the form of the answers for them."""
    days = {}
    for place in range(5):
        start, pieces = at("08:00"), []
        for number, (title, minutes) in WEEK.items():
            if minutes[place]:
                told = [SAID[number, place]] if (number, place) in SAID else []
                pieces.append(titled(title, lasting(minutes[place], start), number=number,
                                     counts=number != 7, told=told))
                start += minutes[place] * MINUTE
        unnamed = [{**loose("08:00-08:10"), **lasting(NAMELESS[place], start)}]
        days[f"2026-03-{9 + place:02}"] = answer(pieces, unnamed if NAMELESS[place] else [])
    return days


KEPT = """
    /* What stands there while the answer to this is kept back for more than a minute. */
    async function kept(act) {
      let release;
      held = new Promise(function (resolve) { release = resolve; });
      await act();
      await sleep(70000);
      const now = shown();
      held = null;
      release();
      await sleep(500);
      return now;
    }
"""


class Hours(Answered):
    """A page that is opened on a week."""

    START = "job=acme&view=work&week=2026-03-13"
    BUDGET = 1_000_000
    NAMED = False
    DAYS = week()

    @classmethod
    def records(cls):
        super().records()
        cls.instead(type(cls.store.work), "hours", cls.hours)

    @classmethod
    def hours(cls, job, first, last, by, settings, now):
        """In the place of `Work.hours`: what the days have that `Answered` gives."""
        days = [cls.day(job, first + timedelta(number), by, settings, now)
                for number in range((last - first).days + 1)]
        pieces = {}
        for place, day in enumerate(days):
            for one in day["pieces"]:
                piece = pieces.setdefault(one["id"], {
                    **{key: one[key] for key in ("id", "title", "counts")}, "sum": 0,
                    "minutes": [0] * len(days), "sentences": [[] for _ in days]})
                piece["minutes"][place] = one["minutes"]
                piece["sentences"][place] = one["sentences"]
                piece["sum"] += one["minutes"]
        return {"days": [day["day"] for day in days],
                "pieces": sorted(pieces.values(), key=lambda one: (not one["counts"], -one["sum"])),
                **{name: [day["sums"][name] for day in days]
                   for name in ("work", "no_work", "unnamed", "out")},
                **({"coming": True} if str(last) == cls.COMING else {})}

    COMING = "2026-03-22"
    """The last day of the week of which a computer has recorded what is not here yet."""

    BEFORE = KEPT + """
    /* What is written to the clipboard, and whether the browser lets the page do that. */
    const copied = [];
    let copies = true;
    Object.defineProperty(navigator, "clipboard", { value: { writeText: function (text) {
      if (!copies) {
        return Promise.reject(new Error("not allowed"));
      }
      copied.push(text);
      return Promise.resolve();
    } } });
    function press(says) {
      return Array.from(document.querySelectorAll("#view-work button")).find(function (one) {
        return one.textContent === says || one.getAttribute("aria-label") === says;
      }).click();
    }
    /* The table by its cells. */
    function rows() {
      return Array.from(document.querySelectorAll("#view-work tr")).map(function (row) {
        return Array.from(row.cells).map(function (cell) { return cell.innerText; });
      });
    }
    /* The buttons over the list, with the one that is chosen, and what the field is called. */
    function head() {
      return Array.from(document.querySelectorAll("#view-work .days button")).filter(
        function (one) { return one.getClientRects().length; }).map(function (one) {
          return (one.getAttribute("aria-label") || one.textContent) +
            (one.getAttribute("aria-pressed") === "true" ? ", chosen" : "");
        }).concat(document.querySelector("#view-work label").textContent);
    }
    """


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Week(Hours):
    STEPS = """
    seen.week = shown();
    seen.rows = rows();
    seen.head = [head()];
    seen.asked = [works()];
    press("Copy the table");
    await sleep(100);
    seen.said = Array.from(document.querySelectorAll("#view-work .controls button")).map(
      function (one) { return one.textContent; }).concat(byId("copied").textContent);
    press("Copy with sentences");
    await sleep(2500);
    copies = false;
    press("Copy the table");
    await sleep(100);
    seen.copied = copied;
    seen.denied = [stands("#view-work .trouble"), getSelection().toString()];

    seen.before = await then(function () { press("The week before"); });
    seen.only = asked.map(function (one) { return one[0]; });
    seen.asked.push(works());
    seen.later = [];
    for (let one = 0; one < 3; one += 1) {
      seen.later.push(await then(function () { press("The week after"); }));
    }
    seen.field = await then(function () {
      byId("work-day").value = "2026-03-10";
      byId("work-day").dispatchEvent(new Event("change", { bubbles: true }));
    });
    works();
    seen.day = await then(function () { press("Day"); });
    seen.head.push(head());
    seen.asked.push(works());
    seen.again = await then(function () { press("Week"); });
    seen.asked.push(works());
    seen.number = await then(function () { document.querySelector("td a").click(); });
    seen.back = await then(function () { history.back(); });
    answers = false;
    seen.vain = await then(function () { press("The week before"); });
    """

    def test_the_week_is_a_table_of_the_pieces_and_the_days(self):
        """A Saturday and a Sunday without time are left out."""
        week = self.seen["week"]
        self.assertEqual(self.seen["rows"], [row.strip().split(" | ") for row in """
            Piece of work | Mon 9 | Tue 10 | Wed 11 | Thu 12 | Fri 13 | Sum
            Booking rules for returns | 1:40 | 2:50 | 0:35 | – | 2:05 | 7:10
            Count of the north shelves | – | 1:20 | 2:25 | 1:00 | – | 4:45
            Stock report for February | 3:05 | – | 1:05 | – | – | 4:10
            Update of the test server | – | 1:07 | 0:48 | – | 1:30 | 3:25
            Training for the new handsets | – | – | – | 2:35 | – | 2:35
            Mail and small requests | 0:42 | 0:18 | 0:31 | 0:26 | 0:22 | 2:19
            Delivery notes, no number | – | – | – | 1:35 | – | 1:35
            Weekly planning | – | 0:35 | – | – | – | 0:35
            Work | 5:27 | 6:10 | 5:24 | 5:36 | 3:57 | 26:34
            No work | 0:12 | – | 0:15 | – | – | 0:27
            Without a name | 0:14 | 0:09 | 0:22 | – | 0:06 | 0:51""".strip().splitlines()])
        self.assertEqual((week["all"][:2], week["all"][-2:]), (
            ["26 h 34 min of work in 8 pieces.",
             "A number opens its day, and a title its piece of work."],
            ["Copy the table", "Copy with sentences"]))
        self.assertEqual((week["title"], week["words"]), (
            "Acme Ltd, Work from March 9 to 15",
            {"job": "acme", "view": "work", "week": "2026-03-13"}))
        self.assertEqual(week["above"], [], "only a day has its Timeline")

    def test_the_week_is_asked_for_from_monday_on(self):
        self.assertEqual(self.seen["asked"], [
            [["/hours", {"from": "2026-03-09", "to": "2026-03-15"}]],
            [["/hours", {"from": "2026-03-02", "to": "2026-03-08"}]],
            [["", {"day": "2026-03-10"}]],
            [["/hours", {"from": "2026-03-09", "to": "2026-03-15"}]]])
        self.assertEqual(self.seen["only"], ["/hours"], "and nothing else is asked for")

    def test_a_number_is_a_link_to_its_day_and_a_title_to_its_piece(self):
        """The piece keeps the week in its address, for the way back."""
        links = self.seen["week"]["links"]
        self.assertEqual(links[:9], [
            *([text, {"job": "acme", "view": "work", "date": day}] for text, day in (
                ("Mon 9", "2026-03-09"), ("Tue 10", "2026-03-10"), ("Wed 11", "2026-03-11"),
                ("Thu 12", "2026-03-12"), ("Fri 13", "2026-03-13"))),
            [RULES, {"job": "acme", "view": "work", "piece": "14", "week": "2026-03-13"}],
            *([text, {"job": "acme", "view": "work", "date": day}] for text, day in (
                ("1:40", "2026-03-09"), ("2:50", "2026-03-10"), ("0:35", "2026-03-11")))])
        self.assertEqual((self.seen["number"]["title"], self.seen["back"]["title"]), (
            "Acme Ltd, Work on Monday, March 9, 2026", "Acme Ltd, Work from March 9 to 15"))

    def test_the_table_is_copied_with_tabs_and_whole_dates(self):
        """An empty cell stays empty, so that a program can add up the column."""
        table, _ = self.seen["copied"]
        rows = [row.split("\t") for row in table.split("\n")]
        self.assertEqual(rows[:3], [
            ["Piece of work", "2026-03-09", "2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13",
             "Sum"],
            [RULES, "1:40", "2:50", "0:35", "", "2:05", "7:10"],
            ["Count of the north shelves", "", "1:20", "2:25", "1:00", "", "4:45"]])
        self.assertEqual(rows[-3:], [
            ["Work", "5:27", "6:10", "5:24", "5:36", "3:57", "26:34"],
            ["No work", "0:12", "", "0:15", "", "", "0:27"],
            ["Without a name", "0:14", "0:09", "0:22", "", "0:06", "0:51"]])
        self.assertEqual({len(row) for row in rows}, {7})

    def test_with_sentences_there_is_a_line_for_each_day_and_piece_of_work(self):
        _, report = self.seen["copied"]
        rows = report.split("\n")
        self.assertEqual(rows[:5], [
            "Monday, March 9, 2026: Booking rules for returns, 1 h 40 min. Collected how returns "
            "are booked today.",
            "Monday, March 9, 2026: Stock report for February, 3 h 05 min.",
            "Monday, March 9, 2026: Mail and small requests, 42 min.",
            "Tuesday, March 10, 2026: Booking rules for returns, 2 h 50 min. Wrote the exception "
            "for damaged goods into the rules.",
            "Tuesday, March 10, 2026: Count of the north shelves, 1 h 20 min."])
        self.assertEqual(len(rows), 20)
        self.assertNotIn("News", report, "no work is in no report")

    def test_the_button_says_that_it_copied_and_the_page_when_it_could_not(self):
        self.assertEqual(self.seen["said"], ["Copied", "Copy with sentences",
                                             "The text is on the clipboard."])
        [trouble], marked = self.seen["denied"]
        self.assertIn("The text is selected", trouble)
        self.assertEqual(marked, self.seen["copied"][0])

    def test_the_arrows_and_the_field_lead_from_week_to_week(self):
        self.assertEqual(self.seen["head"], [
            ["Day", "Week, chosen", "Month", "The week before", "The week after",
             "A day of the week"],
            ["Day, chosen", "Week", "Month", "The day before", "The day after", "Day"]])
        before, (here, later, last) = self.seen["before"], self.seen["later"]
        self.assertEqual([one["words"]["week"] for one in (before, here, later)],
                         ["2026-03-06", "2026-03-13", "2026-03-20"])
        self.assertEqual(before["all"], [
            "Nothing was recorded from March 2 to 8.", "February 23 to March 1", "March 9 to 15"])
        self.assertEqual(later["all"], [
            "Nothing from March 16 to 22 is here yet. What is recorded now shows here within about "
            "ten minutes.", "March 9 to 15", "March 23 to 29"])
        self.assertEqual(last["all"][0], "Nothing was recorded from March 23 to 29.")
        self.assertEqual(self.seen["field"]["all"], self.seen["week"]["all"])

    def test_day_and_week_lead_to_each_other(self):
        self.assertEqual((self.seen["day"]["title"], self.seen["day"]["words"]), (
            "Acme Ltd, Work on Tuesday, March 10, 2026",
            {"job": "acme", "view": "work", "date": "2026-03-10"}))
        self.assertEqual(self.seen["again"]["words"]["week"], "2026-03-10")

    def test_without_an_answer_there_is_no_table(self):
        vain = self.seen["vain"]
        self.assertEqual((vain["said"], vain["all"], vain["title"]),
                         (UNREACHABLE, [], "Acme Ltd, Work from March 2 to 8"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Month(Hours):
    """A month takes the server some seconds. A title there begins like a formula, and one is
    markup."""

    START = "job=acme&view=work&date=2026-02-10"
    DAYS = {**week(),
            "2026-03-14": answer([titled("=SUM(A1)", lasting(30, at("08:00")), number=30)]),
            "2026-03-31": answer([titled(MARKUP, lasting(60, at("08:00")), number=31)])}

    STEPS = """
    /* What stands there while no answer has come yet, also when the minute goes by. */
    async function waits(act) {
      const { all, title } = await kept(act);
      return [title].concat(all);
    }
    works();
    seen.waits = [await waits(function () { press("Month"); }), works()];
    seen.none = shown();
    seen.march = await then(function () { press("The month after"); });
    seen.rows = rows();
    seen.head = head();
    seen.asked = [works()];
    press("Copy the table");
    await sleep(100);
    seen.copied = copied[0].split("\\n").map(function (row) { return row.split("\\t")[0]; });
    seen.words = [];
    for (const says of ["The month before", "The month before", "The month after"]) {
      seen.words.push((await then(function () { press(says); })).words.month);
    }
    seen.asked.push(works());

    /* Another one is chosen while the server works the hours out, and then a day. */
    await kept(async function () {
      press("The month after");
      await sleep(100);
      press("Day");
    });
    seen.left = shown();
    /* From one day to the next the list stays, and the keyboard's place goes with its link. */
    const [link] = document.querySelectorAll(".beside a");
    link.focus();
    seen.stays = (await kept(function () { link.click(); })).all;
    seen.next = [shown().all[0], document.activeElement.id];
    await then(function () { press("Month"); });
    seen.waits.push(await waits(function () { press("Day"); }));
    """

    def test_a_month_says_that_it_is_being_worked_out(self):
        month, asked, day = self.seen["waits"]
        self.assertEqual((month, day), (["Acme Ltd, Work from February 1 to 28", WAITS],
                                        ["Acme Ltd, Work on Saturday, February 28, 2026", WAITS]))
        self.assertEqual(asked, [["/hours", {"from": "2026-02-01", "to": "2026-02-28"}]])
        self.assertEqual(self.seen["none"]["all"], [
            "Nothing was recorded from February 1 to 28.", "January 1 to 31", "March 1 to 31"])

    def test_the_month_is_the_same_table_with_the_days_of_the_week_and_whatever_has_time(self):
        march = self.seen["march"]
        self.assertEqual(march["title"], "Acme Ltd, Work from March 1 to 31")
        head = self.seen["rows"][0]
        self.assertEqual((len(head), head[:4], head[-1]), (
            2 + 22 + 1, ["Piece of work", "Mon 2", "Tue 3", "Wed 4"], "Sum"))
        self.assertIn("Sat 14", head)
        self.assertNotIn("Sun 15", head)
        self.assertEqual(self.seen["asked"][0], [
            ["/hours", {"from": "2026-03-01", "to": "2026-03-31"}]])

    def test_the_arrows_lead_from_month_to_month(self):
        self.assertEqual(self.seen["head"], [
            "Day", "Week", "Month, chosen", "The month before", "The month after",
            "A day of the month"])
        self.assertEqual(self.seen["words"], ["2026-02-28", "2026-01-31", "2026-02-01"])
        self.assertEqual([words["from"] for _, words in self.seen["asked"][1]],
                         ["2026-02-01", "2026-01-01", "2026-02-01"])

    def test_a_title_that_begins_like_a_formula_is_no_formula_where_it_is_pasted(self):
        """On the page it stands as it is."""
        self.assertIn("'=SUM(A1)", self.seen["copied"])
        self.assertIn("=SUM(A1)", [row[0] for row in self.seen["rows"]])

    def test_a_title_is_text(self):
        self.assertIn(MARKUP, [row[0] for row in self.seen["rows"]])
        self.assertEqual(self.seen["march"]["tab"], "JobOS: Acme Ltd, Work from March 1 to 31")

    def test_the_answer_for_a_month_that_was_left_does_nothing(self):
        self.assertEqual(self.seen["left"]["title"], "Acme Ltd, Work on Sunday, March 1, 2026")

    def test_a_day_stays_until_the_next_one_is_there(self):
        self.assertEqual(self.seen["stays"], self.seen["left"]["all"])
        self.assertEqual(self.seen["next"], [
            "Nothing was recorded on Saturday, February 28, 2026.", "title"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Bare(Hours):
    """Weeks without a piece that counts."""

    START = "job=acme&view=work&week=2026-03-02"
    DAYS = {"2026-03-02": answer(unnamed=[loose("08:00-08:10")]),
            "2026-03-10": answer([titled("News", lasting(65, at("08:00")), counts=False)]),
            "2026-03-21": answer(out=[{**loose("08:00-08:10"), "head": "Mail"}])}

    STEPS = """
    seen.weeks = [[shown().all[0], rows()]];
    for (let one = 0; one < 2; one += 1) {
      const now = await then(function () { press("The week after"); });
      seen.weeks.push([now.all[0], rows()]);
    }
    works();
    await opened("job=acme&view=work&week=2023-12-31");
    seen.early = works();
    """

    def test_a_week_without_a_piece_that_counts_says_what_it_has(self):
        nothing, dash = ["–"] * 6, "–"
        self.assertEqual([[said, rows[1:]] for said, rows in self.seen["weeks"]], [
            ["10 min without a name.",
             [["Work", *nothing], ["Without a name", "0:10", dash, dash, dash, dash, "0:10"]]],
            ["No work on these days.",
             [["Work", *nothing], ["No work", dash, "1:05", dash, dash, dash, "1:05"]]],
            ["No work on these days.", [["Work", *nothing]]]])

    def test_a_week_of_an_earlier_year_begins_on_its_monday(self):
        self.assertEqual(self.seen["early"], [
            ["/hours", {"from": "2023-12-25", "to": "2023-12-31"}]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LateInAMonth(Hours):
    """The table of a month is wider than its room, and what was done last stands far from its first
    day."""

    START = "job=acme&view=work&date=2026-03-12"

    STEPS = """
    document.body.style.width = "700px";
    function today(day) {
      const moment = new Date(day + "T12:00:00Z").getTime();
      Date.now = function () { return moment; };
    }
    function room() {
      return document.querySelector("#view-work .table");
    }
    /* The days in sight: those of which the column lies between the titles and the sums. */
    function inSight() {
      const cells = Array.from(room().querySelectorAll("thead th"));
      const boxes = cells.map(function (cell) { return cell.getBoundingClientRect(); });
      return cells.filter(function (cell, index) {
        return index && index < cells.length - 1 && boxes[index].left >= boxes[0].right - 1 &&
          boxes[index].right <= boxes[cells.length - 1].left + 1;
      }).map(function (cell) { return cell.textContent; });
    }
    seen.opens = {};
    for (const day of ["2026-03-13", "2026-03-29", "2026-03-31", "2026-03-03", "2026-03-01"]) {
      today(day);
      await then(function () { press("Day"); });
      await then(function () { press("Month"); });
      seen.opens[day] = inSight();
    }
    seen.whole = [room().scrollWidth > room().clientWidth, window.scrollY];

    /* The person moves it, and a minute goes by. */
    today("2026-03-31");
    await then(function () { press("Day"); });
    await then(function () { press("Month"); });
    room().scrollLeft = 7;
    await sleep(70000);
    seen.stays = room().scrollLeft;
    await then(function () { press("The month before"); });
    today("2026-04-14");
    await then(function () { press("The month after"); });
    seen.over = inSight();
    """

    def test_a_month_opens_with_the_day_of_today_beside_the_sums(self):
        opens = self.seen["opens"]
        self.assertEqual({day: found[-1] for day, found in opens.items() if day > "2026-03-09"},
                         {"2026-03-13": "Fri 13", "2026-03-31": "Tue 31",
                          "2026-03-29": "Fri 27"}, "a Sunday without time has no column")
        self.assertTrue(all(len(found) > 2 for found in opens.values()), opens)
        self.assertEqual(self.seen["whole"], [True, 0], "the window stays where it is")

    def test_it_begins_with_its_first_day_where_that_of_today_is_in_sight_then(self):
        for day in ("2026-03-03", "2026-03-01"):
            self.assertEqual(self.seen["opens"][day][0], "Mon 2", day)

    def test_a_month_that_is_over_begins_with_its_first_day(self):
        self.assertEqual(self.seen["over"][0], "Mon 2")

    def test_it_stays_where_the_person_has_moved_it(self):
        self.assertEqual(self.seen["stays"], 7)


class Room(Hours, Sized):
    """A week with the longest title, in a window that is narrower than its table."""

    DAYS = {**week(), "2026-03-14": answer([titled(Sized.LONG, lasting(30, at("08:00")),
                                                   number=30)])}

    STEPS = """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    copies = false;
    press("Copy with sentences");
    await sleep(100);
    const wide = /*PAGE*/ || document.documentElement.clientWidth;
    const room = document.querySelector("#view-work .table");
    const its = room.getBoundingClientRect();
    seen.page = [document.documentElement.scrollWidth <= document.documentElement.clientWidth,
                 its.left >= 0, its.right <= wide, room.scrollWidth > room.clientWidth];
    /* What the keyboard brings into sight is not behind the titles or the sums, and those stay. */
    seen.behind = [];
    for (const link of room.querySelectorAll("thead a, td a")) {
      link.focus();
      const at = link.getBoundingClientRect();
      const row = link.closest("tr").cells;
      const ends = [row[0].getBoundingClientRect(), row[row.length - 1].getBoundingClientRect()];
      const stands = [its.left, ends[0].left, ends[0].right, at.left, at.right, ends[1].left,
                      ends[1].right, its.right].map(Math.round);
      if (Math.abs(stands[0] - stands[1]) > 1 || stands[2] > stands[3] ||
          stands[4] > stands[5] || Math.abs(stands[6] - stands[7]) > 1) {
        seen.behind.push([link.textContent].concat(stands));
      }
    }
    const links = room.querySelectorAll("thead a, td a");
    seen.links = links.length;
    /* A browser does not show the focus of a link on which a pointer is pressed. */
    const matches = Element.prototype.matches;
    Element.prototype.matches = function (selector) {
      return selector !== ":focus-visible" && matches.call(this, selector);
    };
    room.scrollLeft = 0;
    links[5].focus({ preventScroll: true });
    seen.pointed = [links[5].textContent, room.scrollLeft];
    """

    def keeps(self):
        self.assertEqual(self.seen["page"], [True] * 4)
        self.assertEqual((self.seen["behind"], self.seen["links"]), ([], 39))
        self.assertEqual(self.seen["pointed"], ["Sat 14", 0], "the press would miss its link")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NarrowRoom(Room):
    PAGE = 360

    def test_the_table_is_moved_within_its_own_room_at_360_pixels(self):
        self.keeps()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class EnlargedRoom(Room):
    WINDOW = (683, 384)

    def test_the_table_is_moved_within_its_own_room_at_200_percent(self):
        self.keeps()


class Pieces(Changed):
    """Steps that a page on a piece of work has beside those of its class."""

    BEFORE = KEPT + """
    function linked(text) {
      return Array.from(document.querySelectorAll("#view-work a")).find(function (one) {
        return one.getClientRects().length && plain(one.textContent) === text;
      });
    }
    async function followed(text) {
      const link = linked(text);
      link.focus();
      await after(function () { link.click(); });
      await sleep(500);
      return Object.assign(shown(), { place: document.activeElement.id });
    }
    """


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Piece(Pieces):
    """A piece of three days, to which another one was joined. It is opened from the Tuesday."""

    BUDGET = 1_000_000
    STEPS = """
    asked.splice(0);
    linked("Monday, March 9").focus();
    seen.waits = await kept(function () { linked("Monday, March 9").click(); });
    seen.piece = Object.assign(shown(), { place: document.activeElement.id });
    seen.asked = asked.splice(0).filter(function (one) { return /piece|frame/.test(one[0]); });
    seen.above = stands("#view-work > .days");
    const image = document.querySelector("#view-work img");
    seen.image = [image.naturalWidth > 0, plain(image.alt), leads("#view-work .shot")[0][1]];
    seen.apart = await comes(function () { return presses("Take apart"); });
    seen.together = await comes(takesBack);
    seen.kept = image.isConnected;
    seen.back = await followed("Back to Tuesday, March 10");

    await opened("job=acme&view=work&piece=4&week=2026-03-10");
    seen.joined = shown();
    seen.week = await followed("Back to the week");
    seen.title = await followed("Booking rules for returns");
    await opened("job=acme&view=work&piece=x1");
    seen.wrong = shown();
    await opened("job=acme&view=work&piece=99");
    seen.gone = shown();
    seen.today = await followed("Back to the work of today");
    """

    @classmethod
    def names(cls):
        """Monday, the Tuesday and Wednesday, on which it stopped."""
        cls.beside("13:20", "15:00", -1)
        for first, last in (("09:10", "10:10"), ("15:43", "16:48")):
            laid(cls.store, "acme", [cls.later(first, last)], "booking-rules.md - Editor")
        cls.now = float(at("18:00") + WHOLE_DAY)
        [rules] = cls.named(MONDAY, {
            "title": RULES, "sentence": "Collected how returns are booked today.",
            "times": [cls.later("13:20", "15:00", -1)]}, writer="pass")
        pieces = cls.named(work_case.DAY, *(
            {**({"piece": rules} if title == RULES else {"title": title}), "sentence": sentence,
             "times": [one for span in spans for one in work_case.times(*span.split())]}
            for title, sentence, spans in work_case.PIECES))
        cls.named(date(2026, 3, 11), {
            "piece": rules, "sentence": "Took in the two remarks of the review.",
            "times": [cls.later("09:10", "10:10"), cls.later("15:43", "16:48")]})
        work_names.join(cls.store, "acme", "person", pieces[3], rules, cls.now, "command")
        return pieces

    @staticmethod
    def later(first, last, days=1):
        return [DESK, *(at(one) + days * WHOLE_DAY for one in (first, last))]

    def test_a_piece_is_where_it_stopped_and_its_days_the_newest_first(self):
        piece, waits = self.seen["piece"], self.seen["waits"]
        self.assertEqual((waits["title"], waits["all"]), ("Acme Ltd, Work", [WAITS]))
        self.assertEqual(piece["all"], self.lines("""
            7 h 00 min on 3 days.
            named by the daily pass
            Where it stopped
            Wednesday, March 11, 2026, 15:43-16:48 (1 h 05 min)
            Took in the two remarks of the review.
            On the screen then: booking-rules.md - Editor
            Wednesday, March 11, 2026
            2 h 05 min
            Took in the two remarks of the review.
            09:10-10:10 · 15:43-16:48
            Tuesday, March 10, 2026
            3 h 15 min
            Wrote the exception for damaged goods into the rules and sent it to be reviewed.
            Sorted the photographs of the count by aisle.
            09:02-10:25 (1 h 15 min) · 11:00-11:40 · 13:20-13:45 · 14:10-15:05
            Monday, March 9, 2026
            1 h 40 min
            Collected how returns are booked today.
            13:20-15:00
            Joined to it
            Photographs of the shelves
            Take apart"""))
        self.assertEqual((piece["title"], piece["place"]),
                         ("Acme Ltd, Booking rules for returns", "title"))
        self.assertEqual(self.seen["above"], ["Back to Tuesday, March 10"])
        self.assertEqual(piece["words"], {"job": "acme", "view": "work", "piece": "1",
                                          "date": "2026-03-10"})

    def test_the_picture_is_that_of_its_last_minute_and_leads_to_that_moment(self):
        moment = at("16:47") + WHOLE_DAY
        self.assertEqual(self.seen["asked"], [
            ["/piece", {"of": "1"}],
            ["/v1/owner/jobs/acme/frame", {"client": DESK, "at": str(moment), "width": "640"}]])
        self.assertEqual(self.seen["image"], [
            True, self.written("The screen at 16:47"), {
                "job": "acme", "view": "timeline", "day": "2026-03-11", "client": DESK,
                "at": str(moment), "piece": "1", "date": "2026-03-10"}])

    def test_each_time_and_each_day_leads_there_and_the_time_back_to_the_piece(self):
        links = {text: words for text, words in self.seen["piece"]["links"]}
        self.assertEqual(links["Monday, March 9, 2026"],
                         {"job": "acme", "view": "work", "date": "2026-03-09"})
        self.assertEqual(links[self.written("13:20-15:00")], {
            "job": "acme", "view": "timeline", "day": "2026-03-09", "clients": DESK,
            "from": str(at("13:20") - WHOLE_DAY), "to": str(at("15:00") - WHOLE_DAY),
            "piece": "1", "date": "2026-03-10"})

    def test_what_was_joined_is_taken_apart_until_that_is_taken_back(self):
        apart, together = self.seen["apart"], self.seen["together"]
        self.assertEqual((apart["sent"], together["sent"]), tuple(
            [["/join", {"piece": 4, "into": into}], ["/piece", {"of": "1"}]] for into in (None, 1)))
        self.assertEqual(apart["done"], self.says(
            f"{PHOTOS} is a piece of its own again, on every day."))
        self.assertEqual(apart["all"][0], "6 h 35 min on 3 days.")
        self.assertNotIn("Joined to it", apart["all"])
        self.assertEqual((together["done"], together["place"]), (BACK, ["Take apart", PHOTOS]))
        self.assertTrue(self.seen["kept"], "the picture is not asked for again")

    def test_the_way_back_leads_to_where_the_piece_was_opened(self):
        self.assertEqual([one["title"] for one in (self.seen["back"], self.seen["week"],
                                                   self.seen["title"], self.seen["today"])], [
            "Acme Ltd, Work on Tuesday, March 10, 2026", "Acme Ltd, Work from March 9 to 15",
            "Acme Ltd, Booking rules for returns", "Acme Ltd, Work on Wednesday, March 11, 2026"])

    def test_the_number_of_a_joined_piece_shows_the_one_that_it_belongs_to(self):
        joined = self.seen["joined"]
        self.assertEqual((joined["title"], joined["words"]), (
            "Acme Ltd, Booking rules for returns",
            {"job": "acme", "view": "work", "piece": "1", "week": "2026-03-10"}))

    def test_a_piece_that_is_gone_is_said_to_be(self):
        gone = self.seen["gone"]
        self.assertEqual((gone["said"], gone["all"], gone["title"]), (
            "There is no piece of work 99 any more.", [], "Acme Ltd, Work"))
        self.assertEqual((self.seen["wrong"]["said"], self.seen["wrong"]["title"]), (
            "", "Acme Ltd, Work on Wednesday, March 11, 2026"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OldPiece(Pieces):
    """A piece whose newest days are all that the server gives, and whose picture is gone, or does
    not come."""

    READ_ONLY = True
    START = "job=acme&view=work&piece=7"

    STEPS = """
    seen.old = shown();
    seen.images = document.querySelectorAll("#view-work img, #view-work .told").length;
    await opened("job=acme&view=work&piece=8");
    await sleep(500);
    seen.unseen = shown();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(type(cls.store.work), "piece", lambda work, job, of, *rest: old(
            MARKUP, 31, counts=False, film="not_kept" if of == "7" else "kept"))

    def test_what_is_not_known_any_more_is_said_or_left_out(self):
        old = self.seen["old"]
        self.assertEqual(old["all"][:7], self.lines("""
            15 h 00 min in all. Below are its newest 31 days.
            an agent called it February numbers · no work, and in no sum
            Where it stopped
            The picture of that moment is no longer kept.
            Monday, February 3, 2025, 08:00-08:20 (20 min)
            Monday, February 3, 2025
            20 min"""))
        self.assertEqual((self.seen["images"], old["tab"]), (0, f"JobOS: Acme Ltd, {MARKUP}"),
                         "no picture, and no empty line")

    def test_where_no_picture_comes_the_page_says_why(self):
        self.assertEqual(self.seen["unseen"]["all"][3], "Nothing was recorded at this moment.")

    def test_a_key_that_only_reads_takes_nothing_apart(self):
        self.assertEqual(self.seen["old"]["all"][-2:], ["Joined to it", "News"])


class LongPiece(Sized):
    """A piece with the longest texts, in a window of the size `WINDOW`."""

    START = "job=acme&view=work&piece=7"
    LENGTHS = 3
    STEPS = "await sleep(300);" + Sized.MEASURED

    @classmethod
    def records(cls):
        super().records()
        cls.instead(type(cls.store.work), "piece", lambda *_: old(cls.LONG, 3, "W" * 300))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NarrowPiece(LongPiece):
    PAGE = 360

    def test_a_piece_is_in_the_window_at_360_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class EnlargedPiece(LongPiece):
    WINDOW = (683, 384)

    def test_a_piece_is_in_the_window_at_200_percent(self):
        self.lies()


if __name__ == "__main__":
    unittest.main()
