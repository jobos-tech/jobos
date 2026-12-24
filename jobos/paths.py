"""Where JobOS keeps its files on each system.

Three directories, because their contents are treated differently:

- `config`: settings and credentials. Small; worth a backup.
- `data`: recordings and the stores built from them. Large.
- `state`: logs, flags and caches. Can be lost without losing work.

Setting `JOBOS_HOME` puts all three under one directory. That is how a second, separate copy of
JobOS runs on one account, and how the tests keep away from a real installation.
"""

from __future__ import annotations

import os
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
    """Create the three directories, each for its owner alone, and return them."""
    from jobos import files

    for directory in (found.config, found.data, found.state):
        files.private_dir(directory)
    return found


def _under(root: Path) -> Dirs:
    return Dirs(config=root / "config", data=root / "data", state=root / "state")
