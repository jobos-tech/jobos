"""What the server's log has of a failure. A recognizer, or a pass of a package, can repeat what was
recorded as it fails, and no deletion reaches the log."""

import contextlib
import io
import os
import re
import subprocess
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, ring
from jobos.server import engines, passes, transcribe
from tests.care_records_case import P, T0, Case

SPOKEN = "the password is swordfish"
"""What was said in the meeting."""

HEARD = f"[4.00 --> 7.00]  {SPOKEN}"
"""What a recognizer shows of it while it works."""


class Child:
    """The process that makes a transcript, once it has ended."""

    def __init__(self, status: int):
        self.pid, self.returncode, self.stdin = 2 ** 22 + 7, status, io.BytesIO()

    def poll(self) -> int:
        return self.returncode


class Hears:
    """An engine that fails over what it heard."""

    name, model = "hears", None

    def __init__(self, error: Exception):
        self.error = error

    def transcribe(self, path, language=None, words=None):
        raise self.error


class AFailedTranscript(Case):
    def setUp(self):
        super().setUp()
        self.started = subprocess.Popen
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}),
                      # The number of the stand-in for a process is no process's.
                      mock.patch.object(transcribe.Maker, "_stop", lambda maker: None),
                      mock.patch.object(transcribe.subprocess, "Popen", self.start)):
            patch.start()
            self.addCleanup(patch.stop)
        client = self.paired()
        self.day(client, T0, "...qL.qqqqqq")
        self.watch.once()
        [self.meeting] = self.store.meetings("acme")
        about = f"transcript of meeting {self.meeting['id']} of acme, "
        self.expected = [line for start in (T0 + 3 * P, T0 + 4 * P) for line in (
            ("INFO", f"{about}{ring.segment_name('a', start)}: begun"),
            ("WARNING", f"{about}{ring.segment_name('a', start)}: failed, and is tried once more"),
            ("INFO", f"{about}{ring.segment_name('a', start)}: begun"),
            ("WARNING", f"{about}{ring.segment_name('a', start)}: failed. `jobos server transcript "
                        f"acme {self.meeting['id']}` says why"))]

    def start(self, command: list[str], **options):
        """The process that makes a transcript does its work in this one, on sound that nobody has
        to decode. Every other program is started as it is."""
        if "jobos.server.transcribe" not in command:
            return self.started(command, **options)
        sound = {side: self.tmp / f"{side}.wav" for side in transcribe.SIDES}
        with mock.patch.object(transcribe, "split", lambda *_: sound), \
                contextlib.redirect_stderr(io.StringIO()):
            return Child(transcribe.main([command[-1]]))

    def recognizer(self, source: str):
        """Have a program of this source make the transcripts."""
        script = self.tmp / "recognizer.py"
        script.write_text(source, encoding="utf-8")
        self.maker.settings = {"transcribe": {"engine": "command",
                                              "command": [sys.executable, str(script)]}}
        return contextlib.nullcontext()

    def engine(self, error: Exception):
        """Have an engine make them that raises this error."""
        return mock.patch.object(engines, "choose", lambda settings: (Hears(error), None))

    def goes(self) -> tuple[list[tuple[str, str]], str, str]:
        """Have the transcript made. The lines of the log, each with its level, everything that was
        logged as it is written, and why the records say that it failed."""
        self.store.heard.anew("acme", self.meeting["id"])
        with self.assertLogs("jobos.server", "DEBUG") as logged:
            for _ in range(5):      # each of the two files is begun twice, and then looked at
                self.maker.tend()
        now = self.store.meeting("acme", self.meeting["id"])
        self.assertEqual(now["state"], "failed")
        return ([(record.levelname, record.getMessage()) for record in logged.records],
                "\n".join(logged.output), now["reason"])

    def test_the_line_is_the_same_whatever_the_reason_and_the_records_keep_that(self):
        by_program = f"The recognizer {sys.executable}"
        for what, use, reason in (
                ("the last line of a program", lambda: self.recognizer(
                    f"import sys\nprint({HEARD!r}, file=sys.stderr)\nsys.exit(3)\n"),
                 f"{by_program} ended with status 3: {HEARD}"),
                ("the error of an engine", lambda: self.engine(
                    ValueError(f"could not convert string to float: {SPOKEN!r}")),
                 "The transcription failed: ValueError: could not convert string to float: "
                 f"{SPOKEN!r}."),
                ("an error of several lines", lambda: self.engine(
                    RuntimeError(f"no such word:\n\n  {SPOKEN}\n")),
                 f"The transcription failed: RuntimeError: no such word:\n\n  {SPOKEN}\n."),
                ("a sentence of JobOS", lambda: self.recognizer(f"print({SPOKEN!r})\n"),
                 f"{by_program} did not print JSON.")):
            with self.subTest(what), use():
                lines, logged, kept = self.goes()
                self.assertEqual(lines, self.expected)
                self.assertNotIn("swordfish", logged)
                self.assertEqual(kept, reason)

    def test_the_command_that_the_line_names_says_why(self):
        self.recognizer(f"import sys\nprint({HEARD!r}, file=sys.stderr)\nsys.exit(3)\n")
        lines, _, reason = self.goes()
        [command] = re.findall("`(.+)`", lines[-1][1])
        name, *words = command.split()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual((name, cli.main(words)), ("jobos", 1))
        self.assertIn(f"the meeting {self.meeting['id']} has no transcript: {reason} Try again "
                      "with: ", err.getvalue())
        # Where another file of the meeting has its words, the one that failed is a hole.
        [_, heard] = self.store.segments("acme", self.meeting["start"], self.meeting["end"])
        self.store.heard.anew("acme", self.meeting["id"])
        self.store.heard.write({**heard, "anew_at": self.now}, {
            "turns": [], "seconds": 300.0, "engine": "example", "model": None, "language": None})
        for _ in range(3):
            self.maker.tend()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(words), 0)
        self.assertIn(f": this stretch could not be made into words: {reason}\n", out.getvalue())

    def test_a_deletion_of_the_meeting_leaves_none_of_what_was_said(self):
        self.recognizer(f"import sys\nprint({HEARD!r}, file=sys.stderr)\nsys.exit(3)\n")
        _, logged, reason = self.goes()
        self.assertIn(SPOKEN, reason)
        with self.assertLogs("jobos.server", "DEBUG") as deleted:
            self.assertEqual(self.delete(T0 + 4 * P, T0 + 4 * P + 10)["unfinished"], 0)
        self.assertEqual([one["reason"] for one in self.store.meetings("acme")
                          if one["reason"] is not None], [])
        self.assertNotIn("swordfish", "\n".join([logged, *deleted.output]))


