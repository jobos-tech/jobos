"""Whether a recorder runs on Windows, asked of the lock that a running recorder holds.

The lock is taken through `msvcrt.locking`, which only Windows has. On the other systems a
stand-in with the same names takes it through `fcntl.flock`, so that the system keeps it as
Windows keeps its own: for one open file, and until that file is closed or its process
ends. On Windows the same tests run against the system's own module.
"""

import contextlib
import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, autostart, cli, paths, setup
from jobos.client import cli as client_cli
from jobos.client import describe, pairing, recorder
from jobos.client.recorder import AlreadyRunning, windows
from jobos.client.recorder import supervisor as S
from tests import test_repairs5_autostart as entries
from tests import test_setup as first_runs

RUNTIME, PAUSE = S._msvcrt, S.LOCK_PAUSE    # as the recorder has them, unreplaced
UNLOCK, NO_WAIT = 0, 2                      # LK_UNLCK and LK_NBLCK, as `msvcrt` numbers them
NOW = 1773483407
RECORDING = "The recorder is recording the screen and the sound."
NOT_RUNNING = "The recorder is not running: its last report is from "


def runtime():
    """The module through which the tested code locks a file as it does on Windows: there
    the system's own, elsewhere the stand-in."""
    if os.name == "nt":
        import msvcrt

        return msvcrt
    import fcntl

    def locking(fd, mode, nbytes):
        if (os.lseek(fd, 0, os.SEEK_CUR), nbytes) != (0, 1):
            raise AssertionError("the lock is the first byte of the file, whoever takes it")
        if mode == UNLOCK:
            fcntl.flock(fd, fcntl.LOCK_UN)
        elif mode != NO_WAIT:
            raise AssertionError(f"mode {mode}: the lock is asked for without waiting")
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PermissionError(errno.EACCES, "Permission denied") from None

    return types.SimpleNamespace(LK_UNLCK=UNLOCK, LK_NBLCK=NO_WAIT, locking=locking)


def status(written, **more):
    """What a recorder that records wrote into its status file at the moment `written`."""
    said = {"jobos": about.version(),
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(written)),
            "video": {"state": "running"}, "audio": {"state": "running"},
            "capture": {"gate": "recording", "error": ""}}
    said.update(more)
    return said


def locks_as_windows_does(case):
    """Have the recorder's code lock as on Windows for as long as the test `case` runs, and
    ask again at once where a lock was refused."""
    for patch in (mock.patch.object(S, "_msvcrt", runtime), mock.patch.object(S, "LOCK_PAUSE", 0)):
        patch.start()
        case.addCleanup(patch.stop)


