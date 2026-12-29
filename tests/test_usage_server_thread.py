"""The thread in which the server takes in what the models of a job's agent took
(`jobos.server.usage`): when it looks, which rows and which files it removes beside its looks, and
how `run.serve` starts and ends it.

The lines are those of `tests.test_usage_server`, with made-up numbers and names.
"""

import os
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import run, usage
from jobos.server.store import Store
from tests.test_usage_server import DAY, NOW, Records, Running, leave, lie, line, row


class Stops(threading.Event):
    """The event that ends the thread. It notes how long each wait was to be and is set at the
    last of as many waits as the test gives it. `between` is done at each wait."""

    def __init__(self, waits, between=None):
        super().__init__()
        self.waits, self.between, self.asked = waits, between, []

    def wait(self, timeout=None):
        if self.is_set():
            raise AssertionError("the thread went on after it was told to end")
        self.asked.append(timeout)
        if self.between is not None:
            self.between()
        if len(self.asked) >= self.waits:
            self.set()
        return self.is_set()


class TheThread(Records):
    """`Usage.run`, which the server runs in a thread of its own, and what it does beside its
    looks."""

    def run_until(self, waits, between=None):
        """Do the thread's work here until it has waited that often. How long each wait was to
        be."""
        stop = Stops(waits, between)
        self.store.usage.run(stop, self.state)
        return stop.asked

    def aged(self, name, age, content=b"a remain"):
        """Have a file of this name lie in the directory that was written `age` seconds ago."""
        path = self.directory / name
        path.write_bytes(content)
        os.utime(path, (NOW - age,) * 2)

    def test_it_looks_at_the_start_a_second_after_a_look_that_left_lines_and_then_each_hour(self):
        held = self.left(*(line() for _ in range(450)))
        self.assertEqual(self.run_until(5), [1.0, 1.0, 3600.0, 3600.0, 3600.0])
        self.assertEqual((self.rows(), self.lying(), self.waiting()), (held, ["waiting"], 0))
        self.assertEqual((usage.SOON, usage.EVERY), (1.0, 3600.0))

    def test_a_line_that_comes_between_two_looks_is_taken_in_by_the_next(self):
        held = []
        self.assertEqual(self.run_until(3, lambda: held.extend(self.left(line()))),
                         [3600.0, 3600.0, 3600.0])
        self.assertEqual(self.rows(), sorted(held[:2]), "the third came after the last look")
        self.assertEqual(self.waiting(), 1)

    def test_a_look_that_fails_is_logged_and_the_next_one_is_made(self):
        held = self.left(line())
        takes, failed = usage.Usage.take, []

        def take(used, state, stop=None):
            if not failed:
                failed.append(stop)
                raise sqlite3.OperationalError("database is locked")
            return takes(used, state, stop)

        with mock.patch.object(usage.Usage, "take", take), \
                self.assertLogs("jobos.server", "ERROR") as logged:
            self.assertEqual(self.run_until(2), [3600.0, 3600.0])
        self.assertEqual([record.getMessage() for record in logged.records], [
            "taking in what the agent's models took failed; the next look tries again"])
        self.assertIsInstance(failed[0], Stops, "a look is given the event that ends the server")
        self.assertEqual(self.rows(), held)

    def test_a_look_ends_where_the_server_is_told_to_end_and_has_written_and_removed_nothing(self):
        held = self.left(*(line() for _ in range(5)))
        names = self.lying()
        stop, reads, read = threading.Event(), usage._read, []

        def reading(path):
            read.append(path)
            if len(read) == 2:
                stop.set()
            return reads(path)

        with mock.patch.object(usage, "_read", reading):
            self.assertEqual(self.store.usage.take(self.state, stop), 5, "they all wait still")
        self.assertEqual((len(read), self.rows(), self.lying()), (2, [], names))
        self.assertEqual(self.store.usage.take(self.state, threading.Event()), 0)
        self.assertEqual((self.rows(), self.lying()), (held, ["waiting"]))

    def test_a_thread_whose_server_has_ended_already_looks_no_more(self):
        self.left(line())
        stop = Stops(1)
        stop.set()
        self.store.usage.run(stop, self.state)
        self.assertEqual((stop.asked, self.rows()), ([], []))

    def test_a_line_is_kept_for_400_days(self):
        kept = [line(at=NOW - 400 * DAY), line(at=NOW - 400 * DAY + 0.5), line(at=NOW),
                line(job="globex", at=NOW - 399 * DAY)]
        gone = [line(at=NOW - 400 * DAY - 0.5), line(at=NOW - 500 * DAY), line(at=0),
                line(job="globex", at=NOW - 401 * DAY)]
        self.left(*kept, *gone)
        self.assertEqual(self.take(), 0)
        self.assertEqual(len(self.rows()), 8)
        self.store.usage.forget(self.state)
        self.assertEqual(self.rows(), sorted(map(row, kept)))
        self.assertEqual(usage.KEEP_DAYS, 400)
        self.clock.now += DAY
        self.assertEqual(self.run_until(1), [3600.0], "the thread does so after its look")
        self.assertEqual(self.rows(), sorted(map(row, kept[2:])))

    def test_an_hour_without_an_old_row_writes_nothing_into_the_records(self):
        held = self.left(line(at=NOW - 400 * DAY))
        self.assertEqual(self.take(), 0)
        with mock.patch.object(usage.Usage, "_write", side_effect=AssertionError("it wrote")), \
                self.assertNoLogs("jobos.server", "ERROR"):
            self.store.usage.forget(self.state)
            self.assertEqual(self.run_until(2), [3600.0, 3600.0])
        self.assertEqual(self.rows(), held)

    def test_the_remains_that_are_older_than_a_day_are_removed(self):
        """What the plugin left in the middle of a line, and what a look set aside."""
        self.directory.mkdir()
        digits = "0123456789abcdef" * 2
        gone = [f"{'1' * 32}.tmp", f"{'2' * 32}.odd"]
        kept = [f"{'3' * 32}.tmp", f"{'4' * 32}.odd"]
        others = ["dropped", "unattributed", "waiting", "README", f"{digits}.tmp.bak",
                  f"{digits.upper()}.tmp", f"{digits}.ODD", f"{digits[:-1]}.odd", f"x{digits}.odd",
                  f"{digits}.old", f"{digits}xodd", f"{digits}.json"]
        for name in gone:
            self.aged(name, DAY + 1)
        for name in kept:
            self.aged(name, DAY)
        for name in others:
            self.aged(name, 30 * DAY)
        (self.directory / f"{'5' * 32}.odd").mkdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.directory / f"{'6' * 32}.tmp")
            others.append(f"{'6' * 32}.tmp")
        for name in (f"{'5' * 32}.odd", *others[-1:]):
            os.utime(self.directory / name, (NOW - 30 * DAY,) * 2)
        self.store.usage.forget(self.state)
        self.assertEqual(self.lying(), sorted([*kept, *others, f"{'5' * 32}.odd"]),
                         "what is no file is left, however old it is")
        self.assertEqual(usage.REMAINS, DAY)
        self.clock.now += 1
        self.store.usage.forget(self.state)
        self.assertEqual(self.lying(), sorted([*others, f"{'5' * 32}.odd"]))

    def test_a_remain_that_is_gone_when_it_is_looked_at_is_no_error(self):
        """The plugin has moved its file into place meanwhile."""
        self.directory.mkdir()
        self.aged(f"{'1' * 32}.tmp", 2 * DAY)
        self.aged(f"{'2' * 32}.odd", 2 * DAY)
        looks = os.lstat

        def too_late(path):
            if Path(path).name == f"{'1' * 32}.tmp":
                os.unlink(path)
            return looks(path)

        with mock.patch.object(usage.os, "lstat", too_late):
            self.store.usage.forget(self.state)
        self.assertEqual(self.lying(), [])

    @unittest.skipUnless(hasattr(os, "symlink") and not files.WINDOWS,
                         "a link cannot be made by every account of this system")
    def test_a_link_of_the_name_of_a_remain_is_left(self):
        self.directory.mkdir()
        elsewhere = self.root / "elsewhere"
        elsewhere.write_bytes(b"what another file holds")
        os.utime(elsewhere, (NOW - 30 * DAY,) * 2)
        os.symlink(elsewhere, self.directory / f"{'1' * 32}.odd")
        self.store.usage.forget(self.state)
        self.assertEqual(self.lying(), [f"{'1' * 32}.odd"])
        self.assertTrue(elsewhere.exists())

    def test_a_file_that_is_set_aside_is_kept_for_a_day_from_then(self):
        """However long it has waited for the look that set it aside."""
        identifier = lie(self.state, b"no line")
        os.utime(self.directory / f"{identifier}.json", (NOW - 3 * DAY,) * 2)
        with self.assertLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        for later, lies in ((0, True), (DAY, True), (1, False)):
            self.clock.now += later
            self.store.usage.forget(self.state)
            self.assertEqual(f"{identifier}.odd" in self.lying(), lies, self.clock.now - NOW)

    def test_where_there_is_no_directory_nothing_is_removed_and_none_is_made(self):
        self.store.usage.forget(self.state)
        self.assertEqual(self.run_until(1), [3600.0])
        self.assertEqual(os.listdir(self.state), [])


