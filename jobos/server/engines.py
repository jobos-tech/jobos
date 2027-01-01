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
  The first transcript fetches the model from its publisher into the package's own cache,
  and nobody is asked for it after that.
- `command` runs a program that is named in the settings, which lets any recognizer be
  plugged in without a change to JobOS. The program gets two arguments, the path of the
  sound file and the language code (empty where none is set), and prints the list above
  as JSON.

One library of the first reports to its maker unless it is told not to. JobOS tells it so
before it loads or starts any engine, since every other one can bring the same library
(`NO_REPORTS`).

A Python package adds an engine by naming it in the entry-point group `jobos.engines`, in
its `pyproject.toml` for one:

    [project.entry-points."jobos.engines"]
    fixed-words = "jobos_engine_fixed:FixedWords"

The entry's name is the word that the setting `transcribe.engine` chooses the engine by,
and it is the engine's name wherever one is shown: in the listing of `jobos server engines`
and in a transcript. The entry's object is called with the `transcribe` part of the
server's settings, a dict, and returns the engine: an object with `missing` and `transcribe`
as above and, where it has a model to name, `model`. It needs no `name`, and one that it
has is not read. `examples/jobos-engine-fixed` in the repository is such a package.

The code of an installed package runs with the server's rights, so it is the person's
setting that makes it run and not its presence. The group is read once in a process, from
the metadata of the installed packages, which imports none of them; a package that is
installed while the server runs is found when the server starts again. Only the engine that
the settings name is ever loaded, and it is loaded once. The words `faster-whisper`,
`command` and `off` keep their meaning whatever a package registers under them, and a name
that is registered more than once is used from no package. One package that names one
object twice under a name has registered it once: an environment can list an installed
package twice. An engine that cannot be loaded costs a sentence where a transcript would be
and a warning in the server's log, and not the server. This interface may change until
JobOS has a first release.

`choose` picks one from the server's settings, and `listed` says what there is to choose.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import math
import os
import re
import subprocess
import sys
import threading
import wave
from bisect import bisect_left
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, NamedTuple, Sequence

from jobos import about, app_control, entrypoints, network, programs
from jobos.server import memory

log = logging.getLogger("jobos.server.engines")
# The running server writes a warning from here into its log. A command prints what
# `choose` says itself, and without a handler of this logger's own Python would print the
# warning on the command's standard error as well.
log.addHandler(logging.NullHandler())

PACKAGE = "faster-whisper"

REPOSITORY = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"
"""The public repository as uv is given it, which is what the install scripts install: the
packed archive of its main branch, which the code host packs from the newest commit of that
branch. uv fetches an archive itself, where it fetches a Git repository with the `git`
command, so a computer needs no Git to install JobOS. `install.sh` and `install.ps1` hold
the same address, and a test holds the three equal."""

PYTHON = "3.13"
"""The Python that uv is told to install JobOS on, by the install scripts and by the line
that installs the recognizer.

It is the newest one for which every package that the recognizer needs is published in built
form for Linux, Windows and macOS, for both processors of each. When it was set here, they
were built for no system on 3.15 and not for macOS on 3.14. uv's resolver says so without
installing anything, for one Python and one system at a time:

    echo faster-whisper |
        uv pip compile - --only-binary :all: --python-version VERSION --python-platform SYSTEM

It answers with the versions that it would take, or with `No solution found`. The systems to
ask for are `x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu`, `x86_64-pc-windows-msvc`,
`aarch64-pc-windows-msvc`, `x86_64-apple-darwin` and `aarch64-apple-darwin`: ask for all six
before another Python is named here.

`install.sh` and `install.ps1` hold the same Python, and a test holds the three equal: where
the line named another Python than the installation was made on, uv would make the
environment anew to add the recognizer.
"""

GROUP = "jobos.engines"
"""The entry-point group in which an installed package names its engines."""

OFF = "off"
"""What `transcribe.engine` is set to where no transcripts are wanted. It names no engine."""

BUILT_IN = "built in"
"""Where an engine of JobOS itself comes from, as the listing says it."""

MODEL = "small"
"""The model used where the settings name none: one that knows many languages and that a
processor without a graphics card gets through in reasonable time."""

RATE = 16000
"""Samples a second in the sound that the built-in recognizer takes as samples. The sound of a
meeting is written at this rate (`transcribe.RATE`)."""

QUIET = 2.0
"""How long a silence has to be, in seconds, for the built-in recognizer's voice detection to part
two stretches of speech by it."""

PAUSE = 1.4
"""How long the silence is, in seconds, that the model hears between two such stretches, in the
place of the longer one (`_laid`). Of the lengths that were tried this one cost the fewest words.
With 1.2 seconds the model still made one word of both sides here and there. With 1.7 and 2 it more
often took the first word of a turn for another one of the same sound, as "for" for "four"."""

ENDS = 0.4
"""How many seconds of its own sound a stretch of speech keeps at each end. The voice detection
hears the first and the last sound of a word late or not at all."""

MISSED, NEAR = 1.0, 1.5
"""How many seconds of voice without a word can be a sentence that the built-in recognizer's model
has lost, and within how many seconds of its end the model's next window begins then (`_missed`)."""

NEED = 1_000_000_000
"""How many bytes of memory have to be free for the process that hears a recording. With the package
`faster-whisper`, its model `small` and four threads it took up to 720 million, measured on Debian
13, and the rest is for what the person's programs take meanwhile. For another model or another
engine nobody has measured it. One that takes more is ended before anything else where the memory
runs out (`memory.end_first`), and is tried again."""

NO_REPORTS = {"ORT_DISABLE_TELEMETRY": "1"}
"""The variable of the environment that keeps a recognizer from reporting to the maker of one
of its libraries, with the value that does so.

`faster-whisper` finds the voices with the library ONNX Runtime, and the engine of a package
can bring the same one. The library as it is published reports to its maker, Microsoft, unless
it is told not to: loaded without this variable, it makes an identifier of the computer and a
database of events under the account's home directory, and sends the events over HTTPS while
the recognizer works. It looks for the variable when it is loaded, and with it does none of
this for as long as the process lives."""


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


# What this process has started and not seen end, so that all of it can be ended at once. What
# `stop_children` ends is taken out by it.
_children: set[subprocess.Popen] = set()
_children_lock = threading.Lock()


def run(command: list[str]) -> subprocess.CompletedProcess:
    """Run a program to its end and return its output as text. While it runs it is among
    the children that `stop_children` ends. Raises `memory.Short` where Linux has ended it, or did
    not start it, because the memory ran out."""
    with memory.shortage():
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                 errors="replace", **programs.quiet())
    with _children_lock:
        _children.add(child)
    try:
        out, err = child.communicate()
    finally:
        with _children_lock:
            stopped = child not in _children
            _children.discard(child)
        if child.poll() is None:
            child.kill()
            child.communicate()
    if not stopped and memory.was_ended(child.returncode):
        raise memory.Short
    return subprocess.CompletedProcess(command, child.returncode, out, err)


def stop_children() -> None:
    """End every program that `run` is waiting for."""
    with _children_lock:
        running = list(_children)
        _children.clear()
    for child in running:
        try:
            child.kill()
        except OSError:
            pass


def turn_reports_off() -> None:
    """Set `NO_REPORTS` in the environment of this process, whatever was there before. The
    programs that it starts from then on inherit it.

    This is called right before code that is not JobOS's own is loaded or started to recognize
    speech, wherever that is done here, and before the engine for text of a package is loaded
    (`text_engines`). It is not called when this module is imported: other modules import it for
    the line that installs a package, and expect no change of the environment from that.
    """
    os.environ.update(NO_REPORTS)


