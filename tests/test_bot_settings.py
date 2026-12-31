"""The switches of a bot: which there are, who turns them, and what a press that comes late does."""

import unittest
from unittest import mock

from jobos.server.bot.feature import Button, Screen
from tests import test_bot_desk
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, BotCase


class Case(test_bot_desk.Case):
    def setUp(self):
        super().setUp()
        self.switch, self.says = True, None
        self.part.settings = lambda job: (("drafts", "Replies are drafted", self.switch),)
        self.part.turned = self.turned
        self.calls = []

    def turned(self, press, key, on):
        self.calls.append((press.who.number, press.desk.job, press.desk._part, press.data, key, on))
        if not self.says:
            self.switch = on
        return self.says

    def shown(self, who=ADMIN):
        self.write(who, "/settings")
        return [row[0] for row in self.last(who).rows]


ALL = ["Nothing is recorded: on", "A meeting began or ended: on", "A reply waits for you: on",
       "The record of the day: off", "Replies are drafted: on", "Menu"]


class Switches(Case):
    def test_there_is_one_for_each_kind_that_is_told_and_for_those_of_the_parts(self):
        self.assertEqual(self.shown(), ALL)
        self.assertTrue(all(len(row) == 1 for row in self.last(ADMIN).rows))

    def test_a_kind_is_switched_off_and_on(self):
        self.shown()
        self.assertEqual(self.press(ADMIN, "A meeting began or ended: on"), "")
        self.assertEqual(self.last(ADMIN).rows[1], ["A meeting began or ended: off"])
        self.assertEqual(len(self.chat(ADMIN)), 1)
        self.desk.tell("meetings", "1", Screen(("It has begun.",)))
        self.deliver()
        self.assertEqual(self.texts(READER), [])
        self.press(ADMIN, "A meeting began or ended: off")
        self.press(ADMIN, "The record of the day: off")
        self.desk.tell("meetings", "2", Screen(("The second.",)))
        self.desk.tell("day", "1", Screen(("The day.",)))
        self.deliver()
        self.assertEqual(self.texts(READER), ["The second.", "The day."])
        self.assertEqual([(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("acme")][:3], [
            ("bot", "bot_tells", "The record of the day"),
            ("bot", "bot_tells", "A meeting began or ended"),
            ("bot", "bot_tells_not", "A meeting began or ended")])

    def test_a_press_that_comes_late_does_what_its_button_said(self):
        self.shown()
        old = self.last(ADMIN).buttons["Nothing is recorded: on"]["callback_data"]
        for _ in range(2):
            self.press_data(OWNER, old)
            self.assertFalse(self.store.outbox.is_on("acme", "recording"))
        self.assertEqual(sum(line["what"] == "bot_tells_not"
                             for line in self.store.changes.listed("acme")), 1)

    def test_a_part_turns_its_own(self):
        self.shown()
        self.press(ADMIN, "Replies are drafted: on")
        self.assertEqual(self.calls, [(ADMIN, "acme", "part", "", "drafts", False)])
        self.assertEqual(self.last(ADMIN).rows[4], ["Replies are drafted: off"])

    def test_a_part_that_cannot_turn_it_says_why_and_the_switches_are_shown_as_they_are(self):
        self.shown()
        self.says = "This job has no agent."
        before = self.last(ADMIN).number
        self.switch = False     # somebody else did that
        self.assertEqual(self.press(ADMIN, "Replies are drafted: on"), self.says)
        self.assertEqual((self.last(ADMIN).number, self.last(ADMIN).rows[4]),
                         (before, ["Replies are drafted: off"]))

    def test_a_switch_that_is_not_there_turns_nothing(self):
        for data in ("settings:settings:name:off", "settings:settings:nothing:on",
                     "settings:part:another:on", "settings:gone:drafts:on",
                     "settings:part:drafts:perhaps", "settings:part", "settings:::"):
            with self.subTest(data=data):
                self.assertEqual(self.press_data(ADMIN, data), "")
                self.assertEqual([row[0] for row in self.last(ADMIN).rows], ALL)
        self.assertEqual((self.calls, self.rows("bot_switches")), ([], 0))


class Who(Case):
    def test_admins_and_the_owner_alone(self):
        self.shown(OWNER)
        for who in (READER, KEEPER):
            self.write(who, "/menu")
            self.assertNotIn("Settings", self.last(who).buttons)
            self.assertEqual(self.press_data(who, "settings:settings:recording:off"),
                             "This is no longer for you.")
        self.assertTrue(self.store.outbox.is_on("acme", "recording"))


class Without(BotCase):
    def test_a_server_that_tells_nothing(self):
        self.write(OWNER, "/settings")
        self.assertEqual((self.last(OWNER).text, self.last(OWNER).rows),
                         ("Settings\nThis bot has nothing to switch.", [["Menu"]]))


class Beside(Case):
    """What a part says beside the switches, and its buttons there."""

    def test_the_words_stand_above_the_switches_and_the_buttons_below_them(self):
        self.part.beside = lambda job: (f"Replies of {job} are told elsewhere.",
                                        (Button("Another way", "way"), Button("Copy", copy="x")))
        self.assertEqual(self.shown(), [*ALL[:-1], "Another way", "Menu"])
        self.assertTrue(self.last(ADMIN).text.endswith("\n\nReplies of acme are told elsewhere."))
        self.press(ADMIN, "Another way")
        self.assertEqual([press.data for press in self.part.got], ["way"])

    def test_a_part_that_fails_takes_no_switch_away(self):
        self.part.beside = mock.Mock(side_effect=ValueError("Rutabaga"))
        with self.assertLogs("jobos.server.bot", "ERROR") as logged:
            self.assertEqual(self.shown(), ALL)
        self.assertNotIn("Rutabaga", "".join(logged.output))

    def test_all_of_it_fits_into_one_message(self):
        self.part.beside = lambda job: (3000 * "a", tuple(
            Button(str(number), f"{number}") for number in range(200)))
        for name in ("more", "again"):
            part = type(self.part)()
            part.name, part.label, part.beside = name, "", self.part.beside
            self.bots.add(part)
        self.shown()
        [shown] = self.chat(ADMIN)
        self.assertLessEqual(len(shown.text), 4096)
        self.assertIn(3000 * "a", shown.text)
        self.assertEqual((sum(map(len, shown.rows)), shown.rows[-1]), (100, ["Menu"]))


if __name__ == "__main__":
    unittest.main()
