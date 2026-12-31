"""What a loss of power leaves of the recordings.

What a program writes is in the memory of the system at first, for half a minute and longer, and a
loss of power takes it from there. No test can cut the power. So the disk is pretended here: it has
of each file what was in it when the file was last written out to the disk, and nothing of a file
that never was.
"""

import errno
import io
import os
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client.recorder import supervisor
from jobos.client.uploader import Uploader
from tests import test_segment_end as recordings
from tests.test_fast_told_documents import section


class Disk:
    """The disk under the recordings in `directory`, from now to the end of the test.

    That of a Mac (`mac`) has a memory of its own, which a loss of power takes as well. `fsync` puts
    a file there and `F_FULLFSYNC` on the disk."""

    FULL = 51
    """What the headers of macOS have for `F_FULLFSYNC`."""

    def __init__(self, case, directory, mac=False):
        self.directory, self.has, self.mac = Path(directory), {}, mac
        self.refuses = None         # the error with which it takes nothing
        self.written = []           # the names of the files that were written out, in their order
        self.through = []           # those that a Mac was asked to have on the disk itself
        self.idle = threading.Event()       # while it is not set, the disk is busy
        self.idle.set()
        self.asked = []             # the names of the files that it was asked for, also while busy
        self.reached = threading.Event()    # set once it was asked for one
        self.sync = os.fsync
        case.enterContext(mock.patch.object(os, "fsync", self.fsync))
        requests = {"F_FULLFSYNC": self.FULL, "fcntl": self.fcntl} if mac else {}
        case.enterContext(mock.patch.object(files, "fcntl", types.SimpleNamespace(**requests)))

    def behind(self, handle):
        """The recording that is open as `handle`, as a list of one or none."""
        found = os.fstat(handle)
        these = [path for path in self.recordings() if os.path.samestat(found, path.stat())]
        self.asked += [path.name for path in these]
        if these:
            self.reached.set()
            if not self.idle.wait(10):
                raise AssertionError("nobody has the disk idle again while this waits for it")
        if these and self.refuses is not None:
            raise self.refuses
        return these

    def fsync(self, handle):
        for path in self.behind(handle):
            self.written.append(path.name)
            if not self.mac:
                self.has[path.name] = path.read_bytes()
        self.sync(handle)

    def fcntl(self, handle, request):
        assert request == self.FULL, request
        for path in self.behind(handle):
            self.through.append(path.name)
            self.has[path.name] = path.read_bytes()

    def recordings(self):
        return [path for path in self.directory.iterdir() if ring.parse_name(path.name)]

    def cut(self):
        """The power goes and comes back: of each file there is what the disk had."""
        for path in self.recordings():
            if path.read_bytes() != self.has.get(path.name, b""):
                path.write_bytes(self.has.get(path.name, b""))


class AtOnce(threading.Thread):
    """A thread that has ended when its start returns."""

    def start(self):
        super().start()
        self.join()


class WhenWaitedFor:
    """A thread that does nothing before somebody waits for its end."""

    def __init__(self, target, args, daemon):
        self.work, self.over = lambda: target(*args), False

    def start(self):
        pass

    def is_alive(self):
        return not self.over

    def join(self, _seconds=None):
        if not self.over:
            self.work()
            self.over = True


class Passes(recordings.Recording):
    """The recorder's passes over files that stand-ins for its encoders write."""

    THREAD = AtOnce

    def setUp(self):
        super().setUp()
        self.disk = Disk(self, self.root)
        self.enterContext(mock.patch.object(
            supervisor, "threading", types.SimpleNamespace(Thread=self.THREAD)))
        self.made.logfh = io.StringIO()

    def on_the_disk(self, encoders=None):
        """Of each of these encoders, whether the disk has all that it has written so far."""
        return [self.disk.has.get(one.path.name) == one.path.read_bytes()
                for one in encoders or self.encoders]

    def goes_on(self, seconds):
        """The recording goes on for so long, and each encoder writes something at its end."""
        self.moment += seconds
        for encoder in self.encoders:
            if encoder.code is None:
                encoder.write(b"more")

    def said(self):
        """The lines of the recorder's log."""
        return self.made.logfh.getvalue().splitlines()

    def next_files(self):
        """Steps from the end of a period to the moment at which both older encoders have ended."""
        def period_ends():
            self.moment = recordings.T0 + 301.0

        def they_end():
            for encoder in self.encoders[:2]:
                encoder.finish()

        return period_ends, they_end


