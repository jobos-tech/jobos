"""What the server's log says of the transcripts: begun, made, failed or given up."""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import transcribe
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
P = ring.PERIOD
SAID = "Let us begin with the budget."
GONE = "given up, because the meeting changed or is gone"


class Child:
    """A stand-in for the process that makes a transcript. The test says how it ends."""

    def __init__(self):
        self.pid, self.returncode, self.stdin = 2 ** 22 + 7, None, io.BytesIO()

    def poll(self):
        return self.returncode


class TheLog(unittest.TestCase):
    """A maker with real records and a stand-in for its child. Every line is held word for
    word, with its level."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = Store(self.tmp / "data" / "server.db")
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        (self.tmp / "state").mkdir()
        self.maker = transcribe.Maker(
            self.store, Archive(self.tmp / "data"), self.tmp / "state",
            {"transcribe": {"engine": "command", "command": [sys.executable]}})
        self.now, self.children = 1000.0, []
        for patch in (mock.patch.object(transcribe.subprocess, "Popen", self.start),
                      mock.patch.object(transcribe.Maker, "_stop", self.stop),
                      mock.patch.object(transcribe.time, "monotonic", lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.maker.end)

    def start(self, command, **options):
        self.children.append(Child())
        return self.children[-1]

    @staticmethod
    def stop(maker):
        maker.child.returncode = -9

    def meeting(self, start=T0, sound="0" * 16):
        """A meeting in the records, or the one there with other sound."""
        done = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": start, "end": start + 3 * P, "sound": sound}])
        return (done["added"] + done["changed"])[0]

    def ends(self, status=0, words=SAID, **outcome):
        """Let the child that runs end, with what it left in its working directory."""
        [work] = (self.tmp / "state" / "transcribe").iterdir()
        if outcome:
            files.write_json(work / "outcome.json", outcome)
        files.write_json(work / "transcript.json", {"turns": [{"text": words}]})
        (work / "transcript.txt").write_text(words, encoding="utf-8")
        self.children[-1].returncode = status

    def lines(self, *steps):
        """The lines of the server's log while `steps` are done, each with its level."""
        with self.assertLogs("jobos.server", level="DEBUG") as logged:
            for step in steps:
                step()
        return [(record.levelname, record.getMessage()) for record in logged.records]

    def state(self, identifier):
        found = self.store.meeting("acme", identifier)
        return found["state"], found["reason"]

    def test_a_transcript_that_is_begun_and_made(self):
        identifier = self.meeting()
        about = f"transcript of meeting {identifier} of acme: "
        self.assertEqual(self.lines(self.maker.tend), [("INFO", about + "begun")])
        # It is looked at every few seconds, which is nothing to say.
        with self.assertNoLogs("jobos.server", level="DEBUG"):
            self.maker.tend()
            self.maker.tend()
        self.now += 312.9
        self.ends(ok=True)
        said = self.lines(self.maker.tend)
        self.assertEqual(said, [("INFO", about + "made in 312 s")])
        self.assertEqual(self.state(identifier), ("ready", None))

    def test_no_line_holds_a_word_of_the_transcript(self):
        self.meeting()
        said = self.lines(self.maker.tend, lambda: self.ends(ok=True), self.maker.tend)
        self.assertEqual(len(said), 2)
        for word in SAID.split():
            self.assertNotIn(word, " ".join(line for _, line in said).split())

    def test_one_that_fails_says_why_as_the_meeting_does(self):
        identifier = self.meeting()
        why = "The recognizer hears ended with status 3: the model is not there"
        said = self.lines(self.maker.tend, lambda: self.ends(status=1, error=why),
                          self.maker.tend)
        self.assertEqual(said[1:], [
            ("WARNING", f"transcript of meeting {identifier} of acme: failed: {why}")])
        self.assertEqual(self.state(identifier), ("failed", why))

    def test_a_reason_of_several_lines_takes_one_line_of_the_log(self):
        """As the error of a model that the recognizer cannot fetch has."""
        identifier = self.meeting()
        why = "The transcription failed: NotFound: 404 Client Error.\n\nNo such model:\n  tiny."
        said = self.lines(self.maker.tend, lambda: self.ends(status=1, error=why),
                          self.maker.tend)
        self.assertEqual(said[1:], [
            ("WARNING", f"transcript of meeting {identifier} of acme: failed: The transcription "
                        "failed: NotFound: 404 Client Error. No such model: tiny.")])
        self.assertEqual(self.state(identifier), ("failed", why))

    def test_one_that_takes_too_long_or_dies_without_a_word_is_said_to_have_failed(self):
        identifier = self.meeting()
        self.maker.tend()
        self.now += transcribe.allowed(3 * P) + 1
        [(level, said)] = self.lines(self.maker.tend)
        self.assertEqual((level, said), (
            "WARNING", f"transcript of meeting {identifier} of acme: failed: "
                       f"{self.state(identifier)[1]}"))
        self.assertIn("took longer than", said)

        self.store.mark_meeting("acme", identifier, "waiting")
        self.maker.tend()
        self.ends(status=-9)
        [(level, said)] = self.lines(self.maker.tend)
        self.assertEqual((level, said), (
            "WARNING", f"transcript of meeting {identifier} of acme: failed: "
                       f"{self.state(identifier)[1]}"))
        self.assertIn("ended with status -9", said)

    def test_one_whose_child_cannot_be_started_is_said_to_have_failed_and_not_begun(self):
        identifier = self.meeting()
        with mock.patch.object(transcribe.subprocess, "Popen",
                               side_effect=OSError(12, "Cannot allocate memory")):
            said = self.lines(self.maker.tend)
        self.assertEqual(said, [
            ("WARNING", f"transcript of meeting {identifier} of acme: failed: The "
                        "transcription could not be started: [Errno 12] Cannot allocate "
                        "memory.")])

    def test_one_whose_meeting_changed_is_given_up_and_begun_again(self):
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.meeting(sound="1" * 16), identifier)
        about = f"transcript of meeting {identifier} of acme: "
        self.assertEqual(self.lines(self.maker.tend),
                         [("INFO", about + GONE), ("INFO", about + "begun")])
        self.assertEqual(len(self.children), 2)

    def test_one_whose_meeting_is_gone_is_given_up(self):
        identifier = self.meeting()
        self.maker.tend()
        self.store.set_meetings("acme", self.laptop.id, T0, [])
        self.assertEqual(self.lines(self.maker.tend),
                         [("INFO", f"transcript of meeting {identifier} of acme: {GONE}")])
        self.assertIsNone(self.maker.child)

    def test_one_whose_meeting_changes_as_it_is_kept_is_given_up(self):
        """The child had made it, and a segment that arrived late changed the meeting before
        the transcript was in the records."""
        identifier = self.meeting()
        self.maker.tend()
        self.ends(ok=True)
        real = files.write_atomic

        def late(path, data):
            if self.state(identifier)[0] == "running":
                self.meeting(sound="1" * 16)
            real(path, data)

        with mock.patch.object(transcribe.files, "write_atomic", late):
            said = self.lines(self.maker._look_after)
        self.assertEqual(said, [
            ("INFO", f"transcript of meeting {identifier} of acme: {GONE}")])
        self.assertEqual(self.state(identifier), ("waiting", None))

    def test_one_whose_meeting_changes_as_it_fails_or_as_the_server_ends_is_given_up(self):
        """Both are noted for the meeting that the child was started for, and for no other."""
        about = "transcript of meeting %s of acme: "
        for sound, ends in (("1", self.maker._look_after), ("2", self.maker.end)):
            with self.subTest(sound):
                identifier = self.meeting(sound=sound * 16)
                self.maker.tend()
                self.ends(status=1, error="The recognizer hears did not print JSON.")
                real = self.store.mark_meeting

                def late(*what, **more):
                    self.meeting(sound="f" * 16)
                    return real(*what, **more)

                with mock.patch.object(self.store, "mark_meeting", late):
                    said = self.lines(ends)
                self.assertEqual(said, [("INFO", about % identifier + GONE)])
                self.assertEqual(self.state(identifier), ("waiting", None))

    def test_one_that_the_end_of_the_server_breaks_off_waits_again(self):
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.lines(self.maker.end), [
            ("INFO", f"transcript of meeting {identifier} of acme: ended with the server; it "
                     "waits again")])
        self.assertEqual(self.state(identifier), ("waiting", None))
        # A server that makes no transcript as it ends has nothing to say.
        with self.assertNoLogs("jobos.server", level="DEBUG"):
            self.maker.end()

    def test_nothing_is_said_of_a_meeting_that_waits_for_a_recognizer(self):
        """`jobos server meetings` says that none is installed."""
        identifier = self.meeting()
        self.maker.settings = {"transcribe": {"engine": "command",
                                              "command": ["no-such-program"]}}
        with self.assertNoLogs("jobos.server", level="DEBUG"):
            self.maker.tend()
            self.maker.tend()
        self.assertEqual(self.state(identifier), ("waiting", None))


if __name__ == "__main__":
    unittest.main()
