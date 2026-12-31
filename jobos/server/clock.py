"""The clock of a job: which moment a date and time is, when a day begins and which hours it has,
and how a moment is written.

`of` gives it: by the rules of the time zone that somebody set for the job (`job_settings`), and by
this computer's own clock where the job has none. Where this computer does not know the rules of the
zone, it is this computer's own clock as well, and `Clock.said` says so.

All of it is reckoned from one function, `Clock.offset`, which says how far the clock is from UTC at
a moment. Clocks are put forward and back, so a day can have 23 or 25 hours, and a time on the clock
can be no moment or two:

- One that comes twice is never written without its offset, and is refused where somebody types it
  without one. A command that deletes by the wrong one of two hours takes what was to be kept.
- One that the day has not is read by the offset that held before the change, as Python does it.
  What is printed for it then is the time that the clock did show.
- A day begins with the first moment at which the clock shows its date. That is no midnight where
  the clock is put forward over it, and the first of two where midnight comes twice.

A time zone is known by its name in the IANA database (`checked`). Python has the rules of a zone
from the system's copy of it or, where that lacks the name, from the package `tzdata`, which is
installed with JobOS. Windows has no copy for it, and some systems leave out the older names, which
a browser can still give. A JobOS that runs from a checkout can have neither, and then it knows
`UTC` alone.
"""

from __future__ import annotations

import re
import time
import zoneinfo
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from itertools import pairwise
from typing import Callable

from jobos.server import engines
from jobos.zone import read_anew

FURTHEST = 15 * 3600
"""No clock is further from UTC than this, and none is changed twice within twice that time. So the
offsets this long before and after a date and time, read as if it were UTC, are the only two by
which it can be shown."""

_1970 = datetime(1970, 1, 1, tzinfo=timezone.utc)

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}")


_ALONE = re.compile("([01]?[0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9]([.,][0-9]+)?)?")


def on_day(text: str, day: date) -> str:
    """What somebody typed for a moment, with `day` in front of a time that stands alone, such as
    14:00 or 9:30:15."""
    return f"{day}T{'0' if text[1] == ':' else ''}{text}" if _ALONE.fullmatch(text) else text


def typed_day(text: str, today: date) -> date:
    """The day that somebody typed: its date, or `today` or `yesterday`. `today` is the day by the
    clock that the answer goes by. Raises `ValueError` with a sentence for what is no day."""
    yesterday = today - timedelta(days=1)
    try:
        return {"today": today, "yesterday": yesterday}.get(text) or date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"not a day: {text} (try {yesterday})") from None


def to_come(today: date, given: dict[str, str | None]) -> ValueError:
    """The refusal of a time that was typed without its day and is still to come today. `given` has
    the options of the command that take a moment, the one of that time first, each with what was
    typed: the sentence has them as they are typed for yesterday."""
    line = [f"{option} {on_day(text, today - timedelta(days=1))}"
            for option, text in given.items() if text is not None]
    return ValueError(f"{[*given.values()][0]} is still to come today. For yesterday type "
                      f"{' '.join(line)}")


def named(name: str) -> str:
    """`name` if it has the form of a time zone's name. Raises `ValueError` with a sentence else.

    The rules of a zone lie in a file of that name. So the form is asked before each look-up, on
    every system and also for a name that the records hold, and no text leads to another file."""
    if len(name) > 64 or not _NAME.fullmatch(name):
        raise _no_zone(name)
    return name


def checked(name: str) -> tuple[str, bool]:
    """The time zone `name` as it is kept, and whether this computer knows its rules. Raises
    `ValueError` with a sentence for a name that cannot be one, and for one that the database here
    does not have. Without a database every other name is kept as it was given."""
    wanted = named(name).lower()
    if wanted == "utc":
        return "UTC", True
    zones = {zone.lower(): zone for zone in _database()}
    if zones and wanted not in zones:
        raise _no_zone(name)
    return zones.get(wanted, name), bool(zones)


def _no_zone(name: str) -> ValueError:
    return ValueError(f"no time zone is called {name}; names look like UTC or Region/City")


def _database() -> set[str]:
    """The names of the zones whose rules this computer has, none where it has no database."""
    # Some Pythons count `localtime` among them, which is this computer's own setting.
    return zoneinfo.available_timezones() - {"localtime"}


def of(store, job: str) -> Clock:
    """The clock of a job, whose settings `store` holds: the server's records."""
    return by_zone(job, store.job_settings.all(job)["zone"])


