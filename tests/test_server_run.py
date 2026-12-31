"""How the server starts, where it listens and how it ends (`jobos.server.run`)."""

import contextlib
import copy
import http.client
import io
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import cli, paths, ring
from jobos.server import play, retention, run, running
from jobos.server.store import Store
from tests.test_about import ARCHIVE, GIT, PACKED, installed, not_installed

LIMIT = 60
"""Seconds a test waits at most for what is due at once. A server that works never takes
them; one that does not is seen by what it left undone when they are over."""

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

SLOW = """import os
import sys
import time

with open(sys.argv[-1], "wb") as made:
    made.write(b"a little of a recording")
open(os.path.join(sys.argv[1], str(os.getpid())), "w").close()
parent = os.getppid()
for _ in range(1200):
    if os.getppid() != parent:      # the test run has gone
        break
    time.sleep(0.5)
"""
"""A stand-in for an ffmpeg that is still at work: it writes a little of the file it is to
make, which is its last argument, notes in the directory that is its first that it has
begun, and then goes on for longer than any test waits."""

MISSING_COMMA = '{\n  "keep_video_days": 30\n  "listen": "127.0.0.1:0"\n}\n'
"""A settings file as a person leaves it who added a line: the parser stops at the third
line, where the second setting begins."""

MARK = b"\xef\xbb\xbf"
"""The byte order mark, as it stands in front of text in UTF-8."""

RIGHT = {
    "listen": "127.0.0.1:0", "url": "http://192.0.2.10:8760", "ffmpeg": "/opt/ffmpeg/bin/ffmpeg",
    "keep_video_days": 30, "client_delete_hours": 0, "min_free_gb": 0, "downloads_gb": 0,
    "transcribe": {"engine": "command", "model": "small", "live_model": "base", "language": "en",
                   "words": ["Acme", "Globex"], "command": ["recognizer", "--fast"],
                   "during_calls": True},
    "screen_text": {"engine": "tesseract", "program": "/opt/bin/tesseract", "language": "eng",
                    "share": 100, "back_days": 1, "keep_days": 0, "skip_jobs": ["acme"],
                    "skip_computers": ["laptop"]},
    "passes": {"*": {"every": 60}},
}
"""A settings file in which every setting has a value of its kind."""

TEXT = "text in double quotes"
TEXTS = "a list of texts in double quotes"

WRITTEN = {
    "listen": f'{TEXT}, such as "127.0.0.1:8760"',
    "url": f'{TEXT}, such as "http://192.0.2.10:8760"',
    "ffmpeg": f'{TEXT}, such as "/usr/local/bin/ffmpeg"',
    "client_delete_hours": "a whole number of hours, 0 to leave every deletion to the owner, "
                           "such as 24",
    "min_free_gb": "a whole number of gigabytes, 0 to keep no room free, such as 5",
    "downloads_gb": "a whole number of gigabytes, 0 to build no downloads, such as 10",
    "transcribe": 'an object between { and }, such as {"language": "en"}',
    "transcribe.engine": f'{TEXT}, such as "off"',
    "transcribe.model": f'{TEXT}, such as "small"',
    "transcribe.live_model": f'{TEXT}, such as "base"',
    "transcribe.language": f'{TEXT}, such as "en"',
    "transcribe.words": f'{TEXTS}, such as ["Acme", "Globex"]',
    "transcribe.command": f"{TEXTS}, the recognizer's program first and then the arguments it "
                          'always gets, such as ["recognizer", "--fast"]',
    "transcribe.during_calls": "true or false, such as false",
    "screen_text": 'an object between { and }, such as {"engine": "tesseract"}',
    "screen_text.engine": f'{TEXT}, such as "tesseract"',
    "screen_text.program": f'{TEXT}, such as "/usr/local/bin/tesseract"',
    "screen_text.language": f'{TEXT}, such as "eng"',
    "screen_text.share": "a whole number from 5 to 100, such as 25",
    "screen_text.back_days": "a whole number from 1 on, such as 7",
    "screen_text.keep_days": "a whole number from 0 on, such as 365",
    "screen_text.skip_jobs": f'{TEXTS}, such as ["acme"]',
    "screen_text.skip_computers": f'{TEXTS}, such as ["laptop"]',
    "passes": 'an object between { and }, such as {"minutes": {"every": 60}}',
    "passes.*": 'an object between { and }, such as {"every": 60}',
}
"""How each setting is written, as the sentence says it that refuses a value of another
kind."""

