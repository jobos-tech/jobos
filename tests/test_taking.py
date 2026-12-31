"""What the autopilot takes by itself (`jobos.server.taking`): the two ways, what is work for an
agent, what is left to the person, and how many turns that begins. The looks are real ones, and the
agent is played by `tests.autopilot_case.Agent`."""

import unittest
from unittest import mock

from jobos.server import drafts, forgetting, taking
from jobos.server.autopilot import AT_ONCE, NotYet
from jobos.server.refused import Refused
from tests import promises_case
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS, WORK
from tests.looks_case import DAY, NOTHING, Served
from tests.promises_case import CREW, T0
from tests.replies_case import REPLY
from tests.taking_case import TO_DO, WHY, TakingCase
from tests.waking_case import WakingCase

NEEDS = {"outcome": "needs", "question": "Which sheet do you mean?"}


class Ways(TakingCase):
    def test_at_first_it_works_only_what_is_handed_over(self):
        self.assertEqual(self.taking.settings("globex"),
                         {"takes": "handed-over", "since": None, "a_day": 10})
        self.taking.set("acme", "handed-over")
        self.later(1)
        task = self.looked()
        self.assertEqual((self.runs(), self.state(task), self.log_of(task)), ([], "yours", []))
        self.assertEqual(self.log_of(self.looked(agent="no")), [])
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.runs(), [task])

    def test_by_itself_it_takes_what_a_look_calls_work_for_an_agent(self):
        task = self.looked()
        self.assertEqual((self.runs(), self.state(task)), ([task], "working"))
        self.assertEqual(self.log_of(task)[0],
                         "Handed over: an agent can do it without you (priority normal, size "
                         "medium).")
        self.assertEqual(self.lines()[-1], ("program", "task_handed", str(task)))
        self.ends(task)
        self.assertEqual(self.state(task), "closed")

    def test_what_was_there_before_the_change_is_taken_only_when_it_is_handed_over(self):
        self.taking.set("acme", "handed-over")
        looked = self.looked()
        waits = self.asks(WORK, chat=self.chat())
        self.taking.set("acme", "by-itself")     # in the second in which the last one was filed
        self.look(waits)
        self.assertEqual(self.runs(), [])
        self.later(1)
        fresh = self.looked()
        self.assertEqual(self.runs(), [fresh])
        self.autopilot.hand_over("acme", looked, None, "page")
        self.assertEqual(self.runs(), [looked])

    def test_switched_on_again_it_takes_nothing_from_before(self):
        """An autopilot that was off for three weeks does not begin with what is three weeks
        old."""
        task = self.looked()
        self.autopilot.set("acme", on=False)
        self.assertEqual(self.runs(), [])
        self.later(DAY)
        self.autopilot.set("acme", on=True)
        self.assertEqual(self.runs(), [])
        self.later(1)
        fresh = self.looked()
        self.assertEqual((self.runs(), self.state(task)), ([fresh], "yours"))
        second = self.looked()      # filed in the very second in which it is switched
        self.autopilot.set("acme", on=False)
        self.autopilot.set("acme", on=True)
        self.assertEqual((self.runs(), self.state(second)), ([], "yours"))

    def test_what_is_set_while_it_is_on_begins_nothing_anew(self):
        task = self.looked()
        self.autopilot.set("acme", on=True, instructions=INSTRUCTIONS + " Ask before you delete.")
        self.taking.set("acme", "by-itself")
        self.assertEqual(self.runs(), [task])

    def test_back_at_what_is_handed_over_it_takes_nothing_more(self):
        first, second = self.looked(), self.looked()
        self.taking.take()
        self.taking.set("acme", "handed-over")
        third = self.looked()
        self.assertEqual(self.runs(), [first, second])    # which it had taken before
        self.assertEqual(self.state(third), "yours")

    def test_a_job_has_its_own_way(self):
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.assertEqual(self.taking.settings("globex")["takes"], "handed-over")
        self.assertFalse(self.taking.by_itself("globex"))
        self.assertTrue(self.taking.by_itself("acme"))

    def test_there_are_two_ways_and_no_third(self):
        for way in ("all", "", True, ["by-itself"]):
            with self.subTest(way=way), self.assertRaises(Refused) as no:
                self.taking.set("acme", way)
            self.assertEqual((no.exception.status, no.exception.code), (400, "bad_request"))
        self.assertEqual(self.taking.settings("acme")["takes"], "by-itself")

    def test_the_way_is_told_with_the_rest(self):
        self.assertEqual([self.taking.told(job)["takes"] for job in ("acme", "globex")],
                         ["by-itself", "handed-over"])
        self.assertEqual({key: value for key, value in self.taking.told("acme").items()
                          if key not in ("takes", "looks", "day", "waits")},
                         self.autopilot.told("acme"))

    def test_a_change_is_on_record_and_in_the_log(self):
        self.taking.set("acme", "by-itself")        # which it is already
        self.taking.set("acme", "handed-over")
        found = [(line["way"], line["what"], line["name"]) for line in
                 self.store.changes.listed("acme") if "way" in line["name"]]
        self.assertEqual(found, [
            ("command", "setting_set", "the way of the autopilot to handed-over"),
            ("command", "setting_set", "the way of the autopilot to by-itself")])
        self.assertEqual([line["says"] for line in self.autopilot.log("acme")
                          if line["what"] == "takes"], [
            "What it takes: only what you hand to it, as you set it with a command.",
            "What it takes: by itself what is work for your agent, from now on, as you set it "
            "with a command."])


