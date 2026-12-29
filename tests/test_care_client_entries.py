"""The deletions that a recorded computer keeps, and what it removes of their stretches."""

import json
import re
import threading
import time
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, uploader
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW
DAY = 86400


class TheEntry(support.Computer):
    def test_it_says_what_was_asked_for_when_and_for_which_pairing(self):
        made = deletions.add(self.dirs, T0, T0 + 60, self.known)
        self.assertRegex(made.id, r"\A[0-9a-f]{32}\Z")
        self.assertEqual((made.first, made.last, made.asked), (T0, T0 + 60, NOW))
        self.assertEqual((made.server, made.client, made.job),
                         (self.known.server, self.known.client, self.known.job))
        self.assertEqual((made.here, made.request), (True, deletions.WAITING))
        self.assertEqual(deletions.entries(self.dirs), [made])

    def test_two_have_identifiers_of_their_own(self):
        made = [deletions.add(self.dirs, T0, None, self.known) for _ in range(2)]
        self.assertNotEqual(made[0].id, made[1].id)
        self.assertEqual(deletions.entries(self.dirs), made)

    def test_a_computer_that_is_not_paired_has_nobody_to_ask(self):
        made = deletions.add(self.dirs, T0, None, None)
        self.assertEqual((made.server, made.client, made.job, made.request),
                         (None, None, None, None))
        self.assertEqual(deletions.waiting(self.dirs), [])

    def test_the_token_of_the_pairing_is_not_in_it(self):
        deletions.add(self.dirs, T0, None, self.known)
        said = deletions.deletions_file(self.dirs).read_text(encoding="utf-8")
        self.assertNotIn(self.known.token, said)

    def test_those_whose_request_waits_are_given_to_whoever_asks(self):
        waits = self.deletion(T0, T0 + 60)
        self.deletion(T0, T0 + 60, request=deletions.DONE)
        self.deletion(T0, T0 + 60, request=deletions.CLOSED, closed=NOW)
        self.assertEqual(deletions.waiting(self.dirs), [waits])

    def test_nothing_is_kept_where_nothing_was_asked_for(self):
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual(deletions.waiting(self.dirs), [])
        self.assertEqual(deletions.covered(self.dirs), set())

    def test_what_a_newer_jobos_adds_is_not_read_and_a_list_with_no_entry_in_it_is_none(self):
        kept = deletions.add(self.dirs, T0, None, self.known)
        path = deletions.deletions_file(self.dirs)
        [written] = json.loads(path.read_text(encoding="utf-8"))
        files.write_json(path, [dict(written, sooner=True)])
        self.assertEqual(deletions.entries(self.dirs), [kept])
        for other in ([7, written], [{}, written], [written, {"id": "x"}], {"id": "x"}, 7, None):
            with self.subTest(other):
                files.write_json(path, other)
                with self.assertRaises(OSError):
                    deletions.entries(self.dirs)

    def test_a_change_leaves_what_another_program_changed_since(self):
        """The command and the upload loop each know the entry as they read it."""
        read = self.deletion(T0, None)
        deletions.note(self.dirs, read, request=deletions.DONE, answer={"recordings": 1})
        changed = deletions.note(self.dirs, read, last=NOW)
        self.assertEqual((changed.request, changed.last), (deletions.DONE, NOW))
        self.assertEqual(self.entry(), changed)

    def test_a_change_of_one_that_is_kept_no_longer_does_not_bring_it_back(self):
        gone = self.deletion(T0, T0 + 60)
        deletions.note(self.dirs, gone, here=False, request=deletions.DONE)
        self.assertEqual(deletions.entries(self.dirs), [])
        changed = deletions.note(self.dirs, gone, here=False)
        self.assertEqual((changed.id, changed.here), (gone.id, False))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_two_programs_that_write_at_once_lose_nothing_of_each_other(self):
        def many():
            for _ in range(10):
                deletions.add(self.dirs, T0, None, self.known)

        threads = [threading.Thread(target=many) for _ in range(3)]
        # The tries for the lock are made in real time here, with patience for a busy computer.
        with mock.patch.object(deletions, "time", time), \
                mock.patch.object(deletions, "LOCK_SECONDS", 60):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(60)
        self.assertEqual(len(deletions.entries(self.dirs)), 30)

    def test_entries_that_another_program_does_not_give_up_are_said_to_be_held(self):
        with deletions._alone(self.dirs), self.assertRaises(OSError) as caught:
            deletions.add(self.dirs, T0, None, self.known)
        self.assertEqual((caught.exception.filename, caught.exception.strerror),
                         (str(deletions.deletions_file(self.dirs)), "another program holds it"))
        self.assertGreaterEqual(self.clock.now - NOW, deletions.LOCK_SECONDS)
        deletions.add(self.dirs, T0, None, self.known)      # and can be had once it is free


