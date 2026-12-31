"""docs/icon.md on the menu of the icon, held against the one that the code makes."""

import os
import re
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files
from jobos.client import icon_linux, icon_menu, leave_out, pairing
from jobos.client.reader import run as reader
from tests import icon_case as case
from tests.icon_case import FIREFOX, NOW

TEXT = (Path(__file__).resolve().parent.parent / "docs" / "icon.md").read_text(encoding="utf-8")
MENU = TEXT.partition("\n## The menu\n")[2].partition("\n## ")[0]
"""The section on the menu. In the others the marks around a word can stand for something else."""


class TheMenu(case.Computer):
    def setUp(self):
        super().setUp()
        self.menu = icon_menu.Menu(self.dirs, self.fail, clock=lambda: NOW, system=self.system)

    def texts(self, items=None):
        """The text of every item, also of those in the menus below."""
        for item in self.menu.shown().menu if items is None else items:
            yield item.text
            yield from self.texts(item.items)

    def test_the_pictures_show_the_menus_of_the_code(self):
        """A picture is held by the words that describe it. Where a word of the menu changes, both
        have to be made anew."""
        def described(picture):
            [words] = re.findall(rf"!\[.*?, from top to bottom: (.*?)\]\({picture}\)", TEXT)
            return words

        def read(items):
            return " ".join(item.text if item.text.endswith(".") else item.text + "."
                            for item in items if item.text)

        leave_out.add(self.dirs, case.SIGNAL, "Signal")
        recording = self.menu.shown().menu
        self.assertEqual(described("icon-recording.png"), read(recording))
        [listed] = [item.items for item in recording if item.text == "What is left out"]
        self.assertEqual(described("icon-left-out.png").partition(" Below them")[0],
                         read(listed[:3]))
        pairing.pause(self.flag, NOW + 1800)
        self.assertEqual(described("icon-paused.png"), read(self.menu.shown().menu))

    def test_every_item_that_the_page_names_is_in_the_menu_of_some_state(self):
        texts = set(self.texts())
        leave_out.add(self.dirs, FIREFOX, "Firefox")
        texts |= set(self.texts())
        pairing.pause(self.flag)
        texts |= set(self.texts())
        self.flag.unlink()
        self.recorder_says("consent_needed")
        texts |= set(self.texts())
        for self.menu.system, allowed in (
                ("darwin", {"microphone": "denied"}), ("darwin", {"microphone": "unknown"}),
                ("win32", {"microphone": "denied"}), ("linux", {"screens": [1, 2]})):
            self.recorder_says(capture={"gate": "recording", "error": "", "allowed": allowed,
                                        "session_type": "wayland"})
            texts |= set(self.texts())
        self.held = False
        texts |= set(self.texts())
        reader.switch_on(self.dirs, ["User Name"])
        files.write_json(reader.status_file(self.dirs),
                         {"front": 2, "say": [], "front_at": int(NOW)})
        texts |= set(self.texts())
        named = {one for one in re.findall(r"`([^`\n]+)`", MENU) if not one.startswith("jobos ")}
        self.assertGreater(len(named), 4)
        self.assertEqual(named - texts, set())
        self.assertEqual({one for one in re.findall(r"^- \*\*(.+?)\*\*", MENU, re.MULTILINE)}
                         - texts, set())


class OnLinux(unittest.TestCase):
    def test_the_page_has_what_the_sentences_of_a_computer_name_that_lacks_something(self):
        """Whoever reads such a sentence looks here for the way on."""
        there = TEXT.partition("\n### On a Linux desktop\n")[2].partition("\n## ")[0]
        for sentence, name, way in (
                (icon_linux.NO_PLACE, "appindicator", "gnome-shell-extension-appindicator"),
                (icon_linux.NO_BINDINGS, "python3-gi", "`python3-gi`")):
            with self.subTest(name):
                self.assertIn(name, sentence.lower())
                self.assertIn(way, there)

    def test_the_journal_is_that_of_the_icons_unit(self):
        """As it is without a home of JobOS's own, whose unit has a mark in its name."""
        with mock.patch.dict(os.environ):
            os.environ.pop("JOBOS_HOME", None)
            unit = autostart._Systemd("icon").unit
        self.assertIn(f"`journalctl --user -u {unit}`", TEXT)


if __name__ == "__main__":
    unittest.main()
