"""A stretch that is left out in the bot: who may, what is shown and asked before it, and that
nothing goes before the second yes, nor more than was shown.

The recordings are in an archive, and the deletion is the server's own."""

import hashlib
import io
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.client import deletions as of_the_ring
from jobos.server import cli, clock, deletion, meetings
from jobos.server.app import Service
from jobos.server.archive import Archive
from jobos.server.bot import bots, stretch
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER, BotCase
from tests.care_records_case import content
from tests.documents import read

P = 300
FIRST = int(NOW) - 1400
"""14:30:00 on the day of the test, which begins at 14:53:20."""


class Case(BotCase):
    def features(self):
        there = self.home / "temp"
        there.mkdir()
        self.patched(tempfile, "tempdir", str(there))
        archive = Archive(self.home / "archive")
        self.service = Service(self.store, archive, "the owner's token", clock=lambda: self.now)
        self.deletions = deletion.Deletions(
            self.store, archive, meetings.Pass(self.store, archive, clock=lambda: self.now),
            self.dirs.state, clock=lambda: self.now)
        self.part = stretch.Stretch(self.deletions)
        return (self.part,)

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.client = self.store.pair(self.store.invite("acme"), "laptop", "linux")[0]
        for number in range(4):
            self.record(FIRST + number * P)
        self.by = clock.of(self.store, "acme")

    def record(self, start):
        """Have the server take a recording of the five minutes from `start` on."""
        name = ring.segment_name(ring.VIDEO, start)
        data = content(name, 100)
        status, _ = self.service.upload(
            self.client, name, f"bytes 0-{len(data) - 1}/{len(data)}",
            hashlib.sha256(data).hexdigest(), len(data), io.BytesIO(data), str(start + P - 1))
        self.assertEqual(status, 201)

    def opens(self, *buttons, who=ADMIN):
        self.write(who, "/menu")
        for words in ("Leave out a stretch", *buttons):
            self.press(who, words)
        return self.last(who)

    def left(self):
        """The beginnings of the recordings that are there, as numbers of five minutes."""
        return [(row["start"] - FIRST) // P for row in self.store._all(
            "SELECT start FROM segments ORDER BY start")]

    def made(self):
        """Each stretch that was deleted, as it was asked for."""
        return [(one["from"], one["to"]) for one in deletion.listed(self.store, "acme")]


