"""The message of the bot that a reply is ready: to whom it goes, once, and in one place only.

Which replies come together, and when, is held in `tests/test_telling_due.py`."""

import unittest
from unittest import mock

from jobos import ring
from jobos.server import telling
from jobos.server.bot import tasks
from tests.bot_case import ADMIN, KEEPER, OWNER, READER
from tests.telling_case import MEETING, REPLY, SCREEN, at
from tests.test_bot_records_tasks import DAY, Case
from tests.test_server_tasks import delivery


class Told(Case):
    """With an agent that asks for work, whose person wants a message and has named no place."""

    def setUp(self):
        super().setUp()
        self.store.looks.next("acme", False, self.now)

    def tells(self):
        """The bot looks for what is to be told, as it does every fifteen seconds, and sends it."""
        self.bots.features["tasks"].look(self.bots.desk("acme", "tasks"))
        self.deliver()

    def looked(self, number, time="09:12", **more):
        """A look at a task that has ended with a reply."""
        return super().looked(number, time, asked={"chat": f"19:{number}@x"}, **more)

    def told(self):
        """What became of the message about each look."""
        return [row["told"] for row in self.store._all("SELECT told FROM looks ORDER BY id")]

    def icon(self):
        return telling.for_the_icon(self.store, "acme", self.now)["say"]

    def of(self, who):
        return len(self.chat(who))


class Messages(Told):
    def test_the_owner_and_the_admins_get_the_card_once(self):
        self.looked(12, resting=(MEETING, SCREEN))
        self.tells()
        self.tells()
        for who in (OWNER, ADMIN):
            [shown] = self.chat(who)
            self.assertEqual((shown.marks, shown.rows, shown.quiet), (
                [("code", REPLY)], [["Copy", "Edit"], ["It is done", "Dismiss"], ["Tasks", "Menu"]],
                False))
            self.assertEqual(self.card(12, who)[1:], shown[1:])
        self.assertEqual((self.of(READER), self.of(KEEPER), self.told()), (0, 0, ["bot"]))
        self.press(OWNER, "Edit")
        self.write(OWNER, "No.")
        self.press(OWNER, "Keep it")
        self.assertEqual(self.replies(12), ["No."])

    def test_several_that_came_together_are_a_list(self):
        for number in range(1, 11):
            self.looked(number, f"09:{number:02}")
        self.tells()
        shown = self.last(OWNER)
        self.assertEqual(shown.text.split("\n")[0], "10 tasks are yours.")
        self.assertEqual(shown.text.count("A reply is ready."), 8)
        self.assertTrue(shown.text.endswith("\nand 2 more"))
        self.assertEqual((shown.rows[0], shown.rows[4:]),
                         (["1 Ada Example", "2 Ada Example"], [["Tasks", "Menu"]]))
        self.press(OWNER, "2 Ada Example")
        self.assertTrue(self.last(OWNER).text.startswith("acme, task 2. Ada Example asks, 09:02:"))
        self.assertEqual(self.told(), ["bot"] * 10)

    def test_one_with_a_password_does_not_go_out_with_it(self):
        self.asked(12, text="The password is Rutabaga-77. Is that right?")
        self.settled(12, look=self.look(12))
        self.tells()
        self.assertIn("The password is", self.last(ADMIN).text)
        self.assertNotIn("Rutabaga", repr(self.there.shown))

    def test_that_the_day_has_no_look_left(self):
        self.store.job_settings.change("acme", {"looks": 1}, "command")
        self.looked(12)
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET tries = 1")
        self.tells()
        self.assertTrue(self.last(OWNER).text.endswith(
            "That was look 1 of 1 for today. More can be asked for on the page."))

    def test_what_was_ready_before_the_bot_was_there_is_not_told(self):
        self.looked(12)
        self.now += 60
        with self.store.transaction() as db:
            db.execute("UPDATE bots SET connected_at = ?", (self.now,))
        self.now += 60
        self.tells()
        self.assertEqual((self.of(OWNER), self.told()), (0, [None]))

    def test_one_that_was_settled_meanwhile_is_not_told(self):
        self.looked(12)
        self.tasks.close("acme", 12, "done")
        self.tells()
        self.assertEqual(self.of(OWNER), 0)

    def test_it_waits_for_the_network_for_a_day(self):
        for number, later, comes in ((12, 23 * 3600, 1), (13, 25 * 3600, 1)):
            self.looked(number)
            self.bots.features["tasks"].look(self.bots.desk("acme", "tasks"))
            self.now += later
            self.deliver()
            self.assertEqual((self.of(OWNER), self.told()[-1]), (comes, "bot"))
            self.now += 60
            self.store.looks.next("acme", False, self.now)

    def test_what_is_wrong_is_told_once(self):
        self.now = at("10:00", DAY)
        for minute in range(70):
            self.now += 60
            if not minute % 5:
                start = int(self.now) - 300
                self.store.record_segment(self.client, "acme",
                                          ring.segment_name(ring.VIDEO, start), ring.VIDEO, start,
                                          10, f"{start:064x}", int(self.now))
            self.tasks.file("acme", self.client, delivery() if minute < 10 else delivery(
                ok=False, error="signed_out", detail="The words of Ada Example."))
            self.tells()
        [shown] = self.chat(OWNER)
        self.assertEqual(shown.text, (
            "acme: Teams asks you to sign in, so no message has been read since 10:10.\nThe tab of "
            'the reader stands in the group "JobOS" of your Chrome.'))
        self.assertEqual((shown.rows, self.of(READER)), ([["Tasks", "Menu"]], 0))


