"""A file of the ring is sent, noted as delivered and removed when no writer of the recorder will
write it again, and not before.

At the end of a period the recorder opens the next file before it ends the encoder of the one
before. That encoder then still has to write the pictures that it held back and the length of its
file. So there is a moment in which a file has a later one and is still written, and a pass of the
uploader can fall into it.
"""

import ctypes
import os
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client.recorder import supervisor as S
from jobos.client.uploader import Pass, Uploader
from tests import test_recorder_supervisor as recorders

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the beginning of a period
FFMPEG = shutil.which("ffmpeg")

HEADER = b"\x1a\x45\xdf\xa3" + bytes(600)
BEGINNING = HEADER + ring.CLUSTER + b"pictures "
END = ring.CLUSTER + b"the last pictures, and how long the file is"


class Server:
    """A server that takes what it is sent. `got` has the name and the bytes of each delivery
    that was completed, in their order."""

    def __init__(self):
        self.got, self.parts = [], {}

    def upload_stands(self, name, digest, total, ended):
        return {"complete": False, "received": len(self.parts.get((name, digest), b""))}

    def upload_piece(self, name, digest, total, first, data, ended):
        held = self.parts[name, digest] = self.parts.get((name, digest), b"")[:first] + data
        if len(held) < total:
            return {"complete": False, "received": len(held)}
        self.got.append((name, self.parts.pop((name, digest))))
        return {"complete": True, "received": total}


class Feeder(recorders.Process):
    """The program that an encoder reads from. It ends as soon as it is told to."""

    def __init__(self):
        super().__init__()
        self.stdout = mock.Mock()


class Encoder(recorders.Process):
    """An ffmpeg that writes one file. It makes the file when it starts, and names it by that second
    where `path` is a pattern. Told to end, it goes on until the test lets it finish, and then writes
    the end of the file."""

    def __init__(self, path, clock):
        super().__init__()
        self.path, self.clock = Path(time.strftime(path, time.gmtime(clock()))), clock
        self.write(BEGINNING)

    def write(self, data):
        with open(self.path, "ab") as out:
            out.write(data)
        os.utime(self.path, (self.clock(), self.clock()))

    def send_signal(self, number):
        self.signals.append(number)

    def finish(self):
        self.write(END)
        self.code = 255


class Recording(recorders.Case):
    """The recorder as it is, with stand-ins for the programs of its writers, and an uploader over
    its ring. Both read one clock, which a test moves."""

    def setUp(self):
        super().setUp()
        Path(self.cfg["bound_path"]).touch()
        self.cfg.update(signal_poll_seconds=0.25)
        self.enterContext(mock.patch.object(S, "PASS_SECONDS", 0.25))
        self.moment = T0 + 10.0
        self.enterContext(mock.patch.object(S, "now", lambda: self.moment))
        self.enterContext(mock.patch.object(S, "process_start", return_value="a start"))
        self.enterContext(mock.patch.object(S.subprocess, "Popen", side_effect=self.launch))
        self.encoders = []
        self.made = self.capturing_ring()
        self.server = Server()
        self.uploader = Uploader(self.server, self.root, Path(self.tmp) / "uploaded.json",
                                 clock=lambda: self.moment)

    def launch(self, command, **_kwargs):
        if command[0] == "feeder":
            return Feeder()
        self.encoders.append(Encoder(command[-1], lambda: self.moment))
        return self.encoders[-1]

    def record(self, *steps):
        """The recorder from its first pass to its end. Whenever it waits, one of `steps` is
        taken: between two passes, and while it waits for an encoder to end. After the last of
        them it is told to stop, and its encoders end."""
        steps, taking = list(steps), []

        def waits(_seconds):
            if taking:
                return              # the step itself asks the lock on the ring
            if not steps:
                self.made.stop_flag = True
                for encoder in self.encoders:
                    if encoder.code is None:
                        encoder.finish()
                return
            taking.append(True)
            try:
                steps.pop(0)()
            finally:
                taking.clear()

        # The waits of the recorder alone. A file that Windows refuses for a moment is waited for
        # as well (`files.patiently`), and that is no step.
        clock = SimpleNamespace(**{**vars(time), "sleep": waits})
        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S, "time", clock):
                self.assertEqual(self.made.run(), 0)
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        self.assertEqual(steps, [], "the recorder did not wait as often as the test takes steps")

    def says(self):
        """What the recorder's status says of the files that are open."""
        return files.read_json(self.cfg["status_path"])["writing"]

    def next_period(self):
        self.moment += ring.PERIOD

    def in_the_ring(self):
        return recorders.segment_files(self.root)


