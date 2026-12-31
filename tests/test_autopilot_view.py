"""What the person sees of a job's autopilot in one place (`jobos.server.autopilot_view`): what
stands under which heading, and what they can do about it. The page and the bot show that, and
decide none of it themselves.

The turns are those of `tests/autopilot_case.py`, in which no agent runs. The workstreams and what
is for a later time have records of their own. One test takes them as they are, and stand-ins say in
the others what those give.
"""

import json
import types
import unittest
from unittest import mock

from jobos.server import autopilot_view, clock, taking
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS, WORK, Agent
from tests.clock_case import NOBODYS_ZONE
from tests.taking_case import TO_DO, TakingCase
from tests.test_page_changes import PageCase
from tests.test_usage_server import lie, line

QUESTION = {"outcome": "needs", "question": "Which of the two sheets?", "hangs": "Where they go."}
STEP = {**QUESTION, "step": "Mail the sheet to Ben."}
NOT_MINE = {"outcome": "not_mine", "reason": "Somebody has to carry it."}
REPLY = {"outcome": "draft", "reply": {"text": "They are in."}}
DAY = 24 * HOUR


class ViewCase(TakingCase):
    def seen(self, job="acme"):
        return autopilot_view.seen(self.store, job)

    def of(self, key, *names, job="acme"):
        """These values of each entry under a heading, or the one value."""
        found = [tuple(one[name] for name in names) for one in self.seen(job)[key]]
        return [one[0] for one in found] if len(names) == 1 else found

    def one(self, key):
        [found] = self.seen()[key]
        return found

    def comes(self, outcome, words=None, **more):
        """A task that was handed over and of which this came. -> its number and that of the
        turn."""
        task = self.looked(agent="no")
        turn = self.autopilot.hand_over("acme", task, words, "page")
        self.agent.will(task, outcome)
        self.agent.begin()
        self.ends(task, **more)
        return task, turn


class HowItStands(ViewCase):
    def says(self, job="acme"):
        found = self.seen(job)
        return [(one["says"], one["at"]) for one in found["how"]], [
            one["command"] for one in found["change"]]

    def test_of_a_job_that_has_it_off_it_says_that_alone(self):
        self.assertEqual(self.says("globex"), (
            [("The autopilot of globex is off.", None)], ["jobos server autopilot globex"]))
        self.assertIs(self.seen("globex")["on"], False)

    def test_it_says_which_way_and_how_many_of_today(self):
        for _ in range(2):
            self.looked()
        self.runs()
        self.assertEqual(self.says(), ([
            ("The autopilot of acme is on.", None),
            ("Your agent takes by itself what is work for it, and works the tasks that you hand to "
             "it.", None),
            ("By itself it takes 50 a day at the most, and has taken 2 today.", None)], [
            "jobos server autopilot acme takes handed-over",
            "jobos server autopilot acme --a-day 5", "jobos server autopilot acme off"]))
        self.taking.set("acme", "handed-over")
        self.assertEqual(self.says(), ([
            ("The autopilot of acme is on.", None),
            ("Your agent works the tasks that you hand to it.", None)], [
            "jobos server autopilot acme takes by-itself", "jobos server autopilot acme off"]))

    def test_it_says_where_no_agent_looks_because_nothing_is_taken_then(self):
        alone = [("No agent looks at what colleagues ask just now, and without a look nothing is "
                  "taken.", None)]
        self.clock.now += HOUR
        self.next()
        self.clock.now += self.looks.numbers.asked
        self.assertEqual(self.says()[0][3:], [])
        self.clock.now += 1
        self.assertEqual(self.says()[0][3:], alone)
        self.next()
        self.assertEqual(self.says()[0][3:], [])
        self.store.job_settings.change("acme", {"looks": 0}, "command")
        self.assertEqual(self.says()[0][3:], alone)
        self.taking.set("acme", "handed-over")
        self.assertEqual(self.says()[0][2:], [])

    def test_where_no_agent_ever_looked_it_says_the_same(self):
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.root))
        self.taking.set("globex", "by-itself")
        self.assertIn("No agent looks at what colleagues ask just now",
                      self.says("globex")[0][3][0])

    def test_it_says_why_nothing_begins_as_long_as_that_is_so(self):
        self.next()
        self.autopilot.rest("acme", "no_agent")
        self.assertEqual(self.says()[0][3:], [
            ("Nothing begins just now: no agent has this job.", None)])
        self.autopilot.rest("acme", "no_credit")
        until = self.clock.now + HOUR
        self.assertEqual(self.says()[0][3:], [
            ("Nothing begins just now: the plan or the credit of your agent's model is used up.",
             None), ("JobOS tries again at {at}.", until)])
        self.clock.now = until
        self.next()
        self.assertEqual(self.says()[0][3:], [])
        self.assertIsNone(self.autopilot.told("acme")["rests"])