class HowLongItIsKept(support.Computer):
    def kept(self, **more):
        """Whether a deletion that stands like this is kept."""
        files.remove(deletions.deletions_file(self.dirs))
        self.deletion(T0, T0 + 60, **more)
        return bool(deletions.entries(self.dirs))

    def test_until_nothing_is_left_to_do(self):
        """The server has carried it out by then, and turns away what still turns up. It has also
        deleted the time of the recordings that an entry names."""
        for more in ({"request": deletions.DONE}, {"request": None, "names": ["v-1.mkv"]}):
            with self.subTest(more):
                self.assertTrue(self.kept(here=True, **more))
                self.assertFalse(self.kept(here=False, **more))
        self.assertTrue(self.kept(here=False, request=deletions.WAITING))

    def test_for_good_where_no_server_has_carried_it_out(self):
        """The list alone knows of it then: of one that was refused, for whatever reason, and of one
        that was made while the computer was not paired."""
        for reason in (*deletions.FOR_GOOD, deletions.NOT_SERVED, deletions.UNPAIRED):
            with self.subTest(reason):
                self.assertTrue(self.kept(here=False, request=deletions.CLOSED, reason=reason,
                                          closed=NOW - 1000 * DAY))
        self.assertTrue(self.kept(here=False, request=None))


