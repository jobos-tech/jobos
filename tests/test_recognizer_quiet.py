"""That a recognizer tells nobody that it is used.

The library with which `faster-whisper` finds the voices reports to its maker, unless a
variable of the environment has turned that off before the library is loaded. No library runs
here. Stand-ins take the place of everything that JobOS loads or starts to recognize speech, and
each notes what the variable was at the moment it was imported, made or started.
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests import test_server_engine_packages as packaged
from tests import test_server_transcribe as transcripts

ROOT = Path(__file__).resolve().parent.parent

VARIABLE = "ORT_DISABLE_TELEMETRY"

BEFORE = (None, "0", "", "1")
"""What the environment can hold before JobOS comes to a recognizer: no such variable, one that
leaves the reports on, an empty one, and the one that JobOS sets itself."""

NOTE = '''"""A stand-in. It adds to the file `noted` beside itself what happens to it, with what the
variable is at that moment."""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def note(what):
    with open(HERE / "noted", "a", encoding="utf-8") as notes:
        notes.write(json.dumps([what, os.environ.get("ORT_DISABLE_TELEMETRY")]) + "\\n")


'''

WHISPER = NOTE + '''note("imported")


class WhisperModel:
    def __init__(self, *args, **kwargs):
        note("model made")

    def transcribe(self, *args, **kwargs):
        note("asked")
        return iter(()), None
'''
"""In the place of the package `faster_whisper`."""

ENGINE = NOTE + '''note("imported")


class Engine:
    def __init__(self, settings):
        note("made")

    def missing(self):
        return None

    def transcribe(self, path, language, words):
        note("asked")
        subprocess.run([sys.executable, str(HERE / "program.py")], check=True,
                       stdout=subprocess.DEVNULL)
        return []
'''
"""The engine of a package, which has a program do its work."""

PROGRAM = NOTE + '''note("started")
print("[]")
'''
"""A recognizer that is a program. It hears nothing."""

NUMPY = '''"""A stand-in for `numpy`, as far as the samples of a sound file are made with it."""
float32 = "float32"


class Samples:
    def astype(self, kind):
        return self

    def __truediv__(self, by):
        return self


def frombuffer(data, dtype):
    return Samples()
'''


class StandIns:
    """The stand-ins in a directory that is on the path of this process and of the programs that
    it starts. After the test the path, the imported modules and the environment are what they
    were before it."""

    def __init__(self, case):
        environment = mock.patch.dict(os.environ)
        environment.start()
        case.addCleanup(environment.stop)
        self.packages = packaged.Packages(case)
        self.root = self.packages.root
        self.packages.add(entries={"stand-in": "stand_in_engine:Engine"},
                          modules={"stand_in_engine": ENGINE, "faster_whisper": WHISPER,
                                   "numpy": NUMPY, "program": PROGRAM})
        self.program = self.root / "program.py"
        # What is no WAV file is given to the package as a file, so that it needs no numpy.
        self.sound = self.root / "far.wav"
        self.sound.write_bytes(b"")

    def anew(self, before):
        """As in a process that has just started, with `before` as the variable."""
        self.packages.restart()
        for name in self.packages.modules:
            sys.modules.pop(name, None)
        os.environ.pop(VARIABLE, None)
        if before is not None:
            os.environ[VARIABLE] = before

    def noted(self):
        """What the stand-ins have noted since this was last asked."""
        noted = [json.loads(line) for line in self.packages.notes("noted")]
        (self.root / "noted").unlink(missing_ok=True)
        return noted


class Reports(unittest.TestCase):
    """The variable, whatever it was before, at each place where code that is not JobOS's own is
    imported or started to recognize speech."""

    def setUp(self):
        self.stand_ins = StandIns(self)

    def test_they_are_off_when_the_package_is_imported_and_when_its_model_is_made(self):
        for before in BEFORE:
            with self.subTest(before=before):
                self.stand_ins.anew(before)
                engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
                self.assertEqual(self.stand_ins.noted(),
                                 [["imported", "1"], ["model made", "1"], ["asked", "1"]])

    def test_they_are_off_when_the_engine_of_a_package_is_imported_and_in_its_programs(self):
        for before in BEFORE:
            with self.subTest(before=before):
                self.stand_ins.anew(before)
                engine, missing = engines.choose(packaged.settings("stand-in"))
                self.assertIsNone(missing)
                self.assertEqual(self.stand_ins.noted(), [["imported", "1"], ["made", "1"]])
                engine.transcribe(self.stand_ins.sound)
                self.assertEqual(self.stand_ins.noted(), [["asked", "1"], ["started", "1"]])

    def test_they_are_off_in_the_program_of_a_command(self):
        engine = engines.Command({"command": [sys.executable, str(self.stand_ins.program)]})
        for before in BEFORE:
            with self.subTest(before=before):
                self.stand_ins.anew(before)
                self.assertEqual(engine.transcribe(self.stand_ins.sound), [])
                self.assertEqual(self.stand_ins.noted(), [["started", "1"]])

    def test_importing_the_engines_and_asking_for_a_line_leave_the_environment_alone(self):
        """Other modules import this one for the line that installs a package, and none of them
        expects its environment to change by that."""
        code = ("import os\n"
                "before = dict(os.environ)\n"
                "from jobos.server import engines\n"
                "engines.line_for('a-package')\n"
                "print(dict(os.environ) == before)\n")
        self.stand_ins.anew(None)
        done = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True,
                              text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "True"), done.stderr)


@transcripts.needs_tools
class ReportsOfTheChild(transcripts.MakerCase):
    """The same in the process that the server starts for a transcript, from a server whose own
    environment leaves the reports on."""

    def setUp(self):
        super().setUp()
        self.stand_ins = StandIns(self)

    def noted_by(self, start, **chosen):
        """What the stand-ins note while the transcript of a meeting is made."""
        self.stand_ins.anew("0")
        self.maker.settings = {"transcribe": chosen}
        identifier = self.meeting(start)
        self.until(lambda: self.state_of(identifier) not in ("waiting", "running"))
        meeting = self.store.meeting("acme", identifier)
        self.assertEqual((meeting["state"], meeting["reason"]), ("ready", None))
        return self.stand_ins.noted()

    def test_they_are_off_for_the_recognizer_that_the_child_loads_or_starts(self):
        start, later = transcripts.T0, 20 * transcripts.P
        self.assertEqual(self.noted_by(start), [["imported", "1"], ["model made", "1"],
                                                ["asked", "1"], ["asked", "1"]])
        self.assertEqual(os.environ[VARIABLE], "0", "the server itself has loaded nothing")
        command = [sys.executable, str(self.stand_ins.program)]
        self.assertEqual(self.noted_by(start + later, engine="command", command=command),
                         [["started", "1"]] * 2)
        # The server loads the engine of a package too, to ask it what it lacks.
        heard = [["asked", "1"], ["started", "1"]]
        self.assertEqual(self.noted_by(start + 2 * later, engine="stand-in"),
                         [["imported", "1"], ["made", "1"]] * 2 + heard * 2)


if __name__ == "__main__":
    unittest.main()