class WhatIsWork(TakingCase):
    def test_what_a_look_leaves_to_do_or_did_not_find_is_work_and_nothing_else(self):
        for outcome, said, is_work in (
                ("to_do", {}, True), ("missing", {}, True), ("reply", {"to_do": TO_DO}, True),
                ("reply", {}, False), ("nothing", {}, False)):
            with self.subTest(outcome=outcome, said=said):
                task = self.looked(outcome=outcome, **said)
                self.assertEqual(self.runs(), [task] if is_work else [])
                if is_work:
                    self.ends(task)

    def test_the_log_says_what_there_is_to_do(self):
        task = self.looked(outcome="missing")
        self.runs()
        self.assertEqual(self.log_of(task)[0],
                         "Handed over: an agent can find out what is missing without you (priority "
                         "normal, size medium).")

    def test_a_look_has_to_say_that_an_agent_can_do_it(self):
        for word, is_work in (("yes", True), (" Yes ", True), (True, True), ("no", False),
                              (False, False), (None, False), ("maybe", False), (1, False),
                              ("", False), (["yes"], False), ({"can": "yes"}, False)):
            with self.subTest(word=word):
                task = self.looked(agent=word)
                self.assertEqual(self.runs(), [task] if is_work else [])
                if is_work:
                    self.ends(task)

    def test_what_is_left_to_the_person_says_why(self):
        for said, why in (
                ({"agent": "no"}, "an agent cannot do it without you"),
                ({"agent": None}, "nobody has said whether an agent can do it"),
                ({"agent": "maybe"}, "nobody has said whether an agent can do it"),
                ({"about": {"kind": ""}}, "nothing tells that its message is for you")):
            with self.subTest(why=why):
                about = said.pop("about", None)
                if about:       # a chat whose kind the reader cannot tell, with a title of its own
                    task = self.in_chat(**about, title="Shelves")
                    self.look(task)
                else:
                    task = self.looked(**said)
                self.assertEqual(self.log_of(task), [f"Left to you: {why}."])

    def test_a_reply_alone_is_no_line_in_the_log(self):
        self.assertEqual(self.log_of(self.looked(outcome="reply", agent="no")), [])

    def in_chat(self, text=WORK, chat=None, said_with=None, **about):
        """The task of a message in a chat of which the reader says this."""
        chat, number = chat or self.chat(), self.stamp(90)
        self.deliver(self.message(number, text, **said_with or {}), chat=chat, **about)
        return next((task["id"] for task in self.tasks.tasks("acme", "new")
                     if task["conversation"] == chat), None)

    @staticmethod
    def message(number, text, **more):
        from tests.test_server_tasks import said
        return said(number, text, **more)

    def test_it_has_to_be_certain_that_a_message_is_for_the_person(self):
        """A list that a person reads takes a message for theirs where nothing tells. What is
        worked without them needs a sign."""
        self.store.job_settings.change("acme", {"person": "User Name", "others": ["Robin"]},
                                       "command")
        for about, with_it, text, is_certain in (
                ({"kind": "two"}, {}, WORK, True),
                ({"kind": ""}, {}, WORK, True),     # the chat has the name of who wrote
                ({"kind": "", "title": "Shelves"}, {}, WORK, False),
                ({"kind": "", "title": "Shelves"}, {"mentions": ["User Name"]}, WORK, True),
                ({"kind": "", "title": "Shelves"}, {}, f"Robin, {WORK}", True),
                ({"kind": "", "title": "Shelves"}, {"quote": "Robin: I do the sheet."}, WORK,
                 True),
                ({"kind": "meeting", "title": "Shelves"}, {}, WORK, False),
                ({"kind": "group", "title": "Shelves"}, {"mentions": ["User Name"]}, WORK, True)):
            with self.subTest(about=about, with_it=with_it, text=text):
                task = self.in_chat(text, said_with=with_it, **about)
                self.look(task)
                self.assertEqual(self.runs(), [task] if is_certain else [])
                if is_certain:
                    self.ends(task)

    def test_a_message_that_answers_one_of_the_persons_own_is_for_them(self):
        chat = self.chat()
        mine = "I put the numbers of each week into the sheet on Mondays."
        self.writes(mine, ago=7200, chat=chat)
        task = self.in_chat(WORK, chat, {"quote": mine}, kind="", title="Shelves")
        self.look(task)
        self.assertEqual(self.runs(), [task])

    def test_an_edit_before_the_look_is_judged_anew(self):
        chat, number = self.chat(), self.stamp(90)
        for text in (WORK, f"@User Name {WORK}"):
            self.deliver(self.message(number, text, mentions=["User Name"] if "@" in text else []),
                         chat=chat, kind="", title="Shelves")
        [task] = [task["id"] for task in self.tasks.tasks("acme", "new")]
        self.look(task)
        self.assertEqual(self.runs(), [task])

    def test_a_chat_of_which_the_person_wants_nothing_is_left_alone(self):
        for how, is_taken in (("none", False), ("all", True)):
            with self.subTest(how=how):
                task = self.looked()
                self.tasks.follow("acme", task, how, "page")
                self.assertEqual(self.runs(), [task] if is_taken else [])

    def test_all_of_a_chat_can_be_for_the_person(self):
        first = self.in_chat(kind="", title="Shelves")
        self.look(first)
        self.tasks.follow("acme", first, "all", "page")
        chat = self.tasks.task("acme", first)["conversation"]
        self.later(HOUR)
        second = self.in_chat(chat=chat, kind="", title="Shelves")
        self.look(second)
        self.assertEqual(self.runs(), [second])

    def test_what_an_agent_has_made_waits_for_the_persons_word(self):
        task = self.looked()
        self.store._connection.execute("UPDATE tasks SET source = 'left' WHERE id = ?", (task,))
        self.assertEqual(self.runs(), [])

    def test_a_part_goes_with_the_task_that_leads_it(self):
        chat = self.chat()
        first = self.looked(chat=chat)
        self.later(HOUR)
        second = self.looked("And the week before?", chat=chat, same_as=first)
        self.assertEqual(self.tasks.task("acme", first)["part_of"], second)
        self.assertEqual(self.runs(), [second])


