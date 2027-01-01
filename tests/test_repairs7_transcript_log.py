"""What the server's log says of the transcripts: which file of a meeting was begun, was heard, has
failed or was given up."""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import memory, transcribe
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC
P = ring.PERIOD
SAID = "Let us begin with the budget."
GONE = "given up, because it was replaced, deleted or asked for anew"
AGAIN = "failed, and is tried once more"


class Child:
    """A stand-in for the process that hears a file. The test says how it ends."""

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
        # The system does not tell of its memory, so an end by a signal is one like any other.
        for patch in (mock.patch.object(memory, "INFO", self.tmp / "meminfo"),
                      mock.patch.object(transcribe.subprocess, "Popen", self.start),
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

    def deliver(self, number=0, sha256="0" * 64):
        """The sound file of a period of the meeting, or another delivery of it."""
        start = T0 + number * P
        self.store.record_segment(self.laptop.id, "acme", ring.segment_name("a", start), "a",
                                  start, 100, sha256)

    def meeting(self, periods=1):
        """A meeting of so many files in the records."""
        for number in range(periods):
            self.deliver(number)
        [identifier] = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + periods * P, "sound": "0" * 16}])["added"]
        return identifier

    def ends(self, status=0, words=SAID, warnings=None, **outcome):
        """Let the child that runs end, with what it left in its working directory."""
        [work] = (self.tmp / "state" / "transcribe").iterdir()
        if outcome:
            files.write_json(work / "outcome.json", outcome)
        files.write_json(work / "words.json", {
            "turns": [{"start": 0.0, "end": 2.0, "side": "them", "text": words}],
            "seconds": 300.0, "engine": "command", "model": None, "language": None,
            **({"warnings": warnings} if warnings else {})})
        self.children[-1].returncode = status

    def lines(self, *steps):
        """The lines of the server's log while `steps` are done, each with its level."""
        with self.assertLogs("jobos.server", level="DEBUG") as logged:
            for step in steps:
                step()
        return [(record.levelname, record.getMessage()) for record in logged.records]

    def about(self, identifier, number=0):
        """How every line begins that is about a file of the meeting."""
        return (f"transcript of meeting {identifier} of acme, "
                f"{ring.segment_name('a', T0 + number * P)}: ")

    def failed(self, identifier, number=0):
        """The line for one that has failed for good."""
        return ("WARNING", f"{self.about(identifier, number)}failed. `jobos server transcript "
                           f"acme {identifier}` says why")

    def state(self, identifier):
        found = self.store.meeting("acme", identifier)
        return found["state"], found["reason"]

    def test_a_file_that_is_begun_and_heard(self):
        identifier = self.meeting(periods=2)
        about = self.about(identifier)
        self.assertEqual(self.lines(self.maker.tend), [("INFO", about + "begun")])
        # It is looked at every few seconds, which is nothing to say.
        with self.assertNoLogs("jobos.server", level="DEBUG"):
            self.maker.tend()
            self.maker.tend()
        self.now += 312.9
        self.ends(ok=True)
        said = self.lines(self.maker.tend)
        self.assertEqual(said, [("INFO", about + "made in 312 s"),
                                ("INFO", self.about(identifier, 1) + "begun")])
        self.ends(ok=True)
        self.assertEqual(self.lines(self.maker.tend),
                         [("INFO", self.about(identifier, 1) + "made in 0 s")])
        self.assertEqual(self.state(identifier), ("ready", None))

    def test_what_the_engine_warned_of_is_said_once_of_the_file_that_was_heard(self):
        """The two sides of a file can have the same."""
        identifier = self.meeting()
        self.maker.tend()
        self.ends(ok=True, warnings=["one thing", "another", "one thing"])
        about = self.about(identifier)
        self.assertEqual(self.lines(self.maker.tend), [
            ("WARNING", about + "one thing"), ("WARNING", about + "another"),
            ("INFO", about + "made in 0 s")])
        self.assertEqual(self.state(identifier), ("ready", None))

    def test_no_line_holds_a_word_of_the_transcript(self):
        self.meeting()
        said = self.lines(self.maker.tend, lambda: self.ends(ok=True), self.maker.tend)
        self.assertEqual(len(said), 2)
        for word in SAID.split():
            self.assertNotIn(word, " ".join(line for _, line in said).split())

    def test_one_that_fails_twice_says_where_to_read_why(self):
        """The second reason is as the error of a model has it that the recognizer cannot fetch: of
        several lines. In the log it takes none."""
        identifier = self.meeting()
        for why in ("The recognizer hears ended with status 3: the model is not there",
                    "The transcription failed: NotFound: 404 Client Error.\n\nNo such model:\n"
                    "  tiny."):
            self.store.heard.anew("acme", identifier)
            begun = ("INFO", self.about(identifier) + "begun")
            said = self.lines(self.maker.tend, lambda: self.ends(status=1, error=why),
                              self.maker.tend, lambda: self.ends(status=1, error=why),
                              self.maker.tend)
            self.assertEqual(said, [begun, ("WARNING", self.about(identifier) + AGAIN), begun,
                                    self.failed(identifier)])
            self.assertEqual(self.state(identifier), ("failed", why))

    def test_one_that_takes_too_long_or_dies_without_a_word_is_said_to_have_failed(self):
        identifier = self.meeting()
        again = [("WARNING", self.about(identifier) + AGAIN),
                 ("INFO", self.about(identifier) + "begun")]
        self.maker.tend()
        looks = int(transcribe.allowed(P) / transcribe.LOOK_SECONDS)
        with self.assertNoLogs("jobos.server", level="DEBUG"):
            for _ in range(looks):
                self.now += transcribe.LOOK_SECONDS
                self.maker.tend()
        self.now += transcribe.LOOK_SECONDS
        self.assertEqual(self.lines(self.maker.tend), again)
        self.assertIn("took longer than", self.store.heard.row(
            self.laptop.id, ring.segment_name("a", T0))["reason"])
        self.ends(status=-9)
        self.assertEqual(self.lines(self.maker.tend), [self.failed(identifier)])
        self.assertIn("ended with status -9", self.state(identifier)[1])

    def test_one_whose_child_cannot_be_started_is_said_to_have_failed_and_not_begun(self):
        identifier = self.meeting()
        with mock.patch.object(transcribe.subprocess, "Popen",
                               side_effect=OSError(12, "Cannot allocate memory")):
            said = self.lines(self.maker.tend, self.maker.tend, self.maker.tend)
        self.assertEqual(said, [("WARNING", self.about(identifier) + AGAIN),
                                self.failed(identifier)])
        self.assertEqual(self.state(identifier), (
            "failed", "The transcription could not be started: [Errno 12] Cannot allocate memory."))

    def test_one_that_is_replaced_or_asked_for_anew_is_given_up_and_begun_again(self):
        identifier = self.meeting()
        self.maker.tend()
        for change in (lambda: self.deliver(sha256="1" * 64),
                       lambda: self.store.heard.anew("acme", identifier)):
            change()
            self.assertEqual(self.lines(self.maker.tend),
                             [("INFO", self.about(identifier) + GONE),
                              ("INFO", self.about(identifier) + "begun")])
        self.assertEqual(len(self.children), 3)

    def test_one_that_is_deleted_is_given_up(self):
        identifier = self.meeting()
        self.maker.tend()
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.assertEqual(self.lines(self.maker.tend), [("INFO", self.about(identifier) + GONE)])
        self.assertIsNone(self.maker.child)

    def test_one_that_is_replaced_as_its_words_are_kept_or_its_failure_is_is_given_up(self):
        """The child had ended, and another delivery came before that was in the records."""
        identifier = self.meeting()
        for number, (what, outcome) in enumerate((("write", {"ok": True}),
                                                  ("failed", {"error": "It could not."}))):
            with self.subTest(what):
                self.maker.tend()
                self.ends(status=number, **outcome)
                real = getattr(self.store.heard, what)

                def late(*given):
                    self.deliver(sha256=str(number + 1) * 64)
                    return real(*given)

                with mock.patch.object(self.store.heard, what, late):
                    said = self.lines(self.maker._look_after)
                self.assertEqual(said, [("INFO", self.about(identifier) + GONE)])
                self.assertEqual(self.state(identifier), ("waiting", None))

    def test_one_that_the_end_of_the_server_breaks_off_waits_again(self):
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.lines(self.maker.end), [
            ("INFO", self.about(identifier) + "ended with the server; it waits again")])
        self.assertEqual(self.state(identifier), ("waiting", None))
        self.maker.tend()
        self.deliver(sha256="1" * 64)
        self.assertEqual(self.lines(self.maker.end), [("INFO", self.about(identifier) + GONE)])


if __name__ == "__main__":
    unittest.main()
