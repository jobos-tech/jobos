"""`jobos words`: whether the words on the screens and those said in calls are read, and the one
command that brings what reads them.

JobOS brings no recognizer (`jobos.server.text_engines` and `jobos.server.engines`). Each needs
Python packages beside JobOS, and the one for calls a model as well. `jobos words install` has uv
install them as the line does that JobOS names for a person (`engines.uv_words`), so that everything
stays that is beside JobOS already.

A computer on which something goes wrong keeps the JobOS that it had, and goes on recording. So the
work has two steps (`Install`):

- `fetch` has uv lay the packages out in a directory of their own, and tries each recognizer out of
  that directory in a process of its own. The one for the screens reads a picture whose words are
  known. The one for calls fetches its model and hears a second of silence. All of this takes
  minutes, touches nothing of JobOS, and can be broken off at any moment.
- `place` has uv put the packages beside JobOS. uv has them in its cache by then, so that takes a
  moment and needs no network, and a Ctrl-C waits for its end. What was not found to work in the
  first step is left out.

A server that runs finds the packages by itself within half a minute. Windows replaces nothing that
runs, so there the second step is taken in the window of `jobos update`, and what runs is ended for
that moment (`jobos.update.beside`).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Iterator, NamedTuple

import jobos
from jobos import about, app_control, autostart, files, network, paths, programs
from jobos.client import pairing
from jobos.server import clock, engines, live_hearing, memory, run, text_engines
from jobos.server.store import Store, StoreError

KINDS = ("screens", "calls")
"""What is read, in the words of the command."""

PACKAGES = {"screens": text_engines.PACKAGES, "calls": (engines.PACKAGE,)}

MEGABYTES = {
    ("linux", False): {"screens": (160, 400), "calls": (130, 390), "both": (240, 640)},
    ("linux", True): {"screens": (130, 300), "calls": (90, 240), "both": (170, 410)},
    ("darwin", False): {"screens": (150, 440), "calls": (100, 340), "both": (200, 600)},
    ("darwin", True): {"screens": (130, 330), "calls": (80, 240), "both": (170, 430)},
    ("win32", False): {"screens": (130, 300), "calls": (110, 300), "both": (200, 490)},
    ("win32", True): {"calls": (70, 180)}}
"""What uv fetches of the packages and what they take on the disk, in millions of bytes, by the
system and by whether its processor is an ARM one. Measured with uv 0.14 in December 2026, for each
of the six with a cache that was empty. One package that the screens need is not built for Windows
on ARM."""

MODELS = {engines.MODEL: 490, live_hearing.LIVE_MODEL: 150}
"""What a model of the recognizer for calls takes, fetched and on the disk, in millions of bytes.
The second one hears a call while it goes on, and the server fetches it where a job has a bot
(`jobos.server.live_model`)."""

KEEP_FREE = 5000
"""How many millions of bytes stay free beside what is fetched. The recordings need the disk too,
and a full one costs them."""

LOCK = "words.lock"
"""The file in the state directory that an install holds a lock on. The system gives the lock up
however the install ends, so that what a killed one left can be told from what another one uses."""

END_SECONDS = 10
"""How long a process that was told to end has for it."""

NO_WINDOW = 0x08000000
"""CREATE_NO_WINDOW: a program of the console gets no window where this command has none."""

_WINDOWS = os.name == "nt"


# -- how both stand --------------------------------------------------------------------------

class Stand(NamedTuple):
    """How the words of one kind stand on this computer."""

    kind: str

    says: str
    """In the sentences of the server's own state, without what brings a recognizer."""

    there: bool
    """Whether they are read, or are not to be: a person has turned the reading off."""

    ours: bool
    """Whether the settings ask for the recognizer that `jobos words install` brings."""

    was: bool
    """Whether the server's records have words of this kind."""


def elsewhere(dirs: paths.Dirs) -> str | None:
    """The address of the server that this computer sends its recordings to, where that is another
    computer and no server keeps its records here. The words are read there then."""
    known = pairing.load(dirs)
    if (known is None or run.reaches_only_this_computer(known.server)
            or run.store_path(dirs).exists()):
        return None
    return known.server


def _noted(dirs: paths.Dirs) -> tuple[dict | None, str | None, dict[str, bool]]:
    """What the server's records say of the reading of the screens (`text_engines.standing`), what
    the sound of calls waits for (`hearing.Heard.held`), and of each kind whether they have words
    of it. None, and no words, where there are no records or a newer JobOS wrote them."""
    nothing = None, None, dict.fromkeys(KINDS, False)
    path = run.store_path(dirs)
    if not path.exists():
        return nothing
    try:
        store = Store(path)
    except StoreError:
        return nothing
    try:
        return (store.screen_text.state(), store.heard.held(),
                {"screens": store.screen_text.has_words(), "calls": store.heard.has_words()})
    finally:
        store.close()


