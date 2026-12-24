import logging
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import retention
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
DAY = 24 * 3600
NOW = T0 + 30 * DAY + 100
"""With video kept for 30 days, the limit lies 100 seconds into the period that begins at T0."""


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


class RetentionCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = Clock()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root)
        self.store.add_job("acme")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def segment(self, track, start, size=1000):
        """A segment in the archive and in the records, as a delivery leaves it."""
        name = ring.segment_name(track, start)
        path = self.archive.path("acme", self.client.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(size))
        self.store.record_segment(self.client.id, "acme", name, track, start, size, "0" * 64)
        return path

    def pruned_at(self, path):
        return self.store.segment(self.client.id, path.name)["pruned_at"]

    def prune(self, days=30, **more):
        try:
            return retention.prune(self.store, self.archive, days, self.clock(), **more)
        except Exception as error:
            self.fail(f"the pass ended with {error!r}")


class Passes(RetentionCase):
    def test_pictures_whose_period_ended_before_the_limit_are_deleted_and_noted(self):
        old = self.segment("v", T0 - ring.PERIOD)        # its period ended 100 s before the limit
        at_the_limit = self.segment("v", T0)             # its period holds the limit
        within = self.segment("v", T0 + 50)              # began before the limit, in that period
        young = self.segment("v", T0 + 20 * DAY)
        self.assertEqual(self.prune(), (1, 1000))
        self.assertFalse(old.exists())
        self.assertEqual(self.pruned_at(old), NOW)
        for kept in (at_the_limit, within, young):
            self.assertTrue(kept.exists(), kept.name)
            self.assertIsNone(self.pruned_at(kept), kept.name)
        # One period later the limit has passed that period too.
        self.clock.now += ring.PERIOD
        self.assertEqual(self.prune(), (2, 2000))
        self.assertEqual([at_the_limit.exists(), within.exists(), young.exists()],
                         [False, False, True])
        self.assertEqual(self.pruned_at(old), NOW, "what was deleted is not looked at again")
        self.assertEqual(self.prune(), (0, 0))

    def test_sound_is_never_deleted(self):
        picture = self.segment("v", T0 - 10 * DAY)
        sound = self.segment("a", T0 - 10 * DAY, size=30)
        self.assertEqual(self.prune(), (1, 1000))
        self.assertFalse(picture.exists())
        self.assertEqual(sound.read_bytes(), bytes(30))
        self.assertIsNone(self.pruned_at(sound))
        self.assertTrue(sound.parent.is_dir(), "the day still has its sound")

    def test_a_day_that_lost_its_last_file_loses_its_directory(self):
        picture = self.segment("v", T0 - 10 * DAY)
        self.prune()
        self.assertFalse(picture.parent.exists())
        self.assertTrue(picture.parent.parent.is_dir(), "the computer's directory stays")

    def test_nothing_is_deleted_that_the_records_do_not_name(self):
        picture = self.segment("v", T0 - 10 * DAY)
        unknown = picture.with_name(ring.segment_name("v", T0 - 10 * DAY + ring.PERIOD))
        unknown.write_bytes(b"a file that no row names")
        other = picture.with_name("notes.txt")
        other.write_bytes(b"something else")
        self.assertEqual(self.prune(), (1, 1000))
        self.assertEqual(sorted(found.name for found in picture.parent.iterdir()),
                         sorted([unknown.name, other.name]))

    def test_no_days_means_that_video_is_kept_for_good(self):
        picture = self.segment("v", T0 - 400 * DAY)
        self.assertEqual(self.prune(days=0), (0, 0))
        self.assertTrue(picture.exists())
        self.assertIsNone(self.pruned_at(picture))

    def test_a_file_that_cannot_be_deleted_or_is_gone_does_not_end_the_pass(self):
        gone = self.segment("v", T0 - 10 * DAY)
        in_use = self.segment("v", T0 - 9 * DAY)
        last = self.segment("v", T0 - 8 * DAY, size=500)
        gone.unlink()
        real = self.archive.remove

        def remove(job, client, name):
            if name == in_use.name:
                raise PermissionError(13, "the file is in use")
            return real(job, client, name)

        with mock.patch.object(self.archive, "remove", remove), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.prune(), (1, 500), "one file was deleted by this pass")
        self.assertIn(in_use.name, "\n".join(logged.output))
        self.assertFalse(last.exists())
        self.assertEqual(self.pruned_at(gone), NOW, "a file that is gone is no longer kept")
        self.assertIsNone(self.pruned_at(in_use), "it is kept until it could be deleted")
        self.assertTrue(in_use.exists())
        self.clock.now += 3600
        self.assertEqual(self.prune(), (1, 1000), "which the next pass tries again")
        self.assertEqual(self.pruned_at(in_use), NOW + 3600)

    def test_a_row_that_the_archive_cannot_name_does_not_end_the_pass(self):
        """Every pass begins with the oldest rows. A pass that ended at such a row would end
        there each time, and nothing newer would ever be deleted."""
        odd = "v-2026\n0304T101500.mkv"     # no name of a segment, and two lines in print
        self.store.record_segment(self.client.id, "acme", odd, "v", T0 - 11 * DAY, 700,
                                  "0" * 64)
        second = self.segment("v", T0 - 10 * DAY)
        third = self.segment("v", T0 - 9 * DAY, size=500)
        self.assertEqual([found["name"] for found in self.store.kept(ring.VIDEO, T0)],
                         [odd, second.name, third.name], "the pass meets the odd row first")
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.prune(), (2, 1500), "the two that the archive can name")
        self.assertEqual((second.exists(), third.exists()), (False, False))
        self.assertEqual((self.pruned_at(second), self.pruned_at(third)), (NOW, NOW))
        self.assertIsNone(self.store.segment(self.client.id, odd)["pruned_at"],
                          "nothing was deleted, so the row is not marked")
        self.assertEqual(len(logged.records), 1, logged.output)
        said = logged.records[0].getMessage()
        self.assertEqual(len(said.splitlines()), 1, said)
        for part in (repr(odd), self.client.id, "acme", "not a segment name"):
            self.assertIn(part, said)

    def test_the_records_are_free_while_a_file_is_deleted(self):
        self.segment("v", T0 - 10 * DAY)
        real, free = self.archive.remove, []

        def remove(job, client, name):
            # Another request's thread asks the records while this file is being deleted.
            asking = threading.Thread(target=self.store.jobs, daemon=True)
            asking.start()
            asking.join(5)
            free.append(not asking.is_alive())
            return real(job, client, name)

        with mock.patch.object(self.archive, "remove", remove):
            self.prune()
        self.assertEqual(free, [True])

    def test_a_segment_delivered_again_while_its_file_was_deleted_stays_in_force(self):
        picture = self.segment("v", T0 - 10 * DAY)
        [found] = self.store.kept(ring.VIDEO, T0)
        self.clock.now += 1
        self.segment("v", T0 - 10 * DAY, size=2000)       # delivered again in the meantime
        self.store.mark_pruned(found)
        self.assertIsNone(self.pruned_at(picture))
        [found] = self.store.kept(ring.VIDEO, T0)
        self.store.mark_pruned(found)
        self.assertEqual(self.pruned_at(picture), NOW + 1)
        self.assertEqual(self.store.kept(ring.VIDEO, T0), [])

    def test_a_pass_says_once_what_it_deleted_and_nothing_when_it_deleted_nothing(self):
        self.segment("v", T0 - 10 * DAY, size=1500)
        self.segment("v", T0 - 9 * DAY, size=500)
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.prune()
        self.assertEqual(len(logged.output), 1, logged.output)
        self.assertRegex(logged.output[0], r"\b2 picture segments\b.*\b30 days\b.*\b2000 bytes\b")
        with self.assertNoLogs("jobos.server", "INFO"):
            self.prune()

    def test_a_pass_stops_deleting_when_the_server_stops(self):
        first = self.segment("v", T0 - 10 * DAY)
        second = self.segment("v", T0 - 9 * DAY)
        stop = threading.Event()
        real = self.archive.remove

        def remove(job, client, name):
            stop.set()                    # the server is told to end during the first file
            return real(job, client, name)

        with mock.patch.object(self.archive, "remove", remove):
            self.assertEqual(self.prune(stop=stop), (1, 1000))
        self.assertEqual((first.exists(), second.exists()), (False, True))
        self.assertIsNone(self.pruned_at(second))


