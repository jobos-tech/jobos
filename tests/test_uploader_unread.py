"""What becomes of the other recordings where one cannot be read.

On Windows another program, such as one that makes backups, can have a file open for itself. On any
system a disk can fail at one. The two computers are those of `tests/test_client_cli.py`.
"""

import contextlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client import deletions, pairing, uploader
from jobos.client import run as client_run
from jobos.client.api import Api
from tests import test_repairs5_unanswered as shared

T0 = shared.T0
WAITS = "This recording waits until it can be read, and the others are sent without it."


def broken():
    """An open file that gives nothing, as one does whose place on the disk is damaged."""
    file = mock.MagicMock()
    file.__enter__.return_value = file
    file.__exit__.return_value = False
    file.read.side_effect = OSError(5, "Input/output error")
    return file


class Case(shared.Computers):
    def setUp(self):
        super().setUp()
        self.names = [self.record(track, T0 + after)
                      for track, after in (("a", 0), ("v", 0), ("v", 300), ("v", 600))]
        self.ring = pairing.ring_dir(self.client_dirs)
        api = Api(self.url, self.known.token)
        self.addCleanup(api.close)
        self.uploader = client_run.uploader_for(self.client_dirs, api)

    @contextlib.contextmanager
    def held(self, *names, after=lambda: None):
        """Let none of these recordings be opened for as long as the block runs. `after` is called
        where one was tried."""
        def opening(path, mode):
            if os.path.basename(path) in names:
                after()
                raise PermissionError(13, "Permission denied", str(path))
            return open(path, mode)
        with mock.patch.object(uploader, "open", opening, create=True):
            yield

    def status(self):
        code, out, err = self.client("status")
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def refusal(self, name):
        return f"{self.ring / name} cannot be used: Permission denied"