def stands(settings: dict, dirs: paths.Dirs) -> list[Stand]:
    """How both kinds stand."""
    screens, calls = text_engines._asked(settings), engines._chosen(settings)[0]
    state, held, was = _noted(dirs)
    says = {"screens": text_engines.standing(settings, state, clock.by_zone("", None), way=False),
            "calls": engines.standing(settings, way=False, held=held)}
    there = {"screens": screens == text_engines.OFF or text_engines.choose(settings)[0] is not None,
             "calls": calls == engines.OFF or engines.choose(settings)[0] is not None}
    ours = {"screens": screens == text_engines.Rapidocr.name, "calls": calls == engines.PACKAGE}
    return [Stand(kind, says[kind], there[kind], ours[kind], was[kind]) for kind in KINDS]


def lost(dirs: paths.Dirs) -> list[str]:
    """What an update says of words that this computer read before and reads no more: how they
    stand, and what brings them back. uv removes what was beside JobOS at an install that does not
    name it, and the server goes on without a word. Nothing is said of what a person has turned
    off."""
    from jobos.server import text_search        # which brings much along that no install needs

    settings = run.settings(dirs)
    found = [stand for stand in stands(settings, dirs) if stand.was and not stand.there]
    if not found:
        return []
    days = text_search.back_days(settings)
    back = (", of the screens the last " + ("day" if days == 1 else f"{days} days")
            if any(stand.kind == "screens" for stand in found) else "")
    ours = tuple(stand.kind for stand in found if stand.ours)
    return [*(stand.says for stand in found),
            "Such words were read here before. An install over JobOS, unlike an update, leaves out "
            "what was installed beside it. What is recorded until they are read again is read "
            f"afterward{back}.", *([way(plan(settings, ours, found))] if ours else [])]


# -- what is to be installed, and what that takes --------------------------------------------

def _hub() -> Path:
    """The directory in which the package that fetches the models keeps them, as it finds it."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    home = os.environ.get("HF_HOME") or os.path.join(base, "huggingface")
    return Path(os.path.expanduser(os.environ.get("HF_HUB_CACHE") or os.path.join(home, "hub")))


def _model_folder(name: str) -> Path:
    """Where a model of the recognizer for calls is kept once it is fetched."""
    whose = name if "/" in name else f"Systran/faster-whisper-{name}"
    return _hub() / f"models--{whose.replace('/', '--')}"


def _has_model(name: str) -> bool:
    """Whether a model is on this computer: fetched whole, or a directory that the settings
    name."""
    return (os.path.isdir(name) and not engines.is_only_a_name(name)
            or any((_model_folder(name) / "snapshots").glob("*/model.bin")))


def half_fetched(name: str) -> set[Path]:
    """The files of a model that have not arrived whole. A fetch that was cut off leaves one, and
    the next begins another."""
    return set((_model_folder(name) / "blobs").glob("*.incomplete"))


def _uv_cache() -> Path:
    """The directory of uv's cache, as uv finds it."""
    if os.environ.get("UV_CACHE_DIR"):
        return Path(os.environ["UV_CACHE_DIR"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home(), "uv", "cache")
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "uv")


class Plan(NamedTuple):
    """What `jobos words install` does."""

    kinds: tuple[str, ...]
    """The kinds whose recognizers are tried at the end."""

    lacks: tuple[str, ...]
    """Those of them whose packages have to be installed."""

    anew: str | None
    """A package that is there and damaged, which is installed again."""

    model: str | None
    """The model that has to be fetched."""

    @property
    def packages(self) -> list[str]:
        return [package for kind in self.lacks for package in PACKAGES[kind]]

    def megabytes(self) -> tuple[int, int]:
        """What is fetched, and what lies on the disk afterward."""
        system = "linux" if sys.platform not in ("darwin", "win32") else sys.platform
        table = MEGABYTES[system, sysconfig.get_platform().endswith(("arm64", "aarch64"))]
        which = "both" if len(self.lacks) == 2 else self.lacks[0] if self.lacks else None
        fetched, taken = table.get(which) or MEGABYTES["linux", False].get(which) or (0, 0)
        model = MODELS.get(self.model, 0) if self.model else 0
        return fetched + model, taken + model


def plan(settings: dict, kinds: tuple[str, ...], found: list[Stand]) -> Plan:
    """What has to be done for the recognizers of these kinds. A package that can be imported and
    is not in uv's receipt was left by an install that broke off, so it is installed like one that
    is missing."""
    wanted = tuple(kind for kind in kinds if next(one for one in found if one.kind == kind).ours)
    beside = engines._beside()
    whole = {"screens": engines._importable("rapidocr") and engines._importable("onnxruntime"),
             "calls": engines._importable("faster_whisper")}
    lacks = [kind for kind in wanted if not whole[kind] or beside is not None and not all(
        package.partition("==")[0] in beside for package in PACKAGES[kind])]
    anew = None
    if "screens" in wanted and whole["screens"] and not text_engines.Rapidocr({})._whole():
        anew = text_engines.Rapidocr.name
        lacks = [kind for kind in KINDS if kind in lacks or kind == "screens"]
    model = engines.FasterWhisper(engines.options(settings)).model if "calls" in wanted else None
    return Plan(wanted, tuple(lacks), anew, None if model and _has_model(model) else model)


