"""A server that keeps room free on the disk of its recordings: which pieces it refuses, what
stays of a delivery that it refused, that the recorder delivers once there is room again, and
what `docs/protocol.md` says of all this.

No disk is filled here. The archive asks for the free room through `archive.free_room`, and a
`Disk` stands in its place, which has as many bytes free as the test says, less what the archive
has written since.
"""

import hashlib
import inspect
import io
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.client import pairing
from jobos.client import run as client_run
from jobos.client.api import Api
from jobos.client.uploader import PIECE
from jobos.server import archive
from jobos.server.archive import ArchiveError
from tests import test_protocol as protocol
from tests import test_repairs10_uploader_away as away
from tests.care_records_case import MOMENT, P, T0, Case, Doing, Held, content

RESERVE = 5_000_000_000

NO_ROOM = ("the server takes this recording when there is more room: 5.0 GB are free on its disk, "
           "and it keeps 5 GB free")

TAKEN = (201, {"complete": True, "received": 100})
HELD = (200, {"complete": True, "received": 100})


class Disk:
    """What stands in the place of `archive.free_room`: a disk on which `free` bytes were free
    before the archive in the directory `data` wrote anything."""

    def __init__(self, data: Path, free: int):
        self.data, self.free = data, free
        self.asked: list[Path] = []

    def __call__(self, directory: Path) -> int:
        self.asked.append(directory)
        return self.free - sum(path.stat().st_size for path in self.data.rglob("*.mkv*"))


class Breaking(io.BytesIO):
    """The body of a request whose connection breaks once these bytes have arrived."""

    def read(self, size: int = -1) -> bytes:
        data = super().read(size)
        if not data:
            raise ConnectionResetError
        return data


class Keeping(Case):
    """A server that keeps 5 GB free, and a computer that delivers recordings of 100 bytes."""

    def setUp(self):
        super().setUp()
        self.archive.reserve = RESERVE
        self.disk = Disk(self.data, RESERVE + 100)
        self.enterContext(mock.patch.object(archive, "free_room", self.disk))
        self.client = self.paired()
        self.name = ring.segment_name(ring.VIDEO, T0)
        self.bytes = content(self.name)

    def piece(self, first: int, last: int, source=None):
        """The request that brings the bytes from `first` to `last` of the recording."""
        return self.service.upload(
            self.client, self.name, f"bytes {first}-{last}/100",
            hashlib.sha256(self.bytes).hexdigest(), last - first + 1,
            source or io.BytesIO(self.bytes[first:last + 1]))

    def refused(self, call, *given, **named) -> str:
        """The sentence with which the archive refuses a piece for want of room."""
        with self.assertRaises(ArchiveError) as caught:
            call(*given, **named)
        self.assertEqual(caught.exception.code, "reserve")
        return str(caught.exception)

    def everything(self) -> dict[str, bytes]:
        """Every recording under the data directory, finished or not, with its bytes."""
        return {str(path.relative_to(self.data)): path.read_bytes()
                for path in self.data.rglob("*.mkv*")}

    def arriving(self, client, name: str):
        """A request for the whole of a recording whose bytes are still on their way."""
        body = Held(content(name))
        request = Doing(self.request, client, name, content(name), source=body)
        self.addCleanup(request.ended)
        self.addCleanup(body.come.set)
        self.assertTrue(body.asked.wait(10))
        return request, body


class TheLook(unittest.TestCase):
    def test_it_gives_the_bytes_that_are_free_on_the_disk_of_a_directory(self):
        real = inspect.unwrap(archive.free_room)    # `tests/__init__.py` has another in its place
        with tempfile.TemporaryDirectory() as directory:
            free = real(Path(directory))
        self.assertIs(type(free), int)
        self.assertGreater(free, 0)
        self.assertLess(free, 10 ** 18, "no disk has this much, and the other one gives it")


