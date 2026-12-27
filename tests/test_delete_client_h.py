"""A share of the screen that the person ends at the desktop's own sign while recording is paused
for a deletion. The pause is the person's from then on, and the end of the deletion leaves it.

The desktop, the holder of the share and the supervisor are the stand-ins of the recorder's own
tests. Nothing here looks at this computer's screen or starts a recorder."""

import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths
from jobos.client import pairing
from jobos.client.recorder import macos
from tests import care_client_support as support
from tests import test_recorder_macos as on_macos
from tests import test_recorder_wayland as on_wayland

T0, NOW = support.T0, support.NOW

DELETION = "0123456789abcdef" * 2
"""The identifier of a deletion, which the flag of its pause holds."""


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


class OnMacOS(TheStop, unittest.TestCase):
    """The stop in the menu bar ends the stream of the pictures. A deletion can begin between the
    recorder's look at the pause and its look at the stream, in one pass."""

    def setUp(self):
        # For its set-up and its pass alone. Its tests are run where they are.
        self.recorder = on_macos.Supervised("tick")
        self.recorder.setUp()
        self.addCleanup(self.recorder.doCleanups)
        self.dirs = paths.Dirs(*[self.recorder.root] * 3)
        self.assertEqual(pairing.paused_flag(self.dirs), self.recorder.capture.pause)

    def ends_the_share(self, happens, session=(True, False)):
        looks = self.recorder.capture.signal

        def signal(desktop_signal):
            screen = looks(desktop_signal)
            happens()
            self.recorder.session = session
            return screen

        self.recorder.tick()
        self.recorder.video.feeder.code = macos.STOPPED
        with mock.patch.object(self.recorder.capture, "signal", signal):
            self.recorder.tick()

    def test_an_end_that_is_not_the_persons_leaves_the_pause_of_the_deletion(self):
        """The screen was locked, and macOS ends the stream then."""
        self.ends_the_share(lambda: pairing.pause_for(self.dirs, DELETION), session=(True, True))
        self.assertEqual(pairing.whose_pause(self.dirs), DELETION)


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


if __name__ == "__main__":
    unittest.main()
