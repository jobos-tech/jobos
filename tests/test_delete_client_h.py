"""A share of the screen that the person ends at the desktop's own sign while recording is paused
for a deletion. The pause is the person's from then on, and the end of the deletion leaves it.

The desktop, the holder of the share and the supervisor are the stand-ins of the recorder's own
tests. Nothing here looks at this computer's screen or starts a recorder."""

import os
import signal
import subprocess
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from jobos.client.recorder import linux, macos, supervisor
from tests import care_client_support as support
from tests import test_recorder_macos as on_macos
from tests import test_recorder_ring_away as recorders
from tests import test_recorder_wayland as on_wayland

T0, NOW = support.T0, support.NOW

DELETION = "0123456789abcdef" * 2
"""The identifier of a deletion, which the flag of its pause holds."""

GOES_ON = "Recording goes on.\n"
SHARE_ENDED = ("The share of the screen has just ended. If you ended it yourself, recording stays "
               "paused, and `jobos client resume` allows it again. Otherwise it goes on in a few "
               "seconds.\n")


class TheStop:
    """What holds for both systems. Each has its `dirs`, whose flag is the one in the settings of
    its recorder, and its `ends_the_share`, with something that happens before the recorder has
    taken the end for the person's."""

    def test_the_pause_of_a_deletion_is_the_persons_after_it(self):
        self.ends_the_share(lambda: pairing.pause_for(self.dirs, DELETION))
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(pairing.whose_pause(self.dirs), "", "the end of the deletion leaves it")

    def test_a_pause_that_was_the_persons_stays_theirs(self):
        self.ends_the_share(lambda: pairing.pause(pairing.paused_flag(self.dirs)))
        self.assertEqual(pairing.whose_pause(self.dirs), "")

    def test_it_pauses_where_nothing_was_paused(self):
        self.assertIsNone(pairing.whose_pause(self.dirs))
        self.ends_the_share(lambda: None)
        self.assertEqual(pairing.whose_pause(self.dirs), "")


class OnWayland(TheStop, on_wayland.Passes):
    """The recorder reads in one pass that the share has ended, and decides three seconds later
    whose doing it was. A deletion can begin in between."""

    def setUp(self):
        super().setUp()
        self.dirs = paths.Dirs(self.root, self.root, Path(self.cfg["state_dir"]))
        self.assertEqual(pairing.paused_flag(self.dirs), self.capture.pause)

    def ends_the_share(self, happens):
        self.recording()
        self.capture.holder.say(closed=True, why="")
        self.assertEqual(self.tick()["gate"], "share_ended")
        happens()
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")

    def test_an_end_that_is_not_the_persons_leaves_the_pause_of_the_deletion(self):
        self.recording()
        self.capture.holder.say(closed=True, why="dark")
        self.tick()
        pairing.pause_for(self.dirs, DELETION)
        self.capture.closed_at = time.monotonic() - 1
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(pairing.whose_pause(self.dirs), DELETION)


