"""What a full disk makes of a client's report (`POST /v1/status`).

A client goes on reporting while the disk is full. Its report is answered as a recording that
cannot be stored is, and costs the server's log one line beside the one that every request has.

SQLite is what fails here, and no stand-in for it: it is told that its file may grow no more,
and then refuses to write with the error, the number and the words that a full volume gives it.
"""

import errno
import http.client
import logging
import sqlite3
import unittest
from unittest import mock

from jobos.client.api import Api, Refused
from tests import test_server_app as listener

SMALL, LARGE = {"paused": False}, {"recorder": "x" * 60_000}
"""A report that fits where the last one was, and one for which the records need room."""

FULL = "database or disk is full"


class Reports(listener.ListenerCase):
    def setUp(self):
        super().setUp()
        self.client, self.token = self.paired()

    def records(self, setting):
        """Ask the server's own connection to its records for a setting of SQLite's."""
        return self.store._connection.execute(f"PRAGMA {setting}").fetchone()

    def fill(self):
        """Have the records take no further page until the disk has room again."""
        [pages] = self.records("page_count")
        self.records(f"max_page_count = {pages}")
        self.addCleanup(self.make_room)

    def make_room(self):
        self.records("max_page_count = 1000000")

    def report(self, body, connection=None):
        return self.ask("POST", "/v1/status", body, token=self.token, connection=connection)

    def logged(self, action):
        """What `action` gives, and what the server's log got meanwhile: of each entry its
        level, its line and whether a traceback goes with it. The last is the line that every
        request has, with the status of its answer."""
        with self.assertLogs("jobos.server", "INFO") as logs:
            given = action()
        *entries, (level, line, traceback) = [
            (record.levelno, record.getMessage(), record.exc_info is not None)
            for record in logs.records]
        self.assertEqual((level, traceback), (logging.INFO, False))
        self.assertRegex(line, r'"P(OS|U)T /v1/[^ ]+ HTTP/1\.1" \d+ -$')
        return given, entries


class AFullDisk(Reports):
    def test_a_report_is_answered_as_a_recording_that_cannot_be_stored(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(self.archive, "append", side_effect=full):
            recording, [(_, _, traceback)] = self.logged(
                lambda: self.put(self.token, b"a recording", first=0))
        self.assertEqual((recording[0], recording[1]["error"], traceback),
                         (507, "storage", False))
        self.fill()
        report, _ = self.logged(lambda: self.report(LARGE))
        self.assertEqual(report, recording)

    def test_the_log_gets_one_line_and_no_traceback(self):
        self.fill()
        for _ in range(2):
            _, logged = self.logged(lambda: self.report(LARGE))
            self.assertEqual(logged, [
                (logging.ERROR, f"POST /v1/status failed: {FULL}", False)])

    def test_the_report_before_it_stays_and_the_next_is_kept_once_there_is_room(self):
        self.assertEqual(self.report(SMALL)[0], 200)
        self.fill()
        # On one connection, which the refusal leaves in order for the next request.
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        self.logged(lambda: self.report(LARGE, connection))
        self.assertEqual(self.store.client(self.client).status, SMALL)
        self.make_room()
        status, answer = self.report(LARGE, connection)
        self.assertEqual((status, answer["ok"]), (200, True))
        self.assertEqual(self.store.client(self.client).status, LARGE)

    def test_the_client_of_jobos_reads_a_refusal_to_try_again_after(self):
        """Its loop waits and tries again after every refusal but those that end a pairing."""
        self.fill()
        api = Api(f"http://{self.host}:{self.port}", self.token)
        self.addCleanup(api.close)
        with self.assertLogs("jobos.server"), self.assertRaises(Refused) as refused:
            api.status(LARGE)
        self.assertEqual((refused.exception.status, refused.exception.error),
                         (507, "storage"))

    def test_records_that_cannot_be_written_for_another_reason_are_said_in_the_same_way(self):
        self.records("query_only = 1")
        self.addCleanup(self.records, "query_only = 0")
        (status, answer), logged = self.logged(lambda: self.report(SMALL))
        self.assertEqual((status, answer["error"]), (507, "storage"))
        self.assertEqual(logged, [(logging.ERROR, "POST /v1/status failed: attempt to write a "
                                                  "readonly database", False)])


class AFault(Reports):
    def test_what_is_no_refusal_of_the_system_keeps_its_traceback(self):
        """Damaged records are the owner's to know of, and a fault of the program is ours."""
        for error in (sqlite3.DatabaseError("database disk image is malformed"),
                      sqlite3.ProgrammingError("a fault"), KeyError("a fault")):
            with self.subTest(error=error), \
                    mock.patch.object(self.store, "report", side_effect=error):
                (status, answer), logged = self.logged(lambda: self.report(SMALL))
                self.assertEqual((status, answer["error"]), (500, "server"))
                self.assertEqual(logged, [(logging.ERROR, "POST /v1/status failed", True)])


if __name__ == "__main__":
    unittest.main()
