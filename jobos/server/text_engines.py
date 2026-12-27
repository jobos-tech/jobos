"""Text recognition: what reads the words out of a picture of a recorded screen.

An engine, as `choose` gives it out, is an object with

    name        the word the settings choose it by
    model       its version, or the data that it reads with; None where it has none to name
    missing()   None if it can work on this computer, else one sentence that says what is
                missing
    read(path)  the lines of text in one JPEG file, as a list of `{"text": words,
                "left": x, "top": y, "width": w, "height": h}` with whole numbers in pixels
                of the picture; an empty list for a picture without words

The names `rapidocr` and `tesseract` are kept for engines of JobOS itself. A Python package
adds an engine by naming it in the entry-point group `jobos.text_engines`, in its
`pyproject.toml` for one:

    [project.entry-points."jobos.text_engines"]
    fixed-lines = "jobos_text_engine_fixed:FixedLines"

The entry's name is the word that the setting `screen_text.engine` chooses the engine by, and
it is the engine's name wherever one is shown. The entry's object is called with the
`screen_text` part of the server's settings, a dict, and returns the engine: an object with
`missing` and `read` as above and, where it has a model to name, `model`. It needs no `name`,
and one that it has is not read. `examples/jobos-text-engine-fixed` in the repository is such a
package.

The group follows the rules of the one for speech (`jobos.server.engines`). It is read once in
a process, from the metadata of the installed packages, which imports none of them. Only the
engine that the settings name is ever loaded, and it is loaded once. The words `rapidocr`,
`tesseract` and `off` keep their meaning whatever a package registers under them. A name that is
registered more than once is used from no package, and one package that names one object twice
under a name has registered it once. An engine that cannot be loaded costs a sentence and a
warning in the server's log, and not the server. This interface may change until JobOS has a
first release.

The server's own process asks an engine for `model` and `missing()` and for nothing else, so
neither loads a recognizer or a model. `read` is called in a child process of the server. It may
write files beside the picture whose names begin with the name of the picture's file.

What an engine returns is checked before anything is kept of it, and what it raises is told by
the kind of the error alone: an error of a recognizer can repeat what stood on a screen, and an
`EngineError` goes into the server's records and its log as it is.

An installation that is broken can fail for every picture or read nothing in any. So `prove` has
an engine read a picture whose words are known before the first picture of a recording.
"""

from __future__ import annotations

import importlib.resources
import logging
import operator
import os
import re
import struct
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping

from jobos import entrypoints, files, paths
from jobos.server import engines
from jobos.server.store import Client

log = logging.getLogger("jobos.server.text_engines")
# As for speech: the server writes a warning from here into its log, and a command prints what
# `choose` says itself.
log.addHandler(logging.NullHandler())

GROUP = "jobos.text_engines"
"""The entry-point group in which an installed package names its engines."""

OFF = "off"
"""What `screen_text.engine` is set to where no picture is to be read. It names no engine."""

BUILT_IN = ("rapidocr", "tesseract")
"""The names of the engines of JobOS itself. The first is used where the settings name none."""

PROBE = "probe.jpg"
"""The picture with known words, a file beside this module."""

KNOWN = frozenset("market window yellow paper seven letters second answer".split())
"""The words in that picture. There are more than three of them, and on several lines, because a
recognizer can take a screen with one to three words for an empty one."""

BOX = ("left", "top", "width", "height")
"""The numbers of a line's box, in pixels of its picture."""

NOBODY = "http://127.0.0.1:9"
"""A proxy at which nobody listens: port 9 is that of a service that discards what it gets, and
no system has it running."""


class EngineError(Exception):
    """A recognizer that does not work, or that failed on a picture. Its text is one sentence for
    a person. For an error that the engine's own code raised it names the kind of that error and
    never holds its text, and it holds nothing that a program printed."""


class _Form(Exception):
    """An answer of another form than lines of text. Its text says what is wrong with the form,
    and holds nothing of the answer."""


# The settings

def options(settings: dict) -> dict:
    """The `screen_text` part of the server's settings; empty where it is not an object."""
    given = (settings or {}).get("screen_text")
    return given if isinstance(given, dict) else {}


def _text(given: dict, key: str) -> str | None:
    """A setting that is a text, None where it is not set, is empty or is of another kind."""
    value = given.get(key)
    return value if value and isinstance(value, str) else None