class AChangeOfFiles(Recording):
    """Passes of the uploader while an encoder ends, and after."""

    OLD = [ring.segment_name(track, T0 + 10) for track in "av"]
    NEW = [ring.segment_name(track, T0 + 310) for track in "av"]

    def change(self, before=None, ends=lambda encoder: None):
        """A change of files of both tracks, with a pass of the uploader while each of the two
        encoders ends, and two when both have ended. `before` is what happens in the first
        period, where the encoders do not write up to its end. `ends` is done with an encoder
        that is ending, right before the pass."""
        self.passes = []

        def a_pass():
            self.passes.append(self.uploader.run_once())

        def over():
            if before is not None:
                before()
            self.next_period()
            if before is None:
                for encoder in self.encoders:
                    encoder.write(b"")

        def while_one_ends(encoder):
            self.assertIsNone(encoder.code)
            self.assertEqual(len(self.encoders), 3 + self.encoders.index(encoder),
                             "the next file is there")
            ends(encoder)
            a_pass()
            encoder.finish()

        self.record(over, lambda: while_one_ends(self.encoders[0]),
                    lambda: while_one_ends(self.encoders[1]), lambda: (a_pass(), a_pass()))

    def whole_and_once(self):
        """Hold that nothing was done with the old files before both encoders had ended, and that
        each was then sent as its encoder left it, once, and removed."""
        for number, done in enumerate(self.passes[:2]):
            self.assertEqual((done.sent, done.removed, done.waiting), ([], [], 0), number)
        self.assertEqual(self.passes[2].sent, self.OLD)
        self.assertEqual(sorted(self.passes[2].removed), self.OLD)
        self.assertEqual((self.passes[3].sent, self.passes[3].removed), ([], []))

    def test_a_file_is_sent_once_and_whole_after_its_encoder_has_ended(self):
        self.change()
        self.whole_and_once()
        self.assertEqual(self.server.got, [(name, BEGINNING + END) for name in self.OLD])
        self.assertEqual(self.in_the_ring(), self.NEW)

    def test_so_it_is_on_windows(self):
        """There the encoder is told nothing and ends when its input has ended, and the time of a
        file's last write can stay where it was while the file is open."""
        self.enterContext(mock.patch.object(S, "WINDOWS", True))
        self.change(ends=lambda encoder: os.utime(encoder.path, (T0 + 10, T0 + 10)))
        self.assertEqual([encoder.signals for encoder in self.encoders[:2]], [[], []])
        self.whole_and_once()
        self.assertEqual(self.server.got, [(name, BEGINNING + END) for name in self.OLD])

    def test_a_file_that_holds_nothing_so_far_is_not_taken_for_one_that_never_will(self):
        """An encoder can hold back every picture of a short recording until it ends."""
        self.change(ends=lambda encoder: encoder.path.write_bytes(HEADER))
        self.whole_and_once()
        self.assertEqual(self.server.got, [(name, HEADER + END) for name in self.OLD])

    def test_a_file_whose_encoder_stands_still_is_not_sent_before_its_end(self):
        """It has not grown for minutes, as the newest of its track. Its encoder still ends it."""
        def stood_still():
            self.moment += 200
            self.assertEqual(self.uploader.run_once(), Pass())
            self.moment -= 200

        self.change(before=stood_still)
        self.whole_and_once()
        self.assertEqual(self.server.got, [(name, BEGINNING + END) for name in self.OLD])


