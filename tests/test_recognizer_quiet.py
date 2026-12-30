"""That a recognizer tells nobody that it is used.

The library with which `faster-whisper` finds the voices reports to its maker, unless a
variable of the environment has turned that off before the library is loaded. And the package
asks the publisher of its model for the newest revision at every load, unless it is told to use
the files that are here. No library runs here. Stand-ins take the place of everything that JobOS
loads or starts to recognize speech, and each notes what the variable was at the moment it was
imported, made or started, or how its model was asked for.
"""

import contextlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests import test_server_engine_packages as packaged
from tests import test_server_engines as built_in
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
        """What the stand-ins note while the transcript of a meeting of one file is made."""
        self.stand_ins.anew("0")
        self.maker.settings = {"transcribe": chosen}
        identifier = self.meeting(start, periods=1)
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


FORM = {"device": "cpu", "compute_type": "int8"}
"""How the package is asked for a model that it may fetch from the publisher."""

HERE = FORM | {"local_files_only": True}
"""How it is asked for one that is to be on this computer. It asks nobody then."""


class LoadsCase(unittest.TestCase):
    """A stand-in of the package notes each load."""

    def setUp(self):
        self.stand_ins = StandIns(self)
        self.calls = []

    def package(self, *ends):
        """Put a stand-in for the package in its place whose loads end as `ends` says, one after
        the other: with the error that is given, or with a model for None. A load that the test
        did not foresee fails the test."""
        package, ends = built_in.stand_in_package(self.calls), list(ends)

        class WhisperModel(package.WhisperModel):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                if not ends:
                    raise AssertionError("the model was loaded more often than foreseen")
                error = ends.pop(0)
                if error is not None:
                    raise error

        package.WhisperModel = WhisperModel
        sys.modules["faster_whisper"] = package

    def loads(self):
        """The model that each load asked for, and how."""
        return [(*args, kwargs) for name, args, kwargs in self.calls if name == "model"]


