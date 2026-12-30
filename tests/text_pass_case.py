"""What the tests of the reading of the screens share (`jobos.server.text_pass`): two engines that
are registered as a package registers one, pictures that nobody recorded, a clock that moves when a
test wants it to, and a stand-in for the process that reads, which does what the test says."""

import contextlib
import importlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import archive, memory, text_engines, text_pass
from tests import care_records_case as care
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
OWN = Path("/proc/self/oom_score_adj")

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
                "ends_first": OWN.read_text().strip() if OWN.exists() else None,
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

PICTURES = '''"""A stand-in for ffmpeg: it writes what `get_out` asks for, two screens of ten
seconds each."""
import sys
from pathlib import Path

where = Path(sys.argv[-1]).parent
for number in range(1, 5):
    (where / f"{number:03}.jpg").write_bytes(
        b"\\xff\\xd8\\xff\\xc0\\x00\\x0b\\x08\\x04\\x38\\x07\\x80\\x01\\x01\\x11\\x00\\xff\\xd9")
(where / "small.gray").write_bytes(bytes(800) + bytes([90]) * 800)
(where / "times.txt").write_text(
    "".join(f"0, {at}, {at}, 1, 400, 0x0\\n" for at in range(0, 20000000, 5000000)))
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
    letter of `screens` is what one of them shows, and two letters differ in every dot. A capital
    one is the screen of the small one with a few letters more on it, which are ten dots."""
    copies = []
    for letter in screens:
        more = [255] * 10 if letter.isupper() else []
        copies.append(bytes([*more, *[10 * (ord(letter.lower()) - ord("a"))] * (400 - len(more))]))
    return [5000 * number for number in range(len(screens))], copies


def pictures(directory: Path, screens: str, moments: list[int] | None = None):
    """What `get_out` leaves in the directory for such a recording, and gives of it. `moments` are
    others than those of `shown`."""
    usual, copies = shown(screens)
    taken = usual if moments is None else moments
    return text_pass.Pictures(taken, copies, [
        jpeg(directory / f"{number:03}.jpg", 1920, 1080) for number in range(1, len(taken) + 1)])


def ffmpeg(directory: Path) -> str:
    """The stand-in `PICTURES` as a program in this directory, for the setting `ffmpeg`."""
    program = directory / "pictures.py"
    program.write_text(PICTURES, encoding="utf-8")
    if os.name == "posix":
        made = directory / "ffmpeg"
        made.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{program}" "$@"\n')
        made.chmod(0o755)
    else:
        made = directory / "ffmpeg.cmd"
        made.write_text(f'@"{sys.executable}" "{program}" %*\n')
    return str(made)


def remove_patiently(case: unittest.TestCase, directory: Path) -> None:
    """Have the temporary directory of another helper removed, when the test is over, as Windows
    allows it: for a moment after a process has ended Windows can refuse to remove what it had open.
    The helper's own removal comes later, has no patience, and finds nothing left to do."""
    def remove() -> None:
        with contextlib.suppress(FileNotFoundError):    # it can lie in one that went before it
            shutil.rmtree(directory)

    case.addCleanup(files.patiently, remove)


class Engines(unittest.TestCase):
    """A test with a stand-in for an installed package that brings an engine, with a disk that has
    room, and with a system that says nothing of the memory."""

    MODULES = {"stand_in_hooked": HOOKED, "stand_in_scripted": SCRIPTED}

    def setUp(self):
        super().setUp()
        self.packages = Packages(self)
        remove_patiently(self, self.packages.root)
        self.packages.add("jobos-text-stand-ins", entries={
            "hooked": "stand_in_hooked:Engine", "scripted": "stand_in_scripted:Engine"},
            modules=self.MODULES)
        self.hooked = importlib.import_module("stand_in_hooked")
        self.script()
        if not hasattr(self, "tmp"):        # a case that this is joined with can have one
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(files.patiently, tmp.cleanup)
            self.tmp = Path(tmp.name)
        # As on a system that does not tell what is free of the memory. A test of that writes it.
        told = mock.patch.object(memory, "INFO", self.tmp / "meminfo")
        told.start()
        self.addCleanup(told.stop)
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


class Process:
    """Stands in the place of the process that reads. It does nothing by itself: the test writes
    what the process would write, by the methods here, and says when it has ended."""

    def __init__(self, work: Path, task: dict, clock: Clock):
        self.work, self.task, self.clock = work, task, clock
        self.pid = 0
        self.returncode: int | None = None
        self.was_ended = False      # by the server, and not by itself

    def poll(self) -> int | None:
        return self.returncode

    def stage(self, stage: str, at: int | None = None) -> None:
        files.write_json(self.work / "stage.json",
                         {"stage": stage, "at": at, "since": self.clock.now})

    def rests(self, seconds: float) -> None:
        files.write_json(self.work / "stage.json",
                         {"stage": "rest", "until": self.clock.now + seconds})

    def reads(self, *read, chosen=((0, 0, 10000, 1), (10000, 10000, 20000, 1)),
              engine: str = "hooked 1.0") -> None:
        """What it has read so far: for each picture its moment and the word that stood on it, or
        None where it failed."""
        files.write_json(self.work / "read.json", {
            "engine": engine, "size": [1920, 1080], "chosen": chosen,
            "read": [[at, None if word is None else [line(word)]] for at, word in read]})

    def ends(self, status: int = 0) -> None:
        """It ends without a word on what became of it."""
        self.returncode = status

    def is_done(self, owes: float = 0.0, broken: str | None = None,
                failure: str | None = None) -> None:
        files.write_json(self.work / "outcome.json",
                         {"owes": owes, "broken": broken, "failure": failure})
        self.returncode = 0


class Records(Engines, care.Case):
    """The records and the archive of a server in a temporary place, and a computer that delivers
    picture recordings to it."""

    def setUp(self):
        super().setUp()
        self.texts = self.store.screen_text
        self.work = self.state / "screen-text"
        self.studio = self.paired("studio")

    def recorded(self, period: int = 0, client=None, ended: int | None = 299,
                 size: int = 100) -> str:
        """Have the server take the picture recording of a period, counted from `T0`. Its name.
        Another `size` has other bytes."""
        start = care.T0 + period * care.P
        return self.deliver(client or self.studio, start, None if ended is None else start + ended,
                            size=size)

    def read(self, name: str, client=None) -> dict | None:
        """What the records hold of the pictures of a recording: for each moment in thousandths the
        word on it, or what else its state is. None where they hold nothing of it."""
        kept = self.texts.recording((client or self.studio).id, name)
        return kept and {round((one["at"] - kept["start"]) * 1000):
                         one["lines"][0]["text"] if one["lines"] else one["state"]
                         for one in kept["pictures"]}

    def rows(self) -> list[tuple]:
        """The table of the words as the file has it."""
        return [tuple(row) for row in self.store._connection.execute(
            "SELECT * FROM screen_text ORDER BY client, name")]


class Reading(Records):
    """The pass of a server, a look at a time. `Process` stands in the place of each process that
    it starts."""

    def setUp(self):
        super().setUp()
        self.ticks = Clock()
        self.started: list[Process] = []
        for name, stands in (("start_child", self.start_child), ("end_child", self.end_child)):
            patch = mock.patch.object(text_pass, name, stands)
            patch.start()
            self.addCleanup(patch.stop)
        self.reading = self.server()

    def start_child(self, work: Path, task: dict) -> Process:
        self.assertEqual(list(work.iterdir()), [], "it is given an empty directory")
        files.write_json(work / "task.json", task)
        (work / "001.jpg").write_bytes(b"a picture")
        self.started.append(Process(work, task, self.ticks))
        return self.started[-1]

    def end_child(self, child: Process) -> None:
        if child.returncode is None:
            child.returncode, child.was_ended = -9, True

    def server(self, engine: str = "hooked", **options) -> text_pass.Pass:
        """The pass of a server that has just started, with these settings."""
        made = text_pass.Pass(self.store, self.archive, self.state, settings(engine, **options),
                              self.ticks)
        made.begin()
        return made

    def looks(self, count: int = 1) -> None:
        for _ in range(count):
            self.reading.look()
            self.ticks.now += text_pass.LOOK

    @property
    def child(self) -> Process:
        """The process that runs."""
        self.assertIsNotNone(self.reading.child, "no process runs")
        return self.started[-1]

    def begun(self) -> list[tuple[str, int]]:
        """Which recordings a process was started for, in the order of the starts, each with the
        go."""
        return [(Path(process.task["path"]).name, process.task["go"]) for process in self.started]


class Said(logging.Handler):
    """What the server's log says while a test runs, its lines with their levels."""

    def __init__(self, case: unittest.TestCase):
        super().__init__()
        self.lines: list[str] = []
        logger = logging.getLogger("jobos.server")
        level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(self)
        case.addCleanup(logger.setLevel, level)
        case.addCleanup(logger.removeHandler, self)

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {self.format(record)}")

    def of(self, words: str) -> list[str]:
        """The lines that have these words."""
        return [line for line in self.lines if words in line]
