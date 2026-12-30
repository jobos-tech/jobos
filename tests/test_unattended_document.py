"""What the guide says of a computer at which nobody is, and of one on its battery, held against the
code."""

import re
import unittest

from jobos.server import battery, text_engines, unattended
from tests.documents import flat, read

SCREENS, MEETINGS = "docs/screen-words.md", "docs/meetings.md"


class WhatTheGuideSays(unittest.TestCase):
    def says(self, name, *sentences):
        text = flat(name)
        for sentence in sentences:
            with self.subTest(document=name, sentence=sentence):
                self.assertIn(sentence, text)

    def test_when_nobody_is_at_the_computer(self):
        self.assertEqual((unattended.AWAY_SECONDS, unattended.NOBODY), (300, ("locked", "dark")))
        self.says(SCREENS, "while the screen is locked or dark, and once no key and no mouse was "
                           "touched for five minutes while the computer plays nothing")

    def test_what_the_reading_takes_then(self):
        [row] = re.findall(r"^\| `share` \|.*", read(SCREENS), re.M)
        for words in ("while somebody is at the computer", f"; {text_engines.SHARE} without it",
                      "While nobody is there it has one whole processor"):
            with self.subTest(words=words):
                self.assertIn(words, row)

    def test_from_when_on_a_battery_is_left_alone(self):
        for name in (SCREENS, MEETINGS):
            self.says(name, f"less than {battery.LOW} percent is left",
                      f"until the power is plugged in or more than {battery.LOW} percent is left "
                      "again")


if __name__ == "__main__":
    unittest.main()