class OnePiece(Keeping):
    def test_a_piece_that_leaves_more_than_the_reserve_is_taken(self):
        self.disk.free = RESERVE + 101
        self.assertEqual(self.request(self.client, self.name, self.bytes), TAKEN)

    def test_a_piece_that_leaves_exactly_the_reserve_is_taken(self):
        self.assertEqual(self.request(self.client, self.name, self.bytes), TAKEN)
        self.assertEqual(self.disk(self.data), RESERVE)

    def test_a_piece_that_would_leave_less_is_refused_with_both_numbers(self):
        self.disk.free = RESERVE + 99
        self.assertEqual(self.refused(self.request, self.client, self.name, self.bytes), NO_ROOM)
        self.assertEqual((self.held(self.client), self.names(self.client)), ([], []))
        self.disk.free, self.archive.reserve = 3_140_000_000, 20_000_000_000
        self.assertEqual(self.refused(self.request, self.client, self.name, self.bytes),
                         "the server takes this recording when there is more room: 3.1 GB are "
                         "free on its disk, and it keeps 20 GB free")

    def test_the_room_is_asked_for_each_piece_where_the_pieces_are_written(self):
        self.piece(0, 49)
        self.piece(50, 99)
        self.assertEqual(self.disk.asked, [self.data / "incoming"] * 2)

    def test_what_is_no_recording_is_written_only_where_the_reserve_stays_free(self):
        """A piece that is arriving at that moment counts with all of its bytes."""
        self.disk.free = RESERVE + 150
        self.assertEqual([self.archive.spares(length) for length in (0, 150, 151)],
                         [True, True, False])
        self.assertEqual(self.disk.asked, [self.data] * 3)
        request, body = self.arriving(self.client, self.name)
        self.assertEqual([self.archive.spares(length) for length in (50, 51)], [True, False])
        body.come.set()
        self.assertTrue(request.ended())
        self.assertEqual([self.archive.spares(length) for length in (50, 51)], [True, False])
        self.archive.reserve = 0
        self.assertEqual([self.archive.spares(length) for length in (RESERVE + 50, RESERVE + 51)],
                         [True, False], "without a reserve there is no more than is free")

    def test_a_client_is_answered_with_507_and_the_sentence(self):
        self.listening()
        self.disk.free = RESERVE + 99
        headers = {"Content-Range": "bytes 0-99/100",
                   "X-JobOS-SHA256": hashlib.sha256(self.bytes).hexdigest()}
        path, token = f"/v1/segments/{self.name}", self.tokens["laptop"]
        self.assertEqual(self.ask("PUT", path, token, self.bytes, headers),
                         (507, {"error": "reserve", "message": NO_ROOM}))
        self.disk.free = RESERVE + 100
        self.assertEqual(self.ask("PUT", path, token, self.bytes, headers), TAKEN)


