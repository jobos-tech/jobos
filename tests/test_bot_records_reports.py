"""The two reports in the bot: over what time each goes, what the agent is asked for them, and who
gets one while the agent writes it. What it answers is a model's, and was tried with one."""

import re
import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import readers, statements
from jobos.server import asking, clock
from jobos.server.bot import desk, records, reports
from tests.bot_case import ADMIN, NOW, OWNER, READER
from tests.test_bot_records import Case

UTC = clock.by_zone("acme", "UTC")
TOOLS = {schema["name"] for schema, _ in hermes_plugin.TOOLS}


def at(text):
    return datetime.fromisoformat(f"{text}+00:00").timestamp()


class Times(unittest.TestCase):
    """14 March 2026 is a Saturday."""

    def test_24_hours_before_and_on_a_monday_friday_at_noon(self):
        for now, first in (("2026-03-14T14:53:20", "2026-03-13T14:53:20"),
                           ("2026-03-15T23:59:59", "2026-03-14T23:59:59"),
                           ("2026-03-16T00:00:00", "2026-03-13T12:00:00"),
                           ("2026-03-16T08:55:00", "2026-03-13T12:00:00"),
                           ("2026-03-16T23:59:59", "2026-03-13T12:00:00"),
                           ("2026-03-17T00:00:00", "2026-03-16T00:00:00")):
            with self.subTest(now=now):
                self.assertEqual(reports.begins(reports.PAST, UTC, at(now)), at(first))
                self.assertEqual(reports.begins(reports.NEXT, UTC, at(now)), at(now))

    def test_the_day_is_that_of_the_job(self):
        """A Sunday evening in the west, and a Monday by UTC."""
        west, now = clock.by_zone("acme", "Etc/GMT+8"), at("2026-03-16T03:00:00")
        self.assertEqual(reports.begins(reports.PAST, west, now), now - 86400)
        self.assertEqual(reports.begins(reports.PAST, west, now + 5 * 3600),
                         at("2026-03-13T20:00:00"))

    def test_the_agent_and_the_person_are_told_the_same_time(self):
        for now, first, days, said in (
                ("2026-03-14T14:53:20", "2026-03-13T14:53:20", 2, "14:53 yesterday to 14:53."),
                ("2026-03-16T08:55:00", "2026-03-13T12:00:00", 4,
                 "12:00 on 13 March to 08:55.")):
            with self.subTest(now=now):
                asked = reports.asks(reports.PAST, UTC, at(now))
                self.assertIn(f"from {first} to {now} by the job's clock", asked)
                self.assertEqual(re.findall(r"`days` ([0-9]+)", asked), [str(days)] * 3)
                self.assertEqual(reports.of_when(reports.PAST, UTC, at(now)), f"From {said}")
        asked = reports.asks(reports.NEXT, UTC, NOW)
        self.assertIn("It is 2026-03-14T14:53:20 by the job's clock, a Saturday, and", asked)
        self.assertIn("until 2026-03-15T14:53:20.", asked)
        self.assertEqual(reports.of_when(reports.NEXT, UTC, NOW), "Until 14:53 tomorrow.")

    def test_what_comes_next_was_said_since_the_last_working_day_too(self):
        """A meeting has no statements and no record before the daily pass, which is off at first.
        So its words are read, or in the afternoon the promises of the morning would be missing."""
        for now, days in (("2026-03-14T14:53:20", 2), ("2026-03-16T08:55:00", 4)):
            with self.subTest(now=now):
                asked = reports.asks(reports.NEXT, UTC, at(now))
                self.assertIn(f"`jobos_meetings` with `days` {days}. Of each meeting that has no "
                              "record yet read the words, with `jobos_transcript`: ", asked)
                self.assertEqual(re.findall(r"`days` ([0-9]+)", asked), [str(days), "7", "7"])

    def test_what_has_no_room_in_the_answer_of_a_tool_is_counted(self):
        """The tool gives the newest and no way to the rest, so a report could look whole."""
        said = statements.how_many({"accepted": [], "unread": [{}] * 10, "more": 4})
        self.assertIn("4 more statements match", said)
        for what in reports.LABELS:
            with self.subTest(what=what):
                self.assertIn(
                    "Where `jobos_recall` says that more statements match than it gives, the part "
                    "for which you asked it ends with one line more: how many older ones there "
                    "are, and that they stand under Memory on JobOS's page.",
                    reports.asks(what, UTC, NOW))

    def test_both_name_who_said_a_thing_and_when(self):
        """Whoever tells it in front of others can be asked for that."""
        for what, part in ((reports.PAST, "Done"), (reports.NEXT, "Promised and next")):
            with self.subTest(what=what):
                says = reports.asks(what, UTC, NOW).partition(f"\n{part}\n")[2].partition("\n\n")[0]
                self.assertIn("Behind each stands who said so and when", says.replace("\n", " "))


