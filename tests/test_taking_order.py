"""In which order the agent is given what waits for it (`jobos.server.taking`): by what a look says
of each task, by how long it waits, and by what the person sets."""

import unittest
from types import SimpleNamespace
from unittest import mock

from jobos.server import autopilot, autopilot_api, tasks
from jobos.server.autopilot import AT_ONCE, NotYet
from jobos.server.refused import Refused
from tests.autopilot_case import DONE, HOUR, WORK
from tests.looks_case import DAY
from tests.taking_case import TO_DO, WHY, TakingCase
from tests.test_server_tasks import said

BY = ("2026-12-24", "2026-12-28")
"""Two days, the first of which is that of the tests."""


class OrderCase(TakingCase):
    def order(self):
        """The tasks that wait, in their order, as the person is shown them."""
        return [one["task"] for one in self.taking.told("acme")["waits"]]

    def begins(self):
        """Have the agent work all that waits, one after the other. -> the tasks, in the order in
        which their turns began."""
        found = []
        with mock.patch.object(autopilot, "AT_ONCE", 1):
            while begun := self.runs():
                found += begun
                self.ends(*begun)
        return found

    def handed(self, **said):
        """A task that is handed over, of which a look has said this, but not that an agent can do
        it."""
        task = self.looked(agent="no", **said)
        self.autopilot.hand_over("acme", task, None, "page")
        return task


