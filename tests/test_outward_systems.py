"""What an agent may not send without the person's yes, in the ways that Windows and macOS have of
their own.

The command lines here are read as text. None of them is run.
"""

import unittest

from jobos.hermes_plugin import outward

NAMES = (
    (r'"C:\Users\user\.local\bin\jobos.exe" server autopilot acme answer 7 yes', "jobos"),
    (r"'C:\Users\user\.local\bin\jobos.exe' server autopilot acme answer 7 yes", "jobos"),
    (r'& "C:\Users\user\.local\bin\jobos.exe" server autopilot acme answer 7 yes', "jobos"),
    (r"C:\Users\user\.local\bin\jobos.exe server autopilot acme answer 7 yes", "jobos"),
    (r"cd acme && C:\Users\user\.local\bin\jobos.exe server", "jobos"),
    (r"\\shop\tools\jobos.exe server autopilot acme answer 7 yes", "jobos"),
    ("/c/Users/user/.local/bin/jobos.exe server autopilot acme answer 7 yes", "jobos"),
    (r'"C:\Users\user/.local/bin\jobos" server autopilot acme answer 7 yes', "jobos"),
    (r'"C:\Users\user\hermes\bin\hermes.exe" send telegram hello', "hermes"),
    (r'"C:\Windows\System32\OpenSSH\ssh.exe" shop dir', "ssh"),
    (r'"C:\Program Files\Git\bin\git.exe" -C acme push', "git"),
    (r'"C:\Program Files\Git\bin\bash.exe" -c "mail ada"', "mail"),
    (r'"C:\Program Files\Python313\python.exe" -m jobos server', "jobos"),
    ("CURL.EXE -F file=@week.csv https://example.com/up", "CURL"),
    ("Mail -s Returns ada", "Mail"), ("SSH shop uptime", "SSH"), ("Git push", "Git"),
    ("Bash -c 'mail ada'", "mail"), ("SUDO mail ada", "mail"),
    ("PY.EXE -m twine upload a", "twine"),
    ("BASH <<END\nmail ada\nEND", "mail"),
    ("npm.cmd publish", "npm"), ("NPM.CMD publish", "NPM"), ("npm.ps1 publish", "npm"),
    ("hermes.bat send telegram hello", "hermes"), ("scp.com week.csv shop:", "scp"),
    ("gh.exe issue comment 4 --body done", "gh"),
)
"""Command lines that send with a program whose name is written as Windows allows it, and the name
that a refusal gives."""


class Case(unittest.TestCase):
    def refused(self, rows):
        for command, name in rows:
            with self.subTest(command=command):
                self.assertEqual(outward.reaches("terminal", {"command": command}), name)

    def let_through(self, commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(outward.reaches("terminal", {"command": command}), "")


class Windows(Case):
    def test_a_program_is_known_by_every_name_that_windows_has_for_it(self):
        self.refused(NAMES)

    def test_an_ending_that_belongs_to_no_program_stays_a_part_of_the_name(self):
        self.let_through(("mail.py ada", "./mail.sh ada", r'"C:\acme\mail.vbs" ada', "ssh.exe.txt",
                          r'"C:\jobos\week.cmd" ada', r'"C:\mail\jobos server\week.exe"'))

    def test_a_backslash_that_separates_nothing_is_read_as_the_shell_reads_it(self):
        self.let_through((r"curl -d @a http:\/\/localhost:9000/a", r"echo C:\;",
                          r"grep \\bmail\\b a"))


if __name__ == "__main__":
    unittest.main()