def size(megabytes: int) -> str:
    return f"{megabytes / 1000:.1f} GB" if megabytes >= 1000 else f"{megabytes} MB"


def amounts(plan: Plan) -> str:
    """What the install takes, as a sentence, and on a computer with little memory what that means
    (`comes_late`)."""
    fetched, taken = plan.megabytes()
    unknown = plan.model is not None and plan.model not in MODELS
    said = f"About {size(fetched)} are fetched for it, and {size(taken)} of the disk are taken"
    said += (f", and with it the model {plan.model} that the settings name, whose size "
             "JobOS does not know." if unknown else ".")
    return " ".join(filter(None, [said, comes_late(plan.kinds)]))


NEEDS = {"screens": text_engines.NEEDS["rapidocr"], "calls": engines.NEED}
"""How many bytes of memory have to be free before a recognizer that is installed here begins."""


def comes_late(kinds: tuple[str, ...]) -> str | None:
    """What it means for the words of these kinds that this computer has little memory and no swap,
    in one sentence for the person who is about to have them read. None on every other computer."""
    total = memory.little()
    if total is None:
        return None
    need = max(NEEDS[kind] for kind in kinds)
    return (f"This computer has {size(total // 1_000_000)} of memory and no swap, so the words are "
            f"read only while {need / memory.GIGABYTE:.1f} GB of it are free: beside a browser "
            "with many pages that can be hours later, and no recording is lost by it.")


def _free(place: Path) -> int | None:
    """How many millions of bytes are free where `place` is or will be."""
    for one in (place, *place.parents):
        try:
            return shutil.disk_usage(one).free // 1_000_000
        except OSError:
            continue
    return None


def too_little_room(plan: Plan, dirs: paths.Dirs) -> str | None:
    """That a disk has too little room for the install and for the recordings after it. None where
    each of the disks that it writes to has it."""
    fetched = plan.megabytes()[0]
    if not fetched:
        return None
    places = [_uv_cache(), Path(sys.prefix), dirs.state] + ([_hub()] if plan.model else [])
    free = {place: _free(place) for place in places}
    least = min(free, key=lambda place: float("inf") if free[place] is None else free[place])
    if free[least] is None or free[least] >= fetched + KEEP_FREE:
        return None
    return (f"There is too little room for it: {size(free[least])} are free on the disk of "
            f"{least}. About {size(fetched)} would be fetched, and {size(KEEP_FREE)} are to stay "
            "free for the recordings. Nothing was fetched.")


def not_now(plan: Plan, dirs: paths.Dirs, asks: bool) -> str | None:
    """Why nothing is fetched on this computer at the moment, and what to do about it. None where
    nothing is in the way. On Windows that is said before the minutes that the fetching takes. A
    runtime that is missing there is not in the way where somebody can be asked about it (`asks`)
    and winget can bring it (`bring_runtime`).

    Another install that is at work goes before the rest: its programs run from the directory of
    JobOS too, and it takes the room that this one would need."""
    from jobos import update
    from jobos.client.recorder import supervisor

    if supervisor.claimed(dirs.state, LOCK):
        return AT_IT
    why = too_little_room(plan, dirs)
    if why is not None or not plan.lacks:
        return why
    if not engines.has_runtime() and not (asks and _winget()):
        return no_runtime()
    return update.hindered_beside(dirs)


def no_runtime() -> str:
    """What is said where this Windows lacks Microsoft's runtime and the person has to install
    it."""
    return ("What reads the words needs Microsoft's Visual C++ runtime, and this Windows does not "
            f"have it. Nothing was fetched. {engines.brings_runtime()} installs it, and Windows "
            "asks for your consent then. After that, `jobos words install` brings the rest.")


RUNTIME_QUESTION = (
    "What reads the words needs the Visual C++ runtime, a part of Microsoft's that many programs "
    "use, and this Windows does not have it: without it JobOS records, and no words are read. "
    "Shall winget, the installer of Windows, get it from Microsoft and install it for the whole "
    "computer? winget can have a question of its own first, and then Windows asks for your "
    "consent.")
RUNTIME_CHOICES = ["Yes, install Microsoft's Visual C++ runtime.", "No."]


def bring_runtime(terminal) -> str | None:
    """Where this Windows lacks Microsoft's runtime, ask whether winget shall install it, and have
    winget do so after a yes. A Windows without winget does not come this far (`not_now`). It is a
    question of its own, because this is installed for the whole computer and not for JobOS alone.
    Enter is a yes all the same: whoever is asked has just chosen the words, and has none without
    it. Nothing is installed by an Enter alone, because Windows asks for consent, and winget can ask
    something before that. winget keeps the terminal: what it asks, the person reads and answers.
    Returns what is said where the runtime is not there after that, and None where it is."""
    if not engines.has_runtime() and terminal.choose(RUNTIME_QUESTION, RUNTIME_CHOICES) == 0:
        with contextlib.suppress(OSError):      # it cannot be started
            subprocess.run([*_winget(), *engines.FasterWhisper.RUNTIME.split()[1:]])
    return None if engines.has_runtime() else no_runtime()