class ByWhatIsSaid(OrderCase):
    INTO_ORDER = ({"urgency": "urgent", "size": "large"},
                  {"urgency": "high", "by": BY[0], "size": "large"},
                  {"urgency": "high", "by": BY[1]},
                  {"urgency": "high", "size": "small"},
                  {"urgency": "high", "size": None},
                  {"urgency": "high", "size": "large"},
                  {"urgency": "normal", "by": BY[1], "size": "large"},
                  {"urgency": None, "size": "small"},
                  {"urgency": "normal", "size": "medium"},
                  {"urgency": None, "size": None},
                  {"urgency": "low", "by": BY[0], "size": "small"})
    """What a look says of tasks that came one shortly after the other, in the order in which they
    are worked. Without a word a task is normal and of a medium size."""

    def into_order(self, make):
        tasks = {}
        for at in (7, 2, 10, 0, 5, 8, 3, 1, 6, 9, 4):
            tasks[at] = make(**self.INTO_ORDER[at])
        expected = [tasks[at] for at in range(len(tasks))]
        self.assertEqual(self.order(), expected)
        self.assertEqual(self.begins(), expected)

    def test_what_is_taken_goes_by_how_urgent_it_is_by_its_day_and_by_its_size(self):
        self.into_order(self.looked)

    def test_what_was_handed_over_goes_by_the_same(self):
        self.into_order(self.handed)

    def test_what_was_handed_over_and_what_is_taken_stand_in_one_line(self):
        low, normal = self.handed(urgency="low"), self.handed(urgency="normal")
        high, urgent = self.looked(urgency="high"), self.looked(urgency="urgent")
        self.assertEqual(self.order(), [urgent, high, normal, low])
        self.assertEqual(self.begins(), [urgent, high, normal, low])

    def test_the_longer_wait_goes_before_the_smaller_size(self):
        """Of those that came within the same hour the smaller one goes first: nobody waits long
        for it."""
        first = self.looked(size="large")       # at 13:46
        self.later(HOUR / 6)
        second = self.looked(size="small")
        self.assertEqual(self.order(), [second, first])
        self.later(HOUR / 6)
        third = self.looked(size="small")       # at 14:06
        self.later(5 * HOUR)            # so that each of them has risen its step
        self.assertEqual(self.order(), [second, first, third])

    def test_of_two_alike_the_one_that_waits_longer_goes_first(self):
        """Which is not always the one that was asked for first."""
        first, second = self.task(), self.task()
        self.autopilot.hand_over("acme", second, None, "page")
        self.later(1)
        self.autopilot.hand_over("acme", first, None, "page")
        self.assertEqual(self.order(), [second, first])

    def test_an_urgent_one_takes_the_next_place_and_nothing_is_stopped_for_it(self):
        busy = [self.hand()[0] for _ in range(AT_ONCE + 1)]
        self.runs()
        urgent = self.looked(urgency="urgent")
        self.assertEqual(self.runs(), [])
        self.assertEqual([self.state(task) for task in busy], ["working"] * (AT_ONCE + 1))
        self.assertEqual(self.turn(self.agent.begun[0].turn)["state"], "running")
        self.ends(busy[1])
        self.assertEqual(self.runs(), [urgent])

    def test_the_most_urgent_of_all_jobs_is_taken(self):
        """Which of the jobs begins next is by how long its turns have waited."""
        self.autopilot.set("globex", on=True, instructions="Notes.", folder=str(self.folder))
        for _ in range(AT_ONCE):
            self.autopilot.hand_over("globex", self.task(job="globex"), None, "page")
        normal, urgent = self.looked(), self.looked(urgency="urgent")
        self.taking.take()
        self.assertEqual((self.state(normal), self.state(urgent)), ("yours", "working"))

    def test_the_line_has_what_the_person_is_shown_of_each(self):
        one = self.looked(urgency="high", size="small", by=BY[1], to_do=TO_DO)
        other = self.handed()
        first, second = self.taking.told("acme")["waits"]
        self.assertEqual(first, {
            "task": one, "turn": None, "from": "Ben Sample", "where": "Ben Sample", "asks": WORK,
            "says": "It waits since {at}, and your agent takes it by itself.",
            "at": self.clock.now, "urgency": "high", "size": "small", "by": BY[1], "own": False,
            "first": False, "held": "", "until": None})
        self.assertEqual((second["task"], second["turn"], second["urgency"], second["size"]),
                         (other, self.shown("working")[0], "normal", "medium"))
        until = self.clock.now + DAY
        self.autopilot.chat_of = lambda pilot, db, job, number: NotYet("it is for Friday", until)
        self.runs()
        [_, second] = self.taking.told("acme")["waits"]
        self.assertEqual((second["says"], second["at"], second["held"], second["until"]),
                         ("It waits since {at}: it is for Friday.", self.clock.now,
                          "it is for Friday", until))

    def test_what_the_log_says_of_one_that_is_taken_has_its_place_in_it(self):
        for said, why in (({}, "priority normal, size medium"),
                          ({"urgency": "urgent", "size": "small"}, "priority urgent, size small"),
                          ({"urgency": "high", "by": BY[1]},
                           "priority high, size medium, by 2026-12-28")):
            with self.subTest(why=why):
                task = self.looked(**said)
                self.runs()
                self.assertEqual(self.log_of(task)[0],
                                 f"Handed over: an agent can do it without you ({why}).")
                self.ends(task)


class TheHour(OrderCase):
    def urgencies(self):
        return {one["task"]: one["urgency"] for one in self.taking.told("acme")["waits"]}

    def test_who_waits_for_an_hour_rises_one_step_and_no_further(self):
        for make in (self.looked, self.handed):
            with self.subTest(make.__name__):
                tasks = [make(urgency=word) for word in ("urgent", "high", "normal", "low")]
                with mock.patch.object(autopilot, "AT_ONCE", 0):        # there is no place
                    self.later(HOUR - 1)
                    self.runs()
                    self.assertEqual([*self.urgencies().values()],
                                     ["urgent", "high", "normal", "low"])
                    for _ in range(3):
                        self.later(1 if self.urgencies()[tasks[-1]] == "low" else 10 * HOUR)
                        self.runs()
                        self.assertEqual({task: self.urgencies()[task] for task in tasks}, dict(
                            zip(tasks, ("urgent", "high", "high", "normal"))))
                for task in tasks:
                    self.tasks.close("acme", task, "done", way="page")

    def test_the_step_gives_it_another_place(self):
        low = self.handed(urgency="low")
        self.later(HOUR - 1)
        normal = self.handed()
        self.assertEqual(self.order(), [normal, low])
        self.later(1)
        self.assertEqual(self.order(), [low, normal])

    def test_one_that_could_not_be_given_out_does_not_rise(self):
        """It is for Thursday, or its chat is in use: nobody passed it over."""
        task = self.handed(urgency="low")
        self.autopilot.chat_of = lambda pilot, db, job, number: NotYet("it is for Thursday")
        self.runs()
        self.later(2 * HOUR)
        self.runs()
        self.assertEqual(self.urgencies(), {task: "low"})

    def test_what_the_person_has_set_does_not_rise(self):
        task = self.handed(urgency="high")
        self.taking.rank("acme", task, "page", urgency="low")
        self.later(2 * HOUR)
        self.assertEqual(self.urgencies(), {task: "low"})


