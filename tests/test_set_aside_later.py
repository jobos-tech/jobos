"""What an earlier pairing has left in the ring is set aside also when it turns up later.

`jobos client join` moves out of the ring what it finds there. A recording that it did not find lies
in the ring once its volume is attached again, or once the settings name its directory again
(`tests/test_pairing_since.py`). No pass sends it. The pass that meets it sets it aside, and what a
person is told of the ring does not count it as waiting to be sent.
"""

import errno
import os
import shutil
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, pairing, uploader
from jobos.client import run as client_run
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import test_pairing_since as since
from tests.test_files import another_volume

T0, ACME, GLOBEX = since.T0, since.ACME, since.GLOBEX


class MetLater:
    """The tests of the two ways in which `join` does not find the recording (`changes`)."""

    def meets(self):
        """The recording made for acme lies in the ring of a computer that records for globex, and
        beside it one that was made for globex."""
        self.made = self.changes()
        self.new = self.record("v", GLOBEX + 200)
        self.where = client_run.set_aside_dir(self.client_dirs)

    def is_set_aside(self):
        aside = self.set_aside()
        self.assertEqual(list(aside), [self.made])
        self.assertRegex(str(aside[self.made].parent.relative_to(self.where)),
                         r"\A\d{8}T\d{6}-acme\Z", "the job that it was made for")
        self.assertEqual([one.name for one in ring.list_segments(self.volume / "ring")],
                         [self.new])
        self.assertEqual((self.arrived("acme"), self.arrived("globex")), ([], [self.new]))

    def test_the_command_that_uploads_says_where_it_is_now(self):
        self.meets()
        self.assertEqual(self.client("upload", "--once"), (0, (
            "Sent 1 recording (2.0 KB); 0 are waiting.\n"
            f"1 recording that was made before this pairing was moved to {self.where}. Nothing "
            "there is sent to this server.\n"), ""))
        self.is_set_aside()
        self.assertEqual(self.client("upload", "--once")[1],
                         "Sent 0 recordings (0 bytes); 0 are waiting.\n")

    def test_the_loop_says_it_in_its_log(self):
        self.meets()
        loop = client_run._Loop(self.client_dirs, 15.0, 0.0)
        self.addCleanup(loop.close)
        with self.assertLogs("jobos.client", "INFO") as logged:
            loop.step()
        self.assertEqual(logged.output, [
            "INFO:jobos.client:sent 1 segment, 2000 bytes; 0 waiting",
            "INFO:jobos.client:moved 1 segment that was recorded before this pairing to "
            f"{self.where}; nothing there is sent"])
        self.is_set_aside()
        with self.assertNoLogs("jobos.client", "INFO"):
            loop.step()

    def test_the_server_is_told_of_the_ring_without_it(self):
        self.meets()
        with mock.patch.object(files, "move", side_effect=OSError(errno.EIO, "no")):
            self.client("upload", "--once")
        store = Store(server_run.store_path(self.server_dirs))
        self.addCleanup(store.close)
        [told] = [client.status["ring"] for client in store.clients() if client.job == "globex"]
        self.assertEqual(told, {"segments": 1, "bytes": 2000, "oldest": GLOBEX + 200,
                                "newest": GLOBEX + 200})

    def test_the_pass_after_the_recorders_end_does_it_as_well(self):
        self.meets()
        with self.assertLogs("jobos.client", "INFO") as logged:
            client_run.deliver_the_rest(self.client_dirs)
        self.assertEqual(logged.output, [
            "INFO:jobos.client:moved 1 segment that was recorded before this pairing to "
            f"{self.where}; nothing there is sent"])
        self.is_set_aside()


class OnAVolumeThatWasAway(MetLater, since.AnotherJob):
    changes = since.AnotherJob.the_volume_is_away


class OnAnotherVolumeThatWasAway(MetLater, since.AnotherJob):
    """As a volume is: a file system of its own, from which no file can be renamed into the
    person's home."""

    def setUp(self):
        super().setUp()
        another_volume(self, self.volume)
        # The machine that runs the tests can have less room than that.
        self.enterContext(mock.patch.object(client_run, "KEEP_FREE", 0))

    changes = since.AnotherJob.the_volume_is_away


class InADirectoryThatTheSettingsNameAgain(MetLater, since.AnotherJob):
    changes = since.AnotherJob.the_settings_name_another