class Computer(unittest.TestCase):
    """A copy of JobOS in a temporary directory, on a computer that locks as Windows does."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = mock.patch.dict(os.environ, {"JOBOS_HOME": os.path.join(tmp.name, "home")})
        home.start()
        self.addCleanup(home.stop)
        self.ring = str(pairing.ring_dir(paths.prepare(paths.dirs())))
        os.makedirs(self.ring)
        locks_as_windows_does(self)

    def recorder(self):
        """A recorder that runs for the ring: what it holds. The system gives the lock up
        with the open file, as it does when the recorder's process ends."""
        held = S.claim(self.ring)
        self.addCleanup(held.close)
        return held

    def wrote(self, written):
        Path(self.ring, "status.json").write_text(json.dumps(status(written)), encoding="utf-8")

    def recorder_line(self, entry=False):
        """What `jobos client status` says of the recorder, on a computer with or without
        the entry that starts the recorder at login. `asked` is how often the system was
        asked about the entry."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(client_cli, "_starts_at_login", return_value=entry) as asked:
            code = cli.main(["client", "status"])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.asked = asked.call_count
        [line] = [line for line in out.getvalue().splitlines() if line.startswith("The recorder ")]
        return line


class TheLockOnTheRing(Computer):
    def test_a_second_recorder_is_refused_for_as_long_as_the_first_holds_the_ring(self):
        first = self.recorder()
        with self.assertRaises(AlreadyRunning) as refused:
            S.claim(self.ring)
        self.assertEqual(str(refused.exception), "a recorder already runs on this computer. "
                                                 "`jobos client stop` ends it.")
        self.assertIs(S.claimed(self.ring), True)
        first.close()
        self.assertIs(S.claimed(self.ring), False)
        self.recorder()
        self.assertEqual(os.listdir(self.ring), [S.LOCK], "the file stays and means nothing")

    def test_asking_takes_the_ring_from_nobody(self):
        self.recorder().close()
        for _ in range(3):
            self.assertIs(S.claimed(self.ring), False)
        self.recorder()
        for _ in range(3):
            self.assertIs(S.claimed(self.ring), True)
        with self.assertRaises(AlreadyRunning):
            S.claim(self.ring)

    def test_a_ring_that_no_recorder_has_claimed_tells_nothing(self):
        """A recorder of a JobOS that takes no lock may run for it: its status file tells."""
        for ring in (self.ring, os.path.join(self.ring, "missing")):
            self.assertIsNone(S.claimed(ring))
        self.assertEqual(os.listdir(self.ring), [], "asking leaves no file behind")

    def test_only_windows_locks_through_its_c_runtime(self):
        """`tests/test_repairs7_lock.py` holds how the other systems lock."""
        self.assertEqual(RUNTIME() is None, os.name != "nt")

    def test_the_lock_is_the_first_byte_whatever_the_file_holds(self):
        Path(self.ring, S.LOCK).write_bytes(b"what another program left here")
        self.assertIs(S.claimed(self.ring), False)
        self.recorder()
        self.assertIs(S.claimed(self.ring), True)

    def test_no_program_that_the_recorder_starts_is_given_the_lock(self):
        self.assertFalse(os.get_inheritable(self.recorder().fileno()))

    def test_a_file_that_cannot_be_opened_is_the_systems_error_and_no_recorder(self):
        os.mkdir(os.path.join(self.ring, S.LOCK))
        for ask in (S.claim, S.claimed):
            with self.subTest(ask.__name__), self.assertRaises(OSError):
                ask(self.ring)


class Scripted:
    """A stand-in for the runtime that refuses the lock as often as the test says."""

    LK_UNLCK, LK_NBLCK = UNLOCK, NO_WAIT

    def __init__(self, refusals):
        self.refusals, self.calls = refusals, []

    def locking(self, fd, mode, nbytes):
        self.calls.append((os.lseek(fd, 0, os.SEEK_CUR), mode, nbytes))
        if mode == NO_WAIT and self.refusals:
            self.refusals -= 1
            raise PermissionError(errno.EACCES, "Permission denied")


class ARefusalIsAskedAgain(Computer):
    """Whoever asks whether a recorder runs holds the lock for the moment of the question.
    A recorder that starts in that moment, and another question, must not take that for a
    recorder."""

    def refused(self, times):
        """Have the lock refused `times` times, and note the waits between the tries."""
        self.runtime, self.waits = Scripted(times), []
        return mock.patch.multiple(S, _msvcrt=lambda: self.runtime, LOCK_PAUSE=PAUSE,
                                   time=types.SimpleNamespace(sleep=self.waits.append))

    def test_it_is_tried_three_times_a_twentieth_of_a_second_apart(self):
        self.assertEqual((S.LOCK_TRIES, PAUSE), (3, 0.05))

    def test_a_lock_that_is_held_for_a_moment_does_not_keep_a_recorder_out(self):
        with self.refused(2):
            self.recorder()
        self.assertEqual(self.runtime.calls, [(0, NO_WAIT, 1)] * 3)
        self.assertEqual(self.waits, [0.05, 0.05])

    def test_a_lock_that_stays_refused_is_a_recorders(self):
        with self.refused(3), self.assertRaises(AlreadyRunning):
            S.claim(self.ring)
        self.assertEqual(self.runtime.calls, [(0, NO_WAIT, 1)] * 3)
        self.assertEqual(self.waits, [0.05, 0.05], "there is no wait after the last try")

    def test_the_question_is_asked_again_as_well_and_gives_back_what_it_took(self):
        Path(self.ring, S.LOCK).touch()
        with self.refused(3):
            self.assertIs(S.claimed(self.ring), True)
        self.assertEqual(self.runtime.calls, [(0, NO_WAIT, 1)] * 3)
        with self.refused(2):
            self.assertIs(S.claimed(self.ring), False)
        self.assertEqual(self.runtime.calls, [(0, NO_WAIT, 1)] * 3 + [(0, UNLOCK, 1)])
        self.assertEqual(self.waits, [0.05, 0.05])

    def test_what_is_no_refusal_is_the_systems_error_and_is_not_asked_again(self):
        """Only a lock that another process holds is taken for a recorder."""
        failing = Scripted(0)
        failing.locking = mock.Mock(side_effect=OSError(errno.EINVAL, "Invalid argument"))
        opened = []

        def opening(*arguments):
            opened.append(open(*arguments))
            return opened[-1]

        Path(self.ring, S.LOCK).touch()
        with mock.patch.object(S, "_msvcrt", lambda: failing), \
                mock.patch.object(S, "open", opening, create=True):
            with self.assertRaises(OSError) as failed:
                S.claim(self.ring)
            self.assertEqual(failed.exception.errno, errno.EINVAL)
            self.assertIsNone(S.claimed(self.ring), "the lock does not tell then")
        self.assertEqual(failing.locking.call_count, 2)
        self.assertEqual([file.closed for file in opened], [True, True])


HOLDER = """
import sys, time
from jobos.client.recorder import supervisor
if sys.argv[2:]:
    from tests import test_repairs5_lock
    supervisor._msvcrt = test_repairs5_lock.runtime
