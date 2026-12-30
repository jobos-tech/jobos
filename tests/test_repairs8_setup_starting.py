"""What the status says in the first ten seconds after a writer was started: that the recorder is
starting to record. Its writers are started in the pass that writes the status, and count as
idle after a pause, a lock or an opened share until a later pass finds that their files grow.
"""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from jobos.client import describe
from jobos.client.recorder import supervisor
from tests import test_client_describe as described

NOW = described.NOW
BOTH = "The recorder runs and is starting to record the picture and the sound."
NOT_WRITTEN = "The recorder runs, but the {} not being written at the moment."


def status(video=None, audio=None, **more):
    """A status in which the writers are idle that are given what they report beside that,
    and the others run."""
    found = described.status(video="running" if video is None else "idle",
                             audio="running" if audio is None else "idle", **more)
    found["video"].update(video or {})
    found["audio"].update(audio or {})
    return found


def started(ago, **more):
    """What a writer reports that was started `ago` seconds before now and is alive."""
    return dict({"alive": True, "started_at": NOW - ago}, **more)


class WhatTheStatusSays(unittest.TestCase):
    def line(self, found, now=NOW):
        [line] = describe.lines(found, now, "linux")
        return line

    def test_for_ten_seconds_after_the_start_the_recorder_is_starting_to_record(self):
        for ago in (0, 2, 9.9):
            self.assertEqual(self.line(status(started(ago), started(ago))), BOTH, ago)
        for ago in (10, 11, 3600):
            self.assertEqual(self.line(status(started(ago), started(ago))),
                             NOT_WRITTEN.format("picture and the sound are"), ago)

    def test_the_seconds_are_counted_to_the_moment_of_the_question(self):
        """The status is written every few seconds, and may be read long after that."""
        found = status(started(2), started(2))
        self.assertEqual(self.line(found, NOW + 7.9), BOTH)
        self.assertEqual(self.line(found, NOW + 8), NOT_WRITTEN.format("picture and the sound are"))

    def test_a_single_track_that_starts_is_named_alone(self):
        self.assertEqual(self.line(status(video=started(2))),
                         "The recorder runs and is starting to record the picture.")
        self.assertEqual(self.line(status(audio=started(2))),
                         "The recorder runs and is starting to record the sound.")

    def test_a_track_that_is_missing_for_longer_is_not_covered_by_one_that_starts(self):
        for video, audio in ((started(2), started(11)), (started(11), started(2))):
            self.assertEqual(self.line(status(video, audio)),
                             NOT_WRITTEN.format("picture and the sound are"))

    def test_a_writer_that_has_ended_is_not_starting(self):
        """It was started two seconds ago, has ended, and waits for its next start."""
        ended = started(2, alive=False, state="waiting")
        self.assertEqual(self.line(status(audio=ended)), NOT_WRITTEN.format("sound is"))

    def test_a_recorder_that_does_not_say_when_its_writers_started_reads_as_before(self):
        """One of an older JobOS says nothing, and what is no time in the past is none."""
        for at in ({}, {"started_at": None}, {"started_at": "2 s ago"}, {"started_at": 0.0},
                   {"started_at": NOW + 60}):
            with self.subTest(at):
                writer = dict({"alive": True}, **at)
                self.assertEqual(self.line(status(writer, writer)),
                                 NOT_WRITTEN.format("picture and the sound are"))

    def test_a_recorder_that_records_or_waits_is_described_as_before(self):
        found = described.status()
        for track in ("video", "audio"):
            found[track].update(started(2))
        self.assertEqual(self.line(found), "The recorder is recording the screen and the sound.")
        found["video"]["newest_bytes"] = -1
        self.assertEqual(self.line(found), "The recorder has started, and no picture of the "
                                           "screen has been written yet.")
        for gate, words in (("locked", "The screen is locked"), ("opening", "is opening the share"),
                            ("consent_needed", "has not been allowed")):
            self.assertIn(words, self.line(status(started(2), started(2), gate=gate)))


class WhatAWriterReports(unittest.TestCase):
    """A writer with stand-ins for its programs, which run and have written nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.now = NOW
        self.enterContext(mock.patch.object(supervisor, "now", lambda: self.now))
        self.enterContext(mock.patch.object(supervisor, "display_size", lambda *of: "1280x720"))
        self.enterContext(mock.patch.object(supervisor.subprocess, "Popen", self.program))
        self.enterContext(mock.patch.object(supervisor, "as_they_come",
                                            return_value=("-fps_mode", "vfr")))
        cfg = dict(supervisor.defaults(), root=self.root, display=":0", far_source="far",
                   near_source="near", ffmpeg="ffmpeg", video_encoder="libx264")
        log = open(os.path.join(self.root, "log"), "w", encoding="utf-8")
        self.addCleanup(log.close)
        self.writers = supervisor.ring_writers(cfg, log)

    def program(self, *command, **options):
        """A program that is started, runs, and ends when it is told to."""
        program = mock.Mock(pid=os.getpid(), stdout=None)
        program.poll.return_value = None
        program.send_signal.side_effect = lambda number: setattr(program.poll, "return_value", 0)
        return program

    def told(self, signal):
        """What `jobos client status` says after one pass, which is written and read as the
        status file is."""
        video, audio = [json.loads(json.dumps(writer.tick(signal))) for writer in self.writers]
        found = dict(described.status(), video=video, audio=audio,
                     written_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now)))
        return describe.lines(found, self.now + 1)[0], video, audio

    def test_the_pass_that_starts_the_writers_after_a_lock_says_that_they_start(self):
        self.told(False)
        self.now += 60
        line, video, audio = self.told(True)
        self.assertEqual((video["started_at"], audio["started_at"]), (self.now, self.now))
        self.assertEqual((video["state"], audio["state"]), ("idle", "idle"),
                         "a pass has yet to find that the files grow")
        self.assertEqual(line, BOTH)

    def test_a_writer_that_goes_on_writing_nothing_is_said_to_write_nothing(self):
        self.told(False)
        self.now += 60
        self.told(True)
        self.now += 5
        self.assertEqual(self.told(True)[0], BOTH)
        self.now += 5
        line, video, _ = self.told(True)
        self.assertEqual(video["started_at"], self.now - 10)
        self.assertEqual(line, NOT_WRITTEN.format("picture and the sound are"))


if __name__ == "__main__":
    unittest.main()