_looking = threading.Lock()
"""Held by the one thread that has Python forget where it has found packages. Two that do so at the
same moment can take the same entry out of Python's table, and the second one fails."""


def _importable(name: str) -> bool:
    if name in sys.modules:
        return True
    with _looking:
        importlib.invalidate_caches()      # a package may have been installed a moment ago
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _known_source() -> str | None:
    """What the JobOS that runs was installed from, as `uv tool install` is given it.

    The metadata of the installed package says so (`about.origin`): a Git repository by
    its address, with the revision where one was asked for at the install, and a directory
    of this computer by its `file:` address. A packed archive is named by its address as
    well: one that is a file of this computer is given back as its path, and one at an
    `http:` or `https:` address as that address, from which uv fetches it again. None where
    the metadata says nothing and where it names anything else.
    """
    try:
        said = about.origin()
        if "vcs_info" in said and said["vcs_info"]["vcs"] == "git":
            asked = said["vcs_info"].get("requested_revision")
            return "git+" + said["url"] + ("@" + asked if asked else "")
        if "dir_info" in said or "archive_info" in said:
            # Nothing else here needs these two, and the second takes long to import. It
            # knows how each system writes the path that such an address stands for.
            from urllib.parse import urlsplit
            from urllib.request import url2pathname
            address = urlsplit(said["url"])
            if address.scheme == "file" and not address.netloc:
                return url2pathname(address.path)
            if "archive_info" in said and address.scheme in ("http", "https"):
                return said["url"]
    except Exception:
        # A part that is missing, or one of another form than the specifications give it.
        pass
    return None


def _source() -> str:
    """What the line names for uv to install: what JobOS was installed from, and where that cannot
    be told the public repository."""
    return _known_source() or REPOSITORY


def _quoted(word: str) -> str:
    """`word` as one word of a line for a shell: in double quotes where it has a character
    that a shell may read as more than itself, as the `>` in the version of a package."""
    return word if re.fullmatch(r"[\w./:\\@+=~-]+", word) else f'"{word}"'


def _named(entry: dict) -> list[str]:
    """The words with which `uv tool install` is given the package that `entry` is about, one of
    the requirements in uv's receipt of a tool. An entry of a form that is not known here raises
    an error.

    uv notes a package by the name that it has in an index, or with the place that it was
    installed from: a directory or a packed archive of this computer, an address, or a Git
    repository. An address can hold an account with its password, which uv keeps in the
    receipt. It is left out here, because the line is shown to more than the person who gave
    it: the job's agent, for one, is told why a meeting has no transcript.
    """
    said = {key: value for key, value in entry.items() if key != "name"}
    if said.keys() <= {"specifier", "extras"}:
        extras = f"[{','.join(said['extras'])}]" if said.get("extras") else ""
        return ["--with", entry["name"] + extras + said.get("specifier", "")]
    if said.keys() == {"editable"}:
        return ["--with-editable", said["editable"]]
    if said.keys() in ({"directory"}, {"path"}):
        return ["--with", *said.values()]
    if said.keys() not in ({"git"}, {"url"}, {"url", "subdirectory"}):
        raise ValueError(f"a requirement of a form that is not known: {sorted(said)}")

    # Nothing else here needs these.
    from urllib.parse import parse_qsl, urlsplit, urlunsplit
    address = urlsplit(said.get("git") or said["url"])
    if address.scheme in ("http", "https"):
        address = address._replace(netloc=address.netloc.rpartition("@")[2])
    if "git" in said:
        # What was asked for is the address's query. The fragment is the commit that uv took
        # for it, which nobody asked for.
        said = dict(parse_qsl(address.query))
        asked = said.get("rev") or said.get("tag") or said.get("branch")
        place = ("git+" + urlunsplit(address._replace(query="", fragment=""))
                 + (f"@{asked}" if asked else ""))
    else:
        place = urlunsplit(address)
    part = said.get("subdirectory")
    return ["--with", f"{place}#subdirectory={part}" if part else place]