class WhatTheRecorderSays(Recording):
    """The word `writing` in the status: for each track the file that an encoder has open."""

    def names(self, track, start):
        return {track: ring.segment_name(track, start)}

    def test_the_file_of_each_track_and_the_next_one_once_the_encoder_before_has_ended(self):
        first = self.names("v", T0 + 10) | self.names("a", T0 + 10)
        said = []

        def look(finish=None):
            said.append(self.says())
            if finish is not None:
                self.encoders[finish].finish()

        self.record(lambda: (look(), self.next_period()), lambda: look(0), lambda: look(1), look)
        self.assertEqual(said, [first, first, first,
                                self.names("v", T0 + 310) | self.names("a", T0 + 310)])
        self.assertEqual(self.says(), {"v": None, "a": None}, "the recorder has ended")

    def test_none_while_nothing_is_recorded_and_the_next_file_after_that(self):
        """A pause, a screen that is locked and a pairing that has ended look alike here."""
        said = []

        def look():
            said.append(self.says())

        def stops():
            self.made.capture.answer = ""

        def goes_on():
            look()
            self.moment += 20
            self.made.capture.answer = "screen 1"

        self.record(stops, lambda: self.encoders[0].finish(), lambda: self.encoders[1].finish(),
                    goes_on, look)
        self.assertEqual(said, [{"v": None, "a": None},
                                self.names("v", T0 + 30) | self.names("a", T0 + 30)])

    def test_an_encoder_that_ended_by_itself_has_no_file_open(self):
        said = []

        def ends():
            self.encoders[0].finish()
            said.append(self.made.status([{}, {}])["writing"])
            self.moment += 5

        self.record(ends, lambda: said.append(self.says()))
        self.assertEqual(said, [{"v": None} | self.names("a", T0 + 10),
                                self.names("v", T0 + 15) | self.names("a", T0 + 10)])

    def test_an_encoder_that_could_not_be_ended_still_has_its_file_open(self):
        """The recorder gives up the wait for a killed one after some seconds. The system has not
        ended it, and nobody knows what it is about to write."""
        said = []

        @staticmethod
        def hangs(*_programs, **_more):
            """`_stop_pair` with a program that no signal ends."""

        def look():
            said.append(self.says()["v"])

        with mock.patch.object(S.Writer, "_stop_pair", hangs):
            self.record(self.next_period, look, lambda: self.encoders[0].finish(), look)
        self.assertEqual(said, [ring.segment_name("v", T0 + 10), ring.segment_name("v", T0 + 310)])

    def test_a_display_that_changed_its_size(self):
        """The encoder is ended before the next one starts there."""
        self.made.capture = self.made.writers[0].capture = self.made.writers[1].capture = None
        self.enterContext(mock.patch.object(S, "desktop_signal", return_value=":7"))
        sizes = ["1280x720"]
        self.enterContext(mock.patch.object(S, "display_size", side_effect=lambda *_: sizes[0]))
        said = []

        def changes():
            sizes[0] = "1920x1080"
            self.moment += 31
            for encoder in self.encoders:
                encoder.write(b"more pictures")

        self.record(changes, lambda: self.encoders[0].finish(), lambda: said.append(self.says()))
        self.assertEqual(said, [self.names("v", T0 + 41) | self.names("a", T0 + 10)])


class Cutting(recorders.Process):
    """An ffmpeg that goes on from file to file and names the files itself."""

    def finish(self):
        self.code = 255