def _winget() -> list[str] | None:
    """How winget is started, or None where there is none."""
    found = programs.find("winget")
    return [found] if found else None


# -- the two steps ---------------------------------------------------------------------------

class _Stopped(Exception):
    """The work was told to end."""


def _alone() -> dict:
    """How a program is started so that a Ctrl-C in the terminal does not reach it: in a session of
    its own, and on Windows in a process group of its own."""
    if _WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW}
    return {"start_new_session": True}


def _end(child: subprocess.Popen) -> None:
    """End a program that `_alone` started, with what it started itself."""
    if child.poll() is None:
        with contextlib.suppress(OSError):
            if _WINDOWS:
                subprocess.run([programs.of_windows("taskkill"), "/PID", str(child.pid), "/T",
                                "/F"], stdin=subprocess.DEVNULL, capture_output=True)
            else:
                os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(END_SECONDS)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                child.kill() if _WINDOWS else os.killpg(child.pid, signal.SIGKILL)
            child.wait()


class Install:
    """The work of `jobos words install`. `fetch` can run in a thread beside something else, and
    `progress` says how far it is at any moment. What goes wrong is in `failures`, a sentence for
    each kind that cannot be used."""

    def __init__(self, dirs: paths.Dirs, settings: dict, plan: Plan, uv: list[str]) -> None:
        self.dirs, self.settings, self.plan, self.uv = dirs, settings, plan, uv
        self.log = dirs.state / "words.log"
        self.failures: dict[str, str] = {}
        self.stopped = False
        self.beside: list[str] = []
        """The kinds whose packages were put beside JobOS."""
        self.done = threading.Event()
        self.step = ""
        """What is done now: `packages`, one of the kinds, `beside`, or nothing."""
        self.steps: list[str] = []
        """What has been begun, each as a row for a person."""
        self.total = plan.megabytes()[0]
        self._packages = self.total - MODELS.get(plan.model or "", 0)
        self._sizes: dict[str, float] = {}
        self._arrived = self._model = 0.0
        self._child: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.aside: Path | None = None

    # What is said of it.

    def progress(self) -> str:
        """How far the work is, in one short row: at most 34 characters, so that it stands behind
        the wait of the setup in a terminal of 80 columns."""
        if self.step == "packages" or self.step == "calls" and self._model and not self.beside:
            have = min(self._arrived, self._packages) + self._model
            if self.plan.model in (None, *MODELS):
                return f"Words: fetched {min(have, self.total):.0f} of {self.total} MB."
            return f"Words: {have:.0f} MB fetched."
        if self.step in KINDS:
            return "Words: trying what reads them."
        if self.step == "beside":
            return "Words: putting them beside JobOS."
        return ""

    def _at(self, step: str) -> None:
        """Note that this is done from now on."""
        self.step = step
        fetches = "Fetching the model for calls and trying" if self.plan.model else "Trying"
        row = ("Trying what was put beside JobOS ..." if self.beside and step in KINDS else
               {"packages": "Fetching the packages ...",
                "screens": "Trying the recognizer for the screens on a picture ...",
                "calls": f"{fetches} the recognizer for calls on a second of silence ...",
                "beside": "Putting beside JobOS what works ..."}.get(step))
        if row and row not in self.steps:
            self.steps.append(row)

    # The first step.

    def begin(self, places: bool) -> None:
        """Take the first step in a thread, and the second as well where `places` says so. Only one
        install at a time does that."""
        from jobos.client.recorder import supervisor

        def work() -> None:
            try:
                with supervisor.claim(self.dirs.state, LOCK):
                    try:
                        self.fetch()
                        if places and not self.stopped:
                            self.place()
                    finally:
                        self._sweep()
            except supervisor.AlreadyRunning:
                self.failures = dict.fromkeys(self.plan.kinds, AT_IT)
            except Exception as error:
                why = _refusal(error) if isinstance(error, OSError) else engines._said(error)
                self.failures = {**dict.fromkeys(self.plan.kinds, why), **self.failures}
            finally:
                self.done.set()

        self._thread = threading.Thread(target=work, name="words", daemon=True)
        self._thread.start()

    def fetch(self) -> None:
        """Lay the packages out aside and try each recognizer there. Nothing of JobOS changes."""
        try:
            self.log.write_bytes(b"")
            if self.plan.lacks:
                self.aside = Path(tempfile.mkdtemp(prefix="words-", dir=self.dirs.state))
                self._at("packages")
                said = self._lay_out()
                if said:
                    self.failures = dict.fromkeys(self.plan.lacks, said)
            for kind in self.plan.kinds:
                if kind in self.failures:
                    continue
                self._at(kind)
                aside = self.aside if kind in self.plan.lacks else None
                if said := self._try(kind, aside):
                    self.failures[kind] = said
        except _Stopped:
            self.stopped = True
        except OSError as error:
            self.failures = dict.fromkeys(self.plan.kinds, _refusal(error))
        finally:
            self.step = ""

    def stop(self) -> None:
        """End the first step and wait until nothing of it runs. The second is not cut off: it takes
        a moment, and what uv has begun beside JobOS is better whole."""
        with self._lock:
            self.stopped = True
            child = self._child
        if child is not None:
            _end(child)
        if self._thread is not None:
            self._thread.join()

    def _sweep(self) -> None:
        """Remove the directory of this install, and that of one that was killed. While this one
        holds the lock there is no other. Eight characters are what `tempfile` puts behind the
        prefix, and a directory with another name is not one of these."""
        for left in self.dirs.state.glob("words-????????"):
            shutil.rmtree(left, ignore_errors=True)

    def _run(self, words: list[str], line: Callable[[str], None], environment: dict | None = None,
             given: str | None = None, ends: bool = True) -> int:
        """Run a program, hand `line` each row that it writes, and return its status. uv writes what
        it says on its standard error, and all of that goes into the log. With `given` on its input
        it is a trial, whose standard output is for this process alone. Where `ends` is False, it
        comes to its own end whatever happens here."""
        trial = given is not None
        with open(self.log, "ab") as log:
            with self._lock:
                if self.stopped and ends:
                    raise _Stopped
                child = subprocess.Popen(
                    words, stdin=subprocess.PIPE if trial else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=log if trial else subprocess.STDOUT,
                    cwd=self.dirs.state,
                    env=environment or {**os.environ, **network.for_uv(), **about.tool_places()},
                    **_alone(), **({} if trial else programs.of_the_person()))
                self._child = child if ends else None
            with child.stdout:
                if trial:
                    with contextlib.suppress(OSError), child.stdin:     # its status says why
                        child.stdin.write(given.encode("utf-8"))
                for row in child.stdout:
                    if not trial:
                        log.write(row)
                        log.flush()
                    line(row.decode("utf-8", "replace").rstrip())
            status = child.wait()
        with self._lock:
            self._child = None
            if self.stopped and ends:
                raise _Stopped
        return status

    def _of_uv(self, row: str) -> None:
        """Take from a row of uv's output what has arrived. uv names each larger package once with
        its size when it begins to fetch it, and once more when it is there."""
        words = row.split()
        if len(words) == 3 and words[0] == "Downloading":
            amount, unit = words[2].strip("()")[:-3], words[2].strip("()")[-3:]
            with contextlib.suppress(ValueError):
                self._sizes[words[1]] = float(amount) * {"KiB": 0.001024, "MiB": 1.048576,
                                                         "GiB": 1073.741824}.get(unit, 0)
        elif len(words) == 2 and words[0] == "Downloaded":
            self._arrived += self._sizes.get(words[1], 0)

    def _lay_out(self) -> str | None:
        """Have uv fetch the packages and lay them out aside. Returns why that failed."""
        rows: list[str] = []

        def line(row: str) -> None:
            rows.append(row)
            self._of_uv(row)

        status = self._run([*self.uv, "pip", "install", *app_control.of_age(), "--target",
                            str(self.aside), "--python", autostart._python(), *self.plan.packages],
                           line)
        self._arrived = self._packages
        return None if status == 0 else f"uv did not fetch the packages. {_said(rows)}"

    def _try(self, kind: str, aside: Path | None) -> str | None:
        """Have the recognizer of `kind` show in a process of its own that it works, out of the
        directory `aside` or, without one, as it is installed. Returns why it does not."""
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                       "HF_HUB_VERBOSITY": "error", "HF_HUB_DISABLE_PROGRESS_BARS": "1"}
        if kind == "screens":
            environment |= text_engines.environment()
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
            str(aside) if aside else None, str(Path(jobos.__file__).resolve().parent.parent),
            environment.get("PYTHONPATH")]))
        answer: dict = {}

        def line(row: str) -> None:
            with contextlib.suppress(ValueError):
                said = json.loads(row)
                if isinstance(said, dict):
                    self._model = said.get("fetched", self._model)
                    answer.update(said)

        before = self._half_fetched()
        try:
            status = self._run([autostart._python(), "-P", "-m", "jobos.words", kind], line,
                               environment, json.dumps(self.settings))
        finally:
            # Of a file that did not arrive whole nothing is used again.
            for file in self._half_fetched() - before:
                with contextlib.suppress(OSError):
                    file.unlink()
        if "failed" in answer:
            said = answer["failed"]
            # The engines speak of a package that is installed, and out of `aside` none is yet.
            return re.sub(" is installed,? and (?=could|reads)", " ", said, count=1) \
                if said and aside else said
        if memory.was_ended(status):
            return ("The memory of this computer ran out while the recognizer was tried. With "
                    "fewer programs open there is more of it.")
        if status < 0:
            what = f"was ended by the signal {signal.Signals(-status).name}"
        else:
            what = f"ended with the status {status}"
        return f"The process that tried the recognizer {what}. What it said last is in {self.log}."

    def _half_fetched(self) -> set[Path]:
        return half_fetched(self.plan.model) if self.plan.model else set()

    # The second step.

    def ready(self) -> list[str]:
        """The kinds whose packages are still to be put beside JobOS, and work."""
        return [kind for kind in self.plan.lacks
                if kind not in self.failures and kind not in self.beside]

    def asks(self, kinds: list[str]) -> list[str]:
        """What uv is asked to put the packages of these kinds beside JobOS: the line that a person
        is told, with the Python that JobOS's environment was made from in the place of the number
        of its version. By the number uv takes another one where it has fetched one since, and on
        Windows it does not know its own again. Then it removes the environment and makes a new one,
        below a JobOS that runs, and an install that breaks off there leaves no JobOS at all."""
        return engines.on_this_python(engines.uv_words(
            *(package for kind in kinds for package in PACKAGES[kind]),
            anew=self.plan.anew if "screens" in kinds else None))

    def place(self) -> None:
        """Put the packages of each recognizer that works beside JobOS, and try them there."""
        kinds = self.ready()
        if kinds:
            self._at("beside")
            words = self.asks(kinds)
            rows: list[str] = []
            # Out of the cache first, where the packages are since the first step. uv asks the
            # network only where that fails, as after a clean of the cache. It is not cut off: one
            # that is ended halfway leaves half a package beside JobOS.
            for more in (["--offline"], []):
                rows.clear()
                status = self._run([*self.uv, *words[:2], *more, *words[2:]], rows.append,
                                   ends=False)
                if status == 0:
                    break
            else:
                self.failures.update(dict.fromkeys(
                    kinds, f"uv did not put the packages beside JobOS. {_said(rows)}"))
                self.step = ""
                return
            self.beside = kinds
        for kind in self.beside:
            self._at(kind)
            try:
                if said := self._try(kind, None):
                    self.failures[kind] = said
            except (_Stopped, OSError):
                break
        self.step = ""


