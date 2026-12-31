"""What `jobos client delete` and JobOS's icon say of a deletion that is done: the time that was
asked for is the one of which nothing is left. The recordings go as a whole and reach further, and
of what was recorded in that further time only a part went."""

import unittest
from datetime import datetime

from jobos.client import icon_menu, pairing
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

FIRST = NOW - 300
"""Where the stretch of `--last 5m` begins: 2 minutes and 31 seconds into the third period."""

PERIOD, LAST_PERIOD = T0 + 600, T0 + 900
"""Where the recordings of that period begin, and those that are being written."""


class Case(support.Computer):
    def both(self, track, start, ended):
        """A recording that this computer and its server have. Returns its name."""
        name = self.recording(track, start, ended=ended)
        self.server.kept[name] = start, ended
        return name

    def says(self, *words, status=0):
        """What the command says behind its question, a line each, and what the icon says of it."""
        found, out, err = self.delete(*words, "--yes")
        self.assertEqual(found, status, err)
        self.all = out + err
        return (out.rpartition("It cannot be undone.\n")[2].splitlines(),
                icon_menu._word("delete 5m", found, out, err)[1])

    def between(self, first, last):
        return ("--from", datetime.fromtimestamp(first).isoformat(),
                "--to", datetime.fromtimestamp(last).isoformat())

    def minute(self, seconds):
        return self.at(seconds)[:-3]


class WhatIsGone(Case):
    def test_a_file_that_reaches_back_went_whole_and_one_that_was_closed_before_stays(self):
        """The recorder had closed the sound's file early, because nothing was to be heard. So that
        holds nothing of the last five minutes, and the picture's file does."""
        sound = self.both("a", PERIOD, PERIOD + 100)
        self.both("v", PERIOD, PERIOD + 299)
        self.recording("v", LAST_PERIOD, ended=NOW - 1)
        lines, icon = self.says("--last", "5m")
        self.assertEqual(lines[:3], [
            f"Deleted: everything from {self.at(FIRST)} to {self.at(NOW)}, here and on the server. "
            f"Recordings go whole, so a part of what was recorded from {self.at(PERIOD)} on went "
            "too.",
            f"Deleted here: 2 recordings from {self.at(PERIOD)} to {self.at(NOW - 1)}.",
            f"Deleted on the server: 1 recording from {self.at(PERIOD)} to "
            f"{self.at(PERIOD + 299)}."])
        self.assertEqual(
            icon, f"Deleted: everything from {self.minute(FIRST)} to {self.minute(NOW)}, here and "
                  f"on the server. Recordings go whole, so a part of what was recorded from "
                  f"{self.minute(PERIOD)} on went too.")
        self.assertEqual((self.in_the_ring(), list(self.server.kept)), ([sound], [sound]))

    def test_where_no_file_reaches_further_nothing_more_went(self):
        self.both("v", LAST_PERIOD, NOW - 1)
        lines, icon = self.says(*self.between(LAST_PERIOD, NOW))
        self.assertEqual(lines[0], f"Deleted: everything from {self.at(LAST_PERIOD)} to "
                                   f"{self.at(NOW)}, here and on the server.")
        self.assertEqual(icon, f"Deleted: everything from {self.minute(LAST_PERIOD)} to "
                               f"{self.minute(NOW)}, here and on the server.")

    def test_one_can_reach_beyond_the_end_as_well(self):
        for first, last, reach in (
                (PERIOD, PERIOD + 100, "up to {ends}"),
                (PERIOD + 60, PERIOD + 299, "from {begins} on"),
                (PERIOD + 60, PERIOD + 120, "from {begins} on and up to {ends}")):
            with self.subTest(reach):
                self.both("v", PERIOD, PERIOD + 299)
                lines, icon = self.says(*self.between(first, last))
                for said, by in ((lines[0], self.at), (icon, self.minute)):
                    further = reach.format(begins=by(PERIOD), ends=by(PERIOD + 299))
                    self.assertEqual(said, (
                        f"Deleted: everything from {by(first)} to {by(last)}, here and on the "
                        "server. Recordings go whole, so a part of what was recorded "
                        f"{further} went too."))

    def test_what_only_the_server_had_reaches_as_far(self):
        self.server.kept["v"] = PERIOD, PERIOD + 299
        lines, _icon = self.says("--last", "5m")
        self.assertEqual(lines[0].partition(". ")[2], (
            "Recordings go whole, so a part of what was recorded from "
            f"{self.at(PERIOD)} on went too."))

    def test_the_icon_says_the_minute_and_nothing_more_of_the_same_one(self):
        """`--last` has begun twenty seconds into the period: at the icon both are one minute."""
        self.both("v", LAST_PERIOD, NOW - 1)
        lines, icon = self.says(*self.between(LAST_PERIOD + 20, NOW))
        self.assertIn(f"from {self.at(LAST_PERIOD)} on went too.", lines[0])
        self.assertEqual(icon, f"Deleted: everything from {self.minute(LAST_PERIOD)} to "
                               f"{self.minute(NOW)}, here and on the server.")
        self.both("v", PERIOD, PERIOD + 299)
        lines, icon = self.says(*self.between(PERIOD, PERIOD + 290))
        self.assertIn(f" up to {self.at(PERIOD + 299)} went too.", lines[0])
        self.assertTrue(icon.endswith("here and on the server."), icon)

    def test_nothing_is_recorded_after_now(self):
        """Of a file that was never closed nobody can tell the end: it can be as long as its period,
        which is not over yet."""
        self.recording("v", LAST_PERIOD, ended=LAST_PERIOD)
        lines, _icon = self.says("--last", "1m")
        self.assertEqual(lines[0].partition(". ")[2], (
            "Recordings go whole, so a part of what was recorded from "
            f"{self.at(LAST_PERIOD)} on went too."))

    def test_a_computer_without_a_server_says_here(self):
        self.recording("v", LAST_PERIOD, ended=NOW - 1)
        pairing.clear(self.dirs)
        lines, icon = self.says(*self.between(LAST_PERIOD, NOW))
        self.assertEqual(lines[0], f"Deleted: everything from {self.at(LAST_PERIOD)} to "
                                   f"{self.at(NOW)}, here.")
        self.assertEqual(icon, f"Deleted: everything from {self.minute(LAST_PERIOD)} to "
                               f"{self.minute(NOW)}, here.")

    def test_what_a_meeting_loses_stands_behind_the_time_that_was_asked_for(self):
        self.both("v", PERIOD, PERIOD + 299)
        self.server.counts.update(meetings=1, notes=1, read_by=1)
        lines, icon = self.says("--last", "5m")
        self.assertEqual(icon[:icon.index("1 agent")], (
            f"Deleted: everything from {self.minute(FIRST)} to {self.minute(NOW)}, here and on the "
            "server; 1 meeting loses the words of that time; 1 record of a meeting is deleted. "
            "Recordings go whole, so a part of what was recorded from "
            f"{self.minute(PERIOD)} on went too. "))
        self.assertIn("; 1 record of a meeting is deleted. 1 agent has read some of ", lines[2])
        self.assertEqual(icon.partition("1 agent")[2], lines[2].partition("1 agent")[2])


