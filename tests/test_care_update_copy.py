"""`jobos update --copy-records`: the server's records are copied after the server has ended and
before the installed JobOS opens them, and are not opened where that failed."""

import contextlib
import os
import shutil
import sqlite3
import stat
import subprocess
import unittest
from unittest import mock

from jobos import update
from jobos.server import run, store
from tests.care_update_support import NEW, OLD, SYSTEMS
from tests.test_care_update_finish import BOTH, NEXT_LOGIN, Finishing

NAME = "server.db.before-0.0.1-a27b6a9"
"""The copy that is made before the JobOS `NEW` opens the records."""

NOT_OPENED = (" Until it is made, the update does not open the records, because that can bring "
              "them to a form that an older JobOS cannot read. A server that starts before then, "
              "as by its entry at the next login, opens them all the same.")

WITHOUT = " `jobos update` without `--copy-records` goes on without a copy.\n"


def held(path):
    """Everything that the records at `path` hold."""
    with contextlib.closing(sqlite3.connect(path)) as records:
        return list(records.iterdump())


class Copying(Finishing):
    """An update that was asked for the copy, on a computer that has a server's records."""

    def setUp(self):
        super().setUp()
        self.path = self.records(form=3)
        self.copy = self.path.with_name(NAME)

    def first_half(self):
        found = update.look(self.dirs)
        update._begin(self.dirs, found, found.by_entry, copy=True)
        self.installed = NEW

    def copies(self):
        """The files beside the records that are named after them and are not SQLite's own."""
        return sorted(path.name for path in self.path.parent.glob("server.db*")
                      if path.name not in ("server.db", "server.db-wal", "server.db-shm"))

    def without_room(self):
        """A disk on which a copy finds no room after its first pages: SQLite itself says so."""
        connect = sqlite3.connect

        def limited(path, *words, **more):
            opened = connect(path, *words, **more)
            if str(path).endswith(".tmp"):
                opened.execute("PRAGMA max_page_count = 3")
            return opened

        return mock.patch.object(sqlite3, "connect", limited)

    def failed(self, why="database or disk is full"):
        """How the command begins to say that the copy was not made."""
        size = sum(path.stat().st_size for path in self.path.parent.glob("server.db*")
                   if path.name in ("server.db", "server.db-wal")) / 1_000_000
        return (f"jobos: the server's records could not be copied to {self.copy}: {why}. The copy "
                f"takes {size:.1f} MB there.")


class Copy(Copying):
    def test_the_copy_is_the_records_as_they_were_before_the_step(self):
        before = held(self.path)
        self.updated()
        out = self.finish()
        self.assertEqual(held(self.copy), before)
        self.assertEqual(update._form(self.path), store.SCHEMA)
        self.assertNotEqual(held(self.path), before)
        self.assertEqual(self.copies(), [NAME])
        told = out.index(f"\nThe server's records were copied to {self.copy}.\n")
        self.assertLess(told, out.index("are brought to the form of this JobOS now"))

    def test_it_is_made_once_the_server_has_ended_and_before_the_records_are_opened(self):
        self.updated()
        copy, opens, steps = update._copy, store.Store, []

        def copies(*paths):
            steps.append(("copy", list(self.events)))
            copy(*paths)

        def opened(path):
            steps.append(("open", list(self.events)))
            return opens(path)

        with mock.patch.object(update, "_copy", copies), \
                mock.patch.object(store, "Store", opened):
            self.finish()
        self.assertEqual(steps, [("copy", BOTH[:2]), ("open", BOTH[:2])])
        self.assertEqual(self.events, BOTH)

    def test_what_a_killed_server_left_in_the_log_of_sqlite_is_in_the_copy_and_stays_there(self):
        killed, names = self.tmp / "killed", ("server.db", "server.db-wal")
        killed.mkdir()
        with contextlib.closing(sqlite3.connect(self.path, isolation_level=None)) as server:
            server.execute("UPDATE jobs SET name = 'Acme and Sons'")
            for name in names:
                shutil.copy(self.path.with_name(name), killed / name)
        left = [(killed / name).read_bytes() for name in names]
        update._copy(killed / "server.db", killed / "copy")
        self.assertIn("Acme and Sons", "".join(held(killed / "copy")))
        self.assertEqual([(killed / name).read_bytes() for name in names], left)

    def test_a_copy_of_an_earlier_update_is_left_alone(self):
        earlier = self.path.with_name("server.db.before-0.0.1-4b066ec")
        for path in (earlier, self.copy, self.path.with_name(f"{NAME}-2")):
            path.write_text("an earlier copy", encoding="utf-8")
        self.updated()
        out = self.finish()
        for path in (earlier, self.copy, self.path.with_name(f"{NAME}-2")):
            self.assertEqual(path.read_text(encoding="utf-8"), "an earlier copy", path)
        self.assertIn(f"copied to {self.copy}-3.\n", out)
        self.assertEqual(update._form(self.path.with_name(f"{NAME}-3")), 3)

    def test_a_version_without_a_commit_names_the_copy_as_well(self):
        self.updated()
        self.installed = "0.0.1"
        self.finish()
        self.assertEqual(self.copies(), ["server.db.before-0.0.1"])

    @unittest.skipUnless(os.name == "posix", "the rights of a file are POSIX's")
    def test_nobody_gets_a_right_to_the_copy_that_they_do_not_have_to_the_records(self):
        copy = update._copy

        def looks(path, target):
            with mock.patch.object(update.shutil, "copymode", self.before_the_rights):
                copy(path, target)

        for rights in (0o600, 0o644):
            with self.subTest(oct(rights)):
                self.path.chmod(rights)
                self.seen = []
                self.first_half()
                with mock.patch.object(update, "_copy", looks):
                    self.finish()
                [name] = self.copies()
                self.assertEqual(self.rights(self.path.with_name(name)), rights)
                self.assertEqual(self.seen, [0o600], "it could be read by others while it was made")
                self.path.with_name(name).unlink()

    def rights(self, path):
        return stat.S_IMODE(path.stat().st_mode)

    def before_the_rights(self, path, target):
        self.seen.append(self.rights(target))
        target.chmod(self.rights(path))

    def test_without_being_asked_no_copy_is_made(self):
        Finishing.first_half(self)
        for journal in ("one that asks for none", "none"):
            with self.subTest(journal=journal):
                self.finish()
                self.assertEqual(self.copies(), [])

    def test_a_computer_without_a_servers_records_is_told_that_there_are_none(self):
        self.path.unlink()
        self.updated()
        self.assertIn("\nThis computer has no server's records, so none were copied.\n",
                      self.finish())
        self.assertFalse(run.store_path(self.dirs).exists())