def _refusal(error: OSError) -> str:
    """What the system refused, as a sentence. A full disk is called that, whatever file it was."""
    from jobos.update import _refused

    return f"{str(_refused(error)).rstrip('.')}."


def _said(rows: list[str]) -> str:
    """What uv said last of what kept it, in one sentence of its own words: from the last row that
    begins with `error`, or the last rows of all."""
    begins = max((place for place, row in enumerate(rows) if row.startswith("error")),
                 default=max(0, len(rows) - 3))
    said = " ".join(row.strip() for row in rows[begins:begins + 8] if row.strip())
    return f"uv said: {said}" if said else "uv said nothing of why."


# -- the command -----------------------------------------------------------------------------

def add_parser(commands: argparse._SubParsersAction) -> None:
    words = commands.add_parser(
        "words", help="say whether the words on the screens and in calls are read, and install "
                      "what reads them",
        description="Without a word behind it, says whether the words on the recorded screens are "
                    "read and whether what is said in calls is written down. Its status is 0 where "
                    "nothing is missing for either.")
    words.set_defaults(run=_command, what=None)
    more = words.add_subparsers(dest="words", metavar="install")
    brings = more.add_parser(
        "install", help="fetch what reads them, try it, and put it beside JobOS",
        description="Fetches the packages and the model with which the words are read on this "
                    "computer, tries them, and has uv put them beside JobOS and beside everything "
                    "that is there already. Where that fails, JobOS stays as it is.")
    brings.add_argument("what", nargs="?", choices=KINDS,
                        help="only the words on the screens, or only what is said in calls")
    # What the window on Windows runs at its end, where the packages have to be there. The second
    # is for a setup that had opened the server's page.
    brings.add_argument("--placed", action="store_true", help=argparse.SUPPRESS)
    brings.add_argument("--page-again", action="store_true", help=argparse.SUPPRESS)


