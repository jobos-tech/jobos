"""What `jobos update` says once the recorder runs again and records more screens than before."""

import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import autostart, files, update
from jobos.client import pairing, screens_cli
from jobos.client.recorder import screens
from tests.care_update_support import NEW, OLD, SYSTEMS
from tests.test_care_update_finish import Finishing
from tests.test_screens_arrange import FULL_HD, ON_THE_RIGHT

BOTH = [FULL_HD, ON_THE_RIGHT]
SAYS = ("Until this update JobOS recorded your main screen alone. Both of your screens are "
        "recorded, side by side in one picture. `jobos client screens main` records the main one "
        "alone.\n")


class Screens(Finishing):
    """An account whose recorder an update starts again on a computer with two screens."""

    def setUp(self):
        super().setUp()
        self.there, self.gate, self.asked = BOTH, "recording", 0
        self.report = screens.told(BOTH, screens.ALL)
        self.enterContext(mock.patch.object(screens_cli, "every_screen", self.every_screen))
        self.enterContext(mock.patch.object(update, "SCREENS_SECONDS", 0.05))
        self.since = self.dirs.state / screens.SINCE

    def every_screen(self, settings):
        self.asked += 1
        if isinstance(self.there, Exception):
            raise self.there
        return self.there

    def starts(self, role, by="entry", jobos=None):
        super().starts(role, by, jobos)
        if role == "client" and (jobos or self.installed) == NEW:
            told = files.read_json(self.told_by(role))
            files.write_json(self.told_by(role),
                             {**told, "capture": {"gate": self.gate, **self.report}})
            if self.report.get("screens", {}).get("recorded", 0) > 1:
                files.write_json(self.since, {"at": 0})     # as the recorder notes it

    def without_a_wait(self):
        """The update may ask the recorder that it has started, and not wait for it."""
        return mock.patch.object(update, "time", SimpleNamespace(
            monotonic=time.monotonic, time=time.time, sleep=lambda seconds: self.fail("a wait")))

    def silent(self):
        """The update comes to its end and says nothing of the screens."""
        self.updated()
        out = self.finish()
        self.assertIn("The server and the recorder were started again", out)
        self.assertNotIn("screen", out)

    def test_it_is_said_last_on_every_system(self):
        for system in SYSTEMS:
            with self.on(system):
                self.updated()
                self.assertTrue(self.finish().endswith(f".\n{SAYS}"), system)
                files.remove(self.since)
                self.forget()

    def test_the_window_of_an_update_on_windows_prints_it_right_before_it_asks_for_enter(self):
        with self.on("win32"):
            script = update._window_lines(["uv"], self.python, self.tool, [1], self.tmp / "mark",
                                          False)
        finish = " ".join(update.FINISH)
        self.assertRegex(script, rf"& \S.*{finish}\nWrite-Host 'Press Enter to close this window.'")

    def test_of_several_screens_that_were_recorded_before_nothing_is_said(self):
        files.write_json(self.since, {"at": 0})
        self.silent()
        self.assertEqual(self.asked, 0)

    def test_whoever_has_chosen_knows_it(self):
        for chosen in ("all", "main"):
            with self.subTest(chosen):
                files.write_json(self.dirs.config / "recorder.json", {"screens": chosen})
                self.silent()
                files.remove(self.since)
                self.forget()

    def test_with_one_screen_nothing_is_waited_for(self):
        self.there, self.report = [FULL_HD], {}
        with self.without_a_wait():
            self.silent()

    def test_a_computer_that_does_not_tell_its_screens_hinders_no_update(self):
        for silent in (screens.Unknown("Nobody knows."), OSError("no answer")):
            self.there = silent
            self.silent()
            files.remove(self.since)
            self.forget()

    def test_an_x_display_was_recorded_as_a_whole_before(self):
        self.report = screens.told(BOTH, screens.ALL, always=True)
        self.silent()

    def test_where_fewer_are_recorded_than_there_are_nothing_is_said(self):
        """As where Windows gives no picture of all screens together."""
        for report in ({}, {"screens": {"recorded": 1, "says": "The main one."}}):
            self.report = report
            self.silent()
            self.forget()

    def test_a_recorder_that_does_not_record_yet_is_waited_for(self):
        self.gate, slept = "opening", []

        def sleep(seconds):
            slept.append(seconds)
            if len(slept) == 3:
                self.gate = "recording"
                self.starts("client")

        self.updated()
        with mock.patch.object(update, "time", SimpleNamespace(
                monotonic=time.monotonic, time=time.time, sleep=sleep)), \
                mock.patch.object(update, "SCREENS_SECONDS", 3600):
            self.assertTrue(self.finish().endswith(f".\n{SAYS}"))
        self.assertEqual(slept, [autostart.POLL_SECONDS] * 3)

    def test_it_is_not_waited_for_long_and_while_recording_is_paused_not_at_all(self):
        self.gate = "opening"
        self.silent()
        files.remove(self.since)
        self.forget()
        self.gate = "paused"
        pairing.pause(pairing.paused_flag(self.dirs))
        self.updated()
        with self.without_a_wait():
            self.assertNotIn("screen", self.finish())

    def test_a_recorder_that_was_not_started_again_is_not_asked(self):
        self.starts("client", by="hand", jobos=OLD)
        self.first_half()
        self.assertNotIn("screen", self.finish())
        self.assertEqual(self.asked, 0)


if __name__ == "__main__":
    unittest.main()