class WithoutRoom(Copying):
    """The copy cannot be written."""

    def test_records_of_an_older_form_are_not_opened_and_the_server_is_not_started(self):
        for system in SYSTEMS:
            with self.on(system):
                before = held(self.path)
                self.updated()
                with self.without_room(), mock.patch.object(
                        store, "Store", side_effect=AssertionError("the records were opened")):
                    _, err = self.fails()
                self.assertEqual(err, (
                    f"{self.failed()}{NOT_OPENED}{WITHOUT}jobos: the server was not started again: "
                    f"its records are not copied yet.{NEXT_LOGIN}\n"))
                self.assertEqual(held(self.path), before)
                self.assertEqual(self.copies(), [], "a part of the copy was left")
                self.assertEqual((self.events, self.roles), (BOTH[:3], {"client": "entry"}))
                self.assertTrue(self.journal()["copy_records"])
                self.forget()

    def test_the_next_finish_makes_the_copy_and_starts_the_server(self):
        before = held(self.path)
        self.updated()
        with self.without_room():
            self.fails()
        self.events.clear()
        self.finish()
        self.assertEqual((held(self.copy), update._form(self.path)), (before, store.SCHEMA))
        self.assertEqual(self.events, ["start server"])

    def test_records_whose_form_stays_do_not_keep_the_server_from_its_start(self):
        """The copy is made by the next `--finish` then, while the server runs."""
        self.path.unlink()
        self.records()
        self.updated()
        with self.without_room():
            _, err = self.fails()
        self.assertEqual(err, f"{self.failed()}{WITHOUT}")
        self.assertEqual(self.events, BOTH)
        self.assert_in_line()
        before = held(self.path)
        self.finish()
        self.assertEqual((self.events, held(self.copy)), (BOTH, before))

    def test_an_update_that_is_asked_for_no_copy_goes_on_without_one(self):
        self.updated()
        with self.without_room():
            self.fails()
        self.installed = OLD
        done = subprocess.CompletedProcess([], 0)
        with mock.patch.object(update.subprocess, "run", return_value=done), \
                mock.patch.object(update, "_become"):
            self.assertEqual(self.run_command()[0], 0)
        self.installed = NEW
        self.events.clear()
        self.finish()
        self.assertEqual((self.copies(), self.events), ([], ["start server"]))
        self.assertEqual(update._form(self.path), store.SCHEMA)

    def test_records_that_sqlite_does_not_read(self):
        self.path.write_text("no records", encoding="utf-8")
        self.updated()
        _, err = self.fails()
        self.assertTrue(err.startswith(f"{self.failed('file is not a database')}{NOT_OPENED}"), err)
        self.assertEqual((self.copies(), self.roles), ([], {"client": "entry"}))

    def test_a_copy_that_the_system_refuses(self):
        self.updated()
        replace = os.replace

        def refuses(source, target):
            if str(target) == str(self.copy):
                raise OSError(5, "Input/output error", str(source), None, str(target))
            replace(source, target)

        with mock.patch.object(os, "replace", refuses):
            _, err = self.fails()
        self.assertTrue(err.startswith(
            self.failed(f"{self.copy}.tmp cannot be used: Input/output error")), err)
        self.assertEqual(self.copies(), [])

    def test_what_is_left_of_a_copy_that_was_broken_off_is_replaced(self):
        """As after a loss of power, where SQLite had no chance to take its journal away."""
        for left in (f"{NAME}.tmp", f"{NAME}.tmp-journal"):
            self.path.with_name(left).write_text("a part of a copy", encoding="utf-8")
        before = held(self.path)
        self.updated()
        self.finish()
        self.assertEqual((self.copies(), held(self.copy)), ([NAME], before))

    def test_a_copy_that_a_person_breaks_off_leaves_no_part_and_the_records_as_they_were(self):
        before = held(self.path)
        self.updated()
        with mock.patch.object(update.shutil, "copymode", side_effect=KeyboardInterrupt):
            code, _, err = self.run_command("--finish")
        self.assertEqual(code, 1)
        self.assertIn(" `jobos update --finish` goes on from there.\n", err)
        self.assertEqual((self.copies(), held(self.path)), ([], before))
        self.finish()
        self.assertEqual(held(self.copy), before)

    def test_a_copy_that_was_made_is_not_made_again_when_a_later_step_failed(self):
        self.updated()
        self.falls.add("server")
        self.fails()
        self.falls.clear()
        self.finish()
        self.assertEqual(self.copies(), [NAME])

    def test_nor_when_the_update_was_broken_off_after_it(self):
        self.updated()
        with mock.patch.object(store, "Store", side_effect=KeyboardInterrupt):
            self.run_command("--finish")
        self.finish()
        self.assertEqual(self.copies(), [NAME])

    def test_a_copy_that_cannot_be_noted_keeps_no_role_from_its_start(self):
        """As where it took the last room of the disk."""
        self.updated()
        write = update._write_journal

        def full(dirs, journal):
            if not journal["copy_records"]:
                raise OSError(28, "No space left on device", str(update.journal_file(dirs)))
            write(dirs, journal)

        with mock.patch.object(update, "_write_journal", full):
            self.finish()
        self.assertEqual((self.copies(), self.events), ([NAME], BOTH))