def _command(args: argparse.Namespace) -> int:
    from jobos.setup import Terminal        # which asks about the words itself
    from jobos.update import _ends_as_by_ctrl_c

    dirs, terminal = paths.dirs(), Terminal()
    server = elsewhere(dirs)
    if server is not None:
        print(f"jobos: this computer sends its recordings to the JobOS server at {server}, and the "
              "words in them are read there: run `jobos words` on that computer.", file=sys.stderr)
        return 1
    settings = run.command_settings(dirs)
    if args.words is None:
        return show(dirs, settings, terminal)
    with _ends_as_by_ctrl_c():
        status = install(paths.prepare(dirs), settings, (args.what,) if args.what else KINDS,
                         terminal, args.placed)
        if args.page_again and status == 0:
            _open_page_again(dirs, terminal)
        return status


def show(dirs: paths.Dirs, settings: dict, terminal) -> int:
    """`jobos words`: say how both stand, and what brings the one that is missing."""
    found = stands(settings, dirs)
    for stand in found:
        terminal.say(stand.says)
    lacks = tuple(stand.kind for stand in found if stand.ours and not stand.there)
    if lacks:
        terminal.say(way(plan(settings, lacks, found)))
    return 0 if all(stand.there for stand in found) else 1


def way(plan: Plan) -> str:
    """How a person has what is missing: with the command and what it takes, or with the line that
    installs it and why the command does not run it."""
    why = engines.hindrance()
    if why is not None:
        return f"{why} {_line(plan)}"
    both = len(plan.lacks) == 2
    return (f"`jobos words install{'' if both else ' ' + plan.lacks[0]}` brings "
            f"{'both' if both else 'it'}. {amounts(plan)} {ALONE}")


