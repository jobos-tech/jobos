"""The view of what agents have read of a job, on the server's page, in a headless Chrome.

The page is driven as in `tests/test_page_settings_browser.py`. Its browser is on UTC, and the job's
clock is twelve hours behind it. The steps set the clock of the browser to a moment at which it is
another day there than by the job's clock, so a view that went by the wrong one would show other
days.

The lines are written into the records as the listener has them written (`Reads.leave`), with
made-up names. `tests/test_reads_store.py` holds how the server joins and sums them. What the view
says in the words of `jobos server reads` is held against the command.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest
from datetime import datetime
from urllib.parse import parse_qsl

from jobos.server import reads, reads_api, reads_cli
from tests.clock_case import NOBODYS_ZONE
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, BEHIND, CASE, MADE_UP
from tests.test_page_files import read
from tests.test_page_settings_browser import Settled
from tests.test_page_tasks_browser import UNREACHABLE

EMPTY = "The list is empty: nothing was read since JobOS began to keep it, or it was cleared."
SURE = ("Every line goes, also those of other days. Nothing else is deleted, and what agents read "
        "from now on is listed again.")
PERIODS = ["Today", "7 days", "30 days", "A year"]


def at(text):
    """A moment by the clock of the job, such as `2026-03-14 22:35`."""
    return int(datetime.fromisoformat(f"{text}+00:00").timestamp()) + BEHIND


class InReads(Settled):
    """A page that shows the view at the moment `NOW`, of a job of which agents read what the lines
    of `HAS` say: each has its moment, the agent, the word for what it was, and from when to when.
    `LAPTOP` in the place of a pairing stands for the one computer. By the job's clock it is the
    evening of Saturday the 14th, and by the browser's the 15th."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme&view=reads"
    NOW = at("2026-03-14 22:35")
    HAS = ()
    MOMENTS = ()        # those that a test writes as the page does

    BEGIN = Settled.BEGIN + """
    const holder = byId("view-reads");
    /* The clock of the browser: the moment that it is given, and the time that has passed since. */
    const began = performance.now();
    Date.now = function () { return /*NOW*/ * 1000 + performance.now() - began; };
    /* A request whose address ends with this gets no answer. */
    let gone = null;
    /* What an answer waits for before the page is given it, or null. */
    let waits = null;
    const through = window.fetch;
    window.fetch = function (address, more) {
      if (gone && new URL(address, location.href).pathname.endsWith(gone)) {
        return Promise.reject(new TypeError("no answer"));
      }
      const wait = waits;
      const answer = through(address, more);
      answer.catch(function () { });
      return wait ? wait.then(function () { return answer; }) : answer;
    };
    function visible(element) {
      return element.getClientRects().length > 0;
    }
    /* What is seen of the elements of this kind in a part of the view. */
    function sees(within, selector) {
      return Array.from(within.querySelectorAll(selector)).filter(visible).map(function (one) {
        return one.textContent;
      });
    }
    /* What stands in the view. A day has its heading, its sums, and its lines: when each was, what
       it says, and the words of its link with where that leads. */
    function view() {
      return {
        title: byId("title").textContent, tab: document.title, said: byId("said").textContent,
        clock: byId("clock").textContent, words: words(),
        first: holder.firstElementChild.textContent,
        periods: sees(holder, ".days button[aria-pressed]"),
        pressed: sees(holder, ".days button[aria-pressed=true]"),
        back: sees(holder, ".days button:not([aria-pressed])").join(),
        field: holder.querySelector("input[type=date]").value,
        head: sees(holder, "h2").join(),
        sums: sees(holder, "h2 + div .readers li"),
        none: sees(holder, ".none").join(),
        days: Array.from(holder.querySelectorAll(".readings > li")).map(function (day) {
          return {
            head: sees(day, "h3").join(), sums: sees(day, ".readers li"),
            lines: Array.from(day.querySelectorAll(".lines li")).map(function (one) {
              const link = one.querySelector("a");
              return [one.querySelector(".at").textContent,
                      one.querySelector(".said-of").textContent,
                      link && link.textContent, link && link.getAttribute("href")];
            }),
            more: sees(day, ".hint").join()
          };
        }),
        hints: sees(holder, ":scope > div > .hint").filter(Boolean),
        buttons: sees(holder, ".clearing button"),
        sure: sees(holder, ".asked > p:first-child").join(),
        trouble: sees(holder, ".trouble").filter(Boolean).join()
      };
    }
    /* What the view asked for since the last call, question by question. */
    function questions() {
      return asked.splice(0).filter(function (one) { return one[0] === "reads"; }).map(
        function (one) {
          return Object.assign({}, one[1], { edges: one[1].edges.split(",").map(Number) });
        });
    }
    function button(says) {
      return Array.from(holder.querySelectorAll("button")).filter(function (one) {
        return visible(one) && one.textContent === says;
      })[0];
    }
    async function press(says) {
      await after(function () { button(says).click(); });
      return view();
    }
    /* Give the field a day, as a person's choice does. */
    async function day_of(day) {
      await after(function () {
        const field = holder.querySelector("input[type=date]");
        field.value = day;
        field.dispatchEvent(new Event("change", { bubbles: true }));
      });
      return view();
    }
    async function led(address) {
      await opened(address);
      return view();
    }
    /* What the browser writes of these moments by the job's clock. */
    seen.writes = Object.fromEntries(/*MOMENTS*/.map(function (moment) {
      return [moment, writes(moment, ZONE)];
    }));
    await begun();
    await sleep(500);
    """

    @classmethod
    def records(cls):
        super().records()
        now, cls.store.clock = cls.store.clock, lambda: cls.moment
        for cls.moment, agent, what, *more in cls.HAS:
            first, last, client = (*more, None, None, None)[:3]
            cls.store.reads.leave("acme", agent, what, first, last,
                                  cls.who["laptop"] if client else None)
        cls.store.reads.write()
        cls.store.clock = now

    @classmethod
    def given(cls):
        return {"NOW": cls.NOW, "MOMENTS": list(cls.MOMENTS)}

    def written(self, form, *moments):
        """These moments as the browser writes them in a form of `WRITES`."""
        return [self.seen["writes"][str(moment)][form] for moment in moments]

    def lines(self, day):
        """What the lines of a day say, each with the agent's name."""
        return [line[1] for line in day["lines"]]