class ThePiecesOfOthers(Keeping):
    """Two pieces at one moment. The bytes of the first are on their way, so that the free room
    shows none of them, when the second one comes."""

    def setUp(self):
        super().setUp()
        self.other = self.paired("tower")
        self.disk.free = RESERVE + 199

    def test_two_pieces_that_each_fit_and_do_not_fit_together_are_not_both_taken(self):
        first, body = self.arriving(self.client, self.name)
        self.assertEqual(self.refused(self.request, self.other, self.name, self.bytes), NO_ROOM)
        body.come.set()
        self.assertTrue(first.ended())
        self.assertEqual(first.answer, TAKEN)
        self.assertEqual((self.held(self.client), self.held(self.other)), ([self.name], []))

    def test_nobody_looks_between_the_look_of_another_and_its_count(self):
        """Both would be told of the same room."""
        both, met = threading.Barrier(2), []

        def look(directory):
            try:
                met.append(both.wait(MOMENT))
            except threading.BrokenBarrierError:
                pass        # the other one does not look at this moment
            return self.disk(directory)

        with mock.patch.object(archive, "free_room", look):
            requests = [Doing(self.request, client, self.name, self.bytes)
                        for client in (self.client, self.other)]
            self.assertEqual([request.ended() for request in requests], [True, True])
        self.assertEqual(met, [], "both looked at one moment")
        self.assertEqual([request.answer for request in requests if request.error is None],
                         [TAKEN])
        [refused] = [request.error for request in requests if request.error is not None]
        self.assertEqual(refused.code, "reserve")

    def test_so_it_is_with_two_recordings_of_one_computer(self):
        self.arriving(self.client, self.name)
        sound = ring.segment_name(ring.AUDIO, T0)
        self.refused(self.request, self.client, sound, content(sound))

    def test_two_pieces_that_fit_together_are_both_taken(self):
        self.disk.free = RESERVE + 200
        first, body = self.arriving(self.client, self.name)
        self.assertEqual(self.request(self.other, self.name, self.bytes), TAKEN)
        body.come.set()
        self.assertTrue(first.ended())
        self.assertEqual(first.answer, TAKEN)

    def test_a_piece_that_is_written_counts_with_its_file_alone(self):
        self.disk.free = RESERVE + 200
        self.assertEqual(self.request(self.client, self.name, self.bytes), TAKEN)
        self.assertEqual(self.request(self.other, self.name, self.bytes), TAKEN)

    def test_a_piece_whose_connection_broke_counts_with_what_arrived_of_it(self):
        self.disk.free = RESERVE + 130
        with self.assertRaises(ConnectionError):
            self.piece(0, 99, Breaking(self.bytes[:30]))
        self.assertEqual(self.request(self.other, self.name, self.bytes), TAKEN)

    def test_a_piece_that_was_refused_does_not_count(self):
        self.disk.free = RESERVE + 99
        for _ in range(3):
            self.refused(self.request, self.client, self.name, self.bytes)
        self.disk.free = RESERVE + 100
        self.assertEqual(self.request(self.other, self.name, self.bytes), TAKEN)


class WhatStays(Keeping):
    """What a server without room does with a delivery that has begun, and with what it holds."""

    def test_a_delivery_that_is_refused_in_its_middle_goes_on_from_there(self):
        self.disk.free = RESERVE + 99
        self.assertEqual(self.piece(0, 49), (202, {"complete": False, "received": 50}))
        for _ in range(2):
            self.refused(self.piece, 50, 99)
            self.assertEqual(self.question(self.client, self.name, self.bytes),
                             (200, {"complete": False, "received": 50}))
        self.disk.free = RESERVE + 100
        self.assertEqual(self.piece(50, 99), TAKEN)
        self.assertEqual(self.file(self.client, self.name).read_bytes(), self.bytes)

    def test_a_recording_that_the_server_has_whole_is_confirmed(self):
        self.request(self.client, self.name, self.bytes)
        self.disk.free = 0
        self.assertEqual(self.question(self.client, self.name, self.bytes), HELD)
        self.assertEqual(self.request(self.client, self.name, self.bytes), HELD)

    def test_a_delivery_whose_bytes_are_all_there_is_finished(self):
        """The request that brought the last of them ended before it had finished it."""
        self.archive.append(self.client.id, self.name, hashlib.sha256(self.bytes).hexdigest(),
                            0, 100, io.BytesIO(self.bytes), 100)
        self.disk.free = 0
        self.assertEqual(self.question(self.client, self.name, self.bytes), TAKEN)
        self.assertEqual(self.file(self.client, self.name).read_bytes(), self.bytes)

    def test_a_piece_out_of_step_is_told_where_the_delivery_stands(self):
        self.piece(0, 49)
        self.disk.free = 0
        with self.assertRaises(ArchiveError) as caught:
            self.piece(60, 99)
        self.assertEqual((caught.exception.code, caught.exception.received), ("out_of_step", 50))

    def test_a_recording_that_a_person_had_deleted_is_turned_away_as_before(self):
        self.delete(T0, T0 + P)
        self.disk.free = 0
        self.assertEqual(self.request(self.client, self.name, self.bytes),
                         (200, {"complete": True, "received": 100, "deleted": True}))

    def test_a_refusal_removes_nothing(self):
        self.disk.free = RESERVE + 10_000
        for number in range(3):
            for track in (ring.VIDEO, ring.AUDIO):
                self.deliver(self.client, T0 + number * P, T0 + number * P + 299, track)
        self.name = ring.segment_name(ring.VIDEO, T0 + 3 * P)
        self.bytes = content(self.name)
        self.piece(0, 49)
        before, rows = self.everything(), self.store.segments("acme")
        self.assertEqual((len(before), len(rows)), (7, 6))
        self.disk.free = 0
        self.refused(self.piece, 50, 99)
        self.refused(self.request, self.paired("tower"), self.name, self.bytes)
        # A file that has changed since is sent anew, and its older form stays until then.
        changed = ring.segment_name(ring.VIDEO, T0)
        self.refused(self.request, self.client, changed, content("changed"))
        self.assertEqual((self.everything(), self.store.segments("acme")), (before, rows))


