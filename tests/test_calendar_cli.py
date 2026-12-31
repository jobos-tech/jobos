"""`jobos server calendar`: what a person reads of a week, and what a program gets."""

import json
import unittest
from datetime import date

from tests import calendar_case
from tests.calendar_case import CLOSED, COUNT, DAYS, STAND_UP, WEEK, at, said, shifted
from tests.test_care_records_commands import CommandCase

SAID = "Times are acme's clock, UTC."


class Case(calendar_case.Case, CommandCase):
    maxDiff = None

    def printed(self, *words) -> list[str]:
        status, out, err = self.command("calendar", "acme", *words)
        self.assertEqual((status, err), (0, ""))
        return out.splitlines()


class AWeek(Case):
    def test_each_day_with_what_stands_on_it(self):
        self.keeps(picture=at("2026-12-28T11:58"))
        self.assertEqual(self.printed(), [
            "The week from 2026-12-28 to 2027-01-03, as the screen of laptop showed it at "
            "2026-12-28 11:58:",
            "  Monday     2026-12-28  09:00 to 09:15             Stand-up",
            "  Tuesday    2026-12-29  10:30 to 12:00             Stock count, north",
            "  Wednesday  2026-12-30  14:00                      Review of the count",
            "  Thursday   2026-12-31  19:00 to 2027-01-01 01:30  New Year at the lake",
            "  Friday     2027-01-01  all day                    Office closed",
            "  Saturday   2027-01-02  not read                   a block whose title is too small "
            "to read",
            "  Sunday     2027-01-03  nothing",
            "The picture showed 07:00 to 20:00 of each day. What begins at another hour is not in "
            "this list.", SAID])

    def test_several_on_one_day_stand_under_it(self):
        self.keeps(said({**CLOSED, "day": "2026-12-28", "end_day": "2026-12-29"}, STAND_UP,
                        {**STAND_UP, "title": "Late", "begin": "19:00", "end": "24:00"}, COUNT,
                        days=DAYS[:5], **{"from": "00:00", "to": "24:00"}))
        self.assertEqual(self.printed()[1:], [
            "  Monday     2026-12-28  all day             Office closed",
            "                         09:00 to 09:15      Stand-up",
            "                         19:00 to 24:00      Late",
            "  Tuesday    2026-12-29  all day             Office closed",
            "                         10:30 to 12:00      Stock count, north",
            "  Wednesday  2026-12-30  nothing",
            "  Thursday   2026-12-31  nothing",
            "  Friday     2027-01-01  nothing",
            "  Saturday   2027-01-02  not on the picture",
            "  Sunday     2027-01-03  not on the picture", SAID])

    def test_the_four_states_are_told_apart(self):
        self.assertEqual(self.printed(), [
            "Nobody has read the week from 2026-12-28 to 2027-01-03 off the screen yet.", SAID])
        self.keeps({"unreadable": "The picture shows a month."})
        self.assertEqual(self.printed(), [
            "The week from 2026-12-28 to 2027-01-03 could not be read off the screen. "
            "2026-12-28 11:59: The picture shows a month.", SAID])
        self.keeps(said())
        lines = self.printed()
        self.assertEqual(lines[0], "Nothing stands in the week from 2026-12-28 to 2027-01-03, as "
                                   "the screen of laptop showed it at 2026-12-28 11:59:")
        self.assertEqual(lines[1], "  Monday     2026-12-28  nothing")
        self.keeps()
        self.assertTrue(self.printed()[0].startswith("The week from 2026-12-28 to 2027-01-03, as "))

    def test_a_try_that_failed_since_is_told_under_what_was_read(self):
        self.keeps(picture=self.now - 600)
        self.keeps({"unreadable": "Another window lies over it."})
        self.assertEqual(self.printed()[-2], "A later try gave nothing. 2026-12-28 11:59: Another "
                                             "window lies over it.")

    def test_what_was_left_out_of_no_day_stands_under_it(self):
        self.keeps(said(left_out=["Two struck-through entries"]))
        self.assertEqual(self.printed()[-2], "Not read: Two struck-through entries")

    def test_a_sunday_that_another_picture_shows(self):
        sunday = {**STAND_UP, "day": "2027-01-03"}
        self.keeps(said(sunday, days=[str(date(2027, 1, day)) for day in range(3, 10)]))
        self.assertEqual(self.printed()[:2] + self.printed()[-3:], [
            "Nobody has read the week from 2026-12-28 to 2027-01-03 off the screen yet.",
            "The picture of another week shows these days of it:",
            "  Sunday     2027-01-03  09:00 to 09:15      Stand-up",
            "The picture showed 07:00 to 20:00 of each day. What begins at another hour is not in "
            "this list.", SAID])

    def test_the_hours_of_another_clock(self):
        self.keeps(said({**STAND_UP, "begin": "19:00", "end": "19:30"}, zone="GMT-08"))
        lines = self.printed()
        self.assertEqual(lines[2], "  Tuesday    2026-12-29  03:00 to 03:30  Stand-up")
        self.assertEqual(lines[-3:], [
            "The picture showed 15:00 to 24:00 of Monday. What begins at another hour is not in "
            "this list.",
            "The picture showed 00:00 to 04:00 and 15:00 to 24:00 of Tuesday, Wednesday, Thursday, "
            "Friday, Saturday and Sunday. What begins at another hour is not in this list.", SAID])

    def test_a_zone_that_was_changed_since(self):
        self.keeps()
        self.store.job_settings.change("acme", {"zone": None}, "command")
        self.assertEqual(self.printed()[-1], "The time zone of the job was changed since this "
                         "was read. If the one before was wrong, these times are too, until the "
                         "week is read again.")

    def test_nothing_in_a_text_drives_the_terminal(self):
        """Also in one that the records have although nothing today would keep it."""
        self.keeps(said(STAND_UP))
        with self.store.transaction() as db:
            db.execute("UPDATE calendar_weeks SET meetings = ?", (json.dumps([
                {"title": "\x1b[2J", "start": at("2026-12-28T09:00"), "end": None}]),))
        self.assertIn("\\x1b[2J", self.printed()[1])


