"""Where the example of an engine (`examples/jobos-engine-fixed`) puts its words.

The server drops a piece that lies where the file is silent, and a meeting that it finds
most often begins with silence. So the words stand where the sound of a file begins, or a
person who installs the example to see an engine at work would see transcripts without a
word. The package is found here as `tests/test_server_engine_packages.py` finds it: it is
neither built nor installed.
"""

import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines, transcribe
from tests import test_server_transcribe as transcripts
from tests.test_server_engine_packages import EXAMPLE, Packages, settings
from tests.test_server_engines import sound_file

SAID = "These words are fixed."


class Case(unittest.TestCase):
    def setUp(self):
        # The module is imported from the repository, where a test leaves nothing behind.
        quiet = mock.patch.object(sys, "dont_write_bytecode", True)
        quiet.start()
        self.addCleanup(quiet.stop)
        packages = Packages(self)
        packages.add("jobos-engine-fixed", "0.1", modules={},
                     entries={"fixed-words": "jobos_engine_fixed:FixedWords"})
        packages.on_path(EXAMPLE)
        packages.modules.add("jobos_engine_fixed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class OneFile(Case):
    def heard(self, *stretches):
        """What the engine hears in a file as the server hands one to it, and what is left
        of that when the server has dropped the pieces that lie over silence. A stretch of
        the file is its length in seconds and the value that all its samples have."""
        path = sound_file(self.tmp / "side.wav", [
            sample for seconds, sample in stretches
            for _ in range(round(seconds * transcribe.RATE))])
        engine, missing = engines.choose(settings("fixed-words"))
        self.assertIsNone(missing)
        heard = engine.transcribe(path, "en", ["Acme"])
        return heard, transcribe.audible(heard, path)

    def test_the_words_stand_where_the_sound_begins(self):
        """Silence that was encoded and decoded again is one step from zero at most."""
        for name, stretches, begins in (
                ("silence, then sound", ((2.5, 0), (4, 3000)), 2.5),
                ("decoded silence, then the quietest sound", ((1, 1), (1.25, -1), (2, 2)), 2.25),
                ("sound that begins below zero", ((61, 0), (0.5, -2), (1, 0)), 61.0),
                ("sound from the start", ((3, 3000),), 0.0),
                ("sound at the end alone", ((3.75, 0), (0.25, 3000)), 3.75)):
            with self.subTest(name=name):
                heard, left = self.heard(*stretches)
                self.assertEqual(heard, [{"start": begins, "end": begins + 1, "text": SAID}])
                self.assertEqual(left, heard, "the server keeps the piece")

    def test_of_a_file_without_sound_nothing_is_said(self):
        for name, stretches in (("silence", ((3, 0),)), ("decoded silence", ((2, 1), (2, -1))),
                                ("an empty file", ())):
            with self.subTest(name=name):
                self.assertEqual(self.heard(*stretches), ([], []))

    def test_what_it_takes_for_silence_is_what_the_server_takes_for_silence(self):
        """An engine of a package imports nothing of JobOS, so the number stands in both."""
        example = importlib.import_module("jobos_engine_fixed")
        self.assertEqual(example.SILENT_PEAK, transcribe.SILENT_PEAK)


@transcripts.needs_tools
class ATranscript(Case):
    def test_a_side_with_sound_has_its_words_and_a_side_without_has_no_turn(self):
        """The first period of the meeting is silent on both sides. In the second the other
        people are heard, and the person at the computer is not."""
        begins, period = transcripts.T0, transcripts.P
        segments = []
        for number, far in enumerate((False, True)):
            path = self.tmp / f"{number}.mkv"
            transcripts.tone(path, far=far)
            segments.append({"path": str(path), "start": begins + number * period})
        work = self.tmp / "work"
        work.mkdir()
        document = transcribe.make({
            "meeting": {"id": "20260314T1015-abcd", "job": "acme", "client": "c_abcd",
                        "start": begins, "end": begins + 2 * period, "state": "running",
                        "sound": "0" * 16},
            "segments": segments, "settings": settings("fixed-words"), "work": str(work)})
        [turn] = document["turns"]
        self.assertEqual((turn["side"], turn["text"]), ("them", SAID))
        self.assertAlmostEqual(turn["start"], begins + period, delta=0.1)
        self.assertAlmostEqual(turn["end"], turn["start"] + 1, delta=0.02)


if __name__ == "__main__":
    unittest.main()
