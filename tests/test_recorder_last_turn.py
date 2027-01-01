"""A program that reads the screen of Windows gets normal priority right before it is ended, in
every way in which one ends. No screen is read, and nothing of Windows is needed but in the last
class."""

import contextlib
import ctypes
import io
import subprocess
import sys
import unittest
from unittest import mock

from jobos.client.recorder import shared, supervisor as S, windows as W
from tests.test_recorder_windows import System

WAITS = [sys.executable, "-c", "import time; time.sleep(60)"]


class BeforeItsEnd(unittest.TestCase):
    """Each of these ends a grabbing program in its own way, and gives it the turn before that."""

    def setUp(self):
        for module in (S, shared):
            self.enterContext(mock.patch.object(module, "WINDOWS", True))

    def program(self):
        program = subprocess.Popen(WAITS)
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        return program

    def test_by_the_feeder_that_reads_from_it(self):
        """So it ends behind a lock, and where the judge has the program started anew."""
        grabber, seen = shared.Grabber(WAITS, 4), []
        with mock.patch.object(W, "last_turn", lambda *those: seen.append(
                [(one, one.poll()) for one in those])):
            grabber.close()
        self.assertEqual(seen, [[(grabber.process, None)]])
        self.assertIsNotNone(grabber.process.poll())

    def test_by_a_feeder_whose_encoder_hangs(self):
        """That one ends as a whole, in the middle of a picture."""
        order = []
        with mock.patch.object(W.threading, "Thread"):
            pipe = W.ToEncoder(mock.Mock())
        with mock.patch.object(pipe, "hangs", return_value=True), \
                mock.patch.object(W, "WINDOWS", True), mock.patch.object(W, "LOOK_SECONDS", 0), \
                mock.patch.object(shared, "GRABBING", {"a program"}), \
                mock.patch.object(W, "last_turn", lambda *those: order.append(those)), \
                mock.patch.object(W.os, "_exit") as ends, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ends.side_effect = lambda code: order.append(code) or sys.exit(code)
            pipe.watch()
        self.assertEqual(order, [("a program",), W.NOT_TAKEN])

    def test_by_the_recorder_that_ends_the_feeder(self):
        """At a change of films, for a pause and for the stop, and where the feeder hangs. The
        recorder ends it in the same way each time, and its grabbing program goes with it."""
        for ends in (lambda feeder: S.Writer._stop_pair(None, feeder),
                     lambda feeder: S.Writer._tell((), (feeder,))):
            feeder, seen = self.program(), []
            with mock.patch.object(W, "last_turn_behind",
                                   lambda one: seen.append((one, one.poll()))):
                ends(feeder)
            self.assertEqual(seen, [(feeder, None)])
            self.assertIsNotNone(feeder.wait(30))

    def test_elsewhere_nobody_asks_for_it(self):
        with mock.patch.object(S, "WINDOWS", False), mock.patch.object(shared, "WINDOWS", False), \
                mock.patch.object(W, "last_turn") as one, \
                mock.patch.object(W, "last_turn_behind") as those:
            shared.Grabber(WAITS, 4).close()
            S.Writer._stop_pair(None, self.program())
        one.assert_not_called()
        those.assert_not_called()