class LeftToThem(TakingCase):
    """What the person has done something with is never taken by itself."""

    def test_what_the_person_does_with_a_task_keeps_it_with_them(self):
        for name, does in (
                ("took it", lambda task: self.tasks.mine("acme", task, "page")),
                ("closed it and opened it again", lambda task: (
                    self.tasks.close("acme", task, "done", way="page"),
                    self.tasks.mine("acme", task, "page"))),
                ("has an agent at it in a chat", lambda task: (
                    self.settle(task, outcome="taken"), self.settle(task, outcome="open"))),
                ("wrote in the chat", lambda task: self.writes(
                    "I look at it.", ago=1, chat=self.tasks.task("acme", task)["conversation"])),
                ("waits for somebody", lambda task: self.settle(
                    task, outcome="waiting", waits_for="Ben Sample")),
                ("closed it", lambda task: self.tasks.close("acme", task, "done", way="page")),
                ("asks for another reply", lambda task: (
                    drafts.ask(self.store, "acme", task, None, self.clock.now, "page"),
                    self.assertEqual(self.about(self.next()), [task])))):
            with self.subTest(name):
                task = self.looked()
                self.later(5)
                does(task)
                self.assertEqual(self.runs(), [])

    def test_a_result_from_a_chat_says_nothing_of_whether_an_agent_can_do_it(self):
        """And it takes nothing away of what the look has said."""
        task = self.looked()
        self.settle(task, outcome="to_do", to_do="Put them into both sheets.")
        self.assertEqual((self.taking.of(task)["agent"], self.log_of(task)), (1, []))
        self.assertEqual(self.runs(), [])       # it is at work with the person

    def test_what_the_look_left_to_them_is_no_news_when_they_take_it(self):
        task = self.looked(agent="no")
        before = self.lines()
        self.tasks.mine("acme", task, "page")
        self.assertEqual(self.lines(), before)

    def test_a_reply_that_was_sent_is_the_persons_answer(self):
        task = self.looked(outcome="reply", to_do=TO_DO)
        self.writes(REPLY, ago=0, chat=self.tasks.task("acme", task)["conversation"])
        self.assertEqual((self.state(task), self.runs()), ("yours", []))

    def test_one_that_is_theirs_already_can_be_taken_from_it_all_the_same(self):
        """The task is the person's until there is a place. That they do it is news then, and stands
        on record."""
        task = self.looked()
        self.assertEqual(self.state(task), "yours")
        self.tasks.mine("acme", task, "page")
        self.assertEqual(self.lines()[-1], ("page", "task_taken", str(task)))
        self.assertEqual(self.runs(), [])
        self.tasks.mine("acme", task, "page")       # which is no news any more
        self.assertEqual(len([line for line in self.lines() if line[1] == "task_taken"]), 1)

    def test_a_reply_that_they_want_later_does_not_give_it_away(self):
        task = self.asks(WORK, chat=self.chat())
        self.tasks.mine("acme", task, "page")
        drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
        self.look(task)
        self.assertEqual((self.runs(), self.log_of(task)),
                         ([], ["Left to you: you have done something with it yourself."]))

    def test_what_is_handed_over_is_worked_whatever_was_done_with_it(self):
        task = self.looked(agent="no")
        self.tasks.mine("acme", task, "page")
        self.autopilot.hand_over("acme", task, None, "page")
        self.assertEqual(self.runs(), [task])

    def test_an_agent_that_was_at_it_is_not_given_it_again(self):
        """A task keeps what there is to do in it when a reply comes back."""
        for outcome in ({"outcome": "draft", "reply": {"text": "It is in the sheet."}}, NEEDS,
                        {"outcome": "not_mine", "reason": "It takes a key to the shelves."}):
            with self.subTest(outcome=outcome["outcome"]):
                task = self.looked()
                self.agent.will(task, outcome)
                self.assertEqual(self.runs(), [task])
                self.ends(task)
                self.assertEqual(self.runs(), [])

    def test_a_look_that_they_ask_for_later_does_not_begin_it_anew(self):
        task = self.looked()
        self.agent.will(task, {"outcome": "not_mine", "reason": "It takes a key to the shelves."})
        self.runs()
        self.ends(task)
        self.assertIsNone(self.taking.of(task)["left_at"], "the person did nothing with it")
        drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
        self.look(task)
        self.assertEqual((self.runs(), self.log_of(task)[-1]),
                         ([], "Left to you: your agent was at it already."))

    def test_one_that_was_stopped_is_theirs(self):
        task = self.looked()
        self.runs()
        self.autopilot.stop("acme", self.agent.begun[-1].turn, "page")
        self.ends(task, how="stopped")
        self.assertEqual((self.state(task), self.runs()), ("yours", []))


