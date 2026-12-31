"""Whether the list of what is left out counts on a GNOME desktop with Wayland
(`jobos.client.recorder.counted`): what the recorder keeps of it, and the notifications of the
icon, one when it counts no longer and one when it counts again."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import cli, pairing, watch
from jobos.client.recorder import counted, gnome_extension
from tests import test_client_describe, test_replies_place_notice

NOW = 1773483361
ENDS = {
    "off": "GNOME has switched JobOS's extension off, so password managers and what you left out "
           "are recorded again. `jobos client leave-out extension on` switches it on.",
    "all off": "GNOME has switched all extensions off, and JobOS's with them, so password managers "
               "and what you left out are recorded again. `gsettings set org.gnome.shell "
               "disable-user-extensions false` switches them on.",
    "missing": "JobOS's extension is gone from GNOME, so password managers and what you left out "
               "are recorded again. `jobos client leave-out extension on` installs it.",
    "fails": "JobOS's extension for GNOME gives no answer, so password managers and what you left "
             "out are recorded again. JobOS goes on asking it. For a newer GNOME `jobos update` "
             "can bring one that fits.",
}
AGAIN = ("JobOS leaves out again what is on your list",
         "GNOME runs JobOS's extension again. While a password manager or something else on your "
         "list can be seen, no picture is recorded.")


def ends(why: str) -> tuple[str, str]:
    return "JobOS leaves nothing out anymore", ENDS[why]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.front = Path(tmp.name, "front")
        self.front.mkdir()
        self.state, self.asked, self.now = "off", 0, float(NOW)
        self.enterContext(mock.patch.object(gnome_extension, "on_wayland", self.on_wayland))
        self.enterContext(mock.patch.object(counted, "time", mock.Mock(time=lambda: self.now)))

    def on_wayland(self):
        self.asked += 1
        if isinstance(self.state, Exception):
            raise self.state
        return self.state

    def look(self, tells):
        return counted.look(self.front, tells)


class WhatTheRecorderKeeps(Case):
    def test_where_the_list_has_never_counted_there_is_nothing_to_say(self):
        """As after the setup, which has said that the extension waits for the next login."""
        for self.state in ("waits", "missing", *ENDS):
            self.assertIsNone(self.look(False), self.state)
        self.assertEqual((self.asked, list(self.front.iterdir())), (0, []))

    def test_the_end_is_kept_with_its_moment_and_its_reason(self):
        for self.state in ENDS:
            with self.subTest(self.state):
                self.assertEqual(self.look(True), {"counts": True})
                self.now += 600.7
                found = {"counts": False, "since": int(self.now), "why": self.state}
                self.assertEqual(self.look(False), found)

    def test_a_later_look_says_the_same_and_asks_gnome_no_more(self):
        self.look(True)
        first = self.look(False)
        self.now, self.state = self.now + 86400, "all off"
        self.assertEqual((self.look(False), self.asked), (first, 1))

    def test_when_it_counts_again_the_next_end_is_another_one(self):
        self.look(True)
        self.look(False)
        self.now += 60
        self.assertEqual(self.look(True), {"counts": True})
        self.now += 60
        self.assertEqual(self.look(False)["since"], NOW + 120)

    def test_nothing_has_ended_where_gnome_says_otherwise_by_now_or_is_not_there(self):
        """The extension answers since, an account has another desktop too, or the extension was
        installed anew and waits for a login."""
        self.look(True)
        for self.state in ("runs", "", "waits"):
            self.assertIsNone(self.look(False), self.state)
        self.state = "off"
        self.assertEqual(self.look(False)["why"], "off", "and what was known is kept")

    def test_settings_of_gnome_that_cannot_be_read_are_no_answer_of_the_extension(self):
        self.look(True)
        self.state = OSError("`gsettings get` failed: it is not installed")
        self.assertEqual(self.look(False)["why"], "fails")

    def test_whoever_switches_it_off_with_jobos_has_nothing_to_be_told(self):
        self.look(True)
        for _ in range(2):
            counted.forget(self.front)
            self.assertIsNone(self.look(False))

    def test_a_damaged_file_and_a_full_disk_stop_nothing(self):
        self.look(True)
        for damaged in ("", "[]", '{"counts": 1', '{"counts": false}', '{"since": "x"}'):
            (self.front / counted.FILE).write_text(damaged)
            self.assertIsNone(self.look(False), damaged)
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "no room")):
            self.assertEqual(self.look(True), {"counts": True})


class WhatTheIconSays(Case):
    def says(self, said):
        return counted.notice(self.front, said)

    def test_each_end_is_said_once_with_the_way_back(self):
        for number, why in enumerate(ENDS):
            end = {"counts": False, "since": NOW + number, "why": why}
            with self.subTest(why):
                self.assertEqual(self.says(end), ends(why))
                self.assertLessEqual(len(ENDS[why]), watch.TEXT_MOST)
                self.assertIsNone(self.says(end), "also by an icon that has started since")

    def test_that_it_counts_again_is_said_once_and_only_after_an_end_that_was_said(self):
        counts = {"counts": True}
        self.assertIsNone(self.says(counts), "the first login after the setup")
        self.says({"counts": False, "since": NOW, "why": "off"})
        self.assertEqual(self.says(counts), AGAIN)
        self.assertIsNone(self.says(counts))
        self.assertEqual(self.says({"counts": False, "since": NOW + 9, "why": "off"}), ends("off"))

    def test_a_recorder_that_does_not_know_it_says_nothing(self):
        """One that has just started, one of an older JobOS, and one with another word for why."""
        self.says({"counts": False, "since": NOW, "why": "off"})
        for said in (None, "off", {}, {"counts": False}, {"counts": False, "since": NOW + 1},
                     {"counts": False, "since": NOW + 1, "why": "another"},
                     {"counts": False, "since": "1", "why": "off"}):
            self.assertIsNone(self.says(said), said)

    def test_a_disk_without_room_brings_the_word_and_no_failure(self):
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "no room")):
            self.assertEqual(self.says({"counts": False, "since": NOW, "why": "off"}), ends("off"))


class InTheIcon(test_replies_place_notice.Case):
    """By the report of the recorder that runs, while somebody is at the computer."""

    def setUp(self):
        super().setUp()
        self.held = True
        self.enterContext(mock.patch.object(cli, "_held", lambda dirs: self.held))
        (self.dirs.state / "front").mkdir(parents=True, exist_ok=True)

    def reports(self, why="off", gate="recording", since=NOW, **more):
        said = {"counts": False, "since": since, "why": why} if why else {"counts": True}
        files.write_json(pairing.recorder_dir(self.dirs) / "status.json",
                         test_client_describe.status(gate, list=said, **more))

    def test_it_is_said_within_a_minute_and_once(self):
        self.assertEqual(self.said(), [])
        self.reports()
        self.assertEqual(self.said(watch.LOOK_SECONDS + 1), [ends("off")])
        self.assertEqual(self.said(3600), [])
        self.reports(None)
        self.assertEqual(self.said(3600), [AGAIN])

    def test_an_icon_that_starts_anew_does_not_say_it_again(self):
        self.reports()
        self.said()
        self.icon = type(self.icon)(self.dirs, self.face)
        self.assertEqual(self.said(), [])
        self.reports(since=NOW + 1)
        self.assertEqual(self.said(), [ends("off")], "another end")

    def test_it_waits_for_the_person_and_for_the_recording(self):
        self.locked = True
        self.reports("all off")
        self.assertEqual(self.said(), [])
        self.locked = False
        self.reports("all off", gate="paused")
        self.assertEqual(self.said(), [], "nothing is recorded")
        self.reports("all off")
        self.held = False
        self.assertEqual(self.said(), [], "the report of a recorder that has ended")
        self.held = True
        self.assertEqual(self.said(), [ends("all off")])


if __name__ == "__main__":
    unittest.main()