class JoinFromAnotherVolume(since.AnotherJob):
    def test_join_sets_aside_what_is_on_a_volume_of_its_own(self):
        another_volume(self, self.volume)
        self.enterContext(mock.patch.object(client_run, "KEEP_FREE", 0))
        made = self.record("v", T0)
        self.assertEqual(self.client("leave")[0], 0)
        code, out, err = self.join("globex")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("1 recording (2.0 KB) that was made for acme and never sent was moved to ",
                      out)
        self.assertEqual(list(self.set_aside()), [made])


class Later(since.TheMoment):
    """A computer that has recorded for acme from `ACME` on, and for globex from T0 on."""

    def setUp(self):
        super().setUp()
        self.pairs(at=T0, job={"slug": "globex", "name": "Globex"})
        self.where = client_run.set_aside_dir(self.dirs)

    def left(self, track="v", start=T0 - 300, **how):
        """A recording that was made for acme and lies in the ring."""
        return self.recording(track, start, **{"ended": start + 60, **how})

    def passes(self, **how):
        """One pass, and what it did."""
        with mock.patch.object(client_run.Api, "status"):
            return client_run.uploader_for(self.dirs, client_run.Api(
                self.known.server, self.known.token)).run_once(**how)

    def empty_the_directory(self):
        """Have nothing set aside, and no directory for it."""
        for path in self.where.iterdir():
            shutil.rmtree(path)

    def aside_now(self):
        """The names of what is set aside, by the job in the name of the directory."""
        found = {}
        for path in sorted(self.where.rglob("*")):
            if path.is_file():
                found.setdefault(path.parent.name.partition("-")[2], []).append(path.name)
        return found


class WhatIsMoved(Later):
    def test_what_is_closed_and_began_before_the_pairing(self):
        left = [self.left("a"), self.left("v", T0 - 600), self.left("v")]
        own = self.recording("v", T0)
        done = self.passes()
        self.assertEqual((sorted(done.aside), done.sent, done.waiting), (sorted(left), [own], 0))
        self.assertEqual((self.aside_now(), self.in_the_ring()), ({"acme": sorted(left)}, [own]))

    def test_what_a_pass_meets_gets_one_directory_for_each_job(self):
        """However long the pass takes."""
        for start in (ACME - 600, ACME - 300, ACME, ACME + 300):
            self.left("v", start)
        move = files.move

        def an_hour_later(*how, **more):
            clock.now += 3600
            return move(*how, **more)

        clock = since.PairedAt(T0 + 600)
        clock.gmtime, clock.strftime, clock.monotonic = time.gmtime, time.strftime, time.monotonic
        with mock.patch.object(client_run, "time", clock), \
                mock.patch.object(files, "move", an_hour_later):
            self.passes()
        self.assertEqual(sorted(path.name for path in self.where.iterdir()),
                         ["20260314T102500-acme", "20260314T102500-unknown"])

    def test_the_newest_waits_until_it_has_been_still_for_a_minute(self):
        left = self.left(ended=time.time() - 30)
        self.assertEqual((self.passes().aside, self.in_the_ring()), ([], [left]))
        self.assertEqual(self.passes(quiet=0.0).aside, [left], "no recorder writes it")

    def test_one_that_the_recorder_has_open_stays(self):
        """Its file can have been still for longer: the encoder writes when it has something."""
        left = self.left()
        with mock.patch.object(uploader, "being_written", return_value={"v": T0 - 300}):
            self.assertEqual((self.passes().aside, self.in_the_ring()), ([], [left]))
        with mock.patch.object(uploader, "being_written", return_value={"v": T0 + 300}):
            self.assertEqual(self.passes().aside, [left])

    def test_one_that_holds_nothing_is_removed(self):
        self.left(size=len(ring.CLUSTER))
        name = self.left("a")
        (self.root / name).write_bytes(b"a header")
        os.utime(self.root / name, (T0, T0))
        done = self.passes()
        self.assertEqual((done.aside, self.in_the_ring()), ([ring.segment_name("v", T0 - 300)], []))

    def test_one_that_a_server_has_is_not_kept_twice(self):
        """It was delivered to the server of the job that it was made for."""
        left, newest = self.left("v", T0 - 600), self.left("v")
        for name in (left, newest):
            info = os.stat(self.root / name)
            marks = files.read_json(client_run.uploaded_file(self.dirs), default={})
            files.write_json(client_run.uploaded_file(self.dirs), {
                **marks, name: [info.st_size, int(info.st_mtime * 1_000_000)]})
        self.assertEqual((self.passes().aside, self.in_the_ring()), ([], [newest]))

    def test_a_pass_that_has_used_its_time_leaves_the_rest_to_the_next(self):
        left = [self.left("v", T0 - 900), self.left("v", T0 - 600), self.left("v")]
        self.assertEqual(self.passes(budget_seconds=0).aside, [])
        self.assertEqual(self.passes(budget_seconds=60).aside, left)

    def test_what_is_recorded_for_the_pairing_is_sent_first(self):
        self.left()
        own, order = self.recording("v", T0), []
        send, move = uploader.Uploader._send, files.move
        with mock.patch.object(uploader.Uploader, "_send", lambda which, one: (
                order.append(one.name), send(which, one))[1]), \
                mock.patch.object(files, "move", lambda *how, **more: (
                    order.append("moved"), move(*how, **more))[1]):
            self.passes()
        self.assertEqual(order, [own, "moved"])