class InOnePass(on_wayland.Passes):
    """A deletion pauses recording before the recorder has read that the share has ended. The pass
    that ends the holder for the pause is the last that can learn of it."""

    def setUp(self):
        super().setUp()
        self.dirs = paths.Dirs(self.root, self.root, Path(self.cfg["state_dir"]))
        self.recording()

    def pauses(self):
        """The first pass of the recorder in the pause of a deletion. It ends the writers and the
        holder."""
        holder = self.capture.holder
        self.assertTrue(pairing.pause_for(self.dirs, DELETION))
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(holder.signals[-1], signal.SIGTERM)
        self.assertIsNone(self.capture.holder)
        self.assertFalse(any(writer.alive() for writer in self.writers))

    def judges(self):
        """The first pass that is more than three seconds after the end of the share."""
        self.assertNotEqual(self.capture.closed_at, 0)
        self.capture.closed_at = time.monotonic() - 1
        return self.tick()

    def assertKept(self):
        """The person's stop is in force after the deletion, and nothing was recorded since."""
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(self.tick()["gate"], "paused")
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        self.assertEqual(len(self.holders), 1)

    def assertRecordsAgain(self):
        """No pause is left, and the share is opened from the saved permission."""
        self.assertIsNone(pairing.whose_pause(self.dirs))
        self.assertEqual(len(self.holders), 2)
        self.assertEqual(self.capture.holder.args[-1], "restore")
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")

    def test_the_stop_outlasts_a_deletion_that_ends_before_it_is_judged(self):
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(self.tick()["gate"], "share_ended")
        self.assertIsNone(pairing.whose_pause(self.dirs))
        self.assertEqual(self.judges()["gate"], "paused")
        self.assertKept()

    def test_the_stop_makes_the_pause_of_a_deletion_that_still_works_the_persons(self):
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.assertEqual(pairing.whose_pause(self.dirs), DELETION)
        self.assertEqual(self.judges()["gate"], "paused")
        self.assertKept()

    def test_what_the_holder_says_once_it_is_told_to_stop_is_heard(self):
        """It looks for a second for what explains the end before it says a word of it."""
        holder = self.capture.holder
        ends = holder.terminate

        def terminate():
            holder.say(closed=True, why="")
            ends()

        holder.terminate = terminate
        self.pauses()
        self.judges()
        self.assertKept()

    def test_it_is_heard_from_a_holder_that_was_asked_for_a_new_share(self):
        """The writer of the picture ends with the share, and the recorder can see that first."""
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.assertEqual(self.capture.holder.signals, [signal.SIGHUP])
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.judges()
        self.assertKept()

    def test_it_is_heard_behind_an_answer_that_nobody_has_read_either(self):
        """The share is opened anew and ended by the person, both between two passes."""
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.capture.holder.say(consent="granted")
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.judges()
        self.assertKept()

    def test_a_share_of_which_only_the_opening_was_not_read_has_not_ended(self):
        self.writers[0].feeder.returncode = linux.NEW_FILE
        self.tick()
        self.capture.holder.say(consent="granted")
        self.pauses()
        self.assertEqual(self.capture.closed_at, 0)
        pairing.end_pause_of(self.dirs, DELETION)
        self.tick()
        self.assertRecordsAgain()

    def test_without_an_end_of_the_share_recording_goes_on_after_the_deletion(self):
        self.pauses()
        self.assertEqual(self.capture.closed_at, 0)
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertRecordsAgain()

    def test_an_end_that_the_desktop_explains_is_no_stop(self):
        for why in ("dark", "displays"):
            with self.subTest(why):
                self.capture.holder.say(closed=True, why=why)
                self.pauses()
                pairing.end_pause_of(self.dirs, DELETION)
                if why == "dark":
                    self.judges()
                else:
                    self.assertEqual(self.tick()["gate"], "opening", "the screens say enough")
                self.assertRecordsAgain()
                del self.holders[0]

    def test_a_lock_that_ended_the_share_is_no_stop_though_the_screen_is_unlocked_soon(self):
        """The holder found nothing that explains the end, as where no screen saver tells of the
        lock. That the screen is locked in the pass of the pause does."""
        self.wayland(LockedHint="yes")
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.assertEqual(self.capture.closed_at, 0)
        self.wayland()
        pairing.end_pause_of(self.dirs, DELETION)
        self.tick()
        self.assertRecordsAgain()

    def test_a_lock_that_logind_shows_after_the_pause_is_no_stop(self):
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.wayland(LockedHint="yes")
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertEqual(self.judges()["gate"], "locked")
        self.wayland()
        self.tick()
        self.assertRecordsAgain()

    def test_a_session_that_is_idle_was_not_stopped_by_its_person(self):
        self.wayland(IdleHint="yes")
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        pairing.end_pause_of(self.dirs, DELETION)
        self.judges()
        self.assertRecordsAgain()

    def test_a_logout_is_no_stop(self):
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        pairing.end_pause_of(self.dirs, DELETION)
        self.login("wayland", sid="6", environment="WAYLAND_DISPLAY=wayland-4")
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertRecordsAgain()

    def test_a_computer_that_is_no_longer_paired_is_not_paused_for_the_next_pairing(self):
        """The holder is ended because nothing is to be recorded any more, and no pause is there
        that would end by itself."""
        self.capture.holder.say(closed=True, why="")
        paired = Path(self.cfg["bound_path"])
        paired.unlink()
        self.assertEqual(self.tick()["gate"], "unbound")
        self.assertEqual(self.capture.closed_at, 0)
        paired.touch()
        self.tick()
        self.assertRecordsAgain()

    def test_a_holder_that_was_killed_in_the_middle_of_a_word_has_said_nothing(self):
        self.capture.holder.says.write('{"closed": tr')
        self.capture.holder.says.close()
        self.pauses()
        self.assertEqual(self.capture.closed_at, 0)

    def test_the_status_says_for_how_long_it_is_not_decided_who_ended_the_share(self):
        self.assertIs(self.tick()["share_ended"], False)
        self.capture.holder.say(closed=True, why="")
        self.pauses()
        self.assertIs(self.tick()["share_ended"], True)
        pairing.end_pause_of(self.dirs, DELETION)
        self.assertIs(self.tick()["share_ended"], True)
        self.assertIs(self.judges()["share_ended"], False)


