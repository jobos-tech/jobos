"""`README.md`: the page that a stranger sees first, and the one to which links from elsewhere
lead."""

import re
import unittest

from tests.documents import anchors, headings, read

README = read("README.md")

# The sections that the README had while it held the whole guide, by the names under which a link
# leads to them. Such links are in pages of other people and of the project's website, so nothing
# else here says that a name is needed.
KNOWN = ("how-it-is-built", "what-it-needs", "installing", "removing-jobos",
         "setting-a-computer-up", "the-same-by-hand", "starting-at-login",
         "bringing-jobos-up-to-date", "looking-at-a-day", "meetings-and-transcripts",
         "the-words-on-the-screens", "tasks", "what-the-reader-needs",
         "notes-what-is-known-about-a-job", "what-you-set-for-a-job", "the-variables-of-a-job",
         "more-computers", "giving-a-hermes-agent-the-recordings",
         "signing-the-agent-in-to-your-plan", "what-the-agent-knows-and-remembers",
         "the-daily-pass", "what-the-agents-models-took", "giving-another-agent-the-recordings",
         "what-is-recorded-and-where-it-goes", "deleting-a-stretch", "license")


class Earlier(unittest.TestCase):
    def test_a_link_to_an_earlier_section_is_led_on(self):
        """The section is one of the README still, or its name stands right in front of a link to
        the page that has it now."""
        led_on = dict(re.findall(r'<a name="([^"]+)"></a>\[[^\]]+\]\(([^)]+)\)', README))
        for name in KNOWN:
            with self.subTest(section=name):
                self.assertEqual(anchors(README).count(name), 1)
                if name not in headings(README):
                    self.assertRegex(led_on.get(name, ""), r"^docs/[\w-]+\.md\b")


if __name__ == "__main__":
    unittest.main()