class BesideADeletion(Later):
    def test_one_that_a_deletion_holds_is_left_to_it(self):
        left = self.left()
        deletions.add(self.dirs, T0 - 300, T0 - 200, self.known)
        self.assertEqual((self.passes().aside, self.in_the_ring()), ([], [left]))

    def test_so_is_one_whose_deletion_is_written_down_while_the_pass_runs(self):
        left, own = self.left(), self.recording("v", T0)
        self.server.when[own] = lambda: deletions.add(self.dirs, T0 - 300, T0 - 200, self.known)
        done = self.passes()
        self.assertEqual((done.sent, done.aside, self.in_the_ring()), ([own], [], [left, own]))

    def test_it_is_deleted_where_it_was_set_aside(self):
        self.left()
        self.passes()
        self.assertEqual(self.delete("--from", "2026-03-14T10:10:00Z", "--to",
                                     "2026-03-14T10:11:00Z")[0], 0)
        self.assertEqual(self.aside_now(), {})


class WhatCannotBeMoved(Later):
    """It stays where it is, and is still not sent."""

    def setUp(self):
        super().setUp()
        self.left_in_use, self.other = self.left("v", T0 - 600), self.left("v")
        move, self.refuses = files.move, OSError(errno.EIO, "Input/output error", "the disk")

        def refused(source, target, **how):
            if Path(source).name == self.left_in_use and self.refuses:
                raise self.refuses
            return move(source, target, **how)

        self.enterContext(mock.patch.object(files, "move", refused))

    def test_the_rest_is_moved_and_no_directory_is_left_for_nothing(self):
        done = self.passes()
        self.assertEqual((done.aside, done.unmoved), ([self.other], self.refuses))
        self.assertEqual((done.sent, self.server.kept, self.in_the_ring()),
                         ([], {}, [self.left_in_use]))
        self.assertEqual(self.aside_now(), {"acme": [self.other]})
        files.patiently(self.empty_the_directory)
        self.passes()
        self.assertEqual(list(self.where.iterdir()), [])
        self.refuses = None
        self.assertEqual(self.passes().aside, [self.left_in_use])

    def test_two_gigabytes_stay_free_where_it_has_to_be_copied(self):
        another_volume(self, self.root)
        self.refuses = None
        for free, moved in ((2 * 1024 ** 3 + 1999, []),
                            (2 * 1024 ** 3 + 2000, [self.left_in_use, self.other])):
            with self.subTest(free), mock.patch.object(files.shutil, "disk_usage",
                                                       return_value=SimpleNamespace(free=free)):
                self.assertEqual(self.passes().aside, moved)

    def test_the_log_says_it_once_for_each_reason(self):
        said = ("WARNING:jobos.client:a segment that was recorded before this pairing cannot be "
                "set aside: {}; it stays where it is and is not sent")
        broken, denied = self.refuses, PermissionError(13, "Permission denied", "the disk")
        loop = self.loop()
        with self.assertLogs("jobos.client", "WARNING") as logged:
            for self.refuses in (broken, broken, denied, None, denied):
                self.left("v", T0 - 600)
                loop.step()
        self.assertEqual(logged.output, [
            said.format(f"the disk cannot be used: {why}")
            for why in ("Input/output error", "Permission denied", "Permission denied")])

    def test_the_command_that_uploads_says_it(self):
        self.assertEqual(self.command("upload", "--once"), (0, (
            "Sent 0 recordings (0 bytes); 0 are waiting.\n"
            f"1 recording that was made before this pairing was moved to {self.where}. Nothing "
            "there is sent to this server.\n"
            "A recording that was made before this pairing is not sent and could not be set aside: "
            "the disk cannot be used: Input/output error. The recorder tries it again while it "
            "runs.\n"), ""))

    def test_one_that_is_gone_by_then_is_no_failure(self):
        """The recorder makes room in a full ring, and a person deletes recordings."""
        self.refuses = FileNotFoundError(errno.ENOENT, "No such file or directory", "the disk")
        done = self.passes()
        self.assertEqual((done.aside, done.unmoved), ([self.other], None))


