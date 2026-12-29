"""`jobos update --finish` of an older JobOS, on records that a newer one has brought to its form.
The command says what that is and what leads on: a copy that this JobOS reads, or the newest one."""

import contextlib
import os
import shutil
import sqlite3
import unittest
from unittest import mock

from jobos import about, files, update
from jobos.server import run, store
from tests.care_update_support import NEW, OLD, SYSTEMS
from tests.test_care_update_finish import BOTH, Finishing

NEWER, OURS = store.SCHEMA + 1, store.SCHEMA

SCRIPT = "https://raw.githubusercontent.com/jobos-tech/jobos/main/install"
MAIN = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"

LINE = f"This line does that:\n    curl -LsSf {SCRIPT}.sh | JOBOS_SOURCE={MAIN} sh\n"
LINES = ("These two lines do that, one after the other in PowerShell:\n"
         f"    $env:JOBOS_SOURCE = '{MAIN}'\n    irm {SCRIPT}.ps1 | iex\n")


class NewerRecords(Finishing):
    def setUp(self):
        super().setUp()
        self.path = run.store_path(self.dirs)
        self.newer()

    def newer(self):
        """Records in the form of a newer JobOS, in the place of those that are there."""
        for name in ("server.db", "server.db-wal", "server.db-shm"):
            files.remove(self.path.with_name(name))
        self.records(form=NEWER)

    def copy(self, name, form=OURS, at=1_000):
        """A copy beside the records, of this form and made at this moment."""
        copy = self.path.with_name(f"server.db.{name}")
        update._copy(self.path, copy)
        with contextlib.closing(sqlite3.connect(copy)) as raw, raw:
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(form),))
        os.utime(copy, (at, at))
        return copy

    def is_stuck(self):
        """The command, which cannot go on with the records. Returns its output and errors."""
        code, out, err = self.run_command("--finish")
        self.assertEqual(code, 1)
        return out, err

    def words(self, ways):
        return (f"jobos: the update is not finished: the server's records in {self.path} have the "
                f"form of a newer JobOS, schema {NEWER}, and this one reads up to {OURS}, so no "
                f"server of this JobOS runs on them. {ways}")

    def both_ways(self, copy, first="", lines=LINE):
        return self.words(
            "There are two ways on. To stay with this JobOS, put back the copy of them that it "
            f"reads: {first}delete server.db-wal and server.db-shm where they are there, copy "
            f"{copy} over server.db, and run `jobos update --finish`. What came after that copy is "
            f"not in it. To keep everything, install the newest JobOS. {lines}")

    def puts_back(self, copy):
        """What the command names, done by hand."""
        for name in ("server.db-wal", "server.db-shm"):
            files.remove(self.path.with_name(name))
        shutil.copy(copy, self.path)


class WithACopy(NewerRecords):
    def test_the_copy_is_named_and_leads_to_a_server_that_runs(self):
        copy = self.copy("before-0.0.1-a27b6a9")
        for system in SYSTEMS:
            with self.on(system):
                self.newer()
                self.updated()
                out, err = self.is_stuck()
                self.assertEqual(err, self.both_ways(
                    copy, lines=LINES if system == "win32" else LINE))
                self.assertNotIn("The server ", out)
                self.assertIn("The recorder was started again ", out)
                self.assertEqual((self.events, self.roles), (BOTH[:3], {"client": "entry"}))
                self.assertEqual(list(self.journal()["ends"]), ["server"])
                self.puts_back(copy)
                self.events.clear()
                self.finish()
                self.assertEqual(self.events, ["start server"])
                self.assert_in_line()
                self.forget()

    def test_it_is_the_newest_that_this_jobos_reads(self):
        self.copy("before-0.0.1-a27b6a9", at=1_000)
        newest = self.copy("before-0.0.1-4b066ec", at=3_000)
        self.copy("before-0.0.1-0b1c2d3", form=OURS - 1, at=2_000)
        self.copy("before-0.0.1-b02ce9f", form=NEWER, at=4_000)
        notes = self.path.with_name("server.db.txt")
        notes.write_text("where the copies are from", encoding="utf-8")
        os.utime(notes, (5_000, 5_000))
        self.updated()
        self.assertEqual(self.is_stuck()[1], self.both_ways(newest))

    def test_looking_leaves_no_file_beside_the_records(self):
        """`jobos server delete` would name one of SQLite's as a copy that somebody made."""
        copy = self.copy("before-0.0.1-a27b6a9")
        self.updated()
        self.is_stuck()
        self.assertEqual(sorted(self.path.parent.glob("server.db*")), [self.path, copy])

    def test_a_server_that_still_runs_is_ended_before_its_records_are_replaced(self):
        copy = self.copy("before-0.0.1-a27b6a9")
        self.set_up(by="hand", jobos=OLD)
        self.installed = NEW
        self.assertEqual(self.is_stuck()[1], self.both_ways(
            copy, first="end the server with `jobos server stop`, "))
        self.assertEqual(self.events, [])

    def test_no_line_is_named_that_would_start_a_server_on_them(self):
        """As after the way back of the guide, for which the person has ended the server."""
        self.copy("before-0.0.1-a27b6a9")
        self.entry("server")
        self.assertNotIn("autostart on", "".join(self.is_stuck()))

    def test_the_line_to_the_newest_is_there_once(self):
        """The older JobOS of a way back stays at its commit, which is said with the same line."""
        self.copy("before-0.0.1-a27b6a9")
        self.updated()
        stays = {"url": "https://github.com/jobos-tech/jobos/archive/4b066ec.tar.gz"}
        with mock.patch.object(about, "origin", lambda: stays):
            out, err = self.is_stuck()
        self.assertEqual((out + err).count(MAIN), 1)


class WithoutACopy(NewerRecords):
    def test_that_is_said_and_the_newest_jobos_is_the_way_on(self):
        for form in (None, NEWER):
            with self.subTest(form=form):
                if form:
                    self.copy("before-0.0.1-b02ce9f", form=form)
                self.updated()
                self.assertEqual(self.is_stuck()[1], self.words(
                    "No copy that this JobOS reads is beside them, so the way on is to install "
                    f"the newest JobOS. {LINE}"))
                self.forget()

    def test_the_newest_jobos_starts_the_server_again(self):
        self.updated()
        self.is_stuck()
        self.events.clear()
        with mock.patch.object(store, "SCHEMA", NEWER), \
                mock.patch.dict(store._STEPS, {NEWER: ()}):
            self.finish()
        self.assertEqual(self.events, ["start server"])


if __name__ == "__main__":
    unittest.main()
