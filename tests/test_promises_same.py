"""Two open tasks that are the same thing as one line of the list (`Tasks.same`), because the person
says so: which one leads, where the other goes, and how they are parted again."""

import unittest

from jobos.server import changes
from jobos.server.tasks import TasksError
from tests.promises_case import ASKED, CREW, OTHER_CHAT, Case, message
from tests.test_promises_requests import Requested


class Same(Case):
    def setUp(self):
        super().setUp()
        self.asked_for, self.number = self.asks(), self.promise()

    def joins(self, task: int, other: int | None) -> int:
        """The number of the task that leads once the person has said so."""
        return self.tasks.same("acme", task, other, "page")["id"]

    def lines(self) -> list[tuple[str, str]]:
        return [(line["what"], line["name"]) for line in reversed(self.store.changes.listed("acme"))
                if line["what"].startswith("task_")]


class Joined(Same):
    def test_a_promise_and_the_message_that_asks_for_it_are_one_line_and_can_be_parted(self):
        """The message leads, whichever of the two is named first, because it has the chat."""
        for one, other in ((self.number, self.asked_for), (self.asked_for, self.number)):
            with self.subTest(named=one):
                self.assertEqual(self.joins(one, other), self.asked_for)
                self.assertEqual(self.open(), [self.asked_for])
                self.assertEqual(self.of(self.number, "part_of", "state", "text"), {
                    "part_of": self.asked_for, "state": "new", "text": CREW["text"]})
                self.assertEqual(self.joins(one, None), one)
                self.assertEqual(self.open(), [self.asked_for, self.number])
                self.assertEqual((self.of(self.asked_for, "state"), self.of(self.number, "state")),
                                 ({"state": "new"}, {"state": "yours"}))
        self.assertEqual(self.lines(), [
            ("task_joined", f"{self.asked_for} and {self.number}"),
            ("task_parted", str(self.number))] * 2)
        self.assertEqual(changes.WHAT["task_joined"].format(self.lines()[0][1]),
                         f"joined the tasks {self.asked_for} and {self.number}")

    def test_of_two_messages_the_older_one_leads_and_of_two_promises_the_first(self):
        newer, later = self.asks(90, chat=OTHER_CHAT), self.promise({**CREW, "text": "The names."})
        self.assertEqual(self.joins(newer, self.asked_for), self.asked_for)
        self.assertEqual(self.joins(later, self.number), self.number)
        self.assertEqual((self.open(), self.of(later, "state")),
                         ([self.asked_for, self.number], {"state": "yours"}))

    def test_what_is_so_already_stays_and_leaves_no_line(self):
        self.settles(self.asked_for, outcome="reply", same_as=self.number)
        before = self.table("tasks"), self.table("drafts")
        for one, other in ((self.asked_for, self.number), (self.number, self.asked_for)):
            self.assertEqual(self.joins(one, other), self.asked_for)
        self.assertEqual(self.joins(self.asks(90, chat=OTHER_CHAT), None), self.open()[0])
        self.assertEqual((self.table("tasks")[:2], self.table("drafts"), self.lines()),
                         (*before, []))

    def test_two_that_an_agent_has_joined_the_other_way_round_stay_so(self):
        """The older one is part of the newer there, and the person says nothing new."""
        newer = self.asks(90, chat=OTHER_CHAT)
        self.settles(newer, outcome="reply", same_as=self.asked_for)
        self.assertEqual((self.joins(self.asked_for, newer), self.joins(newer, self.asked_for)),
                         (newer, newer))
        self.assertEqual(self.of(newer, "state", "draft"),
                         {"state": "ready", "draft": "You have it by Friday."})

    def test_what_is_part_of_one_goes_along_and_nothing_is_part_of_a_part(self):
        newer = self.asks(90, chat=OTHER_CHAT)
        self.joins(newer, self.number)
        self.assertEqual(self.joins(newer, self.asked_for), self.asked_for)
        self.assertEqual([self.of(task, "part_of") for task in (newer, self.number)],
                         [{"part_of": self.asked_for}] * 2)

    def test_the_same_as_a_part_is_the_same_as_what_leads_it(self):
        newer = self.asks(90, chat=OTHER_CHAT)
        self.joins(self.asked_for, self.number)
        self.assertEqual(self.joins(newer, self.number), self.asked_for)
        self.assertEqual(self.open(), [self.asked_for])

    def test_a_part_that_is_the_same_as_a_third_one_leaves_the_first(self):
        """The person speaks of that part, and of nothing else that stands with it."""
        newer = self.asks(90, chat=OTHER_CHAT)
        self.joins(self.asked_for, self.number)
        self.assertEqual(self.joins(self.number, newer), newer)
        self.assertEqual((self.open(), self.of(self.number, "part_of")),
                         ([newer, self.asked_for], {"part_of": newer}))

    def test_a_message_that_leaves_another_one_to_lead_a_third_waits_for_an_agent(self):
        """The reply that stood at the first one was one to both, and it has none of its own."""
        first, last = self.asks(30, chat=OTHER_CHAT), self.asks(90, chat="19:ghi@thread.v2")
        self.settles(first, outcome="reply", same_as=self.asked_for)
        self.assertEqual(self.joins(self.asked_for, last), self.asked_for)
        self.assertEqual([self.of(task, "state", "part_of") for task in (self.asked_for, last)], [
            {"state": "new", "part_of": None}, {"state": "new", "part_of": self.asked_for}])
        self.assertEqual(self.of(first, "state"), {"state": "ready"})