class Places(TakingCase):
    def test_a_task_is_the_persons_until_there_is_a_place_for_it(self):
        tasks = [self.looked() for _ in range(AT_ONCE + 2)]
        self.assertEqual(self.runs(), tasks[:AT_ONCE])
        self.assertEqual([self.state(task) for task in tasks[AT_ONCE:]], ["yours", "yours"])
        self.assertEqual(self.runs(), [])
        self.ends(tasks[1])
        self.assertEqual(self.runs(), [tasks[AT_ONCE]])

    def test_what_was_handed_over_has_the_place_that_is_free(self):
        for _ in range(AT_ONCE - 1):
            self.hand()
        self.runs()
        own, _ = self.hand()
        self.later(HOUR / 2)                    # what waits longer goes first
        task = self.looked()
        self.assertEqual((self.runs(), self.state(task)), ([own], "yours"))

    def test_the_places_are_those_of_all_jobs(self):
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        for _ in range(AT_ONCE):
            self.autopilot.hand_over("globex", self.task(job="globex"), None, "page")
        task = self.looked()
        self.assertEqual((self.runs(), self.state(task)), ([], "yours"))      # they wait for one
        self.autopilot.set("globex", on=False)                      # and now they wait for no place
        self.assertEqual(self.runs(), [task])

    def test_a_job_that_rests_keeps_no_place(self):
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        for _ in range(AT_ONCE):
            self.autopilot.hand_over("globex", self.task(job="globex"), None, "page")
        self.autopilot.rest("globex", "no_credit")
        task = self.looked()
        self.assertEqual(self.runs(), [task])

    def test_where_more_wait_than_there_are_places_none_is_taken(self):
        for _ in range(AT_ONCE + 1):
            self.autopilot.hand_over("acme", self.task(), None, "page")
        self.later(HOUR / 2)
        tasks = [self.looked() for _ in range(3)]
        self.taking.take()
        self.assertEqual([self.state(task) for task in tasks], ["yours"] * 3)

    def test_a_turn_that_is_held_back_keeps_no_place(self):
        chat_of = self.autopilot.chat_of
        held = [self.hand()[0] for _ in range(AT_ONCE)]
        self.autopilot.chat_of = lambda pilot, db, job, task: NotYet("it is for Thursday") \
            if task in held else chat_of(pilot, db, job, task)
        self.runs()
        task = self.looked()
        self.assertEqual(self.runs(), [task])

    def test_nothing_is_taken_while_nothing_can_begin(self):
        for why, after in (("no_credit", True), ("gone", False)):
            with self.subTest(why=why):
                task = self.looked()
                self.autopilot.rest("acme", why)
                self.assertEqual((self.runs(), self.state(task)), ([], "yours"))
                self.later(HOUR + 1)
                self.assertEqual(self.runs(), [task] if after else [])
                self.autopilot.rest("acme", None)
                self.runs()
                self.ends(task)

    def test_a_look_that_finds_nothing_writes_nothing(self):
        self.looked(agent="no")
        before = self.store._connection.total_changes
        self.assertEqual(self.taking.take(), [])
        self.assertEqual(self.store._connection.total_changes, before)


