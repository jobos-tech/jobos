"""The lock of a recording's name: one request of a delivery, and the removal of a file, have the
name for themselves from the first look to the row."""

import hashlib
import io
import unittest

from jobos import ring
from jobos.server import retention
from tests.care_records_case import NOW, P, T0, Case, Doing, Held, content


class OneNameAtATime(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.name = ring.segment_name(ring.VIDEO, T0)
        self.bytes = content(self.name)

    def arriving(self, client=None):
        """A request whose bytes are on their way: the thread that serves it, and the body."""
        body = Held(self.bytes)
        request = Doing(self.request, client or self.client, self.name, self.bytes, source=body)
        self.addCleanup(request.ended)
        self.addCleanup(body.come.set)
        self.assertTrue(body.asked.wait(10))
        return request, body

    def test_a_question_waits_for_the_piece_that_arrives_and_finds_the_recording_complete(self):
        request, body = self.arriving()
        question = Doing(self.question, self.client, self.name, self.bytes)
        self.assertTrue(question.waits(), question.answer)
        body.come.set()
        self.assertTrue(request.ended() and question.ended())
        self.assertEqual(request.answer, (201, {"complete": True, "received": 100}))
        self.assertEqual(question.answer, (200, {"complete": True, "received": 100}))

    def test_two_requests_that_bring_the_same_recording_make_one_delivery_of_it(self):
        first, body = self.arriving()
        second = Doing(self.request, self.client, self.name, self.bytes)
        self.assertTrue(second.waits(), second.answer)
        body.come.set()
        self.assertTrue(first.ended() and second.ended())
        self.assertEqual((first.answer[0], second.answer[0]), (201, 200))
        self.assertEqual([row["arrival"] for row in self.store.arrived(0, 10)], [1])
        self.assertEqual(self.file(self.client, self.name).read_bytes(), self.bytes)

    def test_the_row_is_written_before_another_request_for_the_name_looks(self):
        looked = []
        real = self.store.record_segment

        def slow(*given, **named):
            question = Doing(self.question, self.client, self.name, self.bytes)
            looked.append((question, question.waits()))
            return real(*given, **named)

        self.store.record_segment = slow
        self.request(self.client, self.name, self.bytes)
        [(question, waited)] = looked
        self.assertTrue(question.ended())
        self.assertEqual((waited, question.answer),
                         (True, (200, {"complete": True, "received": 100})))

    def test_a_request_for_another_name_is_not_held_up_by_a_long_one(self):
        self.arriving()

        def others():
            for second in range(1, 500):
                name = ring.segment_name(ring.VIDEO, T0 + second)
                self.question(self.client, name, self.bytes)
            self.deliver(self.client, T0 + P)
            self.deliver(self.client, T0, track=ring.AUDIO)

        self.assertTrue(Doing(others).ended(), "another name waited for this one")

    def test_the_same_name_of_another_computer_is_another_name(self):
        self.arriving()
        other = self.paired("tower")
        request = Doing(self.request, other, self.name, self.bytes)
        self.assertTrue(request.ended())
        self.assertEqual(request.answer[0], 201)

    def test_a_removal_waits_for_the_request_that_delivers_the_name(self):
        request, body = self.arriving()
        removal = Doing(self.archive.remove, "acme", self.client.id, self.name)
        self.assertTrue(removal.waits(), "nothing kept the removal from the file")
        body.come.set()
        self.assertTrue(request.ended() and removal.ended())
        self.assertEqual(removal.answer, 100, "what was removed is the file that arrived")

    def test_no_lock_is_left_of_a_name_that_nobody_has_in_hand(self):
        first, body = self.arriving()
        second = Doing(self.question, self.client, self.name, self.bytes)
        self.assertTrue(second.waits())
        self.assertEqual(list(self.archive._locks), [(self.client.id, self.name)])
        body.come.set()
        self.assertTrue(first.ended() and second.ended())
        with self.assertRaises(KeyError), self.archive.locked(self.client.id, self.name):
            raise KeyError
        self.assertEqual(self.archive._locks, {})


class OldVideo(Case):
    """The pass that deletes old video, beside deliveries of the same names."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.name = self.deliver(self.client, T0)
        self.now = NOW + 40 * 86400

    def again(self):
        """The recording is delivered again, with other bytes."""
        data = content("again")
        return self.service.upload(
            self.client, self.name, f"bytes 0-{len(data) - 1}/{len(data)}",
            hashlib.sha256(data).hexdigest(), len(data), io.BytesIO(data))

    def is_kept(self):
        self.assertEqual(self.file(self.client, self.name).read_bytes(), content("again"))
        self.assertIsNone(self.store.segment(self.client.id, self.name)["pruned_at"])

    def test_one_delivered_again_after_the_pass_read_its_row_keeps_its_file_and_its_row(self):
        real = self.store.kept

        def read(track, before):
            rows = real(track, before)
            self.assertEqual(self.again()[0], 201)
            return rows

        self.store.kept = read
        # The clock stands still, so the two deliveries were received at the same moment.
        self.assertEqual(retention.prune(self.store, self.archive, 30, self.now), (0, 0))
        self.is_kept()

    def test_a_delivery_does_not_finish_between_the_look_at_the_row_and_the_removal(self):
        real, begun = self.archive.remove, []

        def remove(*given):
            begun.append(Doing(self.again))
            self.assertTrue(begun[0].waits(), "the delivery finished under the pass's hands")
            return real(*given)

        self.archive.remove = remove
        self.assertEqual(retention.prune(self.store, self.archive, 30, self.now), (1, 100))
        self.assertTrue(begun[0].ended())
        self.assertEqual(begun[0].answer[0], 201)
        self.is_kept()

    def test_what_nobody_delivered_again_goes_as_before(self):
        self.assertEqual(retention.prune(self.store, self.archive, 30, self.now), (1, 100))
        self.assertFalse(self.file(self.client, self.name).exists())
        self.assertEqual(self.store.segment(self.client.id, self.name)["pruned_at"], self.now)


if __name__ == "__main__":
    unittest.main()
