"""Text recognition: what reads the words out of a picture of a recorded screen.

An engine, as `choose` gives it out, is an object with

    name        the word the settings choose it by
    model       its version, or the data that it reads with; None where it has none to name
    missing()   None if it can work on this computer, else one sentence that says what is
                missing
    read(path)  the lines of text in one JPEG file, as a list of `{"text": words,
                "left": x, "top": y, "width": w, "height": h}` with whole numbers in pixels
                of the picture; an empty list for a picture without words

Two engines are built in. JobOS brings neither recognizer and says how to install it.

- `rapidocr` is used where the settings name no engine: the Python package of that name, with
  `onnxruntime`.
- `tesseract` is the program of that name. It needs less memory and less of the processor, and
  reads small type and names less well.

A Python package adds an engine by naming it in the entry-point group `jobos.text_engines`, in its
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
an engine read a picture whose words are known before the first picture of a recording. `standing`
tells a person whether the words are read, with what, and what keeps them from being read.
"""

from __future__ import annotations

import hashlib
import importlib.resources
import importlib.util
import logging
import math
import operator
import os
import re
import struct
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping

from jobos import entrypoints, files, paths, programs
from jobos.server import clock, engines, memory
from jobos.server.store import Client

log = logging.getLogger("jobos.server.text_engines")
# As for speech: the server writes a warning from here into its log, and a command prints what
# `choose` says itself.
log.addHandler(logging.NullHandler())

GROUP = "jobos.text_engines"
"""The entry-point group in which an installed package names its engines."""

OFF = "off"
"""What `screen_text.engine` is set to where no picture is to be read. It names no engine."""

MEASURED = "3.10.1"
"""The version of the package `rapidocr` that JobOS is made for. How well it reads and what that
costs was measured with it, and its settings, the names of its models and the place of its list
of checksums are those that `Rapidocr` knows."""

PACKAGES = (f"rapidocr=={MEASURED}", "onnxruntime")
"""What `Rapidocr` needs, as an installer is given it. The package `rapidocr` can run its models
with several libraries and requires none of them."""

PROBE = "probe.jpg"
"""The picture with known words, a file beside this module."""

KNOWN = frozenset("market window yellow paper seven letters second answer".split())
"""The words in that picture. There are more than three of them, and on several lines, because a
recognizer can take a screen with one to three words for an empty one."""

BOX = ("left", "top", "width", "height")
"""The numbers of a line's box, in pixels of its picture."""

SHARE = 25
"""How many percent of one processor the reading takes where `screen_text.share` says nothing."""

NEEDS = {"rapidocr": 800_000_000, "tesseract": 400_000_000}
"""How many bytes of memory have to be free for the process that reads, by the built-in engine that
it reads with. They took up to 590 and 150 million, measured on Debian 13, and the rest is for what
the person's programs take meanwhile."""

NOBODY = "http://127.0.0.1:9"
"""A proxy at which nobody listens: port 9 is that of a service that discards what it gets, and
no system has it running."""


class EngineError(Exception):
    """A recognizer that does not work, or that failed on a picture. Its text is one sentence for
    a person. For an error that the engine's own code raised it names the kind of that error and
    never holds its text, and it holds nothing that a program printed."""


class _Broken(Exception):
    """A built-in engine that does not work, for a reason that JobOS has a sentence for. Its text
    is that sentence."""