class FilesThatFfmpegCuts(Recording):
    """One encoder that goes on from file to file, as for the picture on Wayland."""

    def setUp(self):
        super().setUp()
        self.made.capture.lasting = ("video",)

    def launch(self, command, **kwargs):
        """The test makes the files of such an encoder."""
        if command[-1] != self.made.writers[0].pattern():
            return super().launch(command, **kwargs)
        self.encoders.append(Cutting())
        return self.encoders[-1]

    def test_the_newest_that_the_encoder_has_begun(self):
        """It ends a file before it opens the next (`WhatFfmpegDoes`)."""
        before = recorders.put(self.root, "v", T0 - 100)
        said = []

        def begins(start):
            said.append(self.says()["v"])
            recorders.put(self.root, "v", start)

        self.record(lambda: begins(T0 + 10), lambda: begins(T0 + 300),
                    lambda: said.append(self.says()["v"]))
        self.assertEqual(said, [None, ring.segment_name("v", T0 + 10),
                                ring.segment_name("v", T0 + 300)])
        self.assertTrue(os.path.exists(before))
        self.assertIsNone(self.says()["v"], "the encoder has ended")


class ASoundThatFfmpegCuts(Recording):
    """Both encoders go on from file to file, as on macOS: what the status says of the files
    of the sound, and what the uploader then takes for finished."""

    def setUp(self):
        super().setUp()
        self.made.capture.lasting = ("video", "audio")

    def launch(self, command, **kwargs):
        """The test makes the files of both encoders."""
        if command[-1] not in [writer.pattern() for writer in self.made.writers]:
            return super().launch(command, **kwargs)
        self.encoders.append(Cutting())
        return self.encoders[-1]

    def begins(self, start):
        for track in "va":
            path = Path(self.root, ring.segment_name(track, start))
            path.write_bytes(BEGINNING)
            os.utime(path, (self.moment, self.moment))

    def names(self, start):
        return {track: ring.segment_name(track, start) for track in "va"}

    def test_the_status_names_the_newest_file_of_the_sound_that_its_encoder_has_begun(self):
        before = recorders.put(self.root, "a", T0 - 100)
        said = []

        def begins(start):
            said.append(self.says())
            self.begins(start)

        self.record(lambda: begins(T0 + 10), lambda: (self.next_period(), begins(T0 + 300)),
                    lambda: said.append(self.says()))
        self.assertEqual(said, [{"v": None, "a": None}, self.names(T0 + 10),
                                self.names(T0 + 300)])
        self.assertEqual(len(self.encoders), 2, "no change of files starts a program")
        self.assertTrue(os.path.exists(before))
        self.assertEqual(self.says(), {"v": None, "a": None}, "the encoders have ended")

    def test_the_uploader_takes_what_was_begun_before_the_open_file_and_leaves_that_one(self):
        passes = []

        def a_pass():
            passes.append(self.uploader.run_once())

        def cut():
            self.next_period()
            self.begins(T0 + 300)

        self.record(lambda: self.begins(T0 + 10), a_pass, cut, a_pass, a_pass)
        old, new = sorted(self.names(T0 + 10).values()), sorted(self.names(T0 + 300).values())
        self.assertEqual([(sorted(done.sent), sorted(done.removed)) for done in passes],
                         [([], []), (old, old), ([], [])])
        self.assertEqual(self.in_the_ring(), new)
        # Until the recorder has ended: then no encoder has a file open.
        self.assertEqual(sorted(self.uploader.run_once(quiet=0.0).sent), new)

    def test_an_encoder_that_could_not_be_ended_still_has_the_newest_of_its_files_open(self):
        """The one that was started in its place has begun a file as well by then."""
        said = []

        @staticmethod
        def hangs(*_programs, **_more):
            """`_stop_pair` with a program that no signal ends."""

        def new_programs():
            self.moment += 100
            self.made.writers[1].renew = True

        def begins():
            self.assertEqual(len(self.encoders), 3)
            recorders.put(self.root, "a", T0 + 110)

        def look(finish=False):
            said.append(self.says()["a"])
            if finish:
                self.encoders[1].finish()

        # The recorder waits for the new file in the pass that has started its encoder. What that
        # pass had read of the ring before does not show the file yet, so the first look proves
        # nothing, and there are two while both encoders run.
        with mock.patch.object(S.Writer, "_stop_pair", hangs):
            self.record(lambda: self.begins(T0 + 10), new_programs, begins, look,
                        lambda: look(True), look)
        old, new = (ring.segment_name("a", T0 + start) for start in (10, 110))
        self.assertEqual(said, [old, old, new])