class OnMacOS(TheStop, unittest.TestCase):
    """The stop in the menu bar ends the stream of the pictures. It can come in the middle of a
    pass, after a deletion that has begun in the same pass."""

    def setUp(self):
        # For its set-up and its pass alone. Its tests are run where they are.
        self.recorder = on_macos.Supervised("tick")
        self.recorder.setUp()
        self.addCleanup(self.recorder.doCleanups)
        self.dirs = paths.Dirs(*[self.recorder.root] * 3)
        self.assertEqual(pairing.paused_flag(self.dirs), self.recorder.capture.pause)

    def ends_the_share(self, happens, session=(True, False)):
        """The stream ends after the last look at the pause and before the writers have their turn.
        At that moment alone the writer finds the end (`Writer.tick`) and not the module."""
        looks = self.recorder.capture.signal

        def signal(desktop_signal):
            screen = looks(desktop_signal)
            happens()
            self.recorder.video.feeder.code = macos.STOPPED
            self.recorder.session = session
            return screen

        self.recorder.tick()
        with mock.patch.object(self.recorder.capture, "signal", signal):
            self.recorder.tick()

    def test_an_end_that_is_not_the_persons_leaves_the_pause_of_the_deletion(self):
        """The screen was locked, and macOS ends the stream then."""
        self.ends_the_share(lambda: pairing.pause_for(self.dirs, DELETION), session=(True, True))
        self.assertEqual(pairing.whose_pause(self.dirs), DELETION)

    def test_an_end_that_is_no_stop_pauses_nothing(self):
        """Neither one of a feeder that ended for another reason, nor that of a stream which macOS
        ends because the screen was locked right after the module had asked for it."""
        for code, then in ((macos.REFUSED, (True, False)), (macos.NO_PICTURE, (True, False)),
                           (0, (True, False)), (macos.STOPPED, (True, True))):
            with self.subTest(code=code, then=then):
                self.recorder.tick()
                self.recorder.video.feeder.code = code
                with mock.patch.object(macos, "session_state",
                                       side_effect=[(True, False), then, then]):
                    self.assertEqual(self.recorder.tick()["gate"], "recording")
                self.assertIsNone(pairing.whose_pause(self.dirs))

    # A deletion that pauses before the pass begins. The pass that finds recording paused ends both
    # writers, and no later one can learn how a feeder had ended before that.

    def pauses(self, code=None, writer="video", session=(True, False)):
        """The first pass in the pause of a deletion, after the feeder of `writer` has ended by
        itself with `code`, if one is given."""
        self.recorder.session = (True, False)
        self.assertEqual(self.recorder.tick()["gate"], "recording")
        getattr(self.recorder, writer).feeder.code = code
        self.assertTrue(pairing.pause_for(self.dirs, DELETION))
        self.recorder.session = session
        self.assertEqual(self.recorder.tick()["gate"], "paused")
        self.assertEqual([one.feeder for one in self.recorder.writers], [None, None])
        self.recorder.started.clear()

    def test_the_stop_outlasts_a_deletion_that_pauses_before_the_recorder_looks(self):
        for writer in ("video", "audio"):
            with self.subTest(writer):
                self.pauses(macos.STOPPED, writer)
                self.assertEqual(pairing.whose_pause(self.dirs), "")
                pairing.end_pause_of(self.dirs, DELETION)
                self.assertEqual(self.recorder.tick()["gate"], "paused")
                self.assertEqual(self.recorder.started, [])
                files.remove(pairing.paused_flag(self.dirs))

    def test_what_a_feeder_tells_once_the_recorder_ends_it_is_heard(self):
        """That of the sound looks at its application every two seconds. Told to stop, it tells
        whether the person had stopped the recording since."""
        for code, whose in ((macos.STOPPED, ""), (0, DELETION)):
            with self.subTest(code):
                self.recorder.tick()
                writer = self.recorder.video        # whose `stop` ends both
                feeder, stop = self.recorder.audio.feeder, writer.stop

                def stops(**both):
                    feeder.code = code
                    stop(**both)

                self.assertTrue(pairing.pause_for(self.dirs, DELETION))
                with mock.patch.object(writer, "stop", stops):
                    self.assertEqual(self.recorder.tick()["gate"], "paused")
                self.assertEqual(pairing.whose_pause(self.dirs), whose)
                files.remove(pairing.paused_flag(self.dirs))

    def test_every_other_end_before_the_pause_is_no_stop(self):
        """That of the recorder itself, one while the screen is locked, and those of a feeder that
        ended for another reason."""
        for code, session in ((None, (True, False)), (macos.STOPPED, (True, True)),
                              (macos.REFUSED, (True, False)), (macos.NO_PICTURE, (True, False)),
                              (0, (True, False))):
            with self.subTest(code=code, session=session):
                self.pauses(code, session=session)
                self.assertEqual(pairing.whose_pause(self.dirs), DELETION)
                pairing.end_pause_of(self.dirs, DELETION)
                self.recorder.session = (True, False)
                self.assertEqual(self.recorder.tick()["gate"], "recording")
                self.assertEqual(len(self.recorder.started), 4)

    def test_a_computer_that_is_no_longer_paired_is_not_paused_for_the_next_pairing(self):
        self.recorder.tick()
        self.recorder.video.feeder.code = macos.STOPPED
        self.recorder.paired.unlink()
        self.assertEqual(self.recorder.tick()["gate"], "unbound")
        self.assertIsNone(pairing.whose_pause(self.dirs))


