"""Small files written so that a reader never sees half of one."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

WINDOWS = os.name == "nt"

PATIENCE = 20
"""How often an action that Windows refuses is tried again, a tenth of a second apart."""


def patiently(action: Callable[..., Any], *arguments: Any) -> Any:
    """`action(*arguments)`, tried again for two seconds while Windows refuses it.

    Windows does not replace or remove a file, and at times does not open one, while another
    program has it open: a reader of the same file, a virus scanner, the search index. That is
    over after a moment. Other systems do not refuse for this reason, so there the action runs
    once.
    """
    for _ in range(PATIENCE if WINDOWS else 0):
        try:
            return action(*arguments)
        except PermissionError:
            time.sleep(0.1)
    return action(*arguments)


def remove(path: Path | str) -> bool:
    """Delete a file. False when there was none."""
    try:
        patiently(os.unlink, path)
    except FileNotFoundError:
        return False
    return True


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
        patiently(os.replace, temporary, path)   # after the close: Windows renames no open file
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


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
    """The file's content, or `default` when it does not exist or is not JSON. A file that
    is not text in UTF-8 is not JSON either.

    A byte order mark in front of the text is read past. Editors and shells on Windows put
    one there, and such a file holds what the person wrote.
    """
    try:
        return json.loads(patiently(Path(path).read_text, "utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return default
