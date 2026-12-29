"""What the documents say of `jobos update`, held against the command itself."""

import re
import sys
from pathlib import Path
from unittest import mock

from jobos import cli, files, hermes, update
from jobos.server import deletion
from tests.care_update_support import NEW, Computer
from tests.documents import every, read


def section(document, heading):
    """The text under a heading of a document, up to the next heading."""
    return re.split(r"\n#{1,6} ", read(document).split(f"\n{heading}\n", 1)[1], maxsplit=1)[0]


def flat(text):
    return " ".join(text.split())


class Document(Computer):
    def setUp(self):
        super().setUp()
        self.guide = read("docs/update.md")
        self.architecture = section("ARCHITECTURE.md", "### Updating")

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
        [example] = [block for block in re.findall(r"(?ms)^```\n(.*?)^```$", self.guide)
                     if "Asking uv" in block]
        self.assertEqual(re.sub(r"for \d+ s,", "for 9 s,", said), example)

    def test_the_line_that_tells_of_an_update_without_a_newer_jobos(self):
        self.set_up()
        self.assertIn("\nInstalled as before: JobOS ", self.update(self.installed))
        self.assertIn("`Installed as before:`", flat(self.guide))

    def test_it_names_the_notice_of_macos_that_wants_no_answer(self):
        """It comes while macOS also asks what does want one, and the command says nothing of it."""
        self.assertIn(
            "An entry that is not as the newer JobOS writes it is written anew, also where you have "
            "changed it yourself, and macOS then shows a notice that JobOS or its Python can run in "
            "the background, which wants no answer. One that you have switched off stays off.",
            flat(self.guide))

    def test_how_long_a_mac_recorded_nothing(self):
        """As measured. The longest with an answer at once was the change to the certificate."""
        self.assertIn(
            "On the Mac it was one to five seconds where macOS asked nothing, 20 to 39 where it did "
            "and was answered at once, and 91 where the person read each question first.",
            flat(self.guide))

    def test_the_command_takes_every_form_in_which_it_is_written(self):
        written = {document: set(re.findall(r"`(jobos (?:--home DIR )?update[^`]*)`",
                                            flat(read(document)))) for document in every()}
        for document in ("docs/update.md", "ARCHITECTURE.md", "helpers/macos/README.md"):
            self.assertTrue(written[document], document)
        for document, forms in written.items():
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
        name = Path(copy).name
        self.assertIn(f"`{name}`", self.guide)
        self.assertIn(f"`{name.replace('0.0.1-a27b6a9', 'VERSION')}`", self.architecture)

    def test_the_files_that_an_update_keeps_have_the_names_that_are_given_for_them(self):
        for path in (update.journal_file(self.dirs), update._Finish(self.dirs).helper_note):
            with self.subTest(path.name):
                self.assertEqual(path.parent, self.dirs.state)
                self.assertIn(f"`{path.name}`", self.architecture)