ALONE = "They are read on this computer alone, and nothing of your recordings leaves it."


def _line(plan: Plan) -> str:
    """The line with which a person installs it by hand, and what they have to know before."""
    return engines.with_line("This line installs what is missing:",
                             engines.line_for(*plan.packages, anew=plan.anew))


def install(dirs: paths.Dirs, settings: dict, kinds: tuple[str, ...], terminal,
            placed: bool = False) -> int:
    """`jobos words install`: fetch, try and place what is missing of these kinds, and try what is
    there. Returns the status of the command. With `placed` uv has put it beside JobOS already, and
    nothing more is fetched."""
    found = stands(settings, dirs)
    for stand in found:
        if stand.kind in kinds and not stand.ours:
            terminal.say(stand.says)        # read with something else, or left unread
    wanted = plan(settings, kinds, found)
    if not wanted.kinds:
        return 0 if all(stand.there for stand in found if stand.kind in kinds) else 1
    uv = None
    if wanted.lacks:
        why, uv = not_here()
        if why is None and placed:
            why = "uv has ended well, and what reads the words is not beside JobOS."
        if why is not None:
            print(f"jobos: {why} So nothing was installed. {_line(wanted)}", file=sys.stderr)
            return 1
    why = not_now(wanted, dirs, terminal.interactive())
    if why is None and wanted.lacks:
        try:
            why = bring_runtime(terminal)
        except (KeyboardInterrupt, EOFError):       # at the question, or while winget ran
            print("\njobos: nothing was fetched. `jobos words install` begins again.",
                  file=sys.stderr)
            return 1
    if why is not None:
        print(f"jobos: {why}", file=sys.stderr)
        return 1
    if wanted.lacks or wanted.model:
        terminal.say(f"{amounts(wanted)} {ALONE}")
    work = Install(dirs, settings, wanted, uv or [])
    work.begin(places=not in_a_window())
    try:
        follow(work, terminal)
    except KeyboardInterrupt:
        work.stop()
        print("\njobos: the install was broken off. " + (
              "What reads the words is beside JobOS by now, and `jobos words install` tries it."
              if work.beside else f"{UNTOUCHED} `jobos words install` begins again, and does not "
              "fetch again what uv has whole."), file=sys.stderr)
        return 1
    return outcome(work, terminal)


def _open_page_again(dirs: paths.Dirs, terminal) -> None:
    """Have the browser open the page of today, signed in, for the last words of the window on
    Windows. The setup had opened the page, and the window has ended the server since, which takes
    every sign-in with it. `jobos update --finish` has started the server again right before this,
    and does not wait for one that is slow to answer. Whatever keeps the page from opening is said
    and is no failure of the install."""
    from jobos.client import icon_menu
    from jobos.server import running
    from jobos.setup import WAIT_SECONDS

    deadline = time.monotonic() + WAIT_SECONDS
    with autostart.still_waiting(terminal.say, "Still waiting for JobOS's server to answer",
                                 WAIT_SECONDS):
        while running.find(dirs) is None:
            if time.monotonic() >= deadline:
                terminal.say("JobOS's server does not answer yet. Once it does, `jobos server "
                             "page --open` opens its page.")
                return
            time.sleep(autostart.POLL_SECONDS)
    if icon_menu.open_the_page(dirs, autostart._system()) == 0:
        terminal.say("The page opens in your browser once more, because JobOS's server has "
                     "started again.")


def not_here() -> tuple[str | None, list[str] | None]:
    """Why the command cannot install anything on this computer, or None and how uv is started."""
    from jobos import update

    uv = update._uv()
    return engines.hindrance() or (
        None if uv else "uv, which installed JobOS, was not found: neither on the PATH nor where "
                        "its installer puts it."), uv


def in_a_window() -> bool:
    """Whether the second step is taken in a window of its own: on Windows, which replaces nothing
    that runs."""
    return autostart._system() == "win32"


UNTOUCHED = "Nothing of JobOS was changed, and what runs goes on."

AT_IT = ("Another `jobos words install` or a setup is installing what reads the words on this "
         "computer. Nothing was begun beside it, and `jobos words` says how both stand once it has "
         "ended.")