class WhereItGoes(Same):
    def test_the_reply_at_the_leading_one_still_awaits_the_person(self):
        self.settles(self.asked_for, outcome="reply")
        self.joins(self.number, self.asked_for)
        self.assertEqual(self.of(self.asked_for, "state", "draft"),
                         {"state": "ready", "draft": "You have it by Friday."})
        self.assertEqual(self.of(self.number, "state"), {"state": "ready"})

    def test_a_reply_at_the_other_one_awaits_nobody(self):
        """There is one reply to both, and it is that of the task that leads."""
        newer = self.asks(90, chat=OTHER_CHAT)
        self.settles(newer, outcome="reply")
        self.joins(newer, self.asked_for)
        self.assertEqual((self.of(newer, "state", "draft"), self.of(self.asked_for, "state")),
                         ({"state": "new", "draft": None}, {"state": "new"}))
        self.assertEqual([one["state"] for one in self.tasks.task("acme", newer)["drafts"]],
                         ["superseded"])

    def test_of_two_replies_the_one_at_the_leading_task_is_left(self):
        newer = self.asks(90, chat=OTHER_CHAT)
        self.settles(newer, outcome="reply", text="It is on its way.")
        self.settles(self.asked_for, outcome="reply")
        self.joins(newer, self.asked_for)
        self.assertEqual([(self.of(task, "state", "draft"),
                           [one["state"] for one in self.tasks.task("acme", task)["drafts"]])
                          for task in (self.asked_for, newer)], [
            ({"state": "ready", "draft": "You have it by Friday."}, ["ready"]),
            ({"state": "ready", "draft": None}, ["superseded"])])

    def test_each_keeps_what_was_said_of_it_and_has_it_when_they_are_parted(self):
        """What there is to do rests on something, and goes with that. A copy at the other one would
        stay."""
        self.settles(self.number, to_do="Mail the roster.", by="2026-03-20")
        self.joins(self.asked_for, self.number)
        self.assertEqual(self.of(self.asked_for, "to_do", "by"), {"to_do": "", "by": None})
        self.joins(self.asked_for, None)
        self.assertEqual(self.of(self.number, "state", "to_do", "by"),
                         {"state": "yours", "to_do": "Mail the roster.", "by": "2026-03-20"})

    def test_whom_the_person_waits_for_holds_for_both(self):
        self.settles(self.asked_for, outcome="waiting", waits_for="Cleo Sample")
        self.joins(self.asked_for, self.number)
        self.assertEqual(self.of(self.number, "state", "whom"),
                         {"state": "waiting", "whom": "Cleo Sample"})

    def test_a_look_at_the_leading_one_goes_on_and_one_at_the_other_has_nothing_left(self):
        self.looked_for()
        first = self.asks(self.now - 1773483300, chat=OTHER_CHAT)
        self.now += 120
        look = self.looks()
        self.assertEqual(self.look_at(look), [first])
        self.joins(self.number, first)
        self.assertEqual(self.store.looks.left(self.store.looks.of("acme", look)), [first])
        self.assertEqual(self.of(self.number, "state"), {"state": "working"})
        self.joins(first, self.asked_for)
        self.assertEqual(self.store.looks.of("acme", look)["how"], "overtaken")
        self.assertEqual(self.of(first, "state", "part_of"),
                         {"state": "new", "part_of": self.asked_for})

    def test_a_look_that_has_both_has_the_one_no_more_that_is_parted(self):
        """It would join them again, against the word of the person."""
        self.looked_for()
        first, second = (self.asks(self.now - 1773483300 + place, text)
                         for place, text in enumerate(("Which list is it?", "And whose names?")))
        self.joins(first, second)
        self.now += 120
        look = self.looks()
        self.assertEqual(self.look_at(look), [first, second])
        self.joins(second, None)
        self.assertEqual(self.store.looks.left(self.store.looks.of("acme", look)), [first])
        self.assertEqual([self.of(task, "state", "part_of") for task in (first, second)], [
            {"state": "working", "part_of": None}, {"state": "new", "part_of": None}])

    def test_the_work_on_a_promise_is_the_work_on_the_message_that_it_is_part_of(self):
        """An agent that asks for the promise is given that message with its reply."""
        self.settles(self.asked_for, outcome="reply")
        self.joins(self.asked_for, self.number)
        for named in ((self.number,), (self.number, self.asked_for)):
            with self.subTest(named=named):
                answer = self.settles(*named, outcome="taken")
                self.assertEqual((answer["stored"], [one["task"] for one in answer["to_send"]]),
                                 ([self.asked_for], [self.asked_for]))
                self.assertEqual(self.of(self.number, "state", "part_of"),
                                 {"state": "ready", "part_of": self.asked_for})
        self.settles(self.asked_for, outcome="to_do", to_do="Send it.")
        self.assertIsNone(self.settles(self.number, outcome="taken")["to_send"])
        self.assertEqual([self.of(task, "state") for task in (self.asked_for, self.number)],
                         [{"state": "working"}] * 2)

    def test_what_is_to_be_done_for_one_keeps_both_when_the_other_is_answered(self):
        """It was said of the newer message, and the person has only written to the older one."""
        newer = self.asks(90, "Can you count the names too?")
        self.settles(newer, to_do="Count the names.")
        self.joins(newer, self.asked_for)
        self.answers()
        self.assertEqual((self.of(self.asked_for, "state"), self.of(newer, "state", "to_do")),
                         ({"state": "yours"}, {"state": "yours", "to_do": "Count the names."}))
        self.answers(150, "Here it is.", quote=f"Ada Example\n{ASKED}")
        self.assertEqual([self.of(task, "state", "part_of") for task in (self.asked_for, newer)], [
            {"state": "yours", "part_of": None}, {"state": "yours", "part_of": self.asked_for}])

    def test_what_is_to_be_done_for_a_promise_keeps_no_message(self):
        """The promise is a line of its own once the message is answered."""
        self.settles(self.number, to_do="Mail the roster.")
        self.joins(self.asked_for, self.number)
        self.answers()
        self.assertEqual((self.open(), self.of(self.asked_for, "state")),
                         ([self.number], {"state": "aside"}))

    def test_promises_that_were_one_thing_with_a_message_are_one_line_without_it(self):
        """The person would owe the same thing twice otherwise."""
        others = [self.promise({**CREW, "text": text}) for text in ("The names.", "The roster.")]
        for task in (*others, self.number):
            self.joins(task, self.asked_for)
        self.answers()
        self.assertEqual((self.open(), [self.of(task, "state", "part_of")
                                        for task in (self.number, *others)]), ([self.number], [
            {"state": "yours", "part_of": None}, *[
                {"state": "yours", "part_of": self.number}] * 2]))

    def test_messages_that_are_parted_wait_for_an_agent_where_they_had_one_reply(self):
        """That was a reply to both. The task that leads keeps it."""
        newer = self.asks(90, chat=OTHER_CHAT)
        self.settles(self.asked_for, outcome="reply", same_as=newer)
        self.joins(self.asked_for, self.number)
        self.assertEqual(self.joins(self.asked_for, None), self.asked_for)
        self.assertEqual([self.of(task, "state", "part_of") for task in
                          (self.asked_for, newer, self.number)], [
            {"state": "ready", "part_of": None}, {"state": "new", "part_of": None},
            {"state": "yours", "part_of": None}])
        self.assertEqual(self.lines()[1:], [("task_parted", str(self.number)),
                                            ("task_parted", str(newer))])

    def test_one_that_waits_for_somebody_still_does_when_it_is_parted(self):
        newer = self.asks(90, chat=OTHER_CHAT)
        self.joins(self.asked_for, newer)
        self.settles(self.asked_for, outcome="waiting", waits_for="Cleo Sample")
        self.joins(newer, None)
        self.assertEqual(self.of(newer, "state", "whom", "part_of"),
                         {"state": "waiting", "whom": "Cleo Sample", "part_of": None})