class WhatHasWaited(OrderCase):
    NEEDS = {"outcome": "needs", "question": "Which sheet do you mean?"}

    def test_after_an_answer_a_task_stands_where_it_stood(self):
        """Whoever asked for it has waited since it was handed over, and not since the answer. That
        it was with the agent and with the person makes it no more urgent."""
        for is_first in (False, True):
            with self.subTest(is_first=is_first):
                task = self.handed()
                if is_first:
                    self.taking.first("acme", task, "page")
                self.agent.will(task, self.NEEDS)
                self.runs()
                self.ends(task)
                self.later(2 * HOUR)
                other = self.handed(urgency="high" if is_first else "normal", size="small")
                self.later(HOUR / 2)
                [asked] = self.shown("needs")
                self.autopilot.answer("acme", asked, "That of Ada.", "page")
                first, second = self.taking.told("acme")["waits"]
                self.assertEqual((first["task"], first["urgency"], first["first"]),
                                 (task, "normal", is_first))
                self.assertEqual(second["task"], other)
                self.agent.will(task, DONE)
                self.assertEqual(self.begins(), [task, other])

    def test_what_was_held_back_until_a_time_waits_from_then_on(self):
        """They want it on Thursday at two. It is no older than the others then, and nobody has
        passed it over."""
        task, two = self.handed(size="small"), self.clock.now + 2 * HOUR
        self.autopilot.chat_of = lambda *given: NotYet("it is for two", two) \
            if given[-1] == task and self.clock.now < two else autopilot.own_chat(*given)
        self.assertEqual(self.runs(), [])
        self.later(HOUR)
        busy = [self.handed(urgency="urgent") for _ in range(AT_ONCE)]
        self.assertEqual(self.runs(), busy)
        other = self.handed()
        self.assertEqual([(one["task"], one["held"]) for one in self.taking.told("acme")["waits"]],
                         [(other, ""), (task, "it is for two")])
        for later, held, rises in ((HOUR - 1, "it is for two", False), (1, "", False),
                                   (HOUR - 1, "", False), (1, "", True)):
            self.later(later)
            [one] = [one for one in self.taking.told("acme")["waits"] if one["task"] == task]
            self.assertEqual((one["held"], one["urgency"]), (held, "high" if rises else "normal"))

    def test_what_hermes_refused_for_a_while_has_waited_since_it_was_handed_over(self):
        """The person had its chat open. Whoever asked for it knows nothing of that."""
        first = self.handed()
        self.runs()
        self.later(2 * HOUR)
        self.autopilot.refused("acme", self.agent.begun[0].turn, "its chat is open")
        self.later(60)
        second = self.handed(size="small")
        self.assertEqual([(one["task"], one["held"]) for one in self.taking.told("acme")["waits"]],
                         [(first, "its chat is open"), (second, "")])

    def test_what_is_held_back_no_longer_has_its_place_before_what_is_taken(self):
        until = self.clock.now + 60
        waits = [self.handed(urgency="high") for _ in range(AT_ONCE)]
        self.autopilot.chat_of = lambda pilot, db, job, number: NotYet("its chat is open", until)
        self.runs()
        self.later(60)
        task = self.looked()
        self.taking.take()
        self.assertEqual((self.order(), self.state(task)), ([*waits, task], "yours"))