class Asked(Case):
    def test_it_goes_after_the_second_yes_and_not_before(self):
        first, last = int(NOW) - 900, int(NOW)
        shown = self.opens("The last 15 minutes")
        plan = cli._planned(
            self.deletions.by_owner("acme", {"from": first, "to": last, "dry": True}),
            SimpleNamespace(job="acme", client=None, keep_notes=False, day_notes=False), self.by,
            first, last)
        self.assertEqual(shown.text, "\n".join(plan).replace("`", ""))
        self.assertTrue(shown.text.startswith(
            "This deletes what was recorded for acme from 2026-03-14 14:38:20 +00:00 to 14:53:20 "
            "+00:00: 3 recordings"), shown.text)
        self.assertEqual((shown.rows, self.left(), self.made()),
                         ([["Delete it", "No"]], [0, 1, 2, 3], []))
        self.now += 600     # they are the 15 minutes before the first press
        self.press(ADMIN, "Delete it")
        shown = self.last(ADMIN)
        self.assertEqual(shown.text, "Delete what was recorded for acme from 2026-03-14 14:38:20 "
                                     "+00:00 to 14:53:20 +00:00?\n\nNothing brings it back.")
        self.assertEqual((shown.rows, self.left(), self.made()),
                         ([["Yes, delete it", "No"]], [0, 1, 2, 3], []))
        self.press(ADMIN, "Yes, delete it")
        shown = self.last(ADMIN)
        self.assertRegex(shown.text, r"^Deleted: 3 recordings [^\n]*\n\nWhat this bot has sent "
                                     r"stays in the chats\.$")
        self.assertEqual((shown.rows, self.left(), self.made()),
                         ([["Leave out a stretch", "Menu"]], [0], [(first, last)]))
        self.assertEqual(len(self.chat(ADMIN)), 1, "all of it in one message")

    def test_the_first_yes_alone_deletes_nothing(self):
        self.opens("The last 60 minutes", "Delete it", "No")
        self.assertEqual(self.last(ADMIN).text, stretch.NOTHING)
        self.opens("The last 5 minutes", "No")
        self.assertEqual((self.last(ADMIN).text, self.left(), self.made()),
                         (stretch.NOTHING, [0, 1, 2, 3], []))

    def test_nobody_but_the_owner_and_the_admins(self):
        numbers = f"{FIRST}:{FIRST + P}:{FIRST}:{FIRST + P}"
        for who in (READER, KEEPER):
            self.write(who, "/menu")
            self.assertNotIn("Leave out a stretch", self.last(who).buttons)
            for data in ("", "last:15", "when", f"sure:{numbers}", f"yes:{numbers}"):
                self.assertEqual(self.press_data(who, f"cut:{data}"), bots.NOT_YOURS)
        self.assertEqual((self.left(), self.made()), ([0, 1, 2, 3], []))
        self.opens("The last 15 minutes", "Delete it")
        self.store.people.give("acme", "owner", ADMIN, "subscriber")
        self.assertEqual(self.press(ADMIN, "Yes, delete it"), bots.NOT_YOURS)
        self.assertEqual(self.left(), [0, 1, 2, 3])
        self.opens("The last 15 minutes", "Delete it", "Yes, delete it", who=OWNER)
        self.assertEqual(self.left(), [0])

    def test_where_more_would_go_by_now_they_are_shown_anew(self):
        self.opens("The last 5 minutes", "Delete it")
        self.record(FIRST + 4 * P)
        self.press(ADMIN, "Yes, delete it")
        shown = self.last(ADMIN)
        self.assertTrue(shown.text.startswith(f"{stretch.MORE}\n\nThis deletes what was recorded"))
        self.assertEqual((shown.rows, self.left(), self.made()),
                         ([["Delete it", "No"]], [0, 1, 2, 3, 4], []))
        self.press(ADMIN, "Delete it")
        self.press(ADMIN, "Yes, delete it")
        self.assertEqual(self.left(), [0, 1, 2])

    def test_a_second_tap_is_no_other_yes(self):
        self.opens("The last 5 minutes", "Delete it")
        yes = self.last(ADMIN)
        self.held = True
        self.assertEqual(self.press(ADMIN, "Yes, delete it"), "")
        self.assertEqual(self.press(ADMIN, "Yes, delete it", yes.number), stretch.DELETES)
        self.held = False
        self.work()
        self.assertEqual(len(self.made()), 1)
        self.assertTrue(self.last(ADMIN).text.startswith("Deleted: "))

    def test_no_password_leaves_with_what_goes(self):
        lines = ["These statements from the meetings are deleted:",
                 "  s_1  The password is Rutabaga-77", "See `jobos server deletions acme`."]
        with mock.patch.object(cli, "_planned", return_value=lines):
            shown = self.opens("The last 5 minutes")
        self.assertIn("The password is", shown.text)
        self.assertNotIn("Rutabaga", repr(self.there.shown))
        self.assertEqual(shown.marks, [("code", "jobos server deletions acme")])

    def test_what_this_computer_still_has_goes_too_and_what_is_left_is_said(self):
        with mock.patch.object(of_the_ring, "remove_deleted_there", return_value={"a"}) as there:
            self.opens("The last 5 minutes", "Delete it", "Yes, delete it")
        there.assert_called_once_with(self.dirs, [self.client.id], int(NOW) - 300, int(NOW))
        self.assertIn("\n\n1 recording of that time is still on this computer, such as one that "
                      "another program has open.", self.last(ADMIN).text)

    def test_a_deletion_that_fails_says_how_they_find_out(self):
        for error, says in ((ValueError("Rutabaga"), stretch.FAILED.format(job="acme")),
                            (deletion.DeletionError("bad", "it is not so"), "It is not so.")):
            self.opens("The last 5 minutes", "Delete it")
            logs = self.assertLogs("jobos.server.bot", "ERROR") if type(error) is ValueError \
                else self.assertNoLogs("jobos.server.bot", "ERROR")
            with mock.patch.object(self.deletions, "by_owner", side_effect=error), logs:
                self.press_over(ADMIN, "Yes, delete it")
            self.assertEqual(self.last(ADMIN).text, says)

    def press_over(self, who, words):
        """Press a button whose work may fail, which the bot catches and the test's queue does
        not."""
        self.held = True
        self.press(who, words)
        self.held = False
        while self._work:
            self.bots.line("acme")._worked(self._work.pop(0))

    def test_what_was_confirmed_is_done_also_where_nothing_can_be_shown(self):
        self.opens("The last 5 minutes", "Delete it")
        self.held = True
        self.press(ADMIN, "Yes, delete it")
        with mock.patch.object(type(self.part.desk("acme")), "show", return_value=None):
            self.held = False
            self.work()
        self.assertEqual(len(self.made()), 1)


