"""A task that is worked at a later time (`jobos.server.later`): which moment a time is that a
person or an agent gives, and what waits for it."""

import unittest
from datetime import datetime, timezone
from unittest import mock

from jobos.server import autopilot, clock, later
from jobos.server.refused import Refused
from jobos.server.store import Store
from tests.workstreams_case import ALONE, DAY, REPORT, WorkstreamsCase

BERLIN = "Europe/Berlin"
TOKYO = "Asia/Tokyo"


def moment(*when):
    """A moment by UTC, in seconds since 1970."""
    return datetime(*when, tzinfo=timezone.utc).timestamp()


NOW = moment(2026, 12, 31, 12)


class Times(unittest.TestCase):
    """Which moment is meant."""

    def read(self, text, zone=BERLIN, now=NOW, **more):
        return later.read(clock.by_zone("acme", zone), text, now, **more)

    def refuses(self, code, *args, **more):
        with self.assertRaises(Refused) as no:
            self.read(*args, **more)
        self.assertEqual(no.exception.code, code, no.exception)
        return str(no.exception)

    def test_a_time_is_one_by_the_clock_of_the_job(self):
        for text in ("2027-01-07 09:00", "2027-01-07T09:00", " 2027-01-07  09:00:00 "):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), (moment(2027, 1, 7, 8), BERLIN))
        self.assertEqual(self.read("2027-07-07 09:00"), (moment(2027, 7, 7, 7), BERLIN))

    def test_a_job_without_a_zone_goes_by_this_computers_clock(self):
        with mock.patch.object(clock, "_own", lambda seconds: 5400):
            self.assertEqual(self.read("2027-01-07 09:00", None),
                             (moment(2027, 1, 7, 7, 30), "+01:30"))

    def test_another_zone_or_an_offset_stands_behind_it(self):
        for text, at, zone in (
                (f"2027-01-07 09:00 {TOKYO}", moment(2027, 1, 7, 0), TOKYO),
                ("2027-01-07 09:00 asia/tokyo", moment(2027, 1, 7, 0), TOKYO),
                ("2027-01-07 09:00+05:30", moment(2027, 1, 7, 3, 30), "+05:30"),
                ("2027-01-07 09:00 -05:00", moment(2027, 1, 7, 14), "-05:00"),
                ("2027-01-07T09:00Z", moment(2027, 1, 7, 9), "UTC"),
                ("2027-01-07 09:00 UTC", moment(2027, 1, 7, 9), "UTC")):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), (at, zone))
                self.assertEqual(self.read(text, agent=True), (at, zone))

    def test_an_agent_has_to_say_whose_clock_it_is(self):
        """It reads times that colleagues wrote elsewhere."""
        said = self.refuses("no_zone", "2027-01-07 09:00", agent=True)
        self.assertIn("2027-01-07 09:00 Europe/Berlin", said)

    def test_what_is_no_time_is_refused(self):
        for text in ("", "Thursday", "2027-01-07", "09:00", "2027-02-30 09:00", "2027-01-07 25:00",
                     "2027-01-07 09:00 Nowhere/Else", "2027-01-07 09:00 +25:00", None, 7,
                     "2027-01-07 09:00 Europe/Berlin or later", "7.1.2027 09:00"):
            for agent in (False, True):
                with self.subTest(text=text, agent=agent):
                    self.refuses("bad_request", text, agent=agent)

    def test_a_zone_whose_rules_nobody_knows_here_is_refused(self):
        with mock.patch.object(clock, "_database", return_value=set()), \
                mock.patch.object(clock, "_rules", return_value=None):
            self.assertIn("offset", self.refuses("bad_request", f"2027-01-07 09:00 {TOKYO}"))
            self.assertIn("offset", self.refuses("bad_request", "2027-01-07 09:00"))

    def test_a_time_that_is_past_by_more_than_a_minute_is_refused(self):
        self.assertEqual(self.read("2026-12-31 13:00", now=NOW + 60)[0], NOW)
        self.assertIn("past", self.refuses("past", "2026-12-31 13:00", now=NOW + 61))

    def test_a_time_more_than_a_year_ahead_is_refused(self):
        self.assertEqual(self.read("2027-12-31 13:00")[0], NOW + 365 * DAY)
        self.assertEqual(self.read("2028-01-01 13:00")[0], NOW + 366 * DAY)
        self.assertIn("a year", self.refuses("too_far", "2028-01-01 13:01"))

    def test_a_time_that_the_clocks_skip_is_refused(self):
        said = self.refuses("no_such_time", "2027-03-28 02:30")
        self.assertIn("02:30", said)
        self.assertIn(BERLIN, said)
        self.assertEqual(self.read("2027-03-28 03:00")[0], moment(2027, 3, 28, 1))
        self.assertEqual(self.read("2027-03-28 02:30 +01:00")[0], moment(2027, 3, 28, 1, 30))

    def test_of_a_time_that_comes_twice_both_are_named(self):
        said = self.refuses("twice", "2027-10-31 02:30")
        self.assertIn("Write 2027-10-31 02:30 +02:00 for the first or 2027-10-31 02:30 +01:00 for "
                      "the second.", said)
        self.assertEqual(self.read("2027-10-31 02:30 +02:00")[0], moment(2027, 10, 31, 0, 30))
        self.assertEqual(self.read("2027-10-31 02:30 +01:00")[0], moment(2027, 10, 31, 1, 30))

    def test_how_far_off_a_time_is(self):
        for seconds, says in ((-50, "now"), (0, "now"), (29, "now"), (31, "in 1 minute"),
                              (150, "in 3 minutes"), (3600, "in 1 hour"),
                              (3 * 3600 + 1200, "in 3 hours and 20 minutes"),
                              (DAY, "in 1 day"), (30 * DAY, "in 30 days"),
                              (6 * DAY + 19 * 3600 + 1700, "in 6 days and 19 hours")):
            with self.subTest(seconds=seconds):
                self.assertEqual(later.far(seconds), says)

    def test_a_time_is_said_with_its_zone(self):
        self.assertEqual(later.said(later.Time(moment(2027, 1, 7, 14), TOKYO), "acme"),
                         "Thursday 2027-01-07 23:00 Asia/Tokyo")
        self.assertEqual(later.said(later.Time(moment(2027, 1, 7, 14), "+05:30"), "acme"),
                         "Thursday 2027-01-07 19:30 +05:30")
        self.assertEqual(later.said(later.Time(moment(2027, 10, 31, 1, 30), BERLIN), "acme"),
                         "Sunday 2027-10-31 02:30 Europe/Berlin (+01:00)")