class OfAllJobs(OrderCase):
    def test_the_job_whose_first_one_stands_first_begins_next(self):
        self.autopilot.set("globex", on=True, instructions="Notes.", folder=str(self.folder))
        self.handed()
        self.later(1)
        other = self.task(job="globex")
        self.assertEqual(self.taking.order(), ["acme"])
        self.autopilot.hand_over("globex", other, None, "page")
        self.assertEqual(self.taking.order(), ["acme", "globex"])
        self.taking.rank("globex", other, "page", urgency="high")
        self.assertEqual(self.taking.order(), ["globex", "acme"])
        self.autopilot.chat_of = lambda pilot, db, job, number: NotYet("its chat is open")
        self.agent.begin("globex")
        self.assertEqual(self.taking.order(), ["acme", "globex"])


class SetByThem(OrderCase):
    def test_what_they_set_goes_before_what_a_look_says(self):
        first, second = self.looked(urgency="high", size="small"), self.looked(urgency="low")
        self.assertEqual(self.taking.rank("acme", second, "page", urgency="urgent"),
                         {"urgency": "urgent", "size": "medium"})
        self.assertEqual(self.order(), [second, first])
        self.assertEqual(self.taking.rank("acme", first, "bot", size="large"),
                         {"urgency": "high", "size": "large"})
        [_, one] = self.taking.told("acme")["waits"]
        self.assertEqual((one["urgency"], one["size"], one["own"]), ("high", "large", True))

    def test_a_later_look_changes_nothing_of_it(self):
        task = self.looked(urgency="high", size="small")
        self.taking.rank("acme", task, "page", urgency="low", size="large")
        with self.store.transaction() as db:
            self.taking.judged(db, "acme", task, {
                "agent": "yes", "agent_why": WHY, "urgency": "urgent", "size": "small"},
                self.clock.now)
        [one] = self.taking.told("acme")["waits"]
        self.assertEqual((one["urgency"], one["size"]), ("low", "large"))

    def written(self, text, chat, number):
        """Have a message be read, or an edit of it. -> the task that waits for a look then."""
        self.deliver(said(number, text), chat=chat)
        [task] = [task["id"] for task in self.tasks.tasks("acme", "new")]
        return task

    def test_it_stays_when_the_message_is_edited(self):
        """An edit of what the agent has makes a new task, which is looked at anew."""
        chat, number, found = self.chat(), self.stamp(90), []
        for text, sets in ((WORK, {"urgency": "low", "size": "small"}),
                           ("Can you put them into the other sheet?", {"urgency": "urgent"}),
                           ("Into both of them?", {}), ("Into all of them?", {})):
            found.append(self.written(text, chat, number))
            if len(found) > 1:      # the edit has stopped the agent that was at it
                self.agent.end(self.agent.begun[-1], how="stopped")
            self.look(found[-1], urgency="high", size="large")
            if sets:
                self.taking.rank("acme", found[-1], "page", **sets)
            [one] = self.taking.told("acme")["waits"]
            self.assertEqual((one["task"], one["urgency"], one["size"], one["own"]),
                             (found[-1], "low" if len(found) == 1 else "urgent", "small", True))
            self.assertEqual(self.runs(), found[-1:])
        self.assertEqual(len(set(found)), 4)

    def test_what_they_have_done_something_with_is_not_given_away_by_an_edit(self):
        """Whoever asked puts a word right, and the person waits for somebody."""
        for is_theirs in (True, False):
            with self.subTest(is_theirs=is_theirs):
                chat, number = self.chat(), self.stamp(90)
                task = self.written(WORK, chat, number)
                self.look(task)
                if is_theirs:
                    self.settle(task, outcome="waiting", waits_for="Ada Example")
                self.assertEqual(self.runs(), [] if is_theirs else [task])
                edited = self.written(WORK + " Please.", chat, number)
                self.look(edited)
                self.assertEqual(self.runs(), [] if is_theirs else [edited])

    def test_a_part_is_set_with_the_task_that_leads_it(self):
        chat = self.chat()
        first = self.looked(chat=chat)
        self.later(HOUR)
        second = self.looked("And the week before?", chat=chat, same_as=first)
        self.taking.rank("acme", first, "page", urgency="urgent")
        self.assertEqual(self.order(), [second])
        self.assertEqual(self.taking.told("acme")["waits"][0]["urgency"], "urgent")

    def test_what_is_no_word_for_it_is_refused(self):
        task = self.looked()
        for given in ({"urgency": "now"}, {"size": "huge"}, {"urgency": 1}, {"size": ["small"]},
                      {}):
            with self.subTest(given=given):
                no = self.refuses(400, "bad_request", self.taking.rank, "acme", task, "page",
                                  **given)
                self.assertIn("urgent, high, normal or low", str(no))
                self.assertIn("small, medium or large", str(no))
        self.refuses(404, "no_task", self.taking.rank, "acme", 99, "page", urgency="low")
        self.autopilot.set("globex", on=True, instructions="Notes.", folder=str(self.folder))
        self.refuses(404, "no_task", self.taking.rank, "globex", task, "page", urgency="low")

    def test_what_is_off_the_list_has_no_place(self):
        task = self.looked()
        self.tasks.close("acme", task, "done", way="page")
        for call in (self.taking.rank, self.taking.first):
            more = {"urgency": "low"} if call == self.taking.rank else {}
            self.refuses(409, "closed", call, "acme", task, "page", **more)

    def test_while_it_is_off_there_is_no_line_to_stand_in(self):
        task = self.looked()
        self.autopilot.set("acme", on=False)
        self.refuses(409, "off", self.taking.rank, "acme", task, "page", urgency="low")
        self.refuses(409, "off", self.taking.first, "acme", task, "page")

    def test_a_change_is_on_record_and_in_the_log_and_no_change_is_not(self):
        task = self.looked()
        for _ in range(2):
            self.taking.rank("acme", task, "bot", urgency="high", size="small")
        self.assertEqual([line for line in self.lines() if line[1] == "task_ranked"],
                         [("bot", "task_ranked", str(task))])
        self.assertEqual(self.log_of(task), ["Set by you: priority high, size small."])