class Publisher(LoadsCase):
    """How often the package is asked for the model, and whether it may ask the model's
    publisher."""

    def test_a_model_that_is_on_this_computer_is_loaded_once_and_from_there(self):
        self.package(None)
        engine = engines.FasterWhisper({})
        for _ in range(2):
            self.assertEqual(len(engine.transcribe(self.stand_ins.sound)), 2)
        self.assertEqual(self.loads(), [("small", HERE)])

    def test_a_load_from_this_computer_that_fails_is_followed_by_one_that_may_fetch(self):
        """Whatever the first load ends in. A model that was never fetched is not found, and one
        whose fetch was cut off is found and cannot be read: what is said then is the business
        of the package and of the libraries that it loads."""
        for error in (FileNotFoundError("no snapshot of the model on this computer"),
                      RuntimeError("Unable to open file 'model.bin'"), ValueError("damaged"),
                      ImportError("a library of the model"), MemoryError()):
            with self.subTest(error=error):
                self.calls.clear()
                self.package(error, None)
                heard = engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
                self.assertEqual([piece["text"] for piece in heard], [" Good morning.", " Yes."])
                self.assertEqual(self.loads(), [("small", HERE), ("small", FORM)])

    def test_what_the_second_load_raises_is_what_is_raised(self):
        second = OSError("the publisher could not be reached")
        self.package(RuntimeError("Unable to open file 'model.bin'"), second)
        with self.assertRaises(OSError) as caught:
            engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
        self.assertIs(caught.exception, second)
        self.assertIsNone(second.__context__, "it is not said to come from the first one")
        self.assertEqual(self.loads(), [("small", HERE), ("small", FORM)])

    def test_a_load_that_is_interrupted_is_not_followed_by_another(self):
        self.package(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
        self.assertEqual(self.loads(), [("small", HERE)])

    def test_a_package_that_cannot_be_imported_is_said_and_no_model_is_loaded(self):
        (self.stand_ins.root / "faster_whisper.py").write_text(
            WHISPER.replace('note("imported")', 'note("imported")\nraise OSError("no library")'),
            encoding="utf-8")
        self.stand_ins.anew(None)
        with self.assertRaises(engines.EngineError) as caught:
            engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
        self.assertEqual(str(caught.exception), "The speech recognition is installed and could "
                                                "not be loaded: OSError: no library.")
        self.assertEqual(self.stand_ins.noted(), [["imported", "1"]], "it is imported once")

    def test_before_a_load_that_may_fetch_the_package_is_told_what_to_trust(self):
        """And not for a model that is here, which nobody is asked for."""
        def told():
            self.calls.append(("model", ("told",), {}))

        with mock.patch.object(engines.network, "for_models", told):
            self.package(None)
            engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
            self.assertEqual(self.loads(), [("small", HERE)])
            self.calls.clear()
            self.package(FileNotFoundError("no snapshot of the model on this computer"), None)
            engines.FasterWhisper({}).transcribe(self.stand_ins.sound)
        self.assertEqual(self.loads(), [("small", HERE), ("told", {}), ("small", FORM)])

    def test_a_model_that_is_a_directory_is_loaded_from_there(self):
        model = str(self.stand_ins.root / "a-model")
        self.package(None)
        engines.FasterWhisper({"model": model}).transcribe(self.stand_ins.sound)
        self.assertEqual(self.loads(), [(model, HERE)])


class ADirectoryWithTheNameOfTheModel(LoadsCase):
    """It lies in the place where the server was started. The package takes every name for a
    directory where one is there, and the model `small` would be read out of it."""

    PLACE = "/the hub/snapshots/1"

    def setUp(self):
        super().setUp()
        here = self.stand_ins.root / "here"
        here.mkdir()
        self.enterContext(contextlib.chdir(here))
        self.asked = []

    def package(self, *ends, is_here=True):
        """The stand-in as it is above, with the function that says where a fetched model is, which
        fetches it where it may."""
        super().package(*ends)

        def download_model(name, **more):
            self.asked.append((name, more))
            if not is_here and more.get("local_files_only"):
                raise FileNotFoundError("no snapshot of the model on this computer")
            return self.PLACE

        sys.modules["faster_whisper"].download_model = download_model

    def hears(self, model="small"):
        engine = engines.FasterWhisper({"model": model})
        self.assertEqual(len(engine.transcribe(self.stand_ins.sound)), 2)
        self.assertEqual(engine.model, model, "a transcript names the model and not its place")

    def test_the_package_is_given_the_place_of_the_fetched_model(self):
        os.mkdir("small")
        self.package(None)
        self.hears()
        self.assertEqual((self.asked, self.loads()),
                         ([("small", {"local_files_only": True})], [(self.PLACE, HERE)]))

    def test_a_model_that_is_not_here_is_fetched_as_without_it(self):
        os.mkdir("small")
        self.package(None, is_here=False)
        self.hears()
        self.assertEqual((self.asked, self.loads()), (
            [("small", {"local_files_only": True}), ("small", {})], [(self.PLACE, FORM)]))

    def test_one_that_holds_a_model_is_the_persons(self):
        os.mkdir("my-model")
        Path("my-model", "model.bin").touch()
        self.package(None)
        self.hears("my-model")
        self.assertEqual((self.asked, self.loads()), ([], [("my-model", HERE)]))

    def test_one_that_is_named_by_a_path_is_left_to_the_package(self):
        """What the package says of it then has the path that the person has written."""
        os.mkdir("small")
        path = os.path.join(os.curdir, "small")
        self.package(RuntimeError("no model.bin"), None)
        self.hears(path)
        self.assertEqual((self.asked, self.loads()), ([], [(path, HERE), (path, FORM)]))

    def test_a_file_of_that_name_is_nothing_to_the_package(self):
        Path("small").touch()
        self.package(None)
        self.hears()
        self.assertEqual((self.asked, self.loads()), ([], [("small", HERE)]))


if __name__ == "__main__":
    unittest.main()
