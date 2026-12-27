"""What the documents say of `jobos update`, held against the command itself."""

import re
import sys
from pathlib import Path
from unittest import mock

from jobos import cli, files, hermes, update
from jobos.server import deletion
from tests.care_update_support import NEW, Computer

ROOT = Path(__file__).resolve().parents[1]


def section(document, heading):
    """The text under a heading of a document, up to the next heading."""
    text = (ROOT / document).read_text(encoding="utf-8")
    return re.split(r"\n#{1,6} ", text.split(f"\n{heading}\n", 1)[1], maxsplit=1)[0]


def flat(text):
    return " ".join(text.split())


class Document(Computer):
    def setUp(self):
        super().setUp()
        self.readme = section("README.md", "## Bringing JobOS up to date")

    def update(self, installs):
        """The whole of `jobos update`, with a uv that installs the JobOS `installs`: what the
        command prints, and then what the installed one does."""
        self.uv = [sys.executable, "-c", ""]

        def becomes(words):
            self.installed = installs
            self.assertEqual(cli.main(words[words.index("jobos") + 1:]), 0)

        with mock.patch.object(update, "_become", becomes):
            code, out, err = self.run_command()
        self.assertEqual((code, err), (0, ""))
        return out

    def test_the_example_is_what_the_command_prints(self):
        """Word for word, but for the directory of the agent and the seconds without a recorder."""
        agent = self.home / ".hermes"
        agent.mkdir()
        files.write_json(hermes.agents_file(self.dirs),
                         [{"home": str(agent), "profile": None, "job": "acme"}])
        self.set_up()
        said = self.update(NEW).replace(str(agent), "/home/you/.hermes")
        [example] = [block for block in re.findall(r"(?ms)^```\n(.*?)^```$", self.readme)
                     if "Asking uv" in block]
        self.assertEqual(re.sub(r"for \d+ s\)", "for 9 s)", said), example)

    def test_the_line_that_tells_of_an_update_without_a_newer_jobos(self):
        self.set_up()
        self.assertIn("\nInstalled as before: JobOS ", self.update(self.installed))
        self.assertIn("`Installed as before:`", flat(self.readme))

    def test_the_command_takes_every_form_in_which_it_is_written(self):
        for document in ("README.md",):
            text = flat((ROOT / document).read_text(encoding="utf-8"))
            forms = set(re.findall(r"`(jobos (?:--home DIR )?update[^`]*)`", text))
            self.assertTrue(forms, document)
            for form in sorted(forms):
                with self.subTest(document, form=form):
                    self.assertIs(cli.build_parser().parse_args(form.split()[1:]).run,
                                  update._command)

    def test_a_copy_of_the_records_has_the_name_that_is_given_for_it(self):
        records = self.records()
        self.installed = NEW
        code, _, err = self.run_command("--finish", "--copy-records")
        self.assertEqual((code, err), (0, ""))
        [copy] = deletion.copies(records)       # what `jobos server delete` names
        self.assertIn(f"`{Path(copy).name}`", self.readme)
