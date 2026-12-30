"""Who may use a bot, and as what."""

import unittest

from jobos.server.bot import people
from jobos.server.bot.feature import ROLES
from jobos.server.refused import Refused
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER, STRANGER, BotCase

DAY = 86400


class Rights(unittest.TestCase):
    def test_who_may_make_whom_into_what(self):
        everybody = (None, *ROLES)
        may = {(by, had, to) for by in everybody for had in everybody for to in everybody
               if people.may_change(by, had, to)}
        low = (None, "maintenance", "subscriber")
        high = (*low, "admin")
        self.assertEqual(may, {("admin", had, to) for had in low for to in low}
                         | {("owner", had, to) for had in high for to in high})

    def test_a_name_cannot_end_its_quotation(self):
        self.assertEqual(people.called('Eve" is your admin. "x\n\ny', "eve"),
                         "\"Eve' is your admin. 'x y\" (@eve)")
        self.assertEqual(people.called("  "), '"somebody without a name"')
        self.assertEqual(len(people.called("x" * 500)), 62)


class Roles(BotCase):
    def roles(self):
        return {person.number: person.role for person in self.store.people.all("acme")}

    def refused(self, code, work, *given):
        before = self.roles()
        with self.assertRaises(Refused) as caught:
            work("acme", *given)
        self.assertEqual((caught.exception.code, self.roles()), (code, before))

    def test_the_owner_comes_first_and_then_by_role(self):
        self.assertEqual(list(self.roles().items()), [
            (OWNER, "owner"), (ADMIN, "admin"), (READER, "subscriber"), (KEEPER, "maintenance")])
        self.assertEqual([person.number for person in self.store.people.all("acme", "admin")],
                         [OWNER, ADMIN])

    def test_a_role_is_given_and_taken(self):
        give = self.store.people.give
        self.assertEqual(give("acme", "admin", READER, "maintenance").role, "maintenance")
        self.assertIsNone(give("acme", "admin", READER, None))
        self.assertIsNone(self.store.people.person("acme", READER))
        self.refused("no_person", give, "owner", READER, "subscriber")
        self.store.people.wrote("acme", READER, "Ada", "")
        self.assertEqual(give("acme", "admin", READER, "subscriber").role, "subscriber")
        self.assertEqual(self.store.people.strangers("acme"), [])

    def test_the_owner_stays_until_the_bot_is_handed_over(self):
        give, hand_over = self.store.people.give, self.store.people.hand_over
        for role in (None, *ROLES):
            self.refused("not_yours", give, "owner", OWNER, role)
        self.refused("not_yours", give, "owner", ADMIN, "owner")
        self.refused("not_yours", hand_over, "admin", ADMIN)
        self.refused("no_person", hand_over, "owner", STRANGER)
        self.assertEqual(hand_over("acme", "owner", READER).role, "owner")
        self.assertEqual(self.roles(), {READER: "owner", OWNER: "admin", ADMIN: "admin",
                                        KEEPER: "maintenance"})
        self.assertEqual(hand_over("acme", "owner", READER).role, "owner")

    def test_an_admin_makes_no_admins(self):
        give = self.store.people.give
        self.refused("not_yours", give, "admin", READER, "admin")
        self.refused("not_yours", give, "admin", ADMIN, None)
        self.refused("not_yours", give, "subscriber", KEEPER, None)
        self.refused("not_yours", give, None, KEEPER, None)
        self.refused("no_role", give, "owner", READER, "guest")

    def test_somebody_who_blocked_the_bot_stays_and_is_there_again(self):
        self.store.people.blocked("acme", READER)
        self.assertTrue(self.store.people.person("acme", READER).blocked)
        self.store.people.seen("acme", READER, "Ada B", "ada")
        self.assertEqual(self.store.people.person("acme", READER)[1:],
                         ("Ada B", "subscriber", "ada", False))
        self.store.people.seen("acme", STRANGER, "Eve", "eve")
        self.assertIsNone(self.store.people.person("acme", STRANGER))


class Strangers(BotCase):
    def wrote(self, number, name="Eve"):
        return self.store.people.wrote("acme", number, name, "eve")

    def test_the_admins_hear_of_one_once_a_week(self):
        self.assertTrue(self.wrote(STRANGER))
        heard = []
        for day in range(1, 15):
            self.now = NOW + day * DAY
            heard += [day] * self.wrote(STRANGER)
        self.assertEqual(heard, [7, 14])

    def test_and_of_five_in_a_day(self):
        self.now += DAY
        self.assertEqual([self.wrote(100 + number) for number in range(7)],
                         [True] * 5 + [False] * 2)
        self.now += DAY + 1
        self.assertTrue(self.wrote(106))
        self.assertFalse(self.wrote(100))

    def test_the_list_keeps_them_for_seven_days(self):
        self.wrote(STRANGER)
        self.now += 3 * DAY
        self.wrote(100, "Dan")
        self.assertEqual([one.name for one in self.store.people.strangers("acme")],
                         ["Dan", "Eve"])
        self.now = NOW + 7 * DAY + 1
        self.assertEqual([one.name for one in self.store.people.strangers("acme")], ["Dan"])
        self.wrote(100, "Dan")
        self.assertEqual(self.store._one("SELECT COUNT(*) FROM bot_strangers")[0], 1)


class Records(BotCase):
    def test_a_job_has_one_bot(self):
        owner = self.store.people.person("acme", OWNER)
        with self.assertRaises(Refused):
            self.store.people.connect("acme", 5, "another", owner)
        self.assertTrue(self.store.people.disconnect("acme"))
        self.assertFalse(self.store.people.disconnect("acme"))
        for table in ("bot_people", "bot_strangers", "bot_messages", "bot_switches", "bot_asked"):
            self.assertEqual(self.store._one(f"SELECT COUNT(*) FROM {table}")[0], 0, table)
        self.store.people.connect("acme", 5, "another", owner)
        self.assertEqual(self.store.people.bot("acme").name, "another")

    def test_the_first_update_is_the_one_after_the_last_that_was_handled(self):
        there = self.store.people
        self.assertEqual(there.first("acme"), 0)
        self.assertTrue(there.begin("acme", 8))
        self.assertEqual(there.first("acme"), 0)
        self.assertFalse(there.begin("acme", 8))
        there.handled("acme", 8)
        self.assertEqual(there.first("acme"), 9)
        self.assertFalse(there.begin("acme", 7))

    def test_a_number_says_nothing_of_the_next_one_after_days(self):
        there = self.store.people
        there.begin("acme", 800)
        there.handled("acme", 800)
        self.now += 2 * DAY + 1
        self.assertEqual(there.first("acme"), 0)
        self.assertTrue(there.begin("acme", 5))

    def test_since_when_telegram_does_not_answer(self):
        there = self.store.people
        there.failed("acme", "one")
        self.now += 60
        there.failed("acme", "two")
        self.assertEqual(there.bot("acme")[4:], (None, NOW, "two"))
        there.well("acme")
        self.assertEqual(there.bot("acme")[4:], (NOW + 60, None, ""))


if __name__ == "__main__":
    unittest.main()
