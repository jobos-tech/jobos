"""From the question of an agent for work to the message about what its look has stored, with the
real looks and the real messages, and nothing changed by SQL."""

import unittest

from jobos.server import drafts, telling
from tests.looks_case import DAY, HOUR, MINUTE, LooksCase, Served
from tests.replies_case import ASKED, REPLY
from tests.test_server_tasks import OTHER_CHAT


class Chain(LooksCase):
    def ask(self, tells=True):
        return self.looks.next("acme", tells, self.clock.now)

    def tell(self):
        return self.ask()["tell"]

    def told(self):
        return self.rows("told", "tells")

    def setUp(self):
        super().setUp()
        self.ask()

    def test_a_look_is_told_of_once_it_has_stored(self):
        look, task = self.at_work()
        self.assertIsNone(self.tell(), "it is at work")
        self.stores(look, task)
        tell = self.tell()
        self.assertEqual((tell["looks"], tell["exact"], set(tell)),
                         ([look], [REPLY], {"looks", "text", "exact"}))
        self.assertIsNone(self.tell(), "once")
        self.looks.told("acme", tell["looks"], self.clock.now)
        self.assertEqual(self.told(), [("sent", 1)])

    def test_one_that_could_not_be_sent_comes_twice_more_and_then_stands_in_the_list(self):
        look, task = self.at_work()
        self.stores(look, task)
        for number, wait in enumerate((0, 60, 300), 1):
            self.assertEqual(self.looks.not_sent("acme"), [])
            self.clock.now += wait
            tell = self.tell()
            self.assertEqual((tell and tell["looks"], self.told()), ([look], [("given", number)]))
            self.looks.told("acme", [look], self.clock.now, "2")
        self.later(HOUR)
        self.assertIsNone(self.tell())
        self.assertEqual(self.looks.not_sent("acme"), [task])

    def test_a_reply_before_the_end_of_its_look_has_a_message_of_its_own(self):
        """What the person answers without a number, and what the page says of a message that did
        not go, is about the task of that message alone. The look is still one of the day."""
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        tell = self.tell()
        self.assertEqual((tell["exact"], self.looks.told_last("acme")), ([REPLY], [first]))
        for wait in (60, 300):
            self.looks.told("acme", tell["looks"], self.clock.now, "2")
            self.assertEqual((self.looks.told_last("acme"), self.looks.not_sent("acme")), ([], []))
            self.clock.now += wait
            self.assertEqual(self.tell(), tell)
        self.looks.told("acme", tell["looks"], self.clock.now, "2")
        self.assertEqual(self.looks.not_sent("acme"), [first])
        self.stores(look, second, text="No.")
        tell = self.tell()
        self.assertEqual((tell["looks"], tell["exact"]), ([look], ["No."]))
        self.looks.told("acme", tell["looks"], self.clock.now)
        self.assertEqual((self.looks.told_last("acme"), self.looks.not_sent("acme")),
                         ([second], [first]))
        self.assertEqual(self.looks.today("acme", self.clock.now)["used"], 1)

    def test_a_message_of_the_end_that_did_not_go_is_not_about_what_was_told_before(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        self.looks.told("acme", self.tell()["looks"], self.clock.now)
        self.stores(look, second, text="No.")
        for wait in (60, 300, 0):
            self.looks.told("acme", self.tell()["looks"], self.clock.now, "2")
            self.clock.now += wait
        self.assertEqual(self.looks.not_sent("acme"), [second])

    def test_what_an_agent_writes_in_a_chat_goes_the_same_way(self):
        task = self.asks()
        self.next()                         # handed out, and the person asks in a chat meanwhile
        found = self.settle(task, writer="chat")
        self.assertEqual(found["comes"], "message")
        tell = self.tell()
        self.assertEqual((len(tell["looks"]), tell["exact"]), (1, [REPLY]))
        self.assertIsNone(self.tell())

    def test_a_reply_that_was_sent_back_is_told_of_anew(self):
        look, task = self.at_work()
        self.stores(look, task)
        self.assertEqual(self.tell()["looks"], [look])
        self.looks.told("acme", [look], self.clock.now)
        self.clock.now += MINUTE
        drafts.ask(self.store, "acme", task, "shorter", self.clock.now, "page")
        again = self.next()
        self.assertEqual(self.given(again)["word"]["word"], "shorter")
        self.stores(again, task, text="No.")
        tell = self.tell()
        self.assertEqual((tell["looks"], tell["exact"]), ([again], ["No."]))

    def test_one_that_waits_for_an_agent_holds_no_message_back_for_long(self):
        look, task = self.at_work()
        self.stores(look, task)
        other = self.asks(chat=OTHER_CHAT, ago=20 * MINUTE)
        self.tasks.mine("acme", other)
        self.clock.now += self.looks.numbers.asked + 1
        drafts.ask(self.store, "acme", other, None, self.clock.now, "page")
        answer = self.ask()
        self.assertIsNotNone(answer["look"])
        self.clock.now += telling.TOGETHER
        self.assertEqual(self.tell()["looks"], [look])

    def test_what_was_given_up_is_no_message_about_a_reply(self):
        look, task = self.at_work()
        for _ in range(2):
            self.later(self.looks.numbers.try_seconds)
            tell = self.ask()["tell"]
        self.assertEqual((self.rows("how"), self.states(task)), ([("given_up",)], ["yours"]))
        self.assertTrue(tell is None or tell["exact"] == [], tell)

    def test_the_icon_says_it_where_no_agent_can_send(self):
        self.clock.now += DAY
        self.there()
        self.ask(tells=False)
        look, task = self.at_work()
        self.stores(look, task)
        self.assertIsNone(self.ask(tells=False)["tell"])
        self.assertEqual(telling.for_the_icon(self.store, "acme", self.clock.now),
                         {"front": 1, "say": [task]})
        self.assertEqual(self.told(), [("here", 1)])
        self.assertEqual(telling.for_the_icon(self.store, "acme", self.clock.now)["say"], [])


class Requests(Served):
    def test_over_the_listener(self):
        path = "/v1/owner/jobs/acme/looks/next"
        self.ask("POST", path, {"tells": True})
        task = self.asks()
        _, answer = self.ask("POST", path, {"tells": True})
        look = answer["look"]
        self.ask("GET", f"/v1/owner/jobs/acme/looks/{look}")
        status, stored = self.ask("POST", "/v1/owner/jobs/acme/tasks/settle", {
            "writer": "look", "look": look, "tasks": [task], "outcome": "reply",
            "text": "No."})
        self.assertEqual((status, stored.get("left")), (200, []), stored)
        status, answer = self.ask("POST", path, {"tells": True})
        self.assertEqual((status, answer["look"], answer["tell"]["looks"], answer["tell"]["exact"]),
                         (200, None, [look], ["No."]))


if __name__ == "__main__":
    unittest.main()
