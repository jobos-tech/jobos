"""What the person is told when something is wrong (`telling.due`): that their agent stores nothing,
and that nothing is read of their chats. Without it a silence would look like a quiet day."""

import unittest

from tests.telling_case import OTHER_CHAT, LooksCase, at
from tests.test_server_tasks import delivery

SIGN_IN = """\
acme: Teams asks you to sign in, so no message has been read since 10:40.
The tab of the reader stands in the group "JobOS" of your Chrome."""

SILENT = """\
acme: your agent has written nothing for three messages since 10:40. "jobos hermes status" says \
what is known."""


class Reader(LooksCase):
    """A reader that delivers its error once a minute."""

    def passes(self, time, error="", client=None, days=0):
        """A pass of the reader ends at this time. With `error` it read nothing."""
        self.now(time, days)
        self.tasks.file("acme", client or self.client, delivery(
            ok=not error, error=error, detail="The words of Ada Example." if error else ""))

    def fails(self, first, last, error="signed_out", days=0):
        for moment in range(at(first, days), at(last, days) + 1, 60):
            self.clock.now = moment
            self.tasks.file("acme", self.client, delivery(
                ok=False, error=error, detail="The words of Ada Example."))

    def test_a_fault_is_told_once_and_only_while_he_is_there(self):
        self.recorded("10:00", "11:10")
        self.passes("10:40")
        self.fails("10:41", "11:09")
        self.assertIsNone(self.told())
        self.now("11:10")
        self.assertEqual(self.told(), {"looks": [], "text": SIGN_IN, "exact": [],
                                       "fault": at("10:40")})
        self.recorded("11:10", "12:00")
        self.fails("11:10", "12:00")
        self.assertIsNone(self.told())

        self.passes("12:01")            # it works again, and the next time is another fault
        self.recorded("12:00", "12:35")
        self.fails("12:02", "12:31")
        self.assertIn("no message has been read since 12:01.", self.told()["text"])

    def test_in_the_evening_nobody_is_told_of_a_browser_that_they_closed(self):
        """Nor in the morning before they opened it again: half an hour of work goes by first."""
        self.recorded("17:00", "18:00")
        self.passes("17:55")
        self.fails("17:56", "18:40", "not_connected")
        for time in ("18:25", "18:30", "18:40"):
            self.now(time)
            self.assertIsNone(self.told())
        for first, last in (("08:00", "08:05"), ("08:05", "08:25")):
            self.recorded(first, last, days=1)
            self.fails(first, last, "not_connected", days=1)
            self.assertIsNone(self.told())
        self.recorded("08:25", "08:30", days=1)
        self.fails("08:26", "08:30", "not_connected", days=1)
        self.assertEqual(self.told()["text"], "\n".join((
            "acme: your Chrome is closed or does not answer, so no message has been read since "
            "Tuesday 17:55.", "The page of JobOS says more, under Tasks.")))

    def test_one_recording_can_be_missing_from_the_half_hour(self):
        """The last one is delivered some seconds after it has ended."""
        self.recorded("10:35", "11:05")
        self.passes("10:40")
        self.fails("10:41", "11:09")
        self.now("11:10")
        self.assertEqual(self.told()["text"], SIGN_IN)

    def test_another_fault_has_other_words_and_none_of_the_reader(self):
        """What the reader says of it can hold the words of a page."""
        self.recorded("10:00", "11:10")
        self.passes("10:40")
        self.fails("10:41", "11:09", "script")
        self.now("11:10")
        self.assertEqual(self.told()["text"], "\n".join((
            "acme: the reader of your chats does not work, so no message has been read since "
            "10:40.", "The page of JobOS says more, under Tasks.")))

    def test_a_reader_that_never_read_anything_is_told_of_too(self):
        self.recorded("10:00", "11:20")
        self.fails("10:41", "11:12")
        self.assertIsNone(self.told())      # the third in a row came at 10:43
        self.now("11:13")
        self.assertEqual(self.told()["text"].splitlines()[0],
                         "acme: Teams asks you to sign in, so no message has been read yet.")
        self.assertIsNone(self.told())

    def test_nothing_is_wrong_where_another_computer_reads(self):
        other = self.store.pair(self.store.invite("acme"), "laptop", "linux")[0].id
        self.recorded("10:00", "11:10")
        self.passes("10:40")
        self.fails("10:41", "11:09")
        self.passes("11:05", client=other)
        self.now("11:10")
        self.assertIsNone(self.told())

    def test_a_pass_that_failed_once_or_through_nobodys_fault_is_none(self):
        self.recorded("10:00", "11:20")
        self.passes("10:40")
        self.fails("10:41", "11:09", "shown")
        self.now("11:10")
        self.assertIsNone(self.told())
        self.fails("11:11", "11:12")
        self.assertIsNone(self.told())
        self.fails("11:13", "11:13")
        self.assertEqual(self.told()["text"], SIGN_IN)

    def test_a_reader_that_was_switched_off_is_no_fault(self):
        self.recorded("10:00", "11:10")
        self.passes("10:40")
        self.fails("10:41", "11:05")
        self.now("11:10")
        self.assertIsNone(self.told())
        self.clock.now -= 1
        self.fails("11:06", "11:06")
        self.now("11:10")
        self.assertEqual(self.told()["text"], SIGN_IN)

    def test_what_is_ready_goes_first(self):
        self.recorded("10:00", "11:10")
        look = self.looked(12, "10:39")
        self.passes("10:40")
        self.fails("10:41", "11:10")
        self.assertEqual(self.told()["looks"], [look])
        self.assertEqual(self.told()["text"], SIGN_IN)


