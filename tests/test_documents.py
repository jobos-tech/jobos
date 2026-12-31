"""Every document of the repository, as the code host shows it: the README, the guide under `docs/`,
and the pages beside the examples and the helper application.

A link that names no heading leads a reader to the top of a page, and a fence or a backtick without
its partner shows prose as code from there on. Neither is seen in the file itself. And whoever
copies a command from a page needs one that JobOS takes.
"""

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import mcp
from jobos.hermes_plugin import TOOLS, evening, schemas
from tests import documents
from tests.documents import ROOT, anchors, every, fenced, flat, guide, links, read, slug
from tests.test_agent_install import refused

# Where the code host gives a file of the main branch as it is.
RAW = "https://raw.githubusercontent.com/jobos-tech/jobos/main/"


class Shape(unittest.TestCase):
    def test_every_fence_and_every_code_span_is_closed(self):
        for name in every():
            text = read(name)
            with self.subTest(document=name):
                self.assertEqual(len(re.findall(r"^ *```", text, re.MULTILINE)) % 2, 0)
            for paragraph in re.split(r"\n[ \t]*\n", fenced(text)[1]):
                with self.subTest(document=name, paragraph=paragraph[:40]):
                    self.assertEqual(paragraph.count("`") % 2, 0)


class Links(unittest.TestCase):
    def test_every_link_leads_to_what_is_there(self):
        """To a file or a directory of the repository, and in a document to the heading or the name
        that the link has behind its `#`."""
        self.assertLess({"README.md", "docs/README.md", "helpers/macos/README.md"}, set(every()))
        for name in every():
            for link in links(read(name)):
                if link.startswith(("https://", "http://")):
                    continue
                path, _, anchor = link.partition("#")
                target = ((ROOT / name).parent / path).resolve() if path else ROOT / name
                with self.subTest(document=name, link=link):
                    self.assertTrue(target.is_relative_to(ROOT), "it leads out of the repository")
                    self.assertTrue(target.exists())
                    if anchor:
                        self.assertIn(anchor, anchors(target.read_text(encoding="utf-8")))

    def test_every_address_of_a_file_of_the_repository_names_one(self):
        """Such an address stands in the install lines and in the sentence for a coding agent."""
        named = {(name, path.rstrip(".")) for name in every()
                 for path in re.findall(rf"{re.escape(RAW)}([\w./-]+)", read(name))}
        self.assertTrue(named)
        for name, path in sorted(named):
            with self.subTest(document=name, address=RAW + path):
                self.assertTrue((ROOT / path).is_file())

    def test_a_link_is_found_in_each_form_and_not_in_code(self):
        self.assertEqual(links(
            "[one](a.md#b), ![a picture](images/c.png) and [two\nwords](d.md \"a title\")\n\n"
            "[three]: e.md\n\n<https://example.com/f> <img src=\"g.png\"> <a href=\"h.md\">h</a>\n"
            "`[none](code.md)`\n\n```\necho \\` [none](block.md)\n```\n"),
            ["a.md#b", "images/c.png", "d.md", "e.md", "https://example.com/f", "g.png", "h.md"])

    def test_a_link_can_lead_to_a_heading_and_to_a_name(self):
        """A heading that comes a second time has a number behind its name."""
        self.assertEqual(anchors("# One: two `three`\n## Again\n```\n# a comment\n```\n## Again\n"
                                 "- <a name=\"earlier\"></a>[one](a.md)\n"),
                         ["one-two-three", "again", "again-1", "earlier"])

    def test_a_document_that_git_leaves_out_is_not_the_repositorys(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(documents, "ROOT", Path(directory)):
            for name in ("README.md", "docs/a.md", ".github/b.md", "docs/c.txt",
                         ".venv/lib/d.md", "venv/lib/e.md", "jobos.egg-info/f.md"):
                path = Path(directory, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            Path(directory, ".gitignore").write_text("*.py[cod]\n*.egg-info/\nvenv/\n",
                                                     encoding="utf-8")
            self.assertEqual(every(), [".github/b.md", "README.md", "docs/a.md"])


class Commands(unittest.TestCase):
    def test_jobos_takes_every_line_that_a_block_gives(self):
        lines = {(name, line.strip()) for name in every() for line in fenced(read(name))[0]
                 if line.strip().startswith("jobos ")}
        self.assertIn(("docs/page.md", "jobos server changes acme"), lines)
        for name, line in sorted(lines):
            with self.subTest(document=name, line=line):
                self.assertEqual(refused(line), "")

    def test_a_command_in_a_sentence_has_every_option_that_is_named_with_it(self):
        """A sentence can leave out what the command needs besides, such as the job."""
        forms = {(name, " ".join(form.split())) for name in every()
                 for form in re.findall(r"`(jobos [^`]* --[^`]+)`", fenced(read(name))[1])}
        for name in ("docs/page.md", "ARCHITECTURE.md"):
            self.assertIn((name, "jobos server page --read-only"), forms)
        for name, form in sorted(forms):
            with self.subTest(document=name, form=form):
                self.assertNotIn("unrecognized arguments", refused(form))

    def test_every_file_that_a_document_names_is_there(self):
        named = {(name, path) for name in every()
                 for path in re.findall(r"`((?:jobos|docs|examples|tests)/[\w./-]+)`", read(name))}
        for name in ("docs/meetings.md", "ARCHITECTURE.md", "docs/protocol.md"):
            self.assertIn(name, {document for document, _ in named})
        for name, path in sorted(named):
            with self.subTest(document=name, path=path):
                self.assertTrue((ROOT / path).exists())


class Guide(unittest.TestCase):
    def test_the_list_has_each_page_once_by_its_title(self):
        """A page that is not in the list is found by nobody."""
        listed = re.findall(r"^- \[(.+?)\]\(([a-z-]+\.md)\): \S", read("docs/README.md"),
                            re.MULTILINE)
        titles = [(read(name).split("\n")[0].removeprefix("# "), name.removeprefix("docs/"))
                  for name in every() if name.startswith("docs/") and name != "docs/README.md"]
        self.assertEqual(sorted(listed), sorted(titles))

    def test_a_page_leads_back_to_the_list_and_down_to_its_parts(self):
        """The way back stands right behind the title. The document on the protocol has none: it is
        whole without the others, and leads to none of them. A page with more than five headings
        has a link to each before the first of them, and one with more than ten to those of the
        second level alone: a longer list is no help in finding something."""
        listed = 0
        for name in guide()[1:]:
            top, *parts = re.split(r"\n(?=#{2,6} )", fenced(read(name))[1])
            if name != "docs/protocol.md":
                with self.subTest(page=name):
                    self.assertIn("README.md", links("\n\n".join(top.split("\n\n")[:2])))
            if len(parts) > 5 and name != "docs/agent-install.md":  # whose steps are followed
                listed += 1
                for part in parts:
                    heading = part.split("\n")[0]
                    if len(parts) <= 10 or heading.startswith("## "):
                        with self.subTest(page=name, heading=heading):
                            self.assertIn("#" + slug(heading.lstrip("# ")), links(top))
        self.assertGreater(listed, 3)


class Tools(unittest.TestCase):
    """The tools of the agent, as the guide and the architecture document name them."""

    def test_the_table_of_the_tools_names_those_that_the_plugin_has(self):
        named = re.findall(r"^\| `(jobos_[a-z_]+)` \|", read("docs/agents.md"), re.MULTILINE)
        self.assertEqual(sorted(named), sorted(
            value["name"] for value in vars(schemas).values()
            if isinstance(value, dict) and "name" in value))

    def test_the_documents_count_the_tools_that_there_are(self):
        """How many tools the plugin has and `jobos mcp` offers, and how many of them only read."""
        counts = ("no one two three four five six seven eight nine ten eleven twelve thirteen "
                  "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split()
        all_of_them, reads = counts[len(TOOLS)], counts[len(mcp.READS)]
        for told in (f"A session started afterward has {all_of_them} tools:",
                     f"{reads.capitalize()} of the tools read what the server has",
                     f"can have {counts[len(mcp._offered())]} of these tools"):
            with self.subTest(told):
                self.assertIn(told, flat("docs/agents.md"))
        listed = re.search(r"The tools are (`jobos_[^.]*)\. Those that write are (`jobos_[^:]*):",
                           flat("ARCHITECTURE.md"))
        for told, those in ((listed[1], TOOLS),
                            (listed[2], [one for one in TOOLS if one[0] not in mcp.READS])):
            self.assertEqual(re.findall(r"`(\w+)`", told), [schema["name"] for schema, _ in those])

    def test_the_tools_that_a_pass_is_kept_from_are_those_of_the_plugins_list(self):
        *others, last = (f"`{name}`" for name in evening.SCREENS)
        for document in ("docs/agents.md", "ARCHITECTURE.md"):
            with self.subTest(document):
                self.assertIn(f"{', '.join(others)} and {last} then ", flat(document))


if __name__ == "__main__":
    unittest.main()
