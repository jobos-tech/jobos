"""`docs/agent-install.md`, which a person's coding agent follows to install JobOS.

The agent runs what the file says on that person's computer. So a command in it is one that JobOS
takes and that the guide gives, the file is short enough to be followed whole, and the person is
told what is recorded before the command that starts the recording.
"""

import contextlib
import io
import re
import shlex
import unittest
from unittest import mock

from jobos import cli
from jobos.client import leave_out
from tests.documents import ROOT, every, fenced, flat, guide, headings, read

FILE = ROOT / "docs" / "agent-install.md"
INSTALL = read("docs/install.md")
MOST_LINES = 160
WIDEST_LINE = 100
MOST_QUOTED = 6         # lines in which the person is told where the recordings go

# The commands of `jobos server` that print what was recorded or what was made from it. What an
# agent reads goes to the provider of its model, so the file names none of them.
TELLING = ("activity", "brief", "front", "meetings", "note", "search", "statement", "task", "tasks",
           "text", "transcript")

# The commands of the three systems' shells that delete a file or a directory.
DELETING = re.compile(r"(?i)\b(?:rm|rmdir|rd|ri|del|erase|unlink|shred|Remove-Item)\b|-delete\b")


def codes(text):
    """The code of a Markdown text: each line of its fenced blocks and each code span of the
    text around them, with one blank between two words."""
    inside, around = fenced(text)
    found = inside + re.findall(r"`([^`]+)`", around)
    return [" ".join(code.split()) for code in found if code.strip()]


def section(text, heading):
    """What stands under a heading of a Markdown text, down to the next one of its level or of a
    higher one."""
    level = len(heading) - len(heading.lstrip("#"))
    return re.split(rf"\n#{{1,{level}}} ", text.split(f"\n{heading}\n")[1])[0]


def refused(command):
    """What the `jobos` command says against the command line `command`; nothing where it takes
    it. The word for GNOME's extension is there on Linux alone, so such a line is taken there."""
    system = "linux" if " leave-out extension " in command else leave_out.SYSTEM
    said = io.StringIO()
    with mock.patch.object(leave_out, "SYSTEM", system), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        try:
            cli.build_parser().parse_args(shlex.split(command)[1:])
        except SystemExit as ended:
            return said.getvalue() if ended.code else ""    # `--version` ends with 0
    return ""


class Refused(unittest.TestCase):
    def test_a_line_for_linux_is_taken_on_every_system(self):
        for system in ("linux", "mac", "windows"):
            with self.subTest(system), mock.patch.object(leave_out, "SYSTEM", system):
                self.assertEqual(refused("jobos client leave-out extension on"), "")
                self.assertIn("invalid choice", refused("jobos client leave-out extension away"))


class AgentInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = FILE.read_text(encoding="utf-8")
        cls.codes = codes(cls.text)
        cls.commands = [code for code in cls.codes if code.split()[0] == "jobos"]
        # The pages of the guide without the file itself, which their list names as well. What the
        # README repeats of them does not count: a page could then differ from the file unnoticed.
        cls.guide = [name for name in guide()[1:] if name != "docs/agent-install.md"]
        cls.given = {code for name in cls.guide for code in codes(read(name))}
        # The one command of the file that starts a recording.
        [cls.records] = [line for line in fenced(cls.text)[0] if "jobos setup" in line]

    def test_jobos_takes_every_command_of_its_own(self):
        self.assertIn(self.records.strip(), self.commands)
        for command in self.commands:
            with self.subTest(command=command):
                self.assertEqual(refused(command), "")

    def test_the_guide_gives_every_command_of_jobos(self):
        """As it stands, or without options at its end that the guide gives by themselves. An
        option that is only the beginning of one is taken by the parser and is not among them."""
        for command in self.commands:
            words = command.split()
            while (" ".join(words) not in self.given and words[-1].startswith("--")
                   and words[-1] in self.given):
                words.pop()
            with self.subTest(command=command):
                self.assertIn(" ".join(words), self.given)

    def test_everything_else_in_code_stands_in_the_guide_word_for_word(self):
        others = [code for code in self.codes if code not in self.commands]
        for shape in (r"curl .*install\.sh \| sh", r"irm .*install\.ps1 \| iex", "sudo apt .*"):
            self.assertTrue([code for code in others if re.fullmatch(shape, code)], shape)
        for code in others:
            with self.subTest(code=code):
                self.assertIn(code, self.given)

    def test_it_is_short(self):
        lines = self.text.splitlines()
        self.assertLessEqual(len(lines), MOST_LINES)
        self.assertEqual([line for line in lines if len(line) > WIDEST_LINE], [])

    def test_every_link_leads_to_a_file_of_the_repository_and_to_a_heading_in_it(self):
        links = re.findall(r"\]\(([^)]+)\)", self.text)
        self.assertIn("install.md#removing-jobos", links)
        for link in links:
            name, _, heading = link.partition("#")
            target = FILE.parent / name
            with self.subTest(link=link):
                self.assertTrue(target.is_file())
                if heading:
                    self.assertIn(heading, headings(target.read_text(encoding="utf-8")))

    def test_it_says_of_each_system_what_the_guide_says_jobos_was_tried_on(self):
        rows = re.findall(r"^\| ([^|]+) \| [^|]+ \| ([^|]+) \|$",
                          section(INSTALL, "## What it needs"), re.MULTILINE)[1:]
        self.assertGreaterEqual(len(rows), 4)
        self.assertEqual(re.findall(r"^ *- ((?:Linux|Windows|macOS)[^:]*): (.+)$",
                                    section(self.text, "## 1. Look at the computer"),
                                    re.MULTILINE), rows)

    def test_the_person_is_told_what_is_recorded_before_the_command_that_records(self):
        """In at most six lines, whose sentences are the guide's."""
        quoted = re.findall(r"^> (.+)$", self.text, re.MULTILINE)
        self.assertTrue(0 < len(quoted) <= MOST_QUOTED, len(quoted))
        told = " ".join(flat(name) for name in self.guide)
        sentences = re.split(r"(?<=\.) ", " ".join(quoted))
        self.assertTrue(sentences[0].startswith("A recorded computer records its screen"))
        self.assertIn("In a call, that includes what the other people say.", sentences)
        self.assertIn("The connection is not encrypted yet: the server speaks plain HTTP.",
                      sentences)
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, told)
        self.assertLess(self.text.index(quoted[-1]), self.text.index(self.records))

    def test_an_agent_that_was_given_a_part_of_it_can_tell(self):
        """A reader of web pages can cut a file without a word. Above the install lines the file
        says what its whole has."""
        said = " ".join(section(self.text, "## 3. Install JobOS").split("\n- ")[0].split())
        self.assertIn('a part "What stays the person\'s" and seven numbered sections', said)
        found = re.findall(r"^## (.+)$", self.text, re.MULTILINE)
        self.assertEqual(found[0], "What stays the person's")
        self.assertEqual([heading.split(".")[0] for heading in found[1:]],
                         [str(number) for number in range(1, 8)])

    def test_an_agent_that_was_given_an_old_copy_fetches_the_file_itself(self):
        """A web tool can give an agent the file as it was before its last change, without a word,
        and what JobOS records can have changed with it. The person would then say yes to less than
        is recorded. So the file says that above its first heading, before anything is asked."""
        said = " ".join(self.text.split("\n## ")[0].split())
        self.assertIn("Did a web tool give you this text? Then fetch the file again with curl or "
                      "wget, and follow what that gives you.", said)
        self.assertIn("a copy that is days old", said)

    def test_being_recorded_is_asked_by_itself_and_no_answer_is_recommended(self):
        """An agent that asks it together with the install gets one yes for two things. A form that
        marks an answer as recommended has it chosen as well, so that Enter alone says yes."""
        said = " ".join(section(self.text, "## 2. Say what is recorded, and ask").split())
        self.assertIn("Ask the first by itself, with no answer marked as recommended: "
                      "1. Do they want this computer to be recorded?", said)

    def test_the_person_is_told_to_press_share_and_nothing_else(self):
        """GNOME has a single screen chosen already. An agent that has the person select it first
        has them take the choice away: Share is gray then until the next click."""
        said = " ".join(section(self.text, "## 5. Set the computer up").split())
        self.assertIn("Tell them to press Share and nothing else: a single screen is chosen "
                      "already, and a click on it undoes that.", said)

    def test_an_agent_waits_for_the_window_that_windows_needs(self):
        """The two commands return at once and go on in a window, which the agent cannot see. Its
        next command came while uv worked, and JobOS was gone."""
        said = " ".join(section(self.text, "## 5. Set the computer up").split())
        self.assertIn("On Windows this command and `jobos update` go on in a window. Run no other "
                      "`jobos` command until the person tells you that the window asks for Enter.",
                      said)

    def test_it_names_no_command_that_prints_what_was_recorded(self):
        for command in self.commands:
            with self.subTest(command=command):
                self.assertFalse(re.match(rf"jobos (?:mcp|server (?:{'|'.join(TELLING)}))\b",
                                          command))


