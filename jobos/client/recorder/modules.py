"""Capture modules that installed packages bring.

The recorder gets its pictures and its sound through a capture module (see the package's
docstring). JobOS has one for each of its systems. The setting `capture` in the recorder's
settings file says which one is used:

    auto    the built-in module of this system
    none    no module: the settings name an X display and two PulseAudio sources
    NAME    the module that an installed package registers under that name

A Python package adds a module by naming it in the entry-point group `jobos.capture`, in its
`pyproject.toml` for one:

    [project.entry-points."jobos.capture"]
    pattern = "jobos_capture_pattern:Pattern"

The entry's object is the module's class. It derives from `shared.Capture`, whose docstrings
are the interface, and the recorder makes its object as it makes that of a built-in module.
`docs/capture.md` in the repository describes the interface as a whole, and
`examples/jobos-capture-pattern` is such a package.

The rules are those of the engines of speech recognition (`jobos.server.engines`). The code of
an installed package runs with the rights of the account that records, so it is the person's
setting that makes it run and not its presence. The group is read once in a process, from the
metadata of the installed packages, which imports none of them, and only where the setting is
neither `auto` nor `none` or a command asks. Only the module that the setting names is
imported. The words `auto` and `none` keep their meaning whatever a package registers under
them, and a name that is registered more than once is used from no package. One package that
names one object twice under a name has registered it once: an environment can list an
installed package twice.

A server goes on without its engine. A recorder has nothing to record without its capture
module, so one that cannot be used keeps the recorder from starting, with a sentence that says
why (`Unusable`). This interface may change until JobOS has a first release.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from typing import Any

from jobos.client.recorder import shared

GROUP = "jobos.capture"
"""The entry-point group in which an installed package names its capture modules."""

AUTO = "auto"
"""What `capture` is set to for the built-in module of this system, which is the default."""

NONE = "none"
"""What `capture` is set to where no capture module is used and the settings name the X display
and the two sources of the sound."""

BUILT_IN = "built in"
"""Where the listing says that the two words of JobOS come from."""

MODULE = "the capture module"
"""What the need for a capture module is called where the settings name one that cannot be
used. Without it the recorder does not start."""


_PROFILE = re.compile("[a-z0-9-]{1,32}")
"""The form of the kind of source that a module states (`shared.Capture.profile`)."""


class Unusable(Exception):
    """The setting `capture` names no module that can be used. The text says why, for the
    person, and has no full stop at its end, as the recorder's other reasons for not starting
    have none: whoever prints it puts the place of the settings behind it."""


@dataclass(frozen=True)
class Entry:
    """One name that installed packages register in the group.

    `source` is the name and the version of the package. `point` is the entry point, which is
    loaded only when the setting names the entry. `unused` is a sentence, without its full
    stop, for a name that is left out, and None for every other.
    """

    name: str
    source: str
    point: Any = None
    unused: str | None = None

    def __str__(self) -> str:
        return f"The {self.whose}"

    @property
    def whose(self) -> str:
        return f"capture module {self.name} of the package {self.source}"


def _said(error: BaseException) -> str:
    """What code that is not ours raised, for the end of a sentence: the kind of the error and
    its text, on one line, cut to 300 characters and without a full stop."""
    text = " ".join(str(error).split())[:300].rstrip(".")
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def _and(words: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def _package(point: Any) -> str:
    """The package that an entry point belongs to: its name and its version. Metadata that
    lacks one of them is that of a damaged install; a Python gives None for it or raises,
    depending on its version."""
    def read(what: str) -> str | None:
        try:
            return getattr(point.dist, what) or None
        except Exception:
            return None
    return " ".join(filter(None, [read("name") or "an unnamed package", read("version")]))


def _points() -> dict[str, list]:
    """The entry points of the group, by their names. This reads the metadata of the installed
    packages and imports none of them."""
    # Imported here and not above: it takes longer to import than the rest of this module, and
    # most recorders never read the group.
    from importlib import metadata

    found: dict[str, list] = {}
    for point in metadata.entry_points(group=GROUP):
        found.setdefault(point.name, []).append(point)
    return found


def _once(named: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    """The entry points of one name with the package of each, as `named` has them, without
    those that say again what one before them says: the same package, by its name and its
    version, with the same object."""
    said: dict[tuple[str, str], tuple[str, Any]] = {}
    for package, point in named:
        said.setdefault((package, point.value), (package, point))
    return list(said.values())


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    own = "a capture module of a package needs a name of its own"
    if name == AUTO:
        return (f"The name {name} is that of the built-in capture modules, which are the ones "
                f"used; {own}")
    if name == NONE:
        return f"The name {name} stands for no capture module; {own}"
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {_and(packages)}, so it is "
                "used from none of them. Uninstall all but one")
    return None


@functools.cache
def _read() -> tuple[list[Entry], str | None]:
    """What the group holds, in the order of the names, and a sentence where it could not be
    read. Kept until the process ends."""
    found = []
    try:
        for name, points in sorted(_points().items()):
            named = _once(sorted(((_package(point), point) for point in points),
                                 key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(Entry(name, ", ".join(packages), unused=unused,
                               point=None if unused else named[0][1]))
    except Exception as error:
        # Metadata that is damaged in one installed package can make all of it unreadable.
        return [], ("The capture modules that installed packages register could not be read, so "
                    f"only {AUTO} and {NONE} are known: {_said(error)}")
    return found, None


def registered() -> list[Entry]:
    """What installed packages register in the group, in the order of the names. The group is
    read when this is first asked for in a process. Nothing of any package runs for it."""
    return _read()[0]


def unread() -> str | None:
    """A sentence, without its full stop, where the group could not be read; None where it
    could."""
    return _read()[1]


def load(cfg: dict) -> type:
    """The class of the capture module that the setting `capture` names. The entry's module is
    imported for it. Raises `Unusable` where the setting names no entry, or one that is left
    out, that cannot be loaded, or that is no class of a capture module or one that lacks
    something."""
    return _loaded(cfg)[1]


def _wrong(capture: type) -> str | None:
    """What a class that derives from `shared.Capture` lacks or states in a form that the
    recorder cannot use, for the end of a sentence; None where nothing is wrong. Looked for
    before the start: a method that is not there would otherwise end a recorder at the first
    pass that asks for it."""
    lacks = [f"the method `{name}`" for name in shared.REQUIRED
             if getattr(capture, name) is getattr(shared.Capture, name)]
    if lacks:
        return f"lacks {_and(lacks)}, which every capture module has"
    if not (isinstance(capture.profile, str) and _PROFILE.fullmatch(capture.profile)):
        return (f"calls its kind of source {capture.profile!r} (`profile`), which is no word of "
                "1 to 32 lower-case letters, digits and hyphens")
    if not (isinstance(capture.sentences, dict)
            and all(isinstance(text, str) for pair in capture.sentences.items()
                    for text in pair)):
        return "has `sentences` that do not give one sentence, as text, for each word"
    return None


def _loaded(cfg: dict) -> tuple[Entry, type]:
    """The entry that the setting `capture` names, and the class that it gives."""
    name = cfg.get("capture")
    entry = next((entry for entry in registered() if entry.name == name), None)
    if entry is None:
        if unread():
            raise Unusable(f"The setting `capture` is {name!r}. {unread()}")
        names = [AUTO, NONE, *(entry.name for entry in registered() if not entry.unused)]
        raise Unusable(f"The setting `capture` is {name!r}, and no capture module is registered "
                       f"under that name: there are {_and(names)}")
    if entry.unused:
        raise Unusable(f"The setting `capture` is {name!r}. {entry.unused}")
    try:
        found = entry.point.load()
    except Exception as error:
        raise Unusable(f"{entry} could not be loaded: {_said(error)}") from error
    if not (isinstance(found, type) and issubclass(found, shared.Capture)):
        raise Unusable(f"{entry} is no capture module: what its entry point gave is no class "
                       "that derives from `jobos.client.recorder.shared.Capture`")
    wrong = _wrong(found)
    if wrong:
        raise Unusable(f"{entry} {wrong}")
    return entry, found


def make(cfg: dict, writers: list, die_with_parent) -> shared.Capture:
    """The object of the capture module that the setting `capture` names, made as that of a
    built-in module is. Raises `Unusable` where `load` does, and where the making fails."""
    entry, capture = _loaded(cfg)
    try:
        return capture(cfg, writers, die_with_parent)
    except Exception as error:
        raise Unusable(f"{entry} could not be made: {_said(error)}") from error


def refused(cfg: dict) -> str | None:
    """Why the recorder cannot use what the setting `capture` names, None where it can: the
    text of `Unusable`. The module is loaded for it, and `auto` and `none` load nothing."""
    if cfg.get("capture") in (AUTO, NONE):
        return None
    try:
        load(cfg)
    except Unusable as unusable:
        return str(unusable)
    return None


def needs(cfg: dict) -> list[tuple]:
    """What the capture module that the setting `capture` names needs on this computer, as the
    arguments of `needs.Need`. The module's class is asked (`shared.Capture.needs`), and none
    of its objects is made. A module that cannot be used and a check that fails are needs that
    are not met."""
    try:
        entry, capture = _loaded(cfg)
    except Unusable as unusable:
        return [(MODULE, False, str(unusable))]
    who = f"the {entry.whose}"
    try:
        said = capture.needs(cfg)
        if said is None:
            return [(who, True, "it records here, and JobOS cannot check what it needs", False)]
        said = list(said)
        for need in said:
            what, found, detail = need
            if not (isinstance(what, str) and isinstance(found, bool)
                    and isinstance(detail, str)):
                raise TypeError(f"{need!r} is not a text, whether it is there (True or False) "
                                "and a text")
        return said
    except Exception as error:
        return [(who, False, f"its check of what it needs failed: {_said(error)}")]


def listed(cfg: dict) -> list[dict]:
    """What the setting `capture` can name, as `jobos client modules` lists it, one object for
    each name: `name`, `source` (`built in`, or the name and the version of the package),
    whether the settings name it (`chosen`), whether it is `used`, and `says`. For the chosen
    name `says` is why the recorder cannot use it, for a name that is not used it is the
    reason, and for every other it is None. No module but the chosen one is loaded."""
    name = cfg.get("capture")
    found = [{"name": word, "source": BUILT_IN, "chosen": word == name, "used": True,
              "says": None} for word in (AUTO, NONE)]
    for entry in registered():
        # The two words mean the built-in modules, also where a package registers them.
        chosen = entry.name == name and name not in (AUTO, NONE)
        says = entry.unused or (refused(cfg) if chosen else None)
        found.append({"name": entry.name, "source": entry.source, "chosen": chosen,
                      "used": entry.unused is None, "says": f"{says}." if says else None})
    return found
