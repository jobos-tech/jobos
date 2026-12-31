"""What `jobos client delete` says on the recorded computer of the calendar: that what was read of
it goes on the server with the time that is deleted, and that it went."""

import unittest

from jobos.client import cli as client_cli
from jobos.client import deletions
from tests import test_delete_beforehand as beforehand
from tests.care_records_case import P, T0
from tests.test_told_deletion import KNOWN, LOG

READ = "What was read of a calendar on the screen at that time is deleted."
WAS_READ = "what was read of a calendar at that time"
LOG_OF_IT = "the log of the windows of that time"
WEEK = {"days": [f"2026-03-{day:02}" for day in range(9, 16)], "from": "00:00", "to": "24:00",
        "meetings": [{"title": "Office closed", "day": "2026-03-10", "all_day": True}],
        "left_out": []}


class Case(beforehand.Case):
    """The twelve periods of `test_delete_beforehand`, of which the ninth and the tenth go."""

    def was_read(self, picture: int) -> None:
        self.store.calendar.keep("acme", self.client.id, picture, WEEK)

    def question(self, **more) -> str:
        return " ".join(self.asked(**more)[1].split())

    def after(self, **more) -> str:
        """What is said of the server once the person has answered yes."""
        status, out = self.asked(types="y", **more)
        self.assertEqual((status, self.error), (0, ""))
        [there] = [line for line in out.splitlines() if "server" in line and "asked" not in line
                   and not line.startswith(("Deleted: ", "This deletes"))]
        return there


class WhatGoes(Case):
    def test_the_week_that_was_read_from_a_picture_of_that_time(self):
        self.was_read(beforehand.LAST + P)
        self.assertNotIn("calendar", self.question())
        self.was_read(beforehand.LAST + P + 1)      # a newer picture of the same week
        self.assertNotIn("calendar", self.question())
        self.was_read(beforehand.LAST + P + 2)
        self.assertIn(f"{READ} It cannot be undone. Go on?", self.question(
            first=beforehand.LAST, last=beforehand.LAST + 2 * P))
        self.assertIn(f"; {WAS_READ} is deleted.", self.after(
            first=beforehand.LAST, last=beforehand.LAST + 2 * P))
        self.assertEqual(self.store._all("SELECT * FROM calendar_weeks"), [])

    def test_where_the_server_has_no_recording_of_that_time(self):
        """The week can have been read from the screen as it was then."""
        first, last = T0 + 13 * P, T0 + 14 * P
        self.was_read(first + 10)
        self.assertIn(f"none later. {READ} ", self.question(first=first, last=last))
        self.assertEqual(self.after(first=first, last=last),
                         f"Deleted on the server: {WAS_READ}.")
        self.assertEqual(self.after(first=first, last=last),
                         "The server has nothing of that time.")

    def test_the_server_tells_a_number_alone(self):
        self.was_read(beforehand.FIRST + 10)
        self.assertEqual(
            self.api().would_delete(beforehand.FIRST, beforehand.LAST)["calendars"], 1)


class TheWords(unittest.TestCase):
    """The question and the answer, by what the server has counted."""

    ANSWER = {"recordings": 2, "bytes": 2000, "removed": {"from": T0, "to": T0 + P - 1},
              "windows": 0}

    def said(self, asked: deletions.Beforehand) -> str:
        return client_cli._what_goes([], T0, T0 + P, KNOWN, T0 + 2 * P, asked=asked)

    def test_a_server_that_counts_none_has_none(self):
        """That of an older JobOS keeps no calendar. One that has not answered can have one."""
        for answer, named in ((None, True), (self.ANSWER, False),
                              ({**self.ANSWER, "calendars": 0}, False),
                              ({**self.ANSWER, "calendars": 2}, True)):
            self.assertEqual(READ in self.said(deletions.Beforehand(answer)), named, answer)

    def test_a_server_that_deletes_nothing(self):
        said = self.said(deletions.Beforehand(refusal=" and says: no."))
        self.assertNotIn("calendar", said)

    def test_it_stands_behind_the_log_of_the_windows(self):
        counts = {"windows": 3, "calendars": 1}
        self.assertIn(f"{LOG} {READ} ", self.said(deletions.Beforehand({**self.ANSWER, **counts})))
        self.assertEqual(client_cli._what_went_there({"removed": None, **counts}, T0),
                         f"Deleted on the server: {LOG_OF_IT} and {WAS_READ}.")


if __name__ == "__main__":
    unittest.main()
