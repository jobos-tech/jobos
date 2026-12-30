"""What the documents say of `jobos uninstall`, held against the command itself."""

import argparse
import re
import shlex
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, uninstall
from jobos.client import deletions, leaving
from jobos.client import run as client_run
from jobos.client.recorder import supervisor
from tests import test_care_uninstall_states as states
from tests.test_care_update_document import flat, section

ROOT = Path(__file__).resolve().parents[1]


class Document(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = section("docs/install.md", "## Removing JobOS")
        cls.architecture = section("ARCHITECTURE.md", "### Removing")
        cls.of_the_helper = section("helpers/macos/README.md", "## Removing it")

    def test_the_command_takes_every_form_in_which_it_is_written(self):
        for document in ("README.md", "ARCHITECTURE.md", "helpers/macos/README.md",
                         "docs/agent-install.md", "docs/install.md"):
            text = flat((ROOT / document).read_text(encoding="utf-8"))
            forms = set(re.findall(r"`(jobos (?:--home DIR )?uninstall[^`]*)`", text))
            self.assertTrue(forms, document)
            for form in sorted(forms):
                with self.subTest(document, form=form):
                    self.assertIs(cli.build_parser().parse_args(form.split()[1:]).run,
                                  uninstall._command)

    def test_the_table_has_each_option_and_no_other(self):
        [commands] = [action for action in cli.build_parser()._actions
                      if isinstance(action, argparse._SubParsersAction)]
        options = [name for action in commands.choices["uninstall"]._actions
                   for name in action.option_strings if name not in ("-h", "--help")]
        self.assertEqual(sorted(re.findall(r"(?m)^\| `(--[a-z-]+)` \|", self.guide)),
                         sorted(options))

    def test_the_times_are_those_of_the_code(self):
        self.assertEqual(leaving.LEAVE_SECONDS, 30)
        self.assertIn("for thirty seconds at most", flat(self.guide))
        self.assertEqual(deletions.SAID_SECONDS, 7 * 86400)
        self.assertIn("`jobos client status` does for seven days.",
                      flat(section("docs/privacy.md", "## Deleting a stretch")))

    def test_the_lines_that_have_a_mac_forget_are_those_of_the_command(self):
        lines = re.findall(r"(?ms)^```\n(.*?)^```$", self.of_the_helper)[0].splitlines()
        with mock.patch.object(uninstall.private_mac.platform, "mac_ver", lambda: ("27.3",)):
            self.assertEqual([tuple(shlex.split(line)) for line in lines],
                             [*uninstall._forget(), uninstall.FORGET_NOTES])

    def test_what_was_seen_of_the_application_and_the_certificate_on_a_mac(self):
        text = flat(self.of_the_helper)
        self.assertNotIn("has not been tried", text)
        self.assertIn(
            "`jobos uninstall` was tried on macOS 27.2. The application was gone afterward, and so "
            "was the certificate with its keychain. The account's list of keychains was as "
            "before. System Settings no longer listed JobOS, neither for the screen and the "
            "microphone nor under Login Items. Once it was installed again, macOS asked for both "
            "anew. Only its question at the start of the recording did not come again, because "
            "macOS keeps that answer itself. An application with another identifier stayed, also "
            "one at `~/Applications/JobOS.app`. Where a second one had JobOS's identifier, that "
            "one stayed, with what macOS allows it. While the server of another copy of JobOS "
            "ran, JobOS's application stayed too.", text)

    def test_the_lock_is_where_the_architecture_has_it(self):
        lock = Path(client_run.kept_dir(states.paths.dirs()).name) / supervisor.LOCK
        self.assertIn(f"`{lock.as_posix()}` in the state directory", flat(self.architecture))

    def test_the_status_says_how_many_states_there_are(self):
        [row] = [line for line in (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
                 .splitlines() if line.startswith("| Removing JobOS |")]
        self.assertIn(f" {len(states.SEEDS):,} made-up states of a computer from numbers, of which "
                      f"an everyday run takes {len(states._in_a_run('')):,}; ", row)


if __name__ == "__main__":
    unittest.main()