class WithoutAReserve(Keeping):
    def test_the_free_room_is_not_asked_for_and_every_piece_is_written(self):
        self.archive.reserve = 0
        self.disk.free = 0
        self.assertEqual(self.request(self.client, self.name, self.bytes), TAKEN)
        self.assertEqual(self.disk.asked, [])


class TheRecorder(away.Case):
    """The upload loop of `jobos client run` and a server that was started without settings,
    each as a person has it."""

    def setUp(self):
        super().setUp()
        self.disk = Disk(self.server_dirs.data, RESERVE)
        self.enterContext(mock.patch.object(archive, "free_room", self.disk))

    def test_it_keeps_what_is_refused_tries_again_and_delivers_it_from_there(self):
        # The first piece of the recording fits, and the rest of it lacks one byte.
        name = self.record("v", T0, PIECE + 1000)
        path = pairing.ring_dir(self.client_dirs) / name
        recorded = path.read_bytes()
        self.disk.free = RESERVE + PIECE + 999
        waits, notes, _ = self.loop_makes(None, None, None)
        self.assertEqual(waits, [15, 30, 60])
        self.assertEqual([note["refusal"] for note in notes], [NO_ROOM] * 3)
        self.assertEqual(path.read_bytes(), recorded)
        self.assertEqual([one.name for one in client_run.unsent(self.client_dirs)], [name])
        self.assertIn(f"has refused the recordings since {self.since()} and says: {NO_ROOM}. ",
                      self.client("status")[1])

        self.disk.free += 1
        sent, real = [], Api.upload_piece

        def upload_piece(api, name, sha256, total, first, *more):
            sent.append(first)
            return real(api, name, sha256, total, first, *more)

        with mock.patch.object(Api, "upload_piece", upload_piece):
            _, [note], _ = self.loop_makes(None)
        self.assertEqual((sent, note), ([PIECE], None))
        self.assertEqual(client_run.unsent(self.client_dirs), [])
        kept = archive.Archive(self.server_dirs.data).path("acme", self.known.client, name)
        self.assertEqual(kept.read_bytes(), recorded)

    def since(self) -> str:
        return client_run._moment(T0)


class Document(unittest.TestCase):
    """What `docs/protocol.md` tells whoever writes a client. That it lists the refusal is held
    with all the others, by `tests/test_protocol.py`."""

    def test_the_refusals_after_which_a_client_sends_again_are_named_together(self):
        """They are the ones that the server is to blame for, whose status is 500 or more, and
        that of a piece which came too slowly: the line can be quicker the next time."""
        blamed = {error for section in (protocol.sections()["What every request has in common"],
                                        protocol.requests()["PUT /v1/segments/<name>"])
                  for status, error in protocol.refusals(section) if status >= 500 or status == 408}
        self.assertIn("reserve", blamed)
        [does] = [one for one in protocol.sections()["What a client does"].split("\n- ")
                  if "sends again after a failure" in one]
        named = does.partition("the file stays where it is")[0]
        self.assertEqual(set(re.findall(r"`([a-z_]+)`", named)), blamed)

    def test_it_gives_the_reserve_of_a_server_without_the_setting(self):
        said = " ".join(protocol.requests()["PUT /v1/segments/<name>"].split())
        self.assertIn(f"keeps {archive.MIN_FREE_GB} GB of that disk free", said)
        self.assertIn("`min_free_gb`", said)


if __name__ == "__main__":
    unittest.main()
