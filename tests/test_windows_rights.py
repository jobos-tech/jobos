"""The three directories of JobOS on Windows are closed to other accounts when a server or a
recorder starts (`jobos.windows_rights`, `own_files.close_to_others`). A folder that a person copies
to the top of another disk has the rights of that place. The rights are read here as Windows itself
writes them down (`icacls /save`), and not by the code that is tested."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, own_files, paths, programs, windows_rights

SIGNED_IN, USERS = "S-1-5-11", "S-1-5-32-545"
"""Whom Windows lets change and read what is made at the top of a disk."""


RING = ("a-20260314T101500.mkv", "recorder.lock", "status.json", "v-20260314T101500.mkv")


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve() / "JobOS"
        self.home.mkdir()
        self.dirs = paths.Dirs(*(self.home / name for name in ("config", "data", "state")))


@unittest.skipUnless(os.name == "nt", "these are the rights of Windows")
class OnWindows(Case):
    def setUp(self):
        super().setUp()
        self.icacls("/grant", f"*{SIGNED_IN}:(OI)(CI)M", f"*{USERS}:(OI)(CI)RX")

    def icacls(self, *words: str, at: Path | None = None) -> None:
        done = subprocess.run([programs.of_windows("icacls"), str(at or self.home), *words],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def allowed(self, path: Path) -> set[str]:
        """Who is granted something at `path`, as Windows writes it down: `SY` is the system, `BA`
        the administrators, `AU` who is signed in, `BU` the users, and one person has a number."""
        written = self.home.parent / "rights"
        self.icacls("/save", str(written), at=path)
        rights = written.read_text(encoding="utf-16-le")
        written.unlink()
        return set(re.findall(r"\(A;[^;]*;[^;]*;[^;]*;[^;]*;([^;)]+)\)", rights))

    def copied(self) -> list[Path]:
        """The folder as a copy at the top of a disk has it, with the rights of that place."""
        for name in ("config/owner-token", "data/server.db", "data/jobs/acme/one.mkv",
                     "state/server.log"):
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        found = [self.dirs.config, self.dirs.data, self.dirs.state, *self.home.glob("*/*"),
                 self.home / "data/jobs/acme/one.mkv"]
        for path in found:
            self.assertLessEqual({"AU", "BU"}, self.allowed(path), path)
        return found

    def test_a_copied_folder_is_closed_with_all_that_is_in_it(self):
        found, above = self.copied(), self.allowed(self.home)
        with self.assertLogs("jobos.own_files") as said:
            self.assertEqual(own_files.close_to_others(self.dirs), 3)
        for path in found:
            allowed = self.allowed(path)
            self.assertLessEqual({"SY", "BA"}, allowed, path)
            self.assertTrue(allowed.isdisjoint({"AU", "BU", "WD", "IU", "CO"}), (path, allowed))
            self.assertLessEqual(len(allowed), 3, "the third is this account")
        self.assertEqual(self.allowed(self.home), above, "the directory above is the person's")
        self.assertIn(str(self.dirs.data), said.output[0])
        self.assertEqual((self.dirs.data / "server.db").read_text(encoding="utf-8"), "x")
        (self.dirs.data / "server.db").write_text("y", encoding="utf-8")
        new = self.dirs.data / "new"
        new.write_text("x", encoding="utf-8")
        self.assertTrue(self.allowed(new).isdisjoint({"AU", "BU"}), "what is made later as well")

    def test_one_that_is_closed_is_only_looked_at(self):
        self.copied()
        own_files.close_to_others(self.dirs)
        with mock.patch.object(windows_rights.subprocess, "run", side_effect=AssertionError):
            self.assertEqual(own_files.close_to_others(self.dirs), 0)

    def test_what_jobos_makes_in_an_open_folder_is_closed_by_the_next_start_at_the_latest(self):
        """Python closes a directory of the mode 0o700 itself, since 3.11.10, 3.12.4 and 3.13."""
        made = [files.private_dir(directory) for directory in (
            self.dirs.config, self.dirs.data, self.dirs.state)]
        open_ones = [path for path in made if not self.allowed(path).isdisjoint({"AU", "BU"})]
        self.assertIn(len(open_ones), (0, 3))
        self.assertEqual(own_files.close_to_others(self.dirs), len(open_ones))
        for path in made:
            self.assertTrue(self.allowed(path).isdisjoint({"AU", "BU"}), path)

    def test_a_junction_leads_to_the_directory_that_is_closed(self):
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        subprocess.run([programs.of_windows("cmd"), "/c", "mklink", "/J", str(self.dirs.data),
                        str(elsewhere)], check=True, capture_output=True, timeout=60)
        self.assertEqual(own_files.close_to_others(self.dirs), 1)
        self.assertTrue(self.allowed(elsewhere).isdisjoint({"AU", "BU"}))


    def test_the_directory_of_a_ring_in_another_place(self):
        """It has the rights of the place in which it is made."""
        ring = self.home / "disk"
        ring.mkdir()
        for name in RING:
            (ring / name).write_text("x", encoding="utf-8")
            self.assertLessEqual({"AU", "BU"}, self.allowed(ring / name))
        theirs = ring / "letter.pdf"
        theirs.write_text("x", encoding="utf-8")
        before = self.allowed(ring)
        with self.assertLogs("jobos.own_files", "WARNING") as said:
            self.assertEqual(own_files.close_ring(ring, self.dirs.state), 0)
        self.assertIn(str(ring), said.output[0])
        self.assertEqual(self.allowed(ring), before, "with other things in it, it is the person's")
        theirs.unlink()
        with self.assertLogs("jobos.own_files"):
            self.assertEqual(own_files.close_ring(ring, self.dirs.state), 1)
        for path in (ring, *(ring / name for name in RING)):
            self.assertTrue(self.allowed(path).isdisjoint({"AU", "BU"}), path)
        self.assertIn(str(ring), own_files.told_of_closing(self.dirs))
        self.assertEqual(own_files.close_ring(ring, self.dirs.state), 0)


class WithStandIns(Case):
    """What JobOS does with the answers of Windows, on every system."""

    ME = "S-1-5-21-1-2-3-1001"
    CLOSED = {windows_rights.SYSTEM, windows_rights.ADMINISTRATORS, windows_rights.OWNER, ME}

    def setUp(self):
        super().setUp()
        self.rights = {}
        self.ran = []
        self.enterContext(mock.patch.object(windows_rights, "_account", return_value=self.ME))
        self.enterContext(mock.patch.object(
            windows_rights, "_granted", side_effect=lambda path: set(self.rights[path.name])))
        self.enterContext(mock.patch.object(windows_rights.subprocess, "run", self.icacls))
        for directory in (self.dirs.config, self.dirs.data, self.dirs.state):
            directory.mkdir()
            self.rights[directory.name] = self.CLOSED

    def icacls(self, words, **_options):
        self.ran.append(words)
        if self.works:
            self.rights[Path(words[1]).name] = self.CLOSED
        return subprocess.CompletedProcess(words, 0 if self.works else 5, "", "Access is denied.\n")

    works = True

    def test_one_call_of_icacls_names_the_accounts_by_their_numbers(self):
        self.rights["data"] = {*self.CLOSED, USERS, SIGNED_IN}
        self.assertTrue(windows_rights.close(self.dirs.data))
        [words] = self.ran
        self.assertEqual(words[1:], [
            str(self.dirs.data), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F",
            "*S-1-5-32-544:(OI)(CI)F", f"*{self.ME}:(OI)(CI)F", "/remove:g", f"*{SIGNED_IN}",
            f"*{USERS}"])

    def closes(self) -> int:
        """What a start on Windows does, here."""
        return self.on_windows(own_files.close_to_others, self.dirs)

    def closes_the_ring(self, *names: str) -> int:
        """What the start of a recorder does there whose ring is in another place, with these files
        in it."""
        self.ring.mkdir(exist_ok=True)
        for name in names:
            (self.ring / name).write_text("x", encoding="utf-8")
        return self.on_windows(own_files.close_ring, self.ring, self.dirs.state)

    @staticmethod
    def on_windows(does, *given) -> int:
        with mock.patch.object(own_files, "os", mock.Mock(wraps=os, path=os.path)) as system:
            system.name = "nt"
            return does(*given)

    @property
    def ring(self) -> Path:
        return self.home / "disk"

    def test_a_ring_in_another_place_is_closed_where_nothing_else_is_in_it(self):
        """The person has made the directory for it, or an earlier JobOS."""
        for names in ((), RING, (*RING, "tracks.json", "recorder.log")):
            with self.subTest(names=names), self.assertLogs("jobos.own_files", "INFO"):
                self.rights["disk"] = {*self.CLOSED, USERS}
                self.assertEqual(self.closes_the_ring(*names), 1)
                self.assertEqual(self.ran.pop()[1], str(self.ring))
        self.assertIn(str(self.ring), own_files.told_of_closing(self.dirs))

    def test_one_with_other_things_in_it_keeps_its_rights_and_the_log_says_so(self):
        self.rights["disk"] = {*self.CLOSED, USERS}
        with self.assertLogs("jobos.own_files", "WARNING") as said:
            self.assertEqual(self.closes_the_ring(*RING, "letter.pdf"), 0)
        self.assertIn(f"the recordings in {self.ring}", said.output[0])
        self.assertEqual((self.ran, own_files.told_of_closing(self.dirs)), ([], ""))
        self.rights["disk"] = self.CLOSED
        with self.assertNoLogs("jobos.own_files"):
            self.assertEqual(self.closes_the_ring(), 0)

    def test_a_ring_that_is_not_there_or_whose_rights_windows_does_not_say(self):
        with self.assertNoLogs("jobos.own_files"):
            self.assertEqual(self.on_windows(own_files.close_ring, self.home / "nowhere",
                                             self.dirs.state), 0)
        for names in (RING, ["letter.pdf"]):
            with mock.patch.object(windows_rights, "_granted", side_effect=PermissionError), \
                    self.assertLogs("jobos.own_files", "WARNING"):
                self.assertEqual(self.closes_the_ring(*names), 0)

    def test_the_status_names_all_that_was_closed_since_it_was_last_asked(self):
        self.rights["data"] = self.rights["disk"] = {*self.CLOSED, USERS}
        with self.assertLogs("jobos.own_files"):
            self.assertEqual((self.closes(), self.closes_the_ring(*RING)), (1, 1))
        self.assertIn(f"in {self.dirs.data}, {self.ring}. ", own_files.told_of_closing(self.dirs))

    def test_the_status_of_the_client_says_it_once(self):
        self.rights["data"] = {*self.CLOSED, USERS}
        self.assertEqual(own_files.told_of_closing(self.dirs), "")
        with self.assertLogs("jobos.own_files"):
            self.assertEqual(self.closes(), 1)
        self.assertEqual(json.loads((self.dirs.state / "closed.json").read_text("utf-8")),
                         [str(self.dirs.data)])
        said = own_files.told_of_closing(self.dirs)
        self.assertIn(f"in {self.dirs.data}. ", said)
        self.assertEqual(own_files.told_of_closing(self.dirs), "")

    def test_where_all_is_right_nothing_is_done_and_nothing_said(self):
        with self.assertNoLogs("jobos.own_files"):
            self.assertEqual(self.closes(), 0)
        self.assertEqual((self.ran, own_files.told_of_closing(self.dirs)), ([], ""))

    def test_one_that_cannot_be_closed_stops_nothing(self):
        """There are disks that keep no rights."""
        self.works = False
        self.rights["config"] = self.rights["data"] = {windows_rights.EVERYBODY}
        with self.assertLogs("jobos.own_files", "WARNING") as said:
            self.assertEqual(self.closes(), 0)
        self.assertEqual(len(said.output), 2)
        self.assertIn(f"{self.dirs.data}, and that could not be changed: Access is denied.",
                      said.output[1])
        self.assertEqual(own_files.told_of_closing(self.dirs), "")

    def test_a_directory_that_is_not_there_and_one_that_has_two_names(self):
        self.rights["data"] = {windows_rights.EVERYBODY}
        nowhere = self.home / "nowhere"
        self.dirs = paths.Dirs(nowhere, self.dirs.data, self.dirs.data)
        with self.assertLogs("jobos.own_files"):
            self.assertEqual(self.closes(), 1)
        self.assertEqual(len(self.ran), 1)


if __name__ == "__main__":
    unittest.main()
