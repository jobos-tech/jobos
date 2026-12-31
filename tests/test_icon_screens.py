"""The notice of the icon that a screen is not recorded, because the desktop has let JobOS see fewer
than there are now (`screens.notice`). On GNOME a screen that comes later is one that nobody has
allowed yet."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import cli, pairing, watch
from jobos.client.recorder import screens
from tests import test_client_describe, test_replies_place_notice

ONE_OF_TWO = (
    "JobOS records one of your 2 screens",
    "Choose Allow the other screen now in the menu of the icon, or run `jobos client allow`. Your "
    "desktop asks then which screens JobOS may see.")
ONE_OF_THREE = (
    "JobOS records one of your 3 screens",
    "Choose Allow the other screens now in the menu of the icon, or run `jobos client allow`. Your "
    "desktop asks then which screens JobOS may see.")
TWO_OF_THREE = "JobOS records 2 of your 3 screens", ONE_OF_TWO[1]


class WhatIsSaid(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.front = Path(tmp.name)

    def says(self, recorded, there):
        return screens.notice(self.front, recorded, there)

    def test_each_state_of_the_screens_is_said_once(self):
        """Also by an icon that has started since: what was said lies in a file."""
        for recorded, there, said in (
                (1, 1, None), (1, 2, ONE_OF_TWO), (1, 2, None), (1, 1, None), (1, 2, None),
                (1, 3, ONE_OF_THREE), (1, 2, None), (1, 3, None)):
            self.assertEqual(self.says(recorded, there), said, (recorded, there))

    def test_it_is_said_again_once_the_desktop_has_allowed_more_in_between(self):
        for recorded, there, said in (
                (1, 2, ONE_OF_TWO), (2, 2, None), (1, 1, None), (1, 2, ONE_OF_TWO),
                (2, 3, TWO_OF_THREE), (1, 1, None), (2, 3, None), (3, 3, None),
                (2, 3, TWO_OF_THREE)):
            self.assertEqual(self.says(recorded, there), said, (recorded, there))

    def test_it_has_room_on_every_desktop_of_linux(self):
        for title, text in (ONE_OF_TWO, ONE_OF_THREE, TWO_OF_THREE):
            self.assertLessEqual(len(text), watch.TEXT_MOST)

    def test_a_damaged_file_is_none_that_says_what_was_said(self):
        for damaged in ("", "{}", "[1, 2]", '[["1", 2]]', "[[1]]", "[[]]"):
            (self.front / screens.TOLD).write_text(damaged, encoding="utf-8")
            self.assertEqual(self.says(1, 2), ONE_OF_TWO, damaged)

    def test_where_it_cannot_be_kept_nothing_is_said(self):
        """It would come every fifteen seconds. The menu says it all the time."""
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "no room")):
            self.assertIsNone(self.says(1, 2))
        self.assertEqual(self.says(1, 2), ONE_OF_TWO)


class InTheIcon(test_replies_place_notice.Case):
    """By the report of the recorder that runs, while somebody is at the computer."""

    def setUp(self):
        super().setUp()
        self.held = True
        self.enterContext(mock.patch.object(cli, "_held", lambda dirs: self.held))
        (self.dirs.state / "front").mkdir(parents=True, exist_ok=True)

    def reports(self, recorded=1, there=2, gate="recording", session="wayland"):
        allowed = {} if there is None else {"allowed": {"screens": [recorded, there]}}
        files.write_json(pairing.recorder_dir(self.dirs) / "status.json",
                         test_client_describe.status(gate, session_type=session, **allowed))

    def test_it_is_said_when_the_screen_has_come_and_once(self):
        self.reports(1, 1)
        self.assertEqual(self.said(), [])
        self.reports()
        self.assertEqual(self.said(watch.LOOK_SECONDS + 1), [ONE_OF_TWO])
        self.assertEqual(self.said(3600), [])

    def test_no_pause_and_no_new_start_brings_it_again(self):
        self.reports()
        self.assertEqual(self.said(), [ONE_OF_TWO])
        for gate, there in (("paused", 2), ("opening", None), ("recording", None)):
            self.reports(there=there, gate=gate)
            self.assertEqual(self.said(), [], gate)
        self.icon = type(self.icon)(self.dirs, self.face)
        self.reports()
        self.assertEqual(self.said(), [])

    def test_it_waits_for_the_person_and_for_the_recording(self):
        self.reports()
        self.locked = True
        self.assertEqual(self.said(), [])
        self.locked, self.held = False, False
        self.assertEqual(self.said(), [], "the report of a recorder that has ended")
        self.held = True
        self.assertEqual(self.said(), [ONE_OF_TWO])

    def test_nothing_is_said_where_no_desktop_can_be_asked(self):
        """Windows gives no picture of the two together, and JobOS tries it again by itself."""
        self.reports(session="desktop")
        self.assertEqual(self.said(), [])


if __name__ == "__main__":
    unittest.main()