class NeedsYou(ViewCase):
    def test_a_question_can_be_answered(self):
        task, turn = self.comes(STEP)
        [found] = self.seen()["needs"]
        self.assertEqual((found["task"], found["turn"], found["can"], found["step"], found["asks"]),
                         (task, turn, ["answer"], STEP["step"], WORK))
        self.assertEqual(found["says"], "Your agent asks you something ({at}).")

    def test_what_came_back_undone_can_be_handed_over_again_or_closed(self):
        self.comes(NOT_MINE)
        self.assertEqual(self.of("needs", "how", "can"), [("not_mine", ["work", "done"])])

    def test_while_it_is_off_nothing_is_offered_that_would_be_refused(self):
        self.comes(NOT_MINE)
        self.comes(QUESTION)
        self.autopilot.set("acme", on=False)
        self.assertEqual(self.of("needs", "how", "can"), [("needs", []), ("not_mine", ["done"])])

    def test_a_reply_that_the_agent_wrote_stands_there_until_it_is_sent(self):
        task, turn = self.comes(REPLY)
        [found] = self.seen()["needs"]
        self.assertEqual((found["task"], found["turn"], found["can"]),
                         (task, turn, ["reply", "done"]))
        self.assertEqual(found["details"], [{"about": "The reply", "words": ["They are in."]}])
        self.assertEqual(self.seen()["today"], [])
        self.tasks.close("acme", task, "done", way="page")
        self.assertEqual((self.seen()["needs"], self.of("today", "turn")), ([], [turn]))

    def test_of_two_replies_one_after_the_other_the_last_one_stands_there(self):
        task, _ = self.comes(REPLY)
        turn = self.autopilot.hand_over("acme", task, "Shorter.", "page")
        self.agent.will(task, {**REPLY, "reply": {"text": "In."}})
        self.agent.work()
        [found] = self.seen()["needs"]
        self.assertEqual((found["turn"], found["details"][-1]["words"]), (turn, ["In."]))

    def test_replies_to_choose_from_stand_there_with_what_else_was_done(self):
        self.comes({**DONE, "reply": {"choices": [
            {"label": "Short", "text": "It is in."},
            {"label": "Long", "text": "All of it is in."}]}})
        [found] = self.seen()["needs"]
        self.assertEqual([(one["about"], one["words"]) for one in found["details"]], [
            ("It did", [DONE["what"]]),
            ("The replies, to choose from", ["It is in.", "All of it is in."])])

    def test_a_reply_of_a_look_is_none_of_it(self):
        self.looked(outcome="reply")
        self.assertEqual(self.tasks.tasks("acme", "ready")[0]["state"], "ready")
        self.assertEqual(self.seen()["needs"], [])

    def test_the_questions_come_first_because_the_agent_stands_still(self):
        order = [self.comes(outcome)[0] for outcome in (NOT_MINE, REPLY, QUESTION, STEP)]
        self.assertEqual(self.of("needs", "task"), [order[2], order[3], order[1], order[0]])

    def test_the_row_of_the_page_counts_what_only_this_view_shows(self):
        """A reply is counted there under Tasks."""
        self.assertEqual(self.autopilot.needs("acme"), 0)
        for outcome, count in ((REPLY, 0), (QUESTION, 1), (NOT_MINE, 2)):
            self.comes(outcome)
            self.assertEqual(self.autopilot.needs("acme"), count)
        self.assertEqual(self.autopilot.needs("globex"), 0)