class Agent(LooksCase):
    """An agent whose looks are given up, because no model answers."""

    def setUp(self):
        super().setUp()
        self.recorded("10:00", "12:30")

    def gives_up(self, number, began, ended, *others, why="rule"):
        """A look at a task that is given up after two tries."""
        self.now(began)
        if number not in [task["id"] for task in self.tasks.tasks("acme")]:
            self.asked(number, began, chat=f"19:{number}@x")
        look = self.look(number, *others, why=why)
        self.now(ended)
        return self.given_up(look)

    def three(self):
        return [self.gives_up(12, "10:40", "11:00"), self.gives_up(13, "10:50", "11:10"),
                self.gives_up(14, "11:00", "11:20")]

    def test_three_looks_in_a_row_that_stored_nothing_are_told_once(self):
        first = [self.gives_up(12, "10:40", "11:00"), self.gives_up(13, "10:50", "11:10")]
        self.assertIsNone(self.told())
        looks = [*first, self.gives_up(14, "11:00", "11:20")]
        self.assertEqual(self.told(), {"looks": looks, "text": SILENT, "exact": []})
        self.assertIsNone(self.told())
        self.gives_up(15, "11:20", "11:40")
        self.assertIsNone(self.told())

        self.looked(16, "11:41", asked={"chat": OTHER_CHAT})     # it writes again
        self.told()
        for number, minutes in ((17, 45), (18, 46), (19, 47)):
            self.gives_up(number, f"11:{minutes}", f"12:{minutes - 40:02}")
        self.assertIn("for three messages since 11:45.", self.told()["text"])

    def test_a_look_that_the_person_was_faster_than_is_none_of_three(self):
        self.gives_up(12, "10:40", "11:00")
        self.gives_up(13, "10:50", "11:10")
        self.look(self.asked(14, "11:11", chat=OTHER_CHAT))
        self.now("11:20")
        self.tasks.mine("acme", 14)
        self.assertIsNone(self.told())

    def test_only_while_he_is_there(self):
        looks = self.three()
        for time, days in (("13:10", 0), ("08:00", 1)):
            self.now(time, days)
            self.assertIsNone(self.told())
        self.recorded("08:00", "08:30", days=1)
        self.now("08:30", 1)
        tell = self.told()
        self.assertEqual(tell["looks"], looks)
        self.assertIn(" since Tuesday 10:40.", tell["text"])

    def test_one_that_could_not_be_sent_comes_again(self):
        self.three()
        tell = self.told()
        self.reported(tell, "2")
        self.clock.now += 59
        self.assertIsNone(self.told())
        self.clock.now += 1
        self.assertEqual(self.told(), tell)

    def test_a_look_that_stored_something_ends_the_row(self):
        """Also one that was given up because of another of its tasks. One that the person was
        faster than, and what an agent wrote in a chat, say nothing of the looks."""
        for between, breaks in (("overtaken", False), ("chat", False), ("stored", True),
                                ("given_up", True)):
            with self.subTest(between=between):
                with self.store.transaction() as db:
                    db.execute("DELETE FROM looks")
                first = 20 * (1 + len(self.tasks.tasks("acme")))
                for number in (first, first + 1):
                    self.gives_up(number, "10:40", "11:00")
                self.now("11:05")
                chat = f"19:{first + 2}@x"
                its = [self.asked(first + 2, "11:04", chat=chat)]
                if between == "given_up":
                    its.append(self.asked(first + 3, "11:05", chat=chat))
                look = None if between == "chat" else self.look(*its)
                if between != "overtaken":
                    self.settled(first + 2, text="Yes.", look=look)
                if between == "given_up":
                    self.now("11:08")
                    self.given_up(look)
                self.tasks.close("acme", first + 2, "dismissed")
                self.assertEqual(self.store.looks.of("acme", look or self.newest())["how"],
                                 "stored" if between == "chat" else between)
                self.gives_up(first + 4, "11:10", "11:20")
                self.gives_up(first + 5, "11:20", "11:30")
                self.assertEqual(self.told() is None, breaks)

    def test_it_counts_the_messages_and_not_the_looks(self):
        self.three()
        self.asked(15, "11:21", chat="19:14@x")
        self.gives_up(14, "11:21", "11:41", 15, why="asked")
        self.assertIn(" for four messages since 10:40.", self.told()["text"])
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET tasks = '[12]', told = NULL")
        self.assertIn(" for one message since 10:40.", self.told()["text"])
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET tasks = ?, told = NULL", (str(list(range(1, 14))),))
        self.assertIn(" for 13 messages since 10:40.", self.told()["text"])

    def test_nothing_is_said_of_another_job_or_of_looks_of_last_week(self):
        self.three()
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET job = 'globex'")
        self.assertIsNone(self.told())
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET job = 'acme'")
        self.recorded("10:40", "11:30", days=3)
        self.now("11:20", 3)
        self.clock.now += 1
        self.assertIsNone(self.told())
        self.clock.now -= 1
        self.assertIsNotNone(self.told())


if __name__ == "__main__":
    unittest.main()