OTHER_KINDS = (
    ("listen", 8760, "8760"),
    ("listen", True, "true"),
    ("listen", None, "null"),
    ("listen", ["127.0.0.1:8760"], '["127.0.0.1:8760"]'),
    ("url", 5, "5"),
    ("url", {"host": "example.com"}, '{"host": "example.com"}'),
    ("ffmpeg", 5, "5"),
    ("ffmpeg", False, "false"),
    ("client_delete_hours", "24", '"24"'),
    ("client_delete_hours", 1.5, "1.5"),
    ("client_delete_hours", -1, "-1"),
    ("client_delete_hours", True, "true"),
    ("client_delete_hours", None, "null"),
    ("downloads_gb", "10", '"10"'),
    ("downloads_gb", 2.5, "2.5"),
    ("downloads_gb", -1, "-1"),
    ("downloads_gb", True, "true"),
    ("transcribe", [], "[]"),
    ("transcribe", 5, "5"),
    ("transcribe", "off", '"off"'),
    ("transcribe", True, "true"),
    ("transcribe.engine", 1, "1"),
    ("transcribe.model", 3, "3"),
    ("transcribe.live_model", 3, "3"),
    ("transcribe.language", ["en"], '["en"]'),
    ("transcribe.words", "x", '"x"'),
    ("transcribe.words", True, "true"),
    ("transcribe.words", ["Acme", 7], '["Acme", 7]'),
    ("transcribe.words", ["Acme", True], '["Acme", true]'),
    ("transcribe.command", "prog", '"prog"'),
    ("transcribe.command", [], "[]"),
    ("transcribe.command", ["recognizer", 2], '["recognizer", 2]'),
    ("transcribe.during_calls", 0, "0"),
    ("transcribe.during_calls", "false", '"false"'),
    ("transcribe.during_calls", None, "null"),
    ("screen_text", "off", '"off"'),
    ("screen_text", [], "[]"),
    ("screen_text.engine", False, "false"),
    ("screen_text.program", ["tesseract"], '["tesseract"]'),
    ("screen_text.language", 1, "1"),
    ("screen_text.share", 4, "4"),
    ("screen_text.share", 101, "101"),
    ("screen_text.share", "25", '"25"'),
    ("screen_text.share", 25.0, "25.0"),
    ("screen_text.share", True, "true"),
    ("screen_text.share", None, "null"),
    ("screen_text.back_days", 0, "0"),
    ("screen_text.back_days", 1.5, "1.5"),
    ("screen_text.back_days", True, "true"),
    ("screen_text.keep_days", -1, "-1"),
    ("screen_text.keep_days", "30", '"30"'),
    ("screen_text.keep_days", False, "false"),
    ("screen_text.skip_jobs", "acme", '"acme"'),
    ("screen_text.skip_computers", ["laptop", 7], '["laptop", 7]'),
    ("passes", ["minutes"], '["minutes"]'),
    ("passes.*", 60, "60"),
)
"""A setting, a value for it that is not of its kind, and that value as the file holds it."""


def with_one(name, value):
    """`RIGHT` with this value for one setting, and `RIGHT` without that setting."""
    wrote, without = copy.deepcopy(RIGHT), copy.deepcopy(RIGHT)
    inside, _, key = name.rpartition(".")
    (wrote[inside] if inside else wrote)[key] = value
    del (without[inside] if inside else without)[key]
    return wrote, without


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
            try:
                outcome.append(cli.main(list(words)))
            except Exception as error:      # what the command did not turn into a line
                outcome.append(error)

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