LAPTOP = True

WEEK = (
    (at("2026-03-07 23:59"), "Hermes", "statements"),
    (at("2026-03-08 00:00"), "Hermes", "notes"),
    (at("2026-03-13 18:30"), "Hermes", "meetings", at("2026-03-13 00:00"), at("2026-03-14 00:00")),
    (at("2026-03-13 18:31"), "Hermes", "words", at("2026-03-13 00:00"), at("2026-03-14 00:00"),
     LAPTOP),
    (at("2026-03-14 09:12"), "Claude Code", "words", at("2026-03-10 09:00"),
     at("2026-03-10 12:30"), LAPTOP),
    (at("2026-03-14 09:13"), "Claude Code", "picture", at("2026-03-10 10:02"),
     at("2026-03-10 10:02"), LAPTOP),
    (at("2026-03-14 09:14"), "Claude Code", "picture", at("2026-03-10 11:40"),
     at("2026-03-10 11:40"), LAPTOP),
    (at("2026-03-14 09:15"), "Claude Code", "search", at("2026-03-08 00:00"), None),
    (at("2026-03-14 10:05"), "Hermes", "said", at("2026-03-13 14:00"), at("2026-03-13 15:00"),
     LAPTOP),
    (at("2026-03-14 20:20"), "Hermes", "picture", at("2026-03-14 20:15"), at("2026-03-14 20:15"),
     LAPTOP),
    (at("2026-03-14 20:21"), "Hermes", "notes"),
    (at("2026-03-14 20:22"), "Hermes", "notes"))
"""What two agents read in the seven days up to the 14th, and one line of the minute before them:
the evening pass of Hermes, and on Saturday questions about Tuesday, about a meeting and about what
stood on the screen a moment before."""

