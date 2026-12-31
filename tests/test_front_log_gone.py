"""What takes the log of the windows from the recorded computer beside its server: the deletion of a
stretch, another pairing or none, and thirty days."""

import os
import time
import unittest
from dataclasses import replace
from unittest import mock

from jobos import files, own_files
from jobos.client import deletions, front_log, pairing
from jobos.client import run as client_run
from jobos.client.api import Unreachable
from tests import care_client_support as support
from tests.test_front_log_sent import COUNT, MAIL, NOW, T0, Case

DAY = 24 * 3600


class ADeletion(Case):
    def logged(self, *stretches):
        return [self.log(first, MAIL, ended=last) for first, last in stretches]

    def test_the_client_removes_the_files_of_a_deleted_stretch(self):
        before, _, _, after = self.logged(
            (T0, T0 + 299), (T0 + 300, T0 + 420), (T0 + 430, T0 + 610), (T0 + 611, T0 + 900))
        entry = self.deletion(T0 + 420, T0 + 611)
        cleared = deletions.clear(self.dirs, entry, closed=True)
        self.assertEqual(self.there(), [before, after])
        self.assertFalse(cleared.entry.here)

    def test_a_file_that_was_brought_back_from_a_copy_is_of_its_own_time_alone(self):
        """It has the time of the copying, and no file holds more than its period."""
        kept, _ = self.logged((T0, NOW - 60), (T0 + 600, NOW - 60))
        deletions.clear(self.dirs, self.deletion(T0 + 311, T0 + 800), closed=True)
        self.assertEqual(self.there(), [kept])
        self.loop().step()
        self.assertEqual([(one["from"], one["to"]) for one in self.server.stretches_kept],
                         [(T0, T0 + 310)])

    def test_what_a_feeder_left_that_was_ended_in_a_write_goes_with_any_stretch(self):
        """It names the application that was in front, and nobody reads it. While a recorder can be
        at work, only one that has been there for longer than a write takes."""
        front = client_run.windows_dir(self.dirs)
        front.mkdir(parents=True, exist_ok=True)
        now, old, new = (front / f"now.json{more}" for more in (
            "", ".3tbaa9ux.tmp", ".btvz_lb1.tmp"))
        entry = self.deletion(T0 + 300, T0 + 600)
        for closed, shut, there in ((False, False, [False, True]), (False, True, [False, True]),
                                    (True, False, [False, False])):
            with self.subTest(closed=closed, shut=shut):
                for path, age in ((now, 1), (old, 120), (new, 1)):
                    path.write_text("{}", "utf-8")
                    os.utime(path, (time.time() - age,) * 2)
                deletions.clear(self.dirs, replace(entry, shut=shut), closed)
                self.assertEqual(([old.exists(), new.exists()], now.exists()), (there, True))

    def test_the_command_takes_them_and_the_server_gets_nothing_of_them(self):
        before, *_ = self.logged((T0, T0 + 299), (T0 + 600, T0 + 899), (T0 + 900, NOW - 1))
        self.assertEqual(self.delete("--last", "10m")[0], 0)
        self.assertEqual(self.there(), [before])
        self.loop().step()
        self.assertEqual([one["from"] for one in self.server.stretches_kept], [T0])

    def test_so_go_those_of_a_recording_that_goes_with_the_stretch(self):
        """A recording goes whole, and a look that failed can have cut its log in two."""
        self.recording("v", T0 + 300, T0 + 600)
        before, _, _, after = self.logged(
            (T0, T0 + 299), (T0 + 300, T0 + 310), (T0 + 320, T0 + 599), (T0 + 601, T0 + 800))
        deletions.clear(self.dirs, self.deletion(T0 + 400, T0 + 410), closed=True)
        self.assertEqual((self.there(), self.in_the_ring()), ([before, after], []))

    def test_a_recording_that_stays_keeps_its_log(self):
        """The newest one may be open, and is removed once it is closed."""
        self.recording("v", T0 + 900, T0 + 950)
        kept, _ = self.logged((T0 + 900, T0 + 905), (T0 + 910, T0 + 1000))
        entry = self.deletion(T0 + 910, T0 + 930)
        deletions.clear(self.dirs, entry, closed=False)
        self.assertEqual(self.there(), [kept])
        deletions.clear(self.dirs, self.entry(), closed=True)
        self.assertEqual(self.there(), [])

    def test_nothing_of_the_stretch_is_sent_while_the_command_is_at_work(self):
        """It waits for the recorder to close its files, and the loop makes a pass meanwhile."""
        its, _ = self.logged((T0 + 300, T0 + 600), (T0 + 700, T0 + 900))
        self.deletion(T0 + 300, T0 + 500, ago=0)
        self.loop().step()
        self.assertEqual(([one["from"] for one in self.server.stretches_kept], self.there()),
                         ([T0 + 700], [its]))

    def test_a_stretch_to_the_present_is_kept_back_to_its_end(self):
        its, = self.logged((T0 + 900, NOW - 20))
        self.deletion(T0 + 950, None, ago=0)
        self.loop().step()
        self.assertEqual((self.asked(), self.there()), (0, [its]))

    def test_one_that_the_system_does_not_remove_is_said_and_goes_later(self):
        its, = self.logged((T0 + 300, T0 + 600))
        self.server.refuses = 403, "forbidden", "the owner has to do that"
        with self.in_use(its):
            cleared = deletions.clear(self.dirs, self.deletion(T0 + 300, T0 + 500), closed=True)
            self.assertTrue(cleared.entry.here)
            self.loop().step()
            self.assertTrue(self.entry().here)
            self.assertIn(support.STILL_HERE.format(self.at(T0 + 300), self.at(T0 + 500)),
                          self.command("status")[1])
        self.assertEqual((self.asked(), self.there()), (0, [its]))
        self.loop().step()
        self.assertEqual((self.asked(), self.there(), self.entry().here), (0, [], False))
        # The server has refused the deletion for good, so it stays on the list.
        self.logged((T0 + 300, T0 + 600))
        self.loop().step()
        self.assertEqual((self.asked(), self.there()), (0, []))

    def test_a_recording_that_the_server_had_deleted_takes_its_own_time_with_it(self):
        """Such a deletion names files and has no stretch."""
        name = self.recording("v", T0)
        self.logged((T0, T0 + 200), (T0 + 400, T0 + 500))
        with self.in_use(name):
            deletions.remove_named(self.dirs, name)
        self.assertEqual(deletions.stretches(self.dirs), [])
        self.loop().step()
        self.assertEqual((self.in_the_ring(), self.there()), ([], []))
        self.assertEqual([one["from"] for one in self.server.stretches_kept], [T0 + 400])


