"""What comes to JobOS's icon with the plan of a reader (`telling.for_the_icon`): how many tasks are
the person's to do, and of which a notice tells them that a reply is ready."""

import unittest

from jobos.server import telling
from tests.telling_case import REPLY, Looks, LooksCase
from tests.test_server_tasks import CHAT, SINCE, read, said
from tests.test_server_tasks_api import AddressCase


class IconCase(LooksCase):
    def setUp(self):
        super().setUp()
        self.store.looks.tells = False

    def icon(self, job="acme"):
        return telling.for_the_icon(self.store, job, self.clock.now)

    def say(self):
        return self.icon()["say"]

    def new(self, number):
        return self.asked(number, "09:12", chat=f"19:{number}@x")

    def looked(self, number, **more):
        return super().looked(number, "09:12", asked={"chat": f"19:{number}@x"}, **more)

    def rows(self):
        return [(row["told"], row["told_at"], row["tells"]) for row in self.store._all(
            "SELECT told, told_at, tells FROM looks ORDER BY id")]


class Front(IconCase):
    def test_it_counts_the_tasks_that_are_the_persons_to_do(self):
        """A reply that is ready, something that is missing and something to do. What is part of
        another task goes with that one."""
        for number, more in enumerate((
                {"text": REPLY}, {"outcome": "missing", "text": "the number"},
                {"outcome": "to_do", "to_do": "count"},
                {"outcome": "waiting", "waits_for": "Ben Sample"}, {"outcome": "taken"},
                {"outcome": "nothing"}), 1):
            self.settled(self.new(number), **more)
        self.new(7)
        self.assertEqual(self.icon()["front"], 3)
        self.settled(self.new(8), self.asked(9, "09:13", chat="19:8@x"), text=REPLY)
        self.assertEqual(self.icon()["front"], 4)
        self.assertEqual(self.icon("globex")["front"], 0)

    def test_without_an_agent_the_new_ones_are_the_persons_too(self):
        self.settled(self.new(1), text=REPLY)
        self.new(2)
        for ago, front in ((None, 2), (121, 2), (120, 1), (0, 1)):
            with self.subTest(ago=ago):
                self.store.looks.ago = ago
                self.assertEqual(self.icon()["front"], front)


class Say(IconCase):
    def test_the_icon_is_told_once_and_only_where_no_agent_sends(self):
        self.looked(12)
        self.store.looks.tells = True
        self.assertEqual((self.icon(), self.rows()), ({"front": 1, "say": []}, [(None, None, 0)]))
        self.store.looks.tells = False
        self.assertEqual((self.icon(), self.rows()),
                         ({"front": 1, "say": [12]}, [("here", self.clock.now, 1)]))
        self.assertEqual(self.icon(), {"front": 1, "say": []})
        self.assertIsNone(self.told(), "an agent that comes later says it once more")

    def test_two_readers_that_ask_at_once_do_not_both_say_it(self):
        self.looked(12)
        transaction, first = self.store.transaction, []

        def the_other_was_faster():
            self.store.transaction = transaction
            first.append(self.say())
            return transaction()

        self.store.transaction = the_other_was_faster
        self.assertEqual((self.say(), first), ([], [[12]]))

    def test_a_notice_is_of_a_ready_reply_alone(self):
        """The others count, and an agent that can send messages tells of them once there is one."""
        looks = [self.looked(12, outcome="missing", text="the number"),
                 self.looked(13, outcome="to_do", to_do="count")]
        self.assertEqual(self.icon(), {"front": 2, "say": []})
        self.assertEqual(self.told()["looks"], looks)

    def test_a_task_that_was_settled_is_not_named(self):
        self.looked(12)
        self.tasks.close("acme", 12, "dismissed")
        self.assertEqual(self.icon(), {"front": 0, "say": []})

    def test_what_is_ready_within_three_minutes_comes_together(self):
        look = self.look(self.new(12))
        self.looked(14)
        self.assertEqual(self.say(), [])
        self.clock.now += 100
        self.settled(12, text=REPLY, look=look)
        self.assertEqual(self.say(), [12, 14])
        self.look(self.new(15))
        self.looked(16)
        self.looked(17, why="chat")
        self.assertEqual(self.say(), [17], "the person asked for it and waits")
        self.clock.now += 180
        self.assertEqual(self.say(), [16])

    def test_a_reply_is_said_before_the_end_of_its_look(self):
        look = self.look(self.new(12), self.asked(13, "09:13", chat="19:12@x"))
        self.settled(12, text=REPLY, look=look)
        self.assertEqual((self.say(), self.say()), ([12], []))
        self.settled(13, text=REPLY, look=look)
        self.assertEqual((self.say(), self.say()), ([13], []))

    def test_what_an_agent_could_not_send_is_said_here_once_it_asks_no_more(self):
        self.looked(12)
        self.reported(self.told(), "2")
        self.clock.now += 60
        self.assertEqual((self.say(), self.say()), ([12], []))


class WithThePlan(AddressCase):
    """`GET /v1/reader/plan`, which a reader asks for each minute."""

    def setUp(self):
        super().setUp()
        self.store.looks = Looks(self.store)
        self.store.looks.tells = False
        self.deliver(read(said(5, "The count of the north shelves?")))
        [self.task] = [task["id"] for task in self.tasks.tasks("acme")]
        status, answer = self.ask("POST", "/v1/owner/jobs/acme/tasks/settle", {
            "tasks": [self.task], "outcome": "reply", "text": "It is 1,204.", "writer": "chat",
            "seen": str(SINCE + 5)})
        self.assertEqual(status, 200, answer)

    def test_the_plan_has_both_as_numbers_and_the_second_one_names_no_task(self):
        first, second = self.plan(), self.plan()
        self.assertEqual((first["front"], first["say"]), (1, [self.task]))
        self.assertEqual((second["front"], second["say"]), (1, []))
        self.assertEqual({key: first[key] for key in ("since", "force")},
                         {"since": SINCE, "force": [CHAT]})
        self.assertEqual({type(one) for one in (first["front"], *first["say"])}, {int})

    def test_a_question_that_is_refused_has_named_none(self):
        self.refused((400, "bad_request"), "GET", "/v1/reader/plan?source=mail",
                     token=self.laptop_token)
        self.assertEqual(self.plan()["say"], [self.task])

    def test_a_reader_of_another_job_is_told_nothing_of_it(self):
        theirs = self.plan(token=self.other_token)
        self.assertEqual((theirs["front"], theirs["say"]), (0, []))
        self.assertEqual(self.plan()["say"], [self.task])


if __name__ == "__main__":
    unittest.main()
