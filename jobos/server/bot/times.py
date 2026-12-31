"""How a message of the bot says a time.

It is the time of the job's clock (`jobos.server.clock`), with 24 hours. The phone can be in another
zone, and nobody asks it. A time of another day has the day behind it, so that a message which is
read later says the same. Everything here fits behind a word such as "since", "at" or "up to".
"""

from __future__ import annotations

from datetime import date

from jobos.server.clock import Clock

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
"""Python's own names of the months follow the language of the computer."""


def written(by: Clock, moment: float, now: float) -> str:
    """A moment, as "10:14", "10:14 yesterday", "18:30 tomorrow" or "10:14 on 13 March"."""
    on, today = by.date(moment), by.date(now)
    said, apart = by.written(moment, "%H:%M"), (on - today).days
    if apart in (-1, 0, 1):
        return said + ("", " tomorrow", " yesterday")[apart]
    return f"{said} on {day(on, today)}"


def day(on: date, today: date) -> str:
    """A date, as "13 March", with its year where that is not the one of today."""
    year = f" {on.year}" if on.year != today.year else ""
    return f"{on.day} {MONTHS[on.month - 1]}{year}"


def zone(by: Clock, now: float) -> str:
    """How far the clock is from UTC, as "UTC", "UTC+1" or "UTC-3:30"."""
    offset = by.offset(now)
    hours, minutes = divmod(abs(offset) // 60, 60)
    return "UTC" + (f"{'+' if offset > 0 else '-'}{hours}" if offset else "") \
        + (f":{minutes:02}" if minutes else "")


def length(seconds: float) -> str:
    """How long something was, as "less than a minute", "47 minutes", "3 hours 5 minutes" or
    "2 days 4 hours"."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "less than a minute"
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    counted = ((days, "day"), (hours, "hour"), (0 if days else minutes, "minute"))
    return " ".join(f"{count} {unit}{'' if count == 1 else 's'}"
                    for count, unit in counted if count)
