"""What the records answer of a day: which guesses the daily pass is to look at, and in numbers how
the chats were read."""

import unittest

from tests import test_server_tasks_api as served
from tests.test_server_tasks import CHAT, OTHER_CHAT, listed, own, read, said
from tests.test_tasks_own_words import COUNT, DAY, INVOICE, WritingCase

NONE = {"messages": 0, "own": 0, "mentions": 0, "named": 0, "gone": 0, "wordless": 0,
        "kinds": {"two": 0, "group": 0, "meeting": 0, "": 0}, "read_after": []}


class ToLookAt(WritingCase):
    def test_the_guesses_of_the_last_day_are_listed_with_what_he_wrote(self):
        self.deliver(read(said(1, COUNT), own(2, "sure, later today"), said(3, "Thanks!")))
        self.group(said(4, INVOICE), chat=OTHER_CHAT)
        self.put(self.filed(5, INVOICE), "aside", why="no_reply")
        self.put(self.filed(6, INVOICE), "yours")
        found = self.tasks.tasks("acme", "answered")
        self.assertEqual([(task["why"], task["text"], task["own"]) for task in found],
                         [("short", "Thanks!", None),
                          ("own_words", COUNT, {"sent": own(2)["sent"],
                                                "text": "sure, later today"})])

    def test_one_of_the_day_before_and_one_that_was_settled_are_not_among_them(self):
        self.deliver(read(said(1, "Thanks!"), said(2, "Well done."), said(3, "Very good.")))
        self.tasks.close("acme", self.task(2)["id"], "done")
        self.put(self.task(3)["id"], "closed")
        self.assertEqual(self.task(3)["why"], "short", "it is closed with the word that it had")
        self.clock.now += DAY - 1
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme", "answered")],
                         ["Thanks!"])
        self.clock.now += 1
        self.assertEqual(self.tasks.tasks("acme", "answered"), [])
        self.assertEqual(len(self.tasks.tasks("acme", "aside")), 1)

    def test_those_of_another_job_are_not(self):
        self.deliver(read(said(1, "Thanks!")), job="globex")
        self.assertEqual(self.tasks.tasks("acme", "answered"), [])


class Counted(WritingCase):
    def setUp(self):
        super().setUp()
        # The messages of the tests are sent at the beginning of the day that is counted.
        self.since = said(0)["sent"] / 1000
        self.clock.now = self.since + 60

    def counted(self, job="acme"):
        return self.tasks.counted(job, self.since)

    def test_a_job_of_which_nothing_was_read_has_none_of_anything(self):
        self.assertEqual(self.counted(), NONE)
        self.deliver(read(said(5, COUNT), kind="group"), job="globex")
        self.assertEqual(self.counted(), NONE)

    def test_a_day_in_numbers(self):
        self.deliver(read(said(5, COUNT, mentions=["User Name"]),
                          said(6, INVOICE, mentions=["Ada Example"]), said(7, INVOICE),
                          own(8, "yes", mentions=["Ada Example"]), said(9, "", author=""),
                          kind="group"),
                     read(said(5, INVOICE), chat=OTHER_CHAT, kind=""),
                     list=[listed(OTHER_CHAT, 1), listed("19:never@thread.v2", 2, kind="two")])
        self.deliver(read({**said(7, "", author=""), "gone": True}, kind="group"))
        counted = self.counted()
        self.assertEqual({key: counted[key] for key in NONE if key != "read_after"},
                         {"messages": 5, "own": 1, "mentions": 3, "named": 1, "gone": 1,
                          "wordless": 0, "kinds": {"two": 0, "group": 1, "meeting": 0, "": 1}},
                         "a chat that had no turn is not counted, nor a row without words")

    def test_what_was_sent_or_read_before_is_not_counted(self):
        self.deliver(read(said(5, COUNT, mentions=["User Name"]), own(6, "yes")))
        self.deliver(read({**said(5, "", author=""), "gone": True}))
        self.since += 3600
        self.assertEqual(self.counted(), NONE)

    def test_a_message_that_shows_no_words_is_counted_once_it_is_five_minutes_old(self):
        """Until then the page can still be drawing it. One of his own, one that was there before
        the reader and one whose author is not seen either are none."""
        self.deliver(read(said(5, ""), own(6, ""), said(7, "", context=True),
                          said(8, "", author=" "), said(9, COUNT)))
        self.clock.now = self.since + 300
        self.assertEqual(self.counted()["wordless"], 0)
        self.clock.now += 1
        self.assertEqual((self.counted()["wordless"], self.counted()["messages"]), (1, 1))
        self.assertEqual(self.counted("globex")["wordless"], 0)
        self.since += 1
        self.assertEqual(self.counted()["wordless"], 0, "it was sent before that")

    def test_one_whose_words_come_later_is_a_message_like_any_other(self):
        self.deliver(read(said(5, "")))
        self.clock.now += 600
        self.assertEqual(self.deliver(read(said(5, INVOICE)))["filed"], 1)
        self.assertEqual((self.counted()["wordless"], self.counted()["messages"]), (0, 1))

    def test_one_that_was_deleted_is_not_counted(self):
        """Whether it was read before that or not. It closes no task, and is none of the messages
        that were found deleted, because it was never one that was read."""
        gone = {**said(5, "", author=""), "gone": True}
        self.deliver(read(said(5, "")))
        self.clock.now += 600
        self.assertEqual(self.counted()["wordless"], 1)
        for _ in range(2):
            self.assertEqual(self.deliver(read(gone))["closed"], 0)
            self.assertEqual((self.counted()["wordless"], self.counted()["gone"]), (0, 0))
        self.assertEqual(self.deliver(read(said(5, INVOICE)))["filed"], 1, "its words came back")
        self.deliver(read(gone, chat=OTHER_CHAT))
        self.assertEqual((self.counted()["wordless"], self.counted()["gone"]), (0, 0))

    def test_how_long_it_took_from_the_sending_to_the_task(self):
        """Half of ten messages took five seconds at the most, and nine of them nine."""
        for number in range(1, 11):
            self.clock.now = self.since + 100 + number
            self.deliver(read(said(100_000, COUNT), chat=f"19:{number}@thread.v2"))
        self.assertEqual(self.counted()["read_after"], [5.0, 9.0])
        self.clock.now += 1000
        for number in (1, 2):
            chat = f"19:{number}@thread.v2"
            self.put(self.task(100_000, chat)["id"], "working")
            self.deliver(read(own(200_000, "yes"), said(100_000, COUNT + " Now?"), chat=chat))
            self.assertEqual(self.task(100_000, chat)["version"], 2)
        self.assertEqual(self.counted()["read_after"], [5.0, 9.0],
                         "his own messages and an edit say nothing of it")

    def test_of_one_message_both_numbers_are_its_own(self):
        self.deliver(read(said(10_000, COUNT)))
        self.assertEqual(self.counted()["read_after"], [50.0, 50.0])

    def test_a_clock_that_is_behind_makes_no_message_read_before_it_was_sent(self):
        self.deliver(read(said(90_000, COUNT)))
        self.assertEqual(self.counted()["read_after"], [0.0, 0.0])


class TheRequest(served.OwnerCase):
    def test_the_list_of_the_guesses_is_asked_for_as_a_state_is(self):
        self.deliver(read(said(5, "Thanks!"), said(6, COUNT), chat=CHAT))
        self.assertEqual([task["text"] for task in self.listing("?state=answered")], ["Thanks!"])


if __name__ == "__main__":
    unittest.main()