def by_zone(job: str, name: str | None) -> Clock:
    """The clock of a job whose time zone is `name`, None for a job without one. This is for who has
    that name and not the records. This computer's own clock goes by the zone that it has now, also
    in a server that was started in another one."""
    rules = _rules(name) if name else None
    if rules is None:
        read_anew()
    return Clock(job, name, rules is not None, rules or _own)


def answer(store, job: str, now: float) -> dict:
    """The clock of a job as `GET /v1/owner/jobs/<job>/clock` answers, for a program that has no
    database of time zones of its own: the zone, whether its rules are known here, the time now, and
    under `offsets` from which moment on which offset holds. They go from the first day of the year
    in which the job was added to the last day of next year, and the first of them holds before that
    too. There are none where the job goes by this computer's own clock."""
    by, offsets = of(store, job), []
    if by.known:
        first, _ = by.day(date(by.date(store.job(job)["created_at"]).year, 1, 1))
        _, last = by.day(date(by.date(now).year + 1, 12, 31))
        offsets = [[moment, by.offset(moment)] for moment in (first, *by.turns(first, last))]
    return {"zone": by.name, "known": by.known, "now": now, "offsets": offsets}


def _rules(name: str) -> Callable[[float], int] | None:
    """The offset at a moment by the rules of a zone, None where they are not known here."""
    if name == "UTC":
        return lambda seconds: 0
    try:
        zone = zoneinfo.ZoneInfo(named(name))
    except Exception:
        # The name has not the form of one, no database here has the zone, or its file is damaged.
        return None
    return lambda seconds: int(_in(zone, seconds).utcoffset().total_seconds())


def _own(seconds: float) -> int:
    """The offset of this computer's own clock at a moment. For a moment of which the system gives
    no local time, as Windows for those before 1970, it is that of the first with one."""
    try:
        return time.localtime(seconds).tm_gmtoff
    except (OSError, OverflowError, ValueError):
        return time.localtime(0).tm_gmtoff


def _in(zone: tzinfo, seconds: float) -> datetime:
    """The date and time of a zone at a moment. It is counted from 1970, because
    `datetime.fromtimestamp` refuses some moments on Windows. Raises `ValueError` for a moment that
    lies before the year 1 or after the year 9999 in the zone or by UTC."""
    try:
        return (_1970 + timedelta(seconds=seconds)).astimezone(zone)
    except OverflowError:
        raise ValueError(f"no calendar has a day for the moment {seconds}") from None


def _signed(offset: int) -> str:
    """An offset as it stands behind a time, `+HH:MM`, and with its seconds where it has any."""
    return _1970.replace(tzinfo=timezone(timedelta(seconds=offset))).isoformat()[19:]


@dataclass(frozen=True)
class Hour:
    """An hour of a day. It ends where the next one begins, and the last one with the day."""

    start: int
    name: str           # "0" to "23", with the offset behind one that comes twice on the day