class Asked(Copying):
    """The word of the person is kept until the copy is made, whichever command makes it."""

    def setUp(self):
        super().setUp()
        self.set_up()

    def asks_uv(self, status, *words):
        """The first half of the command, with a uv that ends with this status."""
        done = subprocess.CompletedProcess([], status)
        with mock.patch.object(update.subprocess, "run", return_value=done), \
                mock.patch.object(update, "_become") as become:
            return self.run_command(*words), become.call_args

    def test_the_installed_jobos_finds_it_in_the_journal(self):
        (code, _, _), became = self.asks_uv(0, "--copy-records")
        self.assertEqual(code, 0)
        self.assertEqual(became.args[0][1:], list(update.FINISH))
        self.installed = NEW
        self.finish()
        self.assertEqual(self.copies(), [NAME])

    def test_after_an_update_by_other_means(self):
        self.installed = NEW
        code, _, err = self.run_command("--finish", "--copy-records")
        self.assertEqual((code, err, self.copies()), (0, "", [NAME]))

    OF_THE_COPY = " With `--copy-records` it copies the server's records first."

    def test_where_the_update_comes_to_nothing_the_other_way_to_the_copy_is_named(self):
        self.assertTrue(self.asks_uv(2, "--copy-records")[0][2].endswith(f"{self.OF_THE_COPY}\n"))
        self.assertNotIn("--copy-records", self.asks_uv(2)[0][2])

    def test_where_the_update_cannot_begin_it_is_named_too(self):
        for system, hinders in (("linux", self.no_uv), ("linux", self.not_of_uv),
                                ("win32", self.another_program)):
            with self.on(system):
                hinders()
                code, _, err = self.run_command("--copy-records")
                self.assertEqual(code, 1)
                self.assertTrue(err.endswith(f"{self.OF_THE_COPY}\n"), err)
                self.assertNotIn("--copy-records", self.run_command()[2])

    def no_uv(self):
        self.uv = None

    def not_of_uv(self):
        self.uv = [str(self.bin / "uv")]
        (self.tool / "uv-receipt.toml").rename(self.tool / "receipt")

    def another_program(self):
        (self.tool / "receipt").rename(self.tool / "uv-receipt.toml")
        self.others = [(4800, 50, str(self.tool / "Scripts" / "python.exe"))]

    def test_the_window_names_it_where_uv_fails_there(self):
        lines = [update._window_lines(["uv"], "python", self.tool, [1], self.tmp / "mark", copy)
                 for copy in (True, False)]
        said = self.OF_THE_COPY.replace("'", "''")      # as PowerShell reads an apostrophe
        self.assertEqual([said in text for text in lines], [True, False])


if __name__ == "__main__":
    unittest.main()
