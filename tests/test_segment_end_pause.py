"""A pause of recording while an encoder still has its file.

For a pause the recorder ends its encoders. It gives up the wait for one that a kill does not end
within seconds, as the system can hold a program in the middle of a write. Its status then says that
both writers are stopped, and still names the file of that encoder (`writing`). Until the encoder
has ended, nobody may take the files for closed: neither a pass of the uploader nor a deletion nor
`jobos client leave`. And none of the three may wait for it without a bound.
"""

import functools
import os
import signal
import subprocess
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import autostart, files, ring
from jobos.client import deletions, leave_out_cli, leaving, pairing
from jobos.client import run as client_run
from jobos.client.recorder import supervisor as S
from tests import care_client_support as support
from tests import test_recorder_supervisor as recorders
from tests import test_segment_end as shared

T0, NOW = support.T0, support.NOW
WHOLE = shared.BEGINNING + shared.END
OPEN = "the recorder did not close its files within 20 seconds"


class Encoder(shared.Encoder):
    """An ffmpeg that ends its file when it is told to. One that `hangs` ends it when the test says
    so, and no signal and no kill makes it end before."""

    hangs = False

    def send_signal(self, number):
        super().send_signal(number)
        if not self.hangs:
            self.finish()

    def kill(self):
        self.signals.append("kill")

    def wait(self, timeout=None):
        if self.code is None:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)
        return self.code


class Recorded(support.Computer):
    """A computer with its recorder as it is, whose programs are stand-ins. The encoder of the
    pictures hangs. The recorder makes a pass when a test has it make one (`records`), and every
    five seconds while a command waits (`beside_a_command`)."""

    def setUp(self):
        super().setUp()
        pairing.paired_flag(self.dirs).touch()
        self.encoders, self.got, self.passing = [], {}, False
        self.upload = self.loop()
        delivery = self.server.delivery

        def delivered(name, data, headers):
            self.got[name] = self.got.get(name, b"") + (data or b"")
            return delivery(name, data, headers)

        self.server.delivery = delivered
        clock = SimpleNamespace(**{**vars(time), "sleep": self.takes, "time": self.clock.time,
                                   "monotonic": self.clock.time})
        for where, name, stand_in in (
                (S, "time", clock), (S, "now", self.clock.time), (S, "WINDOWS", False),
                (S, "process_start", lambda pid: "a start"),
                (S.programs, "find", lambda name: None), (S.subprocess, "Popen", self.launch),
                (S.shared, "version_of", lambda ffmpeg: (59, 39)),
                (S, "capture_module", lambda: SimpleNamespace(Capture=recorders.FakeCapture)),
                (leave_out_cli, "in_the_status", lambda *_asked: []),
                (autostart, "runs", lambda role: role == "client"),
                (client_run, "Uploader", functools.partial(client_run.Uploader,
                                                           clock=self.clock.time))):
            self.enterContext(mock.patch.object(where, name, stand_in))
        self.recorder = S.Ring(dict(S.defaults(), min_free_bytes=0))
        self.addCleanup(self.recorder.lock.close)
        self.addCleanup(self.recorder.logfh.close)
        self.addCleanup(self.recorder.listening.close)

    def launch(self, command, **_kwargs):
        if command[0] == "feeder":
            return shared.Feeder()
        self.encoders.append(Encoder(command[-1], self.clock.time))
        track, _start = ring.parse_name(self.encoders[-1].path.name)
        self.encoders[-1].hangs = track == ring.VIDEO
        return self.encoders[-1]

    def takes(self, seconds):
        """What the recorder waits for in a pass takes its time. The short waits of whoever asks
        for its lock are not counted."""
        if self.passing:
            self.clock.now += seconds

    def records(self):
        """One pass of the recorder, as `Ring.run` makes it."""
        made, self.passing = self.recorder, True
        sig = made.allowed("screen 1")
        listing = made.listing()
        if sig:
            made.listen(listing)
        made.write_status(made.status(made.turns(sig, listing), listing))
        self.passing = False
        if self.flag.exists():
            later = self.flag.stat().st_mtime_ns + 10 ** 9
            os.utime(self.root / "status.json", ns=(later, later))

    def says(self):
        return files.read_json(self.root / "status.json")["writing"]

    def being_recorded(self):
        """Have the recorder record for a while. Returns the names of its two files."""
        self.records()
        self.clock.now += 100
        for encoder in self.encoders[-2:]:
            encoder.write(b"")
        return [ring.segment_name(track, int(self.clock.now) - 100) for track in "av"]

    def hanging(self):
        """The encoder of the first file with pictures."""
        return next(encoder for encoder in self.encoders if encoder.hangs)

    def sent(self):
        """One pass of the upload loop. Returns the names of what it has sent."""
        self.upload.step()
        return self.upload.last.sent

    def beside_a_command(self, hangs_for=None):
        """Have the recorder and its upload loop go on while a command waits: the one makes a pass
        every five seconds, the other when it is asked for one. The encoder of the pictures ends
        this many seconds from now, or never."""
        began, passed, pictures = self.clock.now, [], self.hanging()

        def passes():
            gone = self.clock.now - began
            if hangs_for is not None and gone >= hangs_for and pictures.code is None:
                pictures.finish()
            if gone >= 5 * len(passed):
                passed.append(gone)
                self.records()
            if files.remove(client_run.request_file(self.dirs)):
                self.sent()

        self.clock.passes = passes


