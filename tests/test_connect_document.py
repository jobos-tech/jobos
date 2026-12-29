"""What docs/agents.md says of the AI agents that JobOS knows, held against `jobos connect` and the
requests that `jobos mcp` offers. A person looks there for the file that a command changed, and
types what stands there."""

import re
import unittest

from jobos import connect, prepared
from tests.connect_support import Account
from tests.documents import flat, read

PAGE = "docs/agents.md"


def tables():
    """The rows of each table of the part on other agents, by the first cell of its head."""
    part = read(PAGE).split("\n## Giving another agent the recordings\n")[1]
    found = {}
    for block in re.findall(r"(?m)(?:^\|.*\n)+", part):
        head, _, *rows = ([cell.strip() for cell in line.strip("|").split(" | ")]
                          for line in block.splitlines())
        found[tuple(cell.strip("| ") for cell in head)] = rows
    return found


class Agents(Account):
    def setUp(self):
        super().setUp()
        self.of_agents, self.of_requests, self.of_showing = tables().values()

    def test_the_table_has_each_agent_with_its_word_and_its_file(self):
        self.assertEqual([row[1] for row in self.of_agents],
                         [f"`{word}`" for word in connect.AGENTS])
        for row, agent in zip(self.of_agents, connect.AGENTS.values()):
            for system in ("linux", "darwin"):
                self.system = system
                file = agent.file().relative_to(self.home)
                # The place, or the name of the file and a directory for each system.
                parts = {f"`{file.name}`", f"`~/{file.parent.as_posix()}`"}
                with self.subTest(agent=agent.word, system=system):
                    self.assertTrue(f"`~/{file.as_posix()}`" in row[2]
                                    or all(part in row[2] for part in parts), row)

    def test_the_agents_have_the_names_that_the_command_gives_them(self):
        for table in (self.of_agents, self.of_showing):
            self.assertEqual(len(table), len(connect.AGENTS))
            for row, agent in zip(table, connect.AGENTS.values()):
                name, _, new = agent.name.rstrip(")").partition(" (")
                with self.subTest(agent=agent.word, row=row):
                    self.assertTrue(row[0].startswith(name))
                    self.assertTrue(table is self.of_showing or new in row[0])

    def test_the_variables_are_those_that_the_command_goes_by(self):
        [said] = re.findall(r"Where ((?:`\w+`,? (?:or )?)+)names another place for the settings of "
                            r"its agent, JobOS changes the file there\.", flat(PAGE))
        self.assertEqual(sorted(re.findall(r"`(\w+)`", said)),
                         sorted(re.findall(r'_named\("(\w+)"\)', read("jobos/connect.py"))))

    def test_what_the_page_shows_is_what_the_command_says(self):
        self.has("claude-code")
        _, said = self.connected("claude-code").split("\n", 1)
        said = said.replace(str(self.file("claude-code")), "/home/you/.claude.json")
        self.assertIn(f"\n```\n{said}```\n", read(PAGE))

    def test_a_folder_that_gemini_cli_does_not_trust_is_told_of_on_the_page_as_in_the_command(self):
        """In such a folder it starts no program, and the entry looks as if it did not work."""
        there = "in a folder that you have told it to trust"
        self.assertIn(there, connect.AGENTS["gemini"].anew)
        self.assertIn(there, self.of_agents[-1][3])

    def test_codex_is_told_of_every_variable_that_moves_jobos(self):
        """It hands none of them on by itself, and its entry then finds no server, or another one."""
        [line] = re.findall(r"(?m)^env_vars = \[(.+)\]$", read(PAGE))
        moves = re.findall(r'xdg\("(\w+)"', read("jobos/paths.py"))
        self.assertEqual(re.findall(r'"(\w+)"', line), moves)
        self.assertEqual(len(moves), 3)

    def test_both_documents_name_the_list(self):
        name = connect.entries_file(self.dirs).name
        for document in (PAGE, "ARCHITECTURE.md"):
            with self.subTest(document=document):
                self.assertIn(f"`{name}`", flat(document))

    def test_the_requests_are_those_that_there_are(self):
        self.assertEqual([row[0] for row in self.of_requests],
                         [f"`{one.name}`" for one in prepared.REQUESTS])
        for row, one in zip(self.of_requests, prepared.REQUESTS):
            with self.subTest(request=one.name):
                self.assertEqual("It takes the day" in row[1], one.takes_a_day)

    def test_a_command_that_the_page_gives_for_a_request_names_one(self):
        """In the way in which Claude Code and Gemini CLI name it."""
        names = {one.name for one in prepared.REQUESTS}
        shown = {row[0]: re.findall(r"`/([\w-]+?)(?: [\w-]+)?`", row[1]) for row in self.of_showing}
        own = {agent: [name.removeprefix("mcp__jobos-acme__") for name in found if name != "mcp"]
               for agent, found in shown.items()}
        self.assertEqual({agent for agent, found in own.items() if found},
                         {"Claude Code", "Gemini CLI"})
        self.assertEqual(set(own["Gemini CLI"]), names)
        self.assertLessEqual(set(own["Claude Code"]), names)


if __name__ == "__main__":
    unittest.main()