class Waits(WorkstreamsCase):
    """What waits, and what does not any more."""

    def setUp(self):
        super().setUp()
        self.later = self.store.later
        self.clock.now = NOW

    def give(self, at="2027-01-07 09:00", choice=ALONE, words=None, **more):
        """Hand a task over for a time, of which the agent says where it belongs. -> the task and
        what the answer says."""
        task = self.task(**more)
        told = self.later.hand_over("acme", task, words, at, "page")
        self.agent_says(task, choice)
        self.ask()
        return task, told

    def begins(self):
        return [one.task for one in self.agent.begin()]

    def test_a_task_is_given_out_at_its_time_and_not_before(self):
        task, told = self.give(words="Look again.")
        self.assertEqual(told, {
            "task": task, "turn": told["turn"], "at": moment(2027, 1, 7, 9), "zone": "UTC",
            "who": "you", "says": "Thursday 2027-01-07 09:00 UTC", "far": "in 6 days and 21 hours"})
        self.assertEqual((self.begins(), self.state(task)), ([], "working"))
        [waits] = self.autopilot.told("acme")["working"]
        self.assertEqual((waits["held"], waits["until"], waits["words"]),
                         ("you want it on Thursday 2027-01-07 09:00 UTC", told["at"],
                          "Look again."))
        self.clock.now = told["at"] - 1
        self.assertEqual(self.begins(), [])
        self.clock.now += 1
        self.assertEqual(self.begins(), [task])

    def test_the_others_go_on_meanwhile(self):
        self.give(choice=REPORT)
        self.clock.now += 1
        other, _ = self.given(self.there(1))
        self.assertEqual(self.begins(), [other])

    def test_where_it_belongs_is_asked_at_once(self):
        task, _ = self.give(choice=REPORT)
        self.assertEqual(self.place(task), (1, "agent"))

    def test_a_server_that_was_off_at_that_time_gives_it_out_when_it_begins(self):
        task, told = self.give()
        path = self.root / "server.db"
        self.store.close()
        self.clock.now = told["at"] + 40 * 3600
        self.store = Store(path, clock=self.clock)
        self.addCleanup(self.store.close)
        self.store.workstreams.serve(self.store.autopilot)
        self.store.autopilot.restart()
        begun = self.store.autopilot.begin("acme")
        self.assertEqual(begun.task, task)

    def test_the_list_has_what_waits_for_its_time_the_earliest_first(self):
        late, _ = self.give("2027-02-01 09:00")
        soon, told = self.give("2027-01-02 09:00")
        self.given(ALONE)
        self.assertEqual([one["task"] for one in self.later.told("acme")], [soon, late])
        self.assertEqual(self.later.told("acme")[0], told)
        self.assertEqual(self.later.told("globex"), [])
        self.clock.now = told["at"]
        self.assertEqual([one["task"] for one in self.later.told("acme")], [late])

    def test_another_time_takes_the_place_of_the_first(self):
        task, told = self.give()
        again = self.later.hand_over("acme", task, None, "2027-01-03 09:00", "command")
        self.assertEqual((again["turn"], again["at"]), (told["turn"], moment(2027, 1, 3, 9)))
        self.assertEqual(len(self.later.told("acme")), 1)
        self.clock.now = again["at"]
        self.assertEqual(self.begins(), [task])

    def test_a_task_that_waits_for_its_turn_can_be_put_off(self):
        task, turn = self.given(ALONE)
        self.assertEqual(self.later.hand_over("acme", task, None, "2027-01-03 09:00",
                                              "page")["turn"], turn)
        self.assertEqual(self.begins(), [])

    def test_an_answer_can_be_put_off_as_well(self):
        """It goes on in the chat that asked."""
        task, _ = self.given(REPORT)
        self.agent.will(task, {"outcome": "needs", "question": "Which one?"})
        [asked] = self.agent.work()
        self.autopilot.answer("acme", asked.turn, "The second.", "page")
        self.later.hand_over("acme", task, None, "2027-01-03 09:00", "page")
        self.assertEqual(self.begins(), [])
        self.clock.now = moment(2027, 1, 3, 9)
        [goes_on] = self.agent.begin()
        self.assertEqual((goes_on.task, goes_on.chat), (task, asked.chat))

    def test_what_is_at_work_or_not_to_be_handed_over_gets_no_time(self):
        running, _ = self.given(ALONE)
        self.agent.begin()
        waits, _ = self.give()
        closed = self.task()
        self.tasks.close("acme", closed, "done")
        for task, status, code in ((running, 409, "at_work"), (closed, 409, "closed"),
                                   (999, 404, "no_task")):
            with self.subTest(code=code):
                self.refuses(status, code, self.later.hand_over, "acme", task, None,
                             "2027-01-07 09:00", "page")
        self.refuses(409, "at_work", self.later.hand_over, "acme", waits, "And this.",
                     "2027-01-07 09:00", "page")
        self.refuses(400, "past", self.later.hand_over, "acme", self.task(), None,
                     "2026-12-01 09:00", "page")
        self.assertEqual([one["task"] for one in self.later.told("acme")], [waits])
        self.autopilot.set("acme", on=False)
        self.refuses(409, "off", self.later.hand_over, "acme", self.task(), None,
                     "2027-01-07 09:00", "page")

    def test_the_person_can_have_it_worked_now(self):
        task, told = self.give()
        self.assertEqual(self.later.now("acme", task, "command"), told["turn"])
        self.assertEqual((self.later.told("acme"), self.begins()), ([], [task]))
        self.refuses(409, "not_later", self.later.now, "acme", task, "command")
        self.refuses(404, "no_task", self.later.now, "acme", 999, "command")

    def test_every_other_way_to_take_a_task_back_ends_it_too(self):
        for take in (lambda task, turn: self.autopilot.stop("acme", turn, "page"),
                     lambda task, turn: self.tasks.mine("acme", task, "page"),
                     lambda task, turn: self.tasks.close("acme", task, "dismissed")):
            task, told = self.give()
            take(task, told["turn"])
            self.assertEqual(self.later.told("acme"), [])
            self.clock.now = told["at"] + 1
            self.assertEqual(self.begins(), [])
            self.clock.now = NOW

    def test_the_log_and_the_record_of_changes_say_so_without_a_word_of_the_task(self):
        task, _ = self.give("2027-01-07 09:00", text="The secret plan?")
        self.later.hand_over("acme", task, None, "2027-01-03 09:00", "page")
        self.later.now("acme", task, "command")
        self.assertCountEqual([line["says"] for line in self.autopilot.log("acme")
                               if line["task"] == task and line["what"] != "placed"], [
            "Handed over: you want it on Thursday 2027-01-07 09:00 UTC.",
            "Put off: you want it on Sunday 2027-01-03 09:00 UTC.",
            "Goes on: you said that it does not have to wait for its time."])
        self.assertEqual([(one["way"], one["what"], one["name"]) for one in
                          self.store.changes.listed("acme")
                          if one["what"] in ("task_handed", "task_put_off", "task_now")], [
            ("command", "task_now", str(task)), ("page", "task_put_off", str(task)),
            ("page", "task_handed", str(task))])


