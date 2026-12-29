"""What a person is told of a newer JobOS: one line at the end of `jobos client status` and one in
the page's view of the computers, as long as it is true. An agent's tools are told nothing.

The view itself is driven in `tests/test_page_computers_browser.py`.
"""

import contextlib
import http.client
import io
import json
import os
import threading
import time
import unittest
from unittest import mock

from jobos import about, cli, files, newer
from jobos.hermes_plugin import tools
from jobos.server import run
from jobos.server.archive import Archive
from jobos.server.app import Service
from jobos.server.store import Store
from tests.test_newer import DAY, MAIN, NEW, NEWEST, NOON, NOW, OLD, Looking, answer, commit

LINE = "There is a newer JobOS, from 30 December. `jobos update` brings it."


class Known(Looking):
    """The computer after a look that has found a newer JobOS."""

    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)
        self.look()


class TheLine(Known):
    def test_it_names_the_day_and_the_command(self):
        self.assertEqual(newer.line(self.dirs), LINE)
        self.assertEqual(newer.day(self.dirs), "30 December")

    def test_a_day_of_one_digit_is_written_as_one(self):
        self.now += DAY
        self.github.answer = answer([commit(NEWEST, "2027-01-02T12:00:00Z")])
        self.look()
        self.assertEqual(newer.day(self.dirs), "2 January")

    @unittest.skipUnless(hasattr(time, "tzset"), "changes the time zone of this program")
    def test_the_day_is_that_of_this_computers_clock(self):
        self.addCleanup(time.tzset)
        for zone, at, day in (("XXX+8", "2026-12-30T02:00:00Z", "29 December"),
                              ("XXX-9:30", "2026-12-30T18:00:00Z", "31 December")):
            with self.subTest(zone), mock.patch.dict(os.environ, {"TZ": zone}):
                time.tzset()
                self.now += DAY
                self.github.answer = answer([commit(NEWEST, at)])
                self.look()
                self.assertEqual(newer.day(self.dirs), day)

    def nothing(self):
        self.assertIsNone(newer.line(self.dirs))
        self.assertIsNone(newer.day(self.dirs))

    def test_there_is_none_before_a_look(self):
        files.remove(self.dirs.state / "newer.json")
        self.nothing()

    def test_there_is_none_where_the_look_got_no_answer(self):
        files.remove(self.dirs.state / "newer.json")
        self.github.answer = b""
        self.look()
        self.nothing()

    def test_it_stays_where_a_later_look_got_no_answer(self):
        self.github.answer = b""
        self.now += DAY
        self.look()
        self.assertEqual(newer.line(self.dirs), LINE)

    def test_there_is_none_where_the_newest_is_installed(self):
        self.has(NEW)
        self.now += DAY
        self.look()
        self.assertTrue(newer.last(self.dirs).answered)
        self.nothing()

    def test_an_update_ends_it_at_once(self):
        """Whichever commit that has brought: what the look found was held against the JobOS before
        it, and can be older than the one that is installed now."""
        for sha in (NEW, NEWEST):
            self.has(sha)
            self.nothing()

    def test_there_is_none_once_the_person_wants_no_look(self):
        newer.want(self.dirs, False)
        self.nothing()
        files.remove(self.dirs.config / "look.json")
        self.nothing()

    def test_there_is_none_where_the_same_commit_was_installed_to_stay(self):
        """As after the way back to an older JobOS, which `jobos update` leaves where it is."""
        self.has(OLD, {**MAIN, "url": f"https://github.com/jobos-tech/jobos/archive/{OLD}.tar.gz"})
        self.nothing()

    def test_files_that_cannot_be_read_are_no_newer_jobos_and_no_fault(self):
        for name in ("last", "wanted"):
            with self.subTest(name), \
                    mock.patch.object(newer, name, side_effect=PermissionError(13, "denied")):
                self.nothing()

    def test_the_metadata_is_not_read_where_nothing_newer_is_known(self):
        """Which would take longer than all else that the status does."""
        self.has(NEW)
        self.now += DAY
        self.look()
        with mock.patch.object(about, "origin", side_effect=AssertionError("it was read")):
            self.nothing()


class InTheStatus(Known):
    def status(self, *words):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "status", *words]), 0)
        return out.getvalue()

    def test_it_is_the_last_line_and_everything_else_is_as_it_was(self):
        said = self.status()
        newer.want(self.dirs, False)
        before = self.status()
        self.assertEqual(said, f"{before}{LINE}\n")
        self.assertNotIn("newer JobOS", before)

    def test_a_program_that_reads_the_status_gets_what_it_got(self):
        said = json.loads(self.status("--json"))
        newer.want(self.dirs, False)
        self.assertEqual(said.keys(), json.loads(self.status("--json")).keys())
        self.assertNotIn("30 December", json.dumps(said))


class FromTheServer(Known):
    """The answer that the page's view of the computers is made of."""

    def ask(self, path):
        """Ask the server of this computer, which `serving` runs."""
        found = files.read_json(self.dirs.state / "server.json")
        connection = http.client.HTTPConnection("127.0.0.1", found["port"], timeout=60)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={
            "Authorization": f"Bearer {run.owner_token(self.dirs)}"})
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        return json.loads(response.read())

    @contextlib.contextmanager
    def serving(self):
        stop, ready = threading.Event(), threading.Event()
        server = threading.Thread(target=run.serve, args=(self.dirs, "127.0.0.1:0", stop, ready))
        server.start()
        try:
            self.assertTrue(ready.wait(60))
            yield
        finally:
            stop.set()
            server.join(60)

    def test_the_day_stands_beside_the_computers_while_it_is_true(self):
        with self.serving():
            self.assertEqual(self.ask("/v1/owner/clients")["newer"], "30 December")
            newer.want(self.dirs, False)
            self.assertIsNone(self.ask("/v1/owner/clients")["newer"])

    def test_a_listener_that_no_server_runs_knows_of_none(self):
        store = Store(self.dirs.data / "server.db")
        self.addCleanup(store.close)
        self.assertIsNone(Service(store, Archive(self.dirs.data), "a token").clients()["newer"])

    def test_an_agents_tool_says_nothing_of_it(self):
        with self.serving():
            store = Store(self.dirs.data / "server.db")
            self.addCleanup(store.close)
            store.add_job("acme", "Acme Ltd")
            store.pair(store.invite("acme"), "laptop", "linux")
            port = files.read_json(self.dirs.state / "server.json")["port"]
            said = tools.computers({"server": f"http://127.0.0.1:{port}", "job": "acme",
                                    "token_file": str(self.dirs.config / "owner-token")}, {})
        self.assertIn("laptop", said)
        for word in ("newer", "30 December", "jobos update"):
            self.assertNotIn(word, said)


if __name__ == "__main__":
    unittest.main()