def _texts(given: dict, key: str) -> list[str]:
    """A setting that is a list of texts, empty where it is not set or is of another kind."""
    value = given.get(key)
    return value if isinstance(value, list) and all(isinstance(one, str) for one in value) else []


# What an engine returns

def _whole(value: object, key: str) -> int:
    """A number of a line's box as Python's own whole number. A truth value is none, and neither
    is a number that can have a fraction."""
    try:
        if not isinstance(value, bool):
            return operator.index(value)
    except TypeError:
        pass
    raise _Form(f"the `{key}` of a line is no whole number")


def _lines(given: object, width: int, height: int) -> list[dict]:
    """What an engine returned for a picture of this size, as it is given on: a list of lines,
    each with `text` and the four numbers of `BOX` and nothing else. Anything that is no such
    list raises `_Form`.

    Blanks and line feeds within a text become one blank, and those at its ends go. A box that
    reaches over an edge of the picture is cut there. A line without a text is dropped, and so is
    one whose box has no part in the picture.
    """
    if not isinstance(given, list):
        raise _Form("it is no list")
    found = []
    for line in given:
        if not isinstance(line, Mapping) or any(key not in line for key in ("text", *BOX)):
            raise _Form("a line is no object with all five")
        if not isinstance(line["text"], str):
            raise _Form("the `text` of a line is no text")
        left, top, wide, high = (_whole(line[key], key) for key in BOX)
        text = " ".join(line["text"].split())
        right, bottom = min(left + wide, width), min(top + high, height)
        left, top = max(left, 0), max(top, 0)
        if text and left < right and top < bottom:
            found.append({"text": text, "left": left, "top": top, "width": right - left,
                          "height": bottom - top})
    return found


class Engine:
    """An engine as `choose` gives it out: under the name of the registry, whatever name the
    package's own object has, and with a `read` whose answer is checked and which raises nothing
    but `EngineError`."""

    def __init__(self, entry: engines.Entry, made: Any):
        self.name = entry.name
        model = getattr(made, "model", None)
        self.model = None if model is None else str(model)
        self._who = f"The engine {entry.name} of the package {entry.source}"
        self._made = made

    def missing(self) -> str | None:
        try:
            missing = self._made.missing()
        except (Exception, SystemExit) as error:
            return _warn(self.name, f"{self._who} failed when it was asked what it is "
                                    f"missing: {engines._said(error)}")
        return str(missing) if missing else None

    def read(self, path: Path | str) -> list[dict]:
        return self._read(Path(path), "a picture")

    def _read(self, path: Path, picture: str) -> list[dict]:
        """The lines in the picture at `path`, which the sentence of a failure calls
        `picture`."""
        try:
            return self._answer(path)
        except _Form as wrong:
            said = (f"{self.name} gave something else than a list of lines, each with `text`, "
                    f"`left`, `top`, `width` and `height`: {wrong}.")
        except BaseException as error:
            said = f"{self.name} failed on {picture}: {type(error).__name__}."
        # Raised out here, the sentence does not carry the error with it that it stands for.
        raise EngineError(said)

    def _answer(self, path: Path) -> list[dict]:
        width, height = size(path)
        there = set(os.listdir(path.parent))
        try:
            given = self._made.read(path)
        finally:
            for name in os.listdir(path.parent):
                if name.startswith(path.name) and name not in there:
                    _remove(path.with_name(name))
        return _lines(given, width, height)


def _remove(path: Path) -> None:
    """Remove a file of the working directory. One that cannot be removed, as a file that is open
    on Windows, goes with the directory."""
    try:
        files.remove(path)
    except OSError:
        pass


# The registry

_known = engines._Known()


def _warn(name: str, sentence: str) -> str:
    """Log `sentence` as a warning, unless one was logged for the engine `name` before in this
    process. Returns the sentence."""
    with _known.lock:
        if name not in _known.warned:
            _known.warned.add(name)
            log.warning("%s", sentence)
    return sentence


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    own = "an engine of a package needs a name of its own."
    if name in BUILT_IN:
        return f"The name {name} is that of a built-in engine, which is the one used; {own}"
    if name == OFF:
        return f"The name {name} turns recognition off and names no engine; {own}"
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {engines._and(packages)}, so "
                "it is used from none of them. Uninstall all but one.")
    return None