class FirstLine(Case):
    """The first line of a server's log names what runs. A server goes on with the code that
    it loaded when uv replaces the files under it, so this line and `jobos --version` tell
    whether the server that runs is the JobOS that is installed."""

    def first(self):
        """The line that a server logs once it listens."""
        with self.assertLogs(run.log, level="INFO") as logged:
            self.assertEqual(self.started(), 0)
        (line,) = [record.getMessage() for record in logged.records
                   if "listening on" in record.getMessage()]
        return line

    def test_it_names_the_commit_of_an_install_from_a_git_repository(self):
        with installed(GIT):
            self.assertRegex(self.first(), rf"^JobOS server {re.escape(jobos.__version__)} "
                                           r"\(0123456\) listening on 127\.0\.0\.1:\d+, data in ")

    def test_it_names_the_commit_that_a_packed_archive_carries(self):
        with installed(ARCHIVE, file=PACKED + "\n"):
            self.assertRegex(self.first(), rf"^JobOS server {re.escape(jobos.__version__)} "
                                           r"\(89abcde\) listening on 127\.0\.0\.1:\d+, data in ")

    def test_otherwise_it_names_the_version_of_the_package(self):
        with not_installed():
            self.assertRegex(self.first(), rf"^JobOS server {re.escape(jobos.__version__)} "
                                           r"listening on 127\.0\.0\.1:\d+, data in ")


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

    def test_a_file_with_a_byte_order_mark_in_front_is_read(self):
        """Editors and shells on Windows put the mark in front of text that they write as
        UTF-8. Such a file holds what the person wrote, and both reads give its settings."""
        wrote = {"listen": "127.0.0.1:0", "keep_video_days": 30}
        self.settings.write_bytes(MARK + json.dumps(wrote, indent=2).encode("utf-8"))
        self.assertEqual(run.checked_settings(self.dirs), wrote)
        self.assertEqual(run.settings(self.dirs), wrote)

    def test_a_server_starts_with_the_settings_of_such_a_file(self):
        self.settings.write_bytes(MARK + b'{"listen": "127.0.0.1:0"}')
        heard, listener = [], run.listener

        def noted(service, host, port):
            heard.append((host, port))
            # Whatever was read, the system chooses the port: a server of this machine may
            # listen on the one that a server without settings takes.
            return listener(service, host, 0)

        with mock.patch.object(run, "listener", noted):
            self.assertEqual(self.started(listen=None), 0)
        self.assertEqual(heard, [("127.0.0.1", 0)], "the address that the file names")

    def test_a_command_that_only_reads_a_setting_goes_on_without_a_file_that_is_not_text(self):
        """The server does not start with such a file. A command that takes one value from
        it reads it as it reads a file that is not JSON: as no settings."""
        self.settings.write_bytes('{"listen": "127.0.0.1:0"}'.encode("utf-16"))
        self.assertEqual(run.settings(self.dirs), {})
        self.assertEqual(run.client_url(self.dirs), "http://127.0.0.1:8760")

    def test_json_that_is_no_object_reads_as_no_settings_to_such_a_command(self):
        """A command that takes one value from the file asks the settings for it by its
        name, and only an object has names."""
        for content in ("[1]", '"listen"', "30", "true", '[{"listen": "127.0.0.1:0"}]'):
            with self.subTest(content=content):
                self.settings.write_text(content, encoding="utf-8")
                self.assertEqual(run.settings(self.dirs), {})
                self.assertEqual(run.client_url(self.dirs), "http://127.0.0.1:8760")

    def test_a_pairing_code_is_made_beside_a_file_that_holds_a_list(self):
        self.settings.write_text("[1]", encoding="utf-8")
        self.assertEqual(self.command("server", "job", "add", "acme")[0], 0)
        code, out, err = self.command("server", "invite", "acme")
        self.assertEqual((code, len(err.splitlines())), (0, 1), err)
        self.assertRegex(out, "\n    jobos client join http://127\\.0\\.0\\.1:8760 "
                              "[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}\n")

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


