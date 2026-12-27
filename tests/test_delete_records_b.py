"""What has arrived of a longer form of a recording that a deletion keeps. It can hold the deleted
time, and its computer may never finish it, so it goes with the deletion. The upload of the very
bytes that the records name stays: only its move into the archive was cut off."""

import hashlib
import io
import threading
import unittest
from unittest import mock

from jobos import files
from jobos.server import deletion
from tests.care_records_case import T0, WAIT, Doing, content
from tests.test_delete_records_a import DELETED, LONGER, STRETCH, TAKEN, Crash, Replacing

LONGEST = content("longest", 200)
AFTER = T0 + 160, T0 + 200
"""A stretch that begins after the longer form ended, and still in its five minutes."""


class Unfinished(Replacing):
    def piece(self, data: bytes, count: int = 80, ended: int = T0 + 150) -> None:
        """Have the first bytes of an upload arrive, and no more of it."""
        status, _ = self.service.upload(
            self.client, self.name, f"bytes 0-{count - 1}/{len(data)}",
            hashlib.sha256(data).hexdigest(), count, io.BytesIO(data[:count]), str(ended))
        self.assertEqual(status, 202)

    def arrived(self, data: bytes) -> int:
        """How many bytes of an upload the server has."""
        return self.archive.received(self.client.id, self.name, hashlib.sha256(data).hexdigest())

    def left(self) -> list[dict]:
        """What the newest deletion has still to do."""
        return deletion.listed(self.store, "acme")[0]["left"]


class ARecordingThatIsKept(Unfinished):
    def test_what_has_arrived_of_its_longer_forms_goes_and_the_recording_stays(self):
        before = self.earlier()
        self.piece(LONGER)
        self.piece(LONGEST, ended=T0 + 190)
        self.assertEqual(self.delete(*STRETCH)["unfinished"], 0)
        self.assertEqual((self.arrived(LONGER), self.arrived(LONGEST)), (0, 0))
        self.is_held(content(self.name))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.asked(), DELETED)

    def test_the_uploads_of_another_time_and_of_another_computer_are_not_touched(self):
        self.earlier()
        self.piece(LONGER)
        self.assertEqual(self.delete(T0 + 600, T0 + 700)["unfinished"], 0)
        other = self.paired("tower")
        self.assertEqual(self.delete(*STRETCH, clients=[other.id])["unfinished"], 0)
        self.assertEqual(self.arrived(LONGER), 80)

    def test_the_server_that_starts_next_does_it_where_the_deletion_was_cut_off(self):
        """The longer form had arrived, and neither its row nor the deletion's work was done."""
        before = self.earlier()
        with self.around_the_row(before=mock.Mock(side_effect=Crash)), \
                self.assertRaises(Crash):
            self.longer()
        with mock.patch.object(self.archive, "names", side_effect=Crash), \
                self.assertRaises(Crash):
            self.delete(*STRETCH)
        self.another_server()
        self.assertEqual(self.arrived(LONGER), 160)
        self.deletions.finish()
        self.is_held(content(self.name))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.store.deletions()[0]["state"], "done")

    def test_one_that_cannot_be_removed_is_left_to_do(self):
        self.earlier()
        self.piece(LONGER)
        rest = [{"kind": "rest", "client": self.client.id, "what": None}]
        with mock.patch.object(files, "remove", side_effect=PermissionError("it is open")), \
                self.assertLogs("jobos.server", "WARNING") as said:
            self.assertEqual(self.delete(*STRETCH)["unfinished"], 1)
        self.assertIn(f"{self.name} of {self.client.id}", said.output[0])
        self.assertIn("it is open", said.output[0])
        self.assertEqual((self.left(), self.arrived(LONGER)), (rest, 80))
        self.deletions.finish()
        self.assertEqual((self.left(), self.arrived(LONGER)), ([], 0))
        self.is_held(content(self.name))


class ALongerFormThatArrives(Unfinished):
    def test_the_deletion_asks_for_the_row_when_the_request_has_ended(self):
        """The deletion keeps both forms, and comes to the name while the longer one is in hand.
        The server takes that one and does not come to its move."""
        self.earlier()
        delivers, comes, real = threading.current_thread(), threading.Event(), self.archive.locked

        def locked(*given):
            if threading.current_thread() is not delivers:
                comes.set()
            return real(*given)

        def deletes() -> None:
            self.deleting = Doing(self.delete, *AFTER)
            self.assertTrue(comes.wait(WAIT), self.deleting.error)

        self.archive.locked = locked
        with self.around_the_row(before=deletes):
            self.cut_off(Crash())
        self.assertTrue(self.deleting.ended())
        self.assertEqual(self.deleting.answer["unfinished"], 0, self.deleting.error)
        self.assertEqual(self.arrived(LONGER), 160)
        self.assertEqual(self.asked(), TAKEN)


class AMoveThatWasCutOff(Unfinished):
    """The records name the longer form, and its whole upload is all that the server has of it."""

    def setUp(self):
        super().setUp()
        self.earlier()
        self.cut_off(Crash())
        self.piece(LONGEST, ended=T0 + 190)

    def is_finished(self) -> None:
        self.assertEqual((self.arrived(LONGER), self.arrived(LONGEST)), (160, 0))
        self.assertEqual(self.asked(), TAKEN)
        self.is_held(LONGER)

    def test_a_deletion_that_keeps_the_longer_form_leaves_its_upload_alone(self):
        answer = self.delete(*AFTER)
        self.assertEqual((answer["recordings"], answer["unfinished"]), (0, 0))
        self.is_finished()

    def test_so_does_a_delivery_that_is_turned_away(self):
        """The recording went on, and the longest form of it reaches into the stretch."""
        self.delete(*AFTER)
        self.assertEqual(self.request(self.client, self.name, LONGEST, T0 + 190),
                         (200, {"complete": True, "received": 200, "deleted": True}))
        self.is_finished()


if __name__ == "__main__":
    unittest.main()
