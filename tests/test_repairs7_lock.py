"""Whether a recorder runs on Linux and macOS, asked of the lock that a running recorder holds.

The lock is the system's own here, taken through `fcntl`, and nothing stands in for it but
where a test says so. `tests/test_repairs5_lock.py` holds the same for Windows.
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

from jobos import cli, paths
from jobos.client import cli as client_cli
from jobos.client import pairing, recorder
from jobos.client.recorder import AlreadyRunning
from jobos.client.recorder import supervisor as S
from tests.test_repairs5_lock import HOLDER, NOT_RUNNING, RECORDING, status

try:
    import fcntl
except ImportError:
    fcntl = None        # Windows, where every test here is skipped


@unittest.skipUnless(fcntl, "on Windows the lock is taken through its C runtime, which "
                            "tests/test_repairs5_lock.py holds")
class Ring(unittest.TestCase):
    """A copy of JobOS in a temporary directory, with its ring."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {
            "JOBOS_HOME": os.path.join(tmp.name, "home")}))
        self.ring = str(pairing.ring_dir(paths.prepare(paths.dirs())))
        os.makedirs(self.ring)
        self.lock = Path(self.ring, S.LOCK)

    def hold(self):
        """The lock held by another open file, as by another process."""
        held = open(self.lock, "ab")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return held


class ARecorderThatIsKilled(Ring):
    def recorder(self):
        """A process of its own that holds the ring as a recorder does."""
        child = subprocess.Popen([sys.executable, "-B", "-c", HOLDER, self.ring],
                                 env=recorder.helper_environment(dict(os.environ)),
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline(), "ready\n")
        return child

    def recorder_line(self):
        """What `jobos client status` says of the recorder."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(client_cli, "_starts_at_login", return_value=False):
            self.assertEqual(cli.main(["client", "status"]), 0)
        self.assertEqual(err.getvalue(), "")
        [line] = [line for line in out.getvalue().splitlines() if line.startswith("The recorder ")]
        return line

    def test_it_is_seen_while_it_runs_and_no_longer_once_it_was_killed(self):
        child = self.recorder()
        for _ in range(2):
            self.assertIs(S.claimed(self.ring), True)
        with self.assertRaises(AlreadyRunning):
            S.claim(self.ring)
        child.kill()
        child.wait()
        self.assertIs(S.claimed(self.ring), False, "asked once, right after the process ended")
        S.claim(self.ring).close()

    def test_the_status_says_so_at_once_whatever_the_recorder_wrote_a_moment_ago(self):
        child = self.recorder()
        wrote = Path(self.ring, "status.json")
        # What the lock tells stands in for the age of the last report, both ways.
        wrote.write_text(json.dumps(status(time.time() - 3600)), encoding="utf-8")
        self.assertEqual(self.recorder_line(), RECORDING)
        wrote.write_text(json.dumps(status(time.time())), encoding="utf-8")
        self.assertEqual(self.recorder_line(), RECORDING)
        child.kill()
        child.wait()
        said = self.recorder_line()
        self.assertTrue(said.startswith(NOT_RUNNING), said)
        self.assertTrue(said.endswith("and it did not say that it stopped. Start it with: jobos "
                                      "client run"), said)


class BesideSomebodyWhoAsks(Ring):
    """Whoever asks whether a recorder runs holds the lock for the moment of the question.
    The one here gives it back while the code under test waits for its next try."""

    @contextlib.contextmanager
    def asker(self, waits_of_it):
        """Somebody who holds the lock until `waits_of_it` waits have been made beside it.
        Gives the seconds of the waits."""
        asking, waits = self.hold(), []

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == waits_of_it:
                asking.close()

        try:
            with mock.patch.object(S, "time", types.SimpleNamespace(sleep=sleep)):
                yield waits
        finally:
            asking.close()

    def test_a_recorder_that_starts_is_not_turned_away_by_a_question(self):
        for held_for in (1, 2):
            with self.subTest(held_for), self.asker(held_for) as waits:
                S.claim(self.ring).close()
                self.assertEqual(waits, [0.05] * held_for)

    def test_one_that_is_refused_every_time_is_turned_away(self):
        """As by a recorder, which holds the lock for as long as it runs."""
        with self.asker(3) as waits, self.assertRaises(AlreadyRunning):
            S.claim(self.ring)
        self.assertEqual(waits, [0.05, 0.05], "three tries, and no wait after the last")

    def test_two_who_ask_at_once_do_not_take_each_other_for_a_recorder(self):
        with self.asker(2) as waits:
            self.assertIs(S.claimed(self.ring), False)
        self.assertEqual(waits, [0.05, 0.05])
        with self.asker(3) as waits:
            self.assertIs(S.claimed(self.ring), True)
        self.assertEqual(waits, [0.05, 0.05])

    def test_a_question_gives_the_lock_back(self):
        self.lock.touch()
        with mock.patch.object(S, "LOCK_TRIES", 1):     # nothing is asked a second time
            for _ in range(3):
                self.assertIs(S.claimed(self.ring), False)
            S.claim(self.ring).close()


class WhereTheLockDoesNotTell(Ring):
    def test_a_ring_without_the_file_tells_nothing_and_is_given_none(self):
        """A recorder of a JobOS that takes no lock may run for it."""
        for ring in (self.ring, os.path.join(self.ring, "missing")):
            self.assertIsNone(S.claimed(ring))
        self.assertEqual(os.listdir(self.ring), [])

    def through(self, flock):
        """`flock` in the place of the system's own, as another file system has it."""
        return mock.patch.dict(sys.modules, {"fcntl": types.SimpleNamespace(
            LOCK_EX=fcntl.LOCK_EX, LOCK_NB=fcntl.LOCK_NB, flock=flock)})

    def test_a_file_system_that_cannot_lock_tells_nothing(self):
        """No recorder can run for a ring that lies there: the claim gives the system's own
        error, as before, and is not taken for one that another recorder has refused."""
        self.lock.touch()
        for number in (errno.ENOLCK, errno.EOPNOTSUPP, errno.EACCES):
            with self.subTest(errno.errorcode[number]):
                asked = []

                def refusing(held, how):
                    asked.append(held)
                    raise OSError(number, os.strerror(number))

                with self.through(refusing):
                    self.assertIsNone(S.claimed(self.ring))
                    with self.assertRaises(OSError) as failed:
                        S.claim(self.ring)
                self.assertEqual(failed.exception.errno, number)
                self.assertEqual(len(asked), 2, "each asks once")
                self.assertEqual([held.closed for held in asked], [True, True])

    def test_a_file_system_that_locks_only_what_is_open_for_writing_tells(self):
        """As NFS does on Linux, where a home directory may lie."""
        def flock(held, how):
            if fcntl.fcntl(held, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
                raise OSError(errno.EBADF, os.strerror(errno.EBADF))
            fcntl.flock(held, how)

        self.lock.touch()
        with self.through(flock):
            self.assertIs(S.claimed(self.ring), False)
            held = S.claim(self.ring)
            self.addCleanup(held.close)
            self.assertIs(S.claimed(self.ring), True)


if __name__ == "__main__":
    unittest.main()