class WhileItIsRecorded(Passes):
    def test_what_is_recorded_is_written_out_every_five_seconds(self):
        """Passes come more often than that where something happens, and wake no disk for it."""
        found = []

        def step(seconds):
            def looks():
                found.append((self.on_the_disk(), len(self.disk.written)))
                self.goes_on(seconds)
            return looks

        self.record(*map(step, (5, 4, 0.75, 0.25, 0)))
        self.assertEqual(found, [([False] * 2, 0), ([True] * 2, 2), ([False] * 2, 2),
                                 ([False] * 2, 2), ([True] * 2, 4)])

    def test_a_clock_that_was_set_back_holds_it_up_no_longer(self):
        found = []
        self.record(lambda: self.goes_on(5), lambda: self.goes_on(-8),
                    lambda: found.extend(self.on_the_disk()))
        self.assertEqual(found, [True] * 2)

    def test_the_end_of_a_file_that_was_closed_is_written_out_as_well(self):
        """The next file is open by the time of the next pass, and nobody names the one before it
        any more."""
        found = []
        self.record(*self.next_files(), lambda: found.extend(self.on_the_disk()),
                    lambda: self.goes_on(5), lambda: found.extend(self.on_the_disk()),
                    self.disk.written.clear, lambda: self.goes_on(5), lambda: None)
        self.assertEqual(len(self.encoders), 4)
        self.assertEqual(found[4:], [True] * 4)
        self.assertEqual(set(self.disk.written), {one.path.name for one in self.encoders[2:]},
                         "a closed file is written out once more, and not for ever")

    def test_so_is_that_of_one_that_was_closed_right_after_it_was_written_out(self):
        """The encoder has ended by itself before the next pass, which finds no file of it open."""
        found = []
        self.record(lambda: self.goes_on(5), lambda: self.encoders[0].finish(), lambda: None,
                    lambda: self.goes_on(5), lambda: found.extend(self.on_the_disk(
                        self.encoders[:1])))
        self.assertEqual(found, [True])

    def begins_after_a_pass(self, track):
        """A file of this track begins after a pass, and what has not been written since is due
        before the next one. Which files the disk was given then, in their order."""
        new, given = Path(self.root, ring.segment_name(track, self.moment + 2)), []

        def begins():
            self.disk.written.clear()
            new.write_bytes(recordings.BEGINNING)
            self.moment += 5

        self.record(lambda: None, begins, lambda: given.extend(self.disk.written))
        return new.name, given

    def test_so_is_a_sound_that_ffmpeg_has_begun_since_the_last_pass(self):
        """ffmpeg cuts the files of the sound itself. The next pass is the first that knows of the
        new one, and the write-out after that can come ten seconds after its beginning."""
        name, given = self.begins_after_a_pass(ring.AUDIO)
        self.assertEqual((given[0], len(given)), (name, 3), "the newest comes first")

    def test_so_is_a_film_that_has_its_first_picture_since_then(self):
        name, given = self.begins_after_a_pass(ring.VIDEO)
        self.assertEqual((given[0], len(given)), (name, 3), "the newest comes first")

    def test_what_is_known_is_written_out_where_the_ring_cannot_be_listed(self):
        self.record(lambda: self.goes_on(1))
        name = self.encoders[0].path.name
        self.disk.written.clear()
        with mock.patch.object(files, "names", side_effect=PermissionError(errno.EACCES, "no")):
            self.made.have_written({name})
        self.assertEqual(self.disk.written, [name])

    def test_nothing_is_missing_once_the_recorder_has_ended(self):
        self.record(lambda: self.goes_on(5), lambda: self.goes_on(1))
        self.assertEqual([encoder.code for encoder in self.encoders], [255] * 2)
        self.assertEqual(self.on_the_disk(), [True] * 2)

    def test_a_disk_that_does_not_take_it_ends_no_recorder(self):
        """The encoder meets the same disk, and what becomes of that is seen where it is."""
        self.disk.refuses = OSError(errno.EIO, "Input/output error")
        states = []
        self.record(lambda: self.goes_on(5), lambda: states.extend(
            files.read_json(self.cfg["status_path"])[track]["state"]
            for track in ("video", "audio")))
        self.assertEqual(states, ["running"] * 2)
        self.assertEqual(set(self.disk.asked), {one.path.name for one in self.encoders},
                         "it is asked for the other file all the same")

    def test_that_a_disk_refuses_is_said_once_until_it_has_taken_it_again(self):
        def refuses(error=OSError(errno.EIO, "Input/output error")):
            self.disk.refuses = error

        later = [lambda: self.goes_on(5)] * 2
        self.record(refuses, *later, lambda: refuses(None), *later, refuses, *later)
        said = [line for line in self.said() if "Input/output error" in line]
        self.assertEqual(len(said), 2, said)
        self.assertIn("a loss of power would take more than some seconds of the recording", said[0])

    def test_a_file_that_has_gone_is_no_refusal(self):
        def gone(_path):
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")

        with mock.patch.object(files, "write_out", gone):
            self.record(lambda: self.goes_on(5), lambda: None)
        self.assertEqual([line for line in self.said() if "No such file" in line], [])

    def test_nor_is_one_that_windows_does_not_open_for_a_moment(self):
        """While a virus scanner reads it, for example."""
        write_out, tries = files.write_out, []

        def refused(path):
            tries.append(path)
            if len(tries) == 1:
                raise PermissionError(errno.EACCES, "Permission denied")
            write_out(path)

        with mock.patch.object(files, "WINDOWS", True), mock.patch.object(files.time, "sleep"), \
                mock.patch.object(files, "write_out", refused):
            self.record(lambda: self.goes_on(5), lambda: None)
        self.assertGreater(len(tries), 2)
        self.assertEqual([line for line in self.said() if "Permission denied" in line], [])

    def test_the_newest_files_come_first(self):
        written = []
        self.record(lambda: self.goes_on(5), *self.next_files(), lambda: None,
                    self.disk.written.clear, lambda: self.goes_on(5),
                    lambda: written.extend(self.disk.written))
        old, new = ({one.path.name for one in self.encoders[at:at + 2]} for at in (0, 2))
        self.assertEqual((set(written[:2]), set(written[2:])), (new, old))


