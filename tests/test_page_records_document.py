"""What the documents say of the records on the server's page holds of the page: its own words, what
it shows of a record and where, and how far back the daily pass looks for meetings without one.
"""

import re
import unittest

from tests.documents import ROOT, flat
from tests.test_fast_told_documents import section as part

PAGE = ROOT / "jobos/server/pagefiles"
SKILL = ROOT / "jobos/hermes_plugin/skills/evening/SKILL.md"


class Case(unittest.TestCase):
    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)


class ThePage(Case):
    def setUp(self):
        self.code = (PAGE / "records.js").read_text(encoding="utf-8")

    def test_the_record_of_a_meeting_and_the_words_that_the_page_has_for_it(self):
        text = part("docs/page.md", "## The picture, the sound and the transcript")
        since = "More of the meeting's words have come since."
        self.says(text, "in the list of the meetings and over the transcript", f"`{since}`",
                  "\"Show all\"", "`jobos server note remove`", "within a minute",
                  "(agents.md#the-record-of-each-meeting)")
        self.says(self.code, since, '"Show all"')

    def test_how_much_of_what_is_to_be_done_is_seen_at_once(self):
        self.says(part("docs/page.md", "## The picture, the sound and the transcript"),
                  "you see that list whole as long as it has no more than fourteen lines")
        self.says(self.code, "const TASKS = 14;")

    def test_the_record_of_a_day(self):
        self.says(part("docs/page.md", "## Work"), "(agents.md#the-daily-pass)",
                  "A week and a month have none.")

    def test_the_guide_of_the_agent_leads_to_both(self):
        self.says(part("docs/agents.md", "### The record of each meeting"),
                  "(page.md#the-picture-the-sound-and-the-transcript)", "(page.md#work)")

    def test_the_daily_pass_looks_back_for_as_long_as_the_page_goes_by(self):
        """The page leaves out one day, since its clock can be another one than that of the job."""
        days = re.search(r"`days` is (\d+)", SKILL.read_text(encoding="utf-8"))[1]
        [held] = re.findall(r"PASS_DAYS = (\d+);", self.code)
        self.assertEqual((int(days), int(held)), (14, 13))


class TheCommand(Case):
    def test_each_mark_of_a_meeting_is_named(self):
        self.says(flat("docs/meetings.md"), "With `--json` each meeting has `record`",
                  "and `note`, the identifier of that record.",
                  "One that has a record has its `title` as well.")


if __name__ == "__main__":
    unittest.main()
