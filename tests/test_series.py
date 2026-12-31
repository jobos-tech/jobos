"""What the person has their agent do again and again (`jobos.server.series`): on which days, at
which moment, and which run is ahead. A run is a task that nobody wrote in a chat
(`jobos.server.chores`)."""

import unittest

from jobos.server import clock, drafts, series
from jobos.server.refused import Refused
from jobos.server.store import Store
from jobos.server.tasks import TasksError
from tests.test_later import BERLIN, NOW, moment
from tests.workstreams_case import ALONE, DAY, REPORT, WorkstreamsCase

TEXT = "Put the numbers of yesterday into the sheet."


class Cadence(unittest.TestCase):
    """On which days, and at which moment of a day."""

    def test_the_days_are_named_in_words(self):
        for given, days, says in (
                ("day", "1234567", "day"), ("Weekday", "12345", "weekday"),
                ("friday", "5", "Friday"), ("mon,Thu", "14", "Monday and Thursday"),
                ("friday, monday  wed", "135", "Monday, Wednesday and Friday"),
                ("mon tue wed thu fri", "12345", "weekday"), ("sat,sun,sat", "67",
                                                              "Saturday and Sunday")):
            with self.subTest(given=given):
                self.assertEqual((series.days_of(given), series.every(days)), (days, says))

    def test_what_names_no_day_is_refused(self):
        for given in ("", "month", "monday-friday", "last working day", "1", None, 5, "day friday"):
            with self.subTest(given=given), self.assertRaises(Refused) as no:
                series.days_of(given)
            self.assertEqual(no.exception.code, "bad_request")

    def runs(self, days, time, after, count, zone=BERLIN):
        """The next moments of a cadence."""
        by, found = clock.by_zone("acme", zone), []
        for _ in range(count):
            after = series.next_run(by, days, time, after)
            found.append(after)
        return found

    def test_the_next_one_is_the_first_after_a_moment(self):
        thursday = moment(2026, 12, 31, 7)      # 08:00 in Berlin
        self.assertEqual(self.runs("1234567", "08:00", thursday - 1, 2), [thursday, thursday + DAY])
        self.assertEqual(self.runs("1234567", "08:00", thursday, 1), [thursday + DAY])
        self.assertEqual(self.runs("4", "08:00", thursday, 1), [thursday + 7 * DAY])
        self.assertEqual(self.runs("4", "8:00", thursday - 1, 1), [thursday])
        friday = moment(2027, 1, 1, 7)
        self.assertEqual(self.runs("12345", "08:00", thursday, 3),
                         [friday, friday + 3 * DAY, friday + 4 * DAY], "none on a weekend")

    def test_noon_stays_noon_when_the_clocks_change(self):
        self.assertEqual(self.runs("7", "12:00", moment(2027, 3, 20), 3),
                         [moment(2027, 3, 21, 11), moment(2027, 3, 28, 10), moment(2027, 4, 4, 10)])
        self.assertEqual(self.runs("7", "12:00", moment(2027, 10, 23), 2),
                         [moment(2027, 10, 24, 10), moment(2027, 10, 31, 11)])

    def test_a_time_that_is_skipped_moves_on_by_the_gap(self):
        self.assertEqual(self.runs("1234567", "02:30", moment(2027, 3, 27, 12), 2),
                         [moment(2027, 3, 28, 1, 30), moment(2027, 3, 29, 0, 30)])      # 03:30

    def test_of_a_time_that_comes_twice_it_is_the_first(self):
        self.assertEqual(self.runs("1234567", "02:30", moment(2027, 10, 30, 12), 2),
                         [moment(2027, 10, 31, 0, 30), moment(2027, 11, 1, 1, 30)])


class SeriesCase(WorkstreamsCase):
    def setUp(self):
        super().setUp()
        self.series = self.store.series
        self.clock.now = NOW        # Thursday, 12:00 by UTC, which is the clock of the job

    def add(self, text=TEXT, every="day", at="08:00", choice=ALONE, **more):
        """Have something repeated, of which the agent says where it belongs. -> its number."""
        made = self.series.add("acme", text, every, at, None, "command", **more)
        self.agent_says(made["task"], choice)
        self.ask()
        return made["id"]

    def ahead(self, number=1):
        """The task and the moment of the run of a series that is ahead, or None."""
        [one] = [one for one in self.series.told("acme") if one["id"] == number]
        return one["task"], one["next"]

    def goes_on(self, seconds=0.0):
        """Time passes, and the server looks at what repeats."""
        self.clock.now += seconds
        self.series.look()


