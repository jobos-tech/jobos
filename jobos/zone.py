"""The time zone of this computer, for the programs that run for days.

Whoever travels changes it, and many a desktop does that by itself. Python asks for it once, as a
program starts, and reckons each local time by that one until the program ends. The icon then says
that a pause lasts until an hour that has long passed by the clock beside it. So the icon, the
recorder and the server ask again (`read_anew`): at the head of each of their passes, and where a
clock is made for an answer.
"""

from __future__ import annotations

import time


def read_anew() -> None:
    """Have each local time that this process reckons from now on go by the zone that the computer
    has now. Where somebody has set `TZ` for the program they mean that zone, and it stays.

    This takes some millionths of a second where the zone is the same. A thread that reckons a time
    at this moment gets it by the one zone or by the other, and never by a half of each: Python lets
    no other thread go on meanwhile, and the C library has a lock around both."""
    if hasattr(time, "tzset"):
        time.tzset()
        return
    # Windows, where Python reckons by the C library as well and gives this function of it no name.
    import ctypes

    ctypes.PyDLL("ucrtbase")._tzset()