class Texts(unittest.TestCase):
    """What the agent is asked."""

    def all(self):
        for what in reports.LABELS:
            for has_calendar in (False, True):
                with self.subTest(what=what, has_calendar=has_calendar):
                    yield what, reports.asks(what, UTC, NOW, has_calendar), has_calendar

    def test_they_name_tools_that_there_are_and_none_that_refuses_a_reader(self):
        for what, asked, has_calendar in self.all():
            named = {*re.findall(r"`(jobos_\w+)`", asked)}
            self.assertGreaterEqual(len(named), 1)
            self.assertLessEqual(named, TOOLS)
            self.assertFalse(named & {*readers.WITHHELD})
            self.assertEqual(reports.CALENDAR in named, has_calendar and what == reports.NEXT)

    def test_each_part_has_its_name_on_a_line_of_its_own(self):
        for what, asked, has_calendar in self.all():
            heads = [head for head in reports.HEADS[what] if head != "Calendar" or has_calendar]
            lines = asked.split("\n")
            self.assertEqual([line for line in lines if line in reports.HEADS[what]], heads)
            self.assertIn(f"write {('two', 'three')[len(heads) == 3]} parts", asked)
            self.assertIn(f"Begin with the line {heads[0]},", asked)
            self.assertNotRegex(asked, r"[{}]|\n\n\n")

    def test_what_stood_on_a_screen_is_not_done(self):
        """The rule by which a person can say in a call what stands there."""
        done = reports.asks(reports.PAST, UTC, NOW).partition("\nDone\n")[2].partition("\n\n")[0]
        for says in ("Only what the record calls finished in so many words",
                     "What stood on a screen counts as worked on", "who said so and when",
                     "Where you are not sure, it stands under Worked on."):
            self.assertIn(says, done)

    def test_a_job_without_a_calendar_is_told_no_meeting_that_only_might_be(self):
        self.assertIn("JobOS has no calendar of this job, so name a meeting to come only where",
                      reports.asks(reports.NEXT, UTC, NOW))


