"""Deliveries after a deletion and beside one: nothing of a deleted stretch comes back, and what
lies outside it is taken as before."""

import hashlib
import io
import threading
import unittest
from unittest import mock

from jobos import ring
from tests.care_records_case import NOW, P, T0, WAIT, Case, Doing, Held, content

DELETED = (200, {"complete": True, "received": 100, "deleted": True})
TAKEN = (201, {"complete": True, "received": 100})


class AfterADeletion(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.name = ring.segment_name(ring.VIDEO, T0 + 120)
        self.bytes = content(self.name)

    def piece(self, client, name: str, data: bytes, first: int, last: int,
              ended: int | None = None):
        """The request that brings the bytes from `first` to `last`, and what is left of its
        body when it is answered."""
        body = io.BytesIO(data[first:last + 1])
        answer = self.service.upload(
            client, name, f"bytes {first}-{last}/{len(data)}", hashlib.sha256(data).hexdigest(),
            last - first + 1, body, None if ended is None else str(ended))
        return answer, body.read()

    def test_a_question_a_piece_and_a_whole_recording_are_turned_away(self):
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.question(self.client, self.name, self.bytes, T0 + 180), DELETED)
        self.assertEqual(self.piece(self.client, self.name, self.bytes, 0, 49, T0 + 180),
                         (DELETED, b""), "the piece is read, so that the connection goes on")
        self.assertEqual(self.request(self.client, self.name, self.bytes, T0 + 180), DELETED)
        self.assertEqual((self.names(self.client), self.held(self.client)), ([], []))

    def test_the_request_that_would_finish_an_upload_is_turned_away(self):
        self.assertEqual(self.piece(self.client, self.name, self.bytes, 0, 49)[0][0], 202)
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.held(self.client), [])
        self.assertEqual(self.piece(self.client, self.name, self.bytes, 50, 99, T0 + 180)[0],
                         DELETED)
        self.assertEqual(self.held(self.client), [])

    def test_a_whole_ring_that_is_sent_again_brings_nothing_back(self):
        sent = [(self.deliver(self.client, T0 + number * P, T0 + number * P + 299, track),
                 T0 + number * P + 299) for number in range(4) for track in "av"]
        kept = [name for name, ended in sent if not T0 + P <= ended - 299 < T0 + 3 * P]
        self.delete(T0 + P, T0 + 3 * P)
        answers = {name: self.request(self.client, name, content(name), ended)
                   for name, ended in sent}
        self.assertEqual({name for name, answer in answers.items() if answer == DELETED},
                         {name for name, _ in sent} - set(kept))
        self.assertEqual({answers[name] == (200, {"complete": True, "received": 100})
                          for name in kept}, {True})
        self.assertEqual(self.held(self.client), sorted(kept))

    def test_a_recording_that_was_removed_is_turned_away_whatever_end_it_reports(self):
        name = self.deliver(self.client, T0, T0 + 150)
        self.delete(T0 + 100, T0 + 200)
        for ended in (T0 + 50, None, T0 + 150):
            with self.subTest(ended=ended):
                self.assertEqual(self.request(self.client, name, content(name), ended), DELETED)
        self.assertEqual(self.held(self.client), [])

    def test_a_recording_without_an_end_is_judged_as_one_that_may_reach_ten_seconds_on(self):
        self.delete(T0 + P + 10, T0 + P + 60)
        self.assertEqual(self.request(self.client, self.name, self.bytes), DELETED)
        self.assertEqual(self.request(self.client, self.name, self.bytes, T0 + 180), TAKEN)
        # An end that cannot be true is none.
        other = ring.segment_name(ring.AUDIO, T0 + 120)
        self.assertEqual(self.request(self.client, other, content(other), T0 - 5), DELETED)

    def test_a_recording_that_the_records_keep_is_complete_whatever_end_it_reports_now(self):
        """The deletion went by the end that is written down, and left it there."""
        name = self.deliver(self.client, T0, T0 + 90)
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.request(self.client, name, content(name)),
                         (200, {"complete": True, "received": 100}))
        self.assertEqual(self.held(self.client), [name])

    def test_a_longer_form_of_a_recording_that_is_kept_is_turned_away_and_the_kept_one_stays(self):
        name = self.deliver(self.client, T0, T0 + 90)
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.piece(self.client, name, content("longer"), 0, 49, T0 + 90)[0][0],
                         202)
        self.assertEqual(self.request(self.client, name, content("longer"), T0 + 150), DELETED)
        self.assertEqual(self.held(self.client), [name], "the piece of it is gone")
        self.assertEqual(self.file(self.client, name).read_bytes(), content(name))
        self.assertEqual(self.store.segment(self.client.id, name)["ended"], T0 + 90)

    def test_a_file_without_a_row_is_gone_when_its_computer_asks_for_it_again(self):
        self.delete(T0 + 100, T0 + 200)
        path = self.file(self.client, self.name)
        path.parent.mkdir(parents=True)
        path.write_bytes(self.bytes)        # as a server leaves it that ends before the row
        self.assertEqual(self.question(self.client, self.name, self.bytes, T0 + 180), DELETED)
        self.assertEqual(self.held(self.client), [])

    def test_a_computer_that_was_paired_anew_stays_covered(self):
        name = self.deliver(self.client, T0, T0 + 150)
        self.delete(T0 + 100, T0 + 200, clients=[self.client.id])
        self.store.leave(self.client.id)
        self.now += 1
        anew, other = self.paired(), self.paired("tower")
        self.assertEqual(self.request(anew, name, content(name), T0 + 50), DELETED, "by its name")
        self.assertEqual(self.request(anew, self.name, self.bytes, T0 + 180), DELETED,
                         "by its time")
        self.assertEqual(self.request(other, name, content(name), T0 + 150), TAKEN)

    def test_a_computer_that_shares_the_name_of_a_covered_one_is_another_computer(self):
        self.delete(T0 + 100, T0 + 200, clients=[self.client.id])
        twin = self.paired()
        self.assertEqual(self.request(twin, self.name, self.bytes, T0 + 180), TAKEN)
        self.assertEqual(self.request(self.client, self.name, self.bytes, T0 + 180), DELETED)

    def test_a_deletion_of_the_whole_job_covers_a_computer_that_is_paired_later(self):
        self.store.add_job("globex")
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.request(self.paired("new"), self.name, self.bytes, T0 + 180),
                         DELETED)
        self.assertEqual(self.request(self.paired("new", job="globex"), self.name, self.bytes,
                                      T0 + 180), TAKEN)

    def test_a_computers_own_deletion_does_not_cover_another_computer(self):
        other = self.paired("tower")
        self.asks(self.client, T0 + 100, T0 + 200)
        self.assertEqual(self.request(self.client, self.name, self.bytes, T0 + 180), DELETED)
        self.assertEqual(self.request(other, self.name, self.bytes, T0 + 180), TAKEN)

    def test_a_computers_own_deletion_leaves_what_an_earlier_pairing_delivered(self):
        name = self.deliver(self.client, T0, T0 + 150)
        self.store.leave(self.client.id)
        anew = self.paired()
        self.assertEqual(self.asks(anew, T0 + 100, T0 + 200)["recordings"], 0)
        self.assertEqual(self.held(self.client), [name])