class Behind(unittest.TestCase):
    """`W.last_turn_behind`: the recorder knows the feeder alone, and finds by Windows' list what
    that one has started."""

    def setUp(self):
        self.system = System()
        self.enterContext(mock.patch.object(W, "function", self.system))
        self.enterContext(mock.patch.object(W, "WINDOWS", True))
        # The number of each process and of the one that started it. 12 reads the screen. 11 is the
        # feeder, and 10 the program that starts Python in an environment of its own.
        self.listed = [(4, 0), (12, 11), (10, 7), (13, 1), (11, 10), (7, 4)]
        self.left = []
        for name in ("Process32FirstW", "Process32NextW"):
            self.system.answers[name] = self.next
        self.system.answers["CreateToolhelp32Snapshot"] = self.snapshot
        self.system.answers["OpenProcess"] = lambda _rights, _inherit, number: 1000 + number

    def snapshot(self, _what, _number):
        self.left = list(self.listed)
        return 77

    def next(self, _every, entry):
        if not self.left:
            return 0
        entry._obj.pid, entry._obj.parent = self.left.pop(0)
        return 1

    def given(self, number=10):
        """Which processes get which priority."""
        W.last_turn_behind(mock.Mock(pid=number))
        return sorted(self.system.called("SetPriorityClass"))

    def test_all_that_descend_from_it_get_normal_priority_and_no_others(self):
        self.assertEqual(self.given(), [(1011, 0x20), (1012, 0x20)])
        self.assertEqual(sorted(self.system.called("CloseHandle")), [(77,), (1011,), (1012,)])
        self.assertEqual({rights for rights, *_ in self.system.called("OpenProcess")}, {0x200})

    def test_numbers_that_were_given_out_again_make_no_circle(self):
        self.listed = [(10, 12), (11, 10), (12, 11)]
        self.assertEqual(self.given(), [(1010, 0x20), (1011, 0x20), (1012, 0x20)])

    def test_what_windows_refuses_is_passed_over(self):
        """The feeder is ended all the same, and nobody hears of it."""
        self.system.answers["OpenProcess"] = lambda *given: 0 if given[2] == 11 else 1000 + given[2]
        self.system.answers["SetPriorityClass"] = 0
        self.assertEqual(self.given(), [(1012, 0x20)])
        for refused in (None, 0, ctypes.c_void_p(-1).value):
            self.system.calls.clear()
            self.system.answers["CreateToolhelp32Snapshot"] = refused
            self.assertEqual(self.given(), [])
            self.assertEqual(self.system.called("CloseHandle"), [])


@unittest.skipUnless(W.WINDOWS, "needs Windows")
class OnWindows(unittest.TestCase):
    """By the word of the kernel."""

    def priority(self, process):
        return W.function("kernel32", "GetPriorityClass", ctypes.c_uint32, ctypes.c_void_p)(process)

    def test_a_program_has_normal_priority_again(self):
        program = subprocess.Popen(WAITS, creationflags=W.BELOW_NORMAL)
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        self.assertEqual(self.priority(program._handle), W.BELOW_NORMAL)
        W.last_turn(program)
        self.assertEqual(self.priority(program._handle), W.NORMAL)

    def test_so_has_one_that_a_feeder_has_started_through_another(self):
        starts = ("import subprocess, sys; one = subprocess.Popen([sys.executable, '-c', {!r}], "
                  "creationflags={}, stdout=sys.stdout); print(one.pid, flush=True); one.wait()")
        last = "import time; print('ready', flush=True); time.sleep(60)"
        feeder = subprocess.Popen([sys.executable, "-c", starts.format(
            starts.format(last, W.BELOW_NORMAL), 0)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(feeder.stdout.close)
        self.addCleanup(feeder.wait)
        self.addCleanup(feeder.kill)
        numbers = [int(feeder.stdout.readline()) for _ in range(2)]
        self.assertEqual(feeder.stdout.readline().strip(), "ready")
        opened = [W.function("kernel32", "OpenProcess", ctypes.c_void_p, ctypes.c_uint32,
                             ctypes.c_int, ctypes.c_uint32)(0x1001, 0, one) for one in numbers]
        for one in opened:      # 0x1001: to ask it, and to end it
            self.addCleanup(W.function("kernel32", "TerminateProcess", ctypes.c_int,
                                       ctypes.c_void_p, ctypes.c_uint32), one, 1)
        self.assertEqual([self.priority(one) for one in opened], [W.NORMAL, W.BELOW_NORMAL])
        W.last_turn_behind(feeder)
        self.assertEqual([self.priority(one) for one in opened], [W.NORMAL, W.NORMAL])


if __name__ == "__main__":
    unittest.main()
