"""What `jobos update` names as the way on: a line that this computer can run, and the line that
leads back to the newest JobOS from one fixed commit."""

import os
import unittest
from unittest import mock

from jobos import about, update
from jobos.server import engines
from tests.test_care_update_last_words import Words

SCRIPT = "https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh"
MAIN = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"
ARCHIVE = "https://github.com/jobos-tech/jobos/archive/{}.tar.gz"
GIT = "https://github.com/jobos-tech/jobos"
COMMIT = "b02ce9ffd5653cfa93304c71bbf0e5ffa4c36d9d"

STAYS = ("This JobOS was installed from one fixed commit, b02ce9f, and stays at it: `jobos update` "
         "finds nothing newer. ")


class TheInstallLine(Words):
    def puts(self, *names):
        """These programs, and no others, are on the PATH."""
        for name in names:
            (self.bin / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (self.bin / name).chmod(0o755)

    @unittest.skipUnless(os.name == "posix", "goes by the programs of Linux and macOS")
    def test_it_goes_by_what_is_on_this_computer(self):
        curl, wget = f"curl -LsSf {SCRIPT} | sh", f"wget -nv -O- {SCRIPT} | sh"
        self.assertEqual(update._install_line(), curl, "neither: the first line of the guide")
        self.puts("wget")
        self.assertEqual(update._install_line(), wget)
        self.assertEqual(update._install_line(MAIN),
                         f"wget -nv -O- {SCRIPT} | JOBOS_SOURCE={MAIN} sh")
        self.puts("curl")
        self.assertEqual(update._install_line(), curl)
        self.assertEqual(update._install_line(MAIN),
                         f"curl -LsSf {SCRIPT} | JOBOS_SOURCE={MAIN} sh")

    def test_on_windows_the_source_stands_in_a_line_before_it(self):
        with self.on("win32"):
            line = "irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex"
            self.assertEqual(update._install_line(), line)
            self.assertEqual(update._install_line(MAIN), f"$env:JOBOS_SOURCE = '{MAIN}'\n{line}")


class OneFixedCommit(Words):
    def installed_from(self, **origin):
        return mock.patch.object(about, "origin", lambda: origin)

    def test_a_jobos_that_stays_at_its_commit_says_so_and_what_leads_to_the_newest(self):
        line = f"curl -LsSf {SCRIPT} | JOBOS_SOURCE={engines.REPOSITORY} sh"
        self.assertEqual(engines.REPOSITORY, MAIN)
        for origin in ({"url": ARCHIVE.format(COMMIT), "archive_info": {}},
                       {"url": ARCHIVE.format(COMMIT[:7])},
                       {"url": GIT, "vcs_info": {"vcs": "git", "requested_revision": COMMIT[:7]}}):
            with self.subTest(origin), self.installed_from(**origin):
                self.assertEqual(self.said(), (
                    f"{STAYS}This line brings the newest one again:\n    {line}\n"))

    def test_on_windows_two_short_lines_do_and_the_finish_shows_them_again(self):
        """They stand in a window that Enter closes. A triple click takes one row of a line that is
        longer than the window is wide, and what is pasted then ends in a wrong address."""
        with self.on("win32"), self.installed_from(url=ARCHIVE.format(COMMIT)):
            first, *lines = self.said().splitlines()
        self.assertEqual(first, (
            f"{STAYS}These two lines bring the newest one again, one after the other in "
            "PowerShell, and `jobos update --finish` shows them once more:"))
        self.assertEqual(lines, [
            f"    $env:JOBOS_SOURCE = '{MAIN}'",
            "    irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex"])
        self.assertLess(max(map(len, lines)), 100)

    def test_what_does_not_run_is_named_behind_it(self):
        self.entries("client")
        with self.installed_from(url=ARCHIVE.format(COMMIT)):
            self.assertRegex(self.said(), r"(?s)stays at it.* sh\nThe recorder does not run, ")

    def test_a_jobos_that_goes_on_says_nothing_of_it(self):
        for origin in ({}, {"url": MAIN, "archive_info": {}}, {"url": "file:///home/you/clone"},
                       {"url": GIT, "vcs_info": {"vcs": "git", "commit_id": COMMIT}},
                       {"url": GIT, "vcs_info": {"vcs": "git", "requested_revision": "main"}},
                       {"url": 7}, {"url": GIT, "vcs_info": "git"}):
            with self.subTest(origin), self.installed_from(**origin):
                self.assertEqual(self.said(), "")


if __name__ == "__main__":
    unittest.main()