@dataclass(frozen=True)
class Clock:
    """A clock for the times of a job. Moments are seconds since 1970."""

    job: str
    name: str | None                    # the job's time zone as it was set, None without one
    known: bool                         # whether this computer knows the rules of that zone
    offset: Callable[[float], int]      # seconds from UTC at a moment: by the rules of the zone,
                                        # or by this computer's own clock

    def at(self, seconds: float) -> datetime:
        """The date and time that the clock shows at a moment, with the offset of that moment.
        Raises `ValueError` for a moment to which no calendar has a day."""
        return _in(timezone(timedelta(seconds=self.offset(seconds))), seconds)

    def said(self) -> str:
        """Whose clock the times are by, as the last line of what a command prints of them. Nothing
        where the job has no zone."""
        if self.name is None:
            return ""
        if self.known:
            return f"Times are {self.job}'s clock, {self.name}."
        lacks = (f"its database of time zones does not have {self.name}" if _database() else
                 f"it has no database of time zones and does not know {self.name}")
        return f"Times are this computer's clock: {lacks}."

    def lacking(self) -> str | None:
        """What somebody has to know who sets a zone on a computer without a database of zones,
        and how to bring it one. None where there is a database, and where the job has no zone or
        one that is known all the same."""
        if self.name is None or self.known or _database():
            return None
        lacks = ("This computer has no database of time zones, so JobOS could not check the name. "
                 "The page shows the job's times in it. The commands and the agent go by this "
                 "computer's clock until the package tzdata is installed beside JobOS: "
                 + engines.line_for("tzdata"))
        return " ".join(filter(None, [lacks, engines._left_out(), engines.before_install()]))

    def date(self, seconds: float) -> date:
        return self.at(seconds).date()

    def moments(self, wall: int) -> list[int]:
        """When the clock shows a date and time, which is given in seconds as if it were UTC. That
        is one moment for most, none where the clock is put forward over it, and two in the order
        of time where it comes twice."""
        offsets = dict.fromkeys((self.offset(wall - FURTHEST), self.offset(wall + FURTHEST)))
        return [wall - offset for offset in offsets if self.offset(wall - offset) == offset]

    def twice(self, seconds: float) -> bool:
        """Whether the clock shows the time of a moment at another moment as well."""
        return len(self.moments(int(seconds) + self.offset(seconds))) > 1

    def written(self, seconds: float, form: str = "%Y-%m-%d %H:%M:%S", sure: bool = False) -> str:
        """A moment as it is printed. Its offset stands behind a time that comes twice, and with
        `sure` behind every time."""
        offset = f" {_signed(self.offset(seconds))}" if sure or self.twice(seconds) else ""
        return self.at(seconds).strftime(form) + offset

    def span(self, first: float, last: float, form: str = "%H:%M:%S", sure: bool = False) -> str:
        """A stretch of time as it is printed, with the day of its end where that is another one.
        `form` is that of the time of each end, and `sure` is the one of `written`."""
        until = form if self.date(first) == self.date(last) else f"%Y-%m-%d {form}"
        return (f"{self.written(first, f'%Y-%m-%d {form}', sure)} to "
                f"{self.written(last, until, sure)}")

    def moment(self, text: str, sure: bool = False) -> float:
        """The moment that a person typed: seconds since 1970, or a date and time by this clock or
        with an offset of its own. It is a whole number unless a fraction was typed, also `.000`,
        and then one to the thousandth (`timeline.frame` tells the two apart). Raises `ValueError`
        with a sentence for every other text, and for a time that comes twice.

        With `sure` a date and time without an offset is refused as well where the job has a zone
        whose rules this computer does not know, instead of being read by another clock."""
        # Not above: `timeline` imports the records, and they import the settings of a job, which
        # import this module.
        from jobos.server import timeline

        try:
            return timeline.moment(text)
        except ValueError:
            pass
        try:
            typed = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"not a moment: {text} (try 2026-03-14T10:17:30)") from None
        exact = "." in text or "," in text
        whole = typed.replace(microsecond=0)
        if typed.tzinfo is not None:
            found = (whole - _1970) // timedelta(seconds=1)
        elif sure and self.name is not None and not self.known:
            raise ValueError(f"this computer does not know the rules of {self.name}, so a time "
                             "needs its offset here, as in 2026-03-14T10:15+00:00")
        else:
            found = self._shown(whole, typed.isoformat(
                timespec="milliseconds" if exact else "seconds" if typed.second else "minutes"))
        return round(found + typed.microsecond / 1_000_000, 3) if exact else found

    def _shown(self, typed: datetime, text: str) -> int:
        """The one moment at which the clock shows a date and time. `text` is how a refusal repeats
        it."""
        wall = (typed.replace(tzinfo=timezone.utc) - _1970) // timedelta(seconds=1)
        moments = self.moments(wall)
        if len(moments) > 1:
            day, _, time = text.partition("T")
            whose = f"{self.job}'s clock" if self.known else "this computer's clock"
            first, second = (text + _signed(wall - moment) for moment in moments)
            raise ValueError(f"{time} comes twice on {day} by {whose}: write {first} for the "
                             f"first or {second} for the second")
        return moments[0] if moments else wall - self.offset(wall - FURTHEST)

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

    def hours(self, day: date) -> list[Hour]:
        """The hours of a day in the order of time: 24, one less where one is left out and one more
        where one comes twice. An hour begins with the day, where the clock shows a full hour, and
        where it is put forward or back, and is called by what the clock shows then. It comes twice
        where the clock shows it before such a change and after it, also where one of the two lies
        beyond a midnight. A day that the clock passes over has no hour."""
        first, last = self.day(day)
        begins, ends = first - 2 * FURTHEST, last + 2 * FURTHEST
        found = []
        for begin, end in pairwise([begins, *self.turns(begins, ends), ends]):
            offset = self.offset(begin)
            full = begin + -(begin + offset) % 3600     # the first full hour that is shown then
            found += [((start + offset) // 3600, start, offset)
                      for start in sorted({begin, *range(full, end, 3600)})]
        times = Counter(hour for hour, _, _ in found)   # the same hour of two days is not one
        return [Hour(start, f"{hour % 24} {_signed(offset)}" if times[hour] > 1 else str(hour % 24))
                for hour, start, offset in found if first <= start < last]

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
