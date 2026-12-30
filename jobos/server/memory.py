"""What the server's passes do on Linux so that a computer with little memory keeps its desktop and
its records.

A process that reads the screens or writes down what is said in calls loads a recognizer and takes
several hundred megabytes. Where a computer has little memory and no swap, that can be more than is
left beside a browser. Linux then ends the process whose memory counts the most, which can be a
part of the desktop as well as one of JobOS.

So each of these processes has Linux end it before anything else (`end_first`).

Windows and macOS make their swap larger by themselves when the memory runs short. They have none of
the files that are read here, and nothing here does anything there.
"""

from __future__ import annotations

from pathlib import Path

ENDED_FIRST = 800
"""How much a process that loads a recognizer adds to what Linux ends processes by, in thousandths
of the computer's whole memory. Programs of the desktop have 100 to 300 there, and 1000 is the
most. What such a process starts has the same number."""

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
