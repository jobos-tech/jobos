"""A longer form of a recording that the archive holds already. The recording that is there stays
whole until the records have taken the longer one, whatever a deletion does meanwhile, and a move
into the archive that was cut off is finished when the computer asks the next time."""

import contextlib
import errno
import functools
import hashlib
import io
import os
import stat
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import meetings, text_pass, transcribe
from jobos.server.app import Service
from jobos.server.archive import Archive
from tests.care_records_case import P, T0, WAIT, Case, Doing, content
from tests.text_pass_case import Reading

STRETCH = T0 + 100, T0 + 200
"""What a person deletes. The recording that is there ended before it, and the longer form of it
reaches into it."""

LONGER = content("longer", 160)
ARRIVED, IN_PLACE = "what arrived", "the file in its place"
HANDED = "something that is only in the memory of the drive"
DELETED = (200, {"complete": True, "received": 160, "deleted": True})
TAKEN = (201, {"complete": True, "received": 160})


class Crash(Exception):
    """Stands for the end of the server at the place where it is raised."""


class Replacing(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.name = ring.segment_name(ring.VIDEO, T0)

    def earlier(self) -> dict[str, list[tuple]]:
        """Have the server hold the recording of the first minute and a half, with a measurement
        and with words that were read on it. What the records have of it then."""
        self.deliver(self.client, T0, T0 + 90)
        row = self.store.segment(self.client.id, self.name)
        self.store.note_sound(self.client.id, "acme", self.name, T0, row["sha256"],
                              {"far": 60_000, "near": 60_000, "seconds": 90.0})
        self.assertTrue(self.store.screen_text.write(
            row, "example 1.0", size=[1920, 1080], chosen=[[0, 0, 90_000, 1]],
            read=[[0, [{"text": "pallets", "left": 1, "top": 1, "width": 9, "height": 9}]]]))
        return self.rows()

    def rows(self) -> dict[str, list[tuple]]:
        """What the records hold of the computer's recordings."""
        return {table: [tuple(row) for row in self.store._connection.execute(
                    f"SELECT * FROM {table} WHERE client = ?", (self.client.id,))]
                for table in ("segments", "sound", "screen_text")}

    def longer(self, data: bytes = LONGER):
        """The request that brings the whole of the longer form."""
        return self.request(self.client, self.name, data, T0 + 150)

    def asked(self, data: bytes = LONGER):
        """The computer's question about it."""
        return self.question(self.client, self.name, data, T0 + 150)

    def is_held(self, data: bytes) -> None:
        """The archive has these bytes under the name, and nothing else of the computer."""
        self.assertEqual(self.file(self.client, self.name).read_bytes(), data)
        self.assertEqual(self.held(self.client), [self.name])

    def nothing_is_left(self) -> None:
        self.assertEqual(self.held(self.client), [])
        self.assertEqual(self.rows(), {"segments": [], "sound": [], "screen_text": []})

    def around_the_row(self, before=lambda: None, after=lambda: None):
        """While this lasts, a request calls these two before and after it writes the row."""
        real = self.store.record_segment

        def step(*given, **named):
            before()
            noted = real(*given, **named)
            after()
            return noted

        return mock.patch.object(self.store, "record_segment", step)

    def cut_off(self, error: Exception, data: bytes = LONGER) -> None:
        """Have the request that brings the longer form end with `error` at the move into the
        archive. The records have taken it by then."""
        with mock.patch.object(os, "replace", side_effect=error), \
                self.assertRaises(type(error)):
            self.longer(data)
        self.assertEqual(self.store.segment(self.client.id, self.name)["sha256"],
                         hashlib.sha256(data).hexdigest())

    def another_server(self) -> None:
        """Have another server go on with the records and the files."""
        self.archive = Archive(self.data)
        self.service = Service(self.store, self.archive, "the owner's token", clock=self.clock)
        self.deletions = self.service.deletions = self.another()


class BesideADeletion(Replacing):
    def deletes(self) -> None:
        """Have another thread delete the stretch. The deletion is written down when this returns,
        and its work waits for the name, which the request has in hand."""
        written, real = threading.Event(), self.deletions._do

        def do(*given, **named):
            written.set()
            return real(*given, **named)

        self.deletions._do = do
        self.deleting = Doing(self.delete, *STRETCH)
        self.assertTrue(written.wait(WAIT), self.deleting.error)

    def is_done(self) -> None:
        self.assertTrue(self.deleting.ended())
        self.assertEqual(self.deleting.answer["unfinished"], 0, self.deleting.error)

    def test_one_that_is_turned_away_in_place_of_its_row_leaves_the_earlier_one_as_it_was(self):
        before = self.earlier()
        with self.around_the_row(before=self.deletes):
            self.assertEqual(self.longer(), DELETED)
        self.is_done()
        self.is_held(content(self.name))
        self.assertEqual(self.rows(), before)

    def test_one_that_is_turned_away_at_the_first_look_does_so_too(self):
        before = self.earlier()
        self.assertEqual(self.delete(*STRETCH)["recordings"], 0)
        self.assertEqual(self.longer(), DELETED)
        self.is_held(content(self.name))
        self.assertEqual(self.rows(), before)

    def test_one_whose_row_was_written_before_the_deletion_goes_whole(self):
        self.earlier()
        with self.around_the_row(after=self.deletes):
            self.assertEqual(self.longer(), TAKEN)
        self.is_done()
        self.assertEqual(self.deleting.answer["recordings"], 1)
        self.nothing_is_left()
        self.assertEqual(self.asked(), DELETED)

    def test_a_first_upload_that_is_turned_away_at_its_last_piece_leaves_nothing(self):
        digest = hashlib.sha256(LONGER).hexdigest()

        def piece(first: int, last: int):
            return self.service.upload(
                self.client, self.name, f"bytes {first}-{last}/160", digest, last - first + 1,
                io.BytesIO(LONGER[first:last + 1]), str(T0 + 150))

        self.assertEqual(piece(0, 79)[0], 202)
        with self.around_the_row(before=self.deletes):
            self.assertEqual(piece(80, 159), DELETED)
        self.is_done()
        self.nothing_is_left()


class AServerThatEndsBeforeTheRow(Replacing):
    def test_the_earlier_one_is_as_it_was_and_the_next_question_finishes_the_longer_one(self):
        before = self.earlier()
        with self.around_the_row(before=mock.Mock(side_effect=Crash)), \
                self.assertRaises(Crash):
            self.longer()
        self.another_server()
        self.assertEqual(self.file(self.client, self.name).read_bytes(), content(self.name))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.asked(), TAKEN)
        self.is_held(LONGER)
        now = self.rows()
        self.assertEqual((len(now["segments"]), now["screen_text"]), (1, []))
        self.assertEqual(now["sound"], before["sound"], "the pass measures the longer one next")