class APass(Recorded):
    def test_nothing_is_sent_until_the_encoder_has_ended_and_then_everything_at_once(self):
        both = self.being_recorded()
        self.flag.touch()
        self.records()
        self.assertEqual(self.hanging().signals, [signal.SIGINT, "kill"])
        self.assertEqual(self.says(), {"v": both[1], "a": None})
        for _pass in range(5):
            self.assertEqual((self.sent(), self.in_the_ring()), ([], both))
            self.clock.now += 10
            self.records()
        self.hanging().finish()
        self.records()
        self.assertEqual((self.sent(), self.got), (both, dict.fromkeys(both, WHOLE)))
        self.assertTrue(self.flag.exists(), "the person's pause goes on, whatever has ended")

    def test_an_encoder_that_never_ends_keeps_back_its_own_file_alone(self):
        """The file has been still for long, and is not sent without its end all the same. How long
        ago its last write was is no sign: the clock can have been set forward. That of the sound,
        which nobody has open, waits for a minute."""
        both = self.being_recorded()
        self.flag.touch()
        self.records()
        self.clock.now += ring.QUIET
        self.assertEqual((self.sent(), self.in_the_ring()), (both[:1], both))
        self.clock.now += 3600
        self.assertEqual((self.sent(), self.in_the_ring()), ([], both))
        self.flag.unlink()
        new = self.being_recorded()
        self.assertEqual(self.says(), {"v": both[1], "a": new[0]})
        self.assertEqual((self.sent(), self.in_the_ring()), ([], [both[1], *new]))
        self.hanging().finish()
        self.records()
        self.assertEqual((self.sent(), self.in_the_ring()), (both[1:], new))
        self.assertEqual(self.got, dict.fromkeys(both, WHOLE))