class Runs(SeriesCase):
    def test_one_run_ahead_is_filed_as_a_task_for_later(self):
        self.add(every="weekday")
        task, at = self.ahead()
        self.assertEqual(at, moment(2027, 1, 1, 8))
        [later] = self.store.later.told("acme")
        self.assertEqual((later["task"], later["at"], later["who"]), (task, at, "series"))
        [waits] = self.autopilot.told("acme")["working"]
        self.assertEqual((waits["held"], waits["words"], waits["asks"]),
                         ("", TEXT, TEXT))
        self.assertEqual(self.agent.begin(), [])
        [waits] = self.autopilot.told("acme")["working"]
        self.assertEqual(waits["held"], "it is repeated, and next on Friday 2027-01-01 08:00 UTC")
        for _ in range(3):
            self.goes_on()
        self.assertEqual(len(self.store._all("SELECT * FROM tasks")), 1, "one run ahead, no more")

    def test_the_next_one_is_filed_once_the_run_is_over(self):
        self.add()
        first, at = self.ahead()
        self.clock.now = at
        [run] = self.agent.begin()
        self.assertEqual(run.task, first)
        self.assertIn(TEXT, self.agent.texts[run.turn])
        self.goes_on()
        self.assertEqual(self.ahead(), (None, None), "none is ahead while it is at work")
        self.agent.end(run)
        self.goes_on()
        second, then = self.ahead()
        self.assertEqual((second != first, then), (True, at + DAY))
        self.goes_on()
        self.assertEqual(self.ahead(), (second, then))

    def test_the_next_one_is_filed_where_nobody_sees_how_the_run_goes_on(self):
        """The server was started anew while it was at work."""
        self.add()
        _, at = self.ahead()
        self.clock.now = at
        self.agent.begin()
        self.autopilot.restart()
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + DAY)

    def test_an_end_takes_a_run_with_it_that_hermes_has_refused(self):
        """The person had its chat open, so it waits again. Nothing else is ahead of it."""
        self.add()
        task, at = self.ahead()
        self.clock.now = at
        [run] = self.agent.begin()
        self.goes_on()
        self.autopilot.refused("acme", run.turn, "you have its chat open")
        self.goes_on()
        self.assertEqual(self.ahead()[0], task, "it is the one that is ahead again")
        self.series.end("acme", 1, "command")
        self.clock.now += DAY
        self.goes_on()
        self.assertEqual((self.agent.begin(), self.tasks.task("acme", task)["state"]),
                         ([], "closed"))

    def test_every_run_is_worked_in_one_chat_and_the_agent_is_asked_once(self):
        """Also where the first one was in no workstream."""
        for choice in (REPORT, ALONE):
            number = self.add(choice=choice)
            chats = set()
            for _ in range(3):
                task, self.clock.now = self.ahead(number)
                [run] = self.agent.begin()
                self.assertEqual(run.task, task)
                self.agent.end(run)
                chats.add(run.chat)
                self.goes_on()
            self.assertEqual(len(chats), 1)
            self.assertEqual(self.workstreams.asks("acme"), [])
            self.series.end("acme", number, "command")

    def test_the_place_that_the_person_gives_to_one_run_holds_for_the_next(self):
        self.add()
        task, at = self.ahead()
        self.workstreams.move("acme", task, "Numbers", "page", new=True)
        self.clock.now = at
        self.agent.work()
        self.goes_on()
        self.assertEqual(self.place(self.ahead()[0]), (1, "past"))

    def test_after_a_time_in_which_the_server_was_off_comes_one_late_run(self):
        self.add()
        first, at = self.ahead()
        self.clock.now = at + 5 * DAY + 3600
        self.goes_on()
        self.assertEqual(self.ahead(), (first, at))
        self.assertEqual([one.task for one in self.agent.work()], [first])
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + 6 * DAY)
        self.assertEqual(self.agent.begin(), [])

    def test_a_run_that_still_waits_when_the_next_is_due_stays(self):
        """The next one is passed over."""
        self.add()
        first, at = self.ahead()
        self.autopilot.rest("acme", "gone")     # nothing begins
        self.clock.now = at + DAY + 60
        self.goes_on()
        self.assertEqual(self.agent.begin(), [])
        self.assertEqual(self.ahead(), (first, at))
        self.autopilot.rest("acme", None)
        self.assertEqual([one.task for one in self.agent.work()], [first])
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + 2 * DAY)

    def test_the_agent_is_told_that_the_next_run_comes_by_itself(self):
        """In a trial a small model left the runs to come over, as a task of the person. It is told
        too where an answer goes on with a run, and in no other task of the same chat."""
        self.add(choice=REPORT)
        task, at = self.ahead()
        self.agent.will(task, {"outcome": "needs", "question": "Which sheet?"})
        self.clock.now = at
        [run] = self.agent.work()
        answer = self.autopilot.answer("acme", run.turn, "The second.", "page")
        _, other = self.given(self.there(1))
        self.agent.work()
        self.assertEqual([self.agent.texts[turn].count(series.ONE_RUN)
                          for turn in (run.turn, answer, other)], [1, 1, 0])
        self.assertEqual(self.chat(run.turn), self.chat(other))

    def test_a_question_about_one_run_does_not_hold_up_the_next(self):
        self.add()
        task, at = self.ahead()
        self.agent.will(task, {"outcome": "needs", "question": "Which sheet?"})
        self.clock.now = at
        [run] = self.agent.work()
        self.goes_on()
        second, _ = self.ahead()
        self.assertNotEqual(second, task)
        self.autopilot.answer("acme", run.turn, "The second.", "page")
        self.goes_on()
        self.assertEqual(self.ahead()[0], second)

    def test_a_run_that_is_not_needed_is_passed_over_and_the_next_one_filed(self):
        self.add()
        task, at = self.ahead()
        self.tasks.close("acme", task, "dismissed", way="command")
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + DAY, "not the same one again")

    def test_a_run_that_the_person_has_worked_now_is_not_filed_again(self):
        self.add()
        task, at = self.ahead()
        self.store.later.now("acme", task, "command")
        self.agent.work()
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + DAY)

    def test_nothing_is_filed_while_the_autopilot_is_off(self):
        self.add()
        task, at = self.ahead()
        self.clock.now = at
        self.agent.work()
        self.autopilot.set("acme", on=False)
        self.goes_on()
        self.assertEqual(self.ahead(), (None, None))
        self.clock.now += 3 * DAY
        self.autopilot.set("acme", on=True)
        self.goes_on()
        self.assertEqual(self.ahead()[1], at + 4 * DAY)
        with self.assertRaises(Refused) as no:
            self.series.add("globex", TEXT, "day", "08:00", None, "command")
        self.assertEqual((no.exception.code, self.series.told("globex")), ("off", []))

    def test_it_lives_through_another_start_of_the_server(self):
        self.add()
        told = self.series.told("acme")
        self.store.close()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.assertEqual(self.store.series.told("acme"), told)
        self.store.series.look()
        self.assertEqual(self.store.series.told("acme"), told)