class AtWork(ViewCase):
    def test_what_runs_can_be_stopped_and_what_waits_stands_elsewhere(self):
        chat = self.chat()
        first, second = (self.looked(agent="no", chat=chat) for _ in range(2))
        for task in (first, second):
            self.autopilot.hand_over("acme", task, None, "page")
        self.autopilot.set("acme", on=True)
        self.agent.begin()
        self.assertEqual(self.of("working", "task", "can", "says"), [
            (task, ["stop"], "Your agent has it since {at}.") for task in (first, second)])
        self.assertEqual(self.seen()["waits"], [])

    def test_what_waits_has_its_order_and_what_can_be_done(self):
        handed = self.looked(agent="no")
        self.autopilot.hand_over("acme", handed, None, "page")
        urgent = self.looked(urgency="urgent")
        self.assertEqual(self.of("waits", "task", "can"), [
            (urgent, ["first", "keep", "rank"]), (handed, ["first", "keep", "rank"])])
        self.taking.first("acme", handed, "page")
        self.assertEqual(self.of("waits", "task", "can"), [
            (handed, ["keep", "rank"]), (urgent, ["first", "keep", "rank"])])
        self.later(1)
        self.taking.first("acme", urgent, "page")
        self.assertEqual(self.of("waits", "task", "can"), [
            (urgent, ["keep", "rank"]), (handed, ["first", "keep", "rank"])],
            "one that was first before can be put there again")
        self.assertEqual(self.seen()["working"], [])

    def test_while_it_is_off_a_turn_that_waits_can_be_taken_away_alone(self):
        self.autopilot.hand_over("acme", self.looked(agent="no"), None, "page")
        self.looked()
        self.autopilot.set("acme", on=False)
        self.assertEqual(self.of("waits", "can"), [["keep"]])


class ForALaterTime(ViewCase):
    """What `jobos.server.later` and `jobos.server.workstreams` give, where a server has them."""

    STREAMS = [
        {"id": 1, "title": "The returns", "covers": "Sheets of the north.", "state": "open",
         "tasks": [9, 8, 7, 5, 4, 2], "called": "JobOS acme, workstream 1, 2026-03-14 10:30:00"},
        {"id": 2, "title": "The move", "covers": "", "state": "finished", "tasks": [3],
         "called": "JobOS acme, workstream 2, 2026-03-13 10:30:00"},
        {"id": 3, "title": "", "covers": "", "state": "open", "tasks": [1], "called": ""},
        {"id": 4, "title": "The labels", "covers": "", "state": "open", "tasks": [], "called": ""}]

    def test_the_records_give_a_task_its_time_and_its_workstream(self):
        self.assertEqual((self.seen()["later"], self.seen()["workstreams"]), ([], []))
        task = self.looked(agent="no")
        self.store.workstreams.move("acme", task, "The returns", "page", new=True)
        told = self.store.later.hand_over("acme", task, None, "2026-12-28 09:00", "page")
        self.assertEqual(self.of("later", "task", "says", "can"), [
            (task, f"It begins Monday 2026-12-28 09:00 UTC, {told['far']}.", ["keep"])])
        self.assertEqual(self.seen()["workstreams"], [
            {"title": "The returns", "covers": "", "tasks": [task], "more": 0, "chat": ""}])
        self.assertEqual(self.of("waits", "task"), [])

    def test_what_is_for_a_later_time_stands_under_a_heading_of_its_own(self):
        first, second, third = (self.looked(agent="no") for _ in range(3))
        turns = [self.autopilot.hand_over("acme", task, None, "page")
                 for task in (first, second, third)]
        self.store.later = types.SimpleNamespace(told=lambda job: [
            {"task": third, "turn": turns[2], "at": self.clock.now + HOUR, "zone": "UTC",
             "who": "you", "says": "Saturday 2026-03-14 11:30 UTC", "far": "in 1 hour"},
            {"task": first, "turn": turns[0], "at": self.clock.now + DAY, "zone": "UTC",
             "who": "you", "says": "Sunday 2026-03-15 10:30 UTC", "far": "in 1 day"},
            {"task": 77, "turn": 77, "at": self.clock.now, "zone": "UTC", "who": "you",
             "says": "Saturday 2026-03-14 10:30 UTC", "far": "now"}])
        self.addCleanup(delattr, self.store, "later")
        self.assertEqual(self.of("waits", "task"), [second])
        self.assertEqual(self.of("later", "task", "says", "at", "can"), [
            (third, "It begins Saturday 2026-03-14 11:30 UTC, in 1 hour.", None, ["keep"]),
            (first, "It begins Sunday 2026-03-15 10:30 UTC, in 1 day.", None, ["keep"])])
        self.assertEqual(self.of("later", "asks"), [WORK, WORK])

    def test_the_open_workstreams_have_their_newest_tasks(self):
        self.store.workstreams = types.SimpleNamespace(told=lambda job: self.STREAMS)
        self.addCleanup(delattr, self.store, "workstreams")
        self.assertEqual(self.seen()["workstreams"], [
            {"title": "The returns", "covers": "Sheets of the north.", "tasks": [9, 8, 7, 5, 4],
             "more": 1, "chat": self.STREAMS[0]["called"]},
            {"title": "The labels", "covers": "", "tasks": [], "more": 0, "chat": ""}])


