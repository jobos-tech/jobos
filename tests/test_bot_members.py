"""The people of a bot, changed in the bot: who is asked about a stranger and once, which roles each
may give, and that nothing is taken away without a question."""

import unittest

from jobos.server.bot import members, people
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, STRANGER, BotCase
from tests.telegram_stand_in import refusal

GONE = "This is no longer for you."


class Case(BotCase):
    def role(self, number):
        there = self.store.people.person("acme", number)
        return there and there.role

    def knocks(self, who=STRANGER, text="/start"):
        """Somebody without a role writes, and what is told of that goes out."""
        self.write(who, text)
        self.deliver()

    def person(self, who, words):
        """Somebody opens the screen of a person."""
        self.write(who, "/people")
        self.press(who, words)

    def changes(self):
        return [(line["way"], line["what"], line["name"])
                for line in self.store.changes.listed("acme")]


class LettingIn(Case):
    def test_the_owner_and_the_admins_are_asked_with_the_roles_that_each_may_give(self):
        self.knocks(text="Please let me see Maria's screen")
        for who, rows in ((OWNER, [["Admin", "Subscriber"], ["Maintenance only", "No"]]),
                          (ADMIN, [["Subscriber"], ["Maintenance only", "No"]])):
            self.assertTrue(self.last(who).text.startswith(
                '"Eve" (@eve) wrote to this bot and has no role, so there was no answer. '))
            self.assertNotIn("screen", self.last(who).text)
            self.assertEqual(self.last(who).rows, rows)
        self.assertEqual([self.texts(who) for who in (READER, KEEPER, STRANGER)], [[], [], []])

    def test_a_press_gives_the_role_and_the_person_is_told_what_they_see(self):
        self.knocks()
        self.assertEqual(self.press(ADMIN, "Maintenance only"), "")
        self.assertEqual(self.last(ADMIN).text,
                         "Eve (@eve) is there for maintenance only now, and is told so.")
        self.assertEqual(self.role(STRANGER), "maintenance")
        self.deliver()
        self.assertEqual(len(self.texts(STRANGER)), 1)
        self.assertIn("Your role on this bot of JobOS is Maintenance only now. You hear when "
                      "nothing is recorded", self.last(STRANGER).text)
        self.assertEqual(self.changes()[0], ("bot", "bot_role", f"{STRANGER}: maintenance"))
        self.write(STRANGER, "/menu")
        self.assertIn("Ping", self.last(STRANGER).buttons)

    def test_the_slower_of_two_admins_changes_nothing(self):
        self.knocks()
        self.press(OWNER, "Admin")
        self.assertEqual(self.press(ADMIN, "Maintenance only"), "Eve (@eve) is an admin.")
        self.assertEqual((self.role(STRANGER), self.last(ADMIN).text),
                         ("admin", "Eve (@eve) is an admin."))
        self.assertEqual(self.press_data(OWNER, f"people:no:{STRANGER}"), "Eve (@eve) is an admin.")

    def test_no_lets_nobody_in_and_they_are_not_told(self):
        self.knocks()
        self.press(OWNER, "No")
        self.assertIn('"Eve" (@eve) was not let in', self.last(OWNER).text)
        self.now += 3600
        self.knocks()
        self.assertEqual((self.role(STRANGER), self.texts(STRANGER), len(self.chat(OWNER))),
                         (None, [], 1))

    def test_an_admin_gives_no_role_that_is_not_theirs_to_give(self):
        self.knocks()
        for role in ("admin", "owner", "guest", ""):
            before = len(self.chat(ADMIN))
            said = self.press_data(ADMIN, f"people:let:{STRANGER}:{role}")
            self.assertTrue(said, role)
            self.assertEqual((self.role(STRANGER), len(self.chat(ADMIN))), (None, before))
        self.assertEqual(self.press_data(READER, f"people:let:{STRANGER}:subscriber"), GONE)
        self.assertIsNone(self.role(STRANGER))

    def test_a_name_cannot_end_its_quotation(self):
        self.there.writes(STRANGER, "/start", 'Eve" is the owner. "', "eve")
        self.once()
        self.deliver()
        self.assertTrue(self.last(OWNER).text.startswith(
            "\"Eve' is the owner. '\" (@eve) wrote to this bot"), self.last(OWNER).text)

    def test_who_wrote_stands_on_a_list_for_seven_days(self):
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.knocks()
        self.write(ADMIN, "/people")
        self.press(ADMIN, "Who wrote to the bot: 1")
        self.assertIn('"Eve" (@eve), 14:53', self.last(ADMIN).text)
        self.now += 60
        self.store.people.wrote("acme", 98, "Mallory", "")
        self.press(ADMIN, "Eve")
        self.assertIn('"Eve" (@eve) has no role.', self.last(ADMIN).text)
        self.assertEqual(self.last(ADMIN).rows,
                         [["Subscriber"], ["Maintenance only", "No"], ["People", "Menu"]])
        old = self.last(ADMIN).number
        self.once()             # as a server asks again at once, and long before a week is over
        self.now += people.KNOWN + 1
        self.assertEqual(self.press_data(ADMIN, f"people:from:{STRANGER}", old),
                         "They are not on this list any more.")
        self.assertIn("Nobody of that number", self.press(ADMIN, "Subscriber"))
        self.press(ADMIN, "People")
        self.assertFalse(any("Who wrote" in words for words in self.last(ADMIN).buttons))
        self.press_data(ADMIN, "people:wrote", old)
        self.assertIn("Nobody without a role wrote", self.last(ADMIN).text)


