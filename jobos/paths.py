"""Where JobOS keeps its files on each system.

Three directories, because their contents are treated differently:

- `config`: settings and credentials. Small; worth a backup.
- `data`: recordings and the stores built from them. Large.
- `state`: logs, flags and caches. Can be lost without losing work.

Setting `JOBOS_HOME` puts all three under one directory. That is how a second, separate copy of
JobOS runs on one account, and how the tests keep away from a real installation.
"""

from __future__ import annotations

import errno
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Dirs:
    config: Path
    data: Path
    state: Path


def dirs(
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
    home: Path | str | None = None,
) -> Dirs:
    """The directories for this account. The arguments exist for tests; callers pass none."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform

    root = env.get("JOBOS_HOME")
    if root:
        return _under(Path(root).expanduser().absolute())

    home = Path(home) if home is not None else Path.home()
    if platform == "win32":
        # Local, not roaming: recordings must not follow the account to other computers.
        local = env.get("LOCALAPPDATA")
        return _under((Path(local) if local else home / "AppData" / "Local") / "JobOS")
    if platform == "darwin":
        return _under(home / "Library" / "Application Support" / "JobOS")

    def xdg(variable: str, default: str) -> Path:
        value = env.get(variable)
        # The XDG specification says a relative path here is invalid and must be ignored.
        return Path(value) if value and os.path.isabs(value) else home / default

    return Dirs(
        config=xdg("XDG_CONFIG_HOME", ".config") / "jobos",
        data=xdg("XDG_DATA_HOME", ".local/share") / "jobos",
        state=xdg("XDG_STATE_HOME", ".local/state") / "jobos",
    )


def prepare(found: Dirs) -> Dirs:
    """Create the three directories, each for its owner alone, and return them.

    Raises `OSError` for one that cannot be made or is no directory. The error names that
    one, also where the system refused a directory above it: a person can tell it from the
    place that they gave.
    """
    from jobos import files

    for directory in (found.config, found.data, found.state):
        try:
            if not os.path.exists(directory.anchor):
                # A drive that Windows does not have. `private_dir` looks upward for a
                # directory that exists, and above the root of a drive is that root again.
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
            files.private_dir(directory)
        except OSError as error:
            # What is there and is no directory is refused by `private_dir` and not by the
            # system, so that error has no number and no words of the system.
            number = error.errno or errno.ENOTDIR
            raise OSError(number, error.strerror or os.strerror(number),
                          str(directory)) from error
    return found


_TEMPORARY = re.compile(r"\.[a-z0-9_]{8}\.tmp\Z")
"""What follows a file's name in that of the file which `files.write_atomic` writes first and
then moves into its place."""


def refused(error: OSError) -> str | None:
    """What a person is told of a file or a directory that the system has refused with
    `error`: its path and the system's words. None for an error that names no path, as that of
    a connection does, which says too little without its traceback.

    A file that was to be replaced is named, and not the temporary one beside it.
    """
    try:
        path = os.fsdecode(error.filename)
    except TypeError:
        return None
    return f"{_TEMPORARY.sub('', path)} cannot be used: {error.strerror}"


def is_one_place(one: Path, other: Path) -> bool:
    """Whether two paths lead to one place, which need not be there: a link can be on the way, and
    a disk can take two spellings for one name."""
    if os.path.realpath(one) == os.path.realpath(other):
        return True
    try:
        return os.path.samefile(one, other)
    except OSError:
        return one.name == other.name != "" and is_one_place(one.parent, other.parent)


def _under(root: Path) -> Dirs:
    return Dirs(config=root / "config", data=root / "data", state=root / "state")