class Today(ViewCase):
    def used(self, one, tokens, **more):
        """The agent of a turn asks its model something."""
        self.clock.now += 1
        wrote = line(**{"at": self.clock.now, "chat": self.agent.session(one), "new": tokens,
                        "written": 0, "cached": 7, "output": 5, **more})
        lie(self.root, json.dumps(wrote).encode(), wrote["id"])
        self.assertEqual(self.store.usage.take(self.root), 0)

    def test_what_is_over_since_midnight_by_the_jobs_clock_stands_there_the_newest_first(self):
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        by = clock.of(self.store, "acme")
        if not by.known:
            self.skipTest("this computer knows no time zones")
        midnight = by.day(by.date(self.clock.now))[1]
        self.later(midnight - 60 - self.clock.now)
        self.comes(DONE)
        self.assertLess(self.clock.now, midnight)
        self.later(midnight - self.clock.now)
        first, _ = self.comes(DONE)
        second, _ = self.comes(DONE)
        self.assertEqual(self.of("today", "task"), [second, first])
        self.assertEqual(len(self.autopilot.told("acme")["came"]), 3)

    def test_there_are_more_than_ten_where_the_day_had_more(self):
        for _ in range(12):
            self.comes(DONE)
        self.assertEqual(len(self.seen()["today"]), 12)
        self.assertEqual(len(self.autopilot.told("acme")["came"]), 10)

    def test_what_is_done_can_be_opened_again_and_the_older_turn_of_a_task_not(self):
        task, first = self.comes(DONE)
        self.assertEqual(self.of("today", "turn", "can"), [(first, ["open"])])
        self.tasks.mine("acme", task, "page")
        self.assertEqual(self.of("today", "turn", "can"), [(first, [])])
        second = self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.of("today", "turn", "can"), [(first, [])])
        self.agent.work()
        self.assertEqual(self.of("today", "turn", "can"), [(second, ["open"]), (first, [])])
        self.tasks.mine("acme", task, "page")
        self.tasks.close("acme", task, "done", way="page")
        self.assertEqual(self.of("today", "turn", "can"), [(second, ["open"]), (first, [])])

    def test_a_task_that_the_agent_did_not_do_is_not_opened_again_here(self):
        """The person stopped it, and closed the task themselves."""
        task = self.looked(agent="no")
        turn = self.autopilot.hand_over("acme", task, None, "page")
        self.autopilot.stop("acme", turn, "page")
        self.tasks.close("acme", task, "done", way="page")
        self.assertEqual(self.of("today", "turn", "how", "can"), [(turn, "stopped", [])])

    def test_each_task_says_what_it_took_today_once_and_all_of_them_together(self):
        self.assertEqual(self.seen()["took"], "")
        task = self.looked(agent="no")
        self.autopilot.hand_over("acme", task, None, "page")
        self.agent.will(task, QUESTION)
        [one] = self.agent.begin()
        self.used(one, 1200)
        self.ends(task)
        self.autopilot.answer("acme", one.turn, "The north one.", "page")
        self.agent.will(task, DONE)
        [two] = self.agent.begin()
        self.used(two, 40000)
        self.ends(task)
        self.tasks.mine("acme", task, "page")
        third = self.autopilot.hand_over("acme", task, None, "page")
        self.agent.begin()
        self.ends(task)
        other, _ = self.comes(NOT_MINE)
        took = "It took {} tokens of new input and output today."
        self.assertEqual(self.of("today", "turn", "took"), [
            (third, took.format("41,210")), (two.turn, "")])
        self.assertEqual(self.of("needs", "task", "took"), [(other, "")])
        self.assertEqual(self.seen()["took"], took.format("41,210"))

    def test_a_task_that_was_done_and_asks_now_says_it_where_it_needs_them(self):
        task, _ = self.comes(DONE)
        self.used(self.agent.begun[-1], 1000)
        self.tasks.mine("acme", task, "page")
        self.autopilot.hand_over("acme", task, None, "page")
        self.agent.will(task, QUESTION)
        self.agent.work()
        took = "It took 1,005 tokens of new input and output today."
        self.assertEqual((self.of("needs", "took"), self.of("today", "took")), ([took], [""]))

    def test_a_count_that_is_too_low_says_so(self):
        task = self.looked(agent="no")
        self.autopilot.hand_over("acme", task, None, "page")
        [one] = self.agent.begin()
        self.used(one, 1, output=None)
        self.ends(task)
        self.assertEqual(self.of("today", "took"),
                         ["It took 1+ tokens of new input and output today."])

    def test_what_was_taken_yesterday_is_not_counted(self):
        task, _ = self.comes(QUESTION)
        self.used(self.agent.begun[-1], 1000)
        self.clock.now += DAY
        self.autopilot.answer("acme", 1, "The north one.", "page")
        self.agent.will(task, DONE)
        self.agent.work()
        self.assertEqual(self.of("today", "took"), [""])