def follow(work: Install, terminal) -> None:
    """Say each step as it begins, and how far the work is, until it is done."""
    said, done = 0, False
    while not done:
        done = work.done.wait(0.2)
        for row in work.steps[said:]:
            terminal.say(row)
            said += 1
        terminal.progress(work.progress())


def outcome(work: Install, terminal, page_again: bool = False) -> int:
    """Say what came of it, and return the status of the command. Where the second step is still to
    be taken, that is begun here, in a window that waits for the end of this command. With
    `page_again` the window opens the server's page at its end."""
    from jobos import update

    lacks, failures, ready = work.plan.lacks, work.failures, work.ready()
    if AT_IT in failures.values():
        print(f"jobos: {AT_IT}", file=sys.stderr)
        return 1
    works = [kind for kind in work.plan.kinds if kind not in failures and kind not in ready]
    for stand in stands(work.settings, work.dirs):
        if stand.kind in works:
            terminal.say(stand.says)
    if any(kind in lacks for kind in works):
        terminal.say("The server finds them within half a minute, and begins with the newest "
                     "recordings." if autostart.runs("server") else
                     "No server runs here now. Once one does, it begins with the newest "
                     "recordings.")
    status = 0
    if ready:
        then = ["words", "install", *(ready if len(ready) == 1 else []), "--placed",
                *["--page-again"] * page_again]
        status = update.put_beside(work.dirs, update.Beside(work.asks(ready), then),
                                   terminal.say)
    if not failures:
        return status
    for why in dict.fromkeys(failures.values()):
        those = [kind for kind in work.plan.kinds if failures.get(kind) == why]
        whose = " and ".join(NAMES[kind] for kind in those)
        what = ("was put beside JobOS and does not work there" if those[0] in work.beside else
                "is not installed" if those[0] in lacks else "is installed and does not work")
        if len(those) > 1:
            what = what.replace("was ", "were ").replace("is ", "are ").replace("does", "do")
        print(f"jobos: {whose} {what}. {why}", file=sys.stderr)
    print(f"jobos: {'' if work.beside or ready or not lacks else UNTOUCHED + ' '}`jobos words "
          "install` tries it again.", file=sys.stderr)
    return 1


NAMES = {"screens": "the recognizer for the screens", "calls": "the recognizer for calls"}


# -- the process in which a recognizer is tried ----------------------------------------------

def _try_screens(settings: dict, work: Path, tell: Callable) -> str | None:
    """Have the recognizer read the picture whose words are known. Returns why it does not."""
    engine, why = text_engines.choose(settings)
    if engine is None:
        return why
    try:
        text_engines.prove(engine, work)
    except text_engines.EngineError as error:
        return str(error)
    return None


def _try_calls(settings: dict, work: Path, tell: Callable) -> str | None:
    """Have the recognizer load its model, which it fetches where it is not here, and hear a second
    of silence. Returns why it does not."""
    engine, why = engines.choose(settings)
    if engine is None:
        return why
    silence = work / "silence.wav"
    with wave.open(str(silence), "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(engines.RATE)
        sound.writeframes(bytes(2 * engines.RATE))
    try:
        with _watched(engine.model, tell):
            engine.transcribe(silence, engines.language(settings), engines.words(settings))
    except engines.EngineError as error:
        return str(error)
    except Exception as error:
        return (f"{engine.name} failed on a second of silence: " if _has_model(engine.model) else
                f"The model {engine.model} could not be fetched: ") + engines._said(error)
    return None


def _weight(directory: Path) -> int:
    """The bytes of all files below a directory."""
    total = 0
    for above, _, names in os.walk(directory):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(above, name)).st_size
    return total


@contextlib.contextmanager
def _watched(model: str, tell: Callable) -> Iterator[None]:
    """Tell once a second how much of the model has arrived. The package that fetches it says
    nothing of that itself."""
    if _has_model(model):
        yield
        return
    over, before = threading.Event(), _weight(_hub())

    def watch() -> None:
        while not over.wait(1):
            tell(fetched=max(0, _weight(_hub()) - before) / 1_000_000)

    thread = threading.Thread(target=watch, name="model", daemon=True)
    thread.start()
    try:
        yield
    finally:
        over.set()
        thread.join()


def _child(kind: str) -> int:
    """Try the recognizer of `kind` with the server's settings, which come as JSON on the standard
    input. Each row of the standard output is a JSON object: `fetched`, the millions of bytes of the
    model that have arrived, and at last `failed`, a sentence, or null where the recognizer works.
    Whatever a library prints goes where the errors go."""
    memory.end_first()
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    settings = json.load(sys.stdin)

    def tell(**said) -> None:
        answers.write(json.dumps(said) + "\n")
        answers.flush()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        tries = _try_screens if kind == "screens" else _try_calls
        try:
            failed = tries(settings, Path(work), tell)
        except memory.Short:
            return memory.SHORT
    tell(failed=failed)
    return 0


if __name__ == "__main__":
    sys.exit(_child(sys.argv[1]))