class MacOSInTheRecordersLoop(recorders.OnAVolume):
    """The module of macOS in a recorder that makes its own passes, with its own writers. The
    programs that these start and what macOS answers are the stand-ins."""

    def setUp(self):
        super().setUp()
        self.named.mkdir()
        for name, answer in (("session_state", (True, False)),
                             ("main_screen", (1, 1920, 1080, 1.0))):
            self.enterContext(mock.patch.object(macos, name, return_value=answer))
        answer = types.SimpleNamespace(stdout=b'{"screen": true, "microphone": "granted"}')
        self.enterContext(mock.patch.object(macos, "subprocess", mock.Mock(
            run=mock.Mock(return_value=answer), SubprocessError=subprocess.SubprocessError)))
        self.enterContext(mock.patch.object(macos, "clock", lambda: 1000.0))
        self.cfg = supervisor.load_config(self.file)
        with mock.patch.object(supervisor, "capture_module", return_value=macos):
            self.made = self.new_ring(capture="auto")


class OnMacOSInTheRecordersLoop(MacOSInTheRecordersLoop):
    """The same in the recorder's own passes."""

    def deletes(self, code):
        """A deletion that pauses once the picture's feeder has ended with `code`, or while it runs,
        and that ends its pause as soon as the recorder has closed its files. Returns what the
        status says after that, and how many writers were started since."""
        def older():
            """The status has to be newer than the flag, and a pass takes a millisecond. Where the
            temporary files are in memory, both have the same time after it."""
            earlier = time.time() - 60
            os.utime(pairing.paused_flag(self.dirs), (earlier, earlier))

        def pauses():
            self.assertEqual(len(self.started), 2)
            if code is not None:
                self.made.writers[0].feeder.poll.return_value = code
            self.assertTrue(pairing.pause_for(self.dirs, DELETION))
            older()

        def ends():
            older()     # the pass that learned of a person's stop has written the flag anew
            self.assertTrue(client_run.closed_for_a_pause(self.dirs))
            pairing.end_pause_of(self.dirs, DELETION)

        found = []
        self.passes(self.made, pauses, ends, lambda: found.append(self.says(self.named)))
        return found[0]["capture"]["gate"], len(self.started) - 2

    def test_the_stop_outlasts_the_deletion(self):
        self.assertEqual(self.deletes(macos.STOPPED), ("paused", 0))
        self.assertEqual(pairing.whose_pause(self.dirs), "")

    def after_a_stop(self, writer):
        """The feeder of the writer with this number tells of the person's stop between two passes.
        Returns what stands after the second: the gate in the status, whose pause it is, how many
        writers were started since the stop, and which were ended."""
        def stop():
            self.made.writers[writer].feeder.poll.return_value = macos.STOPPED

        found = []
        self.passes(self.made, stop, lambda: found.append((
            self.says(self.named)["capture"]["gate"], pairing.whose_pause(self.dirs),
            len(self.started) - 2, list(self.stopped))))
        return found[0]

    def test_the_pass_that_learns_of_a_stop_records_nothing_more(self):
        """Both writers end in it, and neither is started again."""
        self.assertEqual(self.after_a_stop(0), ("paused", "", 0, ["video", "audio"]))

    def test_nor_does_the_one_that_learns_it_from_the_sound(self):
        self.assertEqual(self.after_a_stop(1), ("paused", "", 0, ["video", "audio"]))

    def test_the_stop_outlasts_a_deletion_that_pauses_after_the_modules_look(self):
        """The recorder looks at the pause itself as soon as the module has answered. The module has
        made the pause the person's by then, and the deletion makes none."""
        looks, made = self.made.capture.signal, []

        def signal(desktop_signal):
            screen = looks(desktop_signal)
            if self.started:
                made.append(pairing.pause_for(self.dirs, DELETION))
            return screen

        with mock.patch.object(self.made.capture, "signal", signal):
            self.assertEqual(self.after_a_stop(0)[:3], ("paused", "", 0))
        self.assertEqual(made, [False])

    def test_without_a_stop_it_records_again(self):
        self.assertEqual(self.deletes(None), ("recording", 2))
        self.assertIsNone(pairing.whose_pause(self.dirs))


