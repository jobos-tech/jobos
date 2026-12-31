"""The two tools for the calendar as an agent calls them, beside the server itself: `jobos_calendar`
and `jobos_keep_week` (`jobos.hermes_plugin.weeks`)."""

import json
import tempfile
import unittest
from unittest import mock

from jobos.hermes_plugin import schemas, tools, weeks
from jobos.server import app, calendar_api, calendar_weeks
from tests import calendar_case
from tests.calendar_case import (BLURRED, CLOSED, COUNT, DAYS, PARTY, REVIEW, STAND_UP, WEEK, at,
                                 said, shifted)
from tests.clock_case import NOBODYS_ZONE
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_memory import Telling

TOKEN = "the-owner-token-of-tests"
START = at("2026-12-28T11:50")
PICTURE = "2026-12-28T11:52:00"


class Case(calendar_case.Case):
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.service.owner_token = TOKEN
        self.listening()
        token = self.tmp / "owner-token"
        token.write_text(TOKEN + "\n", encoding="utf-8")
        self.context = Telling({"job": "acme", "token_file": str(token),
                                "server": f"http://127.0.0.1:{self.port}"})
        load(self.context)
        self.deliver(self.client, START, START + 299)

    def call(self, name: str, **args) -> dict:
        return json.loads(self.context.tools[name][2](args, task_id="t1", session_id="s1"))

    def reads(self, given: dict = WEEK, moment: str = PICTURE, **more) -> dict:
        return self.call("jobos_keep_week", moment=moment, **{**given, **more})


class WhatAnAgentHasRead(Case):
    def test_the_answer_is_the_week_as_it_is_kept(self):
        answer = self.reads()
        self.assertEqual(answer, {
            "today": "2026-12-28", "clock": "the job's clock, UTC", "job": "acme",
            "week": {
                "from": "2026-12-28", "to": "2027-01-03", "state": "read", "as_of": PICTURE,
                "days": [
                    {"day": "2026-12-28", "weekday": "Monday", "seen": "07:00 to 20:00",
                     "meetings": [{"title": "Stand-up", "begin": "2026-12-28T09:00:00",
                                   "end": "2026-12-28T09:15:00"}]},
                    {"day": "2026-12-29", "weekday": "Tuesday", "seen": "07:00 to 20:00",
                     "meetings": [{"title": "Stock count, north", "begin": "2026-12-29T10:30:00",
                                   "end": "2026-12-29T12:00:00"}]},
                    {"day": "2026-12-30", "weekday": "Wednesday", "seen": "07:00 to 20:00",
                     "meetings": [{"title": "Review of the count", "begin": "2026-12-30T14:00:00",
                                   "end": None}]},
                    {"day": "2026-12-31", "weekday": "Thursday", "seen": "07:00 to 20:00",
                     "meetings": [{"title": "New Year at the lake", "begin": "2026-12-31T19:00:00",
                                   "end": "2027-01-01T01:30:00"}]},
                    {"day": "2027-01-01", "weekday": "Friday", "seen": "07:00 to 20:00",
                     "all_day": ["Office closed"]},
                    {"day": "2027-01-02", "weekday": "Saturday", "seen": "07:00 to 20:00",
                     "not_read": [BLURRED["what"]]},
                    {"day": "2027-01-03", "weekday": "Sunday", "seen": "07:00 to 20:00"}]}})
        self.assertEqual(self.week()["picture"], START + 120)

    def test_a_moment_that_jobos_screen_names_is_one(self):
        """Its answer has the offset of a time that comes twice, or thousandths, behind it."""
        for moment, picture in ((PICTURE + ".204", START + 120.204),
                                ("2026-12-28T12:52:30+01:00", START + 150)):
            self.reads(moment=moment)
            self.assertEqual(self.week()["picture"], picture)

    def test_a_picture_that_gives_no_week(self):
        answer = self.call("jobos_keep_week", moment=PICTURE, unreadable="It shows a month.")
        self.assertEqual({key: answer["week"][key] for key in ("state", "as_of", "failed")},
                         {"state": "failed", "as_of": None,
                          "failed": {"at": PICTURE, "why": "It shows a month."}})

    def test_what_does_not_fit_is_said_in_the_words_of_the_server(self):
        answer = self.reads(said({**STAND_UP, "day": "2027-01-04"}))
        self.assertEqual(answer["error"], '"Stand-up" on 2027-01-04: that is none of the days '
                                          "that the picture shows")
        self.assertNotIn("failed", answer)
        self.assertEqual(self.week()["state"], "unread")

    def test_without_a_moment_nothing_is_sent(self):
        for args in (WEEK, {**WEEK, "moment": ""}):
            self.assertIn("`moment` is missing", self.call("jobos_keep_week", **args)["error"])
        self.assertIn("is not a moment", self.reads(moment="just now")["error"])

    def test_of_two_computers_one_is_named(self):
        other = self.paired("tower")
        self.deliver(other, START, START + 299)
        answer = self.reads()
        self.assertEqual((answer["error"], sorted(answer["computers"])), (
            "More than one computer was recorded at that moment. Name one in `computer`.",
            ["laptop", "tower"]))
        for client in (other, self.client):
            self.reads(computer=client.name)
            self.assertEqual(self.week()["client"], client.id)

    def test_the_times_of_another_clock_come_back_by_the_job_s(self):
        answer = self.reads(said({**STAND_UP, "begin": "19:00", "end": "19:30"}, zone="GMT-08"))
        monday, tuesday = answer["week"]["days"][:2]
        self.assertEqual((monday["seen"], tuesday["seen"]),
                         ("15:00 to 24:00", "00:00 to 04:00 and 15:00 to 24:00"))
        self.assertEqual(tuesday["meetings"][0]["begin"], "2026-12-29T03:00:00")