class ByTheServer(TakingCase, WakingCase):
    """The look of the server every other second (`jobos.server.waking`)."""

    def test_it_takes_and_begins_what_is_due(self):
        task = self.looked()
        self.does({"waits": True})
        self.waking.look()
        self.waits(0)
        self.assertEqual((self.state(task), len(self.shown("working"))), ("working", 1))
        self.assertIn(WORK, self.calls()[0]["said"])

    def test_it_takes_nothing_for_an_agent_that_is_not_there(self):
        """The task would lie with an agent that nobody can ask, and not on the person's list."""
        task = self.looked()
        self.has("globex")
        self.waking.look()
        self.assertEqual((self.state(task), self.autopilot.rests("acme")["why"]),
                         ("yours", "no_agent"))
        self.has("acme")
        self.does({"waits": True})
        self.waking.look()
        self.waits(0)
        self.assertEqual((self.state(task), self.autopilot.rests("acme")), ("working", None))

    def test_the_next_free_place_is_for_the_most_urgent_of_all_jobs(self):
        self.has("acme", "globex")
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.does({"waits": True})
        turns = [("acme", self.hand()[1]) for _ in range(AT_ONCE)]
        self.later(1)
        urgent = self.task(job="globex")
        turns.append(("globex", self.autopilot.hand_over("globex", urgent, None, "page")))
        self.taking.rank("globex", urgent, "page", urgency="urgent")
        with mock.patch.object(self.waking, "_unfit", return_value=None):
            self.waking.look()
            self.until(lambda: len(self.calls()) == AT_ONCE, "three of them")
        self.assertEqual([self.turn(turn, job)["state"] for job, turn in turns],
                         ["running"] * (AT_ONCE - 1) + ["waits", "running"])

    def test_a_job_with_nothing_due_is_not_said_to_have_no_agent(self):
        self.looked(agent="no")
        self.has("globex")
        self.waking.look()
        self.assertIsNone(self.autopilot.rests("acme"))


