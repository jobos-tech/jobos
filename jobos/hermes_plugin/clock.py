"""The clock of a job, by which the tools read and write every time.

A person can set a time zone for a job, and the server knows its rules. The Python that Hermes runs
in can lack a database of time zones. So the server says in numbers from which moment on which
distance from UTC holds, and `given` makes the clock from that. Where the job has no zone, or the
server cannot say how its clock goes, it is this computer's own clock, and `Clock.said` tells which
of the two it is and why.

The rules are those of `jobos.server.clock`, which this directory cannot import where Hermes has it.
This is a copy of them, as far as the tools need them, and a test holds the two to each other. All
of it is reckoned from one function, `Clock.offset`. Clocks are put forward and back, so a day can
have 23 or 25 hours, and a time on the clock can be no moment or two:

- One that comes twice is never written without its offset, and is refused where it is given without
  one (`Twice`).
- One that the day has not is read by the offset that held before the change, as Python does it.
- A day begins with the first moment at which the clock shows its date.
"""

from __future__ import annotations

import contextlib
import os
import time
import zoneinfo
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import pairwise
from typing import Callable

FURTHEST = 15 * 3600
"""No clock is further from UTC than this, and none is changed twice within twice that time. So the
offsets this long before and after a date and time, read as if it were UTC, are the only two by
which it can be shown."""

OWN = "this computer's clock"

LOCALTIME = "/etc/localtime"
"""The rules of this computer's own time zone on Linux and macOS. They need no database."""

_1970 = datetime(1970, 1, 1, tzinfo=timezone.utc)
_DAY, _SECOND = timedelta(days=1), timedelta(seconds=1)


class Twice(ValueError):
    """A time that comes twice was given without its offset. The text says so and has both ways to
    write it."""


def given(job: str, answer: dict | None) -> Clock:
    """The clock of a job, by the server's answer to `GET /v1/owner/jobs/<job>/clock`. `answer` is
    None where the server is older than that question: the time now is then this computer's too."""
    if answer is None:
        return Clock(job, False, f"{OWN}: the JobOS server is older than these tools",
                     time.time(), _own())
    zone, now, offsets = answer["zone"], answer["now"], answer["offsets"]
    if zone is None:
        return Clock(job, False, f"{OWN}: the job has no time zone", now, _own())
    if not answer["known"]:
        return Clock(job, False, f"{OWN}: the JobOS server does not know the rules of {zone}",
                     now, _own())
    moments = [moment for moment, _ in offsets]
    # The first of the offsets holds before its moment too.
    return Clock(job, True, f"the job's clock, {zone}", now,
                 lambda seconds: offsets[max(bisect_right(moments, seconds) - 1, 0)][1])


def _own() -> Callable[[float], int]:
    """The offset of this computer's own clock at a moment, by the zone that the computer has now.

    Python knows the one of the start of its process, which is Hermes's and can run for days. It is
    not told of another, because all that Hermes does goes by it. So the zone is read here. Python's
    own counts where `TZ` is set, and on Windows. For a moment of which there is no local time, as
    on Windows for those before 1970, the offset is that of the first with one."""
    zone = None
    if os.name == "posix" and "TZ" not in os.environ:
        with contextlib.suppress(OSError, ValueError), open(LOCALTIME, "rb") as rules:
            zone = zoneinfo.ZoneInfo.from_file(rules)

    def at(seconds: float) -> int:
        return time.localtime(seconds).tm_gmtoff if zone is None else \
            int(datetime.fromtimestamp(seconds, zone).utcoffset().total_seconds())

    def offset(seconds: float) -> int:
        try:
            return at(seconds)
        except (OSError, OverflowError, ValueError):
            return at(0)

    return offset


def signed(offset: int) -> str:
    """An offset as it stands behind a time, `+HH:MM`, and with its seconds where it has any."""
    return _1970.replace(tzinfo=timezone(timedelta(seconds=offset))).isoformat()[19:]