class PutFirst(OrderCase):
    def test_one_goes_before_all_others_and_the_last_one_first(self):
        urgent = self.looked(urgency="urgent")
        low, large = self.handed(urgency="low"), self.handed(size="large")
        turn = self.taking.first("acme", large, "page")
        self.assertEqual(self.turn(turn)["task"], large)
        self.assertEqual(self.order(), [large, urgent, low])
        self.later(1)
        self.taking.first("acme", low, "bot")
        self.assertEqual(self.order(), [low, large, urgent])
        self.assertEqual([one["first"] for one in self.taking.told("acme")["waits"]],
                         [True, True, False])
        self.assertEqual(self.begins(), [low, large, urgent])

    def test_one_that_waits_for_a_place_is_handed_over_with_it(self):
        """It is the person who gives it to the agent then."""
        for _ in range(AT_ONCE):
            self.hand()
        self.runs()
        task = self.looked()
        turn = self.taking.first("acme", task, "bot")
        self.assertEqual((self.turn(turn)["way"], self.state(task)), ("bot", "working"))
        self.assertEqual(self.log_of(task), ["Handed over: you asked for it.",
                                             "Put first: you want it before the others."])
        self.assertEqual([line[1] for line in self.lines()[-2:]], ["task_handed", "task_first"])

    def test_one_that_a_look_has_left_to_them_too(self):
        task = self.looked(agent="no")
        self.taking.first("acme", task, "page")
        self.assertEqual(self.runs(), [task])

    def test_what_is_worked_already_has_no_place_in_the_line(self):
        task, turn = self.hand()
        self.runs()
        self.assertIn(f"turn {turn}", str(self.refuses(
            409, "at_work", self.taking.first, "acme", task, "page")))

    def test_it_ends_a_rest_as_a_hand_over_does(self):
        """They have put it right, or want to see."""
        task = self.handed()
        self.autopilot.rest("acme", "no_credit")
        self.assertEqual(self.runs(), [])
        self.taking.first("acme", task, "page")
        self.assertEqual(self.runs(), [task])

    def test_the_next_hand_over_begins_without_it(self):
        task = self.handed()
        self.taking.first("acme", task, "page")
        self.agent.will(task, {"outcome": "not_mine", "reason": "It takes a key."})
        self.runs()
        self.ends(task)
        self.later(1)
        other = self.handed(urgency="high")
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.order(), [other, task])