class Changes(SeriesCase):
    def test_what_is_changed_holds_for_the_run_ahead(self):
        self.add()
        task, _ = self.ahead()
        told = self.series.change("acme", 1, "command", text="Do it.", every="friday", at="12:00",
                                  zone=BERLIN)
        self.assertEqual((told["task"], told["next"], told["says"], told["text"]), (
            task, moment(2027, 1, 1, 11), f"every Friday at 12:00 {BERLIN}", "Do it."))
        [later] = self.store.later.told("acme")
        self.assertEqual((later["at"], later["zone"]), (moment(2027, 1, 1, 11), BERLIN))
        self.clock.now = later["at"]
        [run] = self.agent.begin()
        self.assertIn("Do it.", self.agent.texts[run.turn])
        self.assertNotIn(TEXT, self.agent.texts[run.turn])
        told = self.series.change("acme", 1, "command", at="13:00")
        self.assertEqual((told["says"], told["task"]), (f"every Friday at 13:00 {BERLIN}", None),
                         "what has begun goes on as it is")
        self.agent.end(run)
        self.goes_on()
        self.assertEqual(self.ahead()[1], moment(2027, 1, 8, 12))

    def test_a_run_that_is_due_keeps_its_time(self):
        self.add()
        task, at = self.ahead()
        self.clock.now = at + 60
        told = self.series.change("acme", 1, "command", at="20:00", text="Do it.")
        self.assertEqual((told["task"], told["next"]), (task, at))
        [run] = self.agent.begin()
        self.assertIn("Do it.", self.agent.texts[run.turn])

    def test_one_that_is_ended_takes_the_run_ahead_with_it(self):
        self.add()
        task, at = self.ahead()
        self.assertIsNotNone(self.series.end("acme", 1, "command")["ended"])
        self.assertEqual((self.state(task), self.ahead()), ("closed", (None, None)))
        self.clock.now = at + 2 * DAY
        self.goes_on()
        self.assertEqual((self.agent.begin(), self.ahead()), ([], (None, None)))
        for act in (lambda: self.series.end("acme", 1, "command"),
                    lambda: self.series.change("acme", 1, "command", at="09:00")):
            with self.assertRaises(Refused) as no:
                act()
            self.assertEqual(no.exception.code, "ended")

    def test_a_run_that_is_at_work_when_it_is_ended_goes_on(self):
        self.add()
        self.clock.now = self.ahead()[1]
        [run] = self.agent.begin()
        self.series.end("acme", 1, "command")
        self.assertEqual(self.turn(run.turn)["state"], "running")

    def test_what_cannot_repeat_is_refused_and_nothing_is_stored(self):
        bad = "bad_request"
        for text, every, at, zone, code in (
                ("", "day", "08:00", None, bad), (None, "day", "08:00", None, bad),
                (TEXT, "month", "08:00", None, bad), (TEXT, "day", "8", None, bad),
                (TEXT, "day", "24:00", None, bad), (TEXT, "day", None, None, bad),
                (TEXT, "day", "2027-01-01 08:00", None, bad),
                (TEXT, "day", "08:00", "Nowhere", bad),
                ("x" * 1001, "day", "08:00", None, "too_long")):
            with self.subTest(every=every, at=at, zone=zone):
                self.refuses(400, code, self.series.add, "acme", text, every, at, zone, "command")
        self.assertEqual((self.series.told("acme"), self.store._all("SELECT * FROM tasks")),
                         ([], []))
        self.refuses(404, "no_series", self.series.end, "acme", 1, "command")
        self.add()
        self.refuses(404, "no_series", self.series.end, "globex", 1, "command")
        self.refuses(400, "bad_request", self.series.change, "acme", 1, "command")

    def test_the_log_and_the_record_of_changes_have_no_word_of_it(self):
        self.add()
        self.series.change("acme", 1, "command", every="weekday")
        self.series.end("acme", 1, "command")
        self.assertEqual([line["says"] for line in self.autopilot.log("acme")
                          if line["what"] == "series"], [
            "Repeats: you ended number 1.", "Repeats: you changed number 1, every weekday at 08:00 "
            "UTC.", "Repeats: you added number 1, every day at 08:00 UTC."])
        self.assertEqual([(one["way"], one["what"], one["name"])
                          for one in self.store.changes.listed("acme")
                          if one["what"].startswith("series")], [
            ("command", "series_ended", "1"), ("command", "series_changed", "1"),
            ("command", "series_added", "1")])