class _Ended(Exception):
    """A program of a built-in engine that ended with another status than 0. Its text says which
    program and which status, and holds nothing that the program printed."""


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
    """An engine as `choose` gives it out, with a `read` whose answer is checked and which raises
    nothing but `EngineError`. The built-in engines are classes made from this one, and
    `Packaged` is the engine of a package."""

    name: str
    model: str | None = None

    def missing(self) -> str | None:
        raise NotImplementedError

    def _given(self, path: Path) -> object:
        """What the recognizer returns for the picture at `path`, not yet checked."""
        raise NotImplementedError

    def unfit(self) -> str | None:
        """Why the engine is not to be used although it has read a picture, as one sentence;
        None where nothing speaks against it. It is asked after such a reading."""
        return None

    def read(self, path: Path | str) -> list[dict]:
        return self._read(Path(path), "a picture")

    def _read(self, path: Path, picture: str) -> list[dict]:
        """The lines in the picture at `path`, which the sentence of a failure calls
        `picture`."""
        try:
            with memory.shortage():
                return self._answer(path)
        except memory.Short:
            raise       # neither the engine nor the picture is to blame
        except _Broken as broken:
            said = str(broken)
        except _Form as wrong:
            said = (f"{self.name} gave something else than a list of lines, each with `text`, "
                    f"`left`, `top`, `width` and `height`: {wrong}.")
        except _Ended as ended:
            said = f"{self.name} failed on {picture}: {ended}."
        except BaseException as error:
            said = f"{self.name} failed on {picture}: {type(error).__name__}."
        # Raised out here, the sentence does not carry the error with it that it stands for.
        raise EngineError(said)

    def _answer(self, path: Path) -> list[dict]:
        width, height = size(path)
        there = set(os.listdir(path.parent))
        try:
            given = self._given(path)
        finally:
            for name in os.listdir(path.parent):
                if name.startswith(path.name) and name not in there:
                    _remove(path.with_name(name))
        return _lines(given, width, height)


class Packaged(Engine):
    """An engine of an installed package: under the name of the registry, whatever name the
    package's own object has."""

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

    def _given(self, path: Path) -> object:
        return self._made.read(path)


def _remove(path: Path) -> None:
    """Remove a file of the working directory. One that cannot be removed, as a file that is open
    on Windows, goes with the directory."""
    try:
        files.remove(path)
    except OSError:
        pass


# The built-in engines

def _with_line(statement: str, by_hand: str = engines.BY_HAND, by_command: str = engines.BRINGS,
               anew: str | None = None) -> str:
    """`statement` and what installs `PACKAGES`: the command, or the line with what a person has to
    know before they run it (`engines.told`)."""
    return engines.told(statement, by_hand, by_command, *PACKAGES, anew=anew)


WIDEST = 2000
"""The greatest width in pixels at which the package `rapidocr` leaves a picture as large as it
is, and so the greatest that a piece of a wide picture has (`_pieces`)."""