class WhatTheyWrite(TakingCase):
    """What the person writes in the chat of a task while the agent is at it."""

    ON_IT = "On it, you get it this afternoon."
    SENT = "Sent it to you just now."

    def test_what_they_write_there_ends_no_work(self):
        """It says that the work goes on, or it can: nothing here reads their words."""
        for kind, outcome, agent, words in (
                ("taken, something to do", "to_do", "yes", self.ON_IT),
                ("taken, with a reply until then", "reply", "yes", self.ON_IT),
                ("taken, and they send that reply", "reply", "yes", REPLY),
                ("taken, something is missing", "missing", "yes", self.ON_IT),
                ("handed over, something to do", "to_do", "no", self.ON_IT),
                ("handed over, and they send the reply", "reply", "no", REPLY),
                ("handed over, something is missing", "missing", "no", self.ON_IT)):
            with self.subTest(kind):
                task = self.looked(outcome=outcome, agent=agent,
                                   **{"to_do": TO_DO} if outcome != "missing" else {})
                if agent == "no":
                    self.autopilot.hand_over("acme", task, None, "page")
                self.assertEqual(self.runs(), [task])
                self.writes_in(task, words)
                self.assertEqual((self.state(task), self.shown("working")),
                                 ("working", [self.agent.begun[-1].turn]))
                self.ends(task)
                self.assertEqual(self.state(task), "closed")

    def test_the_reply_that_awaited_them_ends_no_work_where_nothing_else_was_to_do(self):
        """They handed the task over with a reply that was ready, so that is not all they want."""
        task = self.looked(outcome="reply", agent="no")
        self.autopilot.hand_over("acme", task, "And put it into the plan.", "page")
        self.runs()
        self.writes_in(task, REPLY)
        self.assertEqual((self.state(task), self.drafts_of(task)), ("working", ["sent"]))

    def test_an_answer_to_the_message_ends_no_work_that_is_left_to_do(self):
        task = self.looked()
        self.runs()
        self.writes_in(task, self.ON_IT, quote=f"Ben Sample: {WORK}")
        self.assertEqual(self.state(task), "working")

    def test_what_closes_the_task_stops_the_turn(self):
        def answers(task):
            self.writes_in(task, self.SENT, quote=f"Ben Sample: {WORK}")

        def closes(task):
            self.tasks.close("acme", task, "done", way="page")
        for outcome, agent, does in (("missing", "yes", answers), ("missing", "no", answers),
                                     ("reply", "no", answers), ("to_do", "yes", closes),
                                     ("to_do", "no", closes)):
            with self.subTest(outcome=outcome, agent=agent, does=does.__name__):
                task = self.looked(outcome=outcome, agent=agent)
                if agent == "no":
                    self.autopilot.hand_over("acme", task, None, "page")
                self.runs()
                does(task)
                self.assertEqual((self.state(task), self.turn(self.agent.begun[-1].turn)["how"]),
                                 ("closed", "stopped"))
                self.agent.end(self.agent.begun[-1], how="stopped")

    def test_the_reply_that_they_sent_is_known_as_sent(self):
        task = self.looked(outcome="reply", to_do=TO_DO)
        self.runs()
        self.writes_in(task, REPLY)
        self.assertEqual(self.drafts_of(task), ["sent"])

    def test_a_reply_that_they_sent_does_not_await_them_again(self):
        """A turn that comes to nothing gives the task back with the reply that was ready before
        it, unless that is sent."""
        for sends, stands in ((False, ("ready", ["ready"])), (True, ("yours", ["sent"]))):
            with self.subTest(sends=sends):
                task = self.looked(outcome="reply", to_do=TO_DO)
                self.runs()
                if sends:
                    self.writes_in(task, REPLY)
                self.ends(task, how="late")
                self.assertEqual((self.state(task), self.drafts_of(task)), stands)

    def test_a_reply_awaits_them_again_where_the_agent_says_that_it_is_no_work_for_it(self):
        """The task was taken by itself, and nothing came of that."""
        for sends, stands in ((False, ("ready", ["ready"])), (True, ("yours", ["sent"]))):
            with self.subTest(sends=sends):
                task = self.looked(outcome="reply", to_do=TO_DO)
                self.agent.will(task, {"outcome": "not_mine", "reason": "It needs the till."})
                self.runs()
                if sends:
                    self.writes_in(task, REPLY)
                self.ends(task)
                self.assertEqual((self.state(task), self.drafts_of(task)), stands)
                self.assertEqual(self.shown("needs")[-1:], [self.agent.begun[-1].turn])

    def test_with_a_question_it_does_not_because_the_agent_goes_on_with_the_answer(self):
        task = self.looked(outcome="reply", to_do=TO_DO)
        self.agent.will(task, NEEDS)
        self.runs()
        self.ends(task)
        self.assertEqual((self.state(task), self.drafts_of(task)), ("yours", ["superseded"]))

    def test_with_that_reply_it_is_not_taken_anew(self):
        """It is as it was when it was taken: a reply lies ready, something is left to do, and an
        agent could do that, as the look has said and another one says again."""
        task = self.looked(outcome="reply", to_do=TO_DO)
        self.agent.will(task, {"outcome": "not_mine", "reason": "It needs the till."})
        self.assertEqual(self.runs(), [task])
        self.ends(task)
        found = self.tasks.task("acme", task)
        self.assertEqual((found["state"], found["to_do"], found["note"]),
                         ("ready", TO_DO, "It needs the till."))
        self.later(HOUR)
        self.assertEqual(self.runs(), [])
        drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
        self.look(task, outcome="reply", to_do=TO_DO)
        self.assertEqual((self.state(task), self.runs(), self.log_of(task)[-1]),
                         ("ready", [], "Left to you: your agent was at it already."))
        self.assertEqual([one.task for one in self.agent.begun], [task])

    def test_replies_to_choose_from_come_back_all_or_none(self):
        """Who has sent one of them has made the choice."""
        choices = [{"label": "Thursday", "text": "I can come on Thursday."},
                   {"label": "Friday", "text": "The room is booked, so Friday it is."}]
        for sent, stands in ((None, ("ready", ["ready", "ready"])),
                             (0, ("yours", ["sent", "superseded"])),
                             (1, ("yours", ["superseded", "sent"]))):
            with self.subTest(sent=sent):
                task = self.looked(outcome="reply", choices=choices, to_do=TO_DO)
                self.runs()
                if sent is not None:
                    self.writes_in(task, choices[sent]["text"])
                self.ends(task, how="late")
                self.assertEqual((self.state(task), self.drafts_of(task)), stands)

    def test_an_earlier_reply_is_none_that_they_sent(self):
        """The last reply took its place before the agent was given the task."""
        task = self.looked(outcome="reply", to_do=TO_DO)
        self.later(5)
        self.settle(task, outcome="reply", text="You find it all in the plan for the week.",
                    to_do=TO_DO)
        self.autopilot.hand_over("acme", task, None, "page")
        self.runs()
        self.writes_in(task, REPLY)
        self.assertEqual((self.state(task), self.drafts_of(task)),
                         ("working", ["superseded", "superseded"]))

    def test_a_question_waits_on(self):
        task = self.looked()
        self.agent.will(task, NEEDS)
        self.runs()
        self.ends(task)
        self.writes_in(task, "I have to look which one.")
        self.assertEqual(self.shown("needs"), [self.agent.begun[-1].turn])

    def test_it_holds_from_the_hand_over_until_nobody_can_be_at_it_any_more(self):
        """A server that starts anew does not see how a turn goes on, and after two hours the task
        is the person's."""
        task = self.looked()
        self.taking.take()
        self.writes_in(task, self.ON_IT)
        self.assertEqual((self.state(task), len(self.shown("working"))), ("working", 1))
        self.agent.begin()
        self.autopilot.restart()
        self.writes_in(task, self.ON_IT)
        self.assertEqual((self.state(task), len(self.shown("working"))), ("working", 1))
        self.later(2 * HOUR)
        self.autopilot.give_up()
        self.assertEqual((self.state(task), len(self.shown("needs"))), ("yours", 1))
        self.writes_in(task, self.ON_IT)
        self.assertEqual((self.state(task), self.shown("needs")), ("yours", []))

    def test_a_look_at_work_is_no_agent_at_work(self):
        """They asked for another reply, and then they send the first one."""
        task = self.looked(outcome="reply", agent="no")
        self.later(5)
        drafts.ask(self.store, "acme", task, "shorter", self.clock.now, "page")
        self.next()
        self.assertEqual(self.state(task), "working")
        self.writes_in(task, REPLY)
        self.assertEqual((self.state(task), self.drafts_of(task)), ("aside", ["superseded"]))

    def test_a_turn_that_begins_later_is_given_what_they_wrote_meanwhile(self):
        """They have done it themselves while the task waited for a place. The agent is told so by
        JobOS, because the quotation alone is nothing that it may go by."""
        busy = [self.hand()[0] for _ in range(AT_ONCE)]
        self.runs()
        task = self.looked()
        self.autopilot.hand_over("acme", task, None, "page")
        self.writes_in(task, "I look at it.")
        self.later(120)
        self.writes_in(task, self.SENT)
        self.ends(busy[0])
        self.assertEqual(self.runs(), [task])
        text = self.agent.texts[self.agent.begun[-1].turn]
        self.assertIn(f"\n> \n> The person, Thursday 2026-12-24 13:48:\n> {self.SENT}\n\n"
                      "The person has written there themselves since they were asked, the last "
                      "time on Thursday 2026-12-24 13:48. Where those lines say that it is done "
                      "already, change nothing: store `done`, and say in `what` that they did it "
                      "themselves.\n\n", text)

    def test_it_says_nothing_of_what_they_wrote_before_or_of_what_others_wrote_since(self):
        chat = self.chat()
        self.writes("I put them into the sheet on Mondays.", ago=7200, chat=chat)
        task = self.looked(chat=chat)
        self.asks("Mind the returns, I have sent them to you.", ago=5, chat=chat)
        self.assertEqual(self.runs(), [task])
        text = self.agent.texts[self.agent.begun[-1].turn]
        self.assertIn("> I put them into the sheet on Mondays.\n", text)
        self.assertIn("> Mind the returns, I have sent them to you.\n", text)
        self.assertNotIn("themselves since", text)

    def test_once_nobody_is_at_it_the_rest_is_theirs(self):
        task = self.looked()
        self.agent.will(task, {"outcome": "not_mine", "reason": "It takes a key."})
        self.runs()
        self.ends(task)
        self.writes_in(task, "I do it on Monday.")
        self.assertEqual((self.state(task), self.shown("needs")), ("yours", []))