class AnotherPairing(Case):
    def test_what_was_in_front_before_it_is_deleted_also_without_a_server(self):
        since = pairing.recorded_since(self.dirs, self.known)
        self.log(since - 1, MAIL)
        kept = self.log(since, COUNT)
        self.server.away = True
        self.recording("v", T0)
        with self.assertRaises(Unreachable):
            self.loop().step()
        self.assertEqual(self.there(), [kept])

    def test_one_that_cannot_be_deleted_does_not_go_to_the_next_server(self):
        """Another program can have it open on Windows, and it is about the earlier job."""
        since = pairing.recorded_since(self.dirs, self.known)
        earlier, _ = self.log(since - 1, MAIL), self.log(since, COUNT)
        with self.in_use(earlier):
            self.loop().step()
        self.assertEqual([one["rows"][0][1] for one in self.server.stretches_kept], [COUNT["app"]])
        self.assertEqual(self.there(), [earlier])

    def test_where_nobody_can_tell_since_when_it_records_nothing_is_deleted(self):
        name = self.log(T0, MAIL)
        with mock.patch.object(pairing, "recorded_since", side_effect=pairing.Undated(22, "no")):
            client_run.drop_windows(self.dirs, self.known)
        self.assertEqual(self.there(), [name])

    def test_leaving_the_job_deletes_what_no_server_gets_any_more(self):
        for words in ((), ("--delete-recordings",)):
            with self.subTest(words):
                pairing.save(self.dirs, self.known)
                self.server.ended = None
                self.server.takes = False
                self.log(T0, MAIL)
                self.assertEqual(self.command("leave", *words)[0], 0)
                self.assertEqual(self.there(), [])

    def test_so_does_the_loop_once_the_server_has_ended_the_pairing(self):
        self.log(T0, MAIL)
        self.server.ended, loop = "revoked", self.loop()
        with self.assertLogs("jobos.client"):
            loop.step()
        self.assertIsNone(pairing.load(self.dirs))
        loop.step()
        self.assertEqual(self.there(), [])


class ThirtyDays(Case):
    def test_a_file_waits_for_thirty_days_and_no_longer(self):
        self.server.away, loop = True, self.loop()
        self.recording("v", T0)
        self.log(NOW - 30 * DAY - 100, MAIL, ended=NOW - 30 * DAY - 1)
        kept = self.log(NOW - 30 * DAY - 99, MAIL, ended=NOW - 30 * DAY)
        with mock.patch.object(pairing, "recorded_since", return_value=0), \
                self.assertRaises(Unreachable):
            loop.step()
        self.assertEqual(self.there(), [kept])

    def test_one_that_cannot_be_deleted_now_ends_no_pass(self):
        name = self.log(NOW - 40 * DAY, MAIL)
        with self.in_use(name):
            self.loop().step()
        self.assertEqual((self.asked(), self.there()), (0, [name]))


class TheList(Case):
    def test_the_files_of_the_log_count_as_recordings(self):
        path = str(self.front / front_log.file_name(T0))
        self.log(T0, MAIL)
        files.write_json(self.front / "now.json", {})
        self.assertEqual({entry.path: entry.what for entry in own_files.walk(self.dirs)
                          if entry.path.startswith(str(self.front))}, {
            str(self.front): own_files.Class.WORKING, path: own_files.Class.RECORDINGS,
            str(self.front / "now.json"): own_files.Class.WORKING})


if __name__ == "__main__":
    unittest.main()