class Kinds(Case):
    """A setting whose value is not of its kind, as the server reads the file when it
    starts."""

    def setUp(self):
        super().setUp()
        # None of these servers may come to listen. One that was not refused would take the
        # address that a server without settings listens on.
        patch = mock.patch.object(run, "listener", side_effect=AssertionError(
            "the server went on to listen"))
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, wrote):
        self.settings.write_text(json.dumps(wrote), encoding="utf-8")

    def sentence(self, name, held):
        return (f"the settings file {self.settings} holds {held} as the setting {name}, which "
                f"is written as {WRITTEN[name]}; correct the file or remove the setting")

    def test_a_value_of_another_kind_is_refused_in_a_sentence_that_names_the_setting(self):
        for name, value, held in OTHER_KINDS:
            with self.subTest(name=name, value=value):
                self.write(with_one(name, value)[0])
                with self.assertRaises(ValueError) as refused:
                    run.checked_settings(self.dirs)
                self.assertEqual(str(refused.exception), self.sentence(name, held))

    def test_a_port_that_is_written_as_a_number_gets_the_address_as_it_is_written(self):
        self.write({"listen": 8760})
        with self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(str(refused.exception), (
            f"the settings file {self.settings} holds 8760 as the setting listen, which is "
            'written as text in double quotes, such as "127.0.0.1:8760"; correct the file or '
            "remove the setting"))

    def test_true_and_false_are_no_text_and_are_named_as_the_file_holds_them(self):
        for name, value, held in (("listen", True, "true"), ("ffmpeg", False, "false"),
                                  ("transcribe.words", True, "true"),
                                  ("transcribe.words", [True], "[true]")):
            with self.subTest(name=name, value=value):
                self.write(with_one(name, value)[0])
                with self.assertRaises(ValueError) as refused:
                    run.checked_settings(self.dirs)
                self.assertIn(f" holds {held} as the setting {name}, ", str(refused.exception))

    def test_of_several_such_values_the_first_setting_of_the_table_is_named(self):
        self.write({"transcribe": {"model": 3, "engine": 1}, "url": 5, "listen": 8760})
        with self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(str(refused.exception), self.sentence("listen", "8760"))
        self.write({"transcribe": {"model": 3, "engine": 1}})
        with self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(str(refused.exception), self.sentence("transcribe.engine", "1"))

    def test_a_server_does_not_start_with_such_a_value(self):
        for wrote in ({"listen": 8760}, {"url": 5}, {"ffmpeg": 5}, {"transcribe": []},
                      {"transcribe": {"words": "x"}}, {"transcribe": {"model": 3}},
                      {"transcribe": {"command": "prog"}}):
            with self.subTest(wrote=wrote):
                self.write(wrote)
                error = self.started(listen=None)
                self.assertIsInstance(error, ValueError, "the server started, or failed otherwise")
                said = str(error)
                self.assertTrue(said.startswith(f"the settings file {self.settings} holds "), said)
                self.assertTrue(said.endswith("; correct the file or remove the setting"), said)
                self.assertEqual(len(said.splitlines()), 1, said)
                self.assertEqual(self.left(), [], "the records were opened")

    def test_the_command_ends_with_the_sentence_as_its_one_line(self):
        self.write({"listen": 8760})
        code, out, err = self.command("server", "run")
        self.assertEqual((code, out, err),
                         (1, "", f"jobos: {self.sentence('listen', '8760')}\n"))
        self.assertEqual(self.left(), [])

    def test_every_setting_with_a_value_of_its_kind_is_read(self):
        for wrote in (RIGHT, {"transcribe": {}}, {"listen": "", "url": "", "ffmpeg": ""},
                      {"transcribe": {"words": [], "command": ["recognizer"]}}):
            with self.subTest(wrote=wrote):
                self.write(wrote)
                self.assertEqual(run.checked_settings(self.dirs), wrote)
                self.assertEqual(run.settings(self.dirs), wrote)

    def test_the_example_of_every_sentence_is_a_value_of_the_kind(self):
        """A person who writes what the sentence shows has a file that is read."""
        self.assertEqual(sorted(WRITTEN), sorted(run.KINDS), "a setting without a sentence")
        for name, written in WRITTEN.items():
            with self.subTest(name=name):
                wrote = with_one(name, json.loads(written.rpartition(", such as ")[2]))[0]
                self.write(wrote)
                self.assertEqual(run.checked_settings(self.dirs), wrote)

    def test_a_setting_that_is_not_there_is_not_asked_for(self):
        for name in WRITTEN:
            with self.subTest(name=name):
                without = with_one(name, None)[1]
                self.write(without)
                self.assertEqual(run.checked_settings(self.dirs), without)
                self.assertEqual(run.settings(self.dirs), without)

    def test_a_key_that_is_not_known_is_left_alone(self):
        """A newer JobOS may have written the file, with settings that this one lacks."""
        wrote = {"later": 5, "listen ": 8760, "words": "x", "listen": "127.0.0.1:0",
                 "transcribe": {"later": [1, True], "listen": 8760, "model": "small"}}
        self.write(wrote)
        self.assertEqual(run.checked_settings(self.dirs), wrote)
        self.assertEqual(run.settings(self.dirs), wrote)

    def test_the_days_of_video_keep_their_own_check_and_their_own_sentence(self):
        wrote = dict(RIGHT, keep_video_days="thirty")
        self.write(wrote)
        self.assertEqual(run.checked_settings(self.dirs), wrote)
        self.assertEqual(run.settings(self.dirs), wrote)
        error = self.started()
        self.assertIsInstance(error, ValueError)
        self.assertEqual(str(error), "the setting keep_video_days is a whole number of days, 0 "
                                     'to keep video for good, and not "thirty"')