def _registry() -> list[engines.Entry]:
    """The registry, read anew. What cannot be read of it is said in the log."""
    entries = [engines.Entry(name, engines.BUILT_IN) for name in BUILT_IN]
    found, unread = [], None
    try:
        try:
            read = entrypoints.points(GROUP)
        except entrypoints.Unread as some:
            read, unread = some.points, f"{some.says('engine for text recognition')}."
        for name, points in sorted(read.items()):
            named = engines._once(sorted(((engines._package(point), point) for point in points),
                                         key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(engines.Entry(name, ", ".join(packages), unused=unused,
                                       point=None if unused else named[0][1]))
    except Exception as error:
        # Not one damaged package, but Python's search for the installed ones has failed.
        found, unread = [], ("The engines for text recognition that installed packages register "
                             "could not be read, so only the built-in ones are known: "
                             f"{engines._said(error)}")
    if unread:
        log.warning("%s", unread)
    return entries + found


def registered() -> list[engines.Entry]:
    """Every name of the registry: the built-in engines, then what installed packages register
    in the group, in the order of the names. The group is read when this is first asked for, and
    not again in this process. Reading it runs nothing of any package."""
    with _known.lock:
        if _known.entries is None:
            _known.entries = _registry()
        return _known.entries


def _made(entry: engines.Entry, given: dict) -> tuple[Engine | None, str | None]:
    """The engine of a package's entry, or None and the sentence that says how it is broken.
    Whatever the package's code raises is caught, since it is not ours: also `SystemExit`, with
    which a module can end the server's process when it is imported."""
    who = f"The engine {entry.name} of the package {entry.source}"
    try:
        make = entry.point.load()
    except (Exception, SystemExit) as error:
        return None, _warn(entry.name, f"{who} could not be loaded: {engines._said(error)}")
    try:
        made = make(given)
        lacks = [f"no method `{method}`" for method in ("missing", "read")
                 if not callable(getattr(made, method, None))]
        engine = None if lacks else Engine(entry, made)
    except (Exception, SystemExit) as error:
        return None, _warn(entry.name, f"{who} could not be made: {engines._said(error)}")
    if lacks:
        return None, _warn(entry.name, f"{who} is no engine: what its entry point gave has "
                                       f"{engines._and(lacks)}.")
    return engine, None


def _load(entry: engines.Entry, given: dict) -> tuple[Engine | None, str | None]:
    """What `_made` gave for the entry when it was first chosen in this process: an engine is
    imported and made once, and one that is broken is not tried again."""
    with _known.lock:
        if entry.name not in _known.loaded:
            _known.loaded[entry.name] = _made(entry, given)
        return _known.loaded[entry.name]


def choose(settings: dict) -> tuple[Engine | None, str | None]:
    """The engine that the server's settings ask for, and None; or None and what says why no
    picture is read: the reading is turned off, no engine is registered under the name or the
    name is not used, the engine of a package is broken, or what the engine needs is missing.
    Without a choice in the settings it is `rapidocr`.

    The engine of a package is loaded here, when it is first chosen, and nowhere else. No
    recognizer and no model is loaded.
    """
    given = options(settings)
    name = _text(given, "engine") or BUILT_IN[0]
    if name == OFF:
        return None, ("Text recognition is turned off: `screen_text.engine` is `off` in the "
                      "server's settings.")
    # The first of the name, so a built-in engine and not what a package registers under it.
    entry = next((entry for entry in registered() if entry.name == name), None)
    if entry is None:
        names = [one.name for one in registered() if not one.unused]
        return None, (f"The setting `screen_text.engine` is {name!r}, and no engine is "
                      f"registered under that name: there are {engines._and(names)}, and `off` "
                      "turns recognition off. An engine of a package that was installed since "
                      "the server started is found when the server is started again.")
    if entry.unused:
        return None, f"The setting `screen_text.engine` is {name!r}. {entry.unused}"
    if entry.point is None:
        return None, f"The text recognition {name} is not installed."
    engine, broken = _load(entry, given)
    if engine is None:
        return None, broken
    missing = engine.missing()
    return (None, missing) if missing else (engine, None)


def named(engine: Engine) -> str:
    """The name of an engine and its `model` as one text, `rapidocr 3.10.1`; the name alone where
    it has no model."""
    return " ".join(filter(None, [engine.name, engine.model]))


# Whether an engine works

def prove(engine: Engine, directory: Path | str) -> None:
    """Have the engine show that it works on this computer: that it reads one at least of the
    words in the picture that JobOS brings. Raises `EngineError` where it does not.

    The picture is copied into `directory`, the working directory of the process that reads, and
    the copy is removed again.
    """
    copy = Path(directory) / PROBE
    try:
        try:
            copy.write_bytes(importlib.resources.files("jobos.server").joinpath(PROBE)
                             .read_bytes())
        except OSError as error:
            raise EngineError(f"The picture that JobOS tries {engine.name} with could not be laid "
                              f"out: {paths.refused(error) or error.strerror}.") from None
        lines = engine._read(copy, "the picture that JobOS tries it with")
    finally:
        _remove(copy)
    if KNOWN.isdisjoint(re.findall(r"\w+", " ".join(line["text"] for line in lines).lower())):
        raise EngineError(f"{engine.name} is installed, and reads none of the words in the "
                          "picture that JobOS tries it with.")


def environment() -> dict[str, str]:
    """The variables that a process which reads pictures has in its environment from its start,
    because a library reads them when it is loaded.

    The libraries that count their own threads get one. And a library that would fetch something
    is sent to a proxy at which nobody listens, for every address: this is a second guard, beside
    what each built-in engine does itself so that nothing is fetched.
    """
    one = ("OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
    proxies = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
    return (dict.fromkeys(one, "1") | {"NO_PROXY": "", "no_proxy": ""}
            | {name: NOBODY for proxy in proxies for name in (proxy, proxy.lower())})


# The size of a picture

_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
"""The markers of a JPEG's frame header, one for each way in which a picture can be encoded. The
three numbers that are left out lie among them and mark something else."""


def size(path: Path | str) -> tuple[int, int]:
    """The width and the height of a JPEG file in pixels, as its frame header has them.

    What stands before that header is passed over by its length and not searched: a camera, for
    one, puts a smaller picture there, with a frame header of its own. Raises `ValueError` for a
    file that is no JPEG and for one that is cut off before its size.
    """
    with open(path, "rb") as file:
        if file.read(2) != b"\xff\xd8":
            raise ValueError("the file is no JPEG")
        while True:
            mark = file.read(2)
            while mark == b"\xff\xff":      # a marker can have more of these in front
                mark = b"\xff" + file.read(1)
            # The markers 0xD0 to 0xD9 and 0x01 have no length, and the picture itself begins
            # with 0xDA. None of them stands before the frame header.
            if len(mark) < 2 or mark[0] != 0xFF or mark[1] < 2 or 0xD0 <= mark[1] <= 0xDA:
                raise ValueError("the file is no JPEG, or is cut off before its size")
            # The length counts its own two bytes. What it leads past is read and not sought, so
            # that a wrong one leads to the end of the file and never back.
            held = file.read(int.from_bytes(file.read(2), "big") - 2)
            if mark[1] in _FRAMES:
                break
    height, width = struct.unpack(">xHH", held[:5]) if len(held) >= 5 else (0, 0)
    if not width or not height:
        raise ValueError("the file is cut off before its size, or has none")
    return width, height


# What is not read

def skipped(settings: dict, clients: Iterable[Client]) -> set[str]:
    """The identifiers of the pairings whose screens are not read: those of a job that
    `screen_text.skip_jobs` names by its short name, and those that `screen_text.skip_computers`
    names, by the computer's name or by the identifier of one pairing.

    The pairings of one computer are those of a job under one name (`timeline.computers`). So a
    name covers every pairing of the computer, also one that has ended.
    """
    given = options(settings)
    jobs, computers = _texts(given, "skip_jobs"), _texts(given, "skip_computers")
    return {client.id for client in clients
            if client.job in jobs or client.name in computers or client.id in computers}


def unmatched(settings: dict, jobs: Collection[str], clients: Iterable[Client]) -> list[str]:
    """The entries of `screen_text.skip_jobs` that name none of the `jobs`, which are given by
    their short names, and those of `screen_text.skip_computers` that name none of the `clients`,
    as the settings write them."""
    given = options(settings)
    jobs = set(jobs)
    computers = {word for client in clients for word in (client.id, client.name)}
    return ([entry for entry in _texts(given, "skip_jobs") if entry not in jobs]
            + [entry for entry in _texts(given, "skip_computers") if entry not in computers])
