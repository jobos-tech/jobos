"""A computer whose time zone is changed while a program runs on it, for the tests of the programs
that run for days.

A test does not change the zone of the computer that it runs on. The C library, by which Python
reckons a local time, takes the zone from the variable `TZ` where there is one, and asks for that at
the same moments as for the computer's own: as the program starts, and when it is told to
(`jobos.zone`). So a `TZ` that was changed behind the back of the library is to a program what the
new zone of its computer is.

The library of macOS looks at `TZ` for each time. What is tested with this holds there in any case.
"""

import contextlib
import os
import time
from calendar import timegm
from unittest import mock

from jobos import zone

HOME, AWAY = "XXX+8", "XXX-9:30"
"""The zones before and after the journey: eight hours behind UTC, and nine and a half before it. No
place has either name."""

MOMENT = timegm((2026, 3, 14, 18, 15, 0))
BEFORE, AFTER = "2026-03-14 10:15", "2026-03-15 03:45"
"""A moment, and what a clock shows for it in each of the two."""


def shown() -> str:
    """What this process takes for the date and time of `MOMENT` at present."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(MOMENT))


@contextlib.contextmanager
def journey():
    """This process has started in `HOME`. The block gets what takes the computer to `AWAY`, which
    the process does not notice by itself."""
    def travels() -> None:
        os.environ["TZ"] = AWAY

    try:
        with mock.patch.dict(os.environ, {"TZ": HOME}):
            zone.read_anew()
            yield travels
    finally:
        zone.read_anew()