def _pieces(width: int, height: int) -> list[tuple[int, int]]:
    """The pieces in which a picture of this size is read, each as the columns at which it begins
    and ends.

    A picture that is more than twice as wide as it is high is taken for several screens side by
    side. It is read in pieces of equal width: two, or as many as it takes for none to be wider
    than `WIDEST`. Every other picture is one piece.
    """
    count = max(2, math.ceil(width / WIDEST)) if width > 2 * height else 1
    edges = [width * edge // count for edge in range(count + 1)]
    return list(zip(edges, edges[1:]))


def _version(package: str) -> str | None:
    """The version of an installed package, None where its metadata does not say it."""
    from importlib import metadata      # imported here, because that takes long
    try:
        return metadata.version(package)
    except Exception:
        return None


class Rapidocr(Engine):
    """The Python package `rapidocr`, which finds the lines in a picture with one network and
    reads each with another, on the processor.

    It runs with the settings with which it was measured, which are the package's own but for
    two. It gets one thread. And it does not look for lines that stand upside down, because that
    step takes upright lines of a screen for such ones and turns them, and they are then dropped
    as unreadable.

    Three things are seen to here:

    - The package brings its models and has a list of their checksums. One that is missing or
      damaged it fetches from the network as soon as it is asked to load it. So the models are
      held against that list first, and where they are not whole the package is not even imported.
    - After the picture with known words the loaded models are asked how many threads they take
      (`unfit`).
    - The package makes a picture smaller that is wider than `WIDEST`. A screen of twice the
      density loses nothing by that, but the letters of two screens side by side would be left
      with half their size. So a wide picture is read in pieces (`_pieces`). A word that lies
      across the edge of two pieces can be lost.
    """

    name = "rapidocr"

    SETTINGS = {"EngineConfig.onnxruntime.intra_op_num_threads": 1,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Global.log_level": "error"}

    MODELS = ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx")
    """The models that the package loads with these settings: the one that finds the lines and
    the one that reads them. They lie in its directory `models`."""

    CHECKSUMS = "default_models.yaml"
    """The package's list, a file in its directory. For each model it has the address that the
    model is fetched from, which ends with the name of the model's file, and on the next line
    the checksum."""

    def __init__(self, settings: dict):
        self.model = _version(self.name)
        self._loaded: Any = None

    def missing(self) -> str | None:
        if engines._importable("rapidocr") and engines._importable("onnxruntime"):
            return None
        return _with_line("No text recognition is installed")

    def _whole(self) -> bool:
        """Whether each of the package's models is as the package's own list has it. Where the
        list or a model is not where it is known to be, that cannot be told, and the answer is
        no."""
        try:
            [package] = importlib.util.find_spec("rapidocr").submodule_search_locations
            listed = re.findall(r"^ +model_dir: \S+/(\S+)\n +SHA256: (\w+)$",
                                Path(package, self.CHECKSUMS).read_text(encoding="utf-8"),
                                re.MULTILINE)
            for name in self.MODELS:
                with open(Path(package, "models", name), "rb") as model:
                    if (name, hashlib.file_digest(model, "sha256").hexdigest()) not in listed:
                        return False
            return True
        except Exception:
            return False

    def _load(self) -> Any:
        """The package's recognizer, which loads a model when it first needs it."""
        if not self._whole():
            raise _Broken(_with_line(f"The models of {named(self)} are not whole",
                                     ": install it again with:",
                                     "`jobos words install` installs it again.", "rapidocr"))
        try:
            import cv2
            from rapidocr import RapidOCR
            cv2.setNumThreads(1)
            return RapidOCR(params=self.SETTINGS)
        except (Exception, SystemExit) as error:
            raise _Broken(f"{named(self)} is installed and could not be loaded: "
                          f"{engines._said(error)}{engines.lacks_runtime(error)}")

    def _given(self, path: Path) -> list[dict]:
        if self._loaded is None:
            self._loaded = self._load()
        pieces = _pieces(*size(path))
        if len(pieces) == 1:
            return self._seen(str(path), 0)
        import cv2
        import numpy
        # From the bytes, since OpenCV does not open every name that a file can have on Windows.
        picture = cv2.imdecode(numpy.frombuffer(path.read_bytes(), numpy.uint8),
                               cv2.IMREAD_COLOR)
        return [line for left, right in pieces
                for line in self._seen(picture[:, left:right], left)]

    def _seen(self, picture: Any, left: int) -> list[dict]:
        """The lines that the package finds in a picture, or in the piece of one that begins at
        `left`, each with the smallest box that holds its four corners."""
        out = self._loaded(picture, use_cls=False)
        found = []
        for corners, text in zip(out.boxes, out.txts) if out.boxes is not None else ():
            across, down = zip(*corners)
            x, y = math.floor(min(across)), math.floor(min(down))
            found.append({"text": text, "left": left + x, "top": y,
                          "width": math.ceil(max(across)) - x,
                          "height": math.ceil(max(down)) - y})
        return found

    def unfit(self) -> str | None:
        """Says so where one of the two models may take more than one thread, or cannot be asked,
        as in another version of the package."""
        try:
            for part in (self._loaded.text_det, self._loaded.text_rec):
                taken = part.session.session.get_session_options()
                if (taken.intra_op_num_threads, taken.inter_op_num_threads) != (1, 1):
                    break
            else:
                return None
        except AttributeError:
            pass
        return _with_line(f"{named(self)} does not keep to one thread, so JobOS does not use it. "
                          f"JobOS is made for rapidocr {MEASURED}", "; install that with:",
                          "`jobos words install` installs that.")


class Tesseract(Engine):
    """The program Tesseract, which is run once for each picture, or for each piece of a wide one.

    It runs as it was measured. ffmpeg makes the picture twice as large first, because Tesseract
    is made for larger type than that of a screen. It then reads in its mode for sparse text,
    which takes each piece of text where it stands and expects no page, and writes a table with
    a row for each word. How many threads it takes is said in `environment`.

    Where a dark screen and a light one stand side by side in one picture, it misses words that it
    finds on each of them alone. So a wide picture is read in pieces (`_pieces`), which ffmpeg
    cuts out of it as it enlarges them. A word that lies across the edge of two pieces can be
    lost.

    Both programs are started by `engines.run`, so `engines.stop_children` ends them.
    """

    name = "tesseract"

    LANGUAGE = "eng"
    """The data that it reads with where the settings name none."""

    LACKS = "Failed loading language"
    """What the program prints, among other things, where it has no data of a name."""

    def __init__(self, settings: dict):
        given = options(settings)
        self.model = _text(given, "language") or self.LANGUAGE
        self._program = _text(given, "program")
        self._ffmpeg = _text(settings or {}, "ffmpeg") or "ffmpeg"

    def missing(self) -> str | None:
        if programs.find(self._program or self.name):
            return None
        if self._program:
            return (f"The program {self._program}, which the setting `screen_text.program` "
                    "names, was not found.")
        return ("`screen_text.engine` is `tesseract`, and no program of that name is found. "
                "Install Tesseract with your system's packages, or name its program with "
                "`screen_text.program` in the server's settings.")

    def _run(self, name: str, program: str, *words: object) -> None:
        """Run a program to its end, which a sentence calls `name`. What it prints is only
        searched for `LACKS` and is not given on."""
        done = engines.run([programs.find(program) or program, *map(str, words)])
        if done.returncode and self.LACKS in done.stderr:
            raise _Broken(f"tesseract is installed, and has no data named `{self.model}`. Install "
                          "that data with your system's packages, or name data that is there with "
                          "`screen_text.language` in the server's settings.")
        if done.returncode:
            raise _Ended(f"{name} ended with status {done.returncode}")

    def _given(self, path: Path) -> list[dict]:
        pieces = _pieces(*size(path))
        if len(pieces) == 1:
            return self._seen(path, path.name)
        found = []
        for number, (left, right) in enumerate(pieces, 1):
            # Without `exact` ffmpeg begins at the even column before an uneven one, where the
            # picture holds its colors at half the density, as those of the server do.
            found += self._seen(path, f"{path.name}.{number}", left,
                                f"crop=w={right - left}:x={left}:exact=1,")
        return found

    def _seen(self, path: Path, name: str, left: int = 0, cut: str = "") -> list[dict]:
        """The lines that Tesseract finds in the picture at `path`, or in the piece of it that
        begins at `left` and that ffmpeg's filter `cut` takes out. What the two programs write
        beside the picture is called `name`, with an ending."""
        out, large, table = (path.with_name(name + ending) for ending in ("", ".ppm", ".tsv"))
        self._run("ffmpeg", self._ffmpeg, "-v", "error", "-nostdin", "-y", "-threads", 1,
                  "-filter_threads", 1, "-i", path, "-vf", cut + "scale=iw*2:ih*2:flags=lanczos",
                  "-frames:v", 1, "-pix_fmt", "rgb24", large)
        # Tesseract adds the ending `.tsv` itself. The table is asked for by its parameter and
        # not by the file of settings that is made for it, which not every set of data has.
        self._run("tesseract", self._program or self.name, large, out, "-l", self.model,
                  "--psm", 11, "-c", "tessedit_create_tsv=1")
        lines: dict[tuple, list[tuple]] = {}
        for row in table.read_text(encoding="utf-8").split("\n"):
            if row.startswith("5\t"):       # a word; the other levels hold words
                _, page, block, part, line, _, *box, _, text = row.split("\t")
                x, y, width, height = map(int, box)
                lines.setdefault((page, block, part, line), []).append(
                    (x, y, x + width, y + height, text))
        return [self._joined(words, left) for words in lines.values()]

    @staticmethod
    def _joined(words: list[tuple], begin: int) -> dict:
        """The words of one line as that line, with the smallest box in the picture that holds
        them. Their boxes are those of a piece of the picture that is twice as large, and
        `begin` is where the piece begins."""
        lefts, tops, rights, bottoms, texts = zip(*words)
        left, top = min(lefts) // 2, min(tops) // 2
        return {"text": " ".join(texts), "left": begin + left, "top": top,
                "width": math.ceil(max(rights) / 2) - left,
                "height": math.ceil(max(bottoms) / 2) - top}


ENGINES = {engine.name: engine for engine in (Rapidocr, Tesseract)}
"""The built-in engines, by their names. Each is made with the whole of the server's settings."""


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
    if name in ENGINES:
        return f"The name {name} is that of a built-in engine, which is the one used; {own}"
    if name == OFF:
        return f"The name {name} turns recognition off and names no engine; {own}"
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {engines._and(packages)}, so "
                "it is used from none of them. Uninstall all but one.")
    return None


def _registry() -> list[engines.Entry]:
    """The registry, read anew. What cannot be read of it is said in the log."""
    entries = [engines.Entry(name, engines.BUILT_IN, make=make) for name, make in ENGINES.items()]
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


def _made(entry: engines.Entry, given: dict) -> tuple[Packaged | None, str | None]:
    """The engine of a package's entry, or None and the sentence that says how it is broken.
    Whatever the package's code raises is caught, since it is not ours: also `SystemExit`, with
    which a module can end the server's process when it is imported.

    The reports of the library on which a recognizer may run are turned off first, as for an
    engine for speech (`engines.turn_reports_off`): the server's own process and a command load
    the engine too, and its module may import the library."""
    who = f"The engine {entry.name} of the package {entry.source}"
    engines.turn_reports_off()
    try:
        make = entry.point.load()
    except (Exception, SystemExit) as error:
        return None, _warn(entry.name, f"{who} could not be loaded: {engines._said(error)}")
    try:
        made = make(given)
        lacks = [f"no method `{method}`" for method in ("missing", "read")
                 if not callable(getattr(made, method, None))]
        engine = None if lacks else Packaged(entry, made)
    except (Exception, SystemExit) as error:
        return None, _warn(entry.name, f"{who} could not be made: {engines._said(error)}")
    if lacks:
        return None, _warn(entry.name, f"{who} is no engine: what its entry point gave has "
                                       f"{engines._and(lacks)}.")
    return engine, None


def _load(entry: engines.Entry, given: dict) -> tuple[Packaged | None, str | None]:
    """What `_made` gave for the entry when it was first chosen in this process: an engine is
    imported and made once, and one that is broken is not tried again."""
    with _known.lock:
        if entry.name not in _known.loaded:
            _known.loaded[entry.name] = _made(entry, given)
        return _known.loaded[entry.name]


def _asked(settings: dict) -> str:
    """The word that the settings name an engine by, or `off`."""
    return _text(options(settings), "engine") or Rapidocr.name


def choose(settings: dict) -> tuple[Engine | None, str | None]:
    """The engine that the server's settings ask for, and None; or None and what says why no
    picture is read: the reading is turned off, no engine is registered under the name or the
    name is not used, the engine of a package is broken, or what the engine needs is missing.
    Without a choice in the settings it is `rapidocr`.

    The engine of a package is loaded here, when it is first chosen, and nowhere else. No
    recognizer and no model is loaded.
    """
    given, name = options(settings), _asked(settings)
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
    engine, broken = (entry.make(settings), None) if entry.make else _load(entry, given)
    if engine is None:
        return None, broken
    missing = engine.missing()
    return (None, missing) if missing else (engine, None)


def named(engine: Engine) -> str:
    """The name of an engine and its `model` as one text, `rapidocr 3.10.1`; the name alone where
    it has no model."""
    return " ".join(filter(None, [engine.name, engine.model]))


def need(engine: Engine) -> int:
    """How many bytes of memory have to be free for the process that reads with this engine
    (`NEEDS`). Of one that a package brings nobody knows it, and it is taken to need as much as the
    one that is used by itself."""
    return NEEDS.get(engine.name, NEEDS[Rapidocr.name])


def absent(settings: dict) -> bool:
    """Whether the engine that the settings ask for is one of the two that are built in, and what
    it needs is not installed. The files are looked for, and nothing of them is loaded: a server
    asks this every few seconds, so that it begins soon after `jobos words install`."""
    made = next((entry.make for entry in registered() if entry.name == _asked(settings)), None)
    return made is not None and made(settings).missing() is not None


def standing(settings: dict, state: dict | None, by: clock.Clock, way: bool = True,
             alone: bool = False) -> str:
    """How the reading of the words on the screen stands, as sentences for a person: that it is
    turned off, that the engine cannot be used and why, since when the reading has failed and why,
    or with what the words are read.

    `state` is what the server's records hold of the reading, None where it never began: `engine`,
    as `named` gives it, `sentence`, which is None where the reading works, and `since`, the
    moment in seconds since 1970, which is told by the clock `by`. What the settings ask for now
    goes before it. A sentence in it is told whatever engine it is about, because the server reads
    its settings when it starts. Only one from before the package was installed is left out. Where
    nothing is installed that reads them, `way` says whether that is followed by what brings it.
    `alone` is whether nobody is at the server's computer now (`unattended.now`).
    """
    if _asked(settings) == OFF:
        return ("Reading the words on the screen is turned off: `screen_text.engine` is `off` in "
                "the server's settings.")
    engine, sentence = choose(settings)
    if engine is None and _asked(settings) == Rapidocr.name:
        lacks = "The words on the screen are not read: no text recognition is installed"
        return _with_line(lacks) if way else f"{lacks}."
    if engine is None:
        return f"The words on the screen are not read: {sentence}"
    # What was noted while nothing was installed is over: the server looks for it every few seconds.
    over = state and state["engine"] is None and _asked(settings) == Rapidocr.name
    if state and state["sentence"] and not over:
        return ("The words on the screen are not read since "
                f"{by.written(state['since'], '%Y-%m-%d %H:%M')}: {state['sentence']}")
    share = options(settings).get("share")
    much = "a quarter" if share == SHARE or type(share) is not int else f"{share} percent"
    if alone and share != 100:
        return (f"The words on the screen are read with {named(engine)}. Nobody is at this "
                f"computer now, so the reading has one whole processor, and {much} of one while "
                "somebody is.")
    return f"The words on the screen are read with {named(engine)}, at {much} of one processor."


# Whether an engine works

def prove(engine: Engine, directory: Path | str) -> None:
    """Have the engine show that it works on this computer: that it reads one at least of the
    words in the picture that JobOS brings, and that a built-in one then holds what it has to
    (`Engine.unfit`). Raises `EngineError` where it does not.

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
    unfit = engine.unfit()
    if unfit:
        raise EngineError(unfit)


def environment() -> dict[str, str]:
    """The variables that a process which reads pictures has in its environment from its start,
    because a library reads them when it is loaded.

    The libraries that count their own threads get one. ONNX Runtime, which runs the models of
    `rapidocr`, is told not to report its use to its maker: without that its published builds
    send such reports from a thread of their own, and keep an identifier of the computer below
    the person's home directory (the file `Privacy.md` in its package). And a library that would
    fetch something is sent to a proxy at which nobody listens, for every address: this is a
    second guard, beside what each built-in engine does itself so that nothing is fetched.
    """
    one = ("OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "ORT_DISABLE_TELEMETRY")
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