class WhileTheDiskIsBusy(Passes):
    """Another program writes all the time. A disk with spinning plates took ten seconds for a film
    then."""

    THREAD = threading.Thread

    def test_the_recorder_goes_on_and_sees_that_the_person_pauses(self):
        gates = []

        def looks():
            gates.append(files.read_json(self.cfg["status_path"])["capture"]["gate"])

        def encoders_end():
            for encoder in self.encoders:
                encoder.finish()

        self.record(self.disk.idle.clear, lambda: self.goes_on(5), lambda: None, looks,
                    Path(self.cfg["pause_path"]).touch, encoders_end, lambda: None, looks,
                    self.disk.idle.set)
        self.assertEqual(gates, ["recording", "paused"])

    def test_no_second_write_out_begins_beside_the_first(self):
        asked = []
        self.record(self.disk.idle.clear, lambda: self.goes_on(5),
                    lambda: self.assertTrue(self.disk.reached.wait(30)),
                    *[lambda: self.goes_on(5)] * 3, lambda: asked.extend(self.disk.asked),
                    self.disk.idle.set)
        self.assertEqual(len(asked), 1)
        self.assertEqual(self.on_the_disk(), [True] * 2, "what came meanwhile follows")

    def test_a_disk_that_does_not_answer_does_not_keep_the_recorder_from_its_end(self):
        def answers():
            self.disk.idle.set()
            self.made.writing_out.join()

        self.addCleanup(answers)
        with mock.patch.object(supervisor, "STOP_SECONDS", 0.05):
            self.record(self.disk.idle.clear, lambda: self.goes_on(5), lambda: None)
        self.assertEqual(files.read_json(self.cfg["status_path"])["video"]["state"], "stopped")
        self.assertTrue(self.made.writing_out.is_alive(), "the thread still waits for the disk")
        self.assertEqual(sum("the disk is busy" in line for line in self.said()), 1)


class AtTheEnd(Passes):
    THREAD = WhenWaitedFor

    def test_the_recorder_waits_for_what_is_under_way_and_for_what_came_after_it(self):
        """The one that is under way since the first files were open knows nothing of the next."""
        self.record(lambda: self.goes_on(5), *self.next_files(), lambda: None, lambda: None,
                    lambda: self.goes_on(1))
        self.assertEqual(len(self.encoders), 4)
        self.assertEqual(self.on_the_disk(), [True] * 4)
        self.assertEqual([line for line in self.said() if "the disk is busy" in line], [])

    def test_it_waits_for_the_last_one_as_well(self):
        """The one before it was through when the encoders wrote the end of their files."""
        self.record(lambda: self.goes_on(5), lambda: self.made.writing_out.join(),
                    lambda: self.goes_on(1))
        self.assertEqual(self.on_the_disk(), [True] * 2)

    def test_the_uploader_does_not_take_a_file_for_safe_before_it_is(self):
        """The recorder's own write-out is under way all the time here, and the films that it has
        closed meanwhile are sent."""
        asked, safe = self.server.upload_stands, []

        def stands(name, *given):
            safe.append(self.disk.has.get(name) == Path(self.root, name).read_bytes())
            return asked(name, *given)

        with mock.patch.object(self.server, "upload_stands", stands):
            self.record(lambda: self.goes_on(5), *self.next_files(), lambda: None,
                        lambda: self.goes_on(90), lambda: self.uploader.run_once(quiet=0))
        self.assertGreaterEqual(len(safe), 2)
        self.assertEqual(set(safe), {True})