def _beside(receipt: str | None = None) -> dict[str, list[str]] | None:
    """What uv holds as installed beside JobOS: for each package, by its name, the words with
    which `uv tool install` is given it. None where that cannot be told. With `receipt`, the text
    of one, it is what that one says.

    uv keeps a receipt of a tool in the directory of the tool's environment, which is that of
    the Python that runs the tool. The receipt's requirements are what uv was last told to
    install there: the tool, and every package that was named beside it. There is none where
    JobOS is no tool of uv's, as when it runs from a directory of its source. One entry that
    is not understood makes the answer None as well: a line that left that package out, and
    did not say so, would remove it.
    """
    try:
        import tomllib      # which nothing else here needs
        if receipt is None:
            receipt = (Path(sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8")
        requirements = tomllib.loads(receipt)["tool"]["requirements"]
        held = {entry["name"]: _named(entry) for entry in requirements
                if entry["name"] != "jobos"}
        return held if all(isinstance(word, str) for words in held.values() for word in words) \
            else None
    except Exception:
        # No receipt, one that is damaged, or one that another uv writes in another form.
        return None


def line_for(*packages: str, anew: str | None = None) -> str:
    """The one line that installs `packages`, as pip and uv are given each, into the
    environment that JobOS runs in: with pip where the Python that runs JobOS has pip, else
    with uv, whose environments for tools have none.

    pip adds the packages to what is there. uv installs the tool anew with what the line
    names and removes everything else. So the line names what JobOS was installed from, and
    every package that uv holds as installed beside it (`_beside`); where that cannot be
    told, `_left_out` says so. A package that is there already is named as uv has it, unless
    `packages` gives it with a version. The line names `PYTHON` as well, for which the
    packages of the recognizer are built. Where uv keeps this JobOS elsewhere than it looks by
    itself, the line begins with that place (`about.line_start`), without which uv would install
    the packages beside another JobOS.

    Both leave a package as it is that is there in the version asked for, also where one of
    its files is missing or damaged. `anew` names the one that is to be installed again.
    """
    words = " ".join(map(_quoted, packages))
    if _importable("pip"):
        python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
        return f"{python} -m pip install {'--force-reinstall ' if anew else ''}{words}"
    return _as_line(uv_words(*packages, anew=anew))


def _as_line(asked: list[str]) -> str:
    """What uv is asked, as a line for a person's terminal."""
    return f"{about.line_start()}uv {' '.join(map(_quoted, asked))}"


def removed(receipt: str) -> tuple[list[str], str | None]:
    """What an install has removed that named nothing beside JobOS: the packages that `receipt` has,
    that of the JobOS before, and the installed one has not, by their names; and the line that
    installs this JobOS once more with everything that was beside the other.

    There is no line where the receipt does not say enough for one: where an entry has a form that
    is not known here, or where uv was told of an index or a directory to find packages in. Without
    that uv looks for each in the public index, and the one of that name there can be anybody's."""
    try:
        import tomllib      # which nothing else here needs
        tool = tomllib.loads(receipt)["tool"]
        names = [entry["name"] for entry in tool["requirements"] if entry["name"] != "jobos"]
        elsewhere = {"index", "find-links", "no-index"} & tool.get("options", {}).keys()
    except Exception:       # no receipt, or one in a form that is not known here
        return [], None
    names = [name for name in names if name not in (_beside() or {})]
    held = None if elsewhere else _beside(receipt)
    return names, None if held is None else _as_line(_install(held))


def uv_words(*packages: str, anew: str | None = None) -> list[str]:
    """What the line of `line_for` asks of uv, as the words of a command without the program:
    `jobos words install` runs them itself."""
    named = _beside() or {}
    for package in packages:
        name, version, _ = package.partition("==")
        if version or name not in named:
            named[name] = ["--with", package]
    return _install(named, anew)


def _install(named: dict[str, list[str]], anew: str | None = None) -> list[str]:
    """The words with which uv installs this JobOS with the packages `named` beside it. Where uv
    has lost its receipt it has to be forced. It takes the command `jobos` for another program's
    then, and would remove JobOS and install nothing. Where Windows judges programs, no package is
    a new one (`app_control.of_age`)."""
    return ["tool", "install", "--python", PYTHON, *(["--force"] if _lost() else []),
            *(["--reinstall-package", anew] if anew else []),
            *app_control.of_age_beside_jobos(),
            *(word for words in named.values() for word in words), _source()]


def on_this_python(asked: list[str]) -> list[str]:
    """What `uv_words` asks of uv, with the Python that JobOS's environment was made from in the
    place of the number of its version."""
    own, asked = getattr(sys, "_base_executable", None), list(asked)
    if own and os.path.isfile(own):
        asked[asked.index("--python") + 1] = own
    return asked


def _lost() -> bool:
    """Whether uv keeps this JobOS and has lost its receipt of it."""
    environment = Path(sys.prefix)
    return not (environment / "uv-receipt.toml").is_file() and about.in_uvs_place(environment)


def hindrance() -> str | None:
    """Why `jobos words install` cannot run the line of `line_for` for the person, as a sentence.
    None where it can.

    It runs what is certain to leave JobOS as it is and to add to it: in the environment that uv
    made for this JobOS on `PYTHON`, with every package that is beside it and from the source that
    it came from. For any other JobOS the line is printed, and the person knows what they have.
    """
    if _importable("pip"):
        return ("This JobOS was not installed with uv: the Python that runs it has pip, which adds "
                "a package to what is there.")
    if _lost():
        return "uv has lost its receipt of this JobOS, and installs JobOS anew for the packages."
    if not (Path(sys.prefix) / "uv-receipt.toml").is_file():
        return f"This JobOS was not installed with uv, whose receipt is not in {sys.prefix}."
    if _beside() is None:
        return (f"JobOS cannot read uv's receipt in {sys.prefix}, so it cannot tell which packages "
                "are beside it.")
    if _known_source() is None:
        return "JobOS cannot tell what it was installed from."
    if _python() != PYTHON:
        return (f"This JobOS runs on Python {_python()}, and the packages are built for {PYTHON}: "
                "uv installs JobOS anew for them.")
    return None


def told(statement: str, by_hand: str, by_command: str, *packages: str,
         anew: str | None = None) -> str:
    """`statement`, which has no full stop, and what brings `packages` beside JobOS: `by_command`,
    a sentence that names `jobos words install`, where that command can do it, and otherwise
    `by_hand` with the line of `line_for` behind it and what a person has to know before they run
    that."""
    if hindrance() is None:
        return f"{statement}. {by_command}"
    return with_line(f"{statement}{by_hand}", line_for(*packages, anew=anew))


def with_line(leads: str, line: str) -> str:
    """`leads` and behind it the `line` of `line_for`, with what a person has to know before they
    run that. Where there is something to know, the line stands alone between two empty ones, set in
    as `install.ps1` does it. Whoever copies it to its end would else give uv the words behind it,
    each as one more package."""
    knows = " ".join(filter(None, [_left_out(), before_install()]))
    return f"{leads}\n\n    {line}\n\n{knows}" if knows else f"{leads} {line}"


BY_HAND = ". Install it with:"
BRINGS = "`jobos words install` brings it."
"""What follows the sentence that no recognizer is installed (`told`)."""


def install_line() -> str:
    """The one line that installs the recognizer (`line_for`)."""
    return line_for(PACKAGE)


def _left_out() -> str | None:
    """The sentence that follows the line of `line_for` where the line may lack a package
    that is there, because what uv holds beside JobOS cannot be told. None elsewhere."""
    if _importable("pip") or _beside() is not None:
        return None
    return ("uv installs what that line names and nothing else: a package that was installed "
            "beside JobOS before needs a `--with` of its own in it.")


def _python() -> str:
    """The Python that runs JobOS, as uv names one: its first two numbers."""
    return "%d.%d" % sys.version_info[:2]


def before_install(system: str | None = None) -> str | None:
    """What has to be done before the line of `install_line` is run, as one sentence that
    follows the line wherever it is printed; None where nothing has to be done.

    The line for pip adds the recognizer to the environment that JobOS runs in. The line
    for uv does so only where uv keeps that environment, and uv makes it anew where JobOS
    runs on another Python than `PYTHON`. The recorder, the server and the icon run from
    that environment, so they are to be ended before and started again afterward.

    On Windows that holds for every Python. A program that runs cannot be replaced there,
    so an environment that uv makes anew while one of them runs is removed in part only,
    and no `jobos` command is left. uv was seen there to make an environment anew for an
    install that asked for no other Python.

    `system` names the system as `sys.platform` does.
    """
    if _importable("pip"):
        return None
    end = ("end the recorder, the server and the icon with `jobos client stop`, `jobos server "
           "stop` and `jobos client icon off`")
    if (sys.platform if system is None else system) == "win32":
        return (f"Before you run that line, {end}, because Windows cannot replace a program "
                "that runs, and start them again afterward.")
    if _python() != PYTHON:
        return (f"That line installs JobOS anew on Python {PYTHON}: before you run it, {end}, "
                "and start them again afterward.")
    return None


def _samples(path: Path | str) -> Any:
    """What the built-in recognizer is given to hear of the WAV file at `path`: its samples,
    each a number from -1 to 1, as an array of numpy's 32-bit floats.

    Given a file, `faster-whisper` decodes it with a package of its own choosing, PyAV, and
    a release of the one can fail to fit a release of the other: every transcript then ends
    in an error of that decoder. The sound of a meeting is a file that JobOS wrote, mono,
    in 16 bits and at `RATE`, so it needs no decoder. A file of another form, and one that
    is no WAV file, is given by its path, for the package to decode.
    """
    try:
        with wave.open(str(path), "rb") as sound:
            form = sound.getnchannels(), sound.getsampwidth(), sound.getframerate()
            if form != (1, 2, RATE):
                return str(path)
            frames = sound.readframes(sound.getnframes())
    except (wave.Error, EOFError):
        return str(path)
    # The package needs numpy itself, so it is there wherever the package is.
    import numpy
    return numpy.frombuffer(frames, dtype="<i2").astype(numpy.float32) / 32768.0


class Stretch(NamedTuple):
    """A stretch of speech in a sound, by moments in seconds."""

    heard: float
    """When it begins in what the model hears."""

    start: float
    end: float
    """From when to when it goes in the sound itself."""


def _laid(samples: Any) -> tuple[Any, list[Stretch]] | None:
    """What the model is given to hear of a sound, and the stretches of speech that it consists of:
    they follow each other with a silence of `PAUSE` seconds between two, however long the one was
    that parted them. None where the package has to do this itself: for a file that it decodes, and
    in a release that lacks the parts for it, which are none that the package documents.

    The long silences have to go, because a recognizer that is handed silence writes words over it.
    The package takes them out whole and leaves a pause of twice `ENDS`. That is too short: the
    model hears the first word of a turn as the end of the turn before it, and made "6.800" of "at
    six" and "eight hundred is right", which were said twenty seconds apart.

    What is laid between the stretches is no sound at all. Where the pause is filled with the noise
    of the room, the model writes on across it in one sentence.
    """
    if isinstance(samples, str):
        return None
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        found = get_speech_timestamps(samples, VadOptions(
            min_silence_duration_ms=int(QUIET * 1000), speech_pad_ms=int(ENDS * 1000)))
    except (AttributeError, ImportError, TypeError):
        return None
    import numpy
    silence = numpy.zeros(round((PAUSE - 2 * ENDS) * RATE), dtype=numpy.float32)
    parts, stretches, size = [samples[:0]], [], 0
    for one in found:
        if stretches:
            parts.append(silence)
            size += len(silence)
        stretches.append(Stretch(size / RATE, one["start"] / RATE, one["end"] / RATE))
        parts.append(samples[one["start"]:one["end"]])
        size += one["end"] - one["start"]
    return numpy.concatenate(parts), stretches


def _words(piece: Any) -> list[Any]:
    """The words of a piece with their times, or the piece itself where it has none."""
    return [*(getattr(piece, "words", None) or [piece])]


def _text(word: Any) -> str:
    return str(getattr(word, "word", None) or word.text)


def _needs(word: Any) -> float:
    """How many seconds of voice a word takes, going by its length: a quarter of a second and 0.075
    for each letter, or three times that for a digit. Most words take less."""
    return 0.25 + 0.075 * sum(3 if one.isdigit() else one.isalpha() for one in _text(word))


def _middle(word: Any) -> float:
    """The middle of a word, going by its end and its length. The model times a word from the end of
    the one before, over a noise between the two and over all that it passed over."""
    return word.end - min(_needs(word), word.end - word.start) / 2


def _missed(samples: Any, stretches: Sequence[Stretch], pieces: Sequence[Any],
            longest: float) -> list[tuple[float, float, float]]:
    """Where the model can have lost a sentence: from the end of one word to where the next begins,
    in seconds of what the model heard, and how many seconds of voice without a word lie there.

    The model hears a window of thirty seconds at a time. Where the end of a window cuts a sentence,
    the model can leave it out, or write one word of it that lasts as long as all the others. The
    next window then begins behind it, so that none has held the sentence whole, and nothing says
    so. Its signs are a voice of `MISSED` seconds and more that no word accounts for, and a window
    that begins within `NEAR` seconds of where that ends. A voice anywhere else the model has heard
    whole. It is a laugh, a hum or a talk in the next room, and a model that hears it again can
    write words that nobody said.

    The voices are those that the voice detection finds where it is asked for the silences between
    single words as well. When a word began is taken from its end and its length (`_middle`). What
    is longer than the `longest` that the model hears at once is no sentence.
    """
    windows = {getattr(piece, "seek", 0) / 100 for piece in pieces}
    if len(windows) < 2:
        return []
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    voices = []
    for one in get_speech_timestamps(samples, VadOptions(min_silence_duration_ms=200,
                                                         speech_pad_ms=30)):
        for stretch in stretches:
            start = max(one["start"] / RATE, stretch.start)
            stop = min(one["end"] / RATE, stretch.end)
            if start < stop:
                voices.append((stretch.heard + start - stretch.start,
                               stretch.heard + stop - stretch.start))
    places = []
    words = [word for piece in pieces for word in _words(piece)]
    for before, word in zip(words, words[1:]):
        begin, end = before.end, word.end - _needs(word)
        if end - begin <= longest and any(begin < window and abs(window - end) <= NEAR
                                          for window in windows):
            voice = sum(max(0.0, min(word.end, stop) - max(begin, start))
                        for start, stop in voices) - _needs(word)
            if voice >= MISSED:
                places.append((begin, end, voice))
    return places


def _matched(words: Sequence[Any], others: Sequence[Any]) -> dict[int, int]:
    """Which of these words stand among the others as well, in the same order: for the number of
    each that of the other one."""
    plain = [[re.sub(r"\W", "", _text(word)).lower() for word in some] for some in (words, others)]
    blocks = SequenceMatcher(None, *plain, autojunk=False).get_matching_blocks()
    return {one + at: other + at for one, other, size in blocks for at in range(size)}


def _part(piece: Any, words: list[Any]) -> SimpleNamespace:
    """What a piece is with these of its words alone, and whether that makes it another one."""
    text = piece.text if len(words) == len(_words(piece)) else "".join(map(_text, words))
    return SimpleNamespace(start=words[0].start, end=words[-1].end, text=text, words=words,
                           parted=words != _words(piece))


def _cut(pieces: Sequence[Any], first: int, last: int) -> list[Any]:
    """What the pieces are from the first to the last of these words, by their numbers."""
    parts, before = [], 0
    for piece in pieces:
        words = piece.words[max(0, first - before):max(0, last + 1 - before)]
        before += len(piece.words)
        if words:
            parts.append(_part(piece, words))
    return parts


def _woven(pieces: Sequence[Any], found: Sequence[Any], then: Any) -> list[Any]:
    """The pieces that the model wrote, with those in their place that it `found` when it heard a
    part of the sound again. Behind them they go on with the word `then`. What the model had written
    between the two gives way: it is of the same sentence, or of a window that began within it. A
    piece that they part is given as its two parts."""
    begin, end = found[0].start, found[-1].end
    front, behind, goes_on = [], [], False
    for piece in pieces:
        before, after = [], []
        for word in _words(piece):
            goes_on = goes_on or word is then
            if goes_on:
                after.append(word)
            elif word.end <= begin:
                before.append(word)
        if after and after[0].start < end:
            # The model times it from the end of the word before, over all that it had lost.
            after[0] = SimpleNamespace(start=min(end, after[0].end), end=after[0].end,
                                       word=_text(after[0]))
        for part, left in ((front, before), (behind, after)):
            if left:
                part.append(_part(piece, left))
    woven, last = [*front, *found, *behind], 0.0
    for part in woven:
        if part.parted and part.end <= part.start:
            # The model gives some words no length, and what lies over no sound is left out of a
            # transcript (`transcribe.audible`). So this part takes the time of its first word. It
            # does not begin before the last word in front of it, as the turns of a transcript stand
            # in the order of their beginning.
            first = part.words[0]
            part.start = max(last, part.end - _needs(first))
            part.words[0] = SimpleNamespace(start=part.start, end=first.end, word=_text(first))
        last = part.words[-1].start
    return woven


def _held(woven: Sequence[Any], before: Sequence[Any],
          stretches: Sequence[Stretch]) -> Sequence[Any]:
    """What was woven from the pieces `before`, where a transcript can take it. It goes through the
    check of every engine's pieces (`pieces`), which later would cost all that the engine heard. The
    pieces have to begin in their order, as the turns of a transcript do, and to hold no fewer words
    than before. Raises `EngineError` where one of these is not so."""
    begins = [part["start"] for part in pieces(
        [part for piece in woven for part in _timed(piece, stretches)], "A further hearing")]
    fewer = sum(len(_words(one)) for one in woven) < sum(len(_words(one)) for one in before)
    if begins != sorted(begins) or fewer:
        raise EngineError("What was heard again does not fit what was heard first.")
    return woven


def _put_back(words: list, stretches: Sequence[Stretch]) -> list[tuple[int, float, float]]:
    """Where in the sound the words of a piece were said: for each the number of its stretch, and
    its two ends, which lie in that stretch. Without stretches the package has put them back.

    A word was said in the last stretch that had begun when the word ended. When it began says
    nothing: the model has no word for a silence, and where it writes on across one, it times the
    next word from the end of the one before. The end of a first word says nothing either where it
    lies behind the last voice of its stretch. The package divides a pause in front of a piece among
    the first two words, so the first one can end where nobody speaks. It goes with the word behind
    it.
    """
    if not stretches:
        return [(0, float(word.start), float(word.end)) for word in words]
    places = [max(0, bisect_left(stretches, word.end, key=lambda one: one.heard) - 1)
              for word in words]
    first = stretches[places[0]]
    if len(words) > 1 and words[0].end > first.heard + first.end - first.start - ENDS:
        places[0] = places[1]
    back = []
    for word, place in zip(words, places):
        here = stretches[place]
        start, end = (round(min(max(moment - here.heard, 0) + here.start, here.end), 2)
                      for moment in (word.start, word.end))
        back.append((place, start, end))
    return back


def _timed(piece: Any, stretches: Sequence[Stretch] = ()) -> list[dict]:
    """One piece of the built-in recognizer as it is given on: with the times of the whole sound,
    and in its parts where it runs across a silence.

    The model writes on across a silence, and in a meeting the other side can have spoken there. So
    a piece is cut where two words that follow each other were said in two stretches. The model
    hears thirty seconds at a time, so the last word of a turn can be the first of a piece that goes
    on with the next turn: it is then a part by itself.

    A piece is cut as well where two words lie `QUIET` seconds or more apart. Within a stretch there
    is a sound between them that is no word, and a cut there costs nothing. Without stretches that
    is how a silence shows which the package took out. The package leaves so short a pause that the
    first word of a piece is often placed at the end of the stretch before it. There a first part of
    a single word is given with the part that follows it, which begins where its own first word
    does. A word that really was said alone, that long before the rest of its piece, is shown that
    much late.

    A piece without the times of its words is given as the model timed it.
    """
    words = _words(piece)
    parts: list[dict] = []
    before = 0
    for at, (word, (place, start, end)) in enumerate(zip(words, _put_back(words, stretches))):
        if not parts or place != before or start - parts[-1]["end"] >= QUIET:
            lone = parts.pop()["text"] if at == 1 and not stretches else ""
            parts.append({"start": start, "end": end, "text": lone})
        parts[-1]["end"] = end
        parts[-1]["text"] += str(getattr(word, "word", ""))
        before = place
    if len(parts) == 1:
        # Nothing is cut, so the words stay as the model wrote them. Its timed words do not always
        # add up to that.
        parts[0]["text"] = str(piece.text)
    return parts


def is_only_a_name(model: str) -> bool:
    """Whether a directory lies in the current one that has the name of a model and is none. The
    package `faster-whisper` takes every directory for the model that it is asked for, so a `small`
    in the place where the server was started would keep it from its model `small`. One that holds a
    model is the person's own, and so is one that the settings name by a path."""
    return (os.path.basename(model) == model and os.path.isdir(model)
            and not os.path.isfile(os.path.join(model, "model.bin")))


class FasterWhisper:
    """Whisper through the package `faster-whisper`, on the processor.

    The model is loaded with 8-bit weights (`int8`), which is what makes it fit and run on
    a processor. It is given the samples of a file and not the file (`_samples`), and of
    those what the package's voice detection takes for speech, with a short silence wherever
    there was a longer one (`_laid`). It is asked for the time of every word, by which a
    piece is put where it was said (`_timed`).

    The package holds compiled libraries, so it can be installed and still not load.
    `unloaded` is what a transcript then says in the place of its text.
    """

    name = PACKAGE

    RUNTIME = "winget install Microsoft.VCRedist.2015+.x64 --source winget"
    """The line that installs Microsoft's Visual C++ runtime on Windows, which the
    libraries of the recognizer's packages need and a new Windows does not have where they
    look for it. It names winget's source because the winget of a new Windows 11 searched
    its other source as well without that, failed there and installed nothing."""

    BRIEF, WINDOW = 9.5, 10
    """For how many seconds of sound `brief` takes a short window, and how many that one has."""

    TOKENS = 6
    """How many of its tokens the model may write for a second of sound in a short window. Somebody
    who talks fast says four words in it."""

    SILENT, UNSURE = 0.6, -1.0
    """From what probability that nobody speaks, and under what score of the words, a piece holds no
    speech. Both have to say so. The package has the same numbers for a recording."""

    NOISE = -1.5
    """Under what score of the words a short piece holds no speech in any case. The lowest of 444
    sentences had -0.94, and the highest of 24 pieces of noise, tones and clicks -1.93. To some of
    these the model gave a small probability that nobody speaks, and a sentence."""

    AT_ONCE, BEFORE = 30.0, 5.0
    """How many seconds of sound the model hears at once, and how many seconds earlier it begins
    when it hears a place for the second time (`_again`)."""

    SAME = 0.75
    """What part of the words has to be the same in both of these hearings. Where the model had lost
    a sentence it was 0.77 and more in the measurements, and 0.71 once. Where it wrote over voices
    that say no word, 0.46 was the most."""

    LOOP = 2.4
    """How many times as long as its packed form the text of a window is at the most. Over a sound
    that is no speech the model can write the same words again and again. The package has the same
    number."""

    REST, UNLIKELY = 1.0, 0.1
    """Where the model has ended with a sentence, the package can give it what is left of the sound
    in a window of its own. That is the end of the last word and a breath, and the model can write
    "Thank you" over it. So a piece that begins within `REST` seconds of the end is left out where
    the model takes the window for silence (`SILENT`) and finds the first word of the piece less
    likely than `UNLIKELY`. That it takes it for silence is not enough: it does so as well with the
    last words of a sentence that the end of a recording cuts. Of 37 pieces that began in the last
    second and a half of a recording, the six that nobody had said had 0.03 at the most for their
    first word, and the others 0.28 at the least."""

    def __init__(self, settings: dict):
        self.model = str(settings.get("model") or MODEL)
        self._loaded = None
        self._brief = True                      # until the package lacks what a short window needs
        self._tongues: dict[str, float] = {}    # by the model's word for each, what was heard of it

    def missing(self) -> str | None:
        if _importable("faster_whisper"):
            return None
        return told("No speech recognition is installed", BY_HAND, BRINGS, PACKAGE)

    @classmethod
    def unloaded(cls, error: BaseException, platform: str | None = None) -> str:
        """What is said where the package is installed and its import ended in `error`:
        that the speech recognition could not be loaded, with the error's own words.

        On Windows a second sentence can follow (`lacks_runtime`). `platform` is this system,
        unless one is given."""
        return (f"The speech recognition is installed and could not be loaded: {_said(error)}"
                f"{lacks_runtime(error, platform)}")

    def _load(self, make: Callable[..., Any]) -> Any:
        """The model of the settings, as `make`, the package's class for one, loads it: from the
        files on this computer, and fetched from its publisher only where that fails.

        A load that may fetch the model asks the publisher which revision is the newest, every
        time and also for a model that is here. A load from the files that are here asks nobody,
        as long as the model has a `tokenizer.json`: the package fetches one that is missing,
        whatever it was told.

        Whatever error the first load ends in, one that may fetch follows, and what that one
        raises is raised. The kind of the error says too little to go by: a model that was never
        fetched is not found, but one whose fetch was cut off can be found, and the library that
        cannot read it raises an error of its own.
        """
        form = {"device": "cpu", "compute_type": "int8"}
        try:
            return make(self._place(local_files_only=True), local_files_only=True, **form)
        except Exception:
            pass
        # Not inside the `except`, where the error still holds what the first load had read.
        network.for_models()
        return make(self._place(), **form)

    def _place(self, **where: bool) -> str:
        """What the package is given as the model: its name or the person's path. Where a directory
        has the name by chance (`is_only_a_name`) it is the place at which the package keeps the
        model, which it then says itself, and to which it fetches a model unless `where` forbids
        that."""
        if not is_only_a_name(self.model):
            return self.model
        from faster_whisper import download_model
        return download_model(self.model, **where)

    def fetch(self) -> None:
        """Have the model on this computer, fetched from its publisher, and load nothing."""
        turn_reports_off()
        try:
            from faster_whisper import download_model
        except (ImportError, OSError) as error:
            raise EngineError(self.unloaded(error)) from None
        network.for_models()
        download_model(self.model)

    def loaded(self) -> Any:
        """The model, which is loaded when it is first asked for."""
        if self._loaded is None:
            turn_reports_off()
            try:
                from faster_whisper import WhisperModel
            except (ImportError, OSError) as error:
                raise EngineError(self.unloaded(error)) from None
            self._loaded = self._load(WhisperModel)
        return self._loaded

    def transcribe(self, path: Path | str, language: str | None = None,
                   words: list[str] | None = None) -> list[dict]:
        # The model comes first: with it the reports of the package's libraries are turned off.
        heard, stretches = self._heard(self.loaded(), _samples(path), language, words,
                                       word_timestamps=True)
        return [part for piece in heard for part in _timed(piece, stretches)]

    def _heard(self, model: Any, samples: Any, language: str | None, words: list[str] | None,
               **how: Any) -> tuple[Any, list[Stretch]]:
        """The pieces that the model hears in a sound, and the stretches of speech by which their
        times are put back. There are none where the package does that itself."""
        laid = _laid(samples)
        if laid is None:
            laid = samples, []
            how |= {"vad_filter": True,
                    "vad_parameters": {"min_silence_duration_ms": int(QUIET * 1000)}}
        sound, stretches = laid
        # The words go in as text that is said to have come before, which is how this
        # recognizer is told that a name exists and how it is written.
        told = ", ".join(words) if words else None
        pieces, heard = model.transcribe(sound, language=language or None, initial_prompt=told,
                                         **how)
        if stretches:
            end = stretches[-1].heard + stretches[-1].end - stretches[-1].start
            pieces = [piece for piece in pieces if end - piece.start >= self.REST
                      or getattr(piece, "no_speech_prob", 0.0) <= self.SILENT
                      or not getattr(piece, "words", None)
                      or piece.words[0].probability >= self.UNLIKELY]
            # Without the times of the words nobody knows what was lost. An error here must not cost
            # the words that are there. Its own words can repeat what was said.
            try:
                for place in (_missed(samples, stretches, pieces, self.AT_ONCE)
                              if how.get("word_timestamps") else ()):
                    woven = self._again(model, sound, place, pieces, heard.language, told)
                    pieces = _held(woven, pieces, stretches)
            except Exception as error:
                log.warning("the model could not hear again what it may have left out (%s), so its "
                            "words stand as it wrote them first", type(error).__name__)
        return pieces, stretches

    def _again(self, model: Any, sound: Any, place: tuple[float, float, float],
               pieces: Sequence[Any], language: str, told: str | None) -> Sequence[Any]:
        """The pieces that the model wrote, with the sentence that it had lost in this place
        (`_missed`), or the same pieces where it had lost none.

        The model also writes sentences over a voice that says no word, and is as sure of them as of
        others. But it writes another one when the sound begins at another moment. So it hears the
        place twice, from the last word before it on and from `BEFORE` seconds earlier. Of each
        hearing the words count that lie in the place and were not known: of a noise the model can
        make the last word again, or the sentence that follows. The two have to agree in `SAME` of
        these words, and those to account for half of the voice.

        The first of the two goes in from the first word on that both have or that was known, up to
        where it meets again what the model wrote before: the next known word behind the end of the
        sentence, or behind the last lost word where no mark closes the sentence. From there on all
        stays as it was. Where they do not meet, nobody knows what would have to give way, and
        nothing goes in.
        """
        begin, end, voice = place
        hearings, last = [], 0.0
        for start in (begin, max(0.0, begin - self.BEFORE)):
            found = self._from(model, sound, start, end, language, told)
            if not found:
                return pieces
            words = [word for piece in found for word in piece.words]
            last = max(last, words[-1].end)
            earlier = [word for piece in pieces for word in _words(piece)
                       if begin <= word.end and word.start < last]
            known = _matched(words, earlier)
            new = [at for at, word in enumerate(words)
                   if at not in known and begin <= _middle(word) < end]
            if not new:
                return pieces
            hearings.append((found, words, earlier, known, new))
        (found, words, earlier, known, new), (_, others, _, _, also) = hearings
        both = _matched([words[at] for at in new], [others[at] for at in also])
        if (len(both) < self.SAME * max(len(new), len(also))
                or sum(_needs(words[new[at]]) for at in both) < voice / 2):
            return pieces
        # What the first hearing alone has in front of the sentence can be the rest of the last word
        # before the place, which the model takes for a word of its own, or that word once more.
        shared = {new[at] for at in both}
        first = next(at for at in range(len(words))
                     if at in shared or at in known and earlier[known[at]].end > begin)
        # The same word at another time is another one, unless one that follows in both has the same
        # time: the model can time the first word of a sentence over the noise in front of it. One
        # that ended before the word in front of it began would come to stand before that word.
        meets = [at for at in range(new[-1] + 1, len(words))
                 if at in known and words[at - 1].start < earlier[known[at]].end and any(
                     known.get(at + on) == known[at] + on
                     and abs(earlier[known[at] + on].end - words[at + on].end) < 1
                     for on in range(len(words) - at))]
        if not meets:
            return pieces
        close = next((at for at in range(new[-1], len(words))
                      if re.search(r"[.?!。？！]\W*$", _text(words[at]))), new[-1])
        meet = next((at for at in meets if at > close), meets[0])
        return _woven(pieces, _cut(found, first, meet - 1), earlier[known[meet]])

    def _from(self, model: Any, sound: Any, begin: float, end: float, language: str,
              told: str | None) -> list[Any]:
        """The pieces that the model writes where it hears a window of the sound from `begin` on,
        up to the first one that begins behind `end`, with their times in the sound. It writes them
        at its surest, and is told nothing of what was said before. There are none where it is
        unsure of the words, takes the sound for silence or writes the same again and again, by the
        package's own limits."""
        heard, _ = model.transcribe(
            sound[round(begin * RATE):round((begin + self.AT_ONCE) * RATE)], language=language,
            initial_prompt=told, word_timestamps=True, temperature=0.0)
        found: list[Any] = []
        for piece in heard:
            words = [SimpleNamespace(start=begin + word.start, end=begin + word.end, word=word.word)
                     for word in piece.words or ()]
            if not words:
                continue
            if (piece.avg_logprob < self.UNSURE or piece.no_speech_prob > self.SILENT
                    or piece.compression_ratio > self.LOOP):
                return []
            found.append(SimpleNamespace(start=words[0].start, end=words[-1].end, words=words,
                                         text=str(piece.text)))
            if _middle(words[0]) >= end:
                break
        return found

    def brief(self, sound: bytes, language: str | None = None,
              words: list[str] | None = None) -> str:
        """What was said in a few seconds of sound, given as samples of 16 bits at `RATE`. It is for
        a call that goes on (`jobos.server.live_hearing`), where such a piece comes every few
        seconds.

        The model hears thirty seconds at a time, and that costs the same for one word as for thirty
        seconds of talk. Sound of up to `BRIEF` seconds is given to it in a window of ten seconds,
        which costs a third of that. In forty recordings that were read aloud its model `base` had
        9.6 percent of the words wrong in such a window, and 9.1 percent in a whole one. The parts
        of the package that this needs are none that it documents. Where they are missing, and for
        longer sound, the model hears the piece as it hears a recording."""
        import numpy
        sound = sound[:len(sound) // 2 * 2]
        if self._brief and len(sound) <= 2 * RATE * self.BRIEF:
            try:
                return self._in_a_short_window(sound, language, words or [])
            except (AttributeError, ImportError, TypeError):
                self._brief = False
        samples = numpy.frombuffer(sound, dtype="<i2").astype(numpy.float32) / 32768.0
        heard, _ = self._heard(self.loaded(), samples, language, words)
        return "".join(str(piece.text) for piece in heard).strip()

    def _in_a_short_window(self, sound: bytes, language: str | None, words: list[str]) -> str:
        """`brief` with those parts of the package.

        In a short window the model does not always come to an end, and writes what it has heard
        again and again. So it may write no three words twice, and no more than a person says in
        that time."""
        import numpy
        from faster_whisper.tokenizer import Tokenizer
        model = self.loaded()
        window = sound.ljust(2 * RATE * self.WINDOW, b"\0")
        samples = numpy.frombuffer(window, dtype="<i2").astype(numpy.float32) / 32768.0
        heard = model.encode(model.feature_extractor(samples)[:, :100 * self.WINDOW])
        many = model.model.is_multilingual
        spoken = (language or self._tongue(model.model, heard)) if many else "en"
        tokens = Tokenizer(model.hf_tokenizer, many, task="transcribe", language=spoken)
        start = model.get_prompt(tokens, tokens.encode(" " + ", ".join(words)) if words else [],
                                 without_timestamps=True)
        most = len(start) + 8 + int(self.TOKENS * len(sound) / 2 / RATE)
        [said] = model.model.generate(heard, [start], beam_size=1, no_repeat_ngram_size=3,
                                      max_length=most, return_scores=True,
                                      return_no_speech_prob=True)
        if said.scores[0] < (self.UNSURE if said.no_speech_prob > self.SILENT else self.NOISE):
            return ""
        return tokens.decode(said.sequences_ids[0]).strip()

    def _tongue(self, model: Any, heard: Any) -> str:
        """The language in which a call is held, by all that this engine has heard of it. A word or
        two can sound like another one."""
        for token, share in model.detect_language(heard)[0]:
            self._tongues[token] = self._tongues.get(token, 0.0) + share
        return max(self._tongues, key=self._tongues.get).strip("<|>")


def has_runtime() -> bool:
    """Whether Microsoft's Visual C++ runtime, which the recognizers' packages need, is installed on
    this Windows: its library for C++ lies among the system's then. The one for C alone tells
    nothing, because Python brings it along. True on every other system."""
    windows = os.environ.get("SystemRoot") if sys.platform == "win32" else None
    return not windows or (Path(windows) / "System32" / "msvcp140.dll").is_file()


RUNTIME_INSTALLER = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
"""Where Microsoft has the installer of that runtime."""


def brings_runtime() -> str:
    """What installs that runtime on this Windows, for the middle of a sentence: the line of winget,
    or Microsoft's own installer where there is no winget."""
    if programs.find("winget"):
        return f"`{FasterWhisper.RUNTIME}`"
    return f"Microsoft's installer at {RUNTIME_INSTALLER}"


def lacks_runtime(error: BaseException, platform: str | None = None) -> str:
    """The sentence that names Microsoft's Visual C++ runtime and what installs it, with a blank in
    front, where `error` says on Windows that a library, or one that it needs, was not found: the
    runtime is usually what is missing. Nothing elsewhere.

    Windows has the number 126 for that. For a library that `ctypes` loads, which is how the
    package's own library is loaded, Python raises a `FileNotFoundError` in words of its own that
    carries no number, so such an error is taken for it as well as an error with the number. For a
    module that is a library itself it raises an `ImportError` in the words of the system, which are
    in the system's language: there the runtime is looked for."""
    number = getattr(error, "winerror", None)
    if (platform or sys.platform) != "win32" or not (
            number == 126 or number is None and isinstance(error, FileNotFoundError)
            or isinstance(error, ImportError) and not has_runtime()):
        return ""
    return (" What is usually missing is Microsoft's Visual C++ runtime, which "
            f"{brings_runtime()} installs.")


class Command:
    """A recognizer that is a program of the person's own choosing. It is looked for as
    `programs.find` looks for a program, and started by the path that was found."""

    name = "command"
    model = None

    def __init__(self, settings: dict):
        command = settings.get("command")
        self.command = [str(word) for word in command] if isinstance(command, list) else []

    def missing(self) -> str | None:
        if not self.command:
            return ("The setting `transcribe.command` names no program. It is a list: the "
                    "recognizer's program, then the arguments it always gets.")
        if programs.find(self.command[0]) is None:
            return (f"The recognizer {self.command[0]}, which the setting "
                    "`transcribe.command` names, was not found.")
        return None

    def transcribe(self, path: Path | str, language: str | None = None,
                   words: list[str] | None = None) -> list[dict]:
        program = self.command[0]
        # What `missing` found is what runs. On Windows that can be a program which the
        # `PATH` of this process does not lead to, and its name alone would start nothing.
        found = programs.find(program) or program
        turn_reports_off()
        try:
            done = run([found, *self.command[1:], str(path), language or ""])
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
"""The built-in engines, by their names."""


@dataclass(frozen=True)
class Entry:
    """One name of the registry.

    `source` says where it comes from: `built in`, or the name and the version of the
    package that registers it. `make` is what a built-in engine is made with. `point` is
    the entry point of a package's engine, which is loaded only when the settings choose
    the name. `unused` is one sentence for a name that packages register and that is not
    used, and None for every other.
    """

    name: str
    source: str
    make: Callable[[dict], object] | None = None
    point: Any = None
    unused: str | None = None


class _Known:
    """What a process knows of the registry. It is found once and holds until the process
    ends: the names, the engine of each package's entry that was chosen (or the sentence
    that says why there is none), and the names for which a warning was logged."""

    def __init__(self):
        # One thread at a time reads the group or loads an engine: the listener answers
        # each request on a thread of its own, and the pass for meetings has another.
        self.lock = threading.RLock()
        self.entries: list[Entry] | None = None
        self.unread: str | None = None
        self.loaded: dict[str, tuple[object | None, str | None]] = {}
        self.warned: set[str] = set()


_known = _Known()


def _said(error: BaseException) -> str:
    """What code that is not ours raised, for the end of a sentence: the kind of the error
    and its text, on one line and cut to 300 characters."""
    text = " ".join(str(error).split())[:300].rstrip(".")
    return f"{type(error).__name__}: {text}." if text else f"{type(error).__name__}."


def _and(words: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def _warn(name: str, sentence: str) -> str:
    """Log `sentence` as a warning, unless one was logged for the engine `name` before in
    this process. Returns the sentence."""
    with _known.lock:
        if name not in _known.warned:
            _known.warned.add(name)
            log.warning("%s", sentence)
    return sentence


def _package(point: Any) -> str:
    """The package that an entry point belongs to, as the listing names it: its name and
    its version. Metadata that lacks one of them is that of a damaged install; a Python
    gives None for it or raises, depending on its version."""
    def read(what: str) -> str | None:
        try:
            return getattr(point.dist, what) or None
        except Exception:
            return None
    return " ".join(filter(None, [read("name") or "an unnamed package", read("version")]))


def _points() -> dict[str, list]:
    """The entry points of the group, by their names. This reads the metadata of the
    installed packages and imports none of them."""
    return entrypoints.points(GROUP)


def _once(named: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    """The entry points of one name with the package of each, as `named` has them, without
    those that say again what one before them says: the same package, by its name and its
    version, with the same object. A package's file of entry points can hold a line twice,
    and an environment can list one installed package twice. Either is one registration,
    and nothing could be uninstalled to make it one."""
    said: dict[tuple[str, str], tuple[str, Any]] = {}
    for package, point in named:
        said.setdefault((package, point.value), (package, point))
    return list(said.values())


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    own = "an engine of a package needs a name of its own."
    if name in ENGINES:
        return f"The name {name} is that of a built-in engine, which is the one used; {own}"
    if name == OFF:
        return f"The name {name} turns recognition off and names no engine; {own}"
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {_and(packages)}, so it "
                "is used from none of them. Uninstall all but one.")
    return None


def _read() -> tuple[list[Entry], str | None]:
    """The registry, and one sentence where a package or all of them could not be read."""
    entries = [Entry(name, BUILT_IN, make=make) for name, make in ENGINES.items()]
    found, unread = [], None
    try:
        try:
            read = _points()
        except entrypoints.Unread as some:
            read, unread = some.points, f"{some.says('engine')}."
        for name, points in sorted(read.items()):
            named = _once(sorted(((_package(point), point) for point in points),
                                 key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(Entry(name, ", ".join(packages), unused=unused,
                               point=None if unused else named[0][1]))
    except Exception as error:
        # Not one damaged package, but Python's search for the installed ones has failed.
        found, unread = [], ("The engines that installed packages register could not be read, so "
                             f"only the built-in ones are known: {_said(error)}")
    if unread:
        log.warning("%s", unread)
    return entries + found, unread


def registered() -> list[Entry]:
    """Every name of the registry: the built-in engines, then what installed packages
    register in the group `jobos.engines`, in the order of the names.

    The group is read once in a process, when the registry is first asked for. Reading it
    loads no engine and runs nothing of any package.
    """
    with _known.lock:
        if _known.entries is None:
            _known.entries, _known.unread = _read()
        return _known.entries


def unread() -> str | None:
    """One sentence where what an installed package registers could not be read, so that the
    registry is short of it; None where nothing is missing. The built-in engines are always
    in the registry."""
    registered()
    return _known.unread


class Packaged:
    """The engine of a package, as `choose` gives it out: under the name of the registry,
    which is its name everywhere, whatever name the package's own object has."""

    def __init__(self, entry: Entry, engine: Any):
        self.name = entry.name
        model = getattr(engine, "model", None)
        self.model = None if model is None else str(model)
        self._who = f"The engine {entry.name} of the package {entry.source}"
        self._engine = engine

    def missing(self) -> str | None:
        try:
            missing = self._engine.missing()
        except Exception as error:
            return _warn(self.name, f"{self._who} failed when it was asked what it is "
                                    f"missing: {_said(error)}")
        return str(missing) if missing else None

    def transcribe(self, path: Path | str, language: str | None = None,
                   words: list[str] | None = None) -> list[dict]:
        return self._engine.transcribe(path, language, words)


def _made(entry: Entry, given: dict) -> tuple[Packaged | None, str | None]:
    """The engine of a package's entry, or None and the sentence that says how it is
    broken. Whatever the package's code raises is caught, since it is not ours."""
    who = f"The engine {entry.name} of the package {entry.source}"
    turn_reports_off()
    try:
        make = entry.point.load()
    except Exception as error:
        return None, _warn(entry.name, f"{who} could not be loaded: {_said(error)}")
    try:
        engine = make(given)
        lacks = [f"no method `{method}`" for method in ("missing", "transcribe")
                 if not callable(getattr(engine, method, None))]
        packaged = None if lacks else Packaged(entry, engine)
    except Exception as error:
        return None, _warn(entry.name, f"{who} could not be made: {_said(error)}")
    if lacks:
        return None, _warn(entry.name, f"{who} is no engine: what its entry point gave has "
                                       f"{_and(lacks)}.")
    return packaged, None


def _load(entry: Entry, given: dict) -> tuple[Packaged | None, str | None]:
    """What `_made` gave for the entry when it was first chosen in this process: an engine
    is imported and made once, and one that is broken is not tried again."""
    with _known.lock:
        if entry.name not in _known.loaded:
            _known.loaded[entry.name] = _made(entry, given)
        return _known.loaded[entry.name]


def options(settings: dict) -> dict:
    """The `transcribe` part of the server's settings; empty where it is not an object."""
    given = (settings or {}).get("transcribe")
    return given if isinstance(given, dict) else {}


def _chosen(settings: dict) -> tuple[str, Entry | None]:
    """The name the settings choose, and its entry in the registry: the first of that
    name, so a built-in engine and not what a package registers under its name. No entry
    where recognition is turned off or nothing is registered under the name."""
    name = str(options(settings).get("engine") or FasterWhisper.name)
    if name == OFF:
        return name, None
    return name, next((entry for entry in registered() if entry.name == name), None)


def choose(settings: dict) -> tuple[object | None, str | None]:
    """The engine the server's settings ask for, or None and what says why no transcript
    can be made: recognition is turned off, no engine is registered under the name or the
    name is not used, the engine of a package is broken, or what the engine needs is
    missing. Without a choice in the settings it is `faster-whisper`.

    The engine of a package is loaded here, when it is first chosen, and nowhere else.
    """
    name, entry = _chosen(settings)
    if name == OFF:
        return None, ("Speech recognition is turned off: `transcribe.engine` is `off` in the "
                      "server's settings.")
    if entry is None:
        names = [one.name for one in registered() if not one.unused]
        return None, (f"The setting `transcribe.engine` is {name!r}, and no engine is "
                      f"registered under that name: there are {_and(names)}, and `off` turns "
                      "recognition off. An engine of a package that was installed since the "
                      "server started is found when the server is started again.")
    if entry.unused:
        return None, f"The setting `transcribe.engine` is {name!r}. {entry.unused}"
    given = options(settings)
    engine, broken = (entry.make(given), None) if entry.make else _load(entry, given)
    if engine is None:
        return None, broken
    missing = engine.missing()
    return (None, missing) if missing else (engine, None)


def standing(settings: dict, way: bool = True, held: str | None = None) -> str:
    """How the writing down of what is said in calls stands, as sentences for a person: that it is
    turned off, that the engine cannot be used and why, what it waits for by the records (`held`, as
    `hearing.Heard.held` gives it), or with what the words are written down.
    Where nothing is installed for it, `way` says whether that is followed by what brings it."""
    name = _chosen(settings)[0]
    if name == OFF:
        return ("Writing down what is said in calls is turned off: `transcribe.engine` is `off` in "
                "the server's settings.")
    engine, sentence = choose(settings)
    if engine is not None and held:
        return f"What is said in calls is not written down now: {held}"
    if engine is not None:
        model = f" and its model {engine.model}" if engine.model else ""
        return f"What is said in calls is written down with {engine.name}{model}."
    if name == PACKAGE and not _importable("faster_whisper"):
        lacks = "What is said in calls is not written down: no speech recognition is installed"
        return told(lacks, BY_HAND, BRINGS, PACKAGE) if way else f"{lacks}."
    return f"What is said in calls is not written down: {sentence}"


def listed(settings: dict) -> list[dict]:
    """The registry as `jobos server engines` lists it, one object for each name: `name`,
    `source` (`built in`, or the name and the version of the package), whether the settings
    choose it (`chosen`), whether it is `used`, and `says`. For the chosen name `says` is
    what `choose` says is missing or broken, for a name that is not used it is the reason,
    and for every other it is None. No engine but the chosen one is loaded.
    """
    chosen = _chosen(settings)[1]
    found = []
    for entry in registered():
        says = entry.unused
        if entry is chosen and not says:
            says = choose(settings)[1]
        found.append({"name": entry.name, "source": entry.source, "chosen": entry is chosen,
                      "used": entry.unused is None, "says": says})
    return found


def language(settings: dict) -> str | None:
    """The language code the settings give, None where the engine is to decide."""
    return str(options(settings).get("language") or "") or None


def words(settings: dict) -> list[str]:
    """The names and terms the settings give for the recognizer to know."""
    given = options(settings).get("words")
    return [str(word) for word in given] if isinstance(given, list) else []
