"""How the server starts, where it listens and how it ends (`jobos.server.run`)."""

import contextlib
import io
import json
import logging
import os
import tempfile
import threading
import unittest
from unittest import mock

from jobos import cli, paths
from jobos.server import run

MISSING_COMMA = '{\n  "keep_video_days": 30\n  "listen": "127.0.0.1:0"\n}\n'
"""A settings file as a person leaves it who added a line: the parser stops at the third
line, where the second setting begins."""


class Case(unittest.TestCase):
    """A temporary home for a server."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            self.dirs = paths.prepare(paths.dirs())
        self.settings = self.dirs.config / "server.json"

    def started(self, listen="127.0.0.1:0"):
        """What becomes of a server that is told to end as soon as it runs: 0 where it
        started and ended, and where it did not start, the error that kept it from it."""
        stop, outcome = threading.Event(), []
        stop.set()

        def serve():
            try:
                outcome.append(run.serve(self.dirs, listen=listen, stop=stop))
            except Exception as error:
                outcome.append(error)

        thread = threading.Thread(target=serve)
        thread.start()
        thread.join(60)
        self.assertFalse(thread.is_alive(), "the server neither started nor refused to")
        return outcome[0]

    def command(self, *words):
        """`jobos` with these words for this home: its exit status, what it printed and
        what it complained of. A server that it starts is told to end at once."""
        stop, outcome, serve = threading.Event(), [], run.serve
        stop.set()
        out, err = io.StringIO(), io.StringIO()

        def main():
            outcome.append(cli.main(list(words)))

        # The command sets up logging for its process, which here is the test run. It runs
        # in a thread, so that a server takes no signal of the test run for its own.
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                mock.patch.object(run, "serve", lambda dirs, listen=None: serve(
                    dirs, listen=listen, stop=stop)), \
                mock.patch.object(logging, "basicConfig"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            thread = threading.Thread(target=main)
            thread.start()
            thread.join(60)
        self.assertFalse(thread.is_alive(), "the command did not end")
        return outcome[0], out.getvalue(), err.getvalue()

    def left(self):
        """The names of what lies in the server's data and state directories."""
        return sorted(path.name for directory in (self.dirs.data, self.dirs.state)
                      for path in directory.iterdir())


class Settings(Case):
    """The settings file, as the server reads it when it starts."""

    def refused(self, content):
        """The sentence with which a server refuses to start with this settings file."""
        if isinstance(content, str):
            content = content.encode("utf-8")
        self.settings.write_bytes(content)
        error = self.started()
        self.assertIsInstance(error, ValueError, "the server started")
        said = str(error)
        self.assertTrue(said.startswith(f"the settings file {self.settings} "), said)
        self.assertTrue(said.endswith("; correct the file or remove it"), said)
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertEqual(self.left(), [], "the records were opened, or a server said to run")
        return said

    def test_a_file_that_is_not_json_keeps_the_server_from_starting(self):
        said = self.refused(MISSING_COMMA)
        self.assertIn(" is not JSON ", said)
        self.assertIn("line 3, column 3", said, "where the parser stopped")
        said = self.refused("")
        self.assertIn(" is not JSON ", said)
        self.assertIn("line 1, column 1", said)

    def test_a_file_that_is_json_and_no_object_keeps_the_server_from_starting(self):
        for content in ("[]", '[{"listen": "127.0.0.1:0"}]', '"listen"', "30", "null", "true"):
            with self.subTest(content=content):
                self.assertIn("{ and }", self.refused(content))

    def test_a_file_that_is_not_text_keeps_the_server_from_starting(self):
        """A shell that writes its output in another encoding leaves such a file."""
        said = self.refused('{"listen": "127.0.0.1:0"}'.encode("utf-16"))
        self.assertIn("UTF-8", said)

    def test_the_command_ends_with_the_sentence_as_its_one_line(self):
        for content in (MISSING_COMMA, "[]"):
            with self.subTest(content=content):
                self.settings.write_text(content, encoding="utf-8")
                code, out, err = self.command("server", "run", "--listen", "127.0.0.1:0")
                self.assertEqual((code, out), (1, ""), err)
                self.assertTrue(err.startswith(f"jobos: the settings file {self.settings} "), err)
                self.assertTrue(err.endswith("; correct the file or remove it\n"), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(self.left(), [])

    def test_without_a_file_and_with_one_that_sets_nothing_the_server_starts(self):
        self.assertEqual(self.started(), 0, "no file means no settings")
        self.assertIn("server.db", self.left(), "a server that starts opens its records")
        self.settings.write_text("{}", encoding="utf-8")
        self.assertEqual(self.started(), 0)
        self.settings.write_text(json.dumps({"keep_video_days": 30}), encoding="utf-8")
        self.assertEqual(self.started(), 0, "a file that can be read is read as before")

    def test_a_command_that_only_reads_a_setting_reads_the_file_as_before(self):
        """The commands that take `listen` or `ffmpeg` from the file do not start a server,
        and go on without what they cannot read."""
        self.settings.write_text(MISSING_COMMA, encoding="utf-8")
        self.assertEqual(run.settings(self.dirs), {})
        self.assertEqual(run.client_url(self.dirs), "http://127.0.0.1:8760")


if __name__ == "__main__":
    unittest.main()
