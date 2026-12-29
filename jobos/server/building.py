"""Building: a stretch of a recorded day as video files that a person can take with him.

A picture can be cut where one of its pictures stands for itself, which is a key frame, and
nowhere else without encoding it anew. So a file begins with the last key frame at or before its
stretch, and that moment is read from the recording before anything is built (`cut`).

A paired computer decides what bytes an archived file holds. Every one is therefore given to a
program as Matroska and as an input of its own (`archive.ffmpeg_input`).

A build runs ffmpeg for minutes in a server that goes on recording beside it. So no program of a
build may outlast it, fill the disk or keep it waiting. Every one is started by one function,
which ends it with the build (`worked`).
"""

from __future__ import annotations

import contextlib
import logging
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from jobos import programs, talk
from jobos.server import play
from jobos.server.archive import Archive, ffmpeg_input

log = logging.getLogger("jobos.server")

POLL = 0.2
"""Seconds between two looks at a program that runs."""

LOOK_BYTES = 4 * 1000 ** 2
"""How much a program may write that says what a file holds. The times of the pictures of five
minutes are about 60 KB."""

CUT_SECONDS = 10
"""How far before its stretch a file may begin."""

_NOTHING = "nothing of that time is left to build it from"


class BuildError(Exception):
    """A build that made nothing. `code` is a stable word for the caller, and the text is a
    sentence for the person."""

    def __init__(self, code: str, message: str, **more):
        super().__init__(message)
        self.code = code
        self.more = more


def cut(archive: Archive, job: str, picture: dict, first: int, ffmpeg: str) -> float:
    """The moment at which a file begins whose stretch begins at `first`: the last key frame at or
    before it in `picture`, the first picture recording of the stretch, as a row of `segments`.
    Where that recording itself begins later, it is its first key frame.

    Raises `BuildError`. `nothing` says that the recording holds nothing of the stretch: it had
    ended before, which only the file knows where its computer never said so, or it cannot be
    read. The recording after it is the first one then. `no_cut` says that the key frame lies more
    than `CUT_SECONDS` before the stretch. Its `more` has the two nearest whole seconds from which
    a stretch can begin there, `before` and `after`, and `after` is None where the recording has
    no key frame that follows. The errors of `worked` can come as well.
    """
    # What ffprobe writes there are times, and nothing of a picture or a sound.
    with tempfile.TemporaryDirectory(prefix="jobos-cut-", ignore_cleanup_errors=True) as where:
        second = _Build(archive, job, Path(where), ffmpeg, lambda: False).begins(picture, first)
    if second is None:
        raise BuildError("nothing", _NOTHING)
    return picture["start"] + second


class _Build:
    """The programs of one build, and the directory `where` that it has for itself."""

    def __init__(self, archive: Archive, job: str, where: Path, ffmpeg: str,
                 gone: Callable[[], bool]):
        self.archive, self.job, self.where, self.gone = archive, job, where, gone
        self.ffprobe = _from_anywhere(programs.ffprobe_for(ffmpeg))

    def told(self, *words: str) -> str:
        """What ffprobe writes when it is asked with these words, and nothing where it fails, as
        over a file that it cannot read."""
        status = worked([self.ffprobe, "-v", "error", *words], self.where, play.PROBE_SECONDS,
                        _taken(self.where) + LOOK_BYTES, self.gone)
        return (self.where / "out").read_text("utf-8", "replace") if status == 0 else ""

    def begins(self, picture: dict, first: int) -> float | None:
        """The second of a picture recording at which a file begins whose stretch begins at
        `first`, and None where the recording holds nothing of the stretch (`cut`)."""
        path = self.archive.path(self.job, picture["client"], picture["name"])
        told = self.told(*ffmpeg_input(path), "-select_streams", "v:0", "-show_entries",
                         "packet=pts_time,flags", "-of", "csv=p=0")
        times, keys = [], []
        for line in told.splitlines():
            moment, _, flags = line.partition(",")
            with contextlib.suppress(ValueError):       # a packet that has no time
                times.append(float(moment))
                if flags.startswith("K"):
                    keys.append(times[-1])
        # ffmpeg counts the seconds of a piece from the first picture on, wherever that lies.
        begin, asked = min(times, default=0.0), first - picture["start"]
        keys = [key - begin for key in keys]
        if not keys or max(times) - begin < asked:
            return None
        before = max((key for key in keys if key <= asked), default=None)
        if before is None:
            return min(keys)
        if asked - before > CUT_SECONDS:
            after = min((key for key in keys if key > asked), default=None)
            raise BuildError(
                "no_cut", f"the picture cannot be cut within {CUT_SECONDS} seconds before that "
                          "moment", before=math.ceil(picture["start"] + before),
                after=None if after is None else math.ceil(picture["start"] + after))
        return before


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


def _from_anywhere(program: str) -> str:
    """How to start a program from another directory than the server's. A setting can name it by a
    path that begins there."""
    return os.path.abspath(program) if os.path.dirname(program) else program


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
