"""What the page says of the daily pass, for each way in which the agent of a job can stand: who
names a day that has no name yet, whether the memory reads the meetings, and when the record of
today comes.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import re
import subprocess
import types
import unittest
from datetime import datetime, timezone
from unittest import mock

from tests import test_page_browser, work_case
from tests.test_page_browser import chrome
from tests.test_page_work_browser import Answered, answer, at, loose

NEXT = datetime(2026, 3, 14, 18, 30, tzinfo=timezone.utc).timestamp()
SETS = "jobos hermes install acme --evening 18:30"
GATEWAY = "hermes -p default gateway install"
SIGN_IN = "jobos hermes sign-in"
MAKES, ITS_OWN = "hermes profile create acme", "jobos hermes install acme --profile acme"
OFF = "the naming of each day's work is off under Settings"


def stands(word, does="", at=None, has="hermes", meetings="unknown"):
    """The agent as the server tells of it (`agent_state.told`)."""
    return {"has": has, "meetings": {"stands": meetings, "does": does if meetings == word else ""},
            "daily": {"stands": word, "does": does, "at": at}}


def failed(ran, because, then, at=NEXT):
    """An agent whose last daily pass failed at the moment `ran`, and comes again."""
    return {**stands("failed", at=at), "daily": {
        "stands": "failed", "does": "", "at": at,
        "failed": {"at": ran, "because": because, "then": then}}}


BEFORE_THAT = datetime(2026, 3, 9, 18, 31, tzinfo=timezone.utc).timestamp()
LIMIT = failed(BEFORE_THAT, "the provider's limit was reached", "`jobos hermes status` says more.")
MODEL = failed(BEFORE_THAT, "the provider does not have the model gpt-6-moon", (
    "Hermes's scheduled jobs have a model of their own: `hermes config get cron.model` shows "
    "which, and `hermes config unset cron.model` has them use the agent's own."))
NO_REASON = failed(BEFORE_THAT, "", "`jobos hermes status` says why.")
FAILED = {"failed, limit": LIMIT, "failed, model": MODEL, "failed": NO_REASON}

AGENTS = {
    "comes": stands("comes", at=NEXT), "comes some time": stands("comes"),
    "none": stands("none", SETS), "paused": stands("paused", "hermes cron resume j_1"),
    "no_gateway": stands("no_gateway", GATEWAY),
    "restart": stands("restart", "hermes -p default gateway restart"),
    "stays_open": stands("stays_open", "hermes -p default gateway restart"),
    "other": stands("none", "jobos hermes install acme", has="other"),
    "no_account": stands("no_account", SIGN_IN, meetings="no_account"),
    "nobody": stands("none", "jobos hermes install acme", has=None),
    "second": {**stands("none", ITS_OWN, has=None), "makes": MAKES},
    "second, other": {**stands("none", ITS_OWN, has="other"), "makes": MAKES}, **FAILED}

WHY = {"none": "none is set. This sets one: ",
       "paused": "it is paused in Hermes. This has it go on: ",
       "no_gateway": "no gateway of Hermes runs. This has one start by itself: ",
       "restart": "Hermes's gateway has not taken it over. This starts it anew: ",
       "stays_open": "Hermes's gateway has not taken it over. This starts it anew, in a terminal "
                     "that has to stay open: ",
       "other": "only a Hermes agent has one. This gives the job to yours: ",
       "no_account": "no account is signed in for your agent. This signs one in: ",
       "nobody": "no agent has this job. This gives it to your Hermes agent: "}
"""Why no pass comes, for each way that has a reason."""

LAST = {"failed, limit": ("its last run failed on TIME, because the provider's limit was reached. "
                          "jobos hermes status says more.", "jobos hermes status"),
        "failed, model": (
            "its last run failed on TIME, because the provider does not have the model "
            "gpt-6-moon. Hermes's scheduled jobs have a model of their own: hermes config get "
            "cron.model shows which, and hermes config unset cron.model has them use the agent's "
            "own.", "hermes config get cron.model"),
        "failed": ("its last run failed on TIME. jobos hermes status says why.",
                   "jobos hermes status")}
"""What is said of a pass whose last run failed, and the first of its commands."""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Stands(Answered):
    """A day without a name, and the memory behind it, for each way. In March the daily pass of the
    job is to give the names, and in February it is not."""

    NAMED = False
    BUDGET = 1_200_000
    WAYS = {**AGENTS, "no agent asked": None,
            "no_account for the meetings": {
                "has": "hermes", "meetings": {"stands": "no_account", "does": SIGN_IN},
                "daily": {"stands": "none", "does": SETS, "at": None}}}
    DATES = {name: [f"2026-{month}-{number:02}" for month in ("03", "02")]
             for number, name in enumerate(WAYS, 1)}
    DAYS = {day: answer(unnamed=[loose("08:00-09:00", "Mail")], naming=day >= "2026-03")
            for days in DATES.values() for day in days}

    @classmethod
    def records(cls):
        super().records()
        cls.store.job_settings.change("acme", {"read_meetings": True}, "command")
        cls.of_day = {day: cls.WAYS[name] for name, days in cls.DATES.items() for day in days}

    @classmethod
    def day(cls, job, day, *more, **named):
        cls.agent = cls.of_day.get(str(day))
        return super().day(job, day, *more, **named)

    @classmethod
    def load(cls):
        cls.service.agent = lambda job: cls.agent
        super().load()

    @classmethod
    def given(cls):
        return {"DATES": sorted(cls.DAYS)}

    STEPS = """
    function said(element) {
      const command = element.querySelector("code");
      return [plain(element.textContent), command ? command.textContent : ""];
    }
    for (const day of /*DATES*/) {
      await after(function () { location.hash = "job=acme&view=work&date=" + day; });
      const rest = Array.from(document.querySelectorAll("#view-work .rest > .hint")).map(said);
      await after(function () { location.hash = "job=acme&view=memory"; });
      seen[day] = [rest, said(document.querySelector("#view-memory .reads span"))];
    }
    """

    def says(self, name, month=0):
        """What the view of a day says, a line for each sentence, and what the memory does. The
        time of the pass is left out."""
        lines, memory = self.seen[self.DATES[name][month]]
        for words, _ in (*lines, memory):
            self.assertNotRegex(words, "undefined|null|NaN")
        lines, memory = ([(re.sub(r"( failed on) [^.]*?18:31", r"\1 TIME", re.sub(
            r", next on [^.]*?18:30,", ", next on TIME,", words)), command)
                          for words, command in those] for those in (lines, [memory]))
        return lines, memory[0]

    @staticmethod
    def work(words, command="", agent="Your agent does"):
        return (f"Nobody has named this day yet. {agent} when you ask it, and its daily pass"
                f"{words}{command}", command)

    @staticmethod
    def memory(words, command=""):
        return f"The daily pass{words}{command}", command

    def test_one_that_comes_says_when(self):
        self.assertEqual(self.says("comes"), (
            [self.work(", next on TIME, does by itself.")],
            self.memory(", next on TIME, reads this job's meetings for statements.")))
        self.assertIn("14", self.seen[self.DATES["comes"][0]][0][0][0], "the day of the month")
        self.assertEqual(self.says("comes some time"), (
            [self.work(" does by itself.")],
            self.memory(" reads this job's meetings for statements.")))

    def test_one_that_does_not_come_says_why_and_which_command_changes_that(self):
        for name in ("none", "paused", "no_gateway", "restart", "stays_open", "other"):
            with self.subTest(name):
                does = AGENTS[name]["daily"]["does"]
                self.assertEqual(self.says(name), (
                    [self.work(f" would by itself, but {WHY[name]}", does)],
                    self.memory(" is to read this job's meetings for statements, but "
                                f"{WHY[name]}", does)))

    def test_one_whose_last_run_failed_says_when_and_why_and_comes_again(self):
        for name, (why, command) in LAST.items():
            with self.subTest(name):
                self.assertEqual(self.says(name), (
                    [self.work(f", next on TIME, would by itself, but {why}")[:1] + (command,)],
                    (self.memory(", next on TIME, is to read this job's meetings for statements, "
                                 f"but {why}")[0], command)))

    def test_a_job_that_no_agent_has(self):
        does = "jobos hermes install acme"
        self.assertEqual(self.says("nobody"), (
            [self.work(f" would by itself, but {WHY['nobody']}", does, "An agent does")],
            self.memory(f" is to read this job's meetings for statements, but {WHY['nobody']}",
                        does)))

    def test_a_hermes_agent_of_another_job_is_left_there_and_two_commands_make_one(self):
        for name, begins, agent in (("second", "no agent has this job", "An agent does"),
                                    ("second, other", "only a Hermes agent has one",
                                     "Your agent does")):
            why = (f"but {begins}. Your Hermes agent works for another job. With {MAKES} you make "
                   f"one for this job, and this gives it the job: {ITS_OWN}")
            with self.subTest(name):
                self.assertEqual(self.says(name), (
                    [(self.work(f" would by itself, {why}", agent=agent)[0], MAKES)],
                    (self.memory(f" is to read this job's meetings for statements, {why}")[0],
                     MAKES)))

    def test_without_an_account_the_agent_does_nothing_when_it_is_asked_either(self):
        """The last run says so, also where it was that of a meeting and no pass is set."""
        for name in ("no_account", "no_account for the meetings"):
            for month in (0, 1):
                with self.subTest(name, month=month):
                    self.assertEqual(self.says(name, month)[0][0], self.work(
                        f" would by itself, but {WHY['no_account']}", SIGN_IN,
                        "Your agent would"))

    def test_where_the_naming_is_off_a_pass_that_comes_is_not_said_to_be(self):
        for name, comes in (("comes", ", next on TIME,"), ("comes some time", ""),
                            ("no agent asked", "")):
            with self.subTest(name):
                self.assertEqual(self.says(name, 1)[0],
                                 [self.work(f"{comes} would by itself, but {OFF}.")])

    def test_where_both_are_off_each_is_said_and_the_command_is_that_of_the_pass(self):
        for name in WHY:
            with self.subTest(name):
                on, off = self.says(name)[0], self.says(name, 1)[0]
                self.assertEqual(off, [*on, (f"T{OFF[1:]} as well.", "")])
                self.assertEqual(len(on), 1)


BEFORE = """
    /* The clock of the browser goes on from the moment at which the server is, and the answer with
       the record can be held back. */
    const since = performance.now();
    Date.now = function () { return /*NOW*/ * 1000 + performance.now() - since; };
    const steps = window.fetch;
    let holds = null;
    window.fetch = async function (address, more) {
      if (holds && /\\/record\\b/.test(address)) {
        await holds;
      }
      return steps.call(window, address, more);
    };