class AFailedPass(unittest.TestCase):
    """The error of a pass, which works on what was recorded."""

    WHO = "The pass words of the package acme-words 1.0"

    def logged(self, *runs) -> list[str]:
        """What the log has of a pass whose runs do these, one after the other, and of which the
        next run ends with the server: each line as it is written."""
        stop, left = threading.Event(), list(runs)

        class Words:
            def __init__(self, context):
                pass

            def run(self, stop):
                if left:
                    left.pop(0)(stop)
                else:
                    stop.set()

        entry = types.SimpleNamespace(name="words", source="acme-words 1.0",
                                      point=types.SimpleNamespace(load=lambda: Words))
        with self.assertLogs("jobos.server.passes", "DEBUG") as logged:
            passes.Runner(entry, lambda: None, stop, lambda: 0.0, lambda seconds: None).run()
        return [line.removeprefix("ERROR:jobos.server.passes:") for line in logged.output]

    @staticmethod
    def counts(stop, said=SPOKEN):
        """A run that takes what was said for a number."""
        float(said)

    def told(self, line: str, begins: str, place: str) -> None:
        """That a line has nothing of what was said, begins so behind the name of the pass, and
        names the place of the error in the code."""
        self.assertNotIn("swordfish", line)
        self.assertEqual(line.partition("\n")[0], f"{self.WHO} failed. {begins}, raised at:")
        self.assertIn(f'File "{__file__}", line ', line)
        self.assertIn(f", in {place}\n", line)

    def test_it_is_told_by_its_kind_and_its_place(self):
        [line] = self.logged(self.counts)
        self.told(line, "It is tried again in 5 seconds. ValueError", "counts")

    def test_one_that_has_another_for_its_cause_and_a_note_gives_neither(self):
        def fails(stop):
            try:
                self.counts(stop)
            except ValueError as cause:
                error = RuntimeError(f"no number: {SPOKEN}")
                error.add_note(SPOKEN)
                raise error from cause

        [line] = self.logged(fails)
        self.told(line, "It is tried again in 5 seconds. RuntimeError", "fails")

    def test_one_that_comes_as_the_server_ends_is_told_in_the_same_way(self):
        def ends(stop):
            stop.set()
            self.counts(stop)

        [line] = self.logged(ends)
        self.told(line, "ValueError", "counts")

    def test_a_run_that_returns_after_it_has_nothing_of_it(self):
        _, line = self.logged(self.counts, lambda stop: None)
        self.assertEqual(line, f"{self.WHO} returned while the server runs. It is tried again in "
                               "10 seconds.")


if __name__ == "__main__":
    unittest.main()