class WhichWeek(Case):
    def test_any_day_names_it(self):
        self.keeps(shifted(WEEK, 7))
        self.assertEqual(self.printed("--week", "2027-01-10")[1],
                         "  Monday     2027-01-04  09:00 to 09:15             Stand-up")

    def test_on_a_weekend_the_coming_one_once_it_was_read(self):
        self.keeps()
        self.now = at("2027-01-02T10:00")
        self.assertIn("2026-12-28", self.printed()[0])
        self.keeps(shifted(WEEK, 7))
        self.assertIn("2027-01-04", self.printed()[0])
        self.assertIn("2026-12-28", self.printed("--week", "2027-01-02")[0])

    def test_what_is_no_day_is_refused(self):
        self.assertEqual(self.command("calendar", "acme", "--week", "next"),
                         (1, "", "jobos: not a day: next (try 2026-03-14)\n"))
        self.assertEqual(self.command("calendar", "nowhere"),
                         (1, "", 'jobos: there is no job called nowhere. Your job is acme ("Acme '
                                 'Ltd").\n'))


class ForAProgram(Case):
    def test_it_gets_what_the_records_say(self):
        self.keeps()
        status, out, _ = self.command("calendar", "acme", "--json")
        self.assertEqual((status, json.loads(out)), (0, self.week()))


class WhatGoesWithADeletion(Case):
    """The person confirms what goes, and reads what went."""

    def test_the_weeks_are_named(self):
        picture = self.now - 7200
        self.keeps(picture=picture)
        self.keeps(shifted(WEEK, 7), picture=picture + 1)
        [_, *lines] = self.deletes("--from", str(picture - 30), "--to", str(picture + 30), "--yes",
                                   )[1].splitlines()
        told = " ".join(lines)
        self.assertIn("What was read of a calendar on the screen at that time is deleted: the "
                      "weeks of 2026-12-28 and 2027-01-04.", told)
        self.assertIn("Deleted: what was read of a calendar at that time; the server had no "
                      "recording", told)
        self.assertEqual(self.week()["state"], "unread")

    def test_nothing_is_said_where_none_goes(self):
        self.keeps(picture=self.now - 7200)
        told = self.deletes("--from", str(self.now - 700), "--to", str(self.now - 600), "--yes")[1]
        self.assertNotIn("calendar", told)
        self.assertNotIn("prepared", told)
        self.assertEqual(self.week()["state"], "read")

    def test_what_was_prepared_for_a_meeting_since_then_is_named(self):
        held = self.store.preparations.keep("acme", "Stand-up", None, "Stand-up", "Say this.",
                                            [], 0)
        told = " ".join(self.deletes("--from", str(self.now - 700), "--to", str(self.now - 600),
                                     "--yes")[1].split())
        self.assertIn("What was prepared for these meetings since then can hold words of that time "
                      f"and is deleted: {held['note']} Stand-up", told)
        self.assertIn("Deleted: what was prepared for a meeting since then; the server had no "
                      "recording", told)
        self.assertEqual(self.store.notes.listed("acme")[0], [])


if __name__ == "__main__":
    unittest.main()
