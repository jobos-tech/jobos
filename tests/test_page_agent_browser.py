"""What the page says of the daily pass, for each way in which the agent of a job can stand."""

import re
import unittest
from datetime import datetime, timezone

from tests.test_page_browser import chrome
from tests.test_page_work_browser import Answered, answer, loose

NEXT = datetime(2026, 3, 14, 18, 30, tzinfo=timezone.utc).timestamp()
SETS = "jobos hermes install acme --evening 18:30"
GATEWAY = "hermes -p default gateway install"
ONCE = "once you turn that on under Settings"


def stands(word, does="", at=None, has="hermes"):
    """The agent as the server tells of it (`agent_state.told`)."""
    return {"has": has, "meetings": {"stands": "unknown", "does": ""},
            "daily": {"stands": word, "does": does, "at": at}}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Stands(Answered):
    """A day without a name, and the memory behind it, for each way. The first two of the days are
    those of a job whose daily pass is to give no names."""

    NAMED = False
    AGENTS = {"2026-03-01": stands("comes", at=NEXT), "2026-03-02": stands("none", SETS),
              "2026-03-03": stands("comes", at=NEXT), "2026-03-04": stands("comes"),
              "2026-03-05": stands("none", SETS),
              "2026-03-06": stands("paused", "hermes cron resume j_1"),
              "2026-03-07": stands("no_gateway", GATEWAY),
              "2026-03-08": stands("restart", "hermes -p default gateway restart"),
              "2026-03-09": stands("none", "jobos hermes install acme", has="other"),
              "2026-03-10": stands("no_account", "jobos hermes sign-in"),
              "2026-03-11": stands("none", "jobos hermes install acme", has=None)}
    DAYS = {day: answer(unnamed=[loose("08:00-09:00", "Mail")], naming=day > "2026-03-02")
            for day in AGENTS}

    @classmethod
    def records(cls):
        super().records()
        cls.store.job_settings.change("acme", {"read_meetings": True}, "command")

    @classmethod
    def day(cls, job, day, *more, **named):
        cls.agent = cls.AGENTS.get(str(day))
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
      seen[day] = [said(document.querySelector("#view-work .rest").lastElementChild)];
      await after(function () { location.hash = "job=acme&view=memory"; });
      seen[day].push(said(document.querySelector("#view-memory .reads span")));
    }
    """

    def says(self, day):
        """What the view of a day says, and what the memory does, without the time of the pass."""
        for words, _ in self.seen[day]:
            self.assertNotRegex(words, "undefined|null|NaN")
        return [(re.sub(r", next on [^.]*18:30,", ", next on TIME,", words), command)
                for words, command in self.seen[day]]

    def work(self, words, command="", whose="Your"):
        return (f"Nobody has named this day yet. {whose} agent does when you ask it, and its daily "
                f"pass{words}{command}", command)

    @staticmethod
    def memory(words, command=""):
        return f"The daily pass{words}{command}", command

    def test_one_that_comes_says_when(self):
        self.assertEqual(self.says("2026-03-03"), [
            self.work(", next on TIME, does by itself."),
            self.memory(", next on TIME, reads this job's meetings for statements.")])
        self.assertIn("14", self.seen["2026-03-03"][0][0], "the day of the month")
        self.assertEqual(self.says("2026-03-04"), [
            self.work(" does by itself."),
            self.memory(" reads this job's meetings for statements.")])

    def test_one_that_does_not_come_says_why_and_which_command_changes_that(self):
        for day, why in (
                ("2026-03-05", "none is set. This sets one: "),
                ("2026-03-06", "it is paused in Hermes. This has it go on: "),
                ("2026-03-07", "no gateway of Hermes runs. This has one start by itself: "),
                ("2026-03-08", "Hermes's gateway has not taken it over. This starts it anew: "),
                ("2026-03-09", "only a Hermes agent has one. This gives the job to yours: "),
                ("2026-03-10", "no account is signed in for your agent. This signs one in: ")):
            with self.subTest(why=why):
                does = self.AGENTS[day]["daily"]["does"]
                self.assertEqual(self.says(day), [
                    self.work(f" would by itself, but {why}", does),
                    self.memory(f" is to read this job's meetings for statements, but {why}",
                                does)])

    def test_a_job_that_no_agent_has(self):
        why, does = "no agent has this job. This gives it to your Hermes agent: ", \
            "jobos hermes install acme"
        self.assertEqual(self.says("2026-03-11"), [
            self.work(f" would by itself, but {why}", does, whose="An"),
            self.memory(f" is to read this job's meetings for statements, but {why}", does)])

    def test_where_the_switch_is_off_that_is_said_as_well(self):
        self.assertEqual(self.says("2026-03-01")[0], self.work(f", next on TIME, {ONCE}."))
        self.assertEqual(self.says("2026-03-02")[0],
                         self.work(f" {ONCE}, but none is set. This sets one: ", SETS))


if __name__ == "__main__":
    unittest.main()
