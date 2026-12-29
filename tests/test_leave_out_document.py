"""What `docs/leave-out.md` says of the applications that are left out, held against the program:
what the command prints, the commands that it gives, and the names of the files."""

import re
import unittest
from unittest import mock

from jobos.client import leave_out
from jobos.client.recorder import front
from tests import test_leave_out_commands as commands
from tests.documents import fenced, flat, read
from tests.test_agent_install import refused

DOCUMENT = read("docs/leave-out.md")


class TheDocument(commands.Computer):
    def test_the_list_that_it_shows_is_what_the_command_prints_on_a_mac(self):
        self.on_a_mac()
        self.how = "cut"
        with mock.patch.object(commands.Today, "today", lambda: commands.date(2026, 3, 14)):
            leave_out.add(self.dirs, commands.SIGNAL, "Signal")
        self.seen("KeePassXC", how="cut")
        shown = re.search(r"can print this:\n\n```\n(.*?)```\n", DOCUMENT, re.DOTALL)[1]
        self.assertEqual(shown, self.says())

    def test_the_command_takes_every_line_that_it_gives(self):
        inside, around = fenced(DOCUMENT)
        lines = [line for line in inside if line.startswith("jobos ")]
        self.assertGreater(len(lines), 4)
        for line in lines + re.findall(r"`(jobos [^`]+)`", around):
            with self.subTest(line):
                self.assertEqual(refused(line), "")

    def test_the_files_have_the_names_that_it_and_the_architecture_give(self):
        architecture = flat("ARCHITECTURE.md")
        for text in (flat("docs/leave-out.md"), architecture):
            self.assertIn(f"`{self.file.name}` in the configuration directory", text)
        self.assertEqual(self.file.parent, self.dirs.config)
        in_force = leave_out.list_file(self.dirs.state).relative_to(self.dirs.state)
        self.assertIn(f"`{in_force.as_posix()}` in the client's state directory", architecture)

    def test_what_it_says_of_an_older_helper_application_names_the_command(self):
        [command] = re.findall("`(.*?)`", front.OLDER)
        self.assertIn(f"`{command}` builds it anew", DOCUMENT)


if __name__ == "__main__":
    unittest.main()