TUESDAY = "2026-03-10"
OF_TUESDAY = ["Claude Code: searched the words on the screen, March 8 to 14",
              "Claude Code: 2 pictures, {} to {}", "Claude Code: the words on the screen, {} to {}"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Week(InReads):
    HAS = WEEK
    BUDGET = 400_000
    MOMENTS = tuple(map(at, (
        "2026-03-08 00:00", "2026-03-10 09:00", "2026-03-10 10:02", "2026-03-10 11:40",
        "2026-03-10 12:30", "2026-03-13 14:00", "2026-03-13 18:30", "2026-03-13 18:31",
        "2026-03-14 09:12", "2026-03-14 09:14", "2026-03-14 09:15", "2026-03-14 10:05",
        "2026-03-14 20:15", "2026-03-14 20:20", "2026-03-14 20:22", "2026-03-10 12:00")))

    STEPS = """
    const clock = await import("/page/clock.js");
    seen.week = view();
    seen.asked = questions();
    seen.from = clock.fromTo(/*TUESDAY*/[0], /*TUESDAY*/[1]);
    seen.pictures = clock.fromTo(/*TUESDAY*/[2], /*TUESDAY*/[3]);
    seen.titles = holder.getAttribute("aria-labelledby");
    seen.inks = ["7 days", "Today"].map(function (name) {
      const style = getComputedStyle(button(name));
      return [style.backgroundColor, style.color];
    });
    for (const name of ["Today", "30 days", "A year"]) {
      seen[name] = await press(name);
    }
    seen["asked then"] = questions();
    seen.usual = await press("7 days");
    seen.unknown = await led("job=acme&view=reads&within=12");
    seen.named = await led("job=acme&view=reads&within=30");
    await job("globex");
    seen.other = view();
    await job("acme");
    await chosen("Tasks");
    seen.left = holder.childElementCount;
    await chosen("Read by agents");
    seen.again = view();
    questions();
    await sleep(150000);
    seen["by itself"] = questions();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "TUESDAY": [at(f"2026-03-10 {hour}") for hour in (
            "09:00", "12:30", "10:02", "11:40")]}

    def days(self, first, last="2026-03-15"):
        """The first moments of the days from one to another by the job's clock."""
        return list(range(at(f"{first} 00:00"), at(f"{last} 00:00") + 1, 24 * 3600))

    def test_it_opens_on_seven_days_up_to_the_jobs_today(self):
        week = self.seen["week"]
        self.assertEqual((week["title"], week["tab"], self.seen["titles"]),
                         ("Acme Ltd, Read by agents", "JobOS: Acme Ltd, Read by agents", "title"))
        self.assertEqual(week["clock"], f"Times are acme's clock ({NOBODYS_ZONE}).")
        self.assertEqual((week["periods"], week["pressed"], week["back"], week["field"]),
                         (PERIODS, ["7 days"], "", ""))
        self.assertEqual(self.seen["asked"], [{"edges": self.days("2026-03-08")}])
        self.assertEqual(week["words"], {"job": "acme", "view": "reads"})

    def test_its_first_sentence_says_that_it_is_no_fence_as_the_command_does(self):
        self.assertEqual(self.seen["week"]["first"], reads_cli.NO_FENCE)

    def test_the_heads_sum_up_what_each_agent_read(self):
        """The head of the period and that of each day, the newest day first. A day without a line
        is left out."""
        week = self.seen["week"]
        self.assertEqual((week["head"], week["said"], week["none"]), ("March 8 to 14", "", ""))
        self.assertEqual(week["sums"], [
            "Hermes: 1 picture, the words on the screen once, what was said in a meeting once, the "
            "times of the meetings once and notes of the job 3 times",
            "Claude Code: 2 pictures, the words on the screen once and 1 search of the screens"])
        self.assertEqual([day["head"] for day in week["days"]],
                         self.written("day", at("2026-03-14 09:12"), at("2026-03-13 18:30"),
                                      at("2026-03-08 00:00")))
        self.assertEqual([day["sums"] for day in week["days"]], [
            ["Claude Code: 2 pictures, the words on the screen once and 1 search of the screens",
             "Hermes: 1 picture, what was said in a meeting once and notes of the job 2 times"],
            ["Hermes: the words on the screen once and the times of the meetings once"],
            ["Hermes: notes of the job once"]])

    def test_each_line_has_the_time_the_agent_and_what_it_was_given(self):
        """A time of the day on which it was read is told without that day, and whole days are told
        as days."""
        saturday, friday, sunday = self.seen["week"]["days"]
        [now], [met] = (self.written("minute", at("2026-03-14 20:15")),
                        self.written("when", at("2026-03-13 14:00")))
        self.assertEqual(self.lines(saturday), [
            "Hermes: notes of the job, 2 times", f"Hermes: a picture at {now}",
            f"Hermes: what was said in the meeting of {met}",
            "Claude Code: searched the words on the screen, March 8 to 14",
            f"Claude Code: 2 pictures, {self.seen['pictures']}",
            f"Claude Code: the words on the screen, {self.seen['from']}"])
        self.assertEqual([line[0] for line in saturday["lines"]], self.written("minute", *map(at, (
            "2026-03-14 20:22", "2026-03-14 20:20", "2026-03-14 10:05", "2026-03-14 09:15",
            "2026-03-14 09:14", "2026-03-14 09:12"))))
        self.assertEqual(self.lines(friday), ["Hermes: the words on the screen, March 13",
                                              "Hermes: the times of the meetings, March 13"])
        self.assertEqual(self.lines(sunday), ["Hermes: notes of the job"])

    def test_a_time_is_a_link_to_that_time_in_the_film(self):
        """A moment to the moment, a stretch to the stretch, and a day to the day. What is of no
        time or of several days has no link."""
        saturday, friday, sunday = self.seen["week"]["days"]
        self.assertEqual([line[3] and dict(parse_qsl(line[3][1:])) for day in (
            saturday, friday, sunday) for line in day["lines"]], [
                None, self.film(at=at("2026-03-14 20:15")),
                self.film(at=at("2026-03-13 14:00")), None,
                self.film(at=at("2026-03-10 10:02"), to=at("2026-03-10 11:40")),
                self.film(at=at("2026-03-10 09:00"), to=at("2026-03-10 12:30")),
                *[{"job": "acme", "view": "timeline", "day": "2026-03-13"}] * 2, None])
        self.assertEqual([line[2] for line in saturday["lines"]], [
            None, *self.written("minute", at("2026-03-14 20:15")),
            *self.written("when", at("2026-03-13 14:00")), None, self.seen["pictures"],
            self.seen["from"]])

    def film(self, at, to=None):
        """The words of the address of a moment or a stretch in the film of the one computer."""
        laptop = self.who["laptop"]
        return {"job": "acme", "view": "timeline", "client": laptop, "at": str(at),
                **({"from": str(at), "to": str(to), "clients": laptop} if to else {})}

    def test_the_other_periods(self):
        self.assertEqual([one["edges"] for one in self.seen["asked then"]], [
            self.days(first) for first in ("2026-03-14", "2026-02-13", "2025-03-14")])
        self.assertEqual([self.seen[name]["pressed"] for name in ("Today", "30 days", "A year")],
                         [["Today"], ["30 days"], ["A year"]])
        self.assertEqual([self.seen[name]["head"] for name in ("Today", "30 days", "A year")], [
            "March 14", "February 13 to March 14", "March 14, 2025 to March 14, 2026"])
        self.assertEqual([self.seen[name]["words"].get("within") for name in (
            "Today", "30 days", "A year", "usual")], ["1", "30", "366", None])
        self.assertEqual([len(self.seen[name]["days"]) for name in ("Today", "30 days", "A year")],
                         [1, 4, 4])
        self.assertEqual(self.seen["Today"]["sums"], [], "the day's own say the same")

    def test_the_period_that_is_chosen_is_seen(self):
        """Its button has the colors of the others the other way around."""
        chosen, other = self.seen["inks"]
        self.assertNotEqual(chosen[0], other[0])
        self.assertEqual(chosen[0], other[1])

    def test_an_address_names_the_period_and_one_that_is_none_is_the_usual(self):
        self.assertEqual(self.seen["unknown"], self.seen["week"])
        self.assertEqual((self.seen["named"]["pressed"], self.seen["named"]["words"]),
                         (["30 days"], {"job": "acme", "view": "reads", "within": "30"}))

    def test_another_job_has_a_list_of_its_own_in_the_same_period(self):
        other = self.seen["other"]
        self.assertEqual((other["days"], other["pressed"], other["none"], other["hints"]),
                         ([], ["30 days"], "JobOS gave no agent anything of globex in this time.",
                          [EMPTY]))
        self.assertEqual(other["buttons"], [], "there is nothing to clear")

    def test_it_is_empty_once_it_was_left_and_the_same_when_it_is_shown_again(self):
        self.assertEqual(self.seen["left"], 0)
        self.assertEqual(self.seen["again"], self.seen["named"])

    def test_nothing_is_asked_for_by_itself(self):
        self.assertEqual(self.seen["by itself"], [])

    def test_under_the_list_stands_how_far_it_goes_back(self):
        self.assertEqual(self.seen["week"]["hints"], [
            "The list begins on Saturday, March 7, 2026. A line goes from it after a year."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OfADay(InReads):
    """What was read of one day, whenever that was. This is the question that matters most to who
    asks what an agent knows of his Tuesday."""

    # The computer recorded from 20:00 to 21:00 on Friday.
    HAS = (*WEEK, (at("2026-03-14 20:25"), "Hermes", "picture", at("2026-03-13 20:15"),
                   at("2026-03-13 20:15"), LAPTOP))
    BUDGET = 400_000
    MOMENTS = tuple(map(at, ("2026-03-10 09:00", "2026-03-10 10:02", "2026-03-10 11:40",
                             "2026-03-10 12:30")))

    STEPS = """
    const field = holder.querySelector("input[type=date]");
    seen.max = field.max;
    seen.label = holder.querySelector("label").control === field &&
      holder.querySelector("label").textContent;
    await press("30 days");
    questions();
    seen.tuesday = await day_of("2026-03-10");
    seen.asked = questions();
    seen.none = await day_of("2026-03-05");
    questions();
    seen.typing = [await day_of("0202-03-10"), questions()];
    seen.later = [await day_of("2026-03-15"), questions()];
    button("Back to 30 days").focus();
    seen.back = await press("Back to 30 days");
    seen.place = document.activeElement.textContent;
    await day_of("2026-03-10");
    seen.emptied = await day_of("");
    seen.named = await led("job=acme&view=reads&about=2026-03-10&within=30");
    for (const word of ["2026-03-15", "2026-02-30", "yesterday"]) {
      seen[word] = await led("job=acme&view=reads&about=" + word);
    }
    await led("job=acme&view=reads&about=2026-03-13");
    await after(function () { holder.querySelector(".lines a").click(); });
    seen.film = { title: byId("title").textContent, words: words(),
                  moment: byId("moment").textContent };
    seen.way = await chosen("Read by agents");
    """

    def test_a_day_is_asked_for_over_the_whole_time_that_a_line_is_kept(self):
        [asked] = self.seen["asked"]
        self.assertEqual((asked["first"], asked["last"]),
                         (str(at("2026-03-10 00:00")), str(at("2026-03-11 00:00"))))
        self.assertEqual((len(asked["edges"]), asked["edges"][-1]),
                         (reads.KEEP_DAYS + 1, at("2026-03-15 00:00")))

    def test_the_lines_say_the_hours_of_that_day_and_when_they_were_read(self):
        tuesday = self.seen["tuesday"]
        nine, ten, eleven, twelve = self.written("minute", *self.MOMENTS[:4])
        self.assertEqual(tuesday["head"], "Read of Tuesday, March 10, 2026")
        [day] = tuesday["days"]
        self.assertEqual(day["head"], "Read on Saturday, March 14, 2026")
        self.assertEqual(self.lines(day), [
            "Claude Code: searched the words on the screen, March 8 to 14",
            f"Claude Code: 2 pictures, {ten} to {eleven}",
            f"Claude Code: the words on the screen, {nine} to {twelve}"])

    def test_no_period_is_pressed_and_a_button_leads_back_to_the_one_before(self):
        """The keyboard's place goes to the button of that period, because the one that was pressed
        is gone."""
        tuesday, back = self.seen["tuesday"], self.seen["back"]
        self.assertEqual((tuesday["pressed"], tuesday["back"], tuesday["field"]),
                         ([], "Back to 30 days", TUESDAY))
        self.assertEqual(tuesday["words"],
                         {"job": "acme", "view": "reads", "within": "30", "about": TUESDAY})
        self.assertEqual((back["pressed"], back["back"], back["field"], self.seen["place"]),
                         (["30 days"], "", "", "30 days"))
        self.assertEqual(back["words"], {"job": "acme", "view": "reads", "within": "30"})
        self.assertEqual(self.seen["emptied"], back, "an empty field leads back as well")

    def test_a_day_of_which_nothing_was_read_is_told_as_such(self):
        none = self.seen["none"]
        self.assertEqual((none["head"], none["none"], none["days"]), (
            "Read of Thursday, March 5, 2026",
            "JobOS gave no agent anything of Thursday, March 5, 2026 from acme.", []))
        self.assertEqual((none["hints"], none["buttons"]), (
            ["The list begins on Saturday, March 7, 2026. A line goes from it after a year."],
            ["Clear the list"]), "the list has other lines")

    def test_a_year_that_is_still_being_typed_asks_nothing(self):
        self.assertEqual(self.seen["typing"], [{**self.seen["none"], "field": "0202-03-10"}, []])

    def test_a_day_that_is_still_to_come_is_told_so_and_not_asked_for(self):
        """The field offers no such day, and a person can type one all the same."""
        self.assertEqual(self.seen["max"], "2026-03-14")
        self.assertEqual(self.seen["later"], [
            {**self.seen["none"], "field": "2026-03-15",
             "said": "Sunday, March 15, 2026 is still to come."}, []])

    def test_the_field_has_a_name(self):
        self.assertEqual(self.seen["label"], "What was read of")

    def test_an_address_names_the_day_and_one_that_is_none_is_passed_over(self):
        self.assertEqual(self.seen["named"], self.seen["tuesday"])
        for word in ("2026-03-15", "2026-02-30", "yesterday"):
            with self.subTest(word=word):
                self.assertEqual((self.seen[word]["pressed"], self.seen[word]["field"],
                                  self.seen[word]["words"]),
                                 (["7 days"], "", {"job": "acme", "view": "reads"}))

    def test_a_link_shows_the_film_and_the_row_leads_back_to_the_day(self):
        film = self.seen["film"]
        self.assertEqual(film["title"], "Acme Ltd, Friday, March 13, 2026")
        self.assertRegex(film["moment"], "^laptop, .*8:15:00 PM$")
        self.assertEqual((film["words"]["at"], film["words"]["client"]),
                         (str(at("2026-03-13 20:15")), self.who["laptop"]))
        self.assertEqual((self.seen["way"]["views"], self.seen["way"]["words"]["about"]),
                         (["view-reads"], "2026-03-13"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Cleared(InReads):
    HAS = WEEK
    BUDGET = 300_000

    STEPS = """
    function place() {
      return document.activeElement.textContent;
    }
    seen.before = view();
    seen.sure = [await press("Clear the list"), place()];
    seen.classes = Array.from(holder.querySelectorAll(".asked button")).map(function (one) {
      return one.className;
    });
    seen.kept = [await press("Keep it"), place()];
    await press("Clear the list");
    seen.other = [await press("Today"), await press("7 days")];
    await press("Clear the list");
    questions();
    gone = "/reads/clear";
    seen.refused = await press("Clear it");
    seen.asked = questions();
    seen.done = [await press("Keep it")];
    await press("Clear the list");
    seen.done.push(await press("Clear it"), await press("Today"), await press("7 days"));
    await press("Clear the list");
    seen.done.push(await press("Clear it"));
    gone = null;
    let answers;
    waits = new Promise(function (resolve) { answers = resolve; });
    await sleep(600);
    button("Clear it").click();
    waits = null;
    seen.done.push(view());
    answers();
    await sleep(500);
    seen.after = view();
    seen.aloud = byId("copied").textContent;
    seen.sent = sent;
    """

    def test_it_asks_before_the_list_goes_and_offers_first_to_keep_it(self):
        before, (sure, place) = self.seen["before"], self.seen["sure"]
        self.assertEqual((before["buttons"], before["sure"]), (["Clear the list"], ""))
        self.assertEqual((sure["buttons"], sure["sure"], place),
                         (["Clear it", "Keep it"], SURE, "Keep it"))
        self.assertEqual(self.seen["kept"], [before, "Clear the list"])
        self.assertEqual(self.seen["classes"], ["quiet", "quiet"], "neither calls for a press")

    def test_the_question_goes_when_something_else_is_asked_for(self):
        self.assertEqual([one["buttons"] for one in self.seen["other"]], [["Clear the list"]] * 2)

    def test_a_list_that_could_not_be_cleared_stays_and_the_reason_stands_beside(self):
        refused = self.seen["refused"]
        self.assertEqual((refused["trouble"], refused["days"], self.seen["asked"]),
                         (UNREACHABLE, self.seen["before"]["days"], []))
        self.assertEqual(refused["buttons"], ["Clear it", "Keep it"], "it can be tried again")

    def test_the_reason_goes_with_the_next_thing_that_is_done(self):
        """Whether the list is kept, something else is shown, or it is tried once more. A screen
        reader says the same reason again only where it was gone in between."""
        self.assertEqual([one["trouble"] for one in self.seen["done"]],
                         ["", UNREACHABLE, "", "", UNREACHABLE, ""])

    def test_the_list_is_empty_then_and_the_record_of_changes_says_so(self):
        after = self.seen["after"]
        self.assertEqual((after["days"], after["none"], after["hints"], after["buttons"]), (
            [], "JobOS gave no agent anything of acme in this time.", [EMPTY], []))
        self.assertEqual((after["trouble"], self.seen["aloud"], self.seen["sent"]),
                         ("", "The list is cleared.", [{}]))
        [change] = [line for line in self.store.changes.listed("acme")
                    if line["what"] == "reads_cleared"]
        self.assertEqual((change["way"], change["name"]), ("page", str(len(WEEK))))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyReads(InReads):
    HAS = WEEK
    READ_ONLY = True

    STEPS = "seen.week = view();"

    def test_a_key_that_only_reads_sees_the_list_and_cannot_clear_it(self):
        week = self.seen["week"]
        self.assertEqual((week["said"], len(week["days"]), week["buttons"]), ("", 3, []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Nothing(InReads):
    """A list without a line, a server that does not answer, and an answer that comes too late."""

    STEPS = """
    seen.empty = view();
    gone = "/reads";
    seen.gone = await press("30 days");
    gone = null;
    seen.back = await press("Today");
    /* The answer for a year comes when that for 30 days is there already. */
    let answers;
    waits = new Promise(function (resolve) { answers = resolve; });
    button("A year").click();
    waits = null;
    seen.first = await press("30 days");
    answers();
    await sleep(500);
    seen.then = view();
    """

    def test_a_list_without_a_line_says_that_nothing_was_read_or_that_it_was_cleared(self):
        empty = self.seen["empty"]
        self.assertEqual((empty["head"], empty["none"], empty["days"], empty["sums"]), (
            "March 8 to 14", "JobOS gave no agent anything of acme in this time.", [], []))
        self.assertEqual((empty["hints"], empty["buttons"]), ([EMPTY], []))

    def test_where_no_answer_comes_the_page_says_so_and_shows_nothing_older(self):
        gone, back = self.seen["gone"], self.seen["back"]
        self.assertEqual((gone["said"], gone["head"], gone["none"], gone["pressed"]),
                         (UNREACHABLE, "", "", ["30 days"]))
        self.assertEqual((back["said"], back["head"]), ("", "March 14"))

    def test_an_answer_that_comes_after_another_question_shows_nothing(self):
        self.assertEqual(self.seen["then"], self.seen["first"])
        self.assertEqual(self.seen["then"]["head"], "February 13 to March 14")


MARKUP = '<img src=x onerror="document.title=1">'


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Words(InReads):
    """What a name can do to the page, what stands under a list with a program that gives none, and
    the lines that are not of this week."""

    HAS = (
        (at("2026-03-14 08:00"), MARKUP, "words", None, at("2026-03-14 00:00")),
        (at("2026-03-14 08:10"), "Codex", "picture", at("2025-11-02 14:00"),
         at("2025-11-02 14:00"), LAPTOP),
        (at("2026-03-14 08:20"), "Codex", "words", at("2025-11-02 00:00"),
         at("2025-11-03 00:00"), LAPTOP),
        (at("2026-03-14 08:30"), "Codex", "search", at("2025-12-30 00:00"),
         at("2026-01-02 00:00")),
        (at("2026-03-14 08:40"), "Codex", "search_said", at("2025-11-02 00:00"),
         at("2025-11-05 00:00")),
        (at("2026-03-14 08:50"), "Codex", "melodies"),
        (at("2026-03-14 09:00"), "Codex", "picture", at("2026-03-14 08:00") + 0.25,
         at("2026-03-14 08:00") + 0.25),
        (at("2026-03-14 09:10"), "Codex", "words", at("2026-03-14 08:00") + 0.5,
         at("2026-03-14 08:00") + 20.5, LAPTOP),
        (at("2026-03-14 09:20"), "Codex", "words", at("2026-03-13 23:00"),
         at("2026-03-14 01:00")),
        (at("2026-03-14 09:30"), "Codex", "words", at("2026-03-14 00:00"),
         at("2026-03-14 08:00"), LAPTOP),
        (at("2026-03-14 09:40"), "Codex", "words", at("2026-03-13 14:00"),
         at("2026-03-14 00:00"), LAPTOP))
    MOMENTS = (at("2026-03-14 08:00"), at("2025-11-02 14:00"), at("2026-03-14 00:00"))

    STEPS = """
    const clock = await import("/page/clock.js");
    seen.named = view();
    seen.night = clock.fromTo(/*NIGHT*/[0], /*NIGHT*/[1]);
    seen.evening = clock.fromTo(/*NIGHT*/[2], /*NIGHT*/[3]);
    seen.markup = holder.querySelectorAll("img").length;
    seen.apart = Array.from(holder.querySelectorAll(".who")).every(function (one) {
      return one.tagName === "BDI";
    });
    seen.friday = await day_of("2026-03-13");
    """

    @classmethod
    def given(cls):
        return {**super().given(), "NIGHT": [at(f"2026-03-{moment}") for moment in (
            "13 23:00", "14 01:00", "13 14:00", "14 00:00")]}

    def test_a_name_is_text_and_stands_in_an_isolation_of_its_own(self):
        named = self.seen["named"]
        self.assertIn(f"{MARKUP}: the words on the screen, every day up to March 13",
                      self.lines(named["days"][0]))
        self.assertEqual((self.seen["markup"], self.seen["apart"], named["tab"]),
                         (0, True, "JobOS: Acme Ltd, Read by agents"))

    def test_a_day_of_another_year_has_its_year(self):
        lines = self.lines(self.seen["named"]["days"][0])
        [picture] = self.written("when", at("2025-11-02 14:00"))
        for said in (f"a picture at {picture}", "the words on the screen, Sunday, November 2, 2025",
                     "searched the words on the screen, Tuesday, December 30, 2025 to Thursday, "
                     "January 1, 2026",
                     "searched what was said in meetings, Sunday, November 2, 2025 to Tuesday, "
                     "November 4, 2025"):
            with self.subTest(said=said):
                self.assertIn(f"Codex: {said}", lines)

    def test_a_word_that_a_later_jobos_wrote_is_told_as_it_is(self):
        self.assertIn("Codex: melodies", self.lines(self.seen["named"]["days"][0]))

    def test_several_pictures_or_words_of_one_minute_say_it_once(self):
        [eight] = self.written("minute", at("2026-03-14 08:00"))
        self.assertIn(f"Codex: the words on the screen, {eight}",
                      self.lines(self.seen["named"]["days"][0]))

    def test_a_stretch_over_midnight_has_both_days(self):
        """Also where it is asked for by the day on which it begins."""
        for seen in ("named", "friday"):
            with self.subTest(seen=seen):
                self.assertIn(f"Codex: the words on the screen, {self.seen['night']}",
                              self.lines(self.seen[seen]["days"][0]))

    def test_a_stretch_that_begins_or_ends_with_a_day_is_not_all_of_it(self):
        lines = self.lines(self.seen["named"]["days"][0])
        eight, _, midnight = self.written("minute", *self.MOMENTS)
        self.assertIn(f"Codex: the words on the screen, {midnight} to {eight}", lines)
        self.assertIn(f"Codex: the words on the screen, {self.seen['evening']}", lines)

    def test_the_words_of_a_link_are_such_as_the_timeline_takes(self):
        """It takes whole seconds for a stretch, and a moment with three digits at the most. What
        has no computer has the moment alone, and what has no beginning no link."""
        lines = {line[1].partition(": ")[2]: line[3] and dict(parse_qsl(line[3][1:]))
                 for line in self.seen["named"]["days"][0]["lines"]}
        [eight] = self.written("minute", at("2026-03-14 08:00"))
        start, laptop = at("2026-03-14 08:00"), self.who["laptop"]
        plain = {"job": "acme", "view": "timeline"}
        self.assertEqual(lines[f"a picture at {eight}"], {**plain, "at": f"{start}.25"})
        self.assertEqual(lines[f"the words on the screen, {eight}"], {
            **plain, "client": laptop, "at": f"{start}.5", "from": str(start),
            "to": str(start + 21), "clients": laptop})
        self.assertEqual(lines["the words on the screen, Sunday, November 2, 2025"],
                         {**plain, "day": "2025-11-02"})
        self.assertEqual(lines[f"the words on the screen, {self.seen['night']}"],
                         {**plain, "at": str(at("2026-03-13 23:00"))})
        self.assertIsNone(lines["the words on the screen, every day up to March 13"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unnamed(InReads):
    """A list with a program that gives no name, with more lines than an answer has."""

    HAS = ((at("2026-03-13 09:00"), "Hermes", "notes"),
           *((at("2026-03-13 10:00") + number, agent, "notes")
             for number in range(504) for agent in ("Hermes", reads_api.UNNAMED)),
           (at("2026-03-14 09:00"), "Hermes", "notes"))

    STEPS = """
    seen.both = view();
    seen.today = await press("Today");
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(reads, "MOST", 3)

    def test_under_the_list_stands_who_that_is_in_the_words_of_the_command(self):
        self.assertEqual(self.seen["both"]["hints"][0], reads_cli.UNNAMED)
        self.assertEqual(len(self.seen["today"]["hints"]), 1, "nobody without a name is in it")

    def test_a_day_with_more_lines_than_are_given_says_how_many_are_left_out(self):
        self.assertEqual([(len(day["lines"]), day["more"]) for day in self.seen["both"]["days"]],
                         [(1, ""), (2, "and before them 1,006 more, which are left out here")])


class ByAnotherClock(InReads):
    """The week around the moment at which the clock of `BY` is changed."""

    STEPS = MADE_UP + """
    made = function (moment) { return moment < /*CHANGE*/ ? /*BEFORE*/ : /*AFTER*/; };
    questions();
    seen.week = await press("7 days");
    seen.asked = questions();
    seen.named = await led("job=acme&view=reads&about=" + /*DAY*/);
    """

    @classmethod
    def given(cls):
        return {**super().given(), "CHANGE": cls.BY.change, "BEFORE": cls.BY.before,
                "AFTER": cls.BY.after, "DAY": cls.BY.day}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PutBack(ByAnotherClock):
    """One of the days has 25 hours, and an hour that comes twice is told apart by its offset."""

    BY = BACK
    NOW = BACK.change + 30 * 3600
    HAS = ((BACK.change + 60, "Hermes", "picture", BACK.change - 60, BACK.change - 60),)

    def test_the_days_begin_by_the_clock_of_the_job(self):
        [asked] = self.seen["asked"]
        lengths = [late - early for early, late in zip(asked["edges"], asked["edges"][1:])]
        self.assertEqual((sorted(lengths), max(lengths)),
                         ([24 * 3600] * 6 + [25 * 3600], 25 * 3600))
        self.assertIn(BACK.hours[0].start, asked["edges"])

    def test_a_time_that_comes_twice_has_its_offset(self):
        [day] = self.seen["week"]["days"]
        self.assertRegex(day["lines"][0][1], r"^Hermes: a picture at .+ [+-][0-9]{2}:[0-9]{2}$")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PassedOver(ByAnotherClock):
    """The clock is put forward over a whole day, which has no hour in which something was read."""

    BY = CASE["forward by a day at midnight"]
    NOW = BY.change + 36 * 3600
    HAS = ((BY.change - 60, "Hermes", "notes"),)

    def test_such_a_day_is_none_of_the_days_and_cannot_be_asked_for(self):
        """The server takes no two moments that are the same."""
        [asked] = self.seen["asked"]
        self.assertEqual(asked, {"edges": [self.BY.change + day * 24 * 3600
                                           for day in range(-4, 3)]})
        week = self.seen["week"]
        self.assertEqual((week["said"], [day["head"] for day in week["days"]]),
                         ("", ["Thursday, July 9, 2026"]))
        self.assertEqual(self.seen["named"], week)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Placed(InReads, Sized):
    """The view with all that can stand in it, in a window of the size `WINDOW`."""

    WINDOW = (1366, 768)
    LOW = 0             # how high a button is at the least, where a finger presses it
    NAME = "a_name_that_has_no_place_to_break_" + "a" * 26

    HAS = (*WEEK, (at("2026-03-14 11:00"), NAME, "search", at("2025-12-30 00:00"), None),
           (at("2026-03-14 11:01"), reads_api.UNNAMED, "words", at("2025-12-30 23:00"),
            at("2026-01-02 01:00"), LAPTOP))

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
    /* What of the view lies outside the window or has not the room that it needs, and the height of
       what a finger has to meet. */
    function placed() {
      const all = Array.from(holder.querySelectorAll("*")).filter(visible);
      const width = document.documentElement.clientWidth;
      return {
        wide: document.documentElement.scrollWidth > width,
        outside: all.filter(function (one) {
          return [lies(one), written(one)].some(function (box) {
            return box[0] < 0 || box[2] > width + 0.5;
          });
        }).map(function (one) { return one.textContent; }),
        low: all.filter(function (one) {
          return one.matches("button, input") && one.getBoundingClientRect().height < /*LOW*/;
        }).map(function (one) { return one.textContent; }),
        /* Whether every line has its time to the left of what it says, on the same height. */
        beside: Array.from(holder.querySelectorAll(".lines li")).every(function (one) {
          const [at, said] = Array.from(one.children).map(lies);
          return at[2] <= said[0] && Math.abs(at[1] - said[1]) < 2;
        })
      };
    }
    seen.week = placed();
    await press("Clear the list");
    seen.sure = placed();
    await day_of("2026-03-10");
    seen.day = placed();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "LOW": cls.LOW}

    def test_everything_has_its_room_and_nothing_lies_outside_the_window(self):
        for name in ("week", "sure", "day"):
            with self.subTest(sight=name):
                self.assertEqual(self.seen[name],
                                 {"wide": False, "outside": [], "low": [], "beside": True})


class InANarrowWindow(Placed):
    WINDOW, LOW = (390, 844), 43.5


class InAVeryNarrowWindow(Placed):
    WINDOW, LOW = (320, 640), 43.5


class AsTheCommand(unittest.TestCase):
    """The sentences that the page has in words of its own are those of the command."""

    def test_both_say_the_same(self):
        script = "".join(read("reads.js").split('" +\n')).replace('  "', "")
        for sentence in (reads_cli.NO_FENCE, reads_cli.UNNAMED, EMPTY, SURE):
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, script)
        self.assertIn(f"days: {reads.KEEP_DAYS}, says: \"A year\"", script)


if __name__ == "__main__":
    unittest.main()