class WhatAStretchHolds(support.Computer):
    """The recordings on the computer that a deletion of a stretch removes."""

    def held(self, first, last=None):
        return [one.path.name for one in deletions.held(self.dirs, first, last)]

    def test_a_closed_recording_goes_by_the_end_that_the_server_would_be_told(self):
        one = self.recording("v", T0, ended=T0 + 60)
        self.recording("v", T0 + 300)
        self.assertEqual(self.held(T0 + 60, T0 + 120), [one])
        self.assertEqual(self.held(T0 + 61, T0 + 120), [], "it ended before the stretch began")

    def test_the_newest_of_a_track_may_reach_ten_seconds_past_its_period(self):
        """Its writer may still have it open, so nobody knows when it ends."""
        self.recording("v", T0, ended=T0 + 60)
        newest = self.recording("v", T0 + 300, ended=T0 + 310)
        reach = T0 + 610
        self.assertEqual(self.held(reach, reach + 60), [newest])
        self.assertEqual(self.held(reach + 1, reach + 60), [])
        [found] = deletions.held(self.dirs, reach)
        self.assertEqual((found.ended, found.until), (None, T0 + 310), "as far as its file tells")

    def test_each_track_has_a_newest_of_its_own(self):
        self.recording("v", T0 + 300)
        sound = self.recording("a", T0, ended=T0 + 60)
        self.assertEqual(self.held(T0 + 100, T0 + 200), [sound])

    def test_without_an_end_it_holds_everything_from_its_first_moment_on(self):
        self.recording("v", T0, ended=T0 + 299)
        names = [self.recording("v", T0 + 300 * number) for number in range(1, 4)]
        self.assertEqual(self.held(T0 + 300), names)

    def test_a_file_that_was_never_closed_ends_where_its_packets_do(self):
        """As for the delivery: the time of its last write is that of its making."""
        one = self.recording("v", T0, ended=T0)
        self.recording("v", T0 + 300)
        with mock.patch.object(uploader, "recorded_seconds", return_value=99.5) as read:
            self.assertEqual(self.held(T0 + 100, T0 + 200), [one])
            self.assertEqual(self.held(T0 + 101, T0 + 200), [])
            [found] = deletions.held(self.dirs, T0 + 100, T0 + 200)
        self.assertEqual({call.args[0] for call in read.call_args_list}, {self.root / one})
        self.assertEqual((found.until, int(found.written)), (T0 + 100, T0))

    def test_what_was_set_aside_is_found_with_the_job_that_it_was_made_for(self):
        """All of it was closed when it was moved, also the newest of its track."""
        where, other = self.aside("globex"), self.aside("one-more", "20260313T090000")
        one = self.recording("v", T0, ended=T0 + 60, where=where)
        two = self.recording("v", T0 + 60, where=other)
        mine = self.recording("v", T0 + 120)
        found = deletions.held(self.dirs, T0 + 60, T0 + 180)
        self.assertEqual([(held.path, held.job) for held in found],
                         [(where / one, "globex"), (other / two, "one-more"),
                          (self.root / mine, None)])
        self.assertEqual(found[0].ended, T0 + 60)
        self.assertEqual(self.held(T0 + 61, T0 + 62), [two], "it ended by then")

    def test_what_is_no_recording_is_not_found(self):
        where = self.aside()
        (where / "notes.txt").write_text("mine", encoding="utf-8")
        (where.parent / "a file").write_text("mine", encoding="utf-8")
        (self.root / "status.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.held(0), [])
        client_run.set_aside_dir(self.dirs).rename(self.home / "elsewhere")
        client_run.set_aside_dir(self.dirs).write_text("in the way", encoding="utf-8")
        self.assertEqual(self.held(0), [])


class WhatIsRemoved(support.Computer):
    def test_what_holds_a_moment_goes_and_what_lies_beside_it_stays(self):
        where = self.aside()
        before = self.recording("v", T0, ended=T0 + 299)
        self.recording("v", T0 + 300)
        self.recording("a", T0 + 300)
        self.recording("v", T0 + 300, where=where)
        after = [self.recording(track, T0 + 600) for track in "av"]
        done = deletions.clear(self.dirs, self.deletion(T0 + 300, T0 + 600), closed=False)
        self.assertEqual((done.entry.here, done.kept, done.failed), (False, [], []))
        self.assertEqual([one.path.name for one in done.removed],
                         [ring.segment_name(track, T0 + 300) for track in "avv"])
        self.assertEqual(self.in_the_ring(), [before, *after])
        self.assertEqual(ring.list_segments(where), [])

    def test_a_file_that_its_writer_may_have_open_is_kept(self):
        self.recording("v", T0)
        newest = [self.recording(track, T0 + 300) for track in "av"]
        done = deletions.clear(self.dirs, self.deletion(T0, None), closed=False)
        self.assertEqual(self.in_the_ring(), newest)
        self.assertEqual(([one.path.name for one in done.kept], done.failed), (newest, []))
        self.assertEqual((done.entry.here, done.entry.last), (True, None),
                         "and the stretch goes on")
        done = deletions.clear(self.dirs, done.entry, closed=True)
        self.assertEqual((self.in_the_ring(), done.kept, done.failed), ([], [], []))
        self.assertFalse(done.entry.here)

    def test_a_stretch_whose_end_is_known_keeps_it(self):
        self.recording("v", T0)
        entry = self.deletion(T0, T0 + 60)
        self.assertEqual(deletions.clear(self.dirs, entry, closed=True).entry.last, T0 + 60)

    def test_it_writes_no_end_of_a_stretch_to_the_present(self):
        """The command that asked does, or whoever goes on with the deletion in its place, before
        anything is removed."""
        self.recording("v", T0)
        entry = self.deletion(T0, None)
        for closed in (False, True):
            self.assertIsNone(deletions.clear(self.dirs, entry, closed=closed).entry.last)

    def test_one_that_is_in_use_is_named_and_stays_to_be_removed(self):
        used, other = self.recording("v", T0), self.recording("v", T0 + 300)
        entry = self.deletion(T0, NOW)
        with self.in_use(used):
            done = deletions.clear(self.dirs, entry, closed=True)
        [(one, error)] = done.failed
        self.assertEqual((one.path, str(error)[:20], done.kept),
                         (self.root / used, "[Errno 13] in use: '", []))
        self.assertEqual([one.path.name for one in done.removed], [other])
        self.assertEqual((done.entry.here, done.entry.last, self.in_the_ring()),
                         (True, NOW, [used]))
        done = deletions.clear(self.dirs, done.entry, closed=False)
        self.assertEqual((self.in_the_ring(), done.entry.here), ([], False),
                         "it is the newest of its track now, and its writer had closed it")

    def test_one_in_use_goes_though_it_became_the_newest_of_its_track_since(self):
        """It was known to be closed when it was tried. Another deletion took the later one."""
        used, later = self.recording("v", T0), self.recording("v", T0 + 300)
        with self.in_use(used):
            done = deletions.clear(self.dirs, self.deletion(T0, T0 + 60), closed=False)
        files.remove(self.root / later)
        self.assertEqual(self.in_the_ring(), [used])
        done = deletions.clear(self.dirs, done.entry, closed=False)
        self.assertEqual((self.in_the_ring(), done.entry.here), ([], False))

    def test_the_two_lists_of_the_ring_name_nothing_that_is_gone(self):
        """Neither what is removed now nor what had left the ring before."""
        gone, kept = self.recording("a", T0), self.recording("a", T0 + 300)
        earlier = ring.segment_name("a", T0 - 300)
        uploaded, tracks = client_run.uploaded_file(self.dirs), self.root / "tracks.json"
        marks = {name: [2000, 1] for name in (earlier, gone, kept)}
        sides = {name: {"far": 1, "near": 2, "size": 3, "mtime": 4}
                 for name in (earlier, gone, kept)}
        files.write_json(uploaded, marks)
        files.write_json(tracks, sides)
        deletions.clear(self.dirs, self.deletion(T0, T0 + 300), closed=False)
        self.assertEqual(json.loads(uploaded.read_text()), {kept: marks[kept]})
        self.assertEqual(json.loads(tracks.read_text()), {kept: sides[kept]})

    def test_a_list_that_names_nothing_that_is_gone_is_not_written(self):
        kept = self.recording("v", T0 + 300)
        uploaded = client_run.uploaded_file(self.dirs)
        files.write_json(uploaded, {kept: [2000, 1]})
        entry = self.deletion(T0, T0 + 60)
        with mock.patch.object(files, "write_json", wraps=files.write_json) as writes:
            deletions.clear(self.dirs, entry, closed=False)
        self.assertEqual([call.args[0] for call in writes.call_args_list],
                         [deletions.deletions_file(self.dirs)])
        self.assertFalse((self.root / "tracks.json").exists())


class TheRequest(support.Computer):
    """`POST /v1/delete`, as the client makes it."""

    def test_its_address_and_its_body(self):
        entry = self.deletion(T0, T0 + 60)
        api = client_run.Api(self.known.server, self.known.token)
        with mock.patch.object(client_run.Api, "_send", return_value=(200, b'{"number": 1}')
                               ) as sent:
            self.assertEqual(api.delete(entry.id, T0, T0 + 60), {"number": 1})
        method, path, body, headers = sent.call_args.args
        self.assertEqual((method, path, json.loads(body)),
                         ("POST", "/v1/delete", {"id": entry.id, "from": T0, "to": T0 + 60}))
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertTrue(re.fullmatch("Bearer .+", headers["Authorization"]))


if __name__ == "__main__":
    unittest.main()