"""


class Ends(Answered):
    """The evening of a day, half past six, without a name for it and without a record."""

    NAMED = False
    START = "job=acme&view=work"
    BUDGET = 1_200_000
    BEFORE = BEFORE
    TODAY = str(work_case.DAY)
    DAYS = {TODAY: answer(unnamed=[loose("08:00-09:00", "Mail")]),
            "2026-03-09": answer(unnamed=[loose("08:00-09:00", "Mail")])}
    WAYS = {"ahead": stands("comes", at=at("19:00")), **AGENTS,
            "failed, ahead": {**LIMIT, "daily": {**LIMIT["daily"], "at": at("19:00")}},
            "failed today": failed(at("18:29"), "the provider's limit was reached",
                                   "`jobos hermes status` says more.", at=None),
            "over": stands("comes", at=at("18:29")),
            "tomorrow": stands("comes", at=at("18:00") + 24 * 3600), "no agent asked": None}

    TOLD = """
    const view = byId("view-work");
    /* The line in the place of the record and its command, or null where there is none. */
    function line() {
      const one = view.querySelector(".record + .hint");
      if (!one || !one.getClientRects().length || !one.textContent) {
        return null;
      }
      const command = one.querySelector("code");
      return [plain(one.textContent), command ? command.textContent : ""];
    }
    function record() {
      const one = view.querySelector(".record");
      return one.getClientRects().length ? one.querySelector("h2").textContent : null;
    }
    /* The view of today is made anew while the agent of the job stands in this way. */
    async function way(name) {
      await does("way_" + /*WAYS*/.indexOf(name));
      await opened("job=acme&view=memory");
      await opened("job=acme&view=work");
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.agent = cls.WAYS["ahead"]
        for number, agent in enumerate(cls.WAYS.values()):
            setattr(cls, f"way_{number}",
                    classmethod(lambda own, agent=agent: setattr(own, "agent", agent)))

    @classmethod
    def load(cls):
        cls.service.agent = lambda job: cls.agent
        super().load()

    @classmethod
    def day(cls, job, day, by, settings, now, words=0):
        """Only today goes on."""
        found = super().day(job, day, by, settings, now, words)
        return {**found, "until": int(cls.now) if str(day) == cls.TODAY else found["to"]}

    @classmethod
    def given(cls):
        return {"NOW": work_case.NOW, "WAYS": list(cls.WAYS)}

    @classmethod
    def writes(cls):
        cls.store.notes.clock = lambda: cls.now
        cls.store.notes.write("acme", {"kind": "day", "day": cls.TODAY, "title": "Returns",
                                       "text": "The shelves."})

    @classmethod
    def removes(cls):
        cls.store.notes.remove("acme", cls.store.notes.last_day("acme")["id"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class RecordOfToday(Ends):
    """What stands in the place of the record until there is one."""

    BUDGET = 6_000_000

    STEPS = Ends.TOLD + """
    for (const name of /*WAYS*/) {
      await way(name);
      seen[name] = line();
    }
    await way("no_account");
    seen.beside = [];
    for (const more of ["&date=2026-03-09", "&week=2026-03-10", "&month=2026-03-10"]) {
      await opened("job=acme&view=work" + more);
      seen.beside.push(line());
      await opened("job=acme&view=work");
      seen.beside.push(line() !== null);
    }
    seen.top = view.querySelector(".record + .hint").getBoundingClientRect().bottom <=
      view.querySelector(".said").getBoundingClientRect().top;
    await does("writes");
    await sleep(61000);
    seen.written = [record(), line()];
    await does("removes");
    await sleep(61000);
    seen.removed = [record(), line()];

    /* Nothing is said of the record before the server has. */
    await does("writes");
    await opened("job=acme&view=memory");
    let goOn = null;
    holds = new Promise(function (resolve) { goOn = resolve; });
    await opened("job=acme&view=work");
    seen.held = [record(), line()];
    holds = null;
    goOn();
    await sleep(500);
    seen.answered = [record(), line()];
    await does("removes");

    /* The time of the pass comes while the page is open. */
    await way("ahead");
    seen.early = line();
    await does("stays");
    await sleep(1000 * (/*NINE*/ - Date.now() / 1000) + 61000);
    seen.late = line();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "NINE": at("19:00")}

    @classmethod
    def stays(cls):
        """Hermes has not written down yet when its pass comes next."""

    def test_it_comes_at_the_time_of_the_pass_while_that_is_ahead(self):
        words, command = self.seen["ahead"]
        self.assertRegex(words, r"^Today's record comes at \S+( [AP]M)?, with the daily pass\.$")
        self.assertIn(self.written("19:00"), words)
        self.assertEqual(command, "")
        self.assertTrue(self.seen["top"], "it stands where the record is to stand")

    def test_what_hinders_the_pass_is_said_with_the_command(self):
        for name in ("paused", "no_gateway", "restart", "stays_open", "no_account"):
            with self.subTest(name):
                does = AGENTS[name]["daily"]["does"]
                self.assertEqual(self.seen[name], [
                    f"Today's record is to come with the daily pass, but {WHY[name]}{does}",
                    does])

    def test_what_became_of_the_last_pass_is_said_where_that_failed(self):
        """Also in the evening after it, when the next one comes on another day."""
        says, command = LAST["failed, limit"]
        for name, when in (("failed, limit", ""), ("failed today", ""),
                           ("failed, ahead", f" at {self.written('19:00')},")):
            with self.subTest(name):
                words, does = self.seen[name]
                ran = f"at {self.written('18:29')}" if name == "failed today" else "on TIME"
                self.assertEqual((re.sub(r"( failed on) [^.]*?18:31", r"\1 TIME", words), does), (
                    f"Today's record is to come{when} with the daily pass, but "
                    + says.replace("on TIME", ran), command))

    def test_nothing_is_said_where_none_comes_today(self):
        """The time of the pass is over or on another day, nobody knows it, nobody has set a pass,
        or no agent has the job."""
        for name in ("over", "tomorrow", "comes", "comes some time", "none", "other", "nobody",
                     "no agent asked"):
            self.assertIsNone(self.seen[name], name)

    def test_nothing_is_said_of_a_day_that_is_over_of_a_week_and_of_a_month(self):
        """Each is shown right after today, which has the line and has it again after that."""
        self.assertEqual(self.seen["beside"], [None, True] * 3)

    def test_the_record_takes_its_place(self):
        self.assertEqual(self.seen["written"], ["Returns", None])
        self.assertEqual(self.seen["removed"], [None, self.seen["no_account"]])

    def test_nothing_is_said_before_the_server_has_answered(self):
        self.assertEqual((self.seen["held"], self.seen["answered"]),
                         ([None, None], ["Returns", None]))

    def test_it_goes_when_its_time_has_come(self):
        self.assertEqual((self.seen["early"], self.seen["late"]), (self.seen["ahead"], None))


class Sized(Ends):
    """Both sentences in a window of the size `WINDOW`. No Chrome has a window narrower than 500
    pixels, so the page is made as wide as `PAGE` in one."""

    WINDOW, PAGE = (1280, 800), None

    STEPS = Ends.TOLD + """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    const wide = /*PAGE*/ || document.documentElement.clientWidth;
    for (const name of /*WAYS*/) {
      await way(name);
      const hints = Array.from(view.querySelectorAll(".hint, .hint code"));
      seen[name] = [hints.length, hints.filter(function (one) {
        const box = one.getBoundingClientRect();
        return box.left < -0.5 || box.right > wide + 0.5;
      }).map(function (one) { return one.textContent; }),
                    document.documentElement.scrollWidth - document.documentElement.clientWidth];
    }
    """

    @classmethod
    def given(cls):
        return {**super().given(), "PAGE": cls.PAGE}

    @classmethod
    def opened(cls):
        def started(words, **more):
            return subprocess.Popen(
                [words[0], "--window-size={},{}".format(*cls.WINDOW), *words[1:]], **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    def lies(self):
        for name in self.WAYS:
            with self.subTest(name):
                hints, beyond, aside = self.seen[name]
                self.assertGreater(hints, 0)
                self.assertEqual((beyond, aside), ([], 0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    WINDOW, PAGE = (500, 844), 390

    def test_all_of_it_is_within_the_page_at_390_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Middle(Sized):
    WINDOW = (768, 1024)

    def test_all_of_it_is_within_the_page_at_768_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    def test_all_of_it_is_within_the_page_at_1280_pixels(self):
        self.lies()


if __name__ == "__main__":
    unittest.main()