class Promises(promises_case.Case):
    """A promise is the person's from the start, and no look is taken at it."""

    def setUp(self):
        super().setUp()
        self.taking = self.store.taking
        now, self.now = self.now, T0 - 60       # the meeting begins a minute after the change
        self.store.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.tmp))
        self.taking.set("acme", "by-itself")
        self.now = now

    def judged(self, task, agent="yes"):
        with self.store.transaction() as db:
            self.taking.judged(db, "acme", task, {"agent": agent, "agent_why": WHY}, self.now)

    def test_one_goes_the_same_way_once_somebody_has_said_that_an_agent_can_do_it(self):
        task = self.promise(CREW)
        self.assertEqual(self.taking.take(), [])
        self.judged(task)
        self.assertEqual(len(self.taking.take()), 1)
        self.assertEqual(self.store.tasks.task("acme", task)["state"], "working")
        self.assertIn("Handed over: an agent can do it without you (priority normal, size medium).",
                      [line["says"] for line in self.store.autopilot.log("acme")])

    def test_one_from_before_the_change_is_left_to_them_whenever_it_is_found(self):
        """The daily pass reads the meetings of two weeks."""
        self.taking.set("acme", "handed-over")
        self.taking.set("acme", "by-itself")
        self.now += 60
        self.judged(self.promise(CREW))
        self.assertEqual(self.taking.take(), [])
        self.assertEqual(self.store.autopilot.log("acme")[0]["says"], "Left to you: it is from "
                         "before the autopilot took tasks by itself.")

    def test_one_that_no_meeting_dates_counts_from_when_it_was_written_down(self):
        self.now += 60
        task = self.of_document(self.note("I'll send Ada the crew list.", "The plan", "document"))
        self.judged(task)
        self.assertEqual(len(self.taking.take()), 1)


