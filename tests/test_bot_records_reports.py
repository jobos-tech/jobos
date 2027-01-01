"""The two reports in the bot: over what time each goes, what the agent is asked for them, and who
gets one while the agent writes it. What it answers is a model's, and was tried with one."""

import re
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import readers, schemas, statements
from jobos.server import asking, clock
from jobos.server.bot import desk, records, reports
from tests import live_case
from tests.bot_case import ADMIN, NOW, OWNER, READER
from tests.live_case import SINCE
from tests.test_bot_records import Agent, Case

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
                              "record yet, or an `older` one, read the words, with "
                              "`jobos_transcript`: ", asked)
                self.assertEqual(re.findall(r"`days` ([0-9]+)", asked), [str(days), "7", "7"])

    def test_the_last_day_is_told_from_the_words_where_a_record_does_not_have_it(self):
        """A second call can belong to a meeting whose record was written after the first. And no
        record has who called a thing finished."""
        self.assertIn("read the record, with `jobos_recall` and its `record_id`. Read the words, "
                      "with `jobos_transcript`, where there is no record, where it is `older`, "
                      "because it lacks what was said since, and where it calls a thing finished, "
                      "because it does not have who said so and when.",
                      reports.asks(reports.PAST, UTC, NOW))

    def test_a_long_list_is_gone_through_and_what_is_left_of_it_is_counted(self):
        """An answer has the newest alone, so a report made of one could look whole. Going through
        a memory of any length would take all the time that the agent has."""
        self.assertIn("4 more statements match", statements.how_many(0, 10, 4, 14))
        for what in reports.LABELS:
            with self.subTest(what=what):
                self.assertIn(
                    "Where `jobos_recall` says with which `skip` the list goes on, ask for that "
                    "too, up to three times for each list. Where more statements match even then, "
                    "the part for which you asked it ends with one line more: how many older ones "
                    "there are, and that they stand under Memory on JobOS's page.",
                    reports.asks(what, UTC, NOW))
        self.assertIn("skip", schemas.RECALL["parameters"]["properties"])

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


