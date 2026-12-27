"""That the engine for text of a package is loaded with the library's reports turned off.

The library on which a recognizer may run reports to its maker, unless a variable of the
environment has turned that off before the library is loaded (`engines.NO_REPORTS`). The process
that reads pictures has the variable from its start. The server's own process loads the engine of
a package as well, to ask it what it lacks, and so does a command. No library runs here: the
module of a stand-in package notes what the variable was when it was imported and when its engine
was made.
"""

import json
import os
import sys
import unittest
from unittest import mock

from jobos.server import engines, text_engines
from tests import test_text_engines_seam as seam

VARIABLE = "ORT_DISABLE_TELEMETRY"

BEFORE = (None, "0", "", "1")
"""What the environment can hold before JobOS comes to an engine: no such variable, one that
leaves the reports on, an empty one, and the one that JobOS sets itself."""

MODULE = "stand_in_text_engine_that_notes"

ENGINE = '''"""A stand-in for the module of a package that registers an engine for text. It adds to
the file `noted` beside itself what happens to it, with what the variable is at that moment."""
import json
import os
from pathlib import Path

HERE = Path(__file__).parent


def note(what):
    with open(HERE / "noted", "a", encoding="utf-8") as notes:
        notes.write(json.dumps([what, os.environ.get("ORT_DISABLE_TELEMETRY")]) + "\\n")


note("imported")


class Engine:
    def __init__(self, settings):
        note("made")

    def missing(self):
        return None

    def read(self, path):
        return []
'''


class Reports(unittest.TestCase):
    """The variable, whatever it was before, where the module of a package is imported and its
    engine for text is made."""

    def setUp(self):
        self.assertEqual(engines.NO_REPORTS, {VARIABLE: "1"})
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        self.packages = seam.Packages(self)
        self.packages.add(entries={"stand-in": f"{MODULE}:Engine"}, modules={MODULE: ENGINE})

    def anew(self, before):
        """As in a process that has just started, with `before` as the variable."""
        self.packages.restart()
        for name in self.packages.modules:
            sys.modules.pop(name, None)
        os.environ.pop(VARIABLE, None)
        if before is not None:
            os.environ[VARIABLE] = before

    def noted(self):
        """What the stand-in has noted since this was last asked."""
        noted = [json.loads(line) for line in self.packages.notes("noted")]
        (self.packages.root / "noted").unlink(missing_ok=True)
        return noted

    def test_they_are_off_when_the_engine_of_a_package_is_imported_and_made(self):
        for before in BEFORE:
            with self.subTest(before=before):
                self.anew(before)
                engine, sentence = text_engines.choose(seam.settings("stand-in"))
                self.assertIsNone(sentence)
                self.assertEqual(text_engines.named(engine), "stand-in")
                self.assertEqual(self.noted(), [["imported", "1"], ["made", "1"]])

    def test_reading_the_group_runs_nothing_and_leaves_the_environment_alone(self):
        """A command that lists or looks loads no engine, and changes nothing for the programs
        that it starts."""
        self.anew("0")
        self.assertEqual([entry.name for entry in text_engines.registered()][2:], ["stand-in"])
        self.assertEqual(os.environ[VARIABLE], "0")
        self.assertEqual(self.noted(), [])


if __name__ == "__main__":
    unittest.main()
