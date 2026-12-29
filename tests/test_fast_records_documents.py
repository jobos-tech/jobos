"""What the documents say of the record of a meeting, held against the code."""

import re
import unittest

from jobos.server import app, records
from tests.documents import flat, read
from tests.test_fast_records_next import NEXT


class WhatTheDocumentsSay(unittest.TestCase):
    def setUp(self):
        self.architecture = flat("ARCHITECTURE.md")
        [self.section] = re.findall(r"^### When a meeting's record is due\n(.*?)^### ",
                                    read("ARCHITECTURE.md"), re.M | re.S)

    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)

    def test_the_numbers_of_the_rule(self):
        self.says(" ".join(self.section.split()),
                  f"the near side has at least {records.TOOK_PART} words",
                  f"nobody said a word in the last {records.SILENCE_SECONDS} seconds",
                  f"ended within the last {records.RECENT // 3600} hours",
                  f"the others have said at least {records.MORE_WORDS} words since",
                  f"after {records.TRY_SECONDS // 60} minutes without one",
                  f"There are {records.TRIES} tries for a message")

    def test_each_way_in_which_a_handout_ends_is_named_once_in_both_places(self):
        ways = re.findall(r"^\| `(\w+)` \|", self.section, re.M)
        self.assertEqual(ways, re.findall(r"^    (\w+)  +\S", records.__doc__, re.M))
        self.assertEqual(sorted(ways), ["deleted", "given_up", "gone", "written"])

    def test_the_request_and_the_refusals(self):
        self.says(self.section, NEXT.replace("acme", "<job>"), '`{"not_made": "<meeting>"}`',
                  "`again`", "`last_try`", "`call_ended`")
        self.says(self.architecture, "the error `other_words` with the status "
                                     f"{app._STATUS['other_words']}")
        self.says(app.__doc__, "POST /v1/owner/jobs/<job>/records/next", "`not_made`", "`wording`")

    def test_what_the_answer_to_a_deletion_can_have(self):
        for document in ("ARCHITECTURE.md", "docs/protocol.md"):
            self.says(flat(document), "`being_written`")

    def test_what_a_pass_is_told_of_the_record_of_a_meeting(self):
        self.says(flat("docs/passes.md"), "refuses it with `stale` before",
                  "It is refused with `other_words`")
        self.assertIn("stale", app._STATUS)


if __name__ == "__main__":
    unittest.main()
