"""The view of what the models of a job's agent took, on the server's page, in a headless Chrome.

The page is driven as in `tests/test_page_settings_browser.py`. Its browser is on UTC, and the job's
clock is twelve hours behind it. The steps set the clock of the browser to a moment at which it is
another day there than by the job's clock, so a view that went by the wrong one would show other
days.

The requests are lines as the agent's plugin leaves them (`tests/test_usage_server.py`), with
made-up numbers and names. The server takes them in and sums them, which
`tests/test_usage_server_asked.py` holds. What the view says in the words of `jobos server usage`
is held against what the command prints of the same records.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import argparse
import contextlib
import io
import os
import re
import types
import unittest
from datetime import datetime
from unittest import mock

from jobos import paths
from jobos.server import agent_state, usage, usage_cli
from tests.clock_case import NOBODYS_ZONE, signed
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, BEHIND, CASE, MADE_UP
from tests.test_page_settings_browser import HOUR, Settled
from tests.test_page_tasks_browser import UNREACHABLE
from tests.test_usage_server import COUNTS, leave

NOTHING = dict.fromkeys(COUNTS)
"""The counts of a request that came back without any."""

TOKENS = ("These are tokens, not money: a provider says to no one what a request takes from a "
          "plan. Input that came from the provider's cache is counted apart. Counted since {}; an "
          "agent that reaches JobOS through jobos mcp asks its model by itself and is not in here.")


def at(text):
    """A moment by the clock of the job, such as `2026-03-14 22:35`."""
    return int(datetime.fromisoformat(f"{text}+00:00").timestamp()) + BEHIND


def took(when, new=0, cached=0, output=0, **more):
    """A request at a time by the clock of the job, with what it took."""
    return {"at": at(when), "new": new, "cached": cached, "written": 0, "output": output, **more}


def failed(when, ended, **more):
    """A request that got no answer."""
    return {"at": at(when), "ended": ended, **NOTHING, **more}


class InUsage(Settled):
    """A page that shows the view at the moment `NOW`, of a job whose agent made the requests of
    `HAS`. By the job's clock it is the evening of Saturday the 14th, and by the browser's the
    15th."""

    SET = {"zone": NOBODYS_ZONE}
    START = "job=acme&view=usage"
    NOW = at("2026-03-14 22:35")
    HAS = ()

    BEGIN = Settled.BEGIN + """
    /* The clock of the browser: the moment that it is given, and the time that has passed since. */
    const began = performance.now();
    Date.now = function () { return /*NOW*/ * 1000 + performance.now() - began; };
    /* Whether the server gives the view no answer. */
    let gone = /*GONE*/;
    const through = window.fetch;
    window.fetch = function (address, more) {
      return gone && String(address).indexOf("/usage") >= 0
        ? Promise.reject(new TypeError("no answer")) : through(address, more);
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
    function sees(holder, selector) {
      return Array.from(holder.querySelectorAll(selector)).filter(visible).map(function (one) {
        return one.textContent;
      });
    }
    /* The table of the models, row by row and cell by cell. */
    function table() {
      return Array.from(document.querySelectorAll("#view-usage .models tr")).map(function (row) {
        return Array.from(row.children).map(function (cell) { return cell.textContent; });
      });
    }
    /* The lines of a list: the name, what it took, and the sentences under them. */
    function uses(selector) {
      return Array.from(document.querySelectorAll(selector)).filter(visible).map(function (one) {
        return [sees(one, ".called").join(), sees(one, ".took").join(), sees(one, ".hint")];
      });
    }
    /* The bars: what each says, its parts from the bottom up, each with its fill and with where it
       begins and ends as shares of the height of the chart, and what stands under it. */
    function bars() {
      return Array.from(document.querySelectorAll("#view-usage .columns li")).filter(visible).map(
        function (one) {
          return {
            says: one.querySelector("button").getAttribute("aria-label"),
            parts: Array.from(one.querySelectorAll(".fill")).map(function (part) {
              const top = Number(part.getAttribute("y"));
              return [part.getAttribute("class"), 100 - top - Number(part.getAttribute("height")),
                      100 - top];
            }),
            under: sees(one, ".date").join()
          };
        });
    }
    /* What stands in the view. */
    function usage() {
      const holder = byId("view-usage");
      return {
        title: byId("title").textContent, tab: document.title, said: byId("said").textContent,
        clock: byId("clock").textContent, words: words(),
        periods: sees(holder, ".days button[aria-pressed]"),
        pressed: sees(holder, ".days button[aria-pressed=true]"),
        back: sees(holder, ".days button:not([aria-pressed])").join(),
        sums: sees(holder, ".sums").filter(Boolean), heads: sees(holder, "h2, h3"),
        used: uses("#view-usage .used .use"), idle: uses("#view-usage .unused .use"),
        alone: sees(holder, ".use button[aria-pressed=true] .called"), table: table(),
        press: sees(holder, ".part > .hint").join(),
        scale: sees(holder, ".scale").join(), bars: bars(), under: sees(holder, ".under").join(),
        none: sees(holder, ".none p:not(.command), .none code").filter(Boolean),
        waits: sees(holder, ".waits").join(),
        counting: sees(holder, ".counting .hint")
      };
    }
    /* The moments that the view asked for since the last call, question by question. */
    function edges() {
      return asked.splice(0).filter(function (one) { return one[0] === "usage"; }).map(
        function (one) { return one[1].edges.split(",").map(Number); });
    }
    function button(says) {
      return Array.from(byId("view-usage").querySelectorAll("button")).filter(function (one) {
        return visible(one) && one.textContent === says;
      })[0];
    }
    async function press(says) {
      await after(function () { button(says).click(); });
      return usage();
    }
    async function led(address) {
      await opened(address);
      return usage();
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
        cls.kept = cls.root / "kept"
        cls.state = paths.prepare(paths.dirs(env={"JOBOS_HOME": str(cls.kept)})).state
        cls.store.usage.clock = lambda: cls.NOW
        cls.leaves(*cls.HAS)
        while cls.store.usage.take(cls.state):
            pass

    @classmethod
    def leaves(cls, *lines):
        """Leave the lines of these requests as the plugin does."""
        for values in lines:
            leave(cls.state, **values)

    @classmethod
    def counted(cls, name, number, moment):
        """Have the plugin's number `name` be this one, which last grew at a moment."""
        path = cls.state / usage.DIRECTORY / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"." * number)
        os.utime(path, (moment, moment))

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
    def load(cls):
        cls.service.state = cls.state
        super().load()

    MOMENTS = ()        # those that a test writes as the page does
    GONE = False        # whether the first question of the view gets no answer

    @classmethod
    def given(cls):
        return {"NOW": cls.NOW, "MOMENTS": list(cls.MOMENTS), "GONE": cls.GONE}

    def day(self, moment):
        """The day of a moment as the page writes it."""
        return self.seen["writes"][str(moment)]["day"]

    def timed(self, moment):
        return f"{self.day(moment)} at {self.seen['writes'][str(moment)]['minute']}"

    @classmethod
    def printed(cls, *words):
        """The lines that `jobos server usage` prints of the same records at the same moment."""
        actions = argparse.ArgumentParser()
        usage_cli.add_parsers(actions.add_subparsers(), lambda run: run)
        args, out = actions.parse_args(["usage", *words]), io.StringIO()
        with (mock.patch.object(usage_cli.run, "store_path", lambda dirs: cls.root / "server.db"),
              mock.patch.object(usage_cli, "time", types.SimpleNamespace(time=lambda: cls.NOW)),
              mock.patch.dict(os.environ, {"JOBOS_HOME": str(cls.kept)}),
              contextlib.redirect_stdout(out)):
            status = args.run(args)
        if status:
            raise AssertionError(f"the command ended with status {status}")
        return out.getvalue().splitlines()

    def as_the_page(self, sentence):
        """A sentence of the command with its days and times as the page writes them."""
        def written(found):
            day, time = found.groups()
            moment = at(f"{day} {time or '12:00'}")
            return self.timed(moment) if time else self.day(moment)
        return re.sub(r"(\d{4}-\d\d-\d\d)(?: at (\d\d:\d\d))?", written, sentence)


WEEK = (
    # The first moment of the seven days, and the last one before them.
    took("2026-03-08 00:00", 31_000, 400_000, 2_204),
    took("2026-03-07 23:59", 5_000, 31_377, 10, what="scheduled"),
    took("2026-03-10 23:59", 20_000, 500_000, 150),
    failed("2026-03-11 12:00", "sign_in"),
    failed("2026-03-12 09:14", "limit"),
    {**took("2026-03-12 09:20", 18_000, 160_220), "output": None},
    took("2026-03-12 09:21", 900, 0, 7, task="vision"),
    failed("2026-03-12 09:22", "time", task="vision"),
    took("2026-03-14 10:00", 110, 0, 1, task="approval"),
    took("2026-03-10 22:00", 21_000, 286_940, 300, what="daily_pass"),
    took("2026-03-13 22:00", 23_000, 100, 1_118, what="daily_pass"),
    # A word that a later plugin wrote, at the first request of all.
    {**took("2026-02-27 08:00", 0, 0, 2, what="heartbeat"), "new": None})
"""What the agent of a job asked for: ten requests in the seven days up to the 14th, one the minute
before them, and one two weeks before."""

LAST = at("2026-03-12 09:14")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Week(InUsage):
    HAS = WEEK
    BUDGET = 400_000
    MOMENTS = tuple(at(text) for text in (
        "2026-02-27 08:00", "2026-02-27 12:00", "2026-03-07 12:00", "2026-03-12 09:14",
        "2026-03-13 22:00", "2026-03-14 10:00", "2026-03-14 12:00"))

    STEPS = """
    seen.week = usage();
    seen.asked = edges();
    seen.titles = byId("view-usage").getAttribute("aria-labelledby");
    seen.reads = [document.querySelector("#view-usage .sums").getAttribute("role")];
    seen.inks = ["7 days", "Today"].map(function (name) {
      const style = getComputedStyle(button(name));
      return [style.backgroundColor, style.color];
    });
    for (const name of ["Today", "30 days", "90 days"]) {
      seen[name] = await press(name);
    }
    seen["asked then"] = edges();
    /* While the next answer is under way, and while there is nothing to say. */
    byId("view-usage").querySelector(".sums").textContent = "";
    seen.reads.push(visible(byId("view-usage").querySelector(".sums")));
    seen.usual = await press("7 days");
    seen.unknown = await led("job=acme&view=usage&days=12");
    seen.named = await led("job=acme&view=usage&days=30");
    await job("globex");
    seen.other = usage();
    await job("acme");
    await chosen("Tasks");
    seen.left = byId("view-usage").childElementCount;
    seen.elsewhere = words();
    await chosen("AI usage");
    seen.again = usage();
    edges();
    await sleep(150000);
    seen["by itself"] = edges();
    """

    def days(self, first, last="2026-03-15"):
        """The first moments of the days from one to another by the job's clock."""
        return list(range(at(f"{first} 00:00"), at(f"{last} 00:00") + 1, 24 * 3600))

    def test_it_opens_on_seven_days_up_to_the_jobs_today(self):
        """The heading is the page's, which says whose clock it is under it."""
        week = self.seen["week"]
        self.assertEqual((week["title"], week["tab"], self.seen["titles"]),
                         ("Acme Ltd, AI usage", "JobOS: Acme Ltd, AI usage", "title"))
        self.assertEqual(week["clock"], f"Times are acme's clock ({NOBODYS_ZONE}).")
        self.assertEqual((week["periods"], week["pressed"], week["back"]),
                         (["Today", "7 days", "30 days", "90 days"], ["7 days"], ""))
        self.assertEqual(self.seen["asked"], [self.days("2026-03-08")])
        self.assertEqual(week["words"], {"job": "acme", "view": "usage"})

    def test_the_period_that_is_chosen_is_seen_and_its_sums_are_read_out(self):
        """The button of that period has the colors of the others the other way around."""
        chosen, other = self.seen["inks"]
        self.assertNotEqual(chosen[0], other[0])
        self.assertEqual(chosen[0], other[1])
        self.assertEqual(self.seen["reads"], ["status", True], "it is there also without words")

    def test_the_line_of_sums_says_what_was_taken_in_which_period(self):
        """A sum that lacks a count has a + behind it."""
        self.assertEqual(self.seen["week"]["sums"], [
            "117,790+ tokens of new input and output in 10 requests, March 8 to 14. 1,347,260 more "
            "were read again from the provider's cache."])
        self.assertEqual(self.seen["Today"]["sums"], [
            f"111 tokens of new input and output in 1 request on {self.day(self.MOMENTS[-1])}."])
        self.assertEqual(self.seen["30 days"]["sums"], [
            "122,802+ tokens of new input and output in 12 requests, February 13 to March 14. "
            "1,378,637 more were read again from the provider's cache."])
        self.assertEqual(self.seen["90 days"]["sums"][0].partition(", ")[2].partition(". ")[0],
                         "December 15, 2025 to March 14, 2026")

    def test_each_period_is_asked_for_by_its_days_and_stands_in_the_address(self):
        """Today by its hours. Seven days are the usual ones, and the address says nothing of them.
        A number of days that no button has leads to them."""
        today = at("2026-03-14 00:00")
        self.assertEqual(self.seen["asked then"], [
            list(range(today, today + 24 * HOUR + 1, HOUR)), self.days("2026-02-13"),
            self.days("2025-12-15")])
        for name, days in (("Today", "1"), ("30 days", "30"), ("90 days", "90")):
            with self.subTest(period=name):
                self.assertEqual(self.seen[name]["pressed"], [name])
                self.assertEqual(self.seen[name]["words"],
                                 {"job": "acme", "view": "usage", "days": days})
        for name in ("usual", "unknown"):
            self.assertEqual(self.seen[name], self.seen["week"], name)
        self.assertEqual(self.seen["named"], self.seen["30 days"])

    def test_each_part_says_what_it_is_and_what_it_took(self):
        """The largest first. One that has no request in the period stands below, also one that a
        later plugin named."""
        week = self.seen["week"]
        self.assertEqual(week["heads"], ["What it was for", "Not used in this period",
                                         "Models and tokens", "How this is counted"])
        (chats, does), (daily, records), (scheduled, runs) = (
            usage.WHAT[word] for word in ("chats", "daily_pass", "scheduled"))
        self.assertEqual([one[:2] for one in week["used"]],
                         [[chats, "72,372+ tokens in 8 requests"],
                          [daily, "45,418 tokens in 2 requests"]])
        self.assertEqual([one[2][:2] for one in week["used"]], [
            [does, f"Last used on {self.timed(at('2026-03-14 10:00'))}."],
            [records, f"Last used on {self.timed(at('2026-03-13 22:00'))}."]])
        self.assertEqual(week["used"][1][2][2:], [])
        self.assertEqual(week["idle"], [
            ["heartbeat", "", [f"Last used on {self.day(at('2026-02-27 12:00'))}."]],
            [scheduled, "", [runs, f"Last used on {self.day(at('2026-03-07 12:00'))}."]]])
        month = self.seen["30 days"]
        self.assertEqual([one[0] for one in month["used"]], [chats, daily, scheduled, "heartbeat"])
        self.assertEqual((month["idle"], month["heads"]),
                         ([], ["What it was for", "Models and tokens", "How this is counted"]))
        self.assertEqual(month["used"][3][1:], ["2+ tokens in 1 request", [
            f"Last used on {self.timed(at('2026-02-27 08:00'))}."]])

    def test_a_request_without_an_answer_is_told_apart_from_a_side_request_without_one(self):
        """The last failure is named, with its reason, also after a later request went well."""
        self.assertEqual(self.seen["week"]["used"][0][2][2:], [
            "3 of the requests of your chats were side requests of Hermes: vision 2 (1 got no "
            "answer), approval 1.",
            f"Of the other requests, 2 got no answer. The last was in your chats on "
            f"{self.timed(LAST)}: the provider's limit was reached."])

    def test_how_it_is_counted_stands_below(self):
        since = self.day(at("2026-02-27 12:00"))
        self.assertEqual(self.seen["week"]["counting"], [
            TOKENS.format(since),
            "1 request came back without all of its counts. What it gave is in the sums, and a + "
            "marks each sum that is too low by the rest."])
        self.assertEqual(self.seen["Today"]["counting"], [TOKENS.format(since)])

    def test_the_period_stays_with_another_job_and_the_view_keeps_nothing_when_it_is_left(self):
        other = self.seen["other"]
        self.assertEqual((other["words"], other["pressed"]),
                         ({"job": "globex", "view": "usage", "days": "30"}, ["30 days"]))
        self.assertEqual((other["used"], other["counting"]), ([], []))
        self.assertEqual(self.seen["left"], 0)
        self.assertEqual(self.seen["elsewhere"]["days"], "30")
        self.assertEqual(self.seen["again"], self.seen["30 days"])

    def test_it_does_not_ask_again_by_itself(self):
        self.assertEqual(self.seen["by itself"], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyReads(InUsage):
    HAS = WEEK
    READ_ONLY = True

    STEPS = """
    seen.week = usage();
    seen.changes = handed.usage().changes();
    """

    @classmethod
    def sent(cls, name, data):
        data = super().sent(name, data)
        if name == "usage.js":
            data += b"\nwindow.handed = { usage: function () { return page; } };\n"
        return data

    def test_a_key_that_only_reads_sees_the_whole_view(self):
        week = self.seen["week"]
        self.assertIs(self.seen["changes"], False)
        self.assertEqual((week["said"], len(week["used"]), len(week["idle"])), ("", 2, 2))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Words(InUsage):
    """The sentences that stand in the view and in the command. The numbers that are of all jobs are
    first several and then one each."""

    HAS = (*WEEK, failed("2026-03-13 22:05", "error", what="daily_pass"),
           {**took("2026-03-13 22:06", 7), "cached": None})
    UNTOLD, DROPPED = at("2026-03-02 12:00"), at("2026-03-05 12:00")
    MOMENTS = (*Week.MOMENTS, at("2026-03-13 22:05"), UNTOLD, DROPPED)

    STEPS = """
    seen.several = usage();
    await beside("one each");
    seen.one = await press("Today");
    """

    @classmethod
    def records(cls):
        super().records()
        cls.counted("unattributed", 1_300, cls.UNTOLD)
        cls.counted("dropped", 12, cls.DROPPED)

    @classmethod
    def load(cls):
        cls.several = cls.printed("acme")       # before the steps change what is counted
        super().load()

    @classmethod
    def beside(cls, what):
        cls.leaves({**took("2026-03-14 22:00", 7), "cached": None},
                   failed("2026-03-14 22:01", "model", task="title"))
        cls.counted("unattributed", 1, cls.UNTOLD)
        cls.counted("dropped", 1, cls.DROPPED)

    def said(self, name):
        """The sentences of the view that the command has too, in the view's order."""
        found = self.seen[name]
        return [*(sentence for _, _, says in found["used"] for sentence in says[2:]),
                *found["counting"][1:]]

    def of_the_command(self, lines):
        """The same of what the command printed: what stands between the days and the sentence on
        since when."""
        (last,) = [number for number, line in enumerate(lines) if line.startswith("Counted since")]
        return [self.as_the_page(line) for line in
                lines[max(number for number, line in enumerate(lines[:last]) if not line) + 1:last]]

    def test_the_view_says_what_the_command_says_in_its_words_and_in_its_order(self):
        """Only the requests without an answer are told apart by the part of the agent here, under
        whose name each sentence stands. The command has one sentence for all of them, which names
        the last."""
        self.assertEqual(self.seen["one"]["sums"], [
            f"118 tokens of new input and output in 3 requests on "
            f"{self.day(at('2026-03-14 12:00'))}. 0+ more were read again from the provider's "
            "cache."])
        told = self.said("one")
        self.assertEqual(told, self.of_the_command(self.printed("acme", "--days", "1")))
        self.assertEqual(len(told), 4)
        self.assertRegex(told[0], "^2 of the requests of your chats were side requests of Hermes: ")

    def test_it_says_of_several_what_the_command_says_of_several(self):
        view, command = self.said("several"), self.of_the_command(self.several)
        failure = [sentence for sentence in view if "got no answer. " in sentence]
        self.assertEqual(failure, [
            f"Of the other requests, 2 got no answer. The last was in your chats on "
            f"{self.timed(LAST)}: the provider's limit was reached.",
            f"1 request got no answer. It was in the daily pass on "
            f"{self.timed(at('2026-03-13 22:05'))}: the request failed."])
        self.assertEqual([sentence for sentence in view if sentence not in failure],
                         [sentence for sentence in command if "got no answer. " not in sentence])
        self.assertEqual(view[-2:], [
            f"1,300 requests of this computer's Hermes could not be told to a job, and are in no "
            f"job's sums. The last was on {self.day(self.UNTOLD)}.",
            f"At least 12 requests were not counted, the last on {self.day(self.DROPPED)}: the "
            "server was stopped and too many waited, or the disk took no more."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WithoutItsModel(InUsage):
    """The model that is set for the scheduled jobs of the agent is not there."""

    LOST = at("2026-03-14 22:01")
    MOMENTS = (LOST,)
    HAS = (failed("2026-03-14 22:01", "model", what="meetings", model="gpt-6-moon"),)
    AGENT = {"has": "hermes", "daily": {"stands": "none", "does": "", "at": None}, "models": {
        "gpt-6-moon": ("Hermes's scheduled jobs have a model of their own: `hermes config get "
                       "cron.model` shows which, and `hermes config unset cron.model` has them use "
                       "the agent's own.")}}

    STEPS = """
    seen.told = usage();
    seen.commands = sees(byId("view-usage"), ".hint code");
    """

    @classmethod
    def load(cls):
        cls.service.agent = lambda job: cls.AGENT
        super().load()

    def test_the_view_says_what_changes_it_as_the_command_does(self):
        [[_, _, says]] = self.seen["told"]["used"]
        self.assertEqual(says[-1], (
            f"1 request got no answer. It was in the records of meetings on "
            f"{self.timed(self.LOST)}: the provider does not have this model. "
            + self.AGENT["models"]["gpt-6-moon"].replace("`", "")))
        self.assertEqual(self.seen["commands"],
                         ["hermes config get cron.model", "hermes config unset cron.model"])
        with mock.patch.object(agent_state, "told", return_value=self.AGENT):
            [line] = [line for line in self.printed("acme") if "got no answer" in line]
        self.assertEqual(self.as_the_page(line).replace("`", ""), says[-1])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Nothing(InUsage):
    """A job of which nothing was ever counted, and one without a request in the period."""

    START = "job=globex&view=usage"
    HAS = (took("2026-03-02 09:00", 1, 1),
           failed("2026-03-03 09:05", "error", what="daily_pass", task="vision"))
    MOMENTS = tuple(at(f"2026-03-{day} 12:00") for day in ("02", "03", "05"))

    STEPS = """
    const wrote = [];
    let refuses = false;
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) {
        wrote.push(text);
        return refuses ? Promise.reject(new Error("not allowed")) : Promise.resolve();
      }
    } });
    seen.never = usage();
    button("Copy the command").click();
    await sleep(100);
    seen.copied = [button("Copied") !== undefined, byId("copied").textContent];
    await sleep(3000);
    refuses = true;
    button("Copy the command").click();
    await sleep(100);
    seen.refused = [String(getSelection()), sees(byId("view-usage"), ".trouble")];
    seen.wrote = wrote;
    await beside("some were not counted");
    seen.dropped = await press("30 days");
    await beside("another agent has the job");
    seen.another = await press("7 days");
    await beside("the Hermes agent has another job");
    seen.second = await press("30 days");
    await beside("a Hermes agent has the job");
    seen.has = await press("7 days");
    seen.lately = await led("job=acme&view=usage");
    seen.month = await press("30 days");
    """

    COMMAND = "jobos hermes install globex"
    AGENTS = {"another agent has the job": {"has": "other", "daily": {"does": COMMAND}},
              "the Hermes agent has another job": {
                  "has": None, "makes": "hermes profile create globex",
                  "daily": {"does": f"{COMMAND} --profile globex"}},
              "a Hermes agent has the job": {"has": "hermes"}}

    @classmethod
    def records(cls):
        super().records()
        cls.settings.change("globex", {"zone": NOBODYS_ZONE}, "command")

    @classmethod
    def beside(cls, what):
        if what in cls.AGENTS:
            cls.service.agent = lambda job: cls.AGENTS[what]
        else:
            cls.counted("dropped", 3, at("2026-03-05 12:00"))

    def test_a_job_that_has_its_agent_is_not_to_be_given_to_one_again(self):
        """As the command says it. No other agent than a Hermes agent leaves a line for its
        requests."""
        told = self.seen["dropped"]["none"][-1]
        self.assertEqual(self.seen["has"]["none"], [
            "Nothing was asked of a model through the agent of globex yet. JobOS counts what it "
            "asks, from the next start of Hermes after it was given the job.", told])
        self.assertEqual(self.seen["another"]["none"], self.seen["dropped"]["none"])
        self.assertIn(self.COMMAND, " ".join(self.seen["another"]["none"]))

    def test_the_agent_of_another_job_is_left_there_as_the_command_says_it(self):
        self.assertEqual(self.seen["second"]["none"], [
            "Nothing has been counted for globex yet. JobOS counts what the job's agent asks of a "
            "model in Hermes, from the next start of Hermes after: hermes profile create globex, "
            "and then", f"{self.COMMAND} --profile globex", self.seen["dropped"]["none"][-1]])

    def test_nothing_counted_and_nothing_in_the_period_are_told_apart(self):
        never, lately = self.seen["never"], self.seen["lately"]
        self.assertEqual(" ".join(never["none"]), self.printed("globex")[0])
        self.assertEqual((never["sums"], never["heads"], never["used"], never["idle"]),
                         ([], [], [], []))
        self.assertEqual(lately["none"], ["No request in this period. The last was on "
                                          f"{self.day(at('2026-03-03 12:00'))}."])
        self.assertEqual((lately["sums"], lately["heads"]),
                         ([], ["What it was for", "Not used in this period",
                               "How this is counted"]))
        self.assertEqual([one["bars"] for one in (never, lately)], [[], []], "nothing is drawn")
        self.assertEqual([one["press"] for one in (never, lately)], ["", ""],
                         "and nothing can be pressed to have it alone")
        self.assertEqual([one[0] for one in lately["idle"]],
                         [name for word, (name, _) in usage.WHAT.items()
                          if word not in usage.SWITCHED_ON])
        self.assertEqual([one[2][-1] for one in lately["idle"]],
                         [f"Last used on {self.day(at('2026-03-02 12:00'))}.",
                          f"Last used on {self.day(at('2026-03-03 12:00'))}.", "Not used yet."])

    def test_one_of_each_is_said_as_one(self):
        month = self.seen["month"]
        self.assertEqual(month["none"], [])
        self.assertEqual(month["sums"], [
            "1 token of new input and output in 2 requests, February 13 to March 14. 1 more was "
            "read again from the provider's cache."])
        self.assertEqual([one[1] for one in month["used"]],
                         ["1 token in 1 request", "0 tokens in 1 request"])
        self.assertEqual(month["used"][1][2][-1], "1 of the requests of the daily pass was a side "
                                                  "request of Hermes: vision 1 (1 got no answer).")

    def test_the_command_that_begins_the_counting_is_copied(self):
        self.assertEqual(self.seen["wrote"], [self.COMMAND] * 2)
        self.assertEqual(self.seen["copied"], [True, "The text is on the clipboard."])
        self.assertEqual(self.seen["refused"], [self.COMMAND, [
            "The browser did not let this page copy. The text is selected: copy it yourself."]])

    def test_what_was_counted_for_no_job_stands_under_it(self):
        """It can be why there is nothing."""
        self.assertEqual(self.seen["dropped"]["none"][-1],
                         self.as_the_page(self.printed("globex")[1]))
        self.assertEqual(self.seen["dropped"]["counting"], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unanswered(InUsage):
    HAS = WEEK
    GONE = True

    STEPS = """
    seen.first = usage();
    gone = false;
    seen.then = await press("30 days");
    gone = true;
    seen.lost = await press("Today");
    gone = false;
    seen.found = await press("Today");
    """

    def test_where_no_answer_comes_the_view_says_so_and_shows_no_other_period(self):
        for name, period in (("first", "7 days"), ("lost", "Today")):
            with self.subTest(step=name):
                step = self.seen[name]
                self.assertEqual((step["said"], step["pressed"]), (UNREACHABLE, [period]))
                self.assertEqual((step["sums"], step["heads"], step["used"], step["bars"]),
                                 ([], [], [], []))
        for name in ("then", "found"):
            with self.subTest(step=name):
                step = self.seen[name]
                self.assertEqual((step["said"], len(step["sums"]), len(step["used"]) > 0),
                                 ("", 1, True))


HOW = "Point at a bar, or go to it with the keyboard, to read here what was taken then."
OPENS = f"{HOW} Press a day to see its hours."


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Bars(InUsage):
    """The chart of the week of `WEEK`, and in the month a day with six parts, two of which a later
    plugin wrote."""

    HAS = (*WEEK, *(took("2026-02-20 10:00", 100 * number, what=word) for number, word in enumerate(
        ("zebra", "scheduled", "heartbeat", "daily_pass", "chats"), 1)),
        {**took("2026-02-21 10:00", 50), "output": None},
        took("2026-02-21 11:00", 30, what="daily_pass"),
        {**took("2026-02-22 10:00", 1), "output": None}, took("2026-02-23 10:00", 1),
        failed("2026-03-14 22:30", "limit", job="globex"))      # today by the browser's clock too

    STEPS = """
    const chart = document.querySelector("#view-usage .columns");
    /* The fill before the name of each part in the lists, or null. */
    function swatches() {
      return Array.from(document.querySelectorAll("#view-usage .use")).filter(visible).map(
        function (one) {
          const fill = one.querySelector(".fill");
          return [one.querySelector(".called").textContent, fill && fill.getAttribute("class")];
        });
    }
    seen.week = usage();
    seen.swatches = { week: swatches() };
    seen.heights = [];
    Array.from(chart.querySelectorAll("svg")).forEach(function (one) {
      const box = one.getBoundingClientRect();
      seen.heights.push([box.top - chart.getBoundingClientRect().top,
                         one.parentNode.getBoundingClientRect().bottom - box.bottom, box.height]);
    });
    /* The colors of the page: of what is said, of what is said beside it, and of the lines. */
    seen.page = [getComputedStyle(document.querySelector("#view-usage .called")).color,
                 getComputedStyle(document.querySelector("#view-usage .hint")).color,
                 getComputedStyle(chart).borderTopColor];

    /* The pointer on one bar and the keyboard's place on another. */
    const buttons = Array.from(chart.querySelectorAll("button"));
    function says() {
      return document.querySelector("#view-usage .under").textContent;
    }
    function pointer(kind, one) {
      one.dispatchEvent(new PointerEvent(kind));
      return says();
    }
    seen.line = {};
    seen.line.over = pointer("pointerenter", buttons[2]);
    seen.line.gone = pointer("pointerleave", buttons[2]);
    buttons[4].focus();
    seen.line.focus = says();
    seen.line.both = pointer("pointerenter", buttons[0]);
    seen.line.left = pointer("pointerleave", buttons[0]);
    buttons[4].blur();
    seen.line.none = says();
    buttons[4].focus();
    pointer("pointerenter", buttons[4]);
    seen.month = await press("30 days");
    /* The colors of each fill in the chart, and in the list below. */
    seen.inks = ["#view-usage .columns .fill", "#view-usage .use .fill"].map(function (selector) {
      return Object.fromEntries(Array.from(document.querySelectorAll(selector)).map(
        function (one) {
          const style = getComputedStyle(one);
          return [one.getAttribute("class"), [style.fill, style.stroke, style.vectorEffect]];
        }));
    });
    seen.swatches.month = swatches();
    seen.today = await press("Today");
    await job("globex");
    seen.failed = usage();
    await job("acme");
    seen.quarter = await press("90 days");
    seen.widths = Array.from(document.querySelectorAll("#view-usage .columns li")).map(
      function (one) { return one.getBoundingClientRect().width; });
    """

    def bar(self, name, day):
        """The bar of a day by what it says."""
        (found,) = [one for one in self.seen[name]["bars"] if f", {day}: " in one["says"]]
        return found

    def test_the_bars_are_as_high_as_the_answer_says_with_their_parts_in_one_order(self):
        """The fullest bar is as high as the chart, and its number stands over it. The part that
        took most in the whole period is at the bottom of each, also on a day on which it took
        less."""
        self.assertEqual(self.seen["week"]["scale"], "41,450 tokens")
        most, bars = 41_450, self.seen["week"]["bars"]
        wanted = [
            [("chats", 33_204)], [], [("chats", 20_150), ("daily_pass", 21_300)], [("chats", 0)],
            [("chats", 18_907)], [("daily_pass", 24_118)], [("chats", 111)]]
        self.assertEqual(len(bars), len(wanted))
        for bar, parts in zip(bars, wanted):
            with self.subTest(bar=bar["says"]):
                self.assertEqual([part[0] for part in bar["parts"]],
                                 [f"fill {word}" for word, _ in parts])
                stood = 0
                for (_, begins, ends), (_, took_then) in zip(bar["parts"], parts):
                    self.assertAlmostEqual(begins, stood, places=6)
                    stood += 100 * took_then / most
                    self.assertAlmostEqual(ends, stood, places=6)

    def test_a_period_in_which_every_request_failed_has_bars_without_a_height(self):
        failed = self.seen["failed"]
        self.assertEqual((failed["pressed"], failed["scale"]), (["Today"], "0 tokens"))
        self.assertEqual([(one["says"].partition(": ")[2], one["parts"]) for one in failed["bars"]
                          if one["parts"]],
                         [("0 tokens in 1 request. Your chats 0.", [["fill chats", 0, 0]])])

    def test_every_bar_has_the_same_room_also_one_with_a_day_under_it(self):
        self.assertEqual(len(self.seen["widths"]), 90)
        self.assertLess(max(self.seen["widths"]) - min(self.seen["widths"]), 0.1)

    def test_every_drawing_is_as_high_as_the_chart(self):
        """So a share of the drawing is the same share of the chart in every bar."""
        first = self.seen["heights"][0]
        self.assertGreater(first[2], 100)
        for over, below, height in self.seen["heights"]:
            self.assertAlmostEqual(height, first[2], places=3)
            self.assertAlmostEqual(over, 1, delta=0.5)      # the line at the top of the chart
            self.assertAlmostEqual(below, 1, delta=0.5)     # and the one at its foot

    def test_a_bar_says_its_day_its_tokens_its_requests_and_its_largest_parts(self):
        self.assertEqual([one["says"] for one in self.seen["week"]["bars"]], [
            "Sunday, March 8: 33,204 tokens in 1 request. Your chats 33,204.",
            "Monday, March 9: no request.",
            "Tuesday, March 10: 41,450 tokens in 2 requests. The daily pass 21,300, your chats "
            "20,150.",
            "Wednesday, March 11: 0 tokens in 1 request. Your chats 0.",
            "Thursday, March 12: at least 18,907 tokens in 4 requests. Your chats at least 18,907.",
            "Friday, March 13: 24,118 tokens in 1 request. The daily pass 24,118.",
            "Saturday, March 14: 111 tokens in 1 request. Your chats 111."])
        self.assertEqual(self.bar("month", "February 20")["says"],
                         "Friday, February 20: 1,500 tokens in 5 requests. Your chats 500, the "
                         "daily pass 400, heartbeat 300, other scheduled jobs 200.")
        self.assertEqual([self.bar("month", f"February {day}")["says"] for day in (21, 22, 23)], [
            "Saturday, February 21: at least 80 tokens in 2 requests. Your chats at least 50, the "
            "daily pass 30.",
            "Sunday, February 22: at least 1 token in 1 request. Your chats at least 1.",
            "Monday, February 23: 1 token in 1 request. Your chats 1."])

    def test_a_word_that_the_script_does_not_know_is_drawn_and_named(self):
        """With the outline alone, in the chart and before its name."""
        self.assertEqual([part[0] for part in self.bar("month", "February 20")["parts"]],
                         ["fill chats", "fill daily_pass", "fill scheduled", "fill", "fill"])
        self.assertEqual(self.seen["swatches"], {
            "week": [["Your chats", "fill chats"], ["The daily pass", "fill daily_pass"],
                     ["heartbeat", None], ["Other scheduled jobs", None], ["zebra", None]],
            "month": [["Your chats", "fill chats"], ["The daily pass", "fill daily_pass"],
                      ["Other scheduled jobs", "fill scheduled"], ["heartbeat", "fill"],
                      ["zebra", "fill"]]})

    def test_a_part_is_told_from_the_others_by_how_dark_it_is_and_by_its_outline(self):
        """The red of the page is for what was recorded and stands for no part."""
        ink, muted, line = self.seen["page"]
        self.assertEqual(len({ink, muted, line}), 3)
        fills = {"fill chats": [ink, "none"], "fill daily_pass": [muted, "none"],
                 "fill scheduled": [line, muted], "fill": ["none", muted]}
        # The outline is as thin however far the drawing is stretched.
        wanted = {name: [*colors, "non-scaling-stroke"] for name, colors in fills.items()}
        self.assertEqual(self.seen["inks"], [wanted, wanted])

    def test_the_line_below_says_what_the_label_of_the_bar_says(self):
        """The bar under the pointer comes first, and then the one with the keyboard's place.
        Nothing of a bar stays when another period is drawn."""
        said = [one["says"] for one in self.seen["week"]["bars"]]
        self.assertEqual(self.seen["line"], {
            "over": said[2], "gone": OPENS, "focus": said[4], "both": said[0], "left": said[4],
            "none": OPENS})
        self.assertEqual([self.seen[name]["under"] for name in ("week", "month", "today")],
                         [OPENS, OPENS, HOW])

    def test_the_days_stand_under_the_bars_as_far_as_there_is_room(self):
        self.assertEqual([one["under"] for one in self.seen["week"]["bars"]],
                         ["Sun 8", "Mon 9", "Tue 10", "Wed 11", "Thu 12", "Fri 13", "Sat 14"])
        for name, days in (("month", 30), ("quarter", 90)):
            with self.subTest(period=name):
                under = [one["under"] for one in self.seen[name]["bars"]]
                self.assertEqual(len(under), days)
                self.assertEqual([place for place, day in enumerate(under) if day],
                                 list(range((days - 1) % 7, days, 7)))
                self.assertEqual(under[-1:] + under[-8:-7] + under[-15:-14],
                                 ["Sat 14", "Sat 7", "Sat 28"])


HEADS = ["Provider", "Model", "Requests", "New input", "Cached input", "Output"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Alone(InUsage):
    """One part of the agent alone in the chart and in the table."""

    LARGE, SMALL = {"provider": "<b>api</b>", "model": "large-1"}, {"model": "<i>small</i>"}

    HAS = (*(took("2026-03-10 10:00", 1_000 * number, 10 * number, number, **model)
             for number, model in ((4, LARGE), (2, SMALL))),
           {**took("2026-03-11 10:00", 500, 0, **LARGE), "output": None},
           {**took("2026-03-11 11:00", 0, 0, 3, provider="", model=""), "new": None,
            "cached": None},
           took("2026-03-10 22:00", 3_000, 7, 5, what="daily_pass", **SMALL),
           took("2026-03-12 22:00", 1_500, 0, 5, what="daily_pass", **SMALL),
           took("2026-02-20 10:00", 90, what="scheduled", **SMALL))

    STEPS = """
    const holder = byId("view-usage");
    /* Press the line of a part, and say what stands there then and what was asked for. */
    async function part(name) {
      const line = Array.from(holder.querySelectorAll(".use button")).filter(function (one) {
        return one.querySelector(".called").textContent === name;
      })[0];
      edges();
      line.focus();
      line.click();
      const same = document.activeElement === line;
      await sleep(500);
      return Object.assign(usage(), { asked: edges(), same: same });
    }
    const details = holder.querySelector("details");
    seen.open = [details.open];
    seen.all = usage();
    seen.kinds = [holder.querySelectorAll(".models tbody th[scope=row]").length,
                  holder.querySelectorAll(".models thead th[scope=col]").length,
                  holder.querySelectorAll(".models b, .models i").length];
    details.querySelector("summary").click();
    seen.daily = await part("The daily pass");
    seen.marks = Array.from(holder.querySelectorAll(".use button")).map(function (one) {
      return [one.getAttribute("aria-pressed"), getComputedStyle(one).boxShadow !== "none"];
    });
    seen.chats = await part("Your chats");
    seen.twice = await part("Your chats");

    await part("The daily pass");
    seen.month = await press("30 days");
    seen.open.push(details.open);
    /* On this day the daily pass asked for nothing. */
    seen.day = await led("job=acme&view=usage&days=30&on=2026-03-11&what=daily_pass");
    seen.back = await press("Back to 30 days");
    seen.address = await led("job=acme&view=usage&what=chats");
    seen.unknown = await led("job=acme&view=usage&what=nothing_of_it");
    await led("job=acme&view=usage&what=chats");
    await job("globex");
    seen.other = usage();
    await job("acme");
    seen.come = usage();
    """

    def test_one_part_alone_is_shown_in_the_chart_and_in_the_table_until_a_second_press(self):
        """The sums and the lists stay those of all, and nothing is asked for again. The button
        keeps the keyboard's place."""
        everything, daily, chats = (self.seen[name] for name in ("all", "daily", "chats"))
        self.assertEqual((everything["alone"], everything["scale"]), ([], "9,011 tokens"))
        self.assertEqual(everything["press"], "Press one to have it alone in the chart and in the "
                                              "table, and once more for all.")
        self.assertEqual((daily["alone"], daily["scale"]), (["The daily pass"], "3,005 tokens"))
        self.assertEqual([(one["says"].partition(": ")[2], one["parts"]) for one in daily["bars"]
                          if one["parts"]], [
            ("3,005 tokens in 1 request. The daily pass 3,005.", [["fill daily_pass", 0, 100]]),
            ("1,505 tokens in 1 request. The daily pass 1,505.",
             [["fill daily_pass", 0, 100 * 1_505 / 3_005]])])
        self.assertEqual(self.seen["marks"], [["false", False], ["true", True]])
        self.assertEqual((chats["alone"], chats["scale"]), (["Your chats"], "6,006 tokens"))
        self.assertEqual([[part[0] for part in one["parts"]] for one in chats["bars"]
                          if one["parts"]], [["fill chats"], ["fill chats"]])
        for step in (daily, chats, self.seen["twice"]):
            self.assertEqual((step["asked"], step["same"]), ([], True))
            for key in ("sums", "used", "idle", "counting", "heads"):
                self.assertEqual(step[key], everything[key], key)
        self.assertEqual({key: value for key, value in self.seen["twice"].items()
                          if key in everything}, everything)

    def test_the_table_has_the_models_and_is_closed_at_first(self):
        """The largest first, with a + behind a sum that lacks a count. It stays open once it was
        opened. What Hermes said of a name is text, and what it left out is said to have none."""
        self.assertEqual(self.seen["open"], [False, True])
        self.assertEqual(self.seen["all"]["table"], [
            HEADS, ["example-api", "<i>small</i>", "3", "6,500", "27", "12"],
            ["<b>api</b>", "large-1", "2", "4,500", "40", "4+"],
            ["not named", "not named", "1", "0+", "0+", "3"]])
        self.assertEqual(self.seen["kinds"], [3, 6, 0])
        self.assertEqual(self.seen["daily"]["table"], [
            HEADS, ["example-api", "<i>small</i>", "2", "4,500", "7", "10"]])
        self.assertEqual(self.seen["chats"]["table"], [
            HEADS, ["<b>api</b>", "large-1", "2", "4,500", "40", "4+"],
            ["example-api", "<i>small</i>", "1", "2,000", "20", "2"],
            ["not named", "not named", "1", "0+", "0+", "3"]])

    def test_the_numbers_of_the_table_are_those_that_the_command_prints(self):
        lines = self.printed("acme")
        models = lines[lines.index("By model") + 1:]
        found = [re.split(r" {2,}", line) for line in models[:models.index("")]]
        self.assertEqual(found, [
            [f"{provider} {model}".replace("not named not named", "not named"), *sums]
            for provider, model, *sums in self.seen["all"]["table"][1:]])

    def test_a_part_stays_alone_with_another_period_and_all_are_shown_where_it_asked_for_nothing(
            self):
        month, day = self.seen["month"], self.seen["day"]
        self.assertEqual((month["alone"], month["words"]), (["The daily pass"], {
            "job": "acme", "view": "usage", "days": "30", "what": "daily_pass"}))
        self.assertEqual({part[0] for one in month["bars"] for part in one["parts"]},
                         {"fill daily_pass"})
        self.assertEqual((day["alone"], len(day["table"]), day["scale"]),
                         ([], 3, "500+ tokens"))
        self.assertEqual({part[0] for one in day["bars"] for part in one["parts"]},
                         {"fill chats"})
        self.assertEqual(self.seen["back"], month)

    def test_the_address_opens_the_same_part_and_another_job_shows_all(self):
        chats, address = self.seen["chats"], self.seen["address"]
        self.assertEqual(address["words"], {"job": "acme", "view": "usage", "what": "chats"})
        self.assertEqual({key: value for key, value in chats.items() if key in address}, address)
        self.assertEqual((self.seen["unknown"]["alone"], self.seen["unknown"]["bars"]),
                         ([], self.seen["all"]["bars"]))
        self.assertNotIn("what", self.seen["other"]["words"])
        self.assertEqual(self.seen["come"], self.seen["all"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Waiting(InUsage):
    """Requests whose lines the server has not taken in yet, and answers that come late. A question
    takes in `usage.LOOK` lines before it is answered, which are none here until a step says so."""

    HAS = WEEK
    BUDGET = 400_000
    MOMENTS = (at("2026-03-13 22:00"), at("2026-03-13 23:00"))

    # The lines that are left beside the page, each when a step asks for them.
    LEFT = {
        "three wait": (took("2026-03-12 11:00", 5), took("2026-03-12 11:01", 6),
                       took("2026-03-14 11:00", 7, what="scheduled")),
        "a large one waits": (took("2026-03-13 23:00", 60_000, what="daily_pass"),),
        "one waits": (took("2026-03-14 12:00", 9),)}

    STEPS = """
    const holder = byId("view-usage");
    function columns() {
      return Array.from(holder.querySelectorAll(".columns button"));
    }
    function line(name) {
      return Array.from(holder.querySelectorAll(".use button")).filter(function (one) {
        return one.querySelector(".called").textContent === name;
      })[0];
    }
    /* How many questions the view asked in each of these pauses. */
    async function questions(pauses) {
      const found = [];
      for (const pause of pauses) {
        await sleep(pause);
        found.push(edges().length);
      }
      return found;
    }

    /* Nobody takes them in. */
    await beside("three wait");
    edges();
    button("7 days").click();
    seen.asks = await questions([500, 1000, 1000]);
    seen.waits = usage();
    seen.asks.push(...await questions([60000, 60000]));
    seen.waited = usage();

    /* They are taken in while the pointer is on one bar and the keyboard's place on another. */
    button("7 days").click();
    await sleep(500);
    const bar = columns()[6];
    bar.focus();
    columns()[4].dispatchEvent(new PointerEvent("pointerenter"));
    edges();
    await beside("take them in");
    seen.after = await questions([2500, 60000]);
    seen.taken = usage();
    seen.bar = [document.activeElement === bar, columns().indexOf(bar)];

    /* One part is alone, and its line has the keyboard's place. The next look has no answer. */
    await beside("a large one waits");
    button("7 days").click();
    await sleep(500);
    const chats = line("Your chats");
    chats.focus();
    chats.click();
    seen.before = usage();
    gone = true;
    await sleep(2500);
    seen.lost = usage();
    gone = false;
    await beside("take them in");
    await sleep(2500);
    seen.large = usage();
    seen.line = [document.activeElement === chats, line("Your chats") === chats];
    chats.click();

    /* The view is left while one waits. */
    await beside("one waits");
    button("7 days").click();
    await sleep(500);
    seen.one = usage();
    edges();
    await chosen("Tasks");
    seen.gone = await questions([30000]);
    await led("job=globex&view=usage");
    seen.never = usage();
    await led("job=acme&view=usage");

    /* The next answer comes so many milliseconds late, or then no answer, also where the view has
       ended the question. */
    let delay = 0;
    let fails = false;
    const signals = [];
    const straight = window.fetch;
    window.fetch = function (address, more) {
      if (!delay || String(address).indexOf("/usage") < 0) {
        return straight(address, more);
      }
      const pause = delay;
      delay = 0;
      signals.push(more.signal);
      return straight(address, Object.assign({}, more, { signal: undefined })).then(
        async function (found) {
          await sleep(pause);
          if (fails) {
            throw new TypeError("no answer");
          }
          return found;
        });
    };
    seen.late = [];
    for (const none of [false, true]) {
      fails = none;
      delay = 3000;
      button("30 days").click();
      await sleep(500);
      seen.late.push(signals[signals.length - 1].aborted);
      button("90 days").click();
      await sleep(4000);
      seen.late.push(signals[signals.length - 1].aborted, usage());
      button("7 days").click();
      await sleep(500);
    }
    /* So does the answer to a question that is asked again. */
    fails = false;
    delay = 3000;
    await sleep(2000);
    button("90 days").click();
    await sleep(4000);
    seen.late.push(signals.length, usage());
    """

    @classmethod
    def records(cls):
        super().records()
        cls.instead(usage, "LOOK", 0)

    @classmethod
    def beside(cls, what):
        usage.LOOK = 0 if what in cls.LEFT else 200
        cls.leaves(*cls.LEFT.get(what, ()))

    def test_lines_that_wait_are_named_and_asked_for_again(self):
        """Two seconds after each answer, and five times at most."""
        self.assertEqual(self.seen["asks"], [1, 0, 1, 4, 0])
        self.assertEqual([self.seen[name]["waits"] for name in ("waits", "waited", "taken")],
                         ["3 more requests, of all jobs, are not in here yet."] * 2 + [""])
        self.assertEqual(self.seen["one"]["waits"],
                         "1 more request, of all jobs, is not in here yet.")
        self.assertEqual(self.seen["after"], [1, 0], "nothing waits any more")
        self.assertEqual([one["requests"] for one in map(self.sums, ("waited", "taken"))],
                         [10, 13])

    def sums(self, name):
        """The tokens and the requests of a step's line of sums, and those of its bars."""
        found = re.match(r"([\d,]+)\+? tokens of new input and output in (\d+) requests",
                         self.seen[name]["sums"][0])
        return {"tokens": int(found[1].replace(",", "")), "requests": int(found[2])}

    def test_an_answer_to_the_same_question_takes_the_place_from_nobody(self):
        """The bar with the keyboard's place stays the same button, and so does the line of a part
        that has moved. The line under the chart says what the bar under the pointer says by
        then."""
        self.assertEqual(self.seen["bar"], [True, 6])
        taken = self.seen["taken"]
        self.assertEqual(taken["under"], taken["bars"][4]["says"])
        self.assertIn("at least 18,918 tokens in 6 requests", taken["under"])
        self.assertEqual([one[:2] for one in taken["used"]], [
            ["Your chats", "72,383+ tokens in 10 requests"],
            ["The daily pass", "45,418 tokens in 2 requests"],
            ["Other scheduled jobs", "7 tokens in 1 request"]])
        self.assertEqual([one[0] for one in self.seen["waited"]["idle"]],
                         ["heartbeat", "Other scheduled jobs"])
        self.assertEqual([one[0] for one in taken["idle"]], ["heartbeat"])
        large = self.seen["large"]
        self.assertEqual([one[0] for one in large["used"]],
                         ["The daily pass", "Your chats", "Other scheduled jobs"])
        # What stands under a name is written anew with its sums.
        self.assertEqual([taken["used"][1][2][1], large["used"][0][2][1]],
                         [f"Last used on {self.timed(moment)}." for moment in self.MOMENTS])
        self.assertEqual(self.seen["line"], [True, True])
        self.assertEqual((large["alone"], large["scale"]), (["Your chats"], "33,204 tokens"))

    def test_where_no_answer_comes_to_the_same_question_what_is_shown_stays(self):
        self.assertEqual(self.seen["lost"], self.seen["before"])

    def test_no_question_is_asked_again_once_the_view_is_left(self):
        self.assertEqual(self.seen["gone"], [0])

    def test_lines_that_wait_are_named_where_nothing_is_counted(self):
        never = self.seen["never"]
        self.assertEqual((len(never["none"]), never["waits"]),
                         (2, "1 more request, of all jobs, is not in here yet."))

    def test_an_answer_that_comes_too_late_shows_nothing(self):
        """The question is ended as soon as another period is chosen, so the server need not go on
        with it."""
        before, after, late, before_none, after_none, lost, number, again = self.seen["late"]
        self.assertEqual((before, after, before_none, after_none), (False, True, False, True))
        self.assertEqual(number, 3, "a question that was asked again was late too")
        for step in (late, lost, again):
            self.assertEqual((step["pressed"], len(step["bars"]), step["said"]),
                             (["90 days"], 90, ""))
            self.assertIn("December 15, 2025 to March 14, 2026", step["sums"][0])


LABELS = """
    /* What the browser writes for each hour of a day. */
    seen.labels = Array.from({ length: 24 }, function (_, number) {
      return new Intl.DateTimeFormat(undefined,
        { hour: "numeric", timeZone: "UTC", hourCycle: "h23" }).format(number * 3600000);
    });
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Hours(InUsage):
    """One day by its hours, and the way there and back."""

    HAS = WEEK
    MOMENTS = (at("2026-03-12 12:00"), at("2026-03-14 12:00"))
    BUDGET = 200_000

    STEPS = LABELS + """
    /* The bars that can be pressed, and what has the keyboard's place: a bar by what it says, and
       any other element by its text. */
    function columns() {
      return Array.from(document.querySelectorAll("#view-usage .columns button"));
    }
    function place() {
      const one = document.activeElement;
      return one === document.body ? null : one.getAttribute("aria-label") || one.textContent;
    }
    /* Press a bar, or the button of that name, and say what stands there then. */
    async function goes(one) {
      edges();
      one.focus();
      one.click();
      const at = place();
      await sleep(500);
      return Object.assign(usage(), { asked: edges(), at: at, place: place() });
    }
    seen.week = usage();
    seen.day = await goes(columns()[4]);
    /* A press on an hour leads nowhere, and the line below says what it took. */
    columns()[9].click();
    await sleep(500);
    seen.hour = Object.assign(usage(), { asked: edges(), place: place() });
    seen.back = await goes(button("Back to 7 days"));
    seen.today = await goes(button("Today"));
    await press("30 days");
    seen.other = await goes(columns()[27]);
    seen.again = await goes(button("30 days"));
    await goes(columns()[29]);
    seen.last = usage();
    await job("globex");
    seen["of another job"] = usage();
    await job("acme");
    seen.same = usage();
    await chosen("Tasks");
    await chosen("AI usage");
    seen.come = usage();

    for (const [name, address] of Object.entries(/*ADDRESSES*/)) {
      seen[name] = await led("job=acme&view=usage" + address);
    }

    /* The way back is asked for, and the person goes elsewhere before the answer has come. */
    await led("job=acme&view=usage&on=2026-03-12");
    button("Back to 7 days").focus();
    button("Back to 7 days").click();
    button("Today").focus();
    await sleep(500);
    seen.elsewhere = place();
    /* No answer comes on the way to a day and on the way back. */
    gone = true;
    seen["lost day"] = await goes(columns()[4]);
    seen["lost period"] = await goes(button("Back to 7 days"));
    gone = false;
    seen.found = await press("7 days");
    /* A job of which nothing is counted has no bar to come back to. */
    await led("job=globex&view=usage&on=2026-03-12");
    seen.nothing = await goes(button("Back to 7 days"));
    """

    # What an address says behind the job and the view, and the step that shows the same.
    ADDRESSES = {
        "a day": ("&on=2026-03-12", "day"),
        "a day of 30": ("&days=30&on=2026-03-12", "other"),
        "a day that is none": ("&on=2026-02-30", "week"),
        "a word that is no day": ("&on=today", "week"),
        "a day to come": ("&on=2026-03-15", "week"),
        "a day before every moment": ("&on=1969-12-31", "week"),
        "today by its date": ("&days=1&on=2026-03-14", "today"),
        "a day before today": ("&days=1&on=2026-03-12", None)}

    @classmethod
    def given(cls):
        return {**super().given(),
                "ADDRESSES": {name: words for name, (words, _) in cls.ADDRESSES.items()}}

    def same(self, one, other, *without):
        """Whether two steps show the same."""
        left, right = ({key: value for key, value in self.seen[name].items()
                        if key not in ("asked", "at", "place", "under", *without)}
                       for name in (one, other))
        self.assertEqual(left, right)

    def test_a_bar_opens_its_hours_and_the_button_leads_back(self):
        """The whole view is that of the day then. No period is pressed, and the one from which the
        day was opened stands on the button that leads back."""
        day, begins = self.seen["day"], at("2026-03-12 00:00")
        self.assertEqual(day["asked"], [list(range(begins, begins + 24 * HOUR + 1, HOUR))])
        self.assertEqual((day["pressed"], day["back"]), ([], "Back to 7 days"))
        self.assertEqual(day["words"], {"job": "acme", "view": "usage", "on": "2026-03-12"})
        self.assertEqual(day["sums"], [
            f"18,907+ tokens of new input and output in 4 requests on "
            f"{self.day(self.MOMENTS[0])}. 160,220 more were read again from the provider's "
            "cache."])
        self.assertEqual([one[:2] for one in day["used"]],
                         [["Your chats", "18,907+ tokens in 4 requests"]])
        self.assertEqual((day["scale"], len(day["bars"])), ("18,907+ tokens", 24))
        nine = self.seen["labels"][9]
        self.assertEqual([one["says"] for one in day["bars"]], [
            f"{label}: at least 18,907 tokens in 4 requests. Your chats at least 18,907."
            if label == nine else f"{label}: no request." for label in self.seen["labels"]])
        self.assertEqual([place for place, one in enumerate(day["bars"]) if one["under"]],
                         list(range(0, 24, 3)))
        self.assertEqual([one["under"] for one in day["bars"]][::3], self.seen["labels"][::3])
        self.same("back", "week")

    def test_the_keyboards_place_goes_with_the_day_and_comes_back_to_its_bar(self):
        """To the button that leads back at once, and from there to the bar of the day once that is
        drawn, but not from anywhere else."""
        said = [one["says"] for one in self.seen["week"]["bars"]]
        self.assertEqual((self.seen["day"]["at"], self.seen["day"]["place"]),
                         ("Back to 7 days",) * 2)
        self.assertEqual((self.seen["back"]["at"], self.seen["back"]["place"]),
                         ("Back to 7 days", said[4]))
        self.assertEqual(self.seen["elsewhere"], "Today")
        self.assertEqual((self.seen["nothing"]["bars"], self.seen["nothing"]["place"]),
                         ([], "7 days"))

    def test_a_press_on_an_hour_says_what_it_took_and_asks_for_nothing(self):
        hour = self.seen["hour"]
        says = self.seen["day"]["bars"][9]["says"]
        self.assertEqual((hour["asked"], hour["place"], hour["under"]), ([], says, says))
        self.same("hour", "day")

    def test_today_has_its_hours_at_once(self):
        """No button leads back from there."""
        today, begins = self.seen["today"], at("2026-03-14 00:00")
        self.assertEqual(today["asked"], [list(range(begins, begins + 24 * HOUR + 1, HOUR))])
        self.assertEqual((today["pressed"], today["back"]), (["Today"], ""))
        self.assertEqual(today["words"], {"job": "acme", "view": "usage", "days": "1"})
        self.assertEqual([one["says"] for one in today["bars"] if one["parts"]],
                         [f"{self.seen['labels'][10]}: 111 tokens in 1 request. Your chats 111."])

    def test_the_button_leads_back_to_the_period_that_the_day_was_opened_from(self):
        """So does the button of that period."""
        other = self.seen["other"]
        self.same("other", "day", "words", "back")
        self.assertEqual((other["back"], other["words"]), ("Back to 30 days", {
            "job": "acme", "view": "usage", "days": "30", "on": "2026-03-12"}))
        self.assertEqual((self.seen["again"]["pressed"], self.seen["again"]["back"]),
                         (["30 days"], ""))

    def test_the_address_opens_the_same_period_and_day(self):
        """One that names no day, or a day that has no hours to show yet, leads to the period."""
        for name, (_, step) in self.ADDRESSES.items():
            if step:
                with self.subTest(address=name):
                    self.same(name, step)
        before = self.seen["a day before today"]
        self.assertEqual((before["pressed"], before["back"], before["sums"]),
                         ([], "Back to today", self.seen["day"]["sums"]))

    def test_the_day_stays_with_another_job_and_when_the_view_is_left(self):
        other = self.seen["of another job"]
        self.assertEqual((other["words"], other["back"]), (
            {"job": "globex", "view": "usage", "days": "30", "on": "2026-03-14"},
            "Back to 30 days"))
        self.assertEqual(self.seen["last"]["back"], "Back to 30 days")
        self.same("same", "last")
        self.same("come", "last")

    def test_where_no_answer_comes_the_button_that_leads_back_is_there_for_a_day_alone(self):
        day, period = self.seen["lost day"], self.seen["lost period"]
        self.assertEqual((day["said"], day["bars"], day["back"], day["place"]),
                         (UNREACHABLE, [], "Back to 7 days", "Back to 7 days"))
        self.assertEqual((period["said"], period["bars"], period["back"], period["place"]),
                         (UNREACHABLE, [], "", "7 days"))
        self.same("found", "week")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Keys(InUsage):
    """The keyboard on the bars of a week and of a day."""

    HAS = WEEK

    STEPS = """
    function columns() {
      return Array.from(document.querySelectorAll("#view-usage .columns button"));
    }
    /* The number of the bar that has the keyboard's place, and those that the Tab key leads to. */
    function here() {
      return [columns().indexOf(document.activeElement), columns().filter(function (one) {
        return one.tabIndex === 0;
      }).map(function (one) { return columns().indexOf(one); })];
    }
    /* Press a key on the bar that has the place. Says where the place is then, and whether the view
       kept the key from the browser. */
    function key(name, more) {
      const event = new KeyboardEvent("keydown",
        Object.assign({ key: name, bubbles: true, cancelable: true }, more));
      document.activeElement.dispatchEvent(event);
      return here().concat(event.defaultPrevented);
    }
    seen.first = here();
    columns()[0].focus();
    seen.keys = [["ArrowRight"], ["ArrowUp"], ["ArrowLeft"], ["End"], ["ArrowRight"], ["ArrowDown"],
                 ["Home"], ["ArrowLeft"], ["ArrowRight", { altKey: true }],
                 ["End", { ctrlKey: true }], ["ArrowRight", { metaKey: true }], ["PageDown"],
                 ["Enter"], [" "], ["j"], ["ArrowRight", { shiftKey: true }]].map(function (one) {
      return [one[0]].concat(key(one[0], one[1]));
    });
    seen.kind = columns().every(function (one) { return one.type === "button"; });
    columns()[3].focus();
    columns()[3].blur();
    seen.left = here();
    await press("Today");
    seen.hours = here();
    columns()[0].focus();
    seen.end = key("End");
    """

    def test_the_arrow_keys_home_and_end_lead_from_bar_to_bar(self):
        """Past the first and the last bar there is none, and the place stays. Every other key is
        the browser's, which presses a button at Enter and at the space bar, and so is a key with
        Alt, Ctrl or the command key. The Tab key leads to the bar that the keyboard was on."""
        self.assertEqual(self.seen["first"], [-1, [0]])
        self.assertEqual(self.seen["keys"], [
            [name, place, [place], taken] for name, place, taken in (
                ("ArrowRight", 1, True), ("ArrowUp", 2, True), ("ArrowLeft", 1, True),
                ("End", 6, True), ("ArrowRight", 6, True), ("ArrowDown", 5, True),
                ("Home", 0, True), ("ArrowLeft", 0, True), ("ArrowRight", 0, False),
                ("End", 0, False), ("ArrowRight", 0, False), ("PageDown", 0, False),
                ("Enter", 0, False), (" ", 0, False), ("j", 0, False), ("ArrowRight", 1, True))])
        self.assertIs(self.seen["kind"], True)
        self.assertEqual(self.seen["left"], [-1, [3]])
        self.assertEqual((self.seen["hours"], self.seen["end"]), ([-1, [0]], [23, [23], True]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changed(InUsage):
    """Days on which the clock is put forward and back, and a request before and after each
    change."""

    FORWARD = CASE["forward at 2:00"]
    THIRD = CASE["back at midnight"]
    NOW = THIRD.ends + 36 * HOUR
    HAS = tuple({"at": case.change + minutes * 60, "new": 100 + minutes, "cached": 0, "written": 0,
                 "output": 0} for case in (FORWARD, BACK, THIRD) for minutes in (-10, 10))

    STEPS = LABELS + MADE_UP + """
    for (const one of /*CASES*/) {
      made = function (moment) { return moment < one.change ? one.before : one.after; };
      edges();
      seen[one.day] = await led("job=acme&view=usage&days=90&on=" + one.day);
      seen[one.day].asked = edges();
    }
    const four = /*AT_FOUR*/;
    made = function (moment) { return moment < four.change ? four.before : four.after; };
    seen["at four"] = await led("job=acme&view=usage&days=30&on=" + four.day);
    """

    # The clock that is put back at 3:00 on the day `BACK`, put back an hour later: 3 comes twice.
    AT_FOUR = {"day": "2026-10-25", "before": BACK.before, "change": BACK.change + HOUR,
               "after": BACK.after}

    @classmethod
    def given(cls):
        return {**super().given(), "CASES": [
            {"day": case.day, "before": case.before, "change": case.change, "after": case.after}
            for case in (cls.FORWARD, BACK, cls.THIRD)], "AT_FOUR": cls.AT_FOUR}

    def named(self, case):
        """The hours of the day of a case as the page calls them."""
        return [self.seen["labels"][one.hour]
                + (f" {signed(case.offset(one.start))}" if one.twice else "") for one in case.hours]

    def test_a_day_of_23_and_one_of_25_hours_have_the_bars_and_the_names_of_the_clock(self):
        """An hour that comes twice has a bar for each time, told apart by the offset."""
        for case, number in ((self.FORWARD, 23), (BACK, 25)):
            with self.subTest(day=case.day):
                seen = self.seen[case.day]
                self.assertEqual(seen["asked"],
                                 [[*(one.start for one in case.hours), case.ends]])
                self.assertEqual((seen["said"], len(seen["bars"])), ("", number))
                self.assertEqual([one["says"].partition(": ")[0] for one in seen["bars"]],
                                 self.named(case))
                (before,) = [place for place, one in enumerate(case.hours)
                             if one.start < case.change <= one.start + HOUR]
                self.assertEqual({place: one["says"].partition(": ")[2]
                                  for place, one in enumerate(seen["bars"]) if one["parts"]},
                                 {before: "90 tokens in 1 request. Your chats 90.",
                                  before + 1: "110 tokens in 1 request. Your chats 110."})

    def test_every_third_hour_of_the_clock_has_its_number_under_its_bar(self):
        """Once, also where that hour comes twice."""
        for case in (self.FORWARD, BACK, self.THIRD):
            with self.subTest(day=case.day):
                wanted, met = [], set()
                for one in case.hours:
                    third = one.hour % 3 == 0 and one.hour not in met
                    met.add(one.hour)
                    wanted.append(self.seen["labels"][one.hour] if third else "")
                self.assertEqual([one["under"] for one in self.seen[case.day]["bars"]], wanted)
        labels = self.seen["labels"]
        self.assertEqual([one["under"] for one in self.seen["at four"]["bars"]][:8],
                         [labels[0], "", "", labels[3], "", "", "", labels[6]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PassedOver(InUsage):
    """The clock of the job is put forward over the whole of July 10."""

    CASE = CASE["forward by a day at midnight"]
    NOW = CASE.change + 36 * 3600
    HAS = ({"at": CASE.change - 60, "new": 5, "cached": 0, "written": 0, "output": 2},)

    STEPS = MADE_UP + """
    made = function (moment) {
      return moment < /*CHANGE*/ ? /*BEFORE*/ : /*AFTER*/;
    };
    edges();
    seen.week = await press("7 days");
    seen.asked = edges();
    seen.passed = await led("job=acme&view=usage&on=/*PASSED*/");
    """

    @classmethod
    def given(cls):
        return {**super().given(), "CHANGE": cls.CASE.change, "BEFORE": cls.CASE.before,
                "AFTER": cls.CASE.after}

    @classmethod
    def steps(cls):
        return super().steps().replace("/*PASSED*/", cls.CASE.day)

    def test_a_day_that_the_clock_passes_over_is_none_of_the_days(self):
        """The server takes no two moments that are the same."""
        self.assertEqual(self.seen["asked"],
                         [[self.CASE.change + day * 24 * 3600 for day in range(-4, 3)]])
        week = self.seen["week"]
        self.assertEqual((week["said"], week["sums"]), ("", [
            "7 tokens of new input and output in 1 request, July 6 to 12."]))
        self.assertEqual([one["under"] for one in week["bars"]],
                         ["Mon 6", "Tue 7", "Wed 8", "Thu 9", "Sat 11", "Sun 12"])
        self.assertEqual(self.seen["passed"], week, "it has no hour to show")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Spans(InUsage):
    STEPS = """
    const clock = await import("/page/clock.js");
    seen.spans = /*SPANS*/.map(function (one) { return clock.span(one[0], one[1]); });
    seen.day = [clock.nearDay("2026-03-09"), clock.barDay("2026-03-09")];
    """

    SPANS = {("2026-03-08", "2026-03-14"): "March 8 to 14",
             ("2026-02-13", "2026-03-14"): "February 13 to March 14",
             ("2025-12-15", "2026-03-14"): "December 15, 2025 to March 14, 2026"}

    @classmethod
    def given(cls):
        return {**super().given(), "SPANS": list(cls.SPANS)}

    def test_some_days_are_written_with_the_month_once_and_with_the_years_where_they_differ(self):
        self.assertEqual(self.seen["spans"], list(self.SPANS.values()))

    def test_a_day_is_written_without_its_year_in_two_lengths(self):
        self.assertEqual(self.seen["day"], ["Monday, March 9", "Mon 9"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Placed(InUsage, Sized):
    """The view with all that can stand in it, in a window of the size `WINDOW`."""

    WINDOW = (1366, 768)
    # How many of the days or hours stand under the bars.
    DAYS = {"week": 7, "month": 5, "quarter": 13, "hours": 8}

    # A bar of the month that says as much as one can, a part with a long name, and a model whose
    # name cannot be broken into lines.
    HAS = (*WEEK, took("2026-02-23 10:00", 44_000_000,
                       what="a_word_of_a_later_plugin_that_is_long"),
           took("2026-02-24 10:00", 1, model="a_name_that_has_no_place_to_break"),
           *({**took("2026-02-25 10:00", 1_000_000 * number, what=word), "output": None}
             for number, word in enumerate(
                 ("heartbeat", "scheduled", "daily_pass", "chats"), 121)))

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
       lie over a button that they are not in. The table can be moved to the side within its own
       room, so what is in it may lie outside. */
    function placed() {
      const all = Array.from(byId("view-usage").querySelectorAll("*")).filter(visible);
      const words = all.filter(function (one) {
        return Array.from(one.childNodes).some(function (node) {
          return node.nodeType === 3 && node.textContent.trim();
        });
      });
      const width = document.documentElement.clientWidth;
      function says(one) {
        return one.textContent;
      }
      return {
        wide: document.documentElement.scrollWidth > width,
        /* The days under many bars are wider than their bars, and have the room of those beside. */
        cut: words.filter(function (one) {
          return !one.matches(".many .date") && (written(one)[0] < lies(one)[0] - 1 ||
            written(one)[2] > lies(one)[2] + 1);
        }).map(says),
        outside: all.filter(function (one) {
          return lies(one)[0] < 0 || lies(one)[2] > width + 0.5;
        }).concat(words.filter(function (one) {
          return written(one)[0] < 0 || written(one)[2] > width + 0.5;
        })).filter(function (one) { return !one.matches(".wide *"); }).map(says),
        /* By how much the table is wider than its room. */
        more: all.filter(function (one) { return one.matches(".wide"); }).map(function (one) {
          return one.scrollWidth - one.clientWidth;
        }),
        buttons: all.filter(function (one) { return one.tagName === "BUTTON"; }).map(says),
        scale: all.filter(function (one) { return one.matches(".scale"); }).map(says),
        /* In how many lines it stands what each part took. */
        took: all.filter(function (one) { return one.matches(".took"); }).map(function (one) {
          const text = document.createRange();
          text.selectNodeContents(one);
          return text.getClientRects().length;
        }),
        chart: all.filter(function (one) { return one.matches(".columns"); }).map(lies)[0],
        /* The words of each day under the bars, as far to the left and to the right as they go. */
        days: words.filter(function (one) {
          return one.classList.contains("date") && getComputedStyle(one).visibility === "visible";
        }).map(function (one) {
          return [says(one), written(one)[0], written(one)[2]];
        }),
        over: all.filter(function (one) { return one.tagName === "BUTTON"; }).flatMap(
          function (button) {
            const [left, top, right, bottom] = lies(button);
            return words.filter(function (one) {
              const box = written(one);
              return !button.contains(one) && box[0] < right && left < box[2] &&
                box[1] < bottom && top < box[3];
            }).map(function (one) { return [says(button), says(one)]; });
          })
      };
    }
    byId("view-usage").querySelector("details").open = true;
    seen.week = placed();
    await press("30 days");
    seen.month = placed();
    /* Where what stands under the chart begins while the pointer is on none and on each bar. */
    function below() {
      return document.querySelector("#view-usage .part").getBoundingClientRect().top;
    }
    seen.below = [below()];
    Array.from(byId("view-usage").querySelectorAll(".columns button")).forEach(function (one) {
      one.dispatchEvent(new PointerEvent("pointerenter"));
      seen.below.push(below());
      one.dispatchEvent(new PointerEvent("pointerleave"));
    });
    await press("90 days");
    seen.quarter = placed();
    await led("job=acme&view=usage&days=90&on=2026-03-12");
    seen.hours = placed();
    await job("globex");
    seen.never = placed();
    """

    def test_nothing_is_cut_and_nothing_lies_outside_the_window_or_over_a_button(self):
        # The periods, the bars and the parts of the agent. For an hour that is the button which
        # leads back as well, and for a job without a count the one that copies the command.
        for name, buttons in (("week", 4 + 7 + 2), ("month", 4 + 30 + 5), ("quarter", 4 + 90 + 5),
                              ("hours", 5 + 24 + 1), ("never", 6)):
            with self.subTest(view=name):
                step = self.seen[name]
                self.assertEqual(len(step["buttons"]), buttons)
                self.assertEqual({key: step[key] for key in ("wide", "cut", "outside", "over")},
                                 {"wide": False, "cut": [], "outside": [], "over": []})

    def test_the_number_over_the_chart_has_a_plus_where_its_bar_lacks_a_count(self):
        self.assertEqual(self.seen["month"]["scale"], ["490,000,000+ tokens"])

    def test_what_a_part_took_stands_in_one_line(self):
        """Under the name where there is no room beside it."""
        for name, parts in (("week", 2), ("month", 5)):
            self.assertEqual(self.seen[name]["took"], [1] * parts)

    def test_the_days_and_hours_under_the_bars_stand_apart_and_within_the_chart(self):
        for name, number in self.DAYS.items():
            with self.subTest(view=name):
                days, chart = self.seen[name]["days"], self.seen[name]["chart"]
                self.assertEqual(len(days), number, days)
                self.assertGreaterEqual(days[0][1], chart[0] - 0.5)
                self.assertLessEqual(days[-1][2], chart[2] + 0.5)
                for (before, _, ends), (after, begins, _) in zip(days, days[1:]):
                    self.assertLessEqual(ends + 3, begins, f"{before} and {after}")

    def test_the_table_fits_with_common_numbers_and_has_a_room_of_its_own_for_others(self):
        self.assertEqual(self.seen["week"]["more"], [0])
        self.assertEqual(self.seen["month"]["more"][0] > 0, self.WINDOW[0] < 704)

    def test_nothing_below_moves_with_the_pointer(self):
        """The line has as much room as the longest that a bar says."""
        self.assertEqual((len(self.seen["below"]), len(set(self.seen["below"]))), (31, 1))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InALargeWindow(Placed):
    WINDOW = (1920, 1080)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InAWindowThatIsNotHigh(Placed):
    WINDOW = (1024, 600)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InANarrowWindow(Placed):
    """Some of the days give way here."""

    WINDOW = (500, 900)
    DAYS = {"week": 7, "month": 4, "quarter": 6, "hours": 8}


if __name__ == "__main__":
    unittest.main()