class Forgotten(TakingCase):
    def test_what_a_look_said_goes_with_the_words_of_the_task(self):
        task = self.looked(agent="no")
        self.assertEqual(self.taking.of(task)["reason"], WHY)
        forgetting.forget_words(self.store, "acme", task, self.clock.now, "page")
        self.assertEqual((self.taking.of(task)["reason"], self.taking.of(task)["agent"]), ("", 0))

    def test_it_goes_where_nothing_else_was_said_of_the_task(self):
        task = self.looked(agent="no")
        self.store._connection.execute("UPDATE tasks SET to_do = '', what = '' WHERE id = ?",
                                       (task,))
        forgetting.forget_words(self.store, "acme", None, self.clock.now, "page")
        self.assertEqual(self.taking.of(task)["reason"], "")

    def test_it_goes_with_the_note_on_which_it_rests_until_another_look_says_it_anew(self):
        """A result of anybody else leaves the reason as it is, and has the task's own words go. So
        does a look while the autopilot is off."""
        for again, still in (("chat", ""), ("look", "It is a sum of two sheets."), ("off", "")):
            with self.subTest(again=again):
                [note, _] = self.store.notes.write("acme", {
                    "kind": "fact", "title": "Sheets", "text": "Two sheets are kept by Ada."})
                task = self.looked(outcome="missing", agent="no", rests_on=[
                    {"from": "note", "id": note["id"], "quote": "Two sheets are kept"}])
                self.assertEqual(self.taking.of(task)["reason"], WHY)
                if again != "chat":
                    self.autopilot.set("acme", on=again == "look")
                    self.later(HOUR)
                    drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
                    self.look(task, "reply", agent_why=still)
                else:
                    self.settle(task)
                self.store.notes.remove("acme", note["id"])
                self.assertEqual(self.taking.of(task)["reason"], still)

    LENGTHS = (37, 187, 25, 173, 102, 190, 74, 100, 54, 24, 80, 58, 50, 55, 186, 85, 52, 32, 52, 25,
               147, 112, 30, 140, 86, 172, 103, 58, 164, 181, 160, 169, 18, 194, 189, 148, 118, 12,
               92, 189, 88, 170, 64, 55, 134, 198, 129, 58, 9, 21, 127, 200, 148, 32, 107, 51, 90,
               64, 181, 116)
    """The lengths of what a look said of sixty tasks. The second look says it the other way
    round."""

    def test_no_copy_of_it_stays_in_the_file_of_the_records(self):
        """SQLite overwrites the words that are taken out. It also moves rows when others grow, and
        with these lengths it leaves four there, unless the table is written anew."""
        tasks = [self.task() for _ in self.LENGTHS]
        for left, right, last in (("[", "]", 1), ("<", ">", -1)):
            for number in range(len(tasks))[::last]:
                with self.store.transaction() as db:
                    self.taking.judged(db, "acme", tasks[number], {
                        "agent": "no", "agent_why": f"{left}{number:02}{right}".ljust(
                            self.LENGTHS[last * number], "x")}, self.clock.now)
        found = []
        for number in (7 * at % len(tasks) for at in range(len(tasks))):
            forgetting.forget_words(self.store, "acme", tasks[number], self.clock.now, "page")
            self.store.settle(5)
            held = (self.root / "server.db").read_bytes()
            found += [mark for mark in (f"[{number:02}]", f"<{number:02}>")
                      if mark.encode() in held]
        self.assertEqual(found, [])


class SaidByALook(TakingCase, Served):
    """What a look is asked while the autopilot is on, and what is kept of it."""

    def test_an_agent_is_told_that_the_autopilot_is_on_with_a_look_and_with_nothing_else(self):
        self.assertEqual(self.asked(), NOTHING)
        self.asks(WORK, chat=self.chat())
        self.assertEqual(self.asked(), {"look": 1, "tell": None, "rates": True})
        self.taking.set("acme", "handed-over")
        self.asks(WORK, chat=self.chat())
        self.assertEqual(self.asked()["rates"], True)

    def test_without_the_autopilot_the_answer_is_what_it_was(self):
        self.autopilot.set("acme", on=False)
        self.asks(WORK, chat=self.chat())
        self.assertEqual(self.asked(), {"look": 1, "tell": None})

    def test_without_the_autopilot_nothing_of_it_is_kept(self):
        self.autopilot.set("acme", on=False)
        for way in ("by-itself", "handed-over"):
            with self.subTest(way=way):
                self.taking.set("acme", way)
                with_it, without = self.looked(), self.looked(agent=None, agent_why=None)
                self.tasks.mine("acme", with_it, "page")
                self.assertEqual(self.store._all("SELECT * FROM autopilot_tasks"), [])
                for task in (with_it, without):
                    self.assertEqual(self.tasks.task("acme", task)["to_do"], TO_DO)

    def test_nobody_but_a_look_says_it(self):
        task = self.asks(WORK, chat=self.chat())
        no = self.refused(400, "bad_request", self.settle, task, outcome="to_do", to_do=TO_DO,
                          agent="yes")
        self.assertEqual(str(no), "A result takes tasks, outcome, what, text, choices, rests_on, "
                                  "to_do, by, waits_for, same_as, word, writer, look, seen and "
                                  "not: agent.")

    def test_the_reason_is_one_line_that_is_cut_and_turns_no_text(self):
        for given, kept in (("It\nis  there.\u202e", "It is there."), ("x" * 200, "x" * 200),
                            ("x" * 201, "x" * 197 + "..."), (None, ""), (7, "")):
            with self.subTest(given=given):
                self.assertEqual(self.taking.of(self.looked(agent_why=given))["reason"], kept)

    def test_a_reason_with_a_password_in_it_is_left_out_and_the_result_is_kept(self):
        task = self.looked(agent_why="The password is hunter2-Example-9f3!")
        self.assertEqual((self.taking.of(task)["reason"], self.taking.of(task)["agent"]), ("", 1))
        self.assertEqual(self.tasks.task("acme", task)["to_do"], TO_DO)


class TheTask(TakingCase):
    def test_the_same_reason_is_given_for_the_same_task(self):
        """Every word of the rule has a reason, and the rule gives no other word."""
        self.assertEqual(set(taking.REASONS), {"old", "yours", "no_chat", "unsure", "person",
                                               "unsaid", "made", "worked", "kept"})

    def test_what_comes_back_done_is_closed(self):
        task = self.looked()
        self.agent.will(task, DONE)
        self.runs()
        self.ends(task)
        self.assertEqual((self.state(task), self.runs()), ("closed", []))


if __name__ == "__main__":
    unittest.main()