class Typed(Case):
    def at(self, text):
        return int(self.by.moment(text))

    def test_what_a_person_may_write(self):
        today, before = "2026-03-14T", "2026-03-13T"
        for text, first, last in (
                ("14:05 to 14:20", today + "14:05", today + "14:20"),
                (" 9:05 - 9:20:30 ", today + "09:05", today + "09:20:30"),
                ("14:05-14:20", today + "14:05", today + "14:20"),
                ("14:05\u201314:20", today + "14:05", today + "14:20"),
                ("14:05 until NOW", today + "14:05", today + "14:53:20"),
                ("yesterday 23:50 to today 00:10", before + "23:50", today + "00:10"),
                ("Yesterday 14:05 to 14:20", before + "14:05", before + "14:20"),
                ("2026-03-13 14:05 to 14:20", before + "14:05", before + "14:20"),
                ("2026-03-13T14:05+01:00 to 2026-03-13T14:20+01:00", before + "13:05",
                 before + "13:20"),
                ("2026-03-13T14:05 to 14:20", before + "14:05", before + "14:20")):
            with self.subTest(text=text):
                self.assertEqual(stretch.typed(text, self.by, int(NOW)),
                                 (self.at(first), self.at(last)))

    def test_the_examples_of_the_guide_and_of_the_bot_can_be_written_so(self):
        for text in (read("docs/telegram.md"), stretch.WHEN):
            found = re.findall(r"(?:yesterday |2026-03-13 )?14:05 to (?:14:20|now)", text)
            self.assertEqual(len(found), 4)
            for one in found:
                stretch.typed(one, self.by, int(NOW))

    def test_what_is_none_is_asked_again_with_the_reason(self):
        self.opens("From when to when")
        self.assertEqual((self.last(ADMIN).text, self.last(ADMIN).rows),
                         (stretch.WHEN, [["Cancel"]]))
        for text, why in (("the last hour", stretch.NOT_READ), ("14:05", stretch.NOT_READ),
                          ("25:05 to 26:00", stretch.NOT_READ), ("now to 14:05", stretch.NOT_READ),
                          ("2026-03-13T02:30-03:00", stretch.NOT_READ),     # one with its offset
                          ("2026-02-30 14:05 to 14:20", None), ("14:20 to 14:05", stretch.BACKWARD),
                          ("14:05 to 14:05", stretch.BACKWARD), ("14:05 to 15:00", stretch.COMES),
                          ("15:00 to 15:10", stretch.COMES), ("23:50 to 00:10", stretch.COMES),
                          (None, stretch.NOT_READ)):
            with self.subTest(text=text):
                self.write(ADMIN, text, picture=None if text else b"\xff\xd8\xff")
                shown = self.last(ADMIN)
                self.assertTrue(shown.text.endswith(f"\n\n{stretch.WHEN}"), shown.text)
                self.assertIn(why or "", shown.text)
                self.assertEqual(shown.rows, [["Cancel"]])
        self.assertEqual(self.made(), [])

    def test_a_time_that_comes_twice_is_asked_about(self):
        self.store.job_settings.change("acme", {"zone": "Europe/Berlin"}, "command")
        by, now = clock.of(self.store, "acme"), 1792972800      # 2026-10-26, in the morning
        with self.assertRaisesRegex(ValueError, "02:30 comes twice on 2026-10-25"):
            stretch.typed("2026-10-25 02:30 to 03:30", by, now)
        self.assertEqual(stretch.typed(
            "2026-10-25T02:30+01:00 to 2026-10-25T03:30+01:00", by, now),
            (1792891800, 1792895400))

    def test_a_clock_that_this_computer_does_not_know_needs_the_offset(self):
        """The stretch would be read by another clock, and another one would go."""
        by = clock.by_zone("acme", "Far/Away")
        with self.assertRaisesRegex(ValueError, "does not know the rules of Far/Away"):
            stretch.typed("14:05 to 14:20", by, int(NOW))
        self.assertEqual(stretch.typed("2026-03-14T14:05+00:00 to now", by, int(NOW)),
                         (self.at("2026-03-14T14:05"), int(NOW)))

    def test_the_stretch_that_was_written_is_the_one_that_goes(self):
        self.opens("From when to when")
        self.write(ADMIN, "14:36 to 14:38")
        self.press(ADMIN, "Delete it")
        self.press(ADMIN, "Yes, delete it")
        self.assertEqual((self.left(), self.made()), ([0, 2, 3], [(FIRST + 360, FIRST + 480)]))


if __name__ == "__main__":
    unittest.main()