class ADeletion(Recorded):
    def test_the_command_waits_for_twenty_seconds_and_takes_nothing_for_closed(self):
        both = self.being_recorded()
        began = self.clock.now
        self.beside_a_command()
        status, _out, err = self.delete("--last", "10m")
        self.assertEqual(status, 1)
        self.assertIn(f"{OPEN}, so {both[0]} and {both[1]} were not deleted", err)
        self.assertTrue(deletions.CLOSE_SECONDS <= self.clock.now - began
                        < deletions.CLOSE_SECONDS + 1, self.clock.now - began)
        self.assertEqual((self.in_the_ring(), self.sent()), (both, []))
        self.assertTrue(self.flag.exists())

    def test_the_command_goes_on_as_soon_as_the_encoder_has_ended(self):
        self.being_recorded()
        began = self.clock.now
        self.beside_a_command(hangs_for=8)
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.in_the_ring()), (0, "", []))
        self.assertIn("Recording goes on.\n", out)
        self.assertLess(self.clock.now - began, 12)
        self.assertEqual((self.flag.exists(), self.got), (False, {}))

    def test_the_recorder_has_let_go_of_the_newest_sound_by_then(self):
        """It keeps that open to listen to it, and Windows removes no file that is open."""
        sound, held, removes = self.being_recorded()[0], [], files.remove
        self.records()
        self.assertIsNotNone(self.recorder.listening.file.held)

        def remove(path):
            if os.path.basename(path) == sound:
                held.append(self.recorder.listening.file.held)
            return removes(path)
        self.beside_a_command(hangs_for=0)
        with mock.patch.object(files, "remove", remove):
            status, _out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.in_the_ring(), held), (0, "", [], [None]))

    def test_the_loop_goes_on_where_the_encoder_has_ended_since(self):
        both = self.being_recorded()
        began = self.clock.now
        self.beside_a_command()
        self.delete("--last", "10m")
        self.hanging().finish()
        self.records()
        self.clock.now = began + deletions.AT_WORK_SECONDS - 1
        self.assertEqual((self.sent(), self.in_the_ring()), ([], both), "it is the command's yet")
        self.clock.now += 1
        self.assertEqual((self.sent(), self.in_the_ring(), self.got), ([], [], {}))
        self.assertFalse(self.flag.exists())
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_an_encoder_that_never_ends_keeps_recording_paused_for_a_minute_at_most(self):
        """The loop takes nothing for closed then either. It ends the pause, which does not help the
        encoder to end. The files go once the recorder has begun the next ones."""
        both = self.being_recorded()
        began = self.clock.now
        self.beside_a_command()
        self.delete("--last", "10m")
        self.clock.now = began + deletions.AT_WORK_SECONDS - 1
        self.sent()
        self.assertTrue(self.flag.exists())
        self.clock.now += 1
        self.assertEqual((self.sent(), self.in_the_ring()), ([], both))
        self.assertFalse(self.flag.exists())
        self.assertTrue(self.entry().here, "and the deletion is not finished")
        new = self.being_recorded()
        self.assertEqual((self.sent(), self.in_the_ring(), self.got), ([], new, {}))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_file_that_the_system_does_not_remove_yet_waits_for_its_encoder(self):
        """As Windows removes none that a program has open. Recording goes on meanwhile, and nothing
        of the file is sent."""
        both = self.being_recorded()
        began = self.clock.now
        self.beside_a_command()
        self.delete("--last", "10m")
        self.clock.now = began + deletions.AT_WORK_SECONDS
        with self.in_use(both[1]):
            self.sent()
            new = self.being_recorded()
            self.assertEqual((self.sent(), self.in_the_ring()), ([], [both[1], *new]))
            self.assertTrue(self.entry().here)
            self.assertIn("A deletion is not finished", self.command("status")[1])
        self.hanging().finish()
        self.records()
        self.assertEqual((self.sent(), self.in_the_ring(), self.got), ([], new, {}))
        self.assertEqual(deletions.entries(self.dirs), [])

    def test_a_recorder_that_says_nothing_of_the_pause_keeps_it(self):
        """It may not have seen it, and would go on with the file that is to be deleted."""
        self.being_recorded()
        self.clock.passes = lambda: None
        self.delete("--last", "10m")
        self.clock.now += 86400
        self.sent()
        self.assertTrue(self.flag.exists())
        self.records()
        self.sent()
        self.assertFalse(self.flag.exists())