class WhatItIsTold(Case):
    def test_what_is_to_come_and_the_week(self):
        self.reads(moment="2026-12-28T11:51:00")
        answer = self.call("jobos_calendar")
        self.assertEqual([(one["title"], one["begin"], one["as_of"]) for one in answer["coming"]], [
            ("Stock count, north", "2026-12-29T10:30:00", "2026-12-28T11:51:00"),
            ("Review of the count", "2026-12-30T14:00:00", "2026-12-28T11:51:00"),
            ("New Year at the lake", "2026-12-31T19:00:00", "2026-12-28T11:51:00")])
        self.assertEqual((answer["now"], answer["today"]), ("2026-12-28T12:00:00", "2026-12-28"))
        self.assertEqual(answer["week"], self.reads()["week"] | {"as_of": "2026-12-28T11:51:00"})

    def test_a_week_that_nobody_read_and_an_empty_one(self):
        week = self.call("jobos_calendar")["week"]
        self.assertEqual((week["state"], week["as_of"]), ("unread", None))
        self.assertEqual([one["seen"] for one in week["days"]], [None] * 7)
        self.reads(said(days=DAYS[:5], **{"from": "00:00", "to": "24:00"}))
        week = self.call("jobos_calendar", week="2027-01-01")["week"]
        self.assertEqual((week["state"], week["as_of"]), ("empty", PICTURE))
        self.assertEqual([one["seen"] for one in week["days"]], ["the whole day"] * 5 + [None] * 2)

    def test_another_week(self):
        self.reads(shifted(said(COUNT, left_out=["Something struck through"]), 7))
        week = self.call("jobos_calendar", week="2027-01-10")["week"]
        self.assertEqual((week["from"], week["not_read"]),
                         ("2027-01-04", ["Something struck through"]))
        self.assertEqual(self.call("jobos_calendar", week="next")["error"],
                         "week is a day of it, such as 2026-03-14")

    def test_a_zone_that_was_changed_since(self):
        self.reads()
        self.store.job_settings.change("acme", {"zone": None}, "command")
        self.assertEqual(self.call("jobos_calendar")["week"]["note"], weeks.CHANGED)

    def test_a_server_from_before(self):
        before = tuple(answers for answers in app.OWNERS if answers is not calendar_api.owner)
        with mock.patch.object(app, "OWNERS", before):
            self.assertEqual(self.call("jobos_calendar")["error"], weeks.OLDER)
            self.assertEqual(self.reads()["error"], weeks.OLDER)


class WhatAModelReads(unittest.TestCase):
    """What follows from an answer stands in the description of the tool, not in the answer."""

    def test_every_word_for_the_state_of_a_week(self):
        says = schemas.CALENDAR["description"]
        for word in ("read", "empty", "failed", "unread"):
            self.assertIn(f"`{word}`", says)
        for key in ("coming", "week", "as_of", "seen", "not_read", "end"):
            self.assertIn(f"`{key}`", says)

    def test_the_arguments_are_those_that_are_sent(self):
        takes = {*schemas.KEEP_WEEK["parameters"]["properties"]}
        self.assertEqual(takes, {*weeks.SAYS, "moment", "computer"})
        entry = schemas.KEEP_WEEK["parameters"]["properties"]["meetings"]["items"]["properties"]
        self.assertEqual({*entry}, {*STAND_UP, *PARTY, *CLOSED, "top", "left"})
        self.assertIn("fewer than four days", schemas.KEEP_WEEK["description"])
        self.assertEqual(calendar_weeks.LEAST_DAYS, 4)

    def test_the_days_of_the_week_are_those_of_the_server(self):
        self.assertEqual(weeks.WEEKDAYS, calendar_weeks.WEEKDAYS)


if __name__ == "__main__":
    unittest.main()