class TheLog(ViewCase):
    def test_it_has_the_newest_lines_first(self):
        for _ in range(20):
            self.comes(DONE)
        lines = self.seen()["log"]
        self.assertEqual(len(lines), autopilot_view.LINES)
        self.assertEqual([line["id"] for line in lines],
                         [line["id"] for line in self.autopilot.log("acme", 30)])
        self.assertEqual(lines[0]["says"], "Came back: it is done.")


class NotForTheAgent(ViewCase):
    """The person takes a task away that waits."""

    def test_what_would_be_taken_by_itself_is_not(self):
        task = self.looked()
        self.taking.keep("acme", task, "page")
        self.assertEqual((self.seen()["waits"], self.runs(), self.state(task)), ([], [], "yours"))
        self.assertEqual(taking.standing(self.taking.of(task), 0), "kept")
        self.assertEqual(self.log_of(task)[-1], "Left to you: you said that it is not for your "
                                                "agent.")
        [change] = self.store.changes.listed("acme", 1)
        self.assertEqual((change["way"], change["what"], change["name"]),
                         ("page", "turn_stopped", str(task)))

    def test_it_stays_so_until_the_person_hands_it_over(self):
        task = self.looked()
        self.taking.keep("acme", task, "bot")
        self.later(DAY)
        self.assertEqual(self.runs(), [])
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.runs(), [task])

    def test_a_turn_that_waits_begins_no_more_and_one_that_has_begun_is_stopped(self):
        task = self.looked(agent="no")
        for begin in (lambda: None, self.agent.begin):
            turn = self.autopilot.hand_over("acme", task, None, "page")
            begin()
            self.taking.keep("acme", task, "page")
            self.assertEqual((self.turn(turn)["how"], self.state(task)), ("stopped", "yours"))
        self.assertEqual(self.log_of(task)[-1], "Stopped: you stopped it.")

    def test_a_turn_of_which_nobody_heard_again_is_stopped_as_well(self):
        task = self.looked(agent="no")
        turn = self.autopilot.hand_over("acme", task, None, "page")
        self.agent.begin()
        self.autopilot.restart()
        self.clock.now += 2 * HOUR
        self.autopilot.give_up()
        self.assertEqual(self.of("needs", "task"), [task])
        self.taking.keep("acme", task, "command")
        self.assertEqual((self.turn(turn)["how"], self.seen()["needs"]), ("stopped", []))

    def test_what_the_agent_asked_needs_no_answer_any_more(self):
        for outcome in (QUESTION, NOT_MINE):
            task, turn = self.comes(outcome)
            self.taking.keep("acme", task, "command")
            self.assertEqual((self.seen()["needs"], self.state(task)), ([], "yours"))
            self.refuses(409, "no_question", self.autopilot.answer, "acme", turn, "The north one.",
                         "page")
            self.assertEqual(self.log_of(task)[-1], "Left to you: you said that it is not for "
                                                    "your agent.")

    def test_a_second_time_changes_nothing(self):
        task = self.looked()
        self.taking.keep("acme", task, "page")
        before = self.kept(), self.rows()
        self.taking.keep("acme", task, "page")
        self.assertEqual((self.kept(), self.rows()), before)

    def test_while_it_is_off_a_turn_that_waits_is_taken_away_as_well(self):
        task = self.looked(agent="no")
        turn = self.autopilot.hand_over("acme", task, None, "page")
        self.autopilot.set("acme", on=False)
        self.taking.keep("acme", task, "page")
        self.assertEqual(self.turn(turn)["how"], "stopped")

    def test_a_task_that_is_part_of_another_one_is_taken_away_as_that_one(self):
        chat = self.chat()
        first = self.looked(chat=chat)
        second = self.asks(chat=chat)
        self.tasks.same("acme", second, first)
        self.taking.keep("acme", second, "page")
        self.assertEqual(self.seen()["waits"], [])

    def test_what_is_no_task_of_the_job_or_closed_is_refused(self):
        task = self.looked()
        self.refuses(404, "no_task", self.taking.keep, "acme", 99, "page")
        self.refuses(404, "no_task", self.taking.keep, "globex", task, "page")
        self.tasks.close("acme", task, "done")
        self.refuses(409, "closed", self.taking.keep, "acme", task, "page")

    def test_what_there_is_to_do_stays_on_the_list_of_the_person(self):
        task = self.looked()
        self.taking.keep("acme", task, "page")
        self.assertEqual(self.tasks.task("acme", task)["to_do"], TO_DO)


