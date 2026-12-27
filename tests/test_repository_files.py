"""The files that a public repository has for its readers: how to report a weakness.

They are prose for strangers, so what is held here is what would mislead one: a link that leads
nowhere, an address that takes no private report, and a promise that nobody made.
"""

import re
import unittest
from pathlib import Path

from tests.test_agent_install import headings
from tests.test_readme import README

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = re.search(r"^git clone (https://\S+)$", README, re.MULTILINE)[1]
PRIVATE_FORM = f"{REPOSITORY}/security/advisories/new"
PAGES = ("SECURITY.md",)


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class Pages(unittest.TestCase):
    def test_every_link_leads_to_a_file_or_a_heading_or_to_the_repository(self):
        for name in PAGES:
            text = read(name)
            links = re.findall(r"\]\(([^)]+)\)", text) + re.findall(r"<(https?:[^>]+)>", text)
            self.assertTrue(links, name)
            for link in links:
                with self.subTest(page=name, link=link):
                    if link.startswith("http"):
                        self.assertTrue(link.startswith(f"{REPOSITORY}/"))
                        continue
                    path, _, heading = link.partition("#")
                    self.assertTrue((ROOT / path).is_file())
                    if heading:
                        self.assertIn(heading, headings(read(path)))

    def test_none_names_a_mailbox_or_a_time_for_an_answer(self):
        for name in PAGES:
            text = " ".join(read(name).split())
            with self.subTest(page=name):
                self.assertNotRegex(text, r"\S@\S|mailto:")
                self.assertNotRegex(text, r"(?i)\b(?:\d+|one|two|three|a few|an?) "
                                          r"(?:working |business )?(?:hours?|days?|weeks?|months?)\b")

    def test_no_line_is_longer_than_a_hundred_characters(self):
        for name in PAGES:
            with self.subTest(page=name):
                self.assertEqual([line for line in read(name).splitlines() if len(line) > 100], [])


class Security(unittest.TestCase):
    def test_a_weakness_goes_to_the_private_form_and_not_into_an_issue(self):
        """The form stands before anything else that the page links to, and by its address."""
        text = read("SECURITY.md")
        self.assertIn("not as an issue", " ".join(text.split()))
        self.assertEqual(re.findall(r"https?://[^\s<>)]+", text)[0], PRIVATE_FORM)

    def test_what_is_known_is_said_and_needs_no_report(self):
        known = " ".join(read("SECURITY.md").split("\n## What is known\n")[1].split())
        self.assertIn("is not encrypted yet", known)
        self.assertIn("needs no report", known)


if __name__ == "__main__":
    unittest.main()