class OnePlace(Told):
    def test_an_agent_that_has_a_place_for_it_is_that_place(self):
        """Also while it is away, as over night. The settings of the agent name it."""
        self.looked(12)
        tell = self.store.looks.next("acme", True, self.now)["tell"]
        self.assertIn(REPLY, tell["text"])
        self.looked(13, "09:13")
        for later in (0, 60, 7200):
            self.now += later
            self.tells()
        self.assertEqual((self.of(OWNER), self.told()), (0, ["given", None]))
        self.write(OWNER, "/settings")
        self.assertTrue(self.last(OWNER).text.endswith(
            "\n\nYour agent sends the replies to the place that you have named for them, and this "
            "bot does not tell of them. With jobos hermes install acme --replies bot it does."))

    def test_the_command_for_that_names_the_agent_that_has_the_job(self):
        self.agent_has_it("acme-agent")
        self.looked(12)
        self.store.looks.next("acme", True, self.now)
        self.write(OWNER, "/settings")
        self.assertTrue(self.last(OWNER).text.endswith(
            " With jobos hermes install acme --profile acme-agent --replies bot it does."))

    def test_nothing_goes_through_telegram_where_the_person_chose_their_computer(self):
        """With `--replies here` no messenger gets a word of a chat (`docs/privacy.md`). An agent
        with an older plugin asks in the same way and does not say which it is."""
        self.looked(12)
        self.store.looks.next("acme", None, self.now)
        for later in (0, 60, 7200):
            self.now += later
            self.tells()
        self.assertEqual((self.of(OWNER), self.told()), (0, [None]))
        self.write(OWNER, "/settings")
        self.assertTrue(self.last(OWNER).text.endswith(
            "\n\nThe computer that reads your chats says when a reply is ready, and this bot does "
            "not. With jobos hermes install acme --replies bot it does."))
        self.assertEqual((self.icon(), self.told()), ([12], ["here"]))
        for _ in range(4):
            self.now += 60
            self.store.looks.next("acme", False, self.now)
        self.looked(13, "09:13")
        self.tells()
        self.assertEqual((self.of(OWNER), self.told()), (2, ["here", "bot"]))

    def test_nor_where_no_agent_has_ever_asked_for_work(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM meta WHERE key LIKE 'looks_%'")
        self.looked(12)
        self.tells()
        self.assertEqual((self.of(OWNER), self.icon()), (0, [12]))
        self.write(OWNER, "/settings")
        self.assertNotIn("reply", self.last(OWNER).text.partition("bot.")[2])

    def test_one_without_a_place_leaves_it_to_the_bot(self):
        self.store.looks.next("acme", True, self.now)
        for _ in range(4):
            self.now += 60
            self.assertIsNone(self.store.looks.next("acme", False, self.now)["tell"])
        self.looked(12)
        self.assertEqual(self.icon(), [])
        self.tells()
        self.assertEqual((self.of(OWNER), self.told(), self.icon()), (1, ["bot"], []))
        self.write(OWNER, "/settings")
        self.assertNotIn("does not tell", self.last(OWNER).text)
        self.assertIsNone(self.store.looks.next("acme", True, self.now)["tell"], "it was told")

    def test_with_the_switch_off_the_icon_tells(self):
        self.store.outbox.turn("acme", "replies", False)
        self.looked(12)
        self.tells()
        self.assertEqual((self.of(OWNER), self.told()), (0, [None]))
        self.assertEqual((self.icon(), self.told()), ([12], ["here"]))
        self.store.outbox.turn("acme", "replies", True)
        self.tells()
        self.assertEqual(self.of(OWNER), 0)

    def test_and_where_the_bot_reaches_nobody_who_may_see_it(self):
        self.store.people.blocked("acme", OWNER)
        self.store.people.blocked("acme", ADMIN)
        self.looked(12)
        self.tells()
        self.assertEqual((self.of(READER), self.icon()), (0, [12]))

    def test_an_agent_is_told_how_its_reply_comes_to_the_person(self):
        """It says so in the chat in which it wrote the reply."""
        self.asked(12)
        self.assertEqual(self.settled(12)["comes"], "message")
        self.store.outbox.turn("acme", "replies", False)
        self.asked(13, "09:13", chat="19:13@x")
        self.assertEqual(self.settled(13)["comes"], "page")

    def test_a_bot_that_fails_with_a_message_does_not_tell_it_twice(self):
        self.looked(12)
        with mock.patch.object(tasks.Tasks, "_card", side_effect=ValueError), \
                self.assertRaises(ValueError):
            self.tells()
        self.tells()
        self.assertEqual(self.of(OWNER), 0)


if __name__ == "__main__":
    unittest.main()
