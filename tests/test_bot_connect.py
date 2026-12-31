"""Connecting a bot: whose token it is, who becomes its owner, and what is left where it fails."""

import os
import stat
import unittest
from unittest import mock

from jobos import files
from jobos.server.bot import connecting, people
from jobos.server.bot.connecting import Connecting
from jobos.server.bot.feature import Person
from jobos.server.refused import Refused
from tests import telegram_stand_in
from tests.bot_case import NAMES, OWNER, READER, STRANGER, BotCase
from tests.telegram_stand_in import READ_BY_ANOTHER, TOKEN, refusal

SECRET = TOKEN.partition(":")[2]


class Case(BotCase):
    has_bot = False

    def connecting(self, token=TOKEN, job="acme"):
        there = Connecting(self.store, self.dirs, job, token, self.there.address)
        self.addCleanup(there.close)
        return there

    def refused(self, code, work, *given):
        with self.assertRaises(Refused) as caught:
            work(*given)
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual((self.store.people.bots(), self.token()), ([], None))
        return str(caught.exception)

    def token(self):
        try:
            return people.token_file(self.dirs, "acme").read_text()
        except FileNotFoundError:
            return None


class Connect(Case):
    def test_whoever_says_that_it_is_them_is_the_owner(self):
        there = self.connecting(f"  {TOKEN}\n")
        self.assertEqual(there.link, f"https://t.me/{telegram_stand_in.NAME}")
        self.assertEqual(there.look(0), [])
        self.there.writes(STRANGER, "/start", *NAMES[STRANGER])
        self.there.writes(OWNER, "/start", *NAMES[OWNER])
        self.there.writes(OWNER, "Hello", *NAMES[OWNER])
        eve, maria = there.look(0)
        self.assertEqual((eve.name, maria), ("Eve", Person(OWNER, "Maria", "owner", "maria")))
        self.assertEqual((self.store.people.bots(), self.token()), ([], None))
        there.confirm(maria)
        bot = self.store.people.bot("acme")
        self.assertEqual((bot.number, bot.name), (1234567890, telegram_stand_in.NAME))
        self.assertEqual(self.store.people.all("acme"), [maria])
        self.assertEqual(self.token(), TOKEN + "\n")
        self.assertEqual(self.store.people.first("acme"), 4)
        self.assertEqual([line["what"] for line in self.store.changes.listed("acme")],
                         ["bot_connected"])

    def test_each_who_writes_is_asked_about_once(self):
        there = self.connecting()
        for _ in range(2):
            self.there.writes(STRANGER, "/start", *NAMES[STRANGER])
            found = there.look(0)
        self.assertEqual(found, [])

    def test_what_was_there_before_is_of_an_earlier_connection(self):
        """Groups count their messages by themselves, and the bot is in none."""
        there = self.connecting()
        self.there.writes(OWNER, "/start", *NAMES[OWNER])
        self.there.writes(OWNER, "Hello", *NAMES[OWNER], chat={"id": -100, "type": "supergroup"},
                          message_id=90210)
        [maria] = there.look(0)
        self.there.writes(STRANGER, "/start", *NAMES[STRANGER])
        there.look(0)
        there.confirm(maria)
        newest = 102 + 1        # the stand-in counts from 100, and the group took a number of it
        self.assertEqual([self.store.people.is_earlier("acme", number)
                          for number in (1, newest - 1, newest + 1, 90210)],
                         [True, True, False, False])
        self.store.people.disconnect("acme")
        self.assertFalse(self.store.people.is_earlier("acme", 1))

    def test_a_group_is_nobody(self):
        there = self.connecting()
        self.there.writes(OWNER, "/start", chat={"id": -5, "type": "group"})
        self.assertEqual(there.look(0), [])

    def test_the_name_of_somebody_is_one_line_without_signs_for_the_terminal(self):
        there = self.connecting()
        self.there.writes(STRANGER, "/start", "Eve\x1b[2J\n\u202eevE  ", "")
        self.assertEqual([one.name for one in there.look(0)], ["Eve [2J evE"])

    @unittest.skipIf(files.WINDOWS, "Windows has no mode bits, and the directory is the account's")
    def test_the_token_is_for_the_account_alone(self):
        self.addCleanup(os.umask, os.umask(0o002))
        self.connecting().confirm(Person(OWNER, "Maria", "owner"))
        file = people.token_file(self.dirs, "acme")
        self.assertEqual((stat.S_IMODE(file.stat().st_mode), stat.S_IMODE(
            file.parent.stat().st_mode)), (0o600, 0o700))

    def test_the_bot_offers_its_commands_and_works_where_it_cannot(self):
        there = self.connecting()
        self.there.answers["setMyCommands"] = [refusal(500, "Internal Server Error")]
        with self.assertLogs("jobos.server.bot", "ERROR"):
            there.confirm(Person(OWNER, "Maria", "owner"))
        self.assertIsNotNone(self.store.people.bot("acme"))
        [asked] = self.there.of("setMyCommands")
        self.assertEqual([one["command"] for one in asked["commands"]],
                         [*connecting.COMMANDS])

    def test_the_owner_hears_of_it_on_the_phone(self):
        there = self.connecting()
        owner = Person(OWNER, "Maria", "owner")
        there.confirm(owner)
        there.welcome(self.bots, owner)
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).rows),
                         ("This is the bot of Acme Ltd in JobOS, and you are its owner.",
                          [["Menu"]]))


