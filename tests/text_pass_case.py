"""What the tests of the reading of the screens share (`jobos.server.text_pass`): two engines that
are registered as a package registers one, pictures that nobody recorded, and a clock that moves
when a test wants it to."""

import importlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import archive, text_engines, text_pass
from tests.test_text_engines_seam import Packages, jpeg

SCREEN = "hunter2-hunter2"
"""What stands on the screens of these tests and may be in no log and no sentence."""

ROOM = 10 ** 12
"""The bytes that are free on the disk of these tests, whatever that of the computer has."""

WAIT = 120
"""Seconds after which a process or a thread is given up that should have come to something. The
process runs at the lowest priority, so on a busy computer it can take long."""

HOOKED = '''"""A stand-in for the module of a package that reads pictures. The test says what it
does: it puts a function of its own into the place of `read`."""


def read(path):
    raise NotImplementedError


class Engine:
    model = "1.0"

    def __init__(self, settings):
        pass

    def missing(self):
        return None

    def read(self, path):
        return read(path)
'''

SCRIPTED = '''"""A stand-in for the module of a package that reads pictures, in another process.

It adds a line to the file `read` beside itself for each picture. The file `script` there says
what it does with which one, by the number in the picture's name or by `probe`, and in `says` what
stands on every picture that nothing goes wrong with.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from jobos.server import archive, text_engines

here = Path(__file__).parent

if os.path.basename(sys.argv[0]) == "text_pass.py":
    # Only in the process that reads. How much room this computer has is no matter of a test.
    archive.free_room = lambda directory: 10 ** 12


def script():
    return json.loads((here / "script").read_text(encoding="utf-8"))


class Engine:
    model = "1.0"

    def __init__(self, settings):
        pass

    def missing(self):
        return script().get("missing")

    def read(self, path):
        probe = path.name == text_engines.PROBE
        what = script().get("probe" if probe else path.stem)
        note = {"name": path.name, "pid": os.getpid(),
                "nice": os.nice(0) if hasattr(os, "nice") else None,
                "variables": {name: os.environ.get(name) for name in text_engines.environment()}}
        said = script()["says"]
        print(said)
        print(said, file=sys.stderr, flush=True)
        if what == "hangs":
            # As a recognizer that is a script: the work is done by a program that it starts.
            note["child"] = subprocess.Popen([sys.executable, "-c",
                                              "import time; time.sleep(600)", str(here)]).pid
        with open(here / "read", "a", encoding="utf-8") as notes:
            notes.write(json.dumps(note) + "\\n")
        if what == "raises":
            raise ValueError(f"cannot read {said!r}")
        if what == "ends":
            os._exit(9)
        if what == "hangs":
            time.sleep(600)
        text = "market window" if probe else f"{said} {path.stem}"
        return [{"text": text, "left": 10, "top": 10, "width": 90, "height": 20}]
'''


class Clock:
    """A clock that stands still until somebody sleeps by it or a test moves it."""

    def __init__(self, now: float = 5000.0):
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def line(text: str, left: int = 10, top: int = 10, width: int = 90, height: int = 20) -> dict:
    return {"text": text, "left": left, "top": top, "width": width, "height": height}


def shown(screens: str) -> tuple[list[int], list[bytes]]:
    """The moments and the small copies of a recording with a key frame every five seconds. Each
    letter of `screens` is what one of them shows, and two letters differ in every dot."""
    return ([5000 * number for number in range(len(screens))],
            [bytes([10 * (ord(letter) - ord("a"))]) * 400 for letter in screens])


def pictures(directory: Path, screens: str, moments: list[int] | None = None):
    """What `get_out` leaves in the directory for such a recording, and gives of it. `moments` are
    others than those of `shown`."""
    usual, copies = shown(screens)
    taken = usual if moments is None else moments
    return text_pass.Pictures(taken, copies, [
        jpeg(directory / f"{number:03}.jpg", 1920, 1080) for number in range(1, len(taken) + 1)])


class Engines(unittest.TestCase):
    """A test with a stand-in for an installed package that brings an engine, and with a disk that
    has room."""

    MODULES = {"stand_in_hooked": HOOKED, "stand_in_scripted": SCRIPTED}

    def setUp(self):
        self.packages = Packages(self)
        self.packages.add("jobos-text-stand-ins", entries={
            "hooked": "stand_in_hooked:Engine", "scripted": "stand_in_scripted:Engine"},
            modules=self.MODULES)
        self.hooked = importlib.import_module("stand_in_hooked")
        self.script()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        room = mock.patch.object(archive, "free_room", return_value=ROOM)
        self.free_room = room.start()
        self.addCleanup(room.stop)
        self.addCleanup(self.sweep)

    def script(self, says: str = SCREEN, **what: str) -> None:
        """What the engine `scripted` does: with the picture of a number, as `_003="raises"`, with
        the `probe`, or when it is asked what is `missing`."""
        (self.packages.root / "script").write_text(json.dumps(
            {"says": says} | {name.lstrip("_"): value for name, value in what.items()}),
            encoding="utf-8")

    def notes(self) -> list[dict]:
        """What the engine `scripted` noted of each picture that it was given."""
        return [json.loads(line) for line in self.packages.notes("read")]

    def noted(self, name: str, child=None) -> dict:
        """The note of the picture with this name, once it is there."""
        deadline = time.monotonic() + WAIT
        while True:
            over = child is not None and child.poll() is not None
            found = [note for note in self.notes() if note["name"] == name]
            if found:
                return found[-1]
            self.assertFalse(over, f"the child ended and did not come to {name}")
            self.assertLess(time.monotonic(), deadline, f"no child came to {name}")
            time.sleep(0.02)

    def sweep(self) -> None:
        """End what a stand-in started and the code under test did not end. Only a process whose
        command names this test's own directory is ended."""
        for pid in {note["child"] for note in self.notes() if "child" in note}:
            if os.name != "posix":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
                continue
            seen = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True,
                                  text=True).stdout
            if str(self.packages.root) in seen:
                os.kill(pid, signal.SIGKILL)

    def gone(self, pid: int) -> bool:
        """Whether a process ends within a moment. Windows does not say it."""
        if os.name != "posix":
            return True
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.02)
        return False


def settings(engine: str = "hooked", **more) -> dict:
    return {"screen_text": {"engine": engine, **more}}


KNOWN = [line(" ".join(sorted(text_engines.KNOWN)[:2]))]
"""Two of the words in the picture that JobOS tries an engine with."""
