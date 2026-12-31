"""Records that cannot be written, or cannot be reached, now: what the server and the
commands make of that.

SQLite raises one class of error for a disk that is full and for a statement that names a
table which is not there. The first passes, and one line says all there is to say of it. Of
the second, which is a fault of JobOS, only the traceback says where it comes from. The code
that SQLite gives with an error tells the two apart.

The errors are SQLite's own where a test asks which of them count and what a full disk makes
of a request: SQLite is told that its file may grow no more or may not be written, or another
connection holds the records. A disk that fails cannot be had here, and where only the answer
to an error is looked at, a test makes the error and gives it SQLite's code (`numbered`).
"""

import errno
import logging
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, ring
from jobos.server import cli as server_cli
from jobos.server import notes_cli, store
from tests import test_repairs8_server_full_disk as reports
from tests import test_server_app as listener
from tests import test_server_cli_records as commands
from tests.test_repairs8_server_full_disk import FULL
from tests.test_server_tasks import delivery, read, said

STORAGE = (507, {"error": "storage", "message": "the server could not store this"})


def refused(action):
    """The error with which SQLite refuses what `action` asks of it."""
    try:
        action()
    except sqlite3.Error as error:
        return error
    raise AssertionError("SQLite refused nothing")


def numbered(name, words, kind=sqlite3.OperationalError):
    """An error as SQLite raises it, with the code that has this name."""
    error = kind(words)
    error.sqlite_errorname, error.sqlite_errorcode = name, getattr(sqlite3, name)
    return error