class TheCommand(support.Computer):
    def test_it_leaves_the_pause_and_says_whose_it_is(self):
        """`jobos client delete` waits for the recorder, and the person ends the share."""
        self.recording("v", T0 + 900, ended=NOW - 1)
        self.a_recorder_runs()
        capture = macos.Capture({"state_dir": str(self.dirs.state), "pause_path": str(self.flag),
                                 "bound_path": "", "app": "", "python": "", "fps": 10,
                                 "gop_seconds": 5},
                                [on_macos.Writer("video"), on_macos.Writer("audio")], None)
        closes, found = self.clock.passes, []

        def passes():
            if not found:
                found.append(pairing.whose_pause(self.dirs))
                with mock.patch.object(macos, "session_state", lambda: (True, False)):
                    capture.feeder_exit(macos.STOPPED, "video")
            closes()

        self.clock.passes = passes
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.in_the_ring()), (0, "", []))
        self.assertEqual(found, [self.server.asked[0]["id"]], "it was the deletion's")
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        self.assertIn("Recording is paused, because you paused it meanwhile. ", out)

    def test_it_promises_no_recording_while_nobody_knows_who_ended_the_share(self):
        """The recorder decides that some seconds later, when the command is done and its pause has
        ended."""
        self.says_what_the_recorder_says()

    def test_it_asks_a_recorder_that_waits_and_not_the_ring_of_a_corrected_setting(self):
        """That recorder has its status in the default ring and knows nothing of the setting. The
        ring that is named now can hold the status of a recorder that ended long ago."""
        corrected = self.names_a_ring()
        waits = supervisor.claim(str(self.root))
        self.addCleanup(waits.close)
        self.says_what_the_recorder_says(left=corrected)

    def test_it_asks_a_recorder_in_the_ring_that_is_named_and_not_the_default_one(self):
        """The default ring can hold the status of a recorder from before the setting."""
        default, self.root = self.root, self.names_a_ring()
        self.says_what_the_recorder_says(left=default)

    def test_a_recorder_in_another_ring_is_not_waited_for(self):
        """It was started by other settings, and has none of the files open that are deleted. Nobody
        would see it close its own (`run.closed_for_a_pause`), and recording would stay paused."""
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        runs = supervisor.claim(str(elsewhere))
        self.addCleanup(runs.close)
        files.write_json(pairing.ring_note(self.dirs), {"ring": str(elsewhere)})
        files.write_json(elsewhere / "status.json", {
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "video": {"state": "running"}, "audio": {"state": "running"}})
        self.recording("v", T0 + 900, ended=NOW - 1)
        slept = self.clock.monotonic()
        status, out, err = self.delete("--last", "10m")
        self.assertEqual((status, err, self.in_the_ring()), (0, "", []))
        self.assertIsNone(pairing.whose_pause(self.dirs))
        self.assertEqual(self.clock.monotonic(), slept, "nothing was waited for")

    def test_one_in_the_same_ring_by_another_name_is_waited_for(self):
        named = self.names_a_ring()
        (self.home / "another").mkdir()
        self.recording("v", T0 + 900, ended=NOW - 1, where=named)
        runs = supervisor.claim(str(named))
        self.addCleanup(runs.close)
        files.write_json(pairing.ring_note(self.dirs), {"ring": str(named)})
        files.write_json(self.dirs.config / "recorder.json",
                         {"root": str(self.home / "another" / ".." / "named")})
        with mock.patch.object(deletions.autostart, "runs", lambda role: True):
            self.assertTrue(deletions.being_written(deletions.held(self.dirs, T0, None)))

    def names_a_ring(self):
        named = self.home / "named"
        named.mkdir()
        files.write_json(self.dirs.config / "recorder.json", {"root": str(named)})
        return named

    def says_what_the_recorder_says(self, left=None):
        """Delete a recording from the ring while a recorder runs whose status is in `root`. It has
        seen the share end, or not. A status in the directory `left` says the contrary."""
        ring_now = pairing.ring_dir(self.dirs)
        for ended, said, not_said in ((True, SHARE_ENDED, GOES_ON), (False, GOES_ON, SHARE_ENDED)):
            with self.subTest(ended):
                name = self.recording("v", T0 + 900, ended=NOW - 1, where=ring_now)
                if left:
                    files.write_json(left / "status.json", {"capture": {"share_ended": not ended}})
                self.a_recorder_runs()
                closes, status = self.clock.passes, self.root / "status.json"

                def passes():
                    closes()
                    files.write_json(status, {**files.read_json(status), "capture": {
                        "gate": "paused", "share_ended": ended}})
                    later = time.time() + 60        # so that it was written after the pause began
                    os.utime(status, (later, later))

                self.clock.passes = passes
                code, out, err = self.delete("--last", "10m")
                self.assertEqual((code, err, (ring_now / name).exists()), (0, "", False))
                self.assertIsNone(pairing.whose_pause(self.dirs))
                self.assertIn(said, out)
                self.assertNotIn(not_said, out)


if __name__ == "__main__":
    unittest.main()