class WhoIsBelieved(unittest.TestCase):
    """What a pass goes by: the status that it finds and the lock on the ring."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "ring"
        self.root.mkdir()
        self.server, self.now = Server(), T0 + 305.0
        self.uploader = Uploader(self.server, self.root, Path(tmp.name) / "uploaded.json",
                                 clock=lambda: self.now)
        self.old, self.new = (self.segment(start) for start in (T0, T0 + 300))

    def segment(self, start, track="v", holds=BEGINNING, written=None):
        """A file of that second, last written just now or at the moment `written`."""
        name, at = ring.segment_name(track, start), written or self.now
        (self.root / name).write_bytes(holds)
        os.utime(self.root / name, (at, at))
        return name

    def status(self, *writing, state="running"):
        """A status of a recorder that says this of the open files, or nothing of them."""
        files.write_json(self.root / "status.json", {
            "version": "1", "video": {"state": state}, "audio": {"state": state},
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            **({"writing": writing[0]} if writing else {})})

    def a_recorder_runs(self):
        held = S.claim(str(self.root))
        self.addCleanup(held.close)
        return held

    def sent(self, **more):
        return self.uploader.run_once(**more).sent

    def test_a_running_recorder_that_names_a_later_file_has_ended_the_one_before(self):
        self.a_recorder_runs()
        self.status({"v": self.new, "a": None})
        self.assertEqual(self.sent(), [self.old])

    def test_the_file_that_it_names_waits_for_as_long_as_it_names_it(self):
        """A computer that was suspended while an encoder ended wakes with that still to do."""
        self.a_recorder_runs()
        self.status({"v": self.old, "a": None})
        for later in (5, 60, 86400):
            self.now = T0 + 300 + later
            os.utime(self.root / self.new, (self.now, self.now))
            self.assertEqual(self.sent(), [], later)
        self.status({"v": self.new, "a": None})
        self.assertEqual(self.sent(), [self.old])

    def test_a_status_that_is_behind_keeps_no_later_file_for_good(self):
        """One that can no longer be written goes on naming the file of its time. A file after that
        one waits until the next has been there for a minute."""
        self.a_recorder_runs()
        earlier = self.segment(T0 - 300)
        self.status({"v": earlier, "a": None})
        self.assertEqual(self.sent(), [])
        self.now = T0 + 359.9
        self.assertEqual(self.sent(), [])
        self.now = T0 + 360
        self.assertEqual(self.sent(), [self.old])

    def test_a_recorder_that_was_killed_holds_nothing_back(self):
        """Its last status names a file that nobody writes any more."""
        held = self.a_recorder_runs()
        self.status({"v": self.old, "a": None})
        self.now = T0 + 360
        self.assertEqual(self.sent(), [])
        held.close()
        self.assertEqual(self.sent(), [self.old])

    def test_where_no_lock_tells_a_new_status_is_believed(self):
        self.status({"v": self.old, "a": None})
        self.now = T0 + 360
        self.assertEqual(self.sent(), [])
        with mock.patch.object(time, "time", return_value=time.time() + 120):
            self.assertEqual(self.sent(), [self.old], "it is two minutes old")

    def test_after_a_loss_of_power_everything_before_it_is_sent(self):
        """The recorder that the computer has started again holds the ring. The status is still
        that of the one before, and the file that it names waits for the first of the new one."""
        self.a_recorder_runs()
        self.status({"v": self.new, "a": None})
        self.now = T0 + 3600
        self.assertEqual(self.sent(), [self.old])
        self.status({"v": None, "a": None})
        self.assertEqual(self.sent(), [self.new])

    def test_a_file_from_before_the_clock_was_set_back_ends_none_that_has_just_begun(self):
        """The recorder names the one before that, until its next pass. The new film has no picture
        yet. Taken for one that has ended, it would be removed as a file that holds nothing, and
        ffmpeg would write all that follows into a file without a name."""
        self.a_recorder_runs()
        for track, holds in (("v", HEADER), ("a", BEGINNING)):
            before, new = (self.segment(T0 + at, track, holds) for at in (0, 300))
            self.segment(T0 + 2700, track, written=self.now - 1500)
            self.status({track: before})
            for _ in range(2):
                done = self.uploader.run_once()
                self.assertNotIn(new, done.sent + done.removed)
                self.assertEqual((self.root / new).read_bytes(), holds)
            self.status({track: new})
            self.now += 5
            self.assertNotIn(new, self.sent())
            self.assertTrue((self.root / new).exists())

    def test_such_a_file_is_sent_and_removed_once(self):
        """And not only when the clock comes to its name, at which the next one is written in its
        place. By its last write, or at once where that was by the clock from before as well."""
        self.a_recorder_runs()
        self.status({"v": self.new, "a": None})
        for at, written in ((2700, self.now - 60), (3000, self.now + 2900)):
            late = self.segment(T0 + at, written=written)
            done = self.uploader.run_once()
            self.assertEqual(([name for name in done.sent if name != self.old],
                              [name for name in done.removed if name != self.old]),
                             ([late], [late]))
            self.assertEqual(self.uploader.run_once(), Pass())
        self.assertEqual(sorted(name for name, _data in self.server.got).count(late), 1)

    def test_the_newest_of_now_stays_beside_such_a_file(self):
        """Its writer can only have been held up, and nobody says that it runs."""
        self.now += 60
        late = self.segment(T0 + 2700, written=self.now - 1500)
        done = self.uploader.run_once()
        self.assertEqual((done.sent, done.removed), ([self.old, self.new, late], [self.old, late]))
        self.assertTrue((self.root / self.new).exists())

    def test_such_a_file_is_kept_for_as_long_as_any_other(self):
        self.uploader.keep_seconds = 600
        late = self.segment(T0 + 2700, written=self.now - 599)
        ahead = self.segment(T0 + 3000, written=self.now + 100)
        self.assertEqual(self.uploader.run_once().removed, [])
        self.now += 1
        self.assertEqual(self.uploader.run_once().removed, [late])
        self.now += 698
        self.assertNotIn(ahead, self.uploader.run_once().removed)
        self.now += 2
        self.assertIn(ahead, self.uploader.run_once().removed)

    def test_what_ends_as_a_pass_begins_is_noted_as_it_was_left(self):
        """The recorder is asked before the ring is listed. Asked after it, a file would be noted
        with a size that it had shortly before its end, and would be delivered twice."""
        self.a_recorder_runs()
        self.status({"v": self.old, "a": None})
        self.uploader.keep_seconds = 10 ** 9
        listed = ring.list_segments

        def ends_after(root):
            found = listed(root)
            with open(self.root / self.old, "ab") as out:
                out.write(END)
            self.status({"v": self.new, "a": None})
            return found

        with mock.patch.object(ring, "list_segments", ends_after):
            first = self.sent()
        self.assertEqual([first, self.sent(), self.sent()], [[], [self.old], []])
        self.assertEqual(self.server.got, [(self.old, BEGINNING + END)])

    def test_a_status_without_the_word_is_that_of_an_older_recorder(self):
        """An update can leave one running beside a newer uploader. It ends an encoder within
        seconds of the beginning of the next file."""
        self.a_recorder_runs()
        self.status()
        self.assertEqual(self.sent(), [])
        self.now = T0 + 360
        os.utime(self.root / self.new, (self.now, self.now))
        self.assertEqual(self.sent(), [self.old])

    def test_a_word_that_is_not_understood_says_nothing(self):
        self.a_recorder_runs()
        for writing in ([self.new], self.new, None, {"v": 5}, {"v": "status.json"}, {"v": None},
                        {}):
            with self.subTest(writing):
                self.status(writing)
                self.assertEqual(self.sent(), [])
        files.write_json(self.root / "status.json", [])
        self.assertEqual(self.sent(), [])
        self.now = T0 + 360
        os.utime(self.root / self.new, (self.now, self.now))
        self.assertEqual(self.sent(), [self.old])

    def test_a_status_that_cannot_be_read_says_nothing_and_stops_no_pass(self):
        self.a_recorder_runs()
        self.status({"v": self.new, "a": None})
        with mock.patch.object(files, "read_json", side_effect=self.refuses(files.read_json)):
            self.assertEqual(self.sent(), [])
            self.now = T0 + 360
            self.assertEqual(self.sent(), [self.old])

    def refuses(self, read):
        def reads(path, default=None):
            if Path(path).name == "status.json":
                raise PermissionError(13, "in use", str(path))
            return read(path, default)
        return reads

    def test_a_pass_that_knows_that_nothing_is_written_asks_nobody(self):
        """After the end of the recorder in this program, whose lock is still held, and whose last
        status could not be written."""
        self.a_recorder_runs()
        self.status({"v": self.old, "a": None})
        self.assertEqual(self.sent(quiet=0.0), [self.old, self.new])


@unittest.skipUnless(FFMPEG and sys.platform == "linux",
                     "needs ffmpeg, and the events of a directory as Linux gives them")
class WhatFfmpegDoes(unittest.TestCase):
    MADE, CLOSED = 0x100, 0x8       # IN_CREATE and IN_CLOSE_WRITE

    PICTURE = ("video", ring.VIDEO, "testsrc2=size=128x72:rate=10", "-c:v", "libx264", "-g", "5")
    SOUND = ("audio", ring.AUDIO, "sine=frequency=440", "-c:a", "libopus", "-b:a", "40k")

    def test_it_ends_a_file_that_it_cuts_before_it_opens_the_next(self):
        """So a later file is enough to know that the one before is finished. Linux tells what
        happens in a directory in the order in which it happens."""
        self.cuts(*self.PICTURE)

    def test_so_it_does_with_the_files_of_the_sound(self):
        self.cuts(*self.SOUND)

    def cuts(self, writer, track, source, *encoding):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        libc = ctypes.CDLL(None, use_errno=True)
        watch = libc.inotify_init1(os.O_CLOEXEC)
        self.addCleanup(os.close, watch)
        self.assertGreater(libc.inotify_add_watch(watch, os.fsencode(tmp.name),
                                                  self.MADE | self.CLOSED), 0)
        cfg = {"root": tmp.name, "segment_seconds": 1}
        encoder = subprocess.Popen(
            [FFMPEG, "-v", "error", "-nostdin", "-re", "-f", "lavfi", "-i", source, *encoding,
             *S.Writer(writer, track, cfg, None)._segment_args()],
            stdin=subprocess.DEVNULL, env=dict(os.environ, TZ="UTC"))
        self.addCleanup(encoder.wait)
        self.addCleanup(encoder.kill)
        seen, names = [], []
        while len(names) < 4:
            self.assertTrue(select.select([watch], [], [], 60)[0], "no new file for a minute")
            data = os.read(watch, 65536)
            while data:
                _watch, kind, _cookie, size = struct.unpack_from("iIII", data)
                name = os.fsdecode(data[16:16 + size].rstrip(b"\0"))
                seen.append((kind, name))
                names += [name] if kind == self.MADE else []
                data = data[16 + size:]
        self.assertEqual(seen[:7], [(self.MADE, names[0]), *(
            event for before, name in zip(names, names[1:4])
            for event in ((self.CLOSED, before), (self.MADE, name)))])


if __name__ == "__main__":
    unittest.main()
