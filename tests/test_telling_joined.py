"""The way of the message about a reply through the server, from what a colleague wrote to the
report that it was sent: the looks (`jobos.server.looks`) and what is told of them
(`jobos.server.telling`) together, with nothing in the place of either."""

import unittest

from jobos import ring
from jobos.server import telling
from tests.telling_case import COUNT, REPLY, TellingCase, at


class Joined(TellingCase):
    def setUp(self):
        super().setUp()
        self.clock.now = at("09:00")
        self.recorded()

    def recorded(self):
        """The person was at the computer in the five minutes before this one."""
        start = int(self.clock.now) // ring.PERIOD * ring.PERIOD - ring.PERIOD
        self.store.record_segment(self.client, "acme", ring.segment_name(ring.VIDEO, start),
                                  ring.VIDEO, start, 100, "0" * 64, start + ring.PERIOD)

    def next(self, tells=True):
        """What an agent is given that asks for work now."""
        return self.store.looks.next("acme", tells, self.clock.now)

    def stores(self, look, *tasks, **more):
        """An agent reads what a look is given and stores something for these tasks."""
        self.settled(*tasks, look=self.given(look), **more)

    def rows(self):
        return [tuple(row) for row in self.store._all(
            "SELECT how, told, tells FROM looks ORDER BY id")]

    def test_from_a_message_to_the_report_that_it_was_sent(self):
        self.assertEqual(self.next(), {"look": None, "tell": None})
        self.clock.now = at("09:12") + 5
        self.asked(12, "09:12")
        self.assertEqual(self.next(), {"look": None, "tell": None})     # somebody may still write
        self.clock.now = at("09:13") + 10
        self.recorded()
        first = self.next()
        self.assertIsNotNone(first["look"])
        self.assertIsNone(first["tell"])
        self.assertEqual(self.tasks.task("acme", 12)["state"], "working")

        # Something else was asked by then. Its look is handed out first, and the message waits.
        self.clock.now = at("09:14")
        self.stores(first["look"], 12, text=REPLY)
        self.asked(14, "09:12", "When are the shelves free?", "Ben Sample", chat="19:ben@x")
        second = self.next()
        self.assertIsNotNone(second["look"])
        self.assertIsNone(second["tell"])
        self.clock.now = at("09:15")
        self.stores(second["look"], 14, text="On Thursday.")

        told = self.next()
        self.assertIsNone(told["look"])
        self.assertEqual((told["tell"]["looks"], told["tell"]["exact"]),
                         ([first["look"], second["look"]], [REPLY, "On Thursday."]))
        self.assertEqual(told["tell"]["text"].splitlines()[0],
                         "acme, task 12. Ada Example asks, 09:12:")
        self.assertEqual(self.rows(), [("stored", "given", 1)] * 2)
        self.assertIsNone(self.next()["tell"])

        self.store.looks.told("acme", told["tell"]["looks"], self.clock.now, "2")
        self.clock.now += 59
        self.assertIsNone(self.next()["tell"])
        self.clock.now += 1
        self.assertEqual(self.next()["tell"], told["tell"])
        self.store.looks.told("acme", told["tell"]["looks"], self.clock.now)
        self.clock.now += 600
        self.assertIsNone(self.next()["tell"])
        self.assertEqual(self.rows(), [("stored", "sent", 2)] * 2)

    def looked(self, tells):
        """A look at one message, whose reply is stored."""
        self.next(tells)
        self.clock.now = at("09:13") + 10
        self.asked(12, "09:12")
        self.recorded()
        look = self.next(tells)["look"]
        self.stores(look, 12, text=REPLY)
        return look

    def test_the_icon_is_told_where_the_agent_has_no_place(self):
        self.looked(tells=False)
        self.assertIsNone(self.next(tells=False)["tell"])
        icon = telling.for_the_icon(self.store, "acme", self.clock.now)
        self.assertEqual(icon, {"front": 1, "say": [12]})
        self.assertIsNone(self.next()["tell"])

    def test_the_one_message_is_whole(self):
        look = self.looked(tells=True)
        tell = self.next()["tell"]
        self.assertEqual((tell["looks"], tell["exact"]), ([look], [REPLY]))
        self.assertIn(f'acme, task 12. Ada Example asks, 09:12:\n"{COUNT}"\n', tell["text"])


if __name__ == "__main__":
    unittest.main()