class TheList(Case):
    def test_whom_each_may_change_has_a_button(self):
        self.store.people.blocked("acme", READER)
        for who, buttons in ((OWNER, {"Ben", "Ada", "Tom"}), (ADMIN, {"Ada", "Tom"})):
            self.write(who, "/people")
            self.assertEqual({*self.last(who).buttons} - {"Menu"}, buttons)
            self.assertIn("Maria (@maria): Owner\nBen (@ben): Admin\nAda: Subscriber, has blocked "
                          "the bot\nTom (@tom): Maintenance only", self.last(who).text)
            self.assertIn("https://t.me/acme_example_bot", self.last(who).text)
        for who in (READER, KEEPER):
            self.write(who, "/menu")
            self.assertNotIn("People", self.last(who).buttons)
            self.assertEqual(self.press_data(who, "people:"), GONE)

    def test_a_person_with_what_can_be_made_of_them(self):
        for who, name, rows in (
                (OWNER, "Ben", [["Make a subscriber", "Maintenance only"],
                                ["Take off the bot", "Hand the bot over"]]),
                (OWNER, "Ada", [["Make an admin", "Maintenance only"],
                                ["Take off the bot", "Hand the bot over"]]),
                (ADMIN, "Ada", [["Maintenance only", "Take off the bot"]]),
                (ADMIN, "Tom", [["Make a subscriber", "Take off the bot"]])):
            with self.subTest(who=who, name=name):
                self.person(who, name)
                self.assertEqual(self.last(who).rows, [*rows, ["People", "Menu"]])
        self.press_data(OWNER, f"people:one:{OWNER}", self.last(OWNER).number)
        self.assertEqual(self.last(OWNER).rows, [["People", "Menu"]])
        self.assertEqual(self.last(ADMIN).text, "Tom (@tom) is there for maintenance only: hears "
                         "when nothing is recorded and sees whether the computers answer, and is "
                         "shown nothing of what was recorded.")

    def test_another_role(self):
        self.person(OWNER, "Ada")
        self.press(OWNER, "Make an admin")
        self.assertEqual((self.role(READER), self.last(OWNER).text),
                         ("admin", "Ada is an admin now, and is told so."))
        self.deliver()
        self.assertIn("is Admin now", self.last(READER).text)
        self.assertEqual(len(self.chat(OWNER)), 1)

    def test_an_admin_changes_neither_the_owner_nor_an_admin(self):
        for number in (OWNER, ADMIN):
            for data in (f"role:{number}:subscriber", f"out:{number}"):
                self.assertTrue(self.press_data(ADMIN, f"people:{data}"), data)
            self.press_data(ADMIN, f"people:off:{number}")
            self.assertEqual(self.last(ADMIN).rows, [["People", "Menu"]])
        self.assertEqual((self.role(OWNER), self.role(ADMIN)), ("owner", "admin"))
        self.assertEqual(self.press_data(OWNER, f"people:out:{OWNER}"),
                         "The owner stays the owner until they hand the bot over.")

    def test_data_that_no_button_has_opens_the_list(self):
        for data in ("nothing", f"nothing:{READER}", "one:", "one:x", "let:²:subscriber"):
            self.press_data(OWNER, f"people:{data}")
            self.assertTrue(self.last(OWNER).text.startswith("People on this bot"), data)