class Requests(OrderCase):
    """The two changes at the listener, as a program of the owner makes them."""

    def sends(self, what, body):
        handler = SimpleNamespace(service=SimpleNamespace(store=self.store, waking=mock.Mock()),
                                  way="page", _json=lambda *limit: dict(body))
        answer = autopilot_api.owner(handler, "POST", f"/v1/owner/jobs/acme/autopilot/{what}", "")
        handler.service.waking.wake.assert_called_once_with()
        return answer

    def test_what_is_set_is_answered_with_what_holds_now(self):
        task = self.looked()
        self.assertEqual(self.sends("rank", {"task": task, "urgency": "low"}),
                         (200, {"task": task, "urgency": "low", "size": "medium"}))
        self.assertEqual(self.sends("rank", {"task": task, "size": "small"}),
                         (200, {"task": task, "urgency": "low", "size": "small"}))
        self.assertEqual(self.lines()[-1], ("page", "task_ranked", str(task)))

    def test_the_one_that_goes_first_is_answered_with_its_turn(self):
        task = self.looked()
        status, answer = self.sends("first", {"task": task})
        [turn] = self.autopilot.told("acme")["working"]
        self.assertEqual((status, answer), (200, {"turn": turn}))
        self.assertEqual((answer["turn"]["task"], answer["turn"]["way"]), (task, "page"))

    def test_a_request_names_a_task_by_its_number_and_nothing_else(self):
        task = self.looked()
        for what, body in (("rank", {"task": str(task), "size": "small"}), ("first", {}),
                           ("first", {"task": True}), ("first", {"task": task, "size": "small"}),
                           ("rank", {"task": task, "priority": "low"})):
            with self.subTest(what=what, body=body), \
                    self.assertRaises((Refused, tasks.TasksError)) as caught:
                self.sends(what, body)
            self.assertEqual(caught.exception.code, "bad_request")
        self.assertEqual((self.autopilot.told("acme")["working"], self.log_of(task)), ([], []))


class SaidByALook(OrderCase):
    def test_a_word_that_is_none_of_them_counts_as_none(self):
        for given, urgency, size in (
                ({"urgency": " High ", "size": "SMALL"}, "high", "small"),
                ({"urgency": "asap", "size": "tiny"}, "normal", "medium"),
                ({"urgency": 3, "size": ["small"]}, "normal", "medium"),
                ({"urgency": {"is": "high"}, "size": True}, "normal", "medium")):
            with self.subTest(given=given):
                task = self.looked(**given)
                [one] = self.taking.told("acme")["waits"]
                self.assertEqual((one["task"], one["urgency"], one["size"]), (task, urgency, size))
                self.runs()
                self.ends(task)

    def test_without_the_autopilot_nothing_of_it_is_kept(self):
        self.autopilot.set("acme", on=False)
        self.looked(urgency="high", size="small")
        self.assertEqual(self.store._all("SELECT * FROM autopilot_tasks"), [])


if __name__ == "__main__":
    unittest.main()