class WhichErrorsCount(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "records.db"
        self.records = self.opened(self.path)
        self.records.execute("PRAGMA journal_mode = WAL")
        self.records.execute("CREATE TABLE kept (word UNIQUE)")
        self.records.execute("INSERT INTO kept VALUES ('one'), ('two')")

    def opened(self, path):
        """A connection that does not wait for another one to end what it does."""
        connection = sqlite3.connect(path, timeout=0, isolation_level=None)
        self.addCleanup(connection.close)
        return connection

    def test_what_keeps_the_records_from_being_written_or_reached_now_counts(self):
        records, other = self.records, self.opened(self.path)
        [pages] = records.execute("PRAGMA page_count").fetchone()
        records.execute(f"PRAGMA max_page_count = {pages}")
        full = refused(lambda: records.execute("INSERT INTO kept VALUES (?)", ("x" * 9000,)))
        records.execute("PRAGMA query_only = 1")
        unwritable = refused(lambda: records.execute("DELETE FROM kept"))
        records.execute("PRAGMA query_only = 0")
        away = refused(lambda: self.opened(self.path.with_name("none") / "records.db"))
        other.execute("BEGIN IMMEDIATE")
        busy = refused(lambda: records.execute("BEGIN IMMEDIATE"))
        other.execute("ROLLBACK")
        reading = records.execute("SELECT word FROM kept")
        next(reading)
        locked = refused(lambda: records.execute("DROP TABLE kept"))
        reading.close()
        for name, error in (("SQLITE_FULL", full), ("SQLITE_READONLY", unwritable),
                            ("SQLITE_CANTOPEN", away), ("SQLITE_BUSY", busy),
                            ("SQLITE_LOCKED", locked),
                            ("SQLITE_IOERR", numbered("SQLITE_IOERR", "disk I/O error"))):
            with self.subTest(name=name, error=error):
                self.assertRegex(error.sqlite_errorname, f"^{name}(_|$)")
                self.assertTrue(store.out_of_reach(error))

    def test_an_extended_code_counts_by_its_primary_one(self):
        records, other = self.records, self.opened(self.path)
        records.execute("BEGIN")
        records.execute("SELECT word FROM kept").fetchall()
        other.execute("INSERT INTO kept VALUES ('three')")
        # What was read is no longer what the records hold, so nothing is written from it.
        older = refused(lambda: records.execute("INSERT INTO kept VALUES ('four')"))
        records.execute("ROLLBACK")
        self.assertEqual(older.sqlite_errorname, "SQLITE_BUSY_SNAPSHOT")
        for error in (older, numbered("SQLITE_IOERR_WRITE", "disk I/O error"),
                      numbered("SQLITE_READONLY_DBMOVED", "attempt to write a readonly database"),
                      numbered("SQLITE_CANTOPEN_FULLPATH", "unable to open database file")):
            with self.subTest(name=error.sqlite_errorname):
                self.assertTrue(store.out_of_reach(error))
        taken = refused(lambda: records.execute("INSERT INTO kept VALUES ('one')"))
        self.assertEqual(taken.sqlite_errorname, "SQLITE_CONSTRAINT_UNIQUE")
        self.assertFalse(store.out_of_reach(taken))

    def test_a_fault_damaged_records_and_an_error_without_a_code_do_not_count(self):
        records, closed = self.records, self.opened(self.path)
        closed.close()
        damaged = self.path.with_name("damaged.db")
        damaged.write_bytes(bytes(range(100)))
        for error in (refused(lambda: records.execute("SELECT word FROM absent")),
                      refused(lambda: records.execute("SELECT absent FROM kept")),
                      refused(lambda: self.opened(damaged).execute("SELECT word FROM kept")),
                      numbered("SQLITE_CORRUPT", "database disk image is malformed",
                               sqlite3.DatabaseError),
                      refused(lambda: closed.execute("SELECT word FROM kept")),
                      OSError(errno.ENOSPC, "No space left on device"), KeyError("a fault")):
            with self.subTest(error=error):
                self.assertFalse(store.out_of_reach(error))


class Writing(reports.Reports):
    """Requests that write the records, made of a listener until SQLite has no room left."""

    def without_room(self, ask):
        """Have `ask` make its request, again and again, with records that take no further
        page, until SQLite finds no room in the pages there are. What that request is
        answered, and what the log gets of it beside the line that every request has."""
        self.fill()
        for _ in range(500):
            given, logged = self.logged(ask)
            if given[0] not in (200, 201):
                return given, logged
        self.fail("the records had room for every request")

    def note(self):
        return self.ask("POST", "/v1/owner/jobs/acme/notes", {
            "kind": "document", "title": "The report", "text": "word " * 5000},
            token=listener.OWNER)


class ARequestThatFindsNoRoom(Writing):
    """Each is answered as a recording that the disk has no room for, and leaves one line."""

    def test_a_pairing(self):
        codes = []

        def pair():
            codes.append(self.store.invite("acme"))
            return again()

        def again():
            return self.ask("POST", "/v1/pair", {"code": codes[-1], "name": "desktop",
                                                 "system": "linux"})

        given, logged = self.without_room(pair)
        self.assertEqual(given, STORAGE)
        self.assertEqual(logged, [(logging.ERROR, f"POST /v1/pair failed: {FULL}", False)])
        self.make_room()
        self.assertEqual(again()[0], 201, "the code was not used up")

    def test_a_note(self):
        given, logged = self.without_room(self.note)
        self.assertEqual(given, STORAGE)
        self.assertEqual(logged, [
            (logging.ERROR, f"POST /v1/owner/jobs/acme/notes failed: {FULL}", False)])
        self.assertEqual(self.store.notes.listed("acme")[0], [], "nothing of it is kept")
        self.make_room()
        self.assertEqual(self.note()[0], 201)

    def test_a_draft_of_a_reply(self):
        self.store.tasks.file("acme", self.client, delivery(read(said(5))))
        [task] = self.store.tasks.tasks("acme")
        path = f"/v1/owner/jobs/acme/tasks/{task['id']}/draft"
        given, logged = self.without_room(
            lambda: self.ask("POST", path, {"text": "word " * 1000}, token=listener.OWNER))
        self.assertEqual(given, STORAGE)
        self.assertEqual(logged, [(logging.ERROR, f"POST {path} failed: {FULL}", False)])

    def test_the_last_piece_of_a_recording(self):
        data, names = b"a recording", []

        def deliver():
            names.append(ring.segment_name("v", listener.T0 + ring.PERIOD * len(names)))
            return self.put(self.token, data, first=0, name=names[-1])

        def question():
            return self.put(self.token, data, name=names[-1])

        given, logged = self.without_room(deliver)
        self.assertEqual(given, STORAGE)
        self.assertEqual(logged, [
            (logging.ERROR, f"PUT /v1/segments/{names[-1]} failed: {FULL}", False)])
        # The client deletes its copy once it is told that the server holds the recording. All of
        # it has arrived and waits for its row, so the first question that finds room finishes it.
        self.assertEqual(self.logged(question), (given, logged))
        self.make_room()
        self.assertEqual(question(), (201, {"complete": True, "received": len(data)}))


class ARequestThatFailsOtherwise(Writing):
    def test_a_fault_and_damaged_records_keep_status_500_and_their_traceback(self):
        self.store._connection.execute("ALTER TABLE notes RENAME TO other_notes")
        given = [self.logged(self.note)]
        for error in (numbered("SQLITE_CORRUPT", "database disk image is malformed",
                               sqlite3.DatabaseError),
                      numbered("SQLITE_ERROR", "no such column: words")):
            with mock.patch.object(self.store.notes, "write", side_effect=error):
                given.append(self.logged(self.note))
        for (status, answer), logged in given:
            self.assertEqual((status, answer["error"]), (500, "server"))
            self.assertEqual(logged, [
                (logging.ERROR, "POST /v1/owner/jobs/acme/notes failed", True)])

    def test_a_fault_under_the_report_of_a_client_keeps_them_as_well(self):
        fault = numbered("SQLITE_ERROR", "no such table: clients")
        with mock.patch.object(self.store, "report", side_effect=fault):
            (status, answer), logged = self.logged(
                lambda: self.ask("POST", "/v1/status", {}, token=self.token))
        self.assertEqual((status, answer["error"]), (500, "server"))
        self.assertEqual(logged, [(logging.ERROR, "POST /v1/status failed", True)])

    def test_a_request_that_only_reads_is_answered_and_logged_as_before(self):
        """It has nothing to store, so the word and the sentence would say something else
        than what happened."""
        locked = numbered("SQLITE_BUSY", "database is locked")
        with mock.patch.object(self.store, "jobs", side_effect=locked), \
                self.assertLogs("jobos.server", "ERROR") as logs:
            status, answer = self.ask("GET", "/v1/owner/jobs", token=listener.OWNER)
        self.assertEqual((status, answer["error"]), (500, "server"))
        self.assertEqual([(record.getMessage(), record.exc_info is not None)
                          for record in logs.records], [("GET /v1/owner/jobs failed", True)])


class Full(store.Store):
    """The records on a disk that is full: their file takes no further page."""

    def __init__(self, *given, **named):
        super().__init__(*given, **named)
        [pages] = self._connection.execute("PRAGMA page_count").fetchone()
        self._connection.execute(f"PRAGMA max_page_count = {pages}")


class Commands(commands.CommandCase):
    def setUp(self):
        super().setUp()
        kept = store.Store(self.records)
        kept.add_job("acme", "Acme Ltd")
        kept.close()

    def sentence(self, words, records=None):
        return f"jobos: the server's records in {records or self.records} cannot be used: {words}\n"


class ACommandThatWrites(Commands):
    def test_a_full_disk_ends_it_with_one_sentence_and_status_1(self):
        document = self.out / "report.txt"
        document.write_text("word " * 5000, encoding="utf-8")
        for module, words in (
                (server_cli, ("server", "job", "add", "globex", "--name", "x" * 60_000)),
                (notes_cli, ("server", "note", "add", "acme", "--kind", "document",
                             str(document)))):
            with self.subTest(words=words[:3]), mock.patch.object(module, "Store", Full):
                self.assertEqual(self.run_command(*words), (1, "", self.sentence(FULL)))

    def test_records_that_the_account_may_not_write_end_it_so_as_well(self):
        self.addCleanup(self.records.chmod, 0o600)
        self.records.chmod(0o400)
        if os.access(self.records, os.W_OK):
            self.skipTest("this account may write a file whose mode forbids it")
        self.assertEqual(self.run_command("server", "job", "add", "globex"),
                         (1, "", self.sentence("attempt to write a readonly database")))


class ACommandThatReads(Commands):
    """`jobos setup` and `jobos hermes install` read the records beside the running server,
    and say nothing of their own where SQLite fails once they are open."""

    COMMANDS = (("job", ("hermes", "install", "acme")),
                # A name that no new job can have: whether the records hold it is read.
                ("jobs", ("setup", "--yes", "--job", "con")))

    def test_records_that_cannot_be_reached_now_end_it_with_one_sentence(self):
        for method, words in self.COMMANDS:
            failed = numbered("SQLITE_IOERR_READ", "disk I/O error")
            with self.subTest(words=words), \
                    mock.patch.object(store.Store, method, side_effect=failed):
                self.assertEqual(self.run_command(*words),
                                 (1, "", self.sentence("disk I/O error")))

    def test_the_sentence_names_the_records_of_the_home_that_was_given(self):
        other = self.home.with_name("other")
        locked = numbered("SQLITE_BUSY", "database is locked")
        with mock.patch.object(store.Store, "jobs", side_effect=locked):
            _, _, said = self.run_command("--home", str(other), "hermes", "install", "acme")
        self.assertEqual(said, self.sentence("database is locked",
                                             other / "data" / "server.db"))

    def test_a_fault_keeps_its_traceback(self):
        for method, words in self.COMMANDS:
            for error in (numbered("SQLITE_ERROR", "no such table: jobs"),
                          numbered("SQLITE_CORRUPT", "database disk image is malformed",
                                   sqlite3.DatabaseError)):
                with self.subTest(words=words, error=error), \
                        mock.patch.object(store.Store, method, side_effect=error), \
                        self.assertRaises(type(error)) as raised:
                    cli.main(list(words))
                self.assertIs(raised.exception, error)


if __name__ == "__main__":
    unittest.main()