class BesideTheServer(Running):
    """The thread as `run.serve` starts and ends it."""

    def counted(self, rows):
        """Wait until the table has this many rows."""
        deadline = time.monotonic() + 60
        while self.rows() != rows:
            self.assertLess(time.monotonic(), deadline, f"the table has not {rows} rows")
            time.sleep(0.02)

    def test_the_server_takes_in_at_its_start_what_waits_and_ends_its_thread_with_itself(self):
        for _ in range(3):
            leave(self.dirs.state)
        before = set(threading.enumerate())
        stop, server = self.serve()
        self.counted(3)
        [thread] = [found for found in set(threading.enumerate()) - before
                    if found.name == "jobos-usage"]
        self.assertTrue(thread.daemon, "a look that hangs would keep the program from ending")
        stop.set()
        server.join(60)
        self.assertFalse(server.is_alive(), "the server did not end")
        self.assertFalse(thread.is_alive(), "the thread outlived the server")
        self.assertEqual(os.listdir(self.dirs.state / "usage"), ["waiting"])

    def test_the_thread_has_ended_before_the_records_are_closed(self):
        """A look uses the records. The stand-in for the thread goes on, once it has seen `stop`,
        until the server either waits for it or has closed the records without waiting, and then
        looks."""
        leave(self.dirs.state)
        reached, order, threads = threading.Event(), [], []

        class Closing(Store):
            def close(self):
                super().close()
                order.append("the records were closed")
                reached.set()

        class Waited(threading.Thread):
            def join(self, timeout=None):
                reached.set()
                super().join(timeout)

        def start(used, state, stop):
            def look():
                stop.wait(60)
                reached.wait(60)
                try:
                    used.take(state)
                    order.append("the thread used the records")
                except sqlite3.Error:
                    order.append("the thread found the records closed")

            threads.append(Waited(target=look, name="jobos-usage", daemon=True))
            threads[0].start()
            return threads[0]

        with mock.patch.object(run, "Store", Closing), mock.patch.object(usage, "start", start):
            stop, server = self.serve()
            stop.set()
            server.join(60)
        threads[0].join(60)
        self.assertEqual(order, ["the thread used the records", "the records were closed"])
        self.assertEqual(self.rows(), 1)

    def test_a_server_that_is_told_to_end_in_the_middle_of_a_look_does_not_wait_for_its_end(self):
        """The look is in its second file when the server is told to end. It reads no third one,
        and the next start takes in every line."""
        for _ in range(40):
            leave(self.dirs.state)
        inside, told, reads, read = threading.Event(), threading.Event(), usage._read, []

        def reading(path):
            read.append(path)
            if len(read) == 2:
                inside.set()
                told.wait(60)
            return reads(path)

        with mock.patch.object(usage, "_read", reading):
            stop, server = self.serve()
            self.assertTrue(inside.wait(60), "no look began")
            stop.set()
            told.set()
            server.join(60)
            self.assertFalse(server.is_alive(), "the server did not end")
        self.assertEqual(len(read), 2, "the look went on after the server was told to end")
        self.assertEqual(self.rows(), 0)
        self.assertEqual(len(os.listdir(self.dirs.state / "usage")), 41, "every line is there")
        self.serve()
        self.counted(40)


if __name__ == "__main__":
    unittest.main()