class AMoveThatWasCutOff(Replacing):
    """The records have taken the longer form, and its file did not come to its place."""

    def test_the_next_question_finishes_it(self):
        """The file that was there was open in another program, as Windows says it."""
        self.earlier()
        self.cut_off(OSError("another program has it open"))
        self.assertEqual(self.file(self.client, self.name).read_bytes(), content(self.name))
        self.assertEqual(self.asked(), TAKEN)
        self.is_held(LONGER)
        self.assertEqual(self.asked(), (200, {"complete": True, "received": 160}))

    def test_it_is_on_the_disk_before_the_computer_is_told_that_the_server_has_the_file(self):
        """The file, and after it the directory that has its new name. Windows opens none."""
        self.earlier()
        written = self.on_the_disk()
        self.assertEqual(self.longer(), TAKEN)
        names = [self.file(self.client, self.name).parent] if os.name == "posix" else []
        self.assertEqual(written, [ARRIVED, IN_PLACE, *names])

    def test_so_is_each_directory_that_was_made_for_it(self):
        """The first recording of a day has the directory of the day made, whose name is in the one
        above. For the first of a computer that is made as well."""
        written = self.on_the_disk()
        computer = self.file(self.client, self.name).parent.parent
        for day, there in ((0, self.data), (1, computer)):
            with self.subTest(day=day):
                self.name = ring.segment_name(ring.VIDEO, T0 + day * 86400)
                self.assertFalse(self.file(self.client, self.name).parent.exists())
                written.clear()
                self.assertEqual(self.longer(), TAKEN)
                above = list(self.file(self.client, self.name).parents)
                names = above[:above.index(there) + 1] if os.name == "posix" else []
                self.assertEqual(written, [ARRIVED, IN_PLACE, *names])

    def test_a_server_on_a_mac_waits_for_the_drive_each_time(self):
        """`fsync` leaves these in a memory of the drive there, and the computer that sent the
        recording deletes its own once the server has it."""
        written = self.on_the_disk(mac=True)
        self.assertEqual(self.longer(), TAKEN)
        above = list(self.file(self.client, self.name).parents)
        names = above[:above.index(self.data) + 1] if os.name == "posix" else []
        self.assertEqual(written, [ARRIVED, IN_PLACE, *names])

    def test_a_directory_that_the_system_does_not_write_fails_no_delivery(self):
        """Some file systems refuse that of a directory, and at every try."""
        self.earlier()
        for refused, size in (("open", 170), ("fsync", 180)):
            with self.subTest(refused=refused):
                data = content("longer", size)
                with self.directories(refused) as (opened, closed), \
                        self.assertNoLogs("jobos.server", "DEBUG"):
                    self.assertEqual(self.longer(data), (201, {"complete": True, "received": size}))
                self.is_held(data)
                self.assertEqual(self.store.segment(self.client.id, self.name)["sha256"],
                                 hashlib.sha256(data).hexdigest())
                self.assertLessEqual(set(opened), set(closed), "a handle that stays open")
                self.assertEqual(len(opened), refused == "fsync" and os.name == "posix")

    def test_what_the_disk_has_not_taken_is_not_said_to_be_there_and_is_sent_again(self):
        """The computer asks again after a refusal. Where it heard that the server has the file it
        would delete its own, which is the only one that is on a disk for certain."""
        self.earlier()
        places = {what: functools.partial(mock.patch.object, files, name)
                  for what, name in (("the last piece", "sync"), ("the file", "write_out"))}
        if os.name == "posix":
            places["a directory"] = lambda side_effect: self.directories("fsync", side_effect)
        size = 200
        for place, fails in places.items():
            for number in (errno.EIO, errno.ENOSPC, errno.EDQUOT):
                size += 10
                data = content("longer", size)
                with self.subTest(place=place, error=errno.errorcode[number]):
                    for _ in range(2):
                        with fails(side_effect=OSError(number, os.strerror(number))), \
                                self.assertRaises(OSError) as raised:
                            self.longer(data)
                        self.assertEqual(raised.exception.errno, number)
                        # Linux says it once, and has nothing against the next write-out.
                        self.assertEqual(self.asked(data),
                                         (200, {"complete": False, "received": 0}))
                    self.assertEqual(self.longer(data),
                                     (201, {"complete": True, "received": size}))
                    self.assertEqual(self.asked(data),
                                     (200, {"complete": True, "received": size}))
                    self.is_held(data)

    @unittest.skipUnless(os.name == "posix", "Windows opens no directory for that")
    def test_after_that_each_directory_above_is_written_until_all_is_well(self):
        """The first try has made the directory of the day and has not come to the one above, which
        has its name. Another recording of that day can come before the second try."""
        with self.directories("fsync", OSError(errno.EIO, "Input/output error")), \
                self.assertRaises(OSError):
            self.longer()
        written, above = self.on_the_disk(), list(self.file(self.client, self.name).parents)
        every = above[:above.index(self.data) + 1]
        for name, names in ((ring.segment_name(ring.AUDIO, T0), every), (self.name, every),
                            (ring.segment_name(ring.VIDEO, T0 + P), every[:1])):
            self.name = name
            written.clear()
            self.assertEqual(self.longer(), TAKEN)
            self.assertEqual(written, [ARRIVED, IN_PLACE, *names], name)

    def test_a_system_that_is_not_posix_is_asked_for_no_directory(self):
        written, real = self.on_the_disk(), self.archive.place

        def place(*given):
            with mock.patch.object(os, "name", "nt"):
                return real(*given)

        with self.directories() as (opened, _), mock.patch.object(self.archive, "place", place):
            self.assertEqual(self.longer(), TAKEN)
        self.assertEqual((written, opened), ([ARRIVED, IN_PLACE], []))
        self.is_held(LONGER)

    def on_the_disk(self, mac: bool = False) -> list:
        """What is written to the disk from now on, in its order: what arrived, the file in its
        place, and of a directory above it the path. A Mac (`mac`) does that at a request of its
        own, whatever system this is."""
        real, written = os.fsync, []

        def to_the_disk(handle, _request=None):
            path, found = self.file(self.client, self.name), os.fstat(handle)
            if stat.S_ISDIR(found.st_mode):
                written.append(next(one for one in path.parents
                                    if os.path.samestat(found, one.stat())))
            else:
                # Refused for a file that is open for reading alone. Of such a one Windows writes
                # nothing to the disk, and other systems do.
                os.write(handle, b"")
                there = path.exists() and os.path.samestat(found, path.stat())
                written.append(IN_PLACE if there else ARRIVED)
            real(handle)

        requests = {"F_FULLFSYNC": 51, "fcntl": to_the_disk} if mac else {}
        for patch in (
                mock.patch.object(files, "fcntl", types.SimpleNamespace(**requests)),
                mock.patch.object(os, "fsync", (lambda _: written.append(HANDED)) if mac
                                  else to_the_disk)):
            patch.start()
            self.addCleanup(patch.stop)
        return written

    @contextlib.contextmanager
    def directories(self, refused: str | None = None,
                    refusal: OSError = OSError(errno.EINVAL, "not for a directory")):
        """The handles of the directories that are opened while this lasts, and every handle that
        is closed. The system refuses to open a directory, or to write one to the disk, where
        `refused` says so."""
        opens, closes, writes, opened, closed = os.open, os.close, os.fsync, [], []

        def open_(path, *given, **named):
            if not os.path.isdir(path):
                return opens(path, *given, **named)
            if refused == "open":
                raise refusal
            opened.append(opens(path, *given, **named))
            return opened[-1]

        def close(handle):
            closed.append(handle)
            closes(handle)

        def fsync(handle):
            if refused == "fsync" and stat.S_ISDIR(os.fstat(handle).st_mode):
                raise refusal
            writes(handle)

        with mock.patch.multiple(os, open=open_, close=close, fsync=fsync), \
                mock.patch.object(files, "fcntl", None):        # no Mac, whatever system this is
            yield opened, closed

    def test_nobody_in_the_server_reads_the_row_before_the_file_is_in_its_place(self):
        """A pass that finds a new row opens its file at once, and takes one that is not there
        for deleted."""
        real, seen = os.replace, []

        def reads() -> bool:
            could = self.store._lock.acquire(blocking=False)
            if could:
                self.store._lock.release()
            return could

        def replace(*given):
            seen.append(self.store.segment(self.client.id, self.name)["bytes"])
            other = Doing(reads)
            self.assertTrue(other.ended())
            seen.append(other.answer)
            return real(*given)

        with mock.patch.object(os, "replace", replace):
            self.assertEqual(self.longer(), TAKEN)
        self.assertEqual(seen, [160, False], "the row is written, and another thread has to wait")

    def test_also_where_the_server_ended_there_and_where_no_file_was_there(self):
        for earlier in (True, False):
            with self.subTest(earlier=earlier):
                if earlier:
                    self.earlier()
                self.cut_off(Crash())
                self.another_server()
                self.assertEqual(self.asked(), TAKEN)
                self.is_held(LONGER)
                self.archive.remove("acme", self.client.id, self.name)
                with self.store.transaction() as db:
                    db.execute("DELETE FROM segments")

    def test_also_where_the_file_that_is_there_has_as_many_bytes(self):
        """The size of the file does not tell then that it is the earlier one."""
        self.earlier()
        other = content("other bytes")
        self.assertEqual(len(other), len(content(self.name)))
        self.cut_off(Crash(), other)
        self.another_server()
        self.assertEqual(self.asked(other), (201, {"complete": True, "received": 100}))
        self.is_held(other)

    def test_a_deletion_of_the_longer_form_takes_the_row_the_earlier_file_and_what_arrived(self):
        self.earlier()
        self.cut_off(Crash())
        self.another_server()
        self.assertEqual(len(self.held(self.client)), 2)
        answer = self.delete(*STRETCH)
        self.assertEqual((answer["recordings"], answer["unfinished"]), (1, 0))
        self.nothing_is_left()
        self.assertEqual(self.asked(), DELETED)


