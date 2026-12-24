"""Small files written so that a reader never sees half of one."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


def write_atomic(path: Path | str, data: bytes | str, private: bool = False) -> None:
    """Replace `path` with `data` in one step, creating its directory if needed.

    With `private`, the file is created readable by its owner alone. On Windows the mode bits
    mean nothing; there the per-user directories JobOS writes to are already closed to other
    accounts.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            if private and os.name == "posix":
                os.fchmod(out.fileno(), 0o600)
            elif os.name == "posix":
                os.fchmod(out.fileno(), 0o644)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        _replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _replace(source: str, target: Path) -> None:
    # On Windows a replace fails while another process has the target open, which a reader or a
    # virus scanner may for a moment. A short retry gets past that; elsewhere the first try works.
    for attempt in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 19:
                raise
            time.sleep(0.05)


def private_dir(path: Path | str) -> Path:
    """Make sure `path` is a directory, creating what is missing for its owner alone.

    Recordings, stores and credentials live under such directories. On a computer with several
    accounts nobody else should be able to list or read them. A directory that already exists
    is left as its owner arranged it.
    """
    path = Path(path)
    missing = []
    probe = path
    while not probe.exists():
        missing.append(probe)
        probe = probe.parent
    for directory in reversed(missing):
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            pass   # made by another process in the meantime
    if not path.is_dir():
        raise NotADirectoryError(str(path))
    return path


def write_json(path: Path | str, value: Any, private: bool = False) -> None:
    write_atomic(path, json.dumps(value, indent=2, sort_keys=True) + "\n", private=private)


def read_json(path: Path | str, default: Any = None) -> Any:
    """The file's content, or `default` when it does not exist or is not JSON."""
    try:
        with open(path, encoding="utf-8") as source:
            return json.load(source)
    except (FileNotFoundError, json.JSONDecodeError):
        return default
