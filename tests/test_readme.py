"""`README.md`, read as the repository's site shows it.

A link that names no heading leads a reader to the top of the page, and a fence or a backtick
without its partner shows prose as code from there on. Neither is seen in the file itself.
"""

import contextlib
import io
import re
import shlex
import unittest
from pathlib import Path

from jobos import cli, mcp
from jobos.hermes_plugin import TOOLS, evening, schemas

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")

# The sections that the pages of the project's website link to. The website is in a repository
# of its own, so nothing else here says that a heading is needed there.
LINKED = ("what-it-needs", "installing", "setting-a-computer-up", "the-same-by-hand",
          "starting-at-login", "looking-at-a-day", "meetings-and-transcripts",
          "notes-what-is-known-about-a-job", "more-computers",
          "giving-a-hermes-agent-the-recordings", "the-daily-pass",
          "what-is-recorded-and-where-it-goes")


def fenced(text):
    """The lines that stand in the fenced blocks of a Markdown text, and the text around
    them, in which a blank line stands for each block."""
    inside, around, block = [], [], False
    for line in text.split("\n"):
        if re.match(r" *```", line):
            block = not block
            around.append("")
        else:
            (inside if block else around).append(line)
    return inside, "\n".join(around)


def flat(document):
    """A document in one line, so that a sentence is found wherever its lines end."""
    return " ".join((ROOT / document).read_text(encoding="utf-8").split())


def slug(heading):
    """The name by which the repository's site addresses a heading of a Markdown file."""
    kept = "".join(letter for letter in heading.lower()
                   if letter.isalnum() or letter in " -_")
    return kept.replace(" ", "-")


def refused(command):
    """What JobOS says to a command that it does not take, and nothing to one that it does."""
    said = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        with contextlib.suppress(SystemExit):
            cli.build_parser().parse_args(shlex.split(command)[1:])
    return said.getvalue()


class Readme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inside, cls.around = fenced(README)

    def test_every_fence_and_every_code_span_is_closed(self):
        self.assertEqual(len(re.findall(r"^ *```", README, re.MULTILINE)) % 2, 0)
        self.assertIn("jobos setup", self.inside)
        for paragraph in re.split(r"\n[ \t]*\n", self.around):
            with self.subTest(paragraph=paragraph[:40]):
                self.assertEqual(paragraph.count("`") % 2, 0)

    def test_every_section_that_is_linked_to_has_its_heading(self):
        headings = {slug(line.lstrip("#").strip()) for line in self.around.split("\n")
                    if re.match(r"#{1,6} ", line)}
        own = set(re.findall(r"\]\(#([^)]+)\)", README))
        self.assertTrue(own, "the README links between its own sections")
        for name in sorted(own.union(LINKED)):
            with self.subTest(section=name):
                self.assertIn(name, headings)

    def test_the_table_of_the_tools_names_those_that_the_plugin_has(self):
        named = re.findall(r"^\| `(jobos_[a-z_]+)` \|", README, re.MULTILINE)
        self.assertEqual(sorted(named), sorted(
            value["name"] for value in vars(schemas).values()
            if isinstance(value, dict) and "name" in value))

    def test_the_documents_count_the_tools_that_there_are(self):
        """How many tools the plugin has and `jobos mcp` offers, and how many of them only read."""
        counts = "no one two three four five six seven eight nine ten eleven twelve".split()
        every, reads = counts[len(TOOLS)], counts[len(mcp.READS)]
        for told in (f"A session started afterward has {every} tools:",
                     f"{reads.capitalize()} of the tools read what the server has",
                     f"can have the same {every} tools"):
            with self.subTest(told):
                self.assertIn(told, flat("README.md"))
        listed = re.search(r"The tools are (`jobos_[^.]*)\. The first (\w+) read",
                           flat("ARCHITECTURE.md"))
        self.assertEqual(re.findall(r"`(\w+)`", listed[1]), [schema["name"] for schema, _ in TOOLS])
        self.assertEqual(listed[2], reads)

    def test_the_tools_that_a_pass_is_kept_from_are_those_of_the_plugins_list(self):
        *others, last = (f"`{name}`" for name in evening.SCREENS)
        for document in ("README.md", "ARCHITECTURE.md"):
            with self.subTest(document):
                self.assertIn(f"{', '.join(others)} and {last} then ", flat(document))

    def test_the_command_takes_every_line_that_a_block_gives(self):
        lines = [line.strip() for line in self.inside if line.strip().startswith("jobos ")]
        self.assertIn("jobos server changes acme", lines)
        for line in lines:
            with self.subTest(line):
                self.assertEqual(refused(line), "")

    def test_a_command_in_a_sentence_has_every_option_that_is_named_with_it(self):
        """A sentence can leave out what the command needs besides, such as the job."""
        for document in ("README.md", "ARCHITECTURE.md"):
            _, around = fenced((ROOT / document).read_text(encoding="utf-8"))
            forms = {" ".join(form.split())
                     for form in re.findall(r"`(jobos [^`]* --[^`]+)`", around)}
            self.assertIn("jobos server page --read-only", forms)
            for form in sorted(forms):
                with self.subTest(document, form=form):
                    self.assertNotIn("unrecognized arguments", refused(form))

    def test_every_file_that_a_document_names_is_there(self):
        for document in ("README.md", "ARCHITECTURE.md", "docs/protocol.md"):
            text = (ROOT / document).read_text(encoding="utf-8")
            named = re.findall(r"`((?:jobos|docs|examples|tests)/[\w./-]+)`", text)
            for name in sorted(set(named)):
                with self.subTest(document, name=name):
                    self.assertTrue((ROOT / name).exists())


if __name__ == "__main__":
    unittest.main()