class WhileAMacRecords(recordings.Recording):
    def test_what_is_recorded_is_handed_to_the_drive_and_not_waited_for(self):
        """Every five seconds that would keep the drive at work, and take the longer the more
        another program has written."""
        disk = Disk(self, self.root, mac=True)

        def goes_on():
            self.moment += 5
            for encoder in self.encoders:
                encoder.write(b"more")

        self.record(goes_on, goes_on, lambda: None)
        self.assertEqual(set(disk.written), {one.path.name for one in self.encoders})
        self.assertEqual(disk.through, [])


class OnceTheServerHasIt(unittest.TestCase):
    """The server's word that it has a recording lets the ring drop its file. Until that has
    happened both have one, and the recorder sends a file again that has changed since."""

    MAC = False

    def setUp(self):
        self.ring = self.enterContext(tempfile.TemporaryDirectory())
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()), "sent.json")
        self.disk = Disk(self, self.ring, self.MAC)
        self.server = recordings.Server()
        self.names = [ring.segment_name(ring.VIDEO, recordings.T0 + 300 * number)
                      for number in range(2)]
        self.film = recordings.BEGINNING + recordings.END
        for name in self.names:
            Path(self.ring, name).write_bytes(self.film)
            self.disk.has[name] = recordings.BEGINNING      # what an earlier pass wrote out

    def sends(self):
        """What the server takes in a pass of the uploader over a ring that nobody writes."""
        self.server.got.clear()
        Uploader(self.server, self.ring, self.state).run_once(quiet=0)
        return self.server.got

    def test_the_file_is_on_the_disk_before_the_server_hears_of_it(self):
        asked = self.server.upload_stands

        def stands(name, *given):
            self.assertEqual(self.disk.has.get(name), self.film)
            return asked(name, *given)

        with mock.patch.object(self.server, "upload_stands", stands):
            self.assertEqual(self.sends(), [(name, self.film) for name in self.names])

    def test_no_shorter_file_takes_its_place_after_a_loss_of_power(self):
        """The newest file of a track stays in the ring once it is delivered."""
        self.assertEqual(len(self.sends()), 2)
        self.disk.cut()
        self.assertEqual(self.sends(), [])
        self.assertEqual(Path(self.ring, self.names[1]).read_bytes(), self.film)

    def test_one_that_the_disk_does_not_take_is_sent_all_the_same(self):
        self.disk.refuses = OSError(errno.EIO, "Input/output error")
        self.assertEqual(self.sends(), [(name, self.film) for name in self.names])

    def test_nor_does_one_wait_that_is_closed_to_writers(self):
        opened = open

        def refused(path, mode="r", *given, **named):
            if "+" in mode:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return opened(path, mode, *given, **named)

        with mock.patch.object(files, "open", refused, create=True), \
                mock.patch.object(files, "PATIENCE", 0):
            self.assertEqual(self.sends(), [(name, self.film) for name in self.names])


class OnceTheServerHasItFromAMac(OnceTheServerHasIt):
    MAC = True

    def test_a_volume_without_that_request_is_written_out_as_far_as_it_goes(self):
        """A network drive has none, for example."""
        def refused(handle, request):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        with mock.patch.object(files.fcntl, "fcntl", refused):
            self.assertEqual(self.sends(), [(name, self.film) for name in self.names])
        self.assertEqual(self.disk.written, self.names)


class TheGuide(unittest.TestCase):
    def test_it_says_how_often_a_recording_is_written_out(self):
        self.assertEqual(supervisor.WRITE_OUT_SECONDS, 5)
        self.assertIn("What is recorded is written to the disk every five seconds",
                      section("docs/capture.md", "### A computer that loses its power"))


if __name__ == "__main__":
    unittest.main()
