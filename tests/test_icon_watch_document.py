"""docs/icon.md on where the icon is, on the notifications, on macOS's question about them and on
the start at login, held against what the program says."""

import re
import unittest
from pathlib import Path

from jobos.client import icon, watch
from jobos.client.recorder import counted, screens
from tests.test_agent_install import fenced, refused
from tests.test_icon_watch import HOUR, Desk

TEXT = (Path(__file__).resolve().parent.parent / "docs" / "icon.md").read_text(encoding="utf-8")
FLAT = " ".join(TEXT.split())


class WhatItSays(Desk):
    NOT_ON_A_MAC = "JobOS has recorded no picture for 15 minutes"
    ON_GNOME = {counted.ENDED, counted.AGAIN[0], f"JobOS records {screens.part(1, 2)}"}

    def rows(self):
        """The first column of the table: what JobOS says."""
        table = TEXT.partition("| What JobOS says |")[2].partition("\n\n")[0]
        return re.findall(r"^\| (JobOS [^|]+) \|", table, re.MULTILINE)

    def pause(self, text=""):
        """A pause without an end, or with the text of one that ends."""
        self.flag.write_text(text, encoding="utf-8")

    def test_the_example_is_what_a_person_reads(self):
        self.passes(60)
        self.ended()
        [said] = self.nothing(watch.GAP_SECONDS)
        title, text = TEXT.split("```\n")[1].split("\n", 1)
        self.assertEqual((said.title, re.sub(r"\d\d:\d\d", "14:12", said.text)),
                         (title, " ".join(text.split())))

    def test_the_table_has_everything_that_a_mac_is_told(self):
        """One thing after the other goes wrong, and the person ends it."""
        self.passes(60)
        self.passes(watch.GAP_SECONDS, picture=False)
        self.passes(watch.GAP_SECONDS, sound=False)
        self.pause(f"until {self.now + 600} since {self.now}")
        self.nothing(600)
        self.flag.unlink()
        self.passes(60)
        self.pause()
        self.nothing(HOUR)
        self.flag.unlink()
        self.passes(60)
        self.stopped()
        self.nothing(HOUR)
        self.starts()
        self.passes(60)
        self.ended()
        self.nothing(watch.GAP_SECONDS)
        said = [found.title for _at, found in self.said]
        self.assertEqual(sorted(said),
                         sorted(set(self.rows()) - {self.NOT_ON_A_MAC} - self.ON_GNOME))
        self.assertEqual(len(said), 6)

    def test_the_table_has_what_is_told_of_the_extension_of_gnome(self):
        self.assertLessEqual(self.ON_GNOME, set(self.rows()))

    def test_the_table_has_what_is_never_told_on_a_mac(self):
        """A window of the list keeps the whole picture from being recorded elsewhere."""
        for system in ("win32", "linux"):
            with self.subTest(system):
                self.watch = watch.Watch(self.dirs, system)
                self.passes(60)
                [said] = self.passes(watch.HIDDEN_SECONDS,
                                     front={"left_out": ["KeePassXC"], "since": self.now})
                self.assertEqual(said.title, self.NOT_ON_A_MAC)
        self.assertIn(self.NOT_ON_A_MAC, self.rows())

    def test_its_times_are_those_of_the_program(self):
        for seconds, words in ((watch.GAP_SECONDS, "After five minutes at the computer"),
                               (watch.LOST_SECONDS, "it comes after one minute"),
                               (watch.AWAY_SECONDS, "in the last ten minutes"),
                               (watch.HOUR, "at the computer for an hour since")):
            with self.subTest(words):
                self.assertIn(words, FLAT)
                self.assertEqual({"one": 60, "five": 300, "ten": 600, "an": 3600}[
                    re.search(r"(one|five|ten|an) (?:minutes?|hour)", words)[1]], seconds)


class WhereItIs(unittest.TestCase):
    def test_on_windows_the_page_says_it_as_the_setup_does(self):
        self.assertIn(icon.HIDDEN, FLAT)


class WhatItAsks(unittest.TestCase):
    def test_the_question_and_the_way_back_are_told_as_the_program_tells_them(self):
        asked, refused_ = icon.NOTIFICATIONS["asked"], icon.NOTIFICATIONS["refused"]
        for words, said in (("at the top right of the screen", asked),
                            ("with the title \"JobOS\" Notifications", asked),
                            ("Put the mouse on it, choose Options, and then Allow. A click "
                             "anywhere else on it counts as a no", asked),
                            ("open System Settings, Notifications, JobOS, and switch on Allow "
                             "notifications.", refused_)):
            with self.subTest(words):
                self.assertIn(words, FLAT)
                self.assertIn(words, said)

    def test_jobos_takes_every_command_that_is_named(self):
        named = {line for line in fenced(TEXT)[0] if line.startswith("jobos ")}
        named |= set(re.findall(r"`(jobos [^`]+)`", TEXT.replace("\n", " ")))
        self.assertLess({"jobos client icon on", "jobos client icon off",
                         "jobos client icon status", "jobos client autostart off"}, named)
        for command in sorted(named):
            with self.subTest(command):
                self.assertEqual(refused(command), "")


if __name__ == "__main__":
    unittest.main()
