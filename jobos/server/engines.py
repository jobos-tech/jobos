"""Speech recognition: what turns the sound of one side of a meeting into text.

An engine is an object with

    name                              the word the settings choose it by
    model                             the model it uses, None where it has none to name
    missing()                         None if it can work on this computer, else one sentence
                                      that says what is missing
    transcribe(path, language, words) what was heard in one mono sound file, as a list of
                                      `{"start": seconds, "end": seconds, "text": words}` with
                                      times counted from the start of the file

`language` is a language code such as `en`, or None for an engine that is to decide itself.
`words` are names and terms the recognizer should know. Two engines are built in:

- `faster-whisper` uses the Python package of that name. It is the one part of JobOS that
  needs a package outside the standard library, so the package is imported only here and
  only when a transcript is made; JobOS runs without it and then says how to install it.
  The first transcript downloads the model into the package's own cache.
- `command` runs a program that is named in the settings, which lets any recognizer be
  plugged in without a change to JobOS. The program gets two arguments, the path of the
  sound file and the language code (empty where none is set), and prints the list above
  as JSON.

`choose` picks one from the server's settings.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path

PACKAGE = "faster-whisper"

MODEL = "small"
"""The model used where the settings name none: one that knows many languages and that a
processor without a graphics card gets through in reasonable time."""


class EngineError(Exception):
    """A recognizer that could not do its work. Its text is one sentence for the person."""


def _seconds(value: object) -> float:
    """A moment an engine named, as seconds. Anything that is not a number of seconds from
    the start of the sound is refused with ValueError: a word for a number, a truth value,
    a number below zero and one that is no moment at all."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(value)
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(value)
    return seconds


def pieces(value: object, who: str) -> list[dict]:
    """What an engine heard, checked before anything is kept of it: a list of objects, each
    with the numbers `start` and `end`, which are seconds from the start of the sound with
    `start` not after `end`, and the string `text`. `who` names the engine in the sentence
    that refuses anything else. What comes back holds these three and nothing more."""
    wrong = EngineError(f"{who} did not give a list of pieces with `start`, `end` and `text`.")
    if not isinstance(value, list):
        raise wrong
    heard = []
    for piece in value:
        try:
            if not isinstance(piece, dict) or not isinstance(piece["text"], str):
                raise wrong
            start, end = _seconds(piece["start"]), _seconds(piece["end"])
        except (KeyError, ValueError, OverflowError):
            raise wrong from None
        if start > end:
            raise wrong
        heard.append({"start": start, "end": end, "text": piece["text"]})
    return heard


# What this process has started and not seen end, so that all of it can be ended at once.
_children: set[subprocess.Popen] = set()
_children_lock = threading.Lock()


def run(command: list[str]) -> subprocess.CompletedProcess:
    """Run a program to its end and return its output as text. While it runs it is among
    the children that `stop_children` ends."""
    child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             errors="replace")
    with _children_lock:
        _children.add(child)
    try:
        out, err = child.communicate()
    finally:
        with _children_lock:
            _children.discard(child)
        if child.poll() is None:
            child.kill()
            child.communicate()
    return subprocess.CompletedProcess(command, child.returncode, out, err)


def stop_children() -> None:
    """End every program that `run` is waiting for."""
    with _children_lock:
        running = list(_children)
    for child in running:
        try:
            child.kill()
        except OSError:
            pass


def _importable(name: str) -> bool:
    if name in sys.modules:
        return True
    importlib.invalidate_caches()      # a package may have been installed a moment ago
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def install_line() -> str:
    """The one line that installs the recognizer for the Python that runs JobOS: with pip
    where that Python has pip, else with uv, whose environments for tools have none."""
    if _importable("pip"):
        python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
        return f"{python} -m pip install {PACKAGE}"
    return f"uv tool install --with {PACKAGE} ./jobos"


