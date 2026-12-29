"""What the documents say of the look for a newer JobOS, held against the program itself."""

import re
import unittest

from jobos import newer
from tests import test_newer_said
from tests.documents import flat, read
from tests.test_newer import REQUEST
from tests.test_newer_asked import QUESTION


def blocks(name):
    """The fenced blocks of a document, each as its text."""
    return re.findall(r"(?ms)^```\n(.*?)\n```$", read(name))


class Documents(unittest.TestCase):
    def test_the_request_is_shown_as_it_is_sent(self):
        """Byte for byte. `tests/test_newer.py` holds the same bytes against those that arrive."""
        [shown] = [block for block in blocks("docs/privacy.md") if block.startswith("GET ")]
        lines = shown.split("\n")
        self.assertEqual("".join(f"{line}\r\n" for line in [*lines, ""]), REQUEST.decode("ascii"))
        self.assertEqual(len(lines), 5)
        self.assertIn("Every JobOS sends the same five lines.", flat("docs/privacy.md"))

    def test_both_lines_of_the_status_are_shown_as_it_writes_them(self):
        shown = blocks("docs/update.md")
        self.assertIn(test_newer_said.LINE, shown)
        self.assertIn(test_newer_said.WithoutAnAnswer.SILENCE, shown)

    def test_the_readme_has_the_question_in_its_own_words(self):
        """It lists what the first run asks."""
        self.assertIn(f"- **{QUESTION.split('?')[0]}?** ", read("README.md"))

    def test_the_design_has_the_numbers_and_the_files_of_the_program(self):
        said = flat("ARCHITECTURE.md")
        self.assertIn(f"takes at most {newer.MOST_BYTES:,} bytes", said)
        self.assertEqual((newer.BETWEEN, newer.SECONDS, newer.DAY), ((60, 3600), 10, 24 * 3600))
        for words in ("from a minute to an hour", "waits ten seconds at each step", "is 24 hours",
                      "`look.json` in the configuration directory",
                      "`newer.json` in the state directory"):
            with self.subTest(words):
                self.assertIn(words, said)


if __name__ == "__main__":
    unittest.main()
