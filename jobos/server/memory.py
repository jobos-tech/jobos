"""What the server's passes do on Linux so that a computer with little memory keeps its desktop and
its records.

A process that reads the screens or writes down what is said in calls loads a recognizer and takes
several hundred megabytes. Where a computer has little memory and no swap, that can be more than is
left beside a browser. Linux then ends the process whose memory counts the most, which can be a
part of the desktop as well as one of JobOS.

So each of these processes has Linux end it before anything else (`end_first`). It is started only
where the memory that it needs is free (`Room`). Where the memory runs out all the same, because
Linux has ended one or gives it no more (`shortage`), the next one is started a quarter of an hour
later at the earliest (`AFTER`). Nothing is lost by waiting, because the recordings stay in the
archive, and what waits says so (`waits`).

What is free of the swap counts as free memory (`free`). On a computer that has swap Linux writes to
it before it ends a program, so the passes go on there although other programs fill the memory.

Windows and macOS make their swap larger by themselves when the memory runs short. They have none of
the files that are read here, and nothing here does anything there.
"""

from __future__ import annotations

import contextlib
import errno
import os
import threading
from pathlib import Path
from typing import Iterator

ENDED_FIRST = 800
"""How much a process that loads a recognizer adds to what Linux ends processes by, in thousandths
of the computer's whole memory. The programs of a desktop with Xfce on Debian 13 had from 0 to 233
there, and 1000 is the most. What such a process starts has the same number."""

OWN = Path("/proc/self/oom_score_adj")
"""Where Linux keeps that number of the process which asks. No other system has the file."""


def end_first() -> None:
    """Have Linux end this process, and what it starts from now on, before the others where the
    memory runs out. A process may raise its number and not lower it again, so one that is higher
    already stays. Where the system does not take it, the process works as it is."""
    try:
        if int(OWN.read_text()) < ENDED_FIRST:
            OWN.write_text(str(ENDED_FIRST))
    except (OSError, ValueError):
        pass


GIGABYTE = 1_000_000_000

INFO = Path("/proc/meminfo")
"""Where Linux says how much memory there is, and how much of it is free."""

LITTLE = 6 * GIGABYTE
"""With less memory than this, and no swap, a computer can have too little for a recognizer beside a
browser. One that is sold with 4 GB says that it has a little more than 4 billion bytes."""

AFTER = 900.0
"""For how many seconds no process is started after the memory has run out. What took it is seldom
over at once, and each try costs the person's programs what they have in it."""

LOOK = 20.0
"""Seconds from one look at the memory to the next while a recording waits for it."""

SHORT = 75
"""The status of a process that was given no memory, or of which Linux has ended a program for want
of it, such as the ffmpeg that it had started. A process that is ended itself has the number of the
signal."""

KILLED = -9


class Short(Exception):
    """The memory ran out: this process was given none (`shortage`), or Linux has ended a program
    that it waited for. That is no fault of the recording."""


@contextlib.contextmanager
def shortage() -> Iterator[None]:
    """Raise `Short` in the place of an error which says on Linux that there is no memory left: a
    `MemoryError`, an `ENOMEM`, or another one that was raised because of one of them, as by an
    engine that could not load its model."""
    try:
        yield
    except Exception as error:
        cause: BaseException | None = error if figures() else None
        while cause is not None:
            if isinstance(cause, MemoryError) or getattr(cause, "errno", None) == errno.ENOMEM:
                raise Short from None
            cause = cause.__context__
        raise


def figures() -> dict[str, int]:
    """What Linux says of the memory, in bytes under its own names, such as `MemAvailable`: what a
    new process can have without anything being written to the swap. Empty on every other system,
    and where the file is not as expected."""
    found = {}
    try:
        for row in INFO.read_text().splitlines():
            name, _, amount = row.partition(":")
            if amount.endswith(" kB"):
                found[name] = 1024 * int(amount.split()[0])
    except (OSError, ValueError):
        return {}
    return found


def free() -> int | None:
    """How many bytes the programs of this computer can still take before Linux has to end one: what
    is free of the memory and of the swap. None where the system does not tell."""
    told = figures()
    if "MemAvailable" not in told:
        return None
    return told["MemAvailable"] + told.get("SwapFree", 0)


def little() -> int | None:
    """How many bytes of memory this computer has where they are so few that a recording can wait
    long for what a recognizer needs: fewer than `LITTLE`, and no swap. None on every other
    computer, and where the system does not tell."""
    told = figures()
    if told.get("SwapTotal") or not 0 < told.get("MemTotal", 0) < LITTLE:
        return None
    return told["MemTotal"]


def was_ended(status: int | None) -> bool:
    """Whether a program that ended with this status was ended by Linux for want of memory, as far
    as the status tells: nothing else in JobOS ends one in that way and goes on. Always False on
    another system."""
    return status in (KILLED, SHORT) and bool(figures())


def _has(pid: int | None) -> int:
    """How many bytes of the memory a process has now, 0 where that cannot be told."""
    try:
        return (int(Path(f"/proc/{pid}/statm").read_text().split()[1])
                * os.sysconf("SC_PAGE_SIZE"))
    except (OSError, ValueError, IndexError):
        return 0


class Room:
    """The memory of the computer as the passes of one server share it. Each asks for what its
    process needs before it starts one (`takes`), and gives it back when that has ended.

    The passes start together as a rule, because the picture and the sound of a period arrive in the
    same moment. A process has next to nothing of its memory then, and the other pass would find it
    free. So what a process that runs may still take is not free for another one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # By the pass: what its process takes at the most, and the number of the process.
        self._held: dict[str, tuple[int, int | None]] = {}

    def takes(self, who: str, need: int) -> int | None:
        """Hold `need` bytes for the process that the pass `who` starts next. Returns None where
        they are free or the system does not tell, and otherwise how many bytes are free. Nothing is
        held then."""
        with self._lock:
            left = free()
            if left is None:
                return None
            for other, (most, pid) in self._held.items():
                if other != who:
                    left -= max(0, most - _has(pid))
            if left < need:
                return max(0, left)
            self._held[who] = need, None
            return None

    def began(self, who: str, pid: int) -> None:
        """Note the process for which `who` holds memory."""
        with self._lock:
            if who in self._held:
                self._held[who] = self._held[who][0], pid

    def gives_back(self, who: str) -> None:
        """Hold nothing more for `who`, whose process has ended or was not started."""
        with self._lock:
            self._held.pop(who, None)


def waits(what: str, need: int, left: int | None = None) -> str:
    """The sentence that says what a recording waits for: that `need` bytes are free for `what` is
    done with it, of which `left` are now. Without that number the memory has just run out."""
    needs = f"and {what} needs {need / GIGABYTE:.1f} GB"
    if figures().get("SwapTotal"):
        needs = f"its swap included, {needs}"
    if left is not None:
        return (f"The server goes on when there is more memory: {_tenths(left)} GB of it are free "
                f"on this computer, {needs}.")
    return ("The memory of this computer ran out, and the server tries again a quarter of an hour "
            f"later at the earliest: {_tenths(free() or 0)} GB of it were free after that, "
            f"{needs}.")


def _tenths(amount: int) -> str:
    """Bytes as gigabytes, rounded down, so that what is not enough does not read as enough."""
    return f"{amount * 10 // GIGABYTE / 10:.1f}"
