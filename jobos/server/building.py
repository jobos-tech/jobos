"""Building: a stretch of a recorded day as video files that a person can take with him.

A build runs ffmpeg for minutes in a server that goes on recording beside it. So no program of a
build may outlast it, fill the disk or keep it waiting. Every one is started by one function,
which ends it with the build (`worked`).
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Callable

from jobos import programs, talk

log = logging.getLogger("jobos.server")

POLL = 0.2
"""Seconds between two looks at a program that runs."""


class BuildError(Exception):
    """A build that made nothing. `code` is a stable word for the caller, and the text is a
    sentence for the person."""

    def __init__(self, code: str, message: str, **more):
        super().__init__(message)
        self.code = code
        self.more = more


def worked(command: list[str], where: Path, seconds: float, most: int,
           gone: Callable[[], bool]) -> int:
    """Run a program to its end and return its status. Its input is empty, and what it writes to
    its two outputs goes into the files `out` and `said` in `where`, which is its current
    directory.

    Five times a second it is asked whether the program is still wanted. It is not once `gone`
    says that nobody waits for the build any more (`gone`), once `seconds` are over (`timeout`),
    or once the files in `where` take more than `most` bytes (`too_large`), also where it has
    ended by then: each is a `BuildError` with that code. No pipe leads to the program, so one
    that stops writing, writes without end or fills its error output does not keep this waiting.

    On every way out the program has ended, with all that it started itself, as the real ffmpeg
    behind the small one that a package manager for Windows puts on the `PATH`.
    """
    if gone():
        raise _unwanted()
    with open(where / "out", "wb") as out, open(where / "said", "wb") as said:
        try:
            process = subprocess.Popen(command, cwd=where, stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=said, start_new_session=True, **programs.quiet())
        except FileNotFoundError:
            raise BuildError("no_ffmpeg", "ffmpeg was not found on the server") from None
        deadline = time.monotonic() + seconds
        try:
            while True:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(POLL)
                if gone():
                    raise _unwanted()
                if _taken(where) > most:
                    raise BuildError("too_large", "the file grew larger than it can be")
                if process.returncode is not None:
                    break
                if time.monotonic() >= deadline:
                    raise BuildError("timeout", "ffmpeg took too long over a part of it")
        finally:
            if process.returncode is None:
                talk.end_with_all(process)
    if process.returncode != 0:
        log.info("%s ended with status %s: %s", Path(command[0]).name, process.returncode,
                 _last_words(where))
    return process.returncode


def _unwanted() -> BuildError:
    return BuildError("gone", "nobody waits for the file any more")


def _taken(where: Path) -> int:
    """How many bytes the files in a directory take. Each file is asked itself: the listing of a
    directory of Windows has an old size for one that is being written."""
    taken = 0
    for name in os.listdir(where):
        with contextlib.suppress(OSError):      # it has gone since
            taken += os.stat(where / name).st_size
    return taken


def _last_words(where: Path) -> str:
    """The last line that a program wrote to its error output, as far as a log has room for it."""
    with open(where / "said", "rb") as said:
        said.seek(max(0, os.fstat(said.fileno()).st_size - 4096))
        lines = said.read().decode("utf-8", "replace").strip().splitlines()
    return lines[-1][:200] if lines else "it said nothing"