class BesideADeletion(Case):
    """Requests that have a name in hand when the deletion comes."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.name = ring.segment_name(ring.VIDEO, T0 + 120)
        self.bytes = content(self.name)

    def arriving(self, first: int, last: int, data: bytes | None = None, ended=T0 + 180):
        data = data or self.bytes
        body = Held(data[first:last + 1])
        request = Doing(
            self.service.upload, self.client, self.name, f"bytes {first}-{last}/{len(data)}",
            hashlib.sha256(data).hexdigest(), last - first + 1, body, str(ended))
        self.addCleanup(request.ended)
        self.addCleanup(body.come.set)
        self.assertTrue(body.asked.wait(10))
        return request, body

    def test_a_piece_that_arrives_between_the_entry_and_the_sweep_is_gone_when_it_ends(self):
        request, body = self.arriving(0, 49)
        deleting = Doing(self.delete, T0 + 100, T0 + 200)
        self.assertTrue(deleting.waits(), "the deletion did not wait for the name")
        self.assertEqual(len(self.store.deletions()), 1, "the entry is there")
        body.come.set()
        self.assertTrue(request.ended() and deleting.ended())
        self.assertEqual(request.answer, (202, {"complete": False, "received": 50}))
        self.assertEqual((deleting.answer["unfinished"], self.held(self.client)), (0, []))

    def test_a_request_that_has_left_nothing_yet_is_waited_for_as_well(self):
        """It asked before the deletion was written down and has not begun to write."""
        real, asked, go = self.archive.append, threading.Event(), threading.Event()

        def append(*given):
            asked.set()
            go.wait(WAIT)
            return real(*given)

        with mock.patch.object(self.archive, "append", append):
            data = self.bytes
            request = Doing(self.service.upload, self.client, self.name, "bytes 0-49/100",
                            hashlib.sha256(data).hexdigest(), 50, io.BytesIO(data[:50]))
            self.addCleanup(request.ended)
            self.addCleanup(go.set)
            self.assertTrue(asked.wait(WAIT))
            deleting = Doing(self.delete, T0 + 100, T0 + 200)
            self.assertTrue(deleting.waits(), "the deletion did not know of the request")
            go.set()
            self.assertTrue(request.ended() and deleting.ended())
        self.assertEqual(request.answer[0], 202)
        self.assertEqual((deleting.answer["unfinished"], self.held(self.client)), (0, []))

    def test_a_request_of_a_computer_that_is_not_meant_is_not_waited_for(self):
        self.arriving(0, 99)
        other = self.paired("tower")
        self.assertTrue(Doing(self.delete, T0 + 100, T0 + 200, clients=[other.id]).ended())

    def test_a_delivery_that_ends_while_the_deletion_runs_is_turned_away(self):
        request, body = self.arriving(0, 99)
        deleting = Doing(self.delete, T0 + 100, T0 + 200)
        self.assertTrue(deleting.waits())
        body.come.set()
        self.assertTrue(request.ended() and deleting.ended())
        self.assertEqual(request.answer, DELETED)
        self.assertEqual((self.names(self.client), self.held(self.client)), ([], []))

    def test_a_deletion_does_not_wait_for_a_name_that_it_does_not_cover(self):
        self.arriving(0, 99)
        deleting = Doing(self.delete, T0 + 3 * P, T0 + 4 * P)
        self.assertTrue(deleting.ended())
        self.assertEqual(deleting.answer["unfinished"], 0)

    def test_what_a_refused_one_was_to_replace_stays_with_all_that_the_records_say_of_it(self):
        self.request(self.client, self.name, content("shorter"), T0 + 130)
        self.store.note_sound(self.client.id, "acme", self.name, T0 + 120, "0" * 64, None)
        request, body = self.arriving(0, 99)
        deleting = Doing(self.delete, T0 + 150, T0 + 200)
        self.assertTrue(deleting.waits())
        self.assertEqual(self.names(self.client), [self.name], "it had ended before the stretch")
        body.come.set()
        self.assertTrue(request.ended() and deleting.ended())
        self.assertEqual(request.answer, DELETED)
        self.assertEqual((self.names(self.client), self.held(self.client)),
                         ([self.name], [self.name]))
        self.assertEqual(self.file(self.client, self.name).read_bytes(), content("shorter"))
        self.assertEqual([row["name"] for row in self.store.sound(self.client.id, 0)],
                         [self.name])

    def test_a_stretch_that_is_not_deleted_goes_on_being_recorded(self):
        self.delete(NOW - 60, NOW)
        after = ring.segment_name(ring.VIDEO, NOW)
        self.assertEqual(self.request(self.client, after, content(after), NOW + 60), TAKEN)


if __name__ == "__main__":
    unittest.main()
