"""The reader as a running thing.

The switch is one file of the client's configuration directory, and it is the person's:
whether the reader is on, since when, and the names by which their own messages are known.
Nothing that was read is kept on this computer.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

from jobos import files, paths

SOURCE = "teams"
"""The application whose chats are read, as the server names it."""


# -- the switch ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Switch:
    """Whether the reader is on, as the person has set it on this computer."""

    on: bool = False
    since: int = 0
    """When it was last switched on, in milliseconds since 1970 by this computer's clock. A
    message is work only if it was sent later."""
    names: tuple[str, ...] = ()
    """The names the chats show for the person. A message by one of them is their own."""
    source: str = SOURCE


def switch_file(dirs: paths.Dirs) -> Path:
    return dirs.config / "reader.json"


def switch(dirs: paths.Dirs) -> Switch:
    """The switch as it stands. A file that is missing, that cannot be read or that holds
    anything but a whole switch reads as a reader that is off and was never on."""
    try:
        found = files.read_json(switch_file(dirs))
    except OSError:
        return Switch()
    if not isinstance(found, dict):
        return Switch()
    on, since, names = found.get("on"), found.get("since"), found.get("names")
    if (isinstance(on, bool) and type(since) is int and since > 0
            and isinstance(names, list) and names
            and all(isinstance(name, str) and name.strip() for name in names)
            and found.get("source") == SOURCE):
        return Switch(on, since, tuple(names))
    return Switch()


def switch_on(dirs: paths.Dirs, names: Iterable[str],
              clock: Callable[[], float] | None = None) -> Switch:
    """Switch the reader on from the clock's present moment, for the person whom the chats
    show under `names`. Switched on again, it goes by the new moment and the new names.

    Raises `ValueError` for no name or an empty one: without a name the person's own
    messages would be taken for other people's.
    """
    kept = tuple(" ".join(name.split()) for name in names)
    if not kept or not all(kept):
        raise ValueError("the reader needs the name that the chats show for you, and an "
                         "empty one names nobody")
    now = time.time() if clock is None else clock()
    return _keep(dirs, Switch(True, int(now * 1000), kept))


def switch_off(dirs: paths.Dirs) -> Switch:
    """Switch the reader off. The names and the moment it was last switched on stay."""
    return _keep(dirs, replace(switch(dirs), on=False))


def _keep(dirs: paths.Dirs, made: Switch) -> Switch:
    files.write_json(switch_file(dirs), {"on": made.on, "since": made.since,
                                         "names": list(made.names), "source": made.source},
                     private=True)
    return made