class Reports(Case):
    WRITES = {name: records.WRITES.format(label) for name, label in reports.LABELS.items()}

    def report(self, who=OWNER, label="Past 24h"):
        """Ask for one, and have it written once the press was answered."""
        self.held = True
        self.opens(who, label)
        self.held = False
        self.work()
        return self.last(who)

    def test_it_takes_the_place_of_the_message_that_says_that_it_is_written(self):
        seen = []
        self.agent.answers = [lambda: seen.append(self.last(READER)) or (
            "Done\n- The pilot: Ben, 10:42\n\n**Worked on**\n- The plan\n\nOpen:\n- The date")]
        shown = self.report(READER)
        self.assertEqual((seen[0].text, seen[0].rows), (self.WRITES["past"], [["Stop"]]))
        self.assertEqual(shown.number, seen[0].number)
        self.assertEqual(shown.text, (
            "Past 24h\nFrom 14:53 yesterday to 14:53. The agent wrote this, and nobody has checked "
            "it.\n\nDone\n- The pilot: Ben, 10:42\n\nWorked on\n- The plan\n\nOpen:\n- The date"))
        self.assertEqual([words for _, words in shown.marks],
                         ["Past 24h", "Done", "Worked on", "Open:"])
        self.assertEqual(shown.rows, [["Memory", "Menu"]])
        self.assertEqual(self.agent.asked, [
            ("report", reports.asks("past", UTC, NOW), None, True)])
        self.assertEqual((self.agent.seconds, self.agent.left, self.sent),
                         ([600.0], ["report"], ["acme"]))

    def test_what_comes(self):
        self.assertTrue(self.report(label="Next 24h").text.startswith(
            "Next 24h\nUntil 14:53 tomorrow. The agent wrote this, and nobody has checked it.\n\n"))
        self.assertEqual(self.agent.asked[0][1], reports.asks("next", UTC, NOW))

    def test_the_calendar_once_a_week_of_it_was_read(self):
        client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        for has_calendar, given in ((False, {"unreadable": "It shows a month."}), (True, {
                "days": [f"2026-03-{day}" for day in range(16, 23)], "from": "08:00",
                "to": "18:00", "meetings": []})):
            self.store.calendar.keep("acme", client.id, NOW, given)
            self.report(label="Next 24h")
            self.assertEqual(self.agent.asked[-1][1],
                             reports.asks("next", UTC, NOW, has_calendar))

    def test_only_the_owner_and_the_admins_have_it_written_with_the_tasks(self):
        for who in (OWNER, ADMIN, READER):
            self.report(who)
        self.assertEqual([reads for *_, reads in self.agent.asked], [False, False, True])

    def meanwhile(self, first, *presses, ends=lambda: None):
        """What each of `presses`, a person and a button, hears while the agent writes one for
        `first`. `ends` is called when it is done with it."""
        heard = []

        def asks():
            self.held = True        # who waits does so in a thread of their own
            for who, label in presses:
                self.write(who, "/menu")
                self.press(who, "Memory")
                heard.append(self.press(who, label))
            ends()
            return "Done\n- The pilot"
        self.agent.answers = [asks]
        self.report(*first)
        self.held = False
        self.work()
        return heard

    def test_whoever_asks_for_the_same_one_meanwhile_gets_it_too(self):
        self.assertEqual(self.meanwhile((READER, "Past 24h"), (OWNER, "Past 24h"),
                                        (ADMIN, "Past 24h")), ["", ""])
        self.assertEqual(len(self.agent.asked), 1)
        self.assertEqual({self.last(who).text for who in (OWNER, ADMIN)}, {self.last(READER).text})
        self.assertIn("The pilot", self.last(OWNER).text)

    def test_everybody_who_waits_hears_of_one_that_no_network_took(self):
        with mock.patch.object(desk, "PATIENCE", 0.05):
            self.meanwhile((OWNER, "Past 24h"), (ADMIN, "Past 24h"), ends=self.there.stop)
        self.there.start()
        self.deliver()
        for who in (OWNER, ADMIN):
            self.assertEqual((self.last(who).text, self.last(who).rows), (
                "Telegram could not be reached for a quarter of an hour, so you did not get Past "
                "24h. Ask for it again.", [["Memory", "Menu"]]))
        self.assertEqual(self.texts(READER), [])

    def test_one_is_written_at_a_time(self):
        self.assertEqual(self.meanwhile((OWNER, "Past 24h"), (OWNER, "Past 24h"),
                                        (ADMIN, "Next 24h"), (OWNER, "Next 24h")), [
            "The agent writes Past 24h already. It comes in this chat.",
            *["The agent writes Past 24h now. Ask for Next 24h once that is there."] * 2])
        self.assertEqual(len(self.agent.asked), 1)
        self.report(OWNER, "Next 24h")
        self.assertEqual(len(self.agent.asked), 2)

    def test_one_for_an_admin_goes_to_nobody_who_may_not_see_a_task(self):
        self.assertEqual(self.meanwhile((ADMIN, "Past 24h"), (READER, "Past 24h")), [
            "The agent writes a report for the owner or an admin now. Ask for yours in a minute."])
        self.assertNotIn("The pilot", "".join(self.texts(READER)))

    def test_nor_to_an_admin_who_is_none_any_more(self):
        self.agent.answers = [lambda: self.store.people.give(
            "acme", "owner", ADMIN, "subscriber") and "Done\n- Task 12"]
        self.report(ADMIN)
        self.assertNotIn("Task 12", "".join(self.texts(ADMIN)))

    def stopped(self, by):
        """What `by` hears who presses the button to stop that the owner has."""
        heard = []

        def asks():
            data = self.last(OWNER).buttons["Stop"]["callback_data"]
            heard.append(self.press_data(by, data, self.last(OWNER).number))
            return asking.Answer("stopped", "", asking.SAYS["stopped"][0] + asking.GOES_ON) \
                if self.agent.ended else "Done"
        self.agent.answers = [asks]
        self.report(OWNER)
        return heard[0]

    def test_whoever_asked_for_it_can_stop_it(self):
        self.assertEqual(self.stopped(OWNER), "The agent is told to stop.")
        self.assertEqual(self.agent.ended, ["report"])
        self.assertEqual(self.last(OWNER).text, f"Past 24h was stopped.{asking.GOES_ON}")

    def test_and_nobody_else(self):
        self.assertEqual(self.stopped(ADMIN), "That is over.")
        self.assertEqual(self.agent.ended, [])

    def test_the_button_of_an_older_one_ends_no_other(self):
        old, heard = [], []
        self.agent.answers = [
            lambda: old.append(self.last(OWNER).buttons["Stop"]["callback_data"]) or "Done",
            lambda: heard.append(self.press_data(OWNER, old[0])) or "Done"]
        self.report()
        self.report()
        self.assertEqual((heard, self.agent.ended), (["That is over."], []))

    def test_a_failure_says_why_to_everybody_who_waits(self):
        self.meanwhile((READER, "Past 24h"), (OWNER, "Past 24h"))
        failed = asking.Answer("failed", "", "Your agent was too slow.")
        ask, self.agent.ask = self.agent.ask, lambda *a, **k: ask(*a, **k) and failed
        self.meanwhile((READER, "Past 24h"), (OWNER, "Past 24h"))
        for who in (READER, OWNER):
            self.assertEqual((self.last(who).text, self.last(who).rows),
                             ("Your agent was too slow.", [["Memory", "Menu"]]))

    def test_a_fault_of_our_own_leaves_nobody_waiting_and_holds_up_no_other(self):
        ask = self.agent.ask

        def raises(*given, **more):
            ask(*given, **more)
            raise ValueError("Rutabaga")
        self.agent.ask = raises
        with self.assertRaises(ValueError):
            self.meanwhile((READER, "Past 24h"), (OWNER, "Past 24h"))
        self.held = False
        self.work()
        self.assertEqual(self.last(OWNER).text, "That did not work. Ask for the report again.")
        self.agent.ask = ask
        self.report(READER)
        self.assertEqual(len(self.agent.asked), 2)

    def test_nothing_is_asked_for_somebody_who_was_taken_out(self):
        self.held = True
        self.opens(READER, "Past 24h")
        self.store.people.give("acme", "owner", READER, None)
        self.work()
        self.assertEqual(self.agent.asked, [])
        self.report(OWNER)
        self.assertEqual(len(self.agent.asked), 1)

    def test_where_nobody_can_be_asked(self):
        self.agent.nobody = {"says": "Nobody has it. This gives it:", "does": "jobos x"}
        shown = self.report()
        self.assertEqual((shown.text, shown.rows),
                         ("Nobody has it. This gives it: jobos x", [["Memory", "Menu"]]))
        self.assertEqual(self.agent.asked, [])


if __name__ == "__main__":
    unittest.main()