class Shown(SeriesCase):
    """A run is a task that nobody wrote in a chat."""

    def test_it_is_shown_with_its_words_and_where_it_is_from(self):
        self.add(every="weekday")
        task, at = self.ahead()
        told = self.tasks.task("acme", task)
        self.assertEqual((told["author"], told["title"], told["text"], told["asked"]["text"],
                          told["earlier"], told["later"]),
                         ("Every weekday at 08:00 UTC", "", TEXT, TEXT, [], []))
        self.clock.now = at
        [run] = self.agent.begin()
        text = self.agent.texts[run.turn]
        self.assertIn(f"> Task {task}, every weekday at 08:00 UTC, ", text)
        self.assertNotIn("in the chat", text.partition(f"> Task {task}")[2].partition("\n")[0])

    def test_two_that_are_filed_at_once_are_two_tasks(self):
        self.add()
        self.add(text="And this.")
        self.assertEqual(len({one["task"] for one in self.series.told("acme")}), 2)

    def test_the_message_of_somebody_leads_it_where_both_are_one_thing(self):
        """Because that one has a chat, however new it is. The run is the person's when it is a line
        of its own again."""
        self.clock.now = 1_000_000_000.0
        self.add()
        run, _ = self.ahead()
        message = self.task()
        self.assertGreater(self.tasks.task("acme", message)["message"],
                           self.tasks.task("acme", run)["message"])
        self.assertEqual(self.tasks.same("acme", message, run)["id"], message)
        self.assertEqual(self.tasks.task("acme", run)["part_of"], message)
        self.tasks.same("acme", run, None)
        self.assertEqual((self.state(run), self.tasks.task("acme", run)["part_of"]),
                         ("yours", None))

    def test_nobody_gets_a_reply_to_it(self):
        self.add()
        task, at = self.ahead()
        self.clock.now = at
        [run] = self.agent.begin()
        no = self.agent.store_it(run, outcome={"outcome": "draft",
                                               "reply": {"text": "Here they are."}})
        self.assertEqual((no.status, no.code), (409, "not_allowed"))
        self.assertIn("nobody wrote it in a chat", str(no))
        for does in (lambda: self.tasks.draft("acme", task, "Here they are."),
                     lambda: self.tasks.follow("acme", task, "all"),
                     lambda: self.tasks.close("acme", task, "no_reply")):
            with self.assertRaisesRegex(TasksError, "nobody wrote it in a chat"):
                does()
        with self.assertRaisesRegex(Refused, "nobody wrote it in a chat"):
            drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
        self.agent.end(run)
        self.assertEqual(self.state(task), "closed", "it is done, and nobody waits for a word")


if __name__ == "__main__":
    unittest.main()