class Settings(unittest.TestCase):
    def test_the_days_are_a_whole_number_and_none_keeps_video_for_good(self):
        self.assertEqual(retention.keep_days({}), 0)
        self.assertEqual(retention.keep_days({"listen": "127.0.0.1:8760"}), 0)
        self.assertEqual(retention.keep_days({"keep_video_days": 0}), 0)
        self.assertEqual(retention.keep_days({"keep_video_days": 30, "listen": "x"}), 30)
        # A value that is there and is no whole number of days is never passed over and
        # never rounded: the answer names the setting, what it takes and what it holds.
        for wrong, written in (("30", '"30"'), (1.5, "1.5"), (30.0, "30.0"), (-1, "-1"),
                               (True, "true"), ([30], "[30]"), (None, "null"), ("", '""')):
            with self.subTest(wrong=wrong):
                try:
                    days = retention.keep_days({"keep_video_days": wrong})
                except ValueError as error:
                    self.assertIn("keep_video_days", str(error))
                    self.assertIn("whole number of days", str(error))
                    self.assertTrue(str(error).endswith(f"not {written}"), str(error))
                except Exception as error:
                    self.fail(f"it raised {error!r}")
                else:
                    self.fail(f"it was taken as {days} days")


class Running(RetentionCase):
    def start(self, days, every=0.02):
        stop = threading.Event()
        thread = retention.start(self.store, self.archive, days, stop, clock=self.clock,
                                 every=every)
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        return stop, thread

    def gone(self, path, seconds=10):
        """Whether `path` is deleted within `seconds`."""
        deadline = time.monotonic() + seconds
        while path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        return not path.exists()

    def test_a_pass_is_made_at_the_start_and_then_again_until_the_server_stops(self):
        self.assertEqual(retention.EVERY, 3600)
        first = self.segment("v", T0 - 10 * DAY)
        stop, thread = self.start(30)
        self.assertTrue(self.gone(first), "the pass at the start")
        later = self.segment("v", T0 - 9 * DAY)
        self.assertTrue(self.gone(later), "a later pass")
        stop.set()
        thread.join(10)
        self.assertFalse(thread.is_alive())

    def test_a_long_wait_between_passes_ends_with_the_server(self):
        stop, thread = self.start(30, every=3600)
        time.sleep(0.05)
        self.assertTrue(thread.is_alive())
        stop.set()
        thread.join(10)
        self.assertFalse(thread.is_alive())

    def test_with_no_days_there_is_nothing_to_run(self):
        picture = self.segment("v", T0 - 400 * DAY)
        _, thread = self.start(0)
        thread.join(5)
        self.assertFalse(thread.is_alive(), "it ended without being stopped")
        self.assertTrue(picture.exists())

    def test_a_pass_that_fails_is_followed_by_the_next(self):
        picture = self.segment("v", T0 - 10 * DAY)
        real, calls = self.store.kept, []

        def kept(track, before):
            calls.append(track)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(track, before)

        logging.getLogger("jobos.server").addFilter(seen := Seen())
        self.addCleanup(logging.getLogger("jobos.server").removeFilter, seen)
        with mock.patch.object(self.store, "kept", kept):
            self.start(30)
            self.assertTrue(self.gone(picture), "the pass after the one that failed")
        self.assertEqual([record.levelname for record in seen.records
                          if record.levelno >= logging.WARNING], ["ERROR"],
                         "the pass that failed is said once")


class Seen(logging.Filter):
    """Keeps the records a logger was given and lets none through to the terminal."""

    def __init__(self):
        super().__init__()
        self.records = []

    def filter(self, record):
        self.records.append(record)
        return False


if __name__ == "__main__":
    unittest.main()