class WhatIsLeft(Case):
    """Where something is left, nobody says that everything is gone."""

    WHOLE = "Recordings go whole, so a part of what was recorded from {} on went too."

    def setUp(self):
        super().setUp()
        self.both("v", PERIOD, PERIOD + 299)

    def test_nothing_there_at_all(self):
        lines, icon = self.says(*self.between(T0, T0 + 200))
        self.assertEqual(lines[:2], ["Nothing of that time was on this computer.",
                                     "The server has nothing of that time."])
        self.assertEqual(icon, " ".join(lines[:2]))

    def test_a_deletion_that_is_not_complete(self):
        """What went reaches back all the same, and the icon says that last: it has less room than
        a terminal, and what is left comes first."""
        def away():
            self.server.away = True

        def refuses():
            self.server.refuses = 403, "too_old", "only the owner deletes that"

        def goes_on():
            self.server.counts["unfinished"] = 2

        for happens in (away, refuses, goes_on):
            with self.subTest(happens.__name__):
                self.recording("v", PERIOD, ended=PERIOD + 299)
                self.server.away, self.server.refuses = False, None
                happens()
                lines, icon = self.says("--last", "5m", status=1)
                self.assertNotIn("everything from", self.all)
                self.assertIn(self.WHOLE.format(self.at(PERIOD)), lines)
                self.assertTrue(icon.startswith("Deleted here: 1 recording from "), icon)
                self.assertTrue(icon.endswith(" " + self.WHOLE.format(self.minute(PERIOD))), icon)

    def test_a_file_that_the_system_does_not_remove(self):
        kept = self.recording("v", LAST_PERIOD, ended=NOW - 1)
        with self.in_use(kept):
            lines, icon = self.says("--last", "5m", status=1)
        self.assertNotIn("everything from", self.all)
        self.assertIn(self.WHOLE.format(self.at(PERIOD)), lines)
        self.assertRegex(icon, rf"{kept} \(in use\) could not be deleted\. ")

    def test_what_an_earlier_pairing_has_at_the_server_stays_there(self):
        """The question has said it, but a click in the icon's menu asks nothing."""
        for count, stays in ((1, "1 recording of that time, which this computer delivered under an "
                                 "earlier pairing, stays there until the server's owner deletes "
                                 "it."),
                             (2, "2 recordings of that time, which this computer delivered under "
                                 "an earlier pairing, stay there until the server's owner deletes "
                                 "them.")):
            with self.subTest(count):
                self.both("v", PERIOD, PERIOD + 299)
                self.server.counts["earlier"] = count
                lines, icon = self.says("--last", "5m")
                self.assertNotIn("everything from", self.all)
                self.assertTrue(lines[1].startswith("Deleted on the server: 1 recording from "))
                self.assertTrue(lines[1].endswith(f". {stays}"), lines[1])
                self.assertEqual(lines[2], self.WHOLE.format(self.at(PERIOD)))
                self.assertTrue(icon.endswith(f"{stays} {self.WHOLE.format(self.minute(PERIOD))}"))
                lines, icon = self.says("--last", "5m")
                self.assertEqual(lines[1], "The server has nothing of that time from the present "
                                           f"pairing. {stays}")
                self.assertIn(stays, icon)

    def test_what_a_server_did_not_say_beforehand_is_not_known(self):
        """One of an older JobOS does not say whether it keeps something of an earlier pairing."""
        self.server.older = True
        lines, _icon = self.says("--last", "5m")
        self.assertNotIn("everything from", self.all)
        self.assertTrue(lines[0].startswith("Deleted here: 1 recording from "), lines[0])
        self.assertEqual(lines[2], self.WHOLE.format(self.at(PERIOD)))


if __name__ == "__main__":
    unittest.main()