PILOT = "/v1/owner/jobs/acme/autopilot"


class AtTheListener(PageCase):
    def setUp(self):
        super().setUp()
        self.autopilot = self.store.autopilot
        self.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.root))

    def by(self, key, method, what, body=None):
        """What the page is answered that has this key."""
        return self.ask(method, f"{PILOT}/{what}", body, token=key, headers=self.own)

    def test_the_page_is_given_what_the_view_shows_also_where_it_only_reads(self):
        self.autopilot.hand_over("acme", self.task, None, "page")
        for key in (self.key, self.looking()):
            status, answer = self.by(key, "GET", "view")
            self.assertEqual((status, answer), (200, autopilot_view.seen(self.store, "acme")))
        self.assertEqual([one["task"] for one in answer["waits"]], [self.task])

    def test_the_page_changes_the_place_of_a_task_and_takes_it_away(self):
        with mock.patch.object(self.service, "waking") as waking:
            status, answer = self.by(self.key, "POST", "first", {"task": self.task})
            self.assertEqual((status, answer["turn"]["task"]), (200, self.task))
            self.assertEqual(self.by(self.key, "POST", "rank",
                                     {"task": self.task, "urgency": "urgent"}), (200, {
                "task": self.task, "urgency": "urgent", "size": "medium"}))
            self.assertEqual(self.by(self.key, "POST", "keep", {"task": self.task}),
                             (200, {"task": self.task}))
            self.assertEqual(waking.wake.call_count, 3)
        self.assertEqual(self.store.taking.line("acme", self.clock.now), [])
        self.assertEqual([(line["way"], line["what"]) for line in
                          self.store.changes.listed("acme", 4)], [
            ("page", "turn_stopped"), ("page", "task_ranked"), ("page", "task_first"),
            ("page", "task_handed")])

    def test_a_key_that_only_reads_does_none_of_it(self):
        self.autopilot.hand_over("acme", self.task, None, "page")
        key, before = self.looking(), self.by(self.key, "GET", "view")
        for what in ("first", "rank", "keep"):
            with self.subTest(what):
                status, answer = self.by(key, "POST", what, {"task": self.task})
                self.assertEqual((status, answer["error"]), (403, "read_only"))
        self.assertEqual(self.by(self.key, "GET", "view"), before)

    def test_what_names_no_task_is_refused(self):
        for body in ({}, {"task": "1"}, {"task": True}):
            self.assertEqual(self.by(self.key, "POST", "keep", body)[0], 400)
        self.assertEqual(self.by(self.key, "POST", "keep", {"task": 99})[0], 404)
        self.assertEqual(self.by(self.key, "POST", "keep", {"task": self.task, "way": "bot"})[0],
                         403)

    def test_with_the_tasks_the_page_learns_whether_it_is_on_and_how_many_need_the_person(self):
        def told(query=""):
            return self.ask("GET", f"/v1/owner/jobs/acme/tasks{query}")[1].get("autopilot")
        self.assertEqual(told(), {"needs": 0})
        agent = Agent(self.store, self.root)
        self.autopilot.hand_over("acme", self.task, None, "page")
        agent.will(self.task, QUESTION)
        agent.work()
        self.assertEqual((told(), told("?as=chat")), ({"needs": 1}, None))
        self.autopilot.set("acme", on=False)
        self.assertIsNone(told())


if __name__ == "__main__":
    unittest.main()
