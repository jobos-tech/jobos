"""`jobos server` on records that SQLite refuses or fails on, and what its timeline says
of pictures that the server has deleted."""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import cli as server_cli
from jobos.server import retention, run
from jobos.server.archive import Archive
from jobos.server.store import Store


class CommandCase(unittest.TestCase):
    """The commands of `jobos server`, run in this process on records in a temporary
    place."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.out = Path(tmp.name) / "out"
        self.out.mkdir()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.records = run.store_path(paths.prepare(paths.dirs()))

    def run_command(self, *words):
        """The exit status of `jobos` with these words, what it printed and what it
        complained of. A command that ends with an exception fails the test."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.out), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(words))
            except Exception as error:
                self.fail(f"jobos {' '.join(words)} ended with {error!r}")
        return code, out.getvalue(), err.getvalue()


class RecordsThatFail(CommandCase):
    def test_records_that_are_no_database_end_a_command_with_one_line(self):
        written = bytes(range(100))
        self.records.write_bytes(written)
        raw = sqlite3.connect(self.records)
        try:
            with self.assertRaises(sqlite3.DatabaseError) as plain:
                raw.execute("PRAGMA journal_mode = WAL")
        finally:
            raw.close()
        for words in (("server", "job", "list"), ("server", "job", "add", "acme"),
                      ("server", "timeline", "acme"), ("server", "meetings", "acme")):
            with self.subTest(words=words):
                code, out, err = self.run_command(*words)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"jobos: the server's records in {self.records} "
                                      f"cannot be used: {plain.exception}\n")
                self.assertNotIn("Traceback", err)
        self.assertEqual(self.records.read_bytes(), written)

    def test_a_failure_of_sqlite_in_the_middle_of_a_command_is_the_same_one_line(self):
        self.assertEqual(self.run_command("server", "job", "add", "acme")[0], 0)
        full = sqlite3.OperationalError("database or disk is full")
        closed = []

        class Records(Store):
            def jobs(self):
                raise full

            def add_job(self, slug, name=None):
                raise full

            def close(self):
                closed.append(self)
                super().close()

        with mock.patch.object(server_cli, "Store", Records):
            for words in (("server", "job", "list"), ("server", "job", "add", "globex")):
                with self.subTest(words=words):
                    code, out, err = self.run_command(*words)
                    self.assertEqual((code, out), (1, ""))
                    self.assertEqual(err, f"jobos: the server's records in {self.records} "
                                          "cannot be used: database or disk is full\n")
        self.assertEqual(len(closed), 2, "each command closed the records it had opened")


class DeletedPictures(CommandCase):
    """`jobos server timeline` on stretches whose pictures the keeping pass has deleted."""

    T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

    def setUp(self):
        super().setUp()
        self.store = Store(self.records)
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def index(self, track, start, size):
        self.store.record_segment(self.client.id, "acme", ring.segment_name(track, start),
                                  track, start, size, "0" * 64)

    def test_the_timeline_says_which_stretches_have_lost_pictures(self):
        # Three stretches an hour apart. The pass deletes the oldest pictures first.
        oldest, middle, newest = self.T0, self.T0 + 3600, self.T0 + 7200
        for start in (oldest, oldest + 300):
            self.index("v", start, 1_500_000)
            self.index("a", start, 40_000)
        for start in (middle, middle + 300, middle + 600, newest, newest + 300):
            self.index("v", start, 1_250_000)
        # Video is kept for a day, and the limit lies in the second period of `middle`.
        retention.prune(self.store, Archive(paths.dirs().data), 1, middle + 300 + 86400)

        code, out, err = self.run_command("server", "timeline", "acme")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(len(lines), 3, out)
        self.assertTrue(lines[0].endswith("  picture no longer kept, 0.1 MB sound"), lines[0])
        self.assertNotIn("MB picture", lines[0])
        self.assertTrue(lines[1].endswith("  2.5 MB picture (older pictures no longer kept), "
                                          "0.0 MB sound"), lines[1])
        self.assertTrue(lines[2].endswith("  2.5 MB picture, 0.0 MB sound"), lines[2])
        self.assertNotIn("no longer kept", lines[2])
        for line in lines:
            self.assertIn("  laptop  ", line)

        code, out, err = self.run_command("server", "timeline", "acme", "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([(found["start"], found["video_bytes"], found.get("video_deleted"),
                           found["audio_bytes"]) for found in json.loads(out)],
                         [(oldest, 0, 3_000_000, 80_000), (middle, 2_500_000, 1_250_000, 0),
                          (newest, 2_500_000, 0, 0)])

    def test_a_stretch_of_sound_alone_has_lost_no_picture(self):
        """One that has been here for longer than a picture can be on its way."""
        with mock.patch.object(self.store, "clock", lambda: self.T0 + 300):
            self.index("a", self.T0, 40_000)
        retention.prune(self.store, Archive(paths.dirs().data), 1, self.T0 + 9 * 86400)
        code, out, _ = self.run_command("server", "timeline", "acme")
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith("  0.0 MB picture, 0.0 MB sound\n"), out)


if __name__ == "__main__":
    unittest.main()
