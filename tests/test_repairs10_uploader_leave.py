"""`jobos client leave` ends the wait of the upload loop that is to deliver the last recordings.

The two computers are those of `tests/test_client_cli.py`, and the recorder beside a command that
leaves is the stand-in of `tests/test_repairs5_leave.py`. A loop that has to wait for minutes is
given such waits, and what ends one of them is held to seconds.
"""

import threading
import time
import unittest
from unittest import mock

from jobos import autostart, files
from jobos.client import pairing
from jobos.client import run as client_run
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import test_repairs5_leave as leaving
from tests import test_repairs5_unanswered as shared

T0 = shared.T0
MINUTES = 600.0
"""A wait that no test sees the end of."""

PATIENCE = 15
"""Seconds that a test gives a thread for what takes it a moment. A busy computer uses some of
them, and only a wait that nothing has ended uses them up."""

LOOK = client_run.LOOK
"""How often the loop looks for a request. Most tests have it look more often."""


def waits(*seconds):
    """Give the upload loop these waits after passes that the server did not answer."""
    return mock.patch.object(client_run, "_AWAY", seconds)


class Loops(shared.Computers):
    """The two computers, and the upload loop of the client in a thread."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(client_run, "LOOK", 0.05))
        self.request = client_run.request_file(self.client_dirs)
        self.waits = []             # the seconds of every wait, noted as it begins
        real = client_run._Loop.wait

        def wait(loop, stop, seconds):
            self.waits.append(seconds)
            return real(loop, stop, seconds)

        self.enterContext(mock.patch.object(client_run._Loop, "wait", wait))

    def a_loop_runs(self):
        """Start the loop. It waits for minutes between two passes that had nothing to send,
        and the first pass is the only one that reports to the server by itself."""
        stop = threading.Event()
        thread = threading.Thread(target=client_run.upload_until, args=(stop, self.client_dirs),
                                  kwargs={"interval": MINUTES, "report_every": 3600.0},
                                  daemon=True)
        thread.start()
        self.addCleanup(thread.join, PATIENCE)
        self.addCleanup(stop.set)

    def it_waits(self, *seconds):
        """Wait until the loop has begun the waits `seconds`, and no other."""
        self.wait_for(lambda: len(self.waits) >= len(seconds), PATIENCE,
                      f"the loop to wait {len(seconds)} times")
        self.assertEqual(self.waits, list(seconds))

    def arrived(self):
        """The names of the recordings that the server holds."""
        store = Store(server_run.store_path(self.server_dirs))
        try:
            return sorted(found["name"] for found in store.segments("acme"))
        finally:
            store.close()


class ARequest(Loops):
    """What `ask_for_a_pass` writes ends the wait of a loop that runs."""

    def lasts(self, loop, seconds, stop=None):
        """For how many seconds `loop` waits where it is to wait for `seconds`."""
        began = time.monotonic()
        loop.wait(stop or threading.Event(), seconds)
        return time.monotonic() - began

    def test_it_ends_the_wait_of_minutes_that_follows_failures(self):
        name = self.record("v", T0)
        with waits(0.0, 0.0, MINUTES), self.assertLogs("jobos.client"):
            with self.away():
                self.a_loop_runs()
                self.it_waits(0.0, 0.0, MINUTES)
            # The server answers again. The loop does not know, and asks it nothing.
            self.assertEqual(self.arrived(), [])
            client_run.ask_for_a_pass(self.client_dirs)
            self.wait_for(self.arrived, PATIENCE, "the recording to arrive")
        self.assertEqual(self.arrived(), [name])
        self.assertFalse(self.request.exists(), "the loop removes what it has taken")

    def test_it_ends_the_wait_between_two_passes_that_had_nothing_to_send(self):
        self.a_loop_runs()
        self.it_waits(MINUTES)
        name = self.record("v", T0)
        client_run.ask_for_a_pass(self.client_dirs)
        self.wait_for(self.arrived, PATIENCE, "the recording to arrive")
        self.assertEqual(self.arrived(), [name])

    def test_the_pass_tells_the_server_as_well_how_this_computer_stands(self):
        """The first report of a loop is older than the status of the recorder that starts with it,
        and the server took it for a computer without one until the next, a minute later. The
        setup opens the page before that."""
        def told():
            store = Store(server_run.store_path(self.server_dirs))
            try:
                return (store.clients()[0].status or {}).get("recorder", "no report")
            finally:
                store.close()

        self.a_loop_runs()
        self.it_waits(MINUTES)
        self.assertIsNone(told())
        files.write_json(pairing.recorder_dir(self.client_dirs) / "status.json",
                         {"video": {"state": "running"}})
        client_run.ask_for_a_pass(self.client_dirs)
        self.wait_for(told, PATIENCE, "the report")
        self.assertEqual(told(), {"video": {"state": "running"}})

    def test_the_wait_ends_about_a_second_after_it(self):
        """In real seconds, with the loop as it is: it looks once a second."""
        self.assertLessEqual(LOOK, 1.0)
        asks = threading.Timer(0.3, client_run.ask_for_a_pass, (self.client_dirs,))
        asks.start()
        self.addCleanup(asks.join)
        with mock.patch.object(client_run, "LOOK", LOOK):
            lasted = self.lasts(client_run._Loop(self.client_dirs, 15.0, 0.0), PATIENCE)
        self.assertGreater(lasted, 0.2, "nothing had asked before")
        self.assertLess(lasted, PATIENCE)

    def test_a_wait_that_nothing_ends_lasts_as_long_as_it_is_to(self):
        """Also where the loop looks more seldom than that."""
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        for look in (0.01, PATIENCE):
            with self.subTest(look=look), mock.patch.object(client_run, "LOOK", look):
                lasted = self.lasts(loop, 0.1)
                self.assertGreater(lasted, 0.09)
                self.assertLess(lasted, PATIENCE)

    def test_a_pass_that_was_asked_for_and_fails_goes_on_with_the_waits(self):
        self.record("v", T0)
        with waits(0.0, 0.0, MINUTES, MINUTES + 1, MINUTES + 2), self.away(), \
                self.assertLogs("jobos.client"):
            self.a_loop_runs()
            self.it_waits(0.0, 0.0, MINUTES)
            client_run.ask_for_a_pass(self.client_dirs)
            self.it_waits(0.0, 0.0, MINUTES, MINUTES + 1)
            client_run.ask_for_a_pass(self.client_dirs)
            self.it_waits(0.0, 0.0, MINUTES, MINUTES + 1, MINUTES + 2)

    def test_one_that_cannot_be_removed_makes_one_pass_and_not_one_after_another(self):
        remove = files.remove

        def kept(path):
            if path == self.request:
                raise PermissionError(13, "in use")
            return remove(path)

        with mock.patch.object(files, "remove", kept):
            self.a_loop_runs()
            self.it_waits(MINUTES)
            client_run.ask_for_a_pass(self.client_dirs)
            self.it_waits(MINUTES, MINUTES)
            time.sleep(0.5)                 # in which the loop looks some ten times
            self.assertTrue(self.request.exists())
            self.assertEqual(self.waits, [MINUTES, MINUTES], "one pass for one request")
            # The next request takes the place of the one that was left, and is another.
            client_run.ask_for_a_pass(self.client_dirs)
            self.it_waits(MINUTES, MINUTES, MINUTES)

    def test_one_that_was_left_behind_is_taken_once_by_the_next_loop(self):
        """As where the recorder ended before it saw the request."""
        client_run.ask_for_a_pass(self.client_dirs)
        self.a_loop_runs()
        self.wait_for(lambda: not self.request.exists(), PATIENCE, "the request to be taken")
        self.it_waits(MINUTES, MINUTES)

    def test_what_is_no_request_ends_no_wait(self):
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        read = files.read_json

        def refused(path, default=None):
            if path == self.request:
                raise PermissionError(13, "Permission denied")
            return read(path, default)

        for content in (b"", b'{"id": ', b"[1]", b"{}", b'{"id": 7}', b'{"id": NaN}'):
            with self.subTest(content):
                self.request.write_bytes(content)
                self.assertGreater(self.lasts(loop, 0.1), 0.09)
        client_run.ask_for_a_pass(self.client_dirs)
        with mock.patch.object(files, "read_json", refused):
            self.assertGreater(self.lasts(loop, 0.1), 0.09)
        self.assertTrue(self.request.exists())
        self.assertLess(self.lasts(loop, PATIENCE), PATIENCE, "it can be read now")

    def test_the_end_of_the_program_ends_the_wait_as_before(self):
        loop, stop = client_run._Loop(self.client_dirs, 15.0, 0.0), threading.Event()
        ends = threading.Timer(0.1, stop.set)
        ends.start()
        self.addCleanup(ends.join)
        self.assertLess(self.lasts(loop, PATIENCE, stop), PATIENCE)
        client_run.ask_for_a_pass(self.client_dirs)
        self.assertLess(self.lasts(loop, PATIENCE, stop), PATIENCE)
        self.assertTrue(self.request.exists(), "a loop that ends makes no pass for it")

    def test_one_that_cannot_be_written_is_done_without(self):
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "No space left")):
            client_run.ask_for_a_pass(self.client_dirs)
        self.assertFalse(self.request.exists())


class TheLeave(Loops, leaving.Leaving):
    """`jobos client leave` beside a recorder that runs, which is its status file here."""

    def setUp(self):
        super().setUp()
        self.requests = []          # for each: whether the recorder had closed its files
        ask = client_run.ask_for_a_pass

        def asks(dirs):
            self.requests.append(client_run.closed_for_a_pause(dirs))
            ask(dirs)

        self.enterContext(mock.patch.object(client_run, "ask_for_a_pass", asks))

    def a_recorder_runs_and_closes_its_files(self, once):
        """A recorder for the client. It says that it has closed its files for the pause in
        the first wait of the command at whose end `once()` is true."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.says("running")
        sleep = self.clock.sleep

        def sleeps(seconds):
            sleep(seconds)
            if once():
                self.says("no_signal")

        self.clock.sleep = sleeps

    def test_the_last_recordings_arrive_though_the_loop_waits_for_minutes(self):
        """The server is back after an absence. The recorder closes its files only after the
        pass that the leave asks for first, and nothing but the leave ends a wait here."""
        finished = self.record("v", T0)
        names = sorted([finished, self.being_recorded("v", T0 + 300),
                        self.being_recorded("a", T0 + 300)])
        self.clock.real = 0.5           # the thirty seconds of the leave are real ones
        self.a_recorder_runs_and_closes_its_files(lambda: len(self.waits) > 3)
        with waits(0.0, 0.0, MINUTES), self.assertLogs("jobos.client"):
            with self.away():
                self.a_loop_runs()
                self.it_waits(0.0, 0.0, MINUTES)
            self.assertEqual(self.leave(), [leaving.FIRST, leaving.LEFT])
        self.assertEqual(self.arrived(), names)
        self.assertIsNone(pairing.load(self.client_dirs))

    def test_it_asks_at_once_and_again_when_the_recorder_has_closed_its_files(self):
        self.being_recorded("v", T0)
        self.clock.real = 0.02
        self.a_recorder_runs_and_closes_its_files(lambda: len(self.clock.waits) > 5)
        self.leave()
        self.assertEqual(self.requests, [False, True], "and not a third time")
        self.assertTrue(self.request.exists(), "no loop runs here that would take it")

    def test_a_recorder_that_does_not_close_its_files_is_asked_once(self):
        self.being_recorded("v", T0)
        self.clock.real = 0
        self.a_recorder_runs_and_closes_its_files(lambda: False)
        self.leave()
        self.assertEqual(self.requests, [False])

    def test_nothing_is_asked_where_nothing_is_to_be_delivered(self):
        self.a_recorder_runs_and_closes_its_files(lambda: True)
        self.assertEqual(self.leave(), [leaving.LEFT])
        self.assertEqual(self.requests, [])

    def test_nothing_is_asked_where_the_leave_makes_the_pass_itself(self):
        name = self.being_recorded("v", T0)
        with self.at(self.client_home):
            self.assertFalse(autostart.runs("client"))
        self.assertEqual(self.leave(), [leaving.FIRST, leaving.LEFT])
        self.assertEqual((self.arrived(), self.requests), ([name], []))


if __name__ == "__main__":
    unittest.main()
