"""The lines of a deletion's work. A line that is struck is one of the deletion whose work was done,
also where a worker comes late to it, and the work of a deletion is done by one thread at a time."""

import contextlib
import threading
import unittest
from unittest import mock

from tests.care_records_case import P, T0, WAIT, Case, Doing


class Crash(Exception):
    """Stands for the end of the work at the place where it is raised."""


class Work(Case):
    """Two recordings that do not follow each other. Each is deleted by a deletion of its own."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.names_of = [self.deliver(self.client, T0 + number * P, T0 + number * P + 299)
                         for number in (0, 5)]

    def delete_one(self, number: int) -> dict:
        begins = T0 + (0, 5)[number] * P
        return self.delete(begins, begins + 10)

    def in_use(self):
        """While this lasts, no recording can be removed."""
        return mock.patch.object(self.archive, "remove", side_effect=PermissionError("in use"))

    def lines(self, number: int) -> list[dict]:
        """What the deletion with this number has left to do, as a worker reads it."""
        return self.store.deletion_work(number)

    def states(self) -> dict[int, str]:
        return {made["number"]: made["state"] for made in self.store.deletions()}


class StruckLines(Work):
    def test_a_worker_that_comes_late_strikes_no_line_of_the_next_deletion(self):
        """It has read the work of the first deletion. Before it strikes what it did, another
        worker finishes that deletion, and a second one is written down, whose lines get the same
        numbers: SQLite gives the numbers of removed rows out again."""
        with self.in_use():
            self.assertEqual(self.delete_one(0)["unfinished"], 2)
        read = [line["id"] for line in self.lines(1)]
        real, meanwhile = self.archive.remove, []

        def remove(*given):
            if not meanwhile:
                meanwhile.append(True)
                self.another().finish()
                self.assertEqual((self.states(), self.lines(1)), ({1: "done"}, []))
                writes = self.another()
                with mock.patch.object(writes, "_do", side_effect=Crash), \
                        self.assertRaises(Crash):
                    writes.by_owner("acme", {
                        "from": T0 + 5 * P, "to": T0 + 5 * P + 10,
                        "within": {"from": T0 + 5 * P, "to": T0 + 6 * P}})
                meanwhile.append(self.lines(2))
            return real(*given)

        with mock.patch.object(self.archive, "remove", remove):
            self.deletions.finish()
        _, written = meanwhile
        self.assertLessEqual(set(read), {line["id"] for line in written},
                             "the lines of the second deletion have other numbers, and this test "
                             "shows nothing")
        self.assertEqual(self.lines(2), written)
        self.assertEqual(self.states(), {1: "done", 2: "started"})
        self.assertEqual(self.held(self.client), [self.names_of[1]])
        self.deletions.finish()
        self.assertEqual((self.states(), self.held(self.client)), ({1: "done", 2: "done"}, []))


class OneWorker(Work):
    def setUp(self):
        super().setUp()
        with self.in_use():
            self.assertEqual(self.delete_one(0)["unfinished"], 2)

    def in_the_middle(self, does):
        """While this lasts, a thread that is not the test's calls `does` in the middle of a
        deletion's work, when it looks for what the records do not name."""
        here, real = threading.current_thread(), self.archive.names

        def names(*given):
            if threading.current_thread() is not here:
                does()
            return real(*given)

        return mock.patch.object(self.archive, "names", names)

    def test_one_whose_request_is_at_work_is_passed_over_and_the_others_are_finished(self):
        inside, goes_on = threading.Event(), threading.Event()
        self.addCleanup(goes_on.set)

        def waits():
            inside.set()
            if not goes_on.wait(WAIT):
                raise TimeoutError("the test never let the work go on")

        with self.in_the_middle(waits):
            request = Doing(self.delete_one, 1)
            self.assertTrue(inside.wait(WAIT), request.error)
            before = self.lines(2)
            self.assertIn("rest", [line["kind"] for line in before])
            self.deletions.finish()
            self.assertEqual(self.states(), {1: "done", 2: "started"})
            self.assertEqual(self.lines(2), before)
            goes_on.set()
            self.assertTrue(request.ended())
        self.assertEqual(request.answer["unfinished"], 0, request.error)
        self.assertEqual(self.states(), {1: "done", 2: "done"})

    def test_also_one_that_was_written_down_a_moment_ago(self):
        """The hourly thread reads the deletions as soon as this one is written down, and waits
        for the lock of the pass, which the request still has."""
        self.deletions.finish()
        self.assertEqual(self.states(), {1: "done"}, "the thread comes to the second one at once")
        comes, finishing, seen = threading.Event(), [], []
        lock, commits = self.watch.lock, self.store.transaction

        class Announced:
            """The lock of the pass, which says when the hourly thread comes to it."""

            def __enter__(self):
                if finishing and threading.current_thread() is not finishing[0]:
                    comes.set()
                return lock.__enter__()

            def __exit__(self, *error):
                return lock.__exit__(*error)

        @contextlib.contextmanager
        def transaction():
            with commits() as db:
                yield db
            if len(self.store.deletions()) == 2 and not finishing:
                finishing.append(threading.current_thread())
                finishing.append(Doing(self.deletions.finish))
                self.assertTrue(comes.wait(WAIT))

        def reads():
            if threading.current_thread() is finishing[0]:
                self.assertTrue(finishing[1].ended(), "it waits for the request")
                seen.append([line["kind"] for line in self.lines(2)])

        self.watch.lock = Announced()
        with mock.patch.object(self.store, "transaction", transaction), \
                self.in_the_middle(reads):
            request = Doing(self.delete_one, 1)
            self.assertTrue(request.ended())
        self.assertIsNone(request.error)
        self.assertEqual(seen, [["reading", "recording", "rest", "pictures"]])
        self.assertEqual(self.states(), {1: "done", 2: "done"})

    def test_a_request_that_fails_in_its_work_leaves_the_deletion_to_the_others(self):
        with mock.patch.object(self.archive, "names", side_effect=Crash), \
                self.assertRaises(Crash):
            self.delete_one(1)
        self.assertEqual(self.states(), {1: "started", 2: "started"})
        self.deletions.finish()
        self.assertEqual((self.states(), self.held(self.client)), ({1: "done", 2: "done"}, []))


if __name__ == "__main__":
    unittest.main()
