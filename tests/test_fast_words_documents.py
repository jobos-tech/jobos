"""What the documents say of the words of a meeting, held against the code."""

import re
import unittest

from jobos.server import clock, hearing, run, transcribe
from tests.documents import flat, read

GUIDE = "docs/meetings.md"
NUMBERS = {2: "two", 3: "three", 4: "four"}


class WhatTheDocumentsSay(unittest.TestCase):
    def setUp(self):
        self.guide, self.architecture = flat(GUIDE), flat("ARCHITECTURE.md")

    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)

    def test_the_order_of_the_work(self):
        self.assertEqual((hearing.RECENT, transcribe.OLD_ONES, hearing.TRIES), (3600, 4, 2))
        self.says(self.guide, "have ended within the last hour come first",
                  "Every fourth is another one", "is tried once more")
        self.says(self.architecture, "whose mark went within the last hour, come first",
                  "Every fourth is one of the others", "A segment that failed is tried once more")

    def test_the_threads_of_the_recognizer(self):
        most = NUMBERS[transcribe.THREADS]
        self.says(self.guide, f"is given {most} threads, or as many as the server's computer has "
                              "processors where these are fewer",
                  f"a quarter of the processors where that is less than {most}, and at least one")
        self.says(self.architecture, f"The value is {most}, or the number of processors where",
                  f"a quarter of the processors, {most} at the most and one at the least",
                  f"less than {transcribe.FRESH_SECONDS} seconds old")

    def test_where_two_recordings_meet(self):
        near = f"within {NUMBERS[hearing.BORDER_SECONDS]} seconds of"
        self.says(self.architecture, f"the one ends {near} the end of its segment's sound",
                  f"the other begins {near} the beginning of the next segment",
                  f"more than {NUMBERS[hearing.GAP_SECONDS]} seconds less sound than the time")

    def test_how_long_one_recording_may_take(self):
        self.assertEqual((transcribe.allowed(0), transcribe.allowed(300)), (1800, 1800 + 6 * 300))
        self.says(self.architecture,
                  "longer than half an hour plus six times the segment's length")

    def test_every_setting_of_the_recognizer_has_a_row(self):
        rows = re.findall(r"^\| `(\w+)` \|", read(GUIDE), re.M)
        for name in run.KINDS:
            if name.startswith("transcribe."):
                with self.subTest(name=name):
                    self.assertIn(name.partition(".")[2], rows)

    def test_the_line_of_a_hole_is_the_one_that_is_printed(self):
        begins = 1773483900         # 10:25 in UTC
        hole = {"start": begins, "end": begins + 299, "waits": False, "reason": transcribe.MISSING}
        [line] = transcribe.lines({"turns": [], "missing": [hole]}, clock.by_zone("acme", "UTC"))
        self.assertIn(f"\n{line}\n", read(GUIDE))


if __name__ == "__main__":
    unittest.main()