class InTheGuide(unittest.TestCase):
    def test_the_sentence_for_an_agent_follows_the_install_lines_and_names_the_file(self):
        """By its address beside that of the scripts, on the pages that give a file as it is."""
        installing = section(INSTALL, "## Installing")
        lines = fenced(installing)[0]
        scripts = [line for line in lines if "/install." in line]
        self.assertEqual(len(scripts), 3)
        [beside] = {re.search(r"https://\S+/(?=install\.)", line)[0] for line in scripts}
        address = beside + FILE.relative_to(ROOT).as_posix()
        self.assertEqual(len([line for line in lines if address in line.split()]), 1)
        self.assertGreater(installing.index(address), max(map(installing.index, scripts)))

    def test_the_sentence_has_the_agent_fetch_the_file_with_curl_wherever_it_stands(self):
        """And not read it with a web tool, which can give out an old copy."""
        found = [(name, line) for name in every() for line in fenced(read(name))[0]
                 if "docs/agent-install.md" in line]
        self.assertEqual([name for name, _ in found], ["README.md", "docs/install.md"])
        for name, line in found:
            with self.subTest(name):
                self.assertRegex(line, r"^Install JobOS on this computer\. "
                                       r"Fetch https://\S+/docs/agent-install\.md with curl "
                                       r"and follow it\. Ask me before you install anything\.$")

    def test_the_systems_on_which_an_agent_followed_the_file_are_the_same_wherever_they_stand(self):
        """The README, the guide and the table of what was tried each name them in one sentence."""
        named = {}
        for name in ("README.md", "docs/install.md", "ARCHITECTURE.md"):
            said = re.findall(r"a Hermes agent (?:has )?followed it .*?(?=[.;] )",
                              " ".join(read(name).split()), re.IGNORECASE)
            self.assertEqual(len(said), 1, name)
            named[name] = sorted(set(re.findall(r"Debian|Ubuntu|Windows 11|macOS", said[0])))
        self.assertEqual(named, dict.fromkeys(named, ["Debian", "Ubuntu", "Windows 11"]))

    def test_one_command_removes_jobos_and_jobos_takes_it(self):
        self.assertEqual(fenced(section(INSTALL, "## Removing JobOS"))[0], ["jobos uninstall"])
        self.assertEqual(refused("jobos uninstall"), "")

    def test_whoever_removes_jobos_is_told_where_the_data_lies_and_given_nothing_that_deletes_it(
            self):
        """Whether the recordings go is the person's to decide, also where an agent removes the
        program for them. The guide names the option that deletes them, and has no line with it.
        The agent's file does not name it."""
        for name, text, deletes in (
                ("install.md", section(INSTALL, "## Removing JobOS"), ["--delete-data"]),
                ("agent-install.md", FILE.read_text(encoding="utf-8"), [])):
            with self.subTest(name):
                self.assertIn("jobos paths", codes(text))
                self.assertEqual(sorted({code for code in codes(text) if DELETING.search(code)}),
                                 deletes)


if __name__ == "__main__":
    unittest.main()