class FasterWhisper:
    """Whisper through the package `faster-whisper`, on the processor.

    The model is loaded with 8-bit weights (`int8`), which is what makes it fit and run on
    a processor, and the package's voice detection is on, so that stretches without a voice
    are not given to the model at all: a recognizer that is handed silence writes words
    over it.
    """

    name = PACKAGE

    def __init__(self, settings: dict):
        self.model = str(settings.get("model") or MODEL)
        self._loaded = None

    def missing(self) -> str | None:
        if _importable("faster_whisper"):
            return None
        return f"No speech recognition is installed. Install it with: {install_line()}"

    def transcribe(self, path: Path | str, language: str | None = None,
                   words: list[str] | None = None) -> list[dict]:
        if self._loaded is None:
            from faster_whisper import WhisperModel
            self._loaded = WhisperModel(self.model, device="cpu", compute_type="int8")
        # The words go in as text that is said to have come before, which is how this
        # recognizer is told that a name exists and how it is written.
        heard, _ = self._loaded.transcribe(str(path), language=language or None,
                                           vad_filter=True,
                                           initial_prompt=", ".join(words) if words else None)
        return [{"start": float(piece.start), "end": float(piece.end), "text": str(piece.text)}
                for piece in heard]


class Command:
    """A recognizer that is a program of the person's own choosing."""

    name = "command"
    model = None

    def __init__(self, settings: dict):
        command = settings.get("command")
        self.command = [str(word) for word in command] if isinstance(command, list) else []

    def missing(self) -> str | None:
        if not self.command:
            return ("The setting `transcribe.command` names no program. It is a list: the "
                    "recognizer's program, then the arguments it always gets.")
        if shutil.which(self.command[0]) is None:
            return (f"The recognizer {self.command[0]}, which the setting "
                    "`transcribe.command` names, was not found.")
        return None

    def transcribe(self, path: Path | str, language: str | None = None,
                   words: list[str] | None = None) -> list[dict]:
        program = self.command[0]
        try:
            done = run([*self.command, str(path), language or ""])
        except OSError as error:
            raise EngineError(f"The recognizer {program} could not be started: "
                              f"{error}.") from None
        if done.returncode != 0:
            said = (done.stderr.strip().splitlines() or ["it said nothing"])[-1]
            raise EngineError(f"The recognizer {program} ended with status "
                              f"{done.returncode}: {said[:300]}")
        try:
            heard = json.loads(done.stdout)
        except ValueError:
            raise EngineError(f"The recognizer {program} did not print JSON.") from None
        return pieces(heard, f"The recognizer {program}")


ENGINES = {FasterWhisper.name: FasterWhisper, Command.name: Command}


def options(settings: dict) -> dict:
    """The `transcribe` part of the server's settings; empty where it is not an object."""
    given = (settings or {}).get("transcribe")
    return given if isinstance(given, dict) else {}


def choose(settings: dict) -> tuple[object | None, str | None]:
    """The engine the server's settings ask for, or None and one sentence that says why no
    transcript can be made: recognition is turned off, the engine is not known, or what it
    needs is missing. Without a choice in the settings it is `faster-whisper`."""
    given = options(settings)
    name = str(given.get("engine") or FasterWhisper.name)
    if name == "off":
        return None, ("Speech recognition is turned off: `transcribe.engine` is `off` in the "
                      "server's settings.")
    if name not in ENGINES:
        return None, (f"The setting `transcribe.engine` is {name!r}. It is one of "
                      f"{', '.join(ENGINES)} and off.")
    engine = ENGINES[name](given)
    missing = engine.missing()
    return (None, missing) if missing else (engine, None)


def language(settings: dict) -> str | None:
    """The language code the settings give, None where the engine is to decide."""
    return str(options(settings).get("language") or "") or None


def words(settings: dict) -> list[str]:
    """The names and terms the settings give for the recognizer to know."""
    given = options(settings).get("words")
    return [str(word) for word in given] if isinstance(given, list) else []
