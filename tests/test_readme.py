"""`README.md`: the page that a stranger sees first, and the one to which links from elsewhere
lead."""

import re
import struct
import unittest

from tests.documents import ROOT, anchors, fenced, headings, read
from tests.test_agent_install import codes, refused, section

README, INSTALL = read("README.md"), read("docs/install.md")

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


class FirstScreen(unittest.TestCase):
    def test_it_is_short_enough_to_be_read_whole(self):
        """By a person who has never heard of JobOS, and by an agent that was told to look at it.
        What does not fit belongs into a page of the guide."""
        self.assertLessEqual(len(README.splitlines()), 200)
        self.assertLessEqual(len(README.split()), 1500)

    def test_the_install_lines_of_the_guide_stand_near_the_top(self):
        """Each in a block of its own, which the code host shows with a button that copies it."""
        lines = [line for line in fenced(section(INSTALL, "## Installing"))[0]
                 if re.search(r"/install\.(sh|ps1) \|", line)]
        self.assertEqual(len(lines), 3)
        top = "\n".join(README.splitlines()[:30])
        for line in lines:
            with self.subTest(line=line):
                self.assertIn(f"\n```\n{line}\n```", top)

    def test_the_sentence_for_a_coding_agent_is_the_one_of_the_guide(self):
        [sentence] = [line for line in fenced(section(INSTALL, "## Installing"))[0]
                      if "docs/agent-install.md" in line]
        self.assertIn(sentence, fenced(section(README, "## Installing"))[0])


class Picture(unittest.TestCase):
    def setUp(self):
        [(self.words, path)] = re.findall(r"!\[([^\]]*)\]\(([^()\s]+)\)", README)
        self.data = (ROOT / path).read_bytes()

    def test_it_stands_above_the_install_lines_and_is_told_in_words_too(self):
        self.assertLess(README.index("!["), README.index("\n## Installing\n"))
        self.assertGreater(len(self.words.split()), 10)

    def test_the_file_is_small_and_holds_nothing_beside_the_picture(self):
        """A program that writes a picture can add the time, its own name and that of a file."""
        self.assertLessEqual(len(self.data), 200_000)
        self.assertEqual(self.data[:8], b"\x89PNG\r\n\x1a\n")
        kinds, at = [], 8
        while at < len(self.data):
            length, kind = struct.unpack(">I4s", self.data[at:at + 8])
            kinds.append(kind)
            at += length + 12
        self.assertEqual((kinds[0], kinds[-1]), (b"IHDR", b"IEND"))
        self.assertLessEqual(set(kinds), {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"})


class Claims(unittest.TestCase):
    def test_jobos_takes_every_command_that_is_named(self):
        """In a sentence as in a block: a stranger types what stands here before anything else."""
        commands = [code for code in codes(README) if code.split()[0] == "jobos"]
        self.assertLess({"jobos setup", "jobos server page --open", "jobos client pause"},
                        set(commands))
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(refused(command), "")

    def test_the_systems_are_those_on_which_the_guide_says_that_jobos_was_tried(self):
        rows = re.findall(r"^\| [^|]+ \| [^|]+ \| ([^|]+) \|$",
                          section(INSTALL, "## What it needs"), re.MULTILINE)[1:]
        self.assertGreater(len(rows), 3)
        stands = " ".join(section(README, "## Where it stands").split())
        for tried in rows:
            with self.subTest(tried=tried):
                self.assertIn(tried.split(",")[0], stands)

    def test_what_jobos_supports_is_said_in_the_same_words_in_the_guide_and_to_an_agent(self):
        """The systems on which JobOS was tried are more than those, and a reader can take the one
        for the other wherever only one of the two is given."""
        needs, stands, looks = (" ".join(section(text, heading).split()) for text, heading in (
            (INSTALL, "## What it needs"), (README, "## Where it stands"),
            (read("docs/agent-install.md"), "## 1. Look at the computer")))
        [supported] = re.findall(r"JobOS supports [^:]+: .+? further for now\.", needs)
        self.assertIn(supported, stands)
        self.assertIn(supported, looks)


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
