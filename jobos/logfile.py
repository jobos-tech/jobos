"""A log file for a program that was started without a terminal.

What starts a program at login gives it no terminal. Under `pythonw` on Windows such a program
has no standard output and no standard error at all: `sys.stdout` and `sys.stderr` are None,
`print` does nothing, and the lines of the log go nowhere. `replace_missing` puts a file in the
place of the missing streams, so that the run can still be read afterward.

The file is kept from growing without bound. At `LIMIT` bytes it becomes the one older file,
`NAME.1`, and a new file is begun, so a log takes about twice the limit at most.

A program that was given the file notes the number of its process beside it, in `NAME.pid`,
and `writer` reads that back. A program that a person started in a terminal notes nothing, so
the two can be told apart later, which the system itself does not do on Windows.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from pathlib import Path

from jobos import files

LIMIT = 1024 ** 2
"""Bytes at which a log file is put aside and a new one begun. A server or a recorder writes
a few hundred kilobytes on a day."""


class Log(io.TextIOBase):
    """A text stream that adds to the file at `path`, each write at once, and puts the file
    aside when it has reached `limit` bytes.

    The file is put aside between two lines only: `print` and a traceback hand a line over in
    pieces, and a line should be whole in one file.
    """

    def __init__(self, path: Path | str, limit: int = LIMIT) -> None:
        self.path, self.limit = Path(path), limit
        self.older = self.path.with_name(self.path.name + ".1")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._file = open(self.path, "ab")
        self._whole = True      # whether what was written last ended a line

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if not text:
            return 0
        with self._lock:
            if self._whole and self._file.tell() >= self.limit:
                self._begin_anew()
            self._file.write(text.encode("utf-8", "replace"))
            # At once: a program that is ended from outside closes nothing.
            self._file.flush()
            self._whole = text.endswith("\n")
        return len(text)

    def _begin_anew(self) -> None:
        self._file.close()
        try:
            files.patiently(os.replace, self.path, self.older)
        except OSError:
            # Another program has the file open, which keeps Windows from renaming it. It is
            # emptied where it is instead, so that the bound holds.
            pass
        self._file = open(self.path, "wb")

    def close(self) -> None:
        if not self.closed:
            super().close()
            self._file.close()


def replace_missing(path: Path | str) -> Log | None:
    """Give a program that has no standard error the log file at `path` in its place, and in
    the place of a standard output that is missing too.

    Returns the log, or None when nothing was changed: the program has a standard error, or
    the file cannot be opened, which must not end a program that could not even say so. Call
    it before anything is set up that writes to the standard error, such as logging.
    """
    if sys.stderr is not None:
        return None
    try:
        log = Log(path)
    except OSError:
        return None
    sys.stderr = log
    if sys.stdout is None:
        sys.stdout = log
    try:
        files.write_atomic(_note(path), f"{os.getpid()}\n")
    except OSError:
        pass
    return log


def writer(path: Path | str) -> int | None:
    """The number of the process that was last given the log at `path` in the place of a
    missing standard error; None when there was none. That process may have ended since."""
    try:
        return int(_note(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _note(path: Path | str) -> Path:
    path = Path(path)
    return path.with_name(path.name + ".pid")