class Lacks(live_case.Case):
    """The recordings of a call come some minutes after it, and until then the agent finds nothing
    of it. The person has just been told of that call by the same bot. It is 14:53:20."""

    def features(self):
        self.agent = Agent()
        return (*super().features(),
                records.Memory(self.agent, SimpleNamespace(ask=lambda job: None)))

    def lacks(self, label="Next 24h", who=OWNER):
        """What stands under the words of the agent."""
        self.write(who, "/menu")
        self.press(who, "Memory")
        self.press(who, label)
        text = self.last(who).text
        self.assertIn("An answer.", text)
        return text.partition("An answer.")[2]

    def goes_on(self, client=None, since=SINCE, ended=None):
        """The computer says so, as it does once a minute."""
        self.store.report((client or self.studio).id, {"call": {"since": since, "ended": ended}})

    def over(self, at):
        self.now = max(self.now, at + 5)
        self.ends(at)
        self.goes_on(ended=at)

    def test_a_call_that_goes_on_and_one_that_has_just_ended(self):
        self.assertEqual(self.lacks(), "")
        self.begins()
        self.goes_on()
        for label in reports.LABELS.values():
            for who in (OWNER, READER):
                self.assertEqual(self.lacks(label, who),
                                 "\n\nThe call since 14:43 is not in it yet.")
        self.over(SINCE + 700)
        self.assertEqual(self.lacks(), "\n\nThe call that ended at 14:55 is not in it yet.")
        self.recorded(self.studio, SINCE, (5, "them", "Shall we start?"), seconds=300.0)
        self.meets(self.studio, (SINCE, SINCE + 900, True))
        self.assertEqual(self.lacks(), "\n\nOf the call that ended at 14:55, what was said after "
                                       "14:48 is not in it yet.")
        self.recorded(self.studio, SINCE + 300, (5, "them", "And the date?"))
        self.recorded(self.studio, SINCE + 600, heard=False, seconds=200.0)
        self.store.heard.work_out(self.studio.id, SINCE, SINCE + 900)
        self.assertEqual(self.lacks(), "\n\nOf the call that ended at 14:55, what was said after "
                                       "14:53 is not in it yet.")
        self.recorded(self.studio, SINCE + 600, (5, "them", "Goodbye."), seconds=200.0)
        self.store.heard.work_out(self.studio.id, SINCE, SINCE + 900)
        self.assertEqual(self.lacks(), "")

    def test_one_whose_words_come_while_the_agent_writes(self):
        """Nobody can say then whether it has seen them."""
        self.begins()
        self.over(SINCE + 200)

        def comes():
            self.recorded(self.studio, SINCE, (5, "them", "Shall we start?"))
            self.meets(self.studio, (SINCE, SINCE + 600, True))
            return "An answer."
        self.agent.answers = [comes]
        self.assertEqual(self.lacks(), "\n\nThe call that ended at 14:47 may not be whole in it "
                                       "yet.")
        self.assertEqual(self.lacks(), "")

    def test_what_was_said_before_it_is_none_of_its_words(self):
        """A meeting can begin before the call that is heard in it."""
        self.begins()
        self.goes_on()

        def before():
            self.recorded(self.studio, SINCE - 400, (5, "them", "Is this the gate?"))
            self.meets(self.studio, (SINCE - 400, SINCE + 200, True))
            return "An answer."
        self.agent.answers = [before]
        for _ in range(2):
            self.assertEqual(self.lacks(), "\n\nThe call since 14:43 is not in it yet.")

    def test_one_of_which_more_comes_while_the_agent_writes(self):
        """The same holds of the words behind those that it had. What another computer heard
        meanwhile changes nothing."""
        laptop = self.pairs("laptop")
        self.begins()
        self.goes_on()
        self.recorded(self.studio, SINCE, (5, "them", "Shall we start?"))
        self.meets(self.studio, (SINCE, SINCE + 600, True))

        def elsewhere():
            self.recorded(laptop, SINCE, (5, "them", "Is this the gate?"))
            self.meets(laptop, (SINCE, SINCE + 600, True))
            return "An answer."

        def more():
            self.recorded(self.studio, SINCE + 300, (5, "them", "And the date?"))
            self.store.heard.work_out(self.studio.id, SINCE, SINCE + 600)
            return "An answer."
        self.agent.answers = [elsewhere, more]
        self.assertEqual(self.lacks(), "\n\nOf the call since 14:43 on studio, what was said after "
                                       "14:48 is not in it yet.")
        self.assertEqual(self.lacks(), "\n\nThe call since 14:43 on studio may not be whole in it "
                                       "yet.")

    def test_one_that_goes_on_for_long(self):
        self.begins()
        self.goes_on()
        self.recorded(self.studio, SINCE, (5, "them", "Shall we start?"))
        self.meets(self.studio, (SINCE, SINCE + 600, True))
        self.assertEqual(self.lacks(), "\n\nOf the call since 14:43, what was said after 14:48 is "
                                       "not in it yet.")

    def test_an_end_is_told_by_the_nearest_minute(self):
        """So it is in the list of meetings."""
        since = SINCE + 3600
        self.now = since + 5
        self.begins(since)
        self.goes_on(since=since)
        self.recorded(self.studio, since - 200, (5, "them", "Shall we start?"), seconds=294.0)
        self.meets(self.studio, (since - 200, since + 400, True))
        self.over(since + 151)
        self.assertEqual(self.lacks(), "\n\nOf the call that ended at 15:46, what was said after "
                                       "15:45 is not in it yet.")

    def test_one_after_the_other_and_each_at_its_computer(self):
        laptop = self.pairs("laptop")
        self.now = SINCE - 880
        self.begins(SINCE - 900)
        self.now = SINCE - 5
        self.ends(SINCE - 10)
        self.now = NOW
        self.begins(client=laptop)
        self.goes_on(laptop)
        self.assertEqual(self.lacks(), (
            "\n\nThe call that ended at 14:43 on studio is not in it yet. The call since 14:43 on "
            "laptop is not in it yet."))

    def test_what_another_computer_hears_meanwhile_is_not_said_in_it(self):
        laptop = self.pairs("laptop")
        self.begins(client=laptop)
        self.goes_on(laptop)
        self.recorded(self.studio, SINCE, (5, "them", "Shall we start?"))
        self.meets(self.studio, (SINCE, SINCE + 600, True))
        self.assertEqual(self.lacks(), "\n\nThe call since 14:43 on laptop is not in it yet.")

    def test_nothing_of_what_can_come_no_more(self):
        """A call of which there is no meeting, and one that the person has deleted."""
        self.begins()
        self.over(SINCE + 500)
        self.assertIn("is not in it yet", self.lacks())
        with self.store.transaction() as db:
            db.execute("INSERT INTO deletions (job, clients, first, last, keep_notes, day_notes, "
                       "asked_at, state, removed, recordings, bytes, meetings, notes, statements, "
                       "work, replies) VALUES ('acme', '[\"another\"]', ?, ?, 0, '[]', 0, 'done', "
                       "'{}', 0, 0, 0, 0, 0, 0, 0)", (SINCE, int(self.now)))
        self.assertIn("is not in it yet", self.lacks(), "that was another computer")
        with self.store.transaction() as db:
            db.execute("UPDATE deletions SET clients = NULL")
        self.assertEqual(self.lacks(), "")
        with self.store.transaction() as db:
            db.execute("DELETE FROM deletions")
        # Its sound is here when it ends. That there is a meeting in it is known once the five
        # minutes are over in which it ended, and nothing more is awaited of them.
        self.recorded(self.studio, SINCE + 300, heard=False)
        for at, stands in (("14:53:25", True), ("14:57:59", True), ("14:58:00", False)):
            self.now = datetime.fromisoformat(f"2026-03-14T{at}+00:00").timestamp()
            self.assertEqual("is not in it yet" in self.lacks(), stands, at)

    def test_one_whose_words_take_the_server_long(self):
        self.begins()
        self.over(SINCE + 500)
        self.recorded(self.studio, SINCE, heard=False, seconds=520.0)
        self.meets(self.studio, (SINCE, SINCE + 600, False))
        self.now += 7200
        self.assertEqual(self.lacks(), "\n\nThe call that ended at 14:52 is not in it yet.")

    def test_one_whose_sound_waits_at_its_computer(self):
        """For as long as it does, because no agent has heard of it."""
        self.begins()
        self.recorded(self.studio, SINCE, heard=False)
        self.over(SINCE + 400)
        self.now += 7200
        self.assertEqual(self.lacks(), "\n\nThe call that ended at 14:50 is not in it yet.")

    def test_nor_of_one_whose_end_nobody_knows(self):
        """The recorder was stopped in the middle of it, or the computer went away."""
        self.begins()
        self.assertEqual(self.lacks(), "")
        self.goes_on()
        self.now += 600
        self.assertEqual(self.lacks(), "")

    def test_nor_of_one_before_the_time_of_the_report(self):
        self.begins()
        self.over(SINCE + 500)
        self.now += 86400
        self.assertIn("The call that ended at 14:52 yesterday is not", self.lacks())
        self.now += 600
        self.assertEqual(self.lacks(), "")

    def test_a_failure_says_why_and_nothing_else(self):
        self.begins()
        self.goes_on()
        self.agent.answers = [asking.Answer("failed", "", "The agent does not answer.")]
        self.write(OWNER, "/menu")
        self.press(OWNER, "Memory")
        self.press(OWNER, "Next 24h")
        self.assertEqual(self.last(OWNER).text, "The agent does not answer.")


if __name__ == "__main__":
    unittest.main()