class Refusals(Case):
    def test_what_is_no_token(self):
        with self.assertRaisesRegex(ValueError, "not the token of a bot"):
            self.connecting("hello")
        self.assertEqual(self.there.asked, [])

    def test_a_token_that_telegram_does_not_know(self):
        for status, said in ((401, "Unauthorized"), (404, "Not Found")):
            self.there.answers["getMe"] = [refusal(status, said)]
            self.assertIn("does not know this token",
                          self.refused("no_such_bot", self.connecting))

    def test_a_bot_that_another_program_reads(self):
        self.there.answers["getWebhookInfo"] = [
            {"ok": True, "result": {"url": "https://a.example"}}]
        self.assertIn("needs a bot of its own", self.refused("read_by_another", self.connecting))
        there = self.connecting()
        self.there.answers["getUpdates"] = [READ_BY_ANOTHER]
        self.refused("read_by_another", there.look, 0)

    def test_a_network_that_is_away(self):
        there = self.connecting()
        self.there.stop()
        self.assertIn("Telegram cannot be reached", self.refused("no_telegram", there.look, 0))
        self.refused("no_telegram", self.connecting)

    def test_a_job_that_is_not_there(self):
        with self.assertRaisesRegex(Exception, "no job called globex"):
            self.connecting(job="globex")
        self.assertEqual(self.there.asked, [])

    def test_records_that_take_nothing_leave_no_token(self):
        there = self.connecting()
        with mock.patch.object(self.store.people, "connect", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                there.confirm(Person(OWNER, "Maria", "owner"))
        self.assertIsNone(self.token())


class Another(BotCase):
    def test_a_job_has_one_bot_and_a_bot_one_job(self):
        there = Connecting
        with self.assertRaises(Refused) as caught:
            there(self.store, self.dirs, "acme", TOKEN, self.there.address)
        self.assertEqual(caught.exception.code, "has_bot")
        self.store.add_job("globex", "Globex")
        with self.assertRaises(Refused) as caught:
            there(self.store, self.dirs, "globex", TOKEN, self.there.address)
        self.assertEqual(caught.exception.code, "bot_of_another_job")
        self.assertIn("is the bot of acme already", str(caught.exception))

    def test_two_jobs_that_are_given_the_same_bot_at_once(self):
        """Both were looked at before one of them had it."""
        self.store.people.disconnect("acme")
        self.store.add_job("globex", "Globex")
        first, second = (Connecting(self.store, self.dirs, job, TOKEN, self.there.address)
                         for job in ("acme", "globex"))
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        first.confirm(Person(OWNER, "Maria", "owner"))
        with self.assertRaises(Refused) as caught:
            second.confirm(Person(OWNER, "Maria", "owner"))
        self.assertEqual(caught.exception.code, "bot_of_another_job")
        self.assertEqual([bot.job for bot in self.store.people.bots()], ["acme"])
        self.assertTrue(people.token_file(self.dirs, "acme").exists())
        self.assertFalse(people.token_file(self.dirs, "globex").exists())

    def test_one_that_was_connected_meanwhile_keeps_its_token(self):
        self.store.people.disconnect("acme")
        there = Connecting(self.store, self.dirs, "acme", TOKEN, self.there.address)
        self.addCleanup(there.close)
        self.connect("acme")
        people.token_file(self.dirs, "acme").write_text("the other one")
        with self.assertRaises(Refused):
            there.confirm(Person(READER, "Ada", "owner"))
        self.assertEqual(people.token(self.dirs, "acme"), "the other one")

    def test_a_bot_is_taken_away_with_its_people_and_its_token(self):
        self.assertTrue(connecting.disconnect(self.store, self.dirs, "acme"))
        self.assertEqual((self.store.people.bot("acme"), people.token(self.dirs, "acme")),
                         (None, ""))
        self.assertEqual([line["what"] for line in self.store.changes.listed("acme")][0],
                         "bot_disconnected")
        self.assertFalse(connecting.disconnect(self.store, self.dirs, "acme"))


if __name__ == "__main__":
    unittest.main()
