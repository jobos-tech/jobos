"""A stop in the menu bar of macOS right before a change of files. The recorder starts the writers
of the next files and then ends the old ones. The feeder of the sound looks at its application
every two seconds, so it can be that it tells of the stop only as it is ended there.

The recorder's own passes run here, with its writers and their way to end a program. The programs
are only pretended, and so is what macOS answers."""

import signal
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import files
from jobos.client import pairing
from jobos.client.recorder import macos
from jobos.client.recorder import supervisor as S
from tests import test_delete_client_h as at_the_sign
from tests import test_recorder_supervisor as shared

DELETION = at_the_sign.DELETION
BEFORE, AFTER = shared.T0 + 290.0, shared.T0 + 301.0
"""Two moments of the recorder's clock, with the end of a period between them."""
GOES_ON = ("recording", ["running", "running"], None, [4, 5, 6, 7])
"""What stands after a change of files (`AtAChangeOfFiles.changes`) while the recording goes on."""


class Program:
    """A program that a writer has started. It ends when it is told to, with the exit code `last`,
    or never where that is None, and is killed then."""

    def __init__(self, command):
        self.command, self.code, self.last = command, None, 0
        self.pid, self.stdout = 2 ** 22 + 7, mock.Mock()

    def poll(self):
        return self.code

    def send_signal(self, _number):
        self.code = self.last

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class AtAChangeOfFiles(at_the_sign.MacOSInTheRecordersLoop):
    def setUp(self):
        super().setUp()
        self.programs, self.waits, self.now = [], 0, BEFORE
        self.starts = lambda: None          # what happens as a program is started
        for name, value in (("now", lambda: self.now), ("PASS_SECONDS", 0.25),
                            ("process_cpu_seconds", lambda _pid: None)):
            self.enterContext(mock.patch.object(S, name, value))

    def popen(self, command, **_options):
        self.programs.append(Program(command))
        self.starts()
        return self.programs[-1]

    def feeders(self):
        """The feeders that were started, the oldest first: of the picture, of the sound, and those
        of the next files in the same order."""
        return [one for one in self.programs if one.command[0] != self.cfg["ffmpeg"]]

    def passes(self, *happens):
        """Have the recorder make a pass before each of `happens`, and end after the last. The
        waits are those of its own module alone: `files.patiently` waits as well, on Windows."""
        happens = list(happens)

        def sleeps(seconds):
            if seconds == 0.25:
                happens.pop(0)()
                self.made.stop_flag = not happens
            else:
                self.assertEqual(seconds, S.STOP_LOOK)
                self.waits += 1

        before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S, "time", SimpleNamespace(**{**vars(time), "sleep": sleeps})), \
                    mock.patch.object(S.subprocess, "Popen", self.popen):
                self.assertEqual(self.made.run(), 0)
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)

    def changes(self, last, writer=1, after=lambda: None):
        """Record up to a change of files, at which the old feeder of the picture (0) or of the
        sound (1) ends with the code `last`. Returns what stands after that pass: the gate and the
        writers' states in the status, whose pause it is, and which of the programs run."""
        def changes():
            self.assertEqual(len(self.programs), 4)
            self.feeders()[writer].last = last
            self.now = AFTER

        found = []

        def looks():
            said = self.says(self.named)
            found.append((
                said["capture"]["gate"], [said[one]["state"] for one in ("video", "audio")],
                pairing.whose_pause(self.dirs),
                [number for number, one in enumerate(self.programs) if one.code is None]))
            after()

        self.passes(changes, looks, lambda: found.append(len(self.programs)))
        self.assertEqual(found[1], len(self.programs), "the recorder has ended since")
        return found[0]

    def afresh(self):
        """Another recorder, for the next case of a test."""
        self.doCleanups()
        self.setUp()

    def test_the_pass_that_changes_the_files_takes_up_the_stop(self):
        """The writers of the next files run by then. They are ended as well, and the pass after it
        starts none."""
        for writer, name in enumerate(("video", "audio")):
            with self.subTest(name):
                self.assertEqual(self.changes(macos.STOPPED, writer),
                                 ("paused", ["no_signal", "no_signal"], "", []))
                self.assertEqual(len(self.programs), 8)
                self.assertEqual(self.log_text().count("signal: none"), 1)
            self.afresh()

    def test_every_other_end_there_goes_on_with_the_next_files(self):
        """The recorder has ended the feeder, or it had ended for another reason. The module is told
        of neither."""
        for code in (0, macos.REFUSED, macos.NO_PICTURE, -15):
            with self.subTest(code), \
                    mock.patch.object(self.made.capture, "feeder_exit") as told:
                self.assertEqual(self.changes(code), GOES_ON)
                told.assert_not_called()
            self.afresh()

    def test_a_stream_that_a_lock_has_ended_is_no_stop(self):
        with mock.patch.object(macos, "session_state",
                               side_effect=[(True, False)] * 2 + [(True, True)] * 9):
            self.assertEqual(self.changes(macos.STOPPED), GOES_ON)

    def test_a_feeder_that_does_not_end_has_said_nothing(self):
        """It is killed after the five seconds that a pair has to end, and nothing waits longer."""
        self.assertEqual(self.changes(None), GOES_ON)
        self.assertEqual((self.feeders()[1].code, self.waits), (-9, 50))

    def test_a_stop_after_the_modules_look_is_taken_up_in_the_same_pass(self):
        """The writer finds the end of its feeder itself (`Writer.tick`) and starts both programs
        anew. They are ended again before the pass is over."""
        looks, found = self.made.capture.signal, []

        def signal_(desktop_signal):
            screen = looks(desktop_signal)
            if self.programs:
                self.feeders()[0].code = macos.STOPPED
            return screen

        with mock.patch.object(self.made.capture, "signal", signal_):
            self.passes(lambda: None, lambda: found.append((
                self.says(self.named)["capture"]["gate"], pairing.whose_pause(self.dirs),
                [one for one in self.programs if one.code is None])))
        self.assertEqual(found, [("paused", "", [])])

    def test_the_pause_of_a_deletion_is_left_to_the_next_pass(self):
        """That one hears how the feeders end, and so does not lose a stop that follows the pause.
        Until then the status does not say that the files are closed."""
        self.starts = lambda: len(self.programs) == 8 and pairing.pause_for(self.dirs, DELETION)

        def stops():
            self.feeders()[3].last = macos.STOPPED

        gate, states, _whose, run = GOES_ON
        self.assertEqual(self.changes(0, after=stops), (gate, states, DELETION, run))
        self.assertEqual(pairing.whose_pause(self.dirs), "")
        self.assertEqual([one for one in self.programs if one.code is None], [])

    def test_a_flag_that_cannot_be_read_does_not_end_the_recorder(self):
        with mock.patch.object(files, "patiently", side_effect=PermissionError(13, "in use")):
            self.assertFalse(self.made.stopped_since())
        self.cfg["pause_path"] = None           # nor do settings that name no flag
        self.assertFalse(self.made.stopped_since())


if __name__ == "__main__":
    unittest.main()