class KindsToACommand(Case):
    """The same values, as a command reads them that takes one setting from the file and
    goes on without it."""

    def write(self, wrote):
        self.settings.write_text(json.dumps(wrote), encoding="utf-8")

    def test_a_value_of_another_kind_is_left_out_and_the_other_settings_are_kept(self):
        for name, value, _ in OTHER_KINDS:
            with self.subTest(name=name, value=value):
                wrote, without = with_one(name, value)
                self.write(wrote)
                self.assertEqual(run.settings(self.dirs), without)

    def test_several_such_values_are_all_left_out(self):
        self.write({"listen": 8760, "url": 5, "ffmpeg": "/opt/ffmpeg/bin/ffmpeg",
                    "keep_video_days": 30, "later": 5,
                    "transcribe": {"words": "x", "model": 3, "command": [], "language": "en"}})
        self.assertEqual(run.settings(self.dirs), {
            "ffmpeg": "/opt/ffmpeg/bin/ffmpeg", "keep_video_days": 30, "later": 5,
            "transcribe": {"language": "en"}})

    def test_the_files_that_kept_a_command_from_ending_well_read_as_no_settings(self):
        for wrote in ({"listen": 8760}, {"url": 5}, {"ffmpeg": 5}, {"transcribe": []},
                      {"transcribe": 5}, {"transcribe": "off"}):
            with self.subTest(wrote=wrote):
                self.write(wrote)
                self.assertEqual(run.settings(self.dirs), {})
                self.assertEqual(run.client_url(self.dirs), "http://127.0.0.1:8760")
        for wrote in ({"transcribe": {"words": "x"}}, {"transcribe": {"model": 3}},
                      {"transcribe": {"command": "prog"}}):
            with self.subTest(wrote=wrote):
                self.write(wrote)
                self.assertEqual(run.settings(self.dirs), {"transcribe": {}})

    def test_a_pairing_code_is_made_with_the_address_of_a_server_without_that_setting(self):
        self.assertEqual(self.command("server", "job", "add", "acme")[0], 0)
        for wrote, address in (({"listen": 8760}, "http://127\\.0\\.0\\.1:8760"),
                               ({"url": 5}, "http://127\\.0\\.0\\.1:8760"),
                               ({"url": 5, "listen": "192.0.2.10:9000"},
                                "http://192\\.0\\.2\\.10:9000"),
                               ({"listen": 8760, "url": "http://server.example.com/"},
                                "http://server\\.example\\.com")):
            with self.subTest(wrote=wrote):
                self.write(wrote)
                code, out, err = self.command("server", "invite", "acme")
                self.assertEqual((code, len(err.splitlines())), (0, 1), err)
                self.assertRegex(out, f"\n    jobos client join {address} "
                                      "[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}\n")