class ThePass(Case):
    def test_the_others_are_sent(self):
        held = self.names[1]
        with self.held(held):
            done = self.uploader.run_once()
        self.assertEqual(done.sent, [name for name in self.names if name != held])
        self.assertEqual((done.waiting, list(done.unread)), (1, [held]))
        self.assertEqual(done.unread[held].filename, str(self.ring / held))
        self.assertTrue((self.ring / held).exists())
        done = self.uploader.run_once(unread=done.unread)
        self.assertEqual((done.sent, done.waiting, done.unread), ([held], 0, {}))

    def test_a_disk_that_takes_long_to_say_so_holds_up_no_other_one(self):
        """Each pass has time for two of these. One that was not tried again is still one that
        could not be read, so that the loop knows when it has been through all."""
        clock = mock.Mock(monotonic=mock.Mock(return_value=0.0))
        first, second, third, last = self.names

        def late():
            clock.monotonic.return_value += 40
        with self.held(first, second, third, after=late), \
                mock.patch.object(uploader, "time", clock):
            one = self.uploader.run_once(budget_seconds=60)
            two = self.uploader.run_once(budget_seconds=60, unread=one.unread)
        self.assertEqual((one.sent, one.waiting, set(one.unread)), ([], 4, {first, second}))
        self.assertEqual((two.sent, two.waiting, set(two.unread)),
                         ([last], 3, {first, second, third}))

    def test_one_that_can_be_read_again_waits_behind_no_other_one_for_long(self):
        """Each pass has time for one of these. The one that was tried last comes last."""
        clock, unread = mock.Mock(monotonic=mock.Mock(return_value=0.0)), {}
        first, second, third, last = self.names

        def late():
            clock.monotonic.return_value += 70
        with mock.patch.object(uploader, "time", clock):
            with self.held(first, second, third, after=late):
                for _ in range(4):
                    done = self.uploader.run_once(budget_seconds=60, unread=unread)
                    unread = done.unread
            self.assertEqual((done.sent, list(unread)), ([last], [second, third, first]))
            with self.held(first, third, after=late):
                done = self.uploader.run_once(budget_seconds=60, unread=unread)
        self.assertEqual((done.sent, list(done.unread)), ([second], [first, third]))

    def test_whatever_fails_at_a_file_it_waits_and_is_named(self):
        """The system names a file that it does not open, and none that it stops giving."""
        name = self.names[0]
        denied = PermissionError(13, "Permission denied", str(self.ring / name))
        for number, breaks in ((1, broken), (2, broken), (2, mock.Mock(side_effect=denied))):
            opened = []         # the first is for the digest, the second for the pieces

            def opening(path, mode):
                if os.path.basename(path) != name:
                    return open(path, mode)
                opened.append(path)
                return breaks() if len(opened) == number else open(path, mode)

            with self.subTest(number=number, breaks=breaks), \
                    mock.patch.object(uploader, "open", opening, create=True):
                done = self.uploader.run_once()
                self.assertEqual((list(done.unread), done.waiting), ([name], 1))
                self.assertEqual(done.unread[name].filename, str(self.ring / name))

    def test_one_that_is_deleted_meanwhile_does_not_wait_any_more(self):
        name = self.names[0]
        with self.held(name):
            before = self.uploader.run_once().unread
        self.uploader.covered = mock.Mock(side_effect=[set(), {name}])
        done = self.uploader.run_once(unread=before)
        self.assertEqual((done.sent, done.waiting, done.unread), ([], 0, {}))

    def test_a_list_of_deletions_that_cannot_be_read_ends_the_pass(self):
        """Nobody knows then what must not be sent. It is an error of the system as well."""
        broken = deletions.Unreadable(13, "Permission denied", "deletions.json")
        self.uploader.deleting = mock.Mock(side_effect=broken)
        with self.assertRaises(deletions.Unreadable):
            self.uploader.run_once()
        self.assertEqual(len(ring.list_segments(self.ring)), len(self.names))

    def test_a_file_that_the_system_does_not_give(self):
        """Without a stand-in: on Windows the first byte is locked, as a program that has a file for
        itself does it, and elsewhere nobody has the right to read it."""
        held = self.ring / self.names[1]
        with contextlib.ExitStack() as after:
            if sys.platform == "win32":
                import msvcrt
                other = after.enter_context(open(held, "rb"))
                msvcrt.locking(other.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                if os.geteuid() == 0:
                    self.skipTest("root may read every file")
                after.callback(held.chmod, held.stat().st_mode)
                held.chmod(0)
            done = self.uploader.run_once()
            self.assertEqual((list(done.unread), done.waiting), ([held.name], 1))
            [refused] = client_run.unread(self.client_dirs)
            self.assertIsInstance(refused, PermissionError)
        self.assertEqual(self.uploader.run_once().sent, [held.name])


class TheLoop(Case):
    def test_it_waits_as_after_a_pass_that_went_well_and_says_it_once(self):
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        sends = mock.Mock(return_value=True)
        with self.held(self.names[1]), mock.patch.object(client_run, "send_windows", sends), \
                self.assertLogs("jobos.client", level="WARNING") as said:
            self.assertEqual([loop.step(), loop.step()], [15.0, 15.0])
        self.assertEqual([record.getMessage() for record in said.records],
                         [f"{self.refusal(self.names[1])}; this recording waits, and the others "
                          "are sent"])
        self.assertEqual(sends.call_count, 2, "the log of the windows goes as well")
        with self.assertNoLogs("jobos.client", level="WARNING"):
            self.assertEqual(loop.step(), 15.0)
        self.assertEqual(client_run.unsent(self.client_dirs), [])

    def test_each_pass_learns_what_the_one_before_could_not_read(self):
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        told, real = [], client_run.Uploader.run_once

        def run_once(sending, **more):
            told.append(set(more["unread"]))
            return real(sending, **more)
        with mock.patch.object(client_run.Uploader, "run_once", run_once), \
                self.held(self.names[1]), self.assertLogs("jobos.client", level="WARNING"):
            loop.step(), loop.step()
        self.assertEqual(told, [set(), {self.names[1]}])

    def test_it_goes_on_at_once_where_others_wait(self):
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        with mock.patch.object(client_run, "PASS_BUDGET", 0.0):
            self.assertEqual(loop.step(), 0.0)


class TheCommands(Case):
    def test_the_status_names_the_one_that_waits(self):
        with self.held(self.names[0]):
            self.uploader.run_once()
            out = self.status()
        at = out.index(f"{self.refusal(self.names[0])}. {WAITS}")
        self.assertIn(f" in the ring at {self.ring}, 1 still to be delivered.", out[at - 1])
        self.assertNotIn(WAITS, "\n".join(self.status()))

    def test_the_status_names_each_of_those_that_wait(self):
        """Whatever has one track of a period open often has the other one too."""
        held = self.names[:2]
        with self.held(*held):
            self.uploader.run_once()
            out = self.status()
        at = out.index(f"{self.refusal(held[0])}. {WAITS}")
        self.assertIn(", 2 still to be delivered.", out[at - 1])
        self.assertEqual(out[at + 1], f"{self.refusal(held[1])}. {WAITS}")
        self.assertEqual("\n".join(out).count(WAITS), 2)

    def test_of_many_the_status_names_the_oldest(self):
        """A disk that fails can take long over each, and the person waits for the command."""
        names = [*self.names, *(self.record("v", T0 + after) for after in (900, 1200))]
        with self.held(*names):
            out = self.status()
        self.assertEqual([line for line in out if WAITS in line],
                         [f"{self.refusal(name)}. {WAITS}" for name in names[:client_run.NAMED]])
        self.assertLess(client_run.NAMED, len(names))

    def test_the_status_looks_at_the_oldest(self):
        """The others may wait for the server alone."""
        with self.held(self.names[-1]):
            self.assertNotIn(WAITS, "\n".join(self.status()))
        oldest = self.ring / self.names[0]
        with mock.patch.object(uploader, "open", lambda path, mode: broken(), create=True):
            self.assertIn(f"{oldest} cannot be used: Input/output error. {WAITS}", self.status())

    def test_the_guide_has_the_words_of_the_status(self):
        guide = Path(__file__).parents[1] / "docs" / "setup.md"
        self.assertIn(f"cannot be used: Permission denied. {WAITS}",
                      " ".join(guide.read_text(encoding="utf-8").split()))

    def test_the_status_of_a_computer_that_is_not_paired_says_nothing_of_it(self):
        self.assertEqual(self.client("leave")[0], 0)
        with self.held(*self.names):
            self.assertNotIn("cannot be used", "\n".join(self.status()))

    def test_the_upload_by_hand_names_each(self):
        held = self.names[:2]
        with self.held(*held):
            code, out, err = self.client("upload", "--once")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"^Sent 2 recordings \(.*\); 2 are waiting\.\n")
        self.assertEqual(out.splitlines()[1:], [f"{self.refusal(name)}. {WAITS}" for name in held])


if __name__ == "__main__":
    unittest.main()