class Hears:
    """Stands for the child that hears a recording, and has ended before anybody looks at it. It
    hears how many bytes the file has, and fails where there is none."""

    pid, returncode = None, 0       # nothing is there that could be ended

    def __init__(self, command, **_):
        task = files.read_json(command[-1])
        work = Path(task["work"])
        path = Path(task["path"])
        if path.exists():
            files.write_json(work / "words.json", {
                "turns": [{"start": 9.0, "end": 10.0, "side": "them",
                           "text": str(path.stat().st_size)}],
                "seconds": 300.0, "engine": "example", "model": None, "language": None})
        files.write_json(work / "outcome.json",
                         {"ok": True} if path.exists() else {"error": "There is no file."})
        self.stdin = io.BytesIO()

    def poll(self) -> int:
        return self.returncode


class WhatIsMadeOfItsSoundMeanwhile(Replacing):
    """The pass for meetings finds the row of a sound recording whose file is not in its place."""

    def setUp(self):
        super().setUp()
        self.name = ring.segment_name(ring.AUDIO, T0)
        patch = mock.patch.object(meetings, "measure", self.measure)
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def measure(path, ffprobe):
        """Stands for ffprobe. In every file somebody talked, and the near side holds as many
        bytes as the file."""
        if not path.exists():
            return None
        return {"far": 900_000, "near": path.stat().st_size, "seconds": float(P)}

    def near(self) -> int | None:
        """What was measured of the recording."""
        return self.store.sound(self.client.id, ring.parse_name(self.name)[1])[0]["near"]

    def test_it_is_measured_again_when_the_file_has_come(self):
        for earlier, measured in ((True, 100), (False, None)):
            with self.subTest(earlier=earlier):
                self.client = self.paired(f"laptop {earlier}")
                if earlier:
                    self.deliver(self.client, T0, T0 + 90, ring.AUDIO)
                self.cut_off(Crash())
                self.watch.once()
                self.assertEqual(self.near(), measured, "the earlier file, or that there is none")
                self.assertEqual(self.asked(), TAKEN)
                self.watch.once()
                self.assertEqual(self.near(), 160)

    def test_a_transcript_that_was_made_without_it_is_made_again(self):
        """The meeting has the same recordings after as before, so its digest does not tell."""
        self.day(self.client, T0, "qqqqL.LLqqqqqLLLqqqq")
        self.name = ring.segment_name(ring.AUDIO, T0 + 5 * P)
        for size, state in ((160, "ready"), (170, "failed"), (180, "running")):
            with self.subTest(state=state):
                whole = content("the middle", size)
                with mock.patch.object(os, "replace", side_effect=Crash), \
                        self.assertRaises(Crash):
                    self.request(self.client, self.name, whole, T0 + 6 * P - 1)
                self.watch.once()
                meetings = self.store.meetings("acme")
                for meeting in meetings:
                    self.assertTrue(self.store.mark_meeting("acme", meeting["id"], state, "why"))
                self.assertEqual(self.question(self.client, self.name, whole,
                                               T0 + 6 * P - 1)[0], 201)
                [now, other] = self.store.meetings("acme")
                self.assertEqual((now["state"], now["reason"]), ("waiting", None))
                self.assertEqual((other["state"], other["reason"]), (state, "why"),
                                 "a meeting of another time")
                self.watch.once()
                self.assertEqual((self.near(), self.meetings()),
                                 (size, [(3, 9, "waiting"), (12, 17, state)]))
                self.assertEqual([found["sound"] for found in self.store.meetings("acme")],
                                 [found["sound"] for found in meetings])

    def heard(self) -> list[int]:
        """What the transcript of the one meeting heard, once the maker has looked until nothing is
        due any more."""
        with mock.patch.object(transcribe.subprocess, "Popen", Hears), \
                mock.patch.object(transcribe.engines, "choose", return_value=(object(), None)):
            for _ in range(9):
                self.maker.tend()
        self.assertIsNone(self.maker.child)
        [meeting] = self.store.meetings("acme")
        self.assertEqual(meeting["state"], "ready")
        return [int(turn["text"]) for turn in self.store.heard.transcript(meeting)["turns"]]

    def test_a_transcript_that_is_begun_before_it_is_measured_again_has_it_too(self):
        """The maker looks after every pass and every two seconds, and a pass can end before it
        has measured everything."""
        self.day(self.client, T0, "qqqqL.LLqqqq")
        self.name = ring.segment_name(ring.AUDIO, T0 + 5 * P)
        with mock.patch.object(os, "replace", side_effect=Crash), self.assertRaises(Crash):
            self.request(self.client, self.name, LONGER, T0 + 6 * P - 1)
        self.watch.once()
        self.assertEqual(self.heard(), [100] * 5, "of the six recordings one had no file")
        self.assertEqual(self.question(self.client, self.name, LONGER, T0 + 6 * P - 1), TAKEN)
        whole = [100, 100, 160, 100, 100, 100]
        self.assertEqual(self.heard(), whole)
        self.watch.once()
        self.assertEqual(self.heard(), whole)

    def test_the_transcripts_that_are_made_again_are_those_in_which_it_counted(self):
        first, last = T0 + P, T0 + 3 * P
        self.store.set_meetings("acme", self.client.id, 0, [
            {"start": first, "end": last, "sound": "a" * 64}])
        [meeting] = self.store.meetings("acme")
        whole, earlier = "b" * 64, "c" * 64
        for start, measured, resumed, state in (
                (first - 1, whole, True, "ready"), (first, whole, True, "waiting"),
                (last - 1, whole, True, "waiting"), (last, whole, True, "ready"),
                # A recording of the picture has no words. One whose earlier form was measured has
                # its new bytes heard, whatever the measurement says until it is measured again.
                (first, None, True, "ready"), (first, earlier, True, "waiting"),
                # The same bytes that come a second time are what was heard.
                (first, whole, False, "ready")):
            with self.subTest(start=start - first, measured=measured, resumed=resumed):
                track = ring.AUDIO if measured else ring.VIDEO
                name = ring.segment_name(track, start)
                if not resumed:
                    self.store.record_segment(
                        self.client.id, "acme", name, track, start, 160, whole)
                self.store.mark_meeting("acme", meeting["id"], "ready")
                if measured:
                    self.store.note_sound(self.client.id, "acme", name, start, measured, None)
                self.assertTrue(self.store.record_segment(
                    self.client.id, "acme", name, track, start, 160, whole, resumed=resumed))
                self.assertEqual(self.store.meetings("acme")[0]["state"], state)
                self.assertEqual([row["name"] for row in self.store.unmeasured(9)],
                                 [name] if measured and (resumed or measured != whole) else [])
                with self.store.transaction() as db:
                    db.execute("DELETE FROM segments")


class WhatIsReadOnItMeanwhile(Reading):
    """The reading of the screens finds the row of a recording whose file is not in its place."""

    def test_the_earlier_file_is_not_read_for_it_and_the_longer_one_is_when_it_has_come(self):
        name = self.recorded()
        self.looks()
        self.child.reads((0, "earlier"), (10_000, "earlier"))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.read(name), {0: "earlier", 10_000: "earlier"})
        with mock.patch.object(os, "replace", side_effect=Crash), self.assertRaises(Crash):
            self.recorded(size=160)
        self.looks(20)
        self.assertEqual((self.begun(), self.read(name)), ([(name, 1)], {}))
        self.assertEqual(self.texts.recording(self.studio.id, name)["reason"], text_pass.UNREAD)
        self.assertEqual(self.question(self.studio, name, content(name, 160), T0 + 299)[0], 201)
        self.looks(20)
        self.child.reads((0, "longer"), (10_000, "longer"))
        self.child.is_done()
        self.looks()
        self.assertEqual((self.begun(), self.read(name)),
                         ([(name, 1)] * 2, {0: "longer", 10_000: "longer"}))


if __name__ == "__main__":
    unittest.main()