class Refused(Same):
    def refused(self, code: str, task: int, other) -> str:
        before = self.table("tasks"), self.table("changes")
        with self.assertRaises(TasksError) as caught:
            self.joins(task, other)
        self.assertEqual((caught.exception.code, self.table("tasks"), self.table("changes")),
                         (code, *before))
        return str(caught.exception)

    def test_what_is_no_other_task(self):
        for other in (self.number, "5", 5.0, True, "", [5]):
            with self.subTest(other=other):
                self.refused("bad_request", self.number, other)
        self.refused("not_found", self.number, 99)
        self.refused("not_found", 99, self.number)

    def test_one_that_is_off_the_list(self):
        """Neither is it brought back with that, nor is the other one hidden behind it."""
        answered = self.asks(chat=OTHER_CHAT)
        self.answers(chat=OTHER_CHAT)
        self.tasks.close("acme", self.asked_for, "done")
        for gone, state in ((answered, "aside"), (self.asked_for, "closed")):
            self.assertEqual(self.of(gone, "state"), {"state": state})
            for one, other in ((gone, self.number), (self.number, gone), (gone, None)):
                with self.subTest(state=state, named=one, other=other):
                    self.assertIn(f"Task {gone} is off the list",
                                  self.refused("not_allowed", one, other))

    def test_one_of_another_job(self):
        tower = self.globex()
        theirs = self.wrote(message(60, ASKED), job="globex", client=tower)["id"]
        self.refused("not_found", self.number, theirs)


class Asked(Requested):
    def test_the_request_joins_and_parts_and_answers_the_task_that_leads(self):
        asked, number = self.asks(), self.promise()
        status, answer = self.post(f"tasks/{number}/same", {"as": asked})
        self.assertEqual((status, answer["task"]["id"]), (200, asked))
        self.assertEqual(answer["task"]["promised"]["statement"], self.noted["id"])
        status, answer = self.post(f"tasks/{number}/same", {"as": None})
        self.assertEqual((status, answer["task"]["id"], answer["task"]["part_of"]),
                         (200, number, None))

    def test_a_request_that_does_not_say_as_what_parts_nothing(self):
        asked, number = self.asks(), self.promise()
        self.tasks.same("acme", asked, number)
        for body in ({}, {"as": str(asked)}, {"same": None}):
            with self.subTest(body=body):
                status, answer = self.post(f"tasks/{number}/same", body)
                self.assertEqual((status, answer["error"]), (400, "bad_request"))
        self.assertEqual(self.open(), [asked])


if __name__ == "__main__":
    unittest.main()