class ForWhichJob(Later):
    def named_by(self, start=T0 - 300):
        self.left("v", start)
        self.passes()
        [job] = self.aside_now()
        return job

    def says(self, **changed):
        files.write_json(pairing.recorded_for_file(self.dirs), {
            **files.read_json(pairing.recorded_for_file(self.dirs)), **changed})

    def test_the_one_that_this_computer_recorded_for_before(self):
        self.assertEqual(self.named_by(ACME), "acme")

    def test_one_from_before_that_as_well_is_not_known(self):
        self.assertEqual(self.named_by(ACME - 1), "unknown")

    def test_nor_is_it_where_the_note_does_not_tell_it(self):
        for before in (None, "acme", {}, {"job": "acme", "since": ACME},
                       {"server": self.known.server, "job": "acme"},
                       {"server": self.known.server, "job": "acme", "since": True},
                       {"server": self.known.server, "job": "../acme", "since": ACME}):
            with self.subTest(before):
                self.says(before=before)
                self.assertEqual(self.named_by(), "unknown")
                files.patiently(self.empty_the_directory)

    def test_nor_where_the_note_is_damaged(self):
        """The time of its file says then since when the recordings are the pairing's."""
        note = pairing.recorded_for_file(self.dirs)
        for text in ("", "[]", '"acme"'):
            with self.subTest(text):
                note.write_text(text, encoding="utf-8")
                os.utime(note, (T0, T0))
                self.assertEqual(self.named_by(), "unknown")
                files.patiently(self.empty_the_directory)

    def test_a_pairing_for_the_same_job_keeps_it(self):
        self.pairs(at=T0 + 600, client="c_another")
        self.assertEqual(self.named_by(), "acme")

    def test_a_note_of_an_earlier_jobos_tells_it_from_the_time_of_its_file_on(self):
        note = pairing.recorded_for_file(self.dirs)
        for start, job in ((T0 - 1, "unknown"), (T0, "acme")):
            with self.subTest(job):
                files.write_json(note, {"server": self.known.server, "job": "acme"})
                os.utime(note, (T0, T0))
                self.pairs(at=T0 + 600)
                self.assertEqual(self.named_by(start), job)
                files.patiently(self.empty_the_directory)


class WhatAPersonIsTold(Later):
    def ring_line(self):
        code, out, err = self.command("status")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        [at] = [number for number, line in enumerate(lines) if " in the ring at " in line]
        return lines[at:-1]

    def test_status_does_not_count_it_as_waiting(self):
        self.left()
        self.left("a")
        self.recording("v", T0)
        self.assertEqual(self.ring_line(), [
            f"3 recordings (6.0 KB) in the ring at {self.root}, 1 still to be delivered.",
            "2 of these are from before this pairing. They are not sent, and the recorder sets "
            "them aside while it runs."])

    def test_status_of_a_ring_that_holds_nothing_else(self):
        self.left()
        self.assertEqual(self.ring_line(), [
            f"1 recording (2.0 KB) in the ring at {self.root}, none still to be delivered.",
            "1 of these is from before this pairing. It is not sent, and the recorder sets it "
            "aside while it runs."])

    def test_status_says_nothing_of_it_without_one(self):
        self.recording("v", T0)
        self.assertEqual(self.ring_line(), [
            f"1 recording (2.0 KB) in the ring at {self.root}, 1 still to be delivered."])

    def test_status_says_why_nothing_is_sent_where_nobody_can_tell(self):
        self.left()
        pairing.recorded_for_file(self.dirs).unlink()
        self.assertEqual(self.ring_line(), [
            f"1 recording (2.0 KB) in the ring at {self.root}, 1 still to be delivered.",
            f"Nothing is sent: {pairing.recorded_for_file(self.dirs)} cannot be used: it is not "
            "there. It says since when this computer records for its job, and nothing is sent "
            f"without it. {since.AGAIN}."])

    def test_leave_does_not_wait_for_it(self):
        self.left()
        with mock.patch.object(files, "move", side_effect=OSError(errno.EIO, "no")):
            code, out, err = self.command("leave")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("Delivering the last recordings first", out)
        self.assertIn(f"1 recording (2.0 KB) that was not sent is still in {self.root}. `jobos "
                      "client leave --delete-recordings` deletes it.", out)


if __name__ == "__main__":
    unittest.main()