class ALeave(Recorded):
    """`jobos client leave` has the last recordings delivered before it ends the pairing."""

    def leave(self):
        began = self.clock.now
        status, out, err = self.command("leave")
        self.assertEqual((status, err), (0, ""))
        self.assertIsNone(pairing.load(self.dirs))
        return self.clock.now - began, out

    def test_it_waits_for_thirty_seconds_and_nothing_is_sent_without_its_end(self):
        both = self.being_recorded()
        self.beside_a_command()
        took, out = self.leave()
        self.assertTrue(leaving.LEAVE_SECONDS <= took < leaving.LEAVE_SECONDS + 1, took)
        self.assertEqual((self.got, self.in_the_ring()), ({}, both))
        self.assertIn("2 recordings (", out)
        self.assertIn(f" that were not sent are still in {self.root}.", out)

    def test_it_goes_on_as_soon_as_the_encoder_has_ended(self):
        both = self.being_recorded()
        self.beside_a_command(hangs_for=12)
        took, out = self.leave()
        self.assertLess(took, 20)
        self.assertEqual((self.got, self.in_the_ring()), (dict.fromkeys(both, WHOLE), []))
        self.assertNotIn("not sent", out)


class WhatTheStatusSays(support.Computer):
    """Which status says that the files are closed for a pause, and which that one is not."""

    SOUND, NAME = (ring.segment_name(track, T0) for track in "av")

    def judged(self, state="no_signal", place=None, since=10 ** 9, **more):
        """Whether the files are closed, and whether one is still open, for a recorder that has
        written this into its status, by default a second after the pause began."""
        said = (place or self.root) / "status.json"
        files.write_json(said, {track: {"state": state} for track in ("video", "audio")} | more)
        self.flag.touch()
        moment = self.flag.stat().st_mtime_ns + since
        os.utime(said, ns=(moment, moment))
        return self.answers()

    def answers(self):
        return (client_run.closed_for_a_pause(self.dirs),
                client_run.still_open_in_a_pause(self.dirs))

    def test_a_file_of_either_track_that_it_names_is_open(self):
        for state in ("no_signal", "stopped"):
            for writing in ({"v": self.NAME, "a": None}, {"v": None, "a": self.SOUND},
                            {"a": self.SOUND}, {"v": self.NAME, "a": self.SOUND}):
                with self.subTest(state=state, writing=writing):
                    self.assertEqual(self.judged(state, writing=writing), (False, True))

    def test_one_that_names_none_has_closed_them(self):
        self.assertEqual(self.judged(writing={"v": None, "a": None}), (True, False))

    def test_without_the_word_the_states_alone_say_it(self):
        """So an older recorder writes it, which can run beside a newer uploader."""
        self.assertEqual(self.judged(), (True, False))

    def test_a_word_that_is_not_understood_says_nothing(self):
        for writing in (None, [], [self.NAME], self.NAME, 5, {}, {"v": 5}, {"v": "status.json"}):
            with self.subTest(writing):
                self.assertEqual(self.judged(writing=writing), (True, False))

    def test_neither_is_said_before_the_writers_are_stopped_for_the_pause(self):
        """A recorder that has yet to see the pause names its files as well."""
        for writing in ({"v": self.NAME}, {"v": None}):
            with self.subTest(writing):
                self.assertEqual(self.judged("running", writing=writing), (False, False))
                for since in (0, -10 ** 9):
                    self.assertEqual(self.judged(since=since, writing=writing), (False, False))
                self.assertIn(True, self.judged(writing=writing))
                self.flag.unlink()
                self.assertEqual(self.answers(), (False, False), "and recording is not paused")

    def test_it_is_looked_for_in_the_ring_and_in_the_default_one(self):
        """A recorder whose settings name a ring of another place can have its status in either."""
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        files.write_json(self.dirs.config / "recorder.json", {"root": str(elsewhere)})
        for place in (elsewhere, self.root):
            with self.subTest(place.name):
                self.assertEqual(self.judged(place=place, writing={"v": self.NAME}), (False, True))
                self.assertEqual(self.judged(place=place, writing={"v": None}), (True, False))
                (place / "status.json").unlink()


if __name__ == "__main__":
    unittest.main()
