"""The time zone of the computer changes while a program of JobOS runs, and the times that it names
from then on are those of the new one.

The icon's passes and those of the recorder are tried beside the other things that they do
(`test_icon_process.py`, `test_recorder_supervisor.py`)."""

import ctypes
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import mcp, paths, zone
from jobos.client import run as client_run
from jobos.server import clock
from jobos.server import run as server_run
from tests.zone_case import AFTER, BEFORE, MOMENT, journey, shown

PATIENCE = 60


class Asking(unittest.TestCase):
    def test_a_program_that_runs_goes_by_the_new_zone_once_it_has_asked(self):
        with journey() as travels:
            self.assertEqual(shown(), BEFORE)
            travels()
            zone.read_anew()
            self.assertEqual(shown(), AFTER)

    def test_where_python_has_no_function_for_it_its_c_library_is_asked(self):
        """As on Windows, whose library is named here and is not at hand elsewhere."""
        library = mock.Mock(spec_set=["_tzset"])
        with mock.patch.object(zone, "time", SimpleNamespace()), \
                mock.patch.object(ctypes, "PyDLL", return_value=library) as named:
            zone.read_anew()
        named.assert_called_once_with("ucrtbase")
        library._tzset.assert_called_once_with()


class Running(unittest.TestCase):
    """What runs for days, each for a moment."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = paths.prepare(paths._under(Path(tmp.name)))

    def test_each_pass_of_the_upload_loop_asks_first(self):
        seen, stop = [], threading.Event()

        def step(loop):
            seen.append(shown())
            travels()
            if len(seen) == 2:
                stop.set()
            return 0.0

        with journey() as travels, mock.patch.object(client_run._Loop, "step", step):
            client_run.upload_until(stop, self.dirs)
        self.assertEqual(seen, [BEFORE, AFTER])

    def test_a_server_asks_as_long_as_it_runs(self):
        stop, ready = threading.Event(), threading.Event()
        server = threading.Thread(target=server_run.serve, args=(self.dirs, "127.0.0.1:0"),
                                  kwargs={"stop": stop, "ready": ready})
        with journey() as travels:
            server.start()
            try:
                self.assertTrue(ready.wait(PATIENCE), "the server did not start")
                self.assertEqual(shown(), BEFORE)
                travels()
                until = time.monotonic() + PATIENCE
                while shown() != AFTER and time.monotonic() < until:
                    time.sleep(0.05)
                self.assertEqual(shown(), AFTER)
            finally:
                stop.set()
                server.join(PATIENCE)
        self.assertFalse(server.is_alive())

    def test_a_clock_that_is_made_for_an_answer_goes_by_the_zone_of_that_moment(self):
        """Of a job without a zone, and of one whose zone nobody here knows."""
        for name in (None, "Nowhere/Village"):
            with self.subTest(name), journey() as travels:
                travels()
                by = clock.by_zone("acme", name)
                self.assertEqual(by.written(MOMENT, "%Y-%m-%d %H:%M"), AFTER)

    def test_each_question_of_an_agent_is_answered_by_the_zone_of_that_moment(self):
        with journey() as travels:
            travels()
            answer = mcp._reply("acme", b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}')
            self.assertEqual(shown(), AFTER)
        self.assertEqual(answer["id"], 1)


if __name__ == "__main__":
    unittest.main()
