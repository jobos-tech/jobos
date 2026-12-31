"""The settings of a job in its bot: which are there, who changes them, and what a press or a text
that comes late does."""

import unittest
from unittest import mock

from jobos.server import job_settings
from jobos.server.bot import bots, job
from jobos.server.job_settings import KINDS, Kind
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, BotCase

STYLE = "Short, no greeting."


class Case(BotCase):
    def features(self):
        return (job.JobSettings(),)

    def opens(self, who=ADMIN):
        self.write(who, "/settings")
        self.press(who, "Settings of the job")
        return self.last(who)

    def kept(self, name):
        return self.store.job_settings.all("acme")[name]

    def ways(self):
        """What the record of changes has of these settings."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))
                if line["what"].startswith("setting")]


class Shown(Case):
    def test_each_with_its_state_and_what_it_does(self):
        self.store.job_settings.change("acme", {"name_work": True, "style": STYLE}, "page")
        self.store.looks.next("acme", False, self.now)
        shown = self.opens()
        for name, state in (("read_meetings", "off"), ("name_work", "on"),
                            ("read_calendar", "off"), ("agent_pictures", "on"), ("looks", "20"),
                            ("style", STYLE)):
            words = KINDS[name].words
            self.assertIn(f"\n\n{words[0].upper()}{words[1:]}: {state}\n{KINDS[name].about}",
                          shown.text)
        self.assertIn(("code", STYLE), shown.marks)
        self.assertEqual(shown.rows, [
            ["Turn on: the reading of meetings for statements"],
            ["Turn off: the naming of each day's work"], ["Turn on: the reading of your calendar"],
            ["Turn off: the picture tool for agents"],
            ["How you write", "The looks a day"], ["Settings", "Menu"]])
        self.assertTrue(shown.text.endswith(
            "The rest is set on the page of JobOS, or with jobos server job set acme."))
        for name in job.ELSEWHERE:
            self.assertNotIn(KINDS[name].about, shown.text)

    def test_the_looks_only_once_an_agent_has_asked_for_work(self):
        self.assertNotIn("The looks a day", self.opens().buttons)
        self.assertEqual(self.press_data(ADMIN, "job:set:looks", self.last(ADMIN).number), "")
        self.assertIn("Settings of the job", self.last(ADMIN).text)

    def test_one_that_somebody_adds_is_there_by_itself(self):
        more = {"new_switch": Kind("the new switch", "--new", False, bool, "It does this.",
                                   switch=True),
                "new_text": Kind("the new text", "--text", "", str.strip, "It says that."),
                "new_list": Kind("the new list", "--list", [], list, "It has those.")}
        with mock.patch.dict(job_settings.KINDS, more):
            shown = self.opens()
            self.assertIn("The new switch: off\nIt does this.", shown.text)
            self.assertIn("The new text: not set\nIt says that.", shown.text)
            self.assertNotIn("The new list", shown.text)
            self.press(ADMIN, "Turn on: the new switch")
            self.press(ADMIN, "The new text")
            self.write(ADMIN, "Words.")
            self.assertEqual((self.kept("new_switch"), self.kept("new_text")), (True, "Words."))
            self.press(ADMIN, "The new text")
        self.write(ADMIN, "After an update that has it no more.")
        self.assertTrue(self.last(ADMIN).text.startswith("Settings of the job\n"))

    def test_nobody_but_the_owner_and_the_admins(self):
        for who in (READER, KEEPER):
            for data in ("", "on:read_meetings", "set:style"):
                self.assertEqual(self.press_data(who, f"job:{data}"), bots.NOT_YOURS)
        self.assertEqual(self.ways(), [])
        for who in (OWNER, ADMIN):
            self.assertIn("How you write", self.opens(who).buttons)


class Changed(Case):
    def test_a_press_does_what_its_button_said(self):
        old = self.opens()
        self.press(ADMIN, "Turn on: the reading of meetings for statements")
        self.assertIn("The reading of meetings for statements: on\n", self.last(ADMIN).text)
        self.assertTrue(self.kept("read_meetings"))
        self.press_data(ADMIN, old.buttons["Turn on: the reading of meetings for statements"][
            "callback_data"], old.number)
        self.assertTrue(self.kept("read_meetings"), "a second press is no other one")
        self.press(ADMIN, "Turn off: the reading of meetings for statements")
        self.assertFalse(self.kept("read_meetings"))
        self.assertEqual({way for way, *_ in self.ways()}, {"bot"})
        self.assertEqual(len(self.ways()), 2)

    def test_a_text_is_what_they_write_next(self):
        self.opens()
        self.press(ADMIN, "How you write")
        asks = self.last(ADMIN)
        self.assertEqual((asks.text, asks.rows), (
            f"How you write: not set\n{KINDS['style'].about}\n\nWrite it here. A single - clears "
            "it.", [["Cancel"]]))
        self.write(ADMIN, f" {STYLE} ")
        self.assertEqual(self.kept("style"), STYLE)
        self.assertIn(f"How you write: {STYLE}\n", self.last(ADMIN).text)
        self.press(ADMIN, "How you write")
        self.assertEqual(self.last(ADMIN).marks[1], ("code", STYLE))
        self.write(ADMIN, "-")
        self.assertEqual(self.kept("style"), "")
        self.assertEqual(self.ways(), [("bot", "setting_set", "how you write"),
                                       ("bot", "setting_cleared", "how you write")])

    def test_what_is_not_right_is_asked_again(self):
        self.store.looks.next("acme", False, self.now)
        self.opens()
        self.press(ADMIN, "The looks a day")
        self.assertTrue(self.last(ADMIN).text.endswith("A single - makes it 20 again."))
        for text, picture, says in (
                ("many", None, "The looks a day are a whole number from 0 to 100."),
                (None, b"\xff\xd8\xff", job.NO_WORDS)):
            self.write(ADMIN, text, picture=picture)
            self.assertTrue(self.last(ADMIN).text.startswith(f"{says}\n\nThe looks a day: 20\n"))
            self.assertEqual(self.last(ADMIN).rows, [["Cancel"]])
        self.write(ADMIN, "7")
        self.assertEqual(self.kept("looks"), 7)

    def test_nothing_is_written_over_what_was_set_meanwhile(self):
        self.opens()
        self.press(ADMIN, "How you write")
        self.store.job_settings.change("acme", {"style": "Long."}, "page")
        self.write(ADMIN, STYLE)
        self.assertEqual(self.kept("style"), "Long.")
        self.assertTrue(self.last(ADMIN).text.startswith(
            f"{job.CHANGED}\n\nHow you write: Long.\n"))
        self.write(ADMIN, STYLE)
        self.assertEqual(self.kept("style"), STYLE)

    def test_somebody_who_is_no_admin_any_more_sets_nothing(self):
        self.opens()
        self.press(ADMIN, "How you write")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.write(ADMIN, STYLE)
        self.assertEqual(self.kept("style"), "")


if __name__ == "__main__":
    unittest.main()
