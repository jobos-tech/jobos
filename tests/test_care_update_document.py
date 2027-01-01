"""What the documents say of `jobos update`, held against the command itself."""

import contextlib
import io
import re
import sqlite3
import sys
from pathlib import Path
from unittest import mock

from jobos import cli, files, hermes, paths, update
from jobos.server import deletion, run, store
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

    def test_a_package_of_ones_own_is_said_to_come_back_before_the_finish(self):
        """In the order in which the script names the two: on Windows uv can put nothing beside a
        JobOS that runs."""
        self.assertIn("a package of your own beside JobOS, such as a pass or an engine, the script "
                      "names it, and one line for uv that brings back all that was there, the "
                      "recognizers too. Run that line before anything else.", flat(self.guide))

    def test_what_a_person_does_whose_jobos_was_lost_to_a_command_in_between(self):
        """The two errors are uv's, word for word, so that whoever looks for one finds the way."""
        windows = flat(self.guide.split("\n**On Windows** ")[1].split("\n**The install line** ")[0])
        self.assertIn("type no other `jobos` command until then", windows)
        for error in ("Executable already exists: jobos.exe",
                      "uv trampoline failed to canonicalize script path"):
            self.assertIn(f"`{error}`", windows)
        self.assertIn("Run the install line, and then `jobos update --finish`", windows)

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

    def test_the_line_that_counts_names_both_after_an_update_and_after_the_install_line(self):
        for words in ("What counts is the line that follows: `Installed:` with the JobOS that is "
                      "installed now and the one whose place it took, or `Installed as before:`",
                      "says `Installed:` with the version and the one whose place it took, or "
                      "`JobOS was up to date already:`"):
            self.assertIn(words, flat(self.guide))

    def test_it_names_the_notice_of_macos_that_wants_no_answer(self):
        """It can come while macOS also asks what does want one, and the command says nothing of it.
        In three updates that wrote the entries anew it came once."""
        self.assertIn(
            "An entry that is not as the newer JobOS writes it is written anew, also where you "
            "have changed it yourself, and macOS can then show a notice that JobOS or its Python "
            "can run in the background, which wants no answer. One that you have switched off "
            "stays off, and where its server or recorder was started again, the command says that "
            "the next login does not start it.",
            flat(self.guide))

    def test_what_the_trials_found_as_before_and_what_not(self):
        self.assertIn(
            "Every recording was there afterward, and on Debian and Windows the settings were as "
            "before. Where the newer JobOS writes its entries differently, they were written anew, "
            "and the command said so.", flat(self.guide))

    def test_how_long_nothing_was_recorded(self):
        """As measured. The longest was a laptop on its battery, updated by an earlier JobOS."""
        self.assertIn(
            "On Linux nothing was recorded for one to eight seconds: the shortest on a desktop "
            "with X11, which was updated once, the longest on GNOME, which did not ask for the "
            "screen again. On Windows the sound was missing for six to eight seconds and the "
            "picture for 11 to 16. An update from a JobOS that did not yet fetch before it "
            "ended both cost 23 to 31 seconds there, and 43 to 52 on a laptop that ran on its "
            "battery. On the Mac it was one to 17 seconds where macOS asked nothing, the longest "
            "where the helper application was built anew. Where it asked, which it does for the "
            "last time in the update that brings the certificate, it was 20 to 39 seconds with "
            "every question answered at once, and 91 where the person read each one first.",
            flat(self.guide))

    def test_the_way_back_keeps_what_the_install_script_names_at_its_end_for_the_last_step(self):
        """The older JobOS would meet the records in their newer form. An update that has brought
        them to it has said so, and without that no copy has to go back. The step is needed once the
        copy is back: the icon that runs is the one of the newer JobOS until then."""
        guide = flat(self.guide)
        self.assertIn(
            "Leave `jobos update --finish`, which the script names at its end, for the last step. "
            "If an update since then has said that the server's records are brought to the form of "
            "the newer JobOS, the older one cannot open them before the copy is back.", guide)
        steps = ("Leave `jobos update --finish`",
                 "`jobos paths` names their directory behind `data`",
                 "rm -f server.db-wal server.db-shm cp server.db.before-0.0.1-a27b6a9 server.db",
                 "Remove-Item server.db-wal, server.db-shm -ErrorAction Ignore "
                 "Copy-Item server.db.before-0.0.1-a27b6a9 server.db",
                 "Start the server with `jobos server autostart on`",
                 "that `jobos client status` names", "where the script names `jobos words install`",
                 "At the very end run `jobos update --finish`.")
        found = [guide.find(step) for step in steps]
        self.assertNotIn(-1, found)
        self.assertEqual(found, sorted(found))
        self.assertIn("are brought to the form of this JobOS now", read("jobos/update.py"))
        for script in ("install.sh", "install.ps1"):
            self.assertIn("$call update --finish", read(script))

    def test_the_records_lie_where_the_way_back_looks_for_them(self):
        dirs = paths.dirs()
        self.assertEqual(run.store_path(dirs), dirs.data / "server.db")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(cli.main(["paths"]), 0)
        self.assertIn(f"data    {dirs.data}", said.getvalue())

    def test_a_finish_on_records_of_a_newer_jobos_names_what_the_page_says(self):
        records = self.records(form=store.SCHEMA + 1)
        copy = records.with_name("server.db.before-0.0.1-a27b6a9")
        for form in (store.SCHEMA + 1, store.SCHEMA):
            update._copy(records, copy)
            with contextlib.closing(sqlite3.connect(copy)) as raw, raw:
                raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(form),))
            code, _, err = self.run_command("--finish")
            self.assertEqual((code, f"copy {copy} over server.db" in err, "sh\n" in err[-4:]),
                             (1, form == store.SCHEMA, True))
        self.assertIn(
            "`jobos update --finish` names what leads on from there as well: how to put back a "
            "copy of the records that the older JobOS can read, where one is beside them, and the "
            "line that installs the newest JobOS.", flat(self.guide))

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