held = supervisor.claim(sys.argv[1])
print("ready", flush=True)
time.sleep(600)
"""
"""A program that holds a ring as a recorder does and records nothing. With a second
argument it locks through this module's stand-in."""


class EndedFromOutside:
    """A process that holds the ring and is ended outright, as the Task Manager of Windows
    ends one: it gives nothing up itself. `HOW` is what the process is told beside its
    ring."""

    HOW = ()

    def test_a_recorder_that_is_ended_outright_does_not_count_as_running(self):
        child = subprocess.Popen([sys.executable, "-B", "-c", HOLDER, self.ring, *self.HOW],
                                 env=recorder.helper_environment(dict(os.environ)),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def end():
            if child.poll() is None:
                child.kill()
            return child.communicate()[1]
        self.addCleanup(end)
        if child.stdout.readline().strip() != "ready":
            self.fail(f"the process did not take the ring: {end()}")
        self.assertIs(S.claimed(self.ring), True)
        with self.assertRaises(AlreadyRunning):
            S.claim(self.ring)
        child.kill()
        child.wait(30)
        self.assertIs(S.claimed(self.ring), False, "asked once, right after the process ended")
        S.claim(self.ring).close()


class WithTheStandIn(EndedFromOutside, Computer):
    HOW = ("through the stand-in",)


@unittest.skipUnless(sys.platform == "win32", "needs Windows: the lock is taken through its C "
                                              "runtime, and given up by its kernel")
class OnWindows(EndedFromOutside, unittest.TestCase):
    """The system's own lock, with nothing replaced."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ring = tmp.name


class WhatAStatusSaysBesideTheLock(unittest.TestCase):
    """`held` is what the lock told whoever describes the status: nothing is asked here."""

    def test_a_recorder_whose_lock_is_free_does_not_run_whatever_it_wrote_a_moment_ago(self):
        fresh = status(NOW - 5)
        self.assertTrue(describe.runs(fresh, NOW))
        self.assertTrue(describe.runs(fresh, NOW, None))
        self.assertFalse(describe.runs(fresh, NOW, False))
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW - 5))
        self.assertEqual(describe.lines(fresh, NOW, held=False), [
            f"{NOT_RUNNING}{when}, and it did not say that it stopped. Start it with: jobos "
            "client run"])
        self.assertTrue(describe.lines(fresh, NOW, entry=True, held=False)[0].endswith(
            "stopped. Start it with: jobos client autostart on"))
        self.assertEqual(describe.lines(fresh, NOW), [RECORDING])

    def test_a_recorder_that_holds_the_lock_runs_however_old_its_status_is(self):
        old = status(NOW - 3600)
        self.assertFalse(describe.runs(old, NOW))
        self.assertTrue(describe.runs(old, NOW, True))
        self.assertEqual(describe.lines(old, NOW, held=True), [RECORDING])
        self.assertTrue(describe.lines(old, NOW)[0].startswith(NOT_RUNNING))

    def test_a_status_that_says_stopped_or_nothing_is_believed_beside_a_lock_that_is_held(self):
        """A recorder that was told to stop holds the ring until its process has ended, and
        one that has just started has written nothing yet."""
        stopped = status(NOW, video={"state": "stopped"}, audio={"state": "stopped"})
        for found in (stopped, {}, None):
            self.assertFalse(describe.runs(found, NOW, True))
        self.assertTrue(describe.lines(stopped, NOW, held=True)[0].startswith(
            "The recorder is stopped since "))
        self.assertEqual(describe.lines({}, NOW, held=True),
                         ["The recorder has not run yet. Start it with: jobos client run"])

    def test_the_setup_takes_a_recorder_for_recording_as_the_status_command_does(self):
        self.assertTrue(setup.records(status(NOW - 5), NOW))
        self.assertFalse(setup.records(status(NOW - 5), NOW, False))
        self.assertFalse(setup.records(status(NOW - 3600), NOW))
        self.assertTrue(setup.records(status(NOW - 3600), NOW, True))


class TheCommands(Computer):
    def test_status_says_at_once_that_a_recorder_that_was_ended_from_outside_does_not_run(self):
        self.wrote(time.time())
        self.assertEqual(self.recorder_line(), RECORDING, "no lock tells: the file's age does")
        held = self.recorder()
        self.assertEqual(self.recorder_line(), RECORDING)
        held.close()
        self.assertTrue(self.recorder_line().startswith(NOT_RUNNING), self.recorder_line())

    def test_status_takes_a_recorder_that_holds_the_ring_for_running(self):
        self.wrote(time.time() - 3600)
        self.assertTrue(self.recorder_line().startswith(NOT_RUNNING))
        self.recorder()
        self.assertEqual(self.recorder_line(), RECORDING)

    def test_status_names_the_entry_for_a_recorder_that_was_ended_and_asks_for_no_other(self):
        """The system is asked about the entry only for a recorder that does not run, and
        whether one runs is what the lock told."""
        self.wrote(time.time())
        self.recorder().close()
        self.assertTrue(self.recorder_line(entry=True).endswith(
            "stopped. Start it with: jobos client autostart on"))
        self.assertEqual(self.asked, 1)
        self.wrote(time.time() - 3600)
        self.recorder()
        self.assertEqual((self.recorder_line(entry=True), self.asked), (RECORDING, 0))

    def test_a_lock_that_cannot_be_asked_leaves_it_to_the_status_file(self):
        self.wrote(time.time())
        self.recorder().close()
        refusal = PermissionError(errno.EACCES, "Access is denied")
        with mock.patch.object(S, "claimed", side_effect=refusal) as asked:
            self.assertEqual(self.recorder_line(), RECORDING)
            self.assertIsNone(client_cli._held(paths.dirs()))
        self.assertEqual(asked.call_args.args, (Path(self.ring),))

    def test_autostart_asks_the_lock_before_anything_that_the_recorder_wrote(self):
        self.wrote(time.time())
        self.assertIs(autostart.runs("client"), os.name == "nt", "as before this lock")
        self.recorder().close()
        self.assertIs(autostart.runs("client"), False)
        Path(self.ring, "status.json").unlink()
        self.recorder()
        self.assertIs(autostart.runs("client"), True)


class TheEntryOfARecorderThatWasEnded(entries.RunKeyAccount):
    def test_on_starts_a_recorder_anew_that_was_ended_from_outside_a_moment_ago(self):
        """Its status file is new and names a process, and the value is as it should be:
        without the lock, `on` found nothing to do for a minute."""
        locks_as_windows_does(self)
        value = 'The value "JobOS client" of the registry key HKCU\\' + entries.stand_ins.RUN
        start = [self.pythonw, "-P", "-m", "jobos", "client", "run"]
        self.assertIn("The recorder was started now.", autostart.on("client").splitlines())
        self.recorder_runs()
        self.without_a_terminal("client")
        held = S.claim(str(pairing.ring_dir(paths.dirs())))
        self.addCleanup(held.close)
        self.assertEqual(autostart.on("client"), f"{value} is already installed, and the "
                                                 "recorder runs. Nothing was changed.")
        self.assertEqual(self.started, [start])
        held.close()
        with mock.patch.object(windows, "request_stop") as asked:
            said = autostart.on("client").splitlines()
        self.assertEqual(said[:2], [f"{value} is installed: the recorder starts when you log in.",
                                    "The recorder was started now."])
        self.assertEqual(self.started, [start, start])
        asked.assert_not_called()
        self.assertIs(autostart.status("client")["running"], False)


class TheSetup(first_runs.Computer):
    """`jobos setup` on a computer whose recorder is not started at login by this setup, so
    that the setup looks whether one runs."""

    def setUp(self):
        super().setUp()
        locks_as_windows_does(self)
        self.serve()
        self.recorder()
        self.ring = str(pairing.ring_dir(self.dirs))

    def set_up(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_a_recorder_that_was_ended_from_outside_is_not_taken_for_one_that_runs(self):
        S.claim(self.ring).close()
        out = self.set_up()
        self.assertNotIn("The recorder runs already.", out)
        self.assertInOrder(out, ["    jobos client run", "Waiting for the recorder to record.",
                                 NOT_RUNNING, "Start it with: jobos client run"])
        self.assertEqual(self.clock.now, first_runs.NOW + setup.BY_HAND_SECONDS)

    def test_a_recorder_that_holds_the_ring_runs_though_its_status_is_ten_minutes_old(self):
        held = S.claim(self.ring)
        self.addCleanup(held.close)
        self.recorder_says = None       # it writes nothing from now on
        self.clock.now += 600
        out = self.set_up()
        self.assertInOrder(out, ["The recorder runs already.", RECORDING])
        self.assertNotIn("    jobos client run", out)
        self.assertNotIn("Waiting for the recorder to record.", out)
        self.assertEqual(self.clock.now, first_runs.NOW + 600, "nothing was waited for")


if __name__ == "__main__":
    unittest.main()