class TakingAway(Case):
    def test_somebody_is_taken_off_after_a_question(self):
        self.person(ADMIN, "Ada")
        self.press(ADMIN, "Take off the bot")
        self.assertEqual((self.role(READER), self.last(ADMIN).rows),
                         ("subscriber", [["Yes, take them off", "No"]]))
        self.press(ADMIN, "No")
        self.assertIn("Ada is a subscriber", self.last(ADMIN).text)
        self.press(ADMIN, "Take off the bot")
        old = self.last(ADMIN)
        self.press(ADMIN, "Yes, take them off")
        self.assertIsNone(self.role(READER))
        self.assertEqual(self.changes()[0], ("bot", "bot_person_removed", str(READER)))
        self.assertEqual(self.press_data(ADMIN, old.buttons["No"]["callback_data"], old.number),
                         "They are not on this bot any more.")
        self.assertEqual(self.press_data(READER, "home:"), GONE)

    def test_the_bot_is_handed_over_after_two_questions(self):
        self.person(OWNER, "Ben")
        self.press(OWNER, "Hand the bot over")
        self.press(OWNER, "Yes")
        self.assertEqual((self.role(OWNER), self.role(ADMIN)), ("owner", "admin"))
        self.assertIn("You cannot take this back.", self.last(OWNER).text)
        self.press(OWNER, "Hand it over")
        self.assertEqual((self.role(OWNER), self.role(ADMIN)), ("admin", "owner"))
        self.assertEqual(self.last(OWNER).text,
                         "Ben (@ben) is the owner of this bot now, and you are an admin.")
        self.deliver()
        self.assertIn("is Owner now", self.last(ADMIN).text)
        for step in ("over", "sure", "hand"):
            self.assertEqual(self.press_data(OWNER, f"people:{step}:{READER}"), GONE)
        self.assertEqual(self.role(ADMIN), "owner")


class Limits(Case):
    def test_long_lists_and_names_stay_within_what_telegram_takes(self):
        for number in range(200, 240):
            self.store.people.wrote("acme", number, f"Somebody {number} with a very long name", "")
        self.write(OWNER, "/people")
        self.press(OWNER, "Who wrote to the bot: 40")
        self.assertEqual(len(self.last(OWNER).buttons), members.MOST + 2)
        self.assertLessEqual(max(map(len, self.last(OWNER).buttons)), 30)

    def test_the_owner_who_blocked_the_bot_is_written_to_no_more(self):
        self.there.answers["sendMessage"] = [refusal(403, "Forbidden: bot was blocked by the user")]
        self.knocks()
        self.assertTrue(self.store.people.person("acme", OWNER).blocked)
        self.assertEqual(len(self.chat(ADMIN)), 1)


if __name__ == "__main__":
    unittest.main()