class Listening(Case):
    """The address that a server is told to listen on."""

    IPV6 = ("[::1]:8760", "[::]:8760", "::1:8760", "[2001:db8::1]:8760", "[tower]:8760")
    """Addresses whose host is an IPv6 address as it is written, in brackets or bare. The
    last is in brackets too, which nothing but such an address is written in."""

    def setUp(self):
        super().setUp()
        # None of these servers may come to listen: the address is refused before.
        patch = mock.patch.object(run, "listener", side_effect=AssertionError(
            "the server went on to listen"))
        patch.start()
        self.addCleanup(patch.stop)

    def sentence(self, listen):
        return ("the server listens on an IPv4 address or on a name, not on an IPv6 address "
                f"as in {listen!r}; a proxy in front of it can serve IPv6")

    def test_an_ipv6_address_is_refused_where_it_is_read(self):
        for listen in self.IPV6:
            with self.subTest(listen=listen):
                with self.assertRaises(ValueError) as caught:
                    run.parse_listen(listen)
                self.assertEqual(str(caught.exception), self.sentence(listen))

    def test_a_name_and_an_ipv4_address_are_read_as_before(self):
        for listen, read in (("127.0.0.1:8760", ("127.0.0.1", 8760)),
                             ("192.0.2.10:9000", ("192.0.2.10", 9000)),
                             ("0.0.0.0:0", ("0.0.0.0", 0)), ("tower:8760", ("tower", 8760)),
                             ("server.example.com:65535", ("server.example.com", 65535))):
            self.assertEqual(run.parse_listen(listen), read)
        for listen in ("8760", "tower:", ":8760", "tower:port", "tower:70000"):
            with self.subTest(listen=listen):
                with self.assertRaises(ValueError) as caught:
                    run.parse_listen(listen)
                self.assertEqual(str(caught.exception),
                                 f"an address to listen on is HOST:PORT, not {listen!r}")

    def test_an_address_with_http_in_front_gets_a_sentence_of_its_own(self):
        """An address as a browser takes it has a colon in its host, and is no IPv6 address
        for that."""
        for listen, front in (("http://tower:8760", "http://"),
                              ("https://server.example.com:443", "https://"),
                              ("http://127.0.0.1:8760/", "http://"), ("http://tower", "http://"),
                              ("http://[::1]:8760", "http://")):
            with self.subTest(listen=listen):
                with self.assertRaises(ValueError) as caught:
                    run.parse_listen(listen)
                self.assertEqual(str(caught.exception),
                                 f"an address to listen on is HOST:PORT, without {front} in "
                                 f"front, not {listen!r}")
        code, out, err = self.command("server", "run", "--listen", "http://tower:8760")
        self.assertEqual((code, out, err), (
            1, "", "jobos: an address to listen on is HOST:PORT, without http:// in front, not "
                   "'http://tower:8760'\n"))
        self.assertEqual(self.left(), [])

    def test_a_port_is_written_in_the_digits_0_to_9(self):
        """A superscript two is a digit where the port is looked at and none where it is
        read as a number, and the digits of another script are digits in both places."""
        for listen in ("127.0.0.1:²", "tower:8760²", "127.0.0.1:８７６０"):
            with self.subTest(listen=listen):
                sentence = f"an address to listen on is HOST:PORT, not {listen!r}"
                with self.assertRaises(ValueError) as caught:
                    run.parse_listen(listen)
                self.assertEqual(str(caught.exception), sentence)
                code, out, err = self.command("server", "run", "--listen", listen)
                self.assertEqual((code, out, err), (1, "", f"jobos: {sentence}\n"))
                self.assertEqual(self.left(), [])

    def test_a_server_does_not_start_on_an_ipv6_address(self):
        for listen in self.IPV6:
            with self.subTest(listen=listen):
                error = self.started(listen)
                self.assertIsInstance(error, ValueError)
                self.assertEqual(str(error), self.sentence(listen))
                self.assertEqual(self.left(), [], "the records were opened")

    def test_nor_on_one_that_its_settings_name(self):
        self.settings.write_text(json.dumps({"listen": "[::1]:8760"}), encoding="utf-8")
        error = self.started(listen=None)
        self.assertIsInstance(error, ValueError)
        self.assertEqual(str(error), self.sentence("[::1]:8760"))
        self.assertEqual(self.left(), [])
        # The address that a client is given is worked out from the same setting.
        with self.assertRaises(ValueError) as caught:
            run.client_url(self.dirs)
        self.assertEqual(str(caught.exception), self.sentence("[::1]:8760"))

    def test_the_command_ends_with_the_sentence_as_its_one_line(self):
        for listen in self.IPV6:
            with self.subTest(listen=listen):
                code, out, err = self.command("server", "run", "--listen", listen)
                self.assertEqual((code, out, err), (1, "", f"jobos: {self.sentence(listen)}\n"))
                self.assertEqual(self.left(), [])

    def test_a_client_is_given_the_computers_name_for_a_server_on_every_address(self):
        with mock.patch.object(run.socket, "gethostname", return_value="tower"):
            self.assertEqual(run.client_url(self.dirs, "0.0.0.0:9000"), "http://tower:9000")
        self.assertEqual(run.client_url(self.dirs, "192.0.2.10:9000"), "http://192.0.2.10:9000")
        self.assertEqual(run.client_url(self.dirs, "tower:9000"), "http://tower:9000")


