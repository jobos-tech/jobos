import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client import uploader
from jobos.client.api import Api, Refused, Unreachable
from jobos.client.uploader import Pass, Uploader
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
NOW = T0 + 3600
FFMPEG = shutil.which("ffmpeg")


def content(name, size):
    """Bytes that differ from one segment to the next, so a mix-up would show. They begin as a
    cluster of a recording begins, which is what tells a recording from a bare header."""
    return (ring.CLUSTER + hashlib.sha256(name.encode()).digest() * (size // 32 + 1))[:size]


class EndToEnd(unittest.TestCase):
    """A ring on one side, a real listener with its archive on the other."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ring = self.root / "client" / "ring"
        self.ring.mkdir(parents=True)
        self.state = self.root / "client" / "uploaded.json"

        self.store = Store(self.root / "server" / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root / "server")
        self.server = make_server(Service(self.store, self.archive, "owner"))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = "http://%s:%s" % self.server.server_address[:2]

        self.store.add_job("acme")
        self.client, token = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.api = Api(self.url, token)
        self.addCleanup(self.api.close)
        self.now = NOW

    def uploader(self, api=None, **more):
        return Uploader(api or self.api, self.ring, self.state, clock=lambda: self.now, **more)

    def segment(self, track, start, size=3000, age=None):
        """A segment file whose last write was `age` seconds ago (default: at its end)."""
        name = ring.segment_name(track, start)
        (self.ring / name).write_bytes(content(name, size))
        written = self.now - age if age is not None else start + ring.PERIOD
        os.utime(self.ring / name, (written, written))
        return name

    def archived(self, name):
        return self.archive.path("acme", self.client.id, name)

    def test_finished_segments_reach_the_archive_and_leave_the_ring(self):
        old = [self.segment(track, T0) for track in "va"]
        newest = [self.segment(track, T0 + 300) for track in "va"]
        done = self.uploader().run_once()
        self.assertEqual(done.sent[:2],
                         [ring.segment_name("a", T0), ring.segment_name("a", T0 + 300)],
                         "sound goes first")
        self.assertEqual(sorted(done.sent), sorted(old + newest))
        self.assertEqual(done.waiting, 0)
        for name in old + newest:
            self.assertEqual(self.archived(name).read_bytes(), content(name, 3000))
        self.assertEqual(sorted(done.removed), sorted(old))
        self.assertEqual(sorted(p.name for p in self.ring.iterdir()), sorted(newest))
        self.assertEqual(len(self.store.segments("acme")), 4)

    def test_the_server_learns_when_each_file_was_last_written(self):
        """A writer closes a file when it ends or when the next file begins, so the last
        write is the end of what the file holds."""
        whole = self.segment("v", T0)
        stopped = self.segment("v", T0 + 300, size=70_000)
        os.utime(self.ring / stopped, (T0 + 530.9, T0 + 530.9))   # the recorder ended here
        said, real = [], self.api._send
        self.api._send = lambda method, path, body, headers: (
            said.append((path.rsplit("/", 1)[1], headers.get("X-JobOS-Ended")))
            or real(method, path, body, headers))
        self.uploader(piece=16_384).run_once()
        self.assertEqual(set(said), {(whole, str(T0 + 300)), (stopped, str(T0 + 530))},
                         "every request of a delivery says it")
        self.assertGreater(len(said), 6, "the question and each piece")
        self.assertEqual(self.store.segment(self.client.id, whole)["ended"], T0 + 300)
        self.assertEqual(self.store.segment(self.client.id, stopped)["ended"], T0 + 530)

    def test_what_arrives_is_what_was_recorded(self):
        name = self.segment("v", T0, size=70_000)
        self.segment("v", T0 + 300)
        original = (self.ring / name).read_bytes()
        self.uploader(piece=16_384).run_once()
        self.assertEqual(self.archived(name).read_bytes(), original)

    def test_a_segment_still_being_written_waits(self):
        growing = self.segment("v", T0, age=2)
        done = self.uploader().run_once()
        self.assertEqual((done.sent, done.waiting), ([], 0))
        self.assertTrue((self.ring / growing).exists())
        self.now += ring.QUIET
        done = self.uploader().run_once()
        self.assertEqual(done.sent, [growing])
        self.assertEqual(done.removed, [], "the newest of a track stays in the ring")

    def test_a_pass_that_knows_the_recorder_has_ended_does_not_wait(self):
        growing = self.segment("v", T0, age=2)
        done = self.uploader().run_once(quiet=0.0)
        self.assertEqual(done.sent, [growing])
        self.assertEqual(done.removed, [], "the newest of a track stays in the ring")

    def test_a_second_pass_sends_nothing_again(self):
        self.segment("v", T0)
        self.uploader().run_once()
        calls = []
        api = Api(self.url, self.api.token)
        self.addCleanup(api.close)
        real = api._ask
        api._ask = lambda *a, **k: calls.append(a) or real(*a, **k)
        done = self.uploader(api).run_once()
        self.assertEqual((done.sent, calls), ([], []))

    def test_a_lost_state_file_costs_no_second_transfer(self):
        name = self.segment("v", T0, size=50_000)
        self.uploader().run_once()
        self.state.unlink()
        pieces = []
        api = Api(self.url, self.api.token)
        self.addCleanup(api.close)
        real = api.upload_piece
        api.upload_piece = lambda *a: pieces.append(a) or real(*a)
        done = self.uploader(api).run_once()
        self.assertEqual((done.sent, pieces), ([name], []), "the server said it has the segment")

    def test_an_upload_broken_off_continues_where_it_stopped(self):
        name = self.segment("v", T0, size=100_000)
        original = (self.ring / name).read_bytes()

        class Breaking(Api):
            sent = 0

            def upload_piece(self, *args):
                if self.sent == 2:
                    raise Unreachable("the connection broke")
                self.sent += 1
                return super().upload_piece(*args)

        breaking = Breaking(self.url, self.api.token)
        self.addCleanup(breaking.close)
        with self.assertRaises(Unreachable):
            self.uploader(breaking, piece=30_000).run_once()
        self.assertFalse(self.archived(name).exists())

        firsts = []
        api = Api(self.url, self.api.token)
        self.addCleanup(api.close)
        real = api.upload_piece
        api.upload_piece = lambda *a: firsts.append(a[3]) or real(*a)
        done = self.uploader(api, piece=30_000).run_once()
        self.assertEqual(done.sent, [name])
        self.assertEqual(firsts, [60_000, 90_000], "only what was missing is sent")
        self.assertEqual(self.archived(name).read_bytes(), original)

    def test_a_segment_that_the_server_failed_to_finish_is_delivered_by_the_next_pass(self):
        """The server took the last piece and failed before it had archived the segment.
        Every byte is there, so the client has nothing left to send: it asks, and the
        server finishes what it holds."""
        name = self.segment("v", T0, size=70_000)
        original = (self.ring / name).read_bytes()
        verify, failed = self.archive.verify, []

        def failing_once(*arguments):
            if not failed:
                failed.append(arguments)
                raise OSError("no space left on the device")
            return verify(*arguments)

        self.archive.verify = failing_once
        with self.assertLogs("jobos.server", "ERROR"), self.assertRaises(Refused) as caught:
            self.uploader(piece=30_000).run_once()
        self.assertEqual(caught.exception.error, "storage")
        self.assertFalse(self.archived(name).exists())
        self.assertIsNone(self.store.segment(self.client.id, name))

        pieces = []
        api = Api(self.url, self.api.token)
        self.addCleanup(api.close)
        real = api.upload_piece
        api.upload_piece = lambda *a: pieces.append(a) or real(*a)
        done = self.uploader(api, piece=30_000).run_once()
        self.assertEqual((done.sent, done.waiting, pieces), ([name], 0, []),
                         "delivered, and no byte was sent again")
        self.assertEqual(self.archived(name).read_bytes(), original)
        self.assertEqual(self.store.segment(self.client.id, name)["ended"], T0 + ring.PERIOD)

    def test_a_part_of_other_bytes_as_long_as_the_segment_does_not_end_the_pass(self):
        """A try that was broken off left a part that holds as many bytes as the segment
        has, and other ones. The question about the delivery makes the server check the
        part, drop it and refuse. The segment is then sent from its first byte, and the
        pass goes on to the segment after it."""
        name = self.segment("v", T0, size=70_000)
        after = self.segment("v", T0 + 300)
        original = (self.ring / name).read_bytes()
        other = bytes(len(original))
        self.archive.append(self.client.id, name, hashlib.sha256(original).hexdigest(), 0,
                            len(other), io.BytesIO(other), len(other))

        pieces = []
        api = Api(self.url, self.api.token)
        self.addCleanup(api.close)
        real = api.upload_piece
        api.upload_piece = lambda *a: pieces.append((a[0], a[3])) or real(*a)
        done = self.uploader(api, piece=30_000).run_once()
        self.assertEqual((done.sent, done.waiting), ([name, after], 0))
        self.assertEqual(pieces, [(name, 0), (name, 30_000), (name, 60_000), (after, 0)])
        self.assertEqual(self.archived(name).read_bytes(), original)
        self.assertEqual(self.archived(after).read_bytes(), content(after, 3000))

    def test_a_question_that_is_always_refused_as_checksum_ends_its_segment_at_the_limit(self):
        names = [self.segment("v", T0), self.segment("v", T0 + 300)]
        asked, pieces = [], []

        class Refusing(Api):
            def upload_stands(self, name, *args):
                asked.append(name)
                if asked.count(name) > 9:
                    raise Unreachable("the question was asked without an end")
                raise Refused(422, {"error": "checksum", "received": 0})

            def upload_piece(self, name, *args):
                pieces.append(name)
                return super().upload_piece(name, *args)

        refusing = Refusing(self.url, self.api.token)
        self.addCleanup(refusing.close)
        done = self.uploader(refusing).run_once()
        # Each is tried twice, as a segment whose pieces are refused is, and left for a
        # later pass. This pass went on from the first to the second.
        self.assertEqual(asked, [names[0]] * 2 + [names[1]] * 2)
        self.assertEqual((done.sent, done.waiting, pieces), ([], 2, []))
        self.assertEqual(sorted(found.name for found in self.ring.iterdir()), names)

    def test_a_piece_that_is_always_refused_as_checksum_ends_its_segment_at_the_limit(self):
        names = [self.segment("v", T0), self.segment("v", T0 + 300)]
        pieces = []

        class Damaging(Api):
            def upload_piece(self, name, *args):
                pieces.append((name, args[2]))
                raise Refused(422, {"error": "checksum", "received": 0})

        damaging = Damaging(self.url, self.api.token)
        self.addCleanup(damaging.close)
        done = self.uploader(damaging).run_once()
        self.assertEqual(pieces, [(names[0], 0)] * 2 + [(names[1], 0)] * 2)
        self.assertEqual((done.sent, done.waiting), ([], 2))

    def test_a_refused_question_and_a_refused_piece_count_toward_one_limit(self):
        name = self.segment("v", T0)
        asked, pieces = [], []

        class Damaging(Api):
            """A server that holds a part of other bytes, reached over a connection that
            damages the segment once more."""

            def upload_stands(self, name, *args):
                asked.append(name)
                if len(asked) == 1:
                    raise Refused(422, {"error": "checksum", "received": 0})
                return {"complete": False, "received": 0}

            def upload_piece(self, name, *args):
                pieces.append((name, args[2]))
                raise Refused(422, {"error": "checksum", "received": 0})

        damaging = Damaging(self.url, self.api.token)
        self.addCleanup(damaging.close)
        done = self.uploader(damaging).run_once()
        # Sent once from its first byte, not twice: the refused question was the first try.
        self.assertEqual((asked, pieces), ([name] * 2, [(name, 0)]))
        self.assertEqual((done.sent, done.waiting), ([], 1))

    def test_segments_delivered_before_a_failure_are_remembered(self):
        first = self.segment("a", T0)
        second = self.segment("v", T0)

        class FailingOnVideo(Api):
            def upload_stands(self, name, *args):
                if name.startswith("v-"):
                    raise Unreachable("gone")
                return super().upload_stands(name, *args)

        failing = FailingOnVideo(self.url, self.api.token)
        self.addCleanup(failing.close)
        with self.assertRaises(Unreachable):
            self.uploader(failing).run_once()
        done = self.uploader().run_once()
        self.assertEqual(done.sent, [second], f"{first} was not sent twice")

    def full_disk(self, frees=lambda: False):
        """Have the note of what is delivered not be written until `frees` says so."""
        write = files.write_json

        def writes(path, value):
            if path == self.state and not frees():
                raise OSError(28, "No space left on device", str(path))
            write(path, value)

        return mock.patch.object(files, "write_json", writes)

    def test_a_note_that_cannot_be_written_keeps_no_recording_from_being_sent(self):
        """As on a full disk. What the server has leaves the ring, which makes room there, and the
        pass says once that it could not note it."""
        made = [self.segment("v", T0 + 300 * number) for number in range(3)]
        files.write_json(self.state, {"v-20260314T100000.mkv": [1, 2]})     # which is gone here
        with self.full_disk(), self.assertRaisesRegex(OSError, "No space left on device"):
            self.uploader().run_once()
        self.assertEqual(os.listdir(self.ring), made[2:])
        for name in made:
            self.assertEqual(self.archived(name).read_bytes(), content(name, 3000))
        # Of the one that stays the server says that it has it, so nothing is sent a second time.
        with mock.patch.object(Api, "upload_piece") as sends:
            self.assertEqual(self.uploader().run_once().sent, made[2:])
            self.assertEqual(self.uploader().run_once().sent, [], "it is noted now")
        self.assertEqual(sends.mock_calls, [])

    def test_a_note_that_can_be_written_again_has_what_was_delivered_before(self):
        """The room that the first recordings leave can be what it had needed."""
        made = [self.segment("v", T0 + 300 * number) for number in range(3)]
        with self.full_disk(frees=lambda: len(os.listdir(self.ring)) < len(made)):
            self.assertEqual(self.uploader().run_once().sent, made)
        self.assertEqual(os.listdir(self.ring), made[2:])
        self.assertEqual(self.uploader().run_once().sent, [])

    def test_a_server_that_goes_away_is_said_before_a_note_that_cannot_be_written(self):
        """The loop counts the time without an answer from there."""
        first, second = (self.segment("v", T0 + 300 * number) for number in range(2))

        class Away(Api):
            def upload_stands(self, name, *args):
                if name == second:
                    raise Unreachable("gone")
                return super().upload_stands(name, *args)

        away = Away(self.url, self.api.token)
        self.addCleanup(away.close)
        with self.full_disk(), self.assertRaises(Unreachable):
            self.uploader(away).run_once()
        self.assertEqual(self.uploader().run_once().sent, [first, second])

    def test_what_a_pass_did_is_written_down_also_where_it_ends_in_an_error(self):
        sound, picture = self.segment("a", T0), self.segment("v", T0)
        deleted = self.segment("a", T0 + 300)

        class Mixed(Api):
            def upload_stands(self, name, *args):
                if name == picture:
                    raise Unreachable("gone")
                return {"complete": True, **({"deleted": True} if name == deleted else {})}

        mixed, done = Mixed(self.url, self.api.token), Pass()
        self.addCleanup(mixed.close)
        with self.full_disk(), self.assertRaises(Unreachable):
            self.uploader(mixed, delete=lambda name: True).run_once(done=done)
        self.assertEqual((done.sent, done.deleted, done.waiting, done.unnoted.errno),
                         ([sound], [deleted], 1, 28))

    def test_a_file_that_changed_after_delivery_is_sent_again(self):
        name = self.segment("v", T0)
        self.uploader().run_once()
        with open(self.ring / name, "ab") as grown:
            grown.write(b"written after a suspended computer woke up")
        os.utime(self.ring / name, (self.now - 100, self.now - 100))
        done = self.uploader().run_once()
        self.assertEqual(done.sent, [name])
        self.assertEqual(self.archived(name).read_bytes(), (self.ring / name).read_bytes())

    def test_a_changed_file_is_not_removed_before_it_was_sent_again(self):
        name = self.segment("v", T0)
        self.uploader(keep_seconds=10 ** 9).run_once()
        with open(self.ring / name, "ab") as grown:
            grown.write(b"more")
        os.utime(self.ring / name, (self.now - 100, self.now - 100))
        self.segment("v", T0 + 300)
        done = self.uploader().run_once(budget_seconds=0)   # no time to send anything
        self.assertEqual((done.sent, done.removed), ([], []))
        self.assertTrue((self.ring / name).exists())

    def test_a_piece_whose_answer_was_lost_is_not_sent_into_the_wrong_place(self):
        name = self.segment("v", T0, size=100_000)
        original = (self.ring / name).read_bytes()

        class LosingAnAnswer(Api):
            lost = False

            def upload_piece(self, *args):
                if not self.lost:
                    self.lost = True
                    super().upload_piece(*args)      # it arrived, but the answer did not
                return super().upload_piece(*args)   # the retry, refused as out of step

        losing = LosingAnAnswer(self.url, self.api.token)
        self.addCleanup(losing.close)
        done = self.uploader(losing, piece=30_000).run_once()
        self.assertEqual(done.sent, [name])
        self.assertEqual(self.archived(name).read_bytes(), original)

    def test_a_file_that_changes_during_its_upload_is_not_counted_as_delivered(self):
        name = self.segment("v", T0, size=50_000)
        path = self.ring / name

        class Touching(Api):
            def upload_piece(self, *args):
                answer = super().upload_piece(*args)
                with open(path, "ab") as grown:
                    grown.write(b"x")
                return answer

        touching = Touching(self.url, self.api.token)
        self.addCleanup(touching.close)
        done = self.uploader(touching).run_once()
        self.assertEqual(done.sent, [])
        os.utime(path, (self.now - 100, self.now - 100))
        done = self.uploader().run_once()
        self.assertEqual(done.sent, [name])
        self.assertEqual(self.archived(name).read_bytes(), path.read_bytes())

    def changing(self, start, moment, change):
        """A pass over one segment of three pieces, 70,000 bytes. Its file is changed at `moment`:
        before its digest is made, once the server has been asked about it, or once this many of
        its pieces have been sent. Returns the segment's name, what the pass did, each piece as
        the bytes from which and up to which it was sent, and the server's refusals."""
        name = self.segment("v", start, size=70_000)
        path, pieces, refusals = self.ring / name, [], []

        def reached(what):
            if what == moment:
                change(path)

        class Watched(Api):
            def upload_stands(self, *args):
                answer = super().upload_stands(*args)
                reached("asked")
                return answer

            def upload_piece(self, name, digest, total, first, data, ended):
                pieces.append((first, first + len(data)))
                answer = super().upload_piece(name, digest, total, first, data, ended)
                reached(len(pieces))
                return answer

            def _ask(self, *request, **more):
                try:
                    return super()._ask(*request, **more)
                except Refused as refused:
                    refusals.append(refused.error)
                    raise

        real = uploader._sha256
        watched = Watched(self.url, self.api.token)
        self.addCleanup(watched.close)
        with mock.patch.object(uploader, "_sha256",
                               side_effect=lambda path: (reached("digest"), real(path))[1]):
            done = self.uploader(watched, piece=30_000).run_once()
        return name, done, pieces, refusals

    def test_a_file_that_changes_before_its_last_piece_is_read_is_left_to_the_next_pass(self):
        """No byte is sent beyond those that were announced, and none that the digest does not
        stand for. The server would refuse either. A writer that ends its file makes it longer and
        changes its beginning, and on Windows the time of the last write can stay where it was."""
        def grows(path):
            with open(path, "ab") as grown:
                grown.write(b"more" * 20_000)

        def grows_in_silence(path):
            before = os.stat(path)
            grows(path)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

        def begins_otherwise(path):
            with open(path, "r+b") as changed:
                changed.write(b"how long it is")

        cases = [(change, moment, count)
                 for change in (grows, grows_in_silence, begins_otherwise)
                 for moment, count in (("digest", 0), ("asked", 0), (1, 1), (2, 2))]
        for number, (change, moment, count) in enumerate(cases):
            with self.subTest(change=change.__name__, moment=moment):
                name, done, pieces, refusals = self.changing(T0 + number, moment, change)
                left = (self.ring / name).read_bytes()
                self.assertEqual((done.sent, done.removed, done.waiting), ([], [], 1))
                self.assertEqual(pieces, [(0, 30_000), (30_000, 60_000)][:count])
                self.assertEqual(refusals, [])
                os.utime(self.ring / name, (self.now - 100, self.now - 100))
                self.assertEqual(self.uploader().run_once().sent, [name])
                self.assertEqual(self.archived(name).read_bytes(), left)
            (self.ring / name).unlink()

    def test_a_file_that_grows_as_its_last_piece_is_read_is_left_to_the_next_pass(self):
        """The piece is read first and the file is looked at then."""
        name = self.segment("v", T0, size=70_000)
        opens = []

        def opening(path, mode):
            opens.append(open(path, mode))
            if len(opens) == 2:         # the first is for the digest
                read = opens[1].read
                opens[1] = mock.MagicMock(wraps=opens[1])
                opens[1].__exit__.side_effect = lambda *_: opens[1].close()
                opens[1].read.side_effect = lambda size: (grows(), read(size))[1]
            return opens[-1]

        def grows():
            with open(self.ring / name, "ab") as grown:
                grown.write(b"more")

        with mock.patch.object(uploader, "open", opening, create=True):
            done = self.uploader().run_once()
        self.assertEqual((done.sent, done.waiting), ([], 1))
        self.assertFalse((self.root / "server" / "incoming").exists(), "nothing was sent")

    def test_a_server_that_holds_every_byte_and_finishes_nothing_is_sent_no_empty_piece(self):
        self.segment("v", T0)
        self.api.upload_stands = lambda name, digest, total, ended: {
            "complete": False, "received": total}
        self.api.upload_piece = mock.Mock(side_effect=AssertionError("a piece of no bytes"))
        done = self.uploader().run_once()
        self.assertEqual((done.sent, done.waiting), ([], 1))

    def test_empty_segments_are_dropped_not_sent(self):
        empty = self.segment("v", T0, size=0)
        kept = self.segment("v", T0 + 300, size=0)
        done = self.uploader().run_once()
        self.assertEqual((done.sent, done.removed), ([], [empty]))
        self.assertTrue((self.ring / kept).exists())

    def test_a_segment_that_is_a_header_and_nothing_else_is_dropped_not_sent(self):
        bare = ring.segment_name("v", T0)
        (self.ring / bare).write_bytes(b"\x1a\x45\xdf\xa3" + bytes(582))
        short = ring.segment_name("a", T0)
        (self.ring / short).write_bytes(ring.CLUSTER + b"one second of sound")
        newest = [self.segment(track, T0 + 300) for track in "va"]
        done = self.uploader().run_once()
        self.assertEqual(sorted(done.sent), sorted([short] + newest))
        self.assertEqual(sorted(done.removed), sorted([bare, short]))
        self.assertEqual([found["name"] for found in self.store.segments("acme", track="v")],
                         [newest[0]], "the server was told of no picture that does not exist")

    def test_a_bare_header_that_is_the_newest_of_its_track_waits_and_is_not_counted(self):
        bare = ring.segment_name("v", T0)
        (self.ring / bare).write_bytes(b"\x1a\x45\xdf\xa3" + bytes(582))
        os.utime(self.ring / bare, (T0, T0))
        done = self.uploader().run_once()
        self.assertEqual((done.sent, done.removed, done.waiting), ([], [], 0))
        self.assertTrue((self.ring / bare).exists(), "its writer may still have it open")

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_what_ffmpeg_leaves_when_it_got_no_picture_holds_nothing(self):
        """The recorder's own case: a writer that was started and got nothing from its feeder."""
        def written(seconds):
            path = self.root / f"{seconds}.mkv"
            picture = bytes(64 * 64 * 3 // 2) * (5 * seconds)
            subprocess.run(
                [FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "nv12",
                 "-video_size", "64x64", "-framerate", "5", "-i", "-", "-c:v", "libx264",
                 "-preset", "ultrafast", str(path)], input=picture, stderr=subprocess.DEVNULL)
            return path
        self.assertTrue(written(0).exists(), "ffmpeg leaves a file when it got nothing")
        self.assertTrue(ring.holds_nothing(written(0)))
        self.assertFalse(ring.holds_nothing(written(1)))

    def test_delivered_segments_can_be_kept_for_a_while(self):
        """From the end of their period on, also where a writer has ended before that."""
        old = self.segment("v", T0, age=NOW - T0 - 100)
        self.segment("v", T0 + 300)
        self.now = T0 + 700
        done = self.uploader(keep_seconds=3600).run_once()
        self.assertEqual(done.removed, [])
        self.now = T0 + ring.PERIOD + 3599
        self.assertEqual(self.uploader(keep_seconds=3600).run_once().removed, [])
        self.now += 1
        done = self.uploader(keep_seconds=3600).run_once()
        self.assertEqual(done.removed, [old])

    def test_a_budget_stops_the_pass_and_says_what_is_left(self):
        for index in range(4):
            self.segment("v", T0 + 300 * index)
        done = self.uploader().run_once(budget_seconds=0)
        self.assertEqual((done.sent, done.waiting), ([], 4))
        done = self.uploader().run_once(budget_seconds=60)
        self.assertEqual((len(done.sent), done.waiting), (4, 0))

    def test_a_revoked_client_is_told_and_nothing_is_removed(self):
        name = self.segment("v", T0)
        self.segment("v", T0 + 300)
        self.store.revoke(self.client.id)
        with self.assertRaises(Refused) as caught:
            self.uploader().run_once()
        self.assertEqual(caught.exception.error, "revoked")
        self.assertTrue((self.ring / name).exists())

    def test_a_server_that_is_not_there_is_unreachable(self):
        self.segment("v", T0)
        nowhere = Api("http://127.0.0.1:9", "token", timeout=2)
        self.addCleanup(nowhere.close)
        with self.assertRaises(Unreachable):
            self.uploader(nowhere).run_once()


if __name__ == "__main__":
    unittest.main()
