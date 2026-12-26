"""Where a program writes that was started without a terminal, and that the two long-running
commands write there."""

import io
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, files, logfile, paths
from jobos.client import pairing
from jobos.server import running


class Replacing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state" / "server.log"

    def test_a_missing_standard_error_is_replaced_by_the_file(self):
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            log = logfile.replace_missing(self.path)
            self.addCleanup(log.close)
            self.assertIs(sys.stderr, log)
            self.assertIs(sys.stdout, log)
            print("to the terminal")
            print("an error", file=sys.stderr)
            self.assertFalse(sys.stderr.isatty())
            # Each line is in the file as soon as it is written: nobody closes the log of a
            # program that is ended from outside.
            self.assertEqual(self.path.read_text(encoding="utf-8"),
                             "to the terminal\nan error\n")

    def test_streams_that_are_there_are_left_alone(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            self.assertIsNone(logfile.replace_missing(self.path))
            self.assertIs(sys.stdout, out)
            self.assertIs(sys.stderr, err)
        self.assertFalse(self.path.exists())
        self.assertIsNone(logfile.writer(self.path), "a program with a terminal notes nothing")

    def test_a_program_without_a_terminal_notes_its_process_beside_the_log(self):
        """So that it can be told later whether the program that runs was started without a
        terminal, as what starts it at login starts it, or by a person in one."""
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            log = logfile.replace_missing(self.path)
            self.addCleanup(log.close)
        note = self.path.with_name("server.log.pid")
        self.assertEqual(note.read_text(encoding="utf-8"), f"{os.getpid()}\n")
        self.assertEqual(logfile.writer(self.path), os.getpid())
        for content in ("", "not a number\n", "12 34\n"):
            note.write_text(content, encoding="utf-8")
            self.assertIsNone(logfile.writer(self.path), content)

    def test_a_note_that_cannot_be_written_keeps_nothing_from_running(self):
        self.path.with_name("server.log.pid").mkdir(parents=True)
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            log = logfile.replace_missing(self.path)
            self.addCleanup(log.close)
            self.assertIs(sys.stderr, log)
        self.assertIsNone(logfile.writer(self.path))
        self.assertEqual(sorted(path.name for path in self.path.parent.iterdir()),
                         ["server.log", "server.log.pid"])

    def test_a_standard_output_that_is_there_is_kept(self):
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", None):
            log = logfile.replace_missing(self.path)
            self.addCleanup(log.close)
            self.assertIs(sys.stdout, out)
            self.assertIs(sys.stderr, log)

    def test_a_log_that_cannot_be_opened_does_not_end_the_program(self):
        self.path.parent.parent.joinpath("state").write_text("a file where the directory is")
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            self.assertIsNone(logfile.replace_missing(self.path))
            self.assertIsNone(sys.stderr)

    def test_a_later_run_adds_to_the_log(self):
        self.path.parent.mkdir()
        self.path.write_text("from the last run\n", encoding="utf-8")
        with logfile.Log(self.path) as log:
            log.write("from this run\n")
        self.assertEqual(self.path.read_text(encoding="utf-8"),
                         "from the last run\nfrom this run\n")

    def test_the_log_does_not_grow_without_bound(self):
        older = self.path.with_name("server.log.1")
        line = len("line  000 of a long run\n")
        with logfile.Log(self.path, limit=1000) as log:
            for number in range(400):
                log.write(f"line  {number:03} of a long run\n")
                self.assertLess(self.path.stat().st_size, 1000 + line)
        self.assertLess(older.stat().st_size, 1000 + line)
        self.assertEqual(sorted(path.name for path in self.path.parent.iterdir()),
                         ["server.log", "server.log.1"], "one older file is kept, and no more")
        kept = older.read_text(encoding="utf-8") + self.path.read_text(encoding="utf-8")
        self.assertTrue(kept.endswith("line  399 of a long run\n"), "the newest lines stay")
        self.assertNotIn("line  000 ", kept)
        for whole in kept.splitlines():
            self.assertRegex(whole, r"^line  \d\d\d of a long run$")

    def test_a_log_that_cannot_be_put_aside_is_emptied_where_it_is(self):
        """Windows renames no file that another program has open. The bound holds all the
        same."""
        with mock.patch.object(os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(files, "PATIENCE", 1), \
                logfile.Log(self.path, limit=100) as log:
            for number in range(20):
                log.write(f"line {number:02} of the run\n")
                self.assertLess(self.path.stat().st_size, 100 + len("line 00 of the run\n"))
        self.assertEqual([path.name for path in self.path.parent.iterdir()], ["server.log"])
        self.assertTrue(self.path.read_text(encoding="utf-8").endswith("line 19 of the run\n"))

    def test_a_line_that_is_written_in_pieces_stays_in_one_file(self):
        """`print` and a traceback hand a line over in pieces. The file is put aside between
        two lines and never within one."""
        older = self.path.with_name("server.log.1")
        with logfile.Log(self.path, limit=50) as log:
            for piece in ("y" * 30, "z" * 30, "\n"):
                log.write(piece)
            self.assertFalse(older.exists(), "the limit was passed in the middle of a line")
            log.write("the next line\n")
        self.assertEqual(older.read_text(encoding="utf-8"), "y" * 30 + "z" * 30 + "\n")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "the next line\n")


class CommandsWithoutATerminal(unittest.TestCase):
    """`pythonw` on Windows gives a program no standard streams at all: `sys.stdout` and
    `sys.stderr` are None. Both long-running commands are run that way here."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(tmp.name) / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        # The commands set up logging for their process, which here is the test run.
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        for handler in handlers:
            root.removeHandler(handler)
        for name in ("stdout", "stderr"):
            patch = mock.patch.object(sys, name, None)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.take_down, root, handlers, level)

    def take_down(self, root, handlers, level):
        """Before the streams are put back: the logging a command set up, and its log file."""
        for handler in root.handlers[:]:
            root.removeHandler(handler)
        for handler in handlers:
            root.addHandler(handler)
        root.setLevel(level)
        for stream in {sys.stdout, sys.stderr}:
            if isinstance(stream, logfile.Log):
                stream.close()

    def test_server_run_writes_what_it_would_print_to_server_log(self):
        codes = []
        thread = threading.Thread(target=lambda: codes.append(
            cli.main(["server", "run", "--listen", "127.0.0.1:0"])))
        thread.start()
        self.addCleanup(thread.join, 10)
        deadline = time.monotonic() + 10
        while running.find(self.dirs) is None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIs(running.stop(self.dirs), True)
        thread.join(10)
        self.assertEqual(codes, [0])
        logged = (self.dirs.state / "server.log").read_text(encoding="utf-8")
        self.assertIn("listening on 127.0.0.1:", logged)
        self.assertIn("POST /v1/owner/stop", logged, "the requests are logged as on a terminal")
        self.assertIn("JobOS server stopped", logged)
        self.assertEqual(logfile.writer(self.dirs.state / "server.log"), os.getpid())

    def test_client_run_writes_what_it_would_print_to_client_log(self):
        from jobos.client.recorder import supervisor

        class Recorder:
            """A stand-in for the supervisor, whose run ends at once."""

            def __init__(self, cfg):
                self.stop_flag = False

            def run(self):
                return 0

        # Paired with a server that is not there, so that the run has something to log.
        pairing.save(self.dirs, pairing.Pairing(
            server="http://127.0.0.1:1", client="c_laptop", token="none",
            job={"slug": "acme", "name": "Acme Ltd"}))
        with mock.patch.object(supervisor, "Ring", Recorder), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None):
            code = cli.main(["client", "run"])
        self.assertEqual(code, 0)
        logged = (self.dirs.state / "client.log").read_text(encoding="utf-8")
        self.assertIn("The recorder runs until it is stopped", logged, "what it prints")
        self.assertIn("the server was not told that the recorder has ended", logged,
                      "what it logs")

    def test_what_keeps_the_recorder_from_starting_is_in_the_log(self):
        from jobos.client.recorder import supervisor

        (self.dirs.config / "recorder.json").write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(cli.main(["client", "run"]), supervisor.SETTINGS_REFUSED)
        self.assertIn("jobos: cannot read",
                      (self.dirs.state / "client.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