class Failing(threading.Event):
    """The event that ends a server, on which the server's own waiting fails once. The two
    passes wait on the same event in threads of their own, and theirs does not fail."""

    def __init__(self):
        super().__init__()
        self.server = None      # the thread in which the waiting fails
        self.failed = False

    def wait(self, timeout=None):
        if threading.current_thread() is self.server and not self.failed:
            self.failed = True
            raise RuntimeError("the waiting failed")
        return super().wait(timeout)


class Ending(Case):
    """What a server does as it ends, by `stop` or by an error."""

    def test_a_server_that_ends_by_an_error_has_told_its_passes_to_end(self):
        """Nobody set `stop`: the server's waiting failed. The pass that finds meetings
        runs until `stop` is set and the server waits for it, so a server that did not
        set it would never end."""
        self.settings.write_text(json.dumps({"keep_video_days": 30}), encoding="utf-8")
        before = set(threading.enumerate())
        stop, ready, outcome = Failing(), threading.Event(), []

        def serve():
            try:
                outcome.append(run.serve(self.dirs, listen="127.0.0.1:0", stop=stop,
                                         ready=ready))
            except RuntimeError as error:
                outcome.append(error)

        stop.server = threading.Thread(target=serve)
        stop.server.start()
        self.addCleanup(stop.server.join, LIMIT)
        self.addCleanup(stop.set)       # for a server that did not set it itself
        stop.server.join(LIMIT)
        self.assertTrue(ready.is_set() and stop.failed, "the server did not come to wait")
        self.assertTrue(stop.is_set(), "the server did not tell its passes to end")
        self.assertFalse(stop.server.is_alive())
        self.assertEqual([str(found) for found in outcome], ["the waiting failed"],
                         "the error is the caller's to see")
        self.assertEqual([thread.name for thread in set(threading.enumerate()) - before
                          if thread.name in ("keep", "jobos-meetings")], [],
                         "a pass outlived the server")
        self.assertEqual(self.left(), ["server.db"], "it still says that a server runs")

    def test_the_keeping_pass_has_ended_before_the_records_are_closed(self):
        """A pass that is still deleting uses the records. The stand-in for the pass goes
        on, once it has seen `stop`, until the server either waits for it or has closed
        the records without waiting, and then uses the records as a pass does."""
        reached, order, passes = threading.Event(), [], []

        class Records(Store):
            def close(self):
                super().close()
                order.append("the records were closed")
                reached.set()

        class Pass(threading.Thread):
            def join(self, timeout=None):
                reached.set()
                super().join(timeout)

        def start(store, archive, days, stop):
            def keep():
                stop.wait(LIMIT)
                reached.wait(LIMIT)
                try:
                    store.jobs()
                    order.append("the pass used the records")
                except sqlite3.Error:
                    order.append("the pass found the records closed")

            passes.append(Pass(target=keep, name="keep", daemon=True))
            passes[0].start()
            return passes[0]

        with mock.patch.object(run, "Store", Records), \
                mock.patch.object(retention, "start", start):
            self.assertEqual(self.started(), 0)
        passes[0].join(LIMIT)
        self.assertEqual(order, ["the pass used the records", "the records were closed"])