class LeftOver(WorkstreamsCase):
    """The time that an agent gives to what it leaves over."""

    def setUp(self):
        super().setUp()
        self.clock.now = NOW

    def left(self, *lines):
        """What is stored of these lines, or the code with which they are refused."""
        task, turn = self.given(ALONE)
        [begun] = self.agent.begin()
        body = {"outcome": "done", "what": "Looked at it.", "left": list(lines)}
        try:
            self.autopilot.outcome("acme", turn, body, self.root)
        except Refused as no:
            self.autopilot.stop("acme", turn, "page")
            return no.code
        finally:
            self.agent.end(begun)
        [came] = [one for one in self.autopilot.told("acme")["came"] if one["turn"] == turn]
        return came["left"]

    def test_a_line_can_have_a_time(self):
        self.assertEqual(self.left("The totals.", {"what": "Look whether Ben has answered.",
                                                   "at": f"2027-01-07 09:00 {BERLIN}"}),
                         ["The totals.", "Look whether Ben has answered. (Thursday 2027-01-07 "
                                         f"09:00 {BERLIN})"])
        self.assertEqual(self.left({"what": "The totals."}), ["The totals."])

    def test_a_time_that_cannot_be_taken_is_refused_whole(self):
        for line, code in (({"what": "Look.", "at": "2027-01-07 09:00"}, "no_zone"),
                           ({"what": "Look.", "at": "2026-12-01 09:00 UTC"}, "past"),
                           ({"what": "Look.", "at": "Thursday"}, "bad_request"),
                           ({"at": "2027-01-07 09:00 UTC"}, "bad_request"),
                           ({"what": "Look.", "when": "now"}, "bad_request"),
                           ({"what": "x" * (autopilot.MOST["left"] + 1)}, "too_long"),
                           (7, "bad_request")):
            with self.subTest(line=line):
                self.assertEqual(self.left("The totals.", line), code)

    def test_the_text_of_a_turn_says_how_a_time_is_written(self):
        self.assertIn("with its offset or its time zone", autopilot.ENDS)

    def test_the_text_of_a_turn_has_a_way_out_for_a_task_that_is_wholly_for_later(self):
        """Without it the agent asks the person to hand the task over again at that hour."""
        [rule] = [one for one in autopilot.RULES.split("\n") if one.startswith("6. ")]
        self.assertIn("say it with `left` and that time with `at`", rule)
        self.assertIn("is done as well once it stands in `left` with its `at`", autopilot.ENDS)


if __name__ == "__main__":
    unittest.main()