@dataclass(frozen=True)
class Clock:
    """A clock for the times of a job. Moments are seconds since 1970."""

    job: str
    known: bool                         # whether it is the job's own, and not this computer's
    said: str                           # whose clock it is, as an answer says it in `clock`
    now: float                          # the moment at which the server was asked for it
    offset: Callable[[float], int]      # seconds from UTC at a moment

    def at(self, seconds: float) -> datetime:
        """The date and time that the clock shows at a moment, with the offset of that moment. It is
        counted from 1970, because `datetime.fromtimestamp` refuses some moments on Windows. Raises
        `ValueError` for one of which no calendar has the day."""
        offset = self.offset(seconds)
        try:
            shown = _1970 + timedelta(seconds=seconds) + timedelta(seconds=offset)
        except OverflowError:
            raise ValueError(f"no calendar has a day for the moment {seconds}") from None
        return shown.replace(tzinfo=timezone(timedelta(seconds=offset)))

    def date(self, seconds: float) -> date:
        return self.at(seconds).date()

    def today(self) -> date:
        """The date of now. It stays the same for one answer, also where midnight passes."""
        return self.date(self.now)

    def moments(self, wall: int) -> list[int]:
        """When the clock shows a date and time, which is given in seconds as if it were UTC. That
        is one moment for most, none where the clock is put forward over it, and two in the order
        of time where it comes twice."""
        offsets = dict.fromkeys((self.offset(wall - FURTHEST), self.offset(wall + FURTHEST)))
        return [wall - offset for offset in offsets if self.offset(wall - offset) == offset]

    def written(self, seconds: float, form: str = "%Y-%m-%d %H:%M:%S") -> str:
        """A moment as the clock shows it, in `form`. Its offset stands behind a time that comes
        twice, with a blank between them."""
        offset = self.offset(seconds)
        twice = len(self.moments(int(seconds) + offset)) > 1
        return self.at(seconds).strftime(form) + (f" {signed(offset)}" if twice else "")

    def moment(self, text: str) -> float:
        """The moment of a date and time by this clock, or with an offset of its own.

        A time that is written without a fraction names a second, and is an `int`. One with a
        fraction, also with `.000`, names an exact moment, and is a `float`: to the thousandth,
        without what is written after that. Raises `Twice` for a time that comes twice, and another
        `ValueError` for a text that is no date and time."""
        typed = datetime.fromisoformat(text)
        exact = "." in text or "," in text
        found = self._meant(typed)
        if len(found) > 1:
            shown = typed.isoformat(
                timespec="milliseconds" if exact else "seconds" if typed.second else "minutes")
            day, _, at = shown.partition("T")
            raise self._twice(at, day, shown, found)
        return found[0] + typed.microsecond // 1000 / 1000 if exact else found[0]

    def within(self, text: str, first: float, last: float) -> int:
        """The moment of a time without its day, such as 10:26:41, that lies between two others, as
        in a meeting. It has its offset behind it where it comes twice between them. Raises `Twice`
        where that is missing, and another `ValueError` for a time that does not lie there, for one
        that lies there on more than one day, and for a text that is no time."""
        found, day = [], self.date(first) - _DAY
        while day <= self.date(last) + _DAY:
            try:
                typed = datetime.fromisoformat(f"{day}T{text}")
            except ValueError:
                raise ValueError(f"{text!r} is not a time like 10:26:41") from None
            # A line of a transcript has the second in which somebody began to speak.
            there = [moment for moment in self._meant(typed) if int(first) <= moment <= last]
            if len(there) > 1:
                raise self._twice(text, day, text, there)
            # A time of a day that the clock skips is read as the same moment as that of the next.
            found += [moment for moment in there if moment not in found]
            day += _DAY
        if len(found) == 1:
            return found[0]
        between = " and ".join(self.written(one, "%Y-%m-%dT%H:%M:%S") for one in (first, last))
        raise ValueError(f"{text} comes on more than one day between {between}" if found else
                         f"{text} is not between {between} by {self.whose}")

    def _meant(self, typed: datetime) -> list[int]:
        """The moments, to the second, that a date and time can mean: two for one that comes twice
        and has no offset, and one for every other."""
        whole = typed.replace(microsecond=0)
        if typed.tzinfo is not None:
            return [(whole - _1970) // _SECOND]
        wall = (whole.replace(tzinfo=timezone.utc) - _1970) // _SECOND
        return self.moments(wall) or [wall - self.offset(wall - FURTHEST)]

    def _twice(self, at: str, day: object, shown: str, moments: list[int]) -> Twice:
        first, second = (shown + signed(self.offset(moment)) for moment in moments)
        return Twice(f"{at} comes twice on {day} by {self.whose}: write {first} for the first "
                     f"or {second} for the second")

    @property
    def whose(self) -> str:
        """Whose clock it is, for a sentence."""
        return f"{self.job}'s clock" if self.known else OWN

    def day(self, day: date) -> tuple[int, int]:
        """The first second of a day, and that of the next one."""
        wall = (day - _1970.date()).days * 86400        # its 0:00 as if it were UTC
        return self._begins(wall), self._begins(wall + 86400)

    def _begins(self, wall: int) -> int:
        """The first moment of the day whose 0:00 is `wall`."""
        moments = self.moments(wall)
        if moments:
            return moments[0]
        # The clock was put forward over midnight, and the day begins with that change. Midnight
        # would lie before the change by the later offset, and not before it by the earlier one.
        return self._turn(wall - self.offset(wall + FURTHEST), wall - self.offset(wall - FURTHEST))

    def turns(self, first: int, last: int) -> list[int]:
        """The moments between two others at which the offset becomes another, in the order of
        time. A change at `first` or at `last` cuts nothing in between and is none of them."""
        steps = [*range(first, last, 2 * FURTHEST), last]
        found = [self._turn(begin, end) for begin, end in pairwise(steps)
                 if self.offset(begin) != self.offset(end)]
        return [turn for turn in found if turn < last]

    def _turn(self, first: int, last: int) -> int:
        """The first moment after `first` with another offset than the one there. `last` has
        another."""
        before = self.offset(first)
        while last - first > 1:
            middle = (first + last) // 2
            if self.offset(middle) == before:
                first = middle
            else:
                last = middle
        return last