class Playing(Case):
    """A server that ends while it makes a recording playable."""

    def setUp(self):
        super().setUp()
        self.work, self.began = self.dirs.state / "play", Path(self.home) / "began"
        self.began.mkdir()
        script = Path(self.home) / "slow.py"
        script.write_text(SLOW, encoding="utf-8")
        records = Store(run.store_path(self.dirs))
        records.add_job("acme")
        client, _ = records.pair(records.invite("acme"), "laptop", "linux")
        records.record_segment(client.id, "acme", ring.segment_name("v", T0), "v", T0, 100,
                               "0" * 64)
        records.close()
        self.started, self.threads, self.stop = [], [], threading.Event()
        self.server, self.go = None, threading.Event()
        start, remove = subprocess.Popen, play.remove

        def started(*arguments, **more):
            self.started.append(start(*arguments, **more))
            return self.started[-1]

        def removed(path):
            if threading.current_thread() is not self.server:
                self.go.wait(LIMIT)
            remove(path)

        for patch in (
                mock.patch.object(play, "command", lambda ffmpeg, picture, sounds, target: [
                    sys.executable, str(script), str(self.began), str(target)]),
                mock.patch.object(play.subprocess, "Popen", started),
                # A server that ends abandons the thread of a request. In a test that
                # thread lives on, so it is kept from ending the program itself and is
                # held where it would remove the file itself.
                mock.patch.object(play, "POLL", 600),
                mock.patch.object(play, "remove", removed)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.over)

    def over(self):
        """End what a test left: the server, the stand-ins, and then the threads."""
        self.stop.set()
        self.go.set()
        for process in self.started:
            if process.poll() is None:
                process.kill()
            process.wait(LIMIT)
        for thread in self.threads:
            thread.join(LIMIT)

    def test_a_server_that_ends_leaves_neither_the_program_nor_its_file(self):
        ready, answers = threading.Event(), []
        server = self.server = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": self.stop, "ready": ready})
        self.threads.append(server)
        server.start()
        self.assertTrue(ready.wait(LIMIT))
        port = json.loads((self.dirs.state / "server.json").read_text())["port"]

        def ask():
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=LIMIT)
            try:
                connection.request("GET", f"/v1/owner/jobs/acme/play?at={T0 + 1}", headers={
                    "Authorization": f"Bearer {run.owner_token(self.dirs)}"})
                answers.append(connection.getresponse().status)
            except (OSError, http.client.HTTPException) as error:
                answers.append(error)
            finally:
                connection.close()

        asker = threading.Thread(target=ask)
        self.threads.append(asker)
        asker.start()
        deadline = time.monotonic() + LIMIT
        while not list(self.began.iterdir()) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(list(self.began.iterdir())), 1, "the stand-in did not begin")
        pid = self.started[0].pid
        self.assertTrue(running.alive(pid))
        self.assertEqual([path.name[:11] for path in self.work.iterdir()], ["jobos-play-"])
        self.stop.set()
        server.join(LIMIT)
        self.assertFalse(server.is_alive())
        self.assertFalse(running.alive(pid), "the program outlives the server")
        self.assertEqual([path.name for path in self.work.iterdir()], [],
                         "the file that it was making outlives the server")
        self.go.set()
        asker.join(LIMIT)
        self.assertEqual(len(answers), 1, "the request did not end")
        self.assertIsInstance(answers[0], (ConnectionError, http.client.HTTPException),
                              "the request was answered")
        self.assertEqual(len(self.started), 1, "the file was made again")


if __name__ == "__main__":
    unittest.main()
