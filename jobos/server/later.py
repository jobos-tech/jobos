"""Tasks that the agent of a job works at a later time.

The person hands a task over with a time (`Later.hand_over`), and an agent gives one to what it
leaves over. The turn of the task is made at once and waits. `Workstreams.chat_of` asks here
(`Later.not_yet`), and gives no chat before that moment. So the time is the earliest moment and no
appointment: from then on the task goes the way of every other, behind the ones that wait already.
One whose time passed while the server was off is due when it begins. A task needs no state of its
own for that: it is with the agent, and whatever ends a turn that waits ends this one.

**Which moment a time is** says `read`. A person types it by the clock of the job
(`jobos.server.clock`), as in every other command, or with an offset or the name of a time zone
behind it. An agent always has to say one of these, because it reads times that colleagues wrote
elsewhere. Refused is what would be another moment than the one that was meant: a time that is past
by more than `PAST` seconds or further ahead than `AHEAD`, one that the clocks skip, and one that
they show twice. Nothing is stored then. What was understood is said back with its zone (`said`) and
with how far off it is (`far`).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from typing import NamedTuple

from jobos.server import autopilot, changes, clock
from jobos.server.refused import Refused

PAST, AHEAD = 60.0, 366 * 24 * 3600.0
"""How many seconds a time may be past, and how many it may be ahead: a year, also a long one."""

YOU, AGENT, SERIES = "you", "agent", "series"
"""Who wants a task at its time: the person, an agent, or what the person has repeated
(`jobos.server.series`)."""

TABLES = """
CREATE TABLE IF NOT EXISTS autopilot_times (
    turn   INTEGER PRIMARY KEY REFERENCES autopilot_turns(id),
    job    TEXT NOT NULL REFERENCES jobs(slug),
    at     REAL NOT NULL,       -- the earliest moment at which the turn begins
    zone   TEXT NOT NULL,       -- by whose clock that was said: a time zone or an offset
    who    TEXT NOT NULL,       -- you, agent, series
    set_at REAL NOT NULL
);
"""

_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})(?:T| +)(\d{2}:\d{2})(:\d{2})?"
                   r"(?: *(Z|[+-]\d{2}:\d{2})| +(\S+))?")

_WANTS = {YOU: "you want it on", AGENT: "your agent looks again on",
          SERIES: "it is repeated, and next on"}


class Time(NamedTuple):
    """A moment, in seconds since 1970, and by whose clock it was said."""

    at: float
    zone: str


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


# Which moment a time is

def read(by: clock.Clock, text: object, now: float, agent: bool = False) -> Time:
    """The time that a person typed, or with `agent` one that an agent gives: a date and a time of
    the day, and behind them an offset or the name of a time zone. `by` is the clock of the job.
    Raises `Refused` with a sentence for every other text, and for a time that cannot be meant."""
    match = _TIME.fullmatch(text.strip()) if isinstance(text, str) else None
    try:
        typed = datetime.fromisoformat(f"{match[1]} {match[2]}{match[3] or ''}") if match else None
    except ValueError:      # no day of any calendar, or no time of a day
        typed = None
    if typed is None:
        raise _bad("A time is a date and a time of the day, as in 2027-01-07 09:00, with an offset "
                   "or the name of a time zone behind it where it is by another clock")
    shown = f"{match[1]} {match[2]}{match[3] or ''}"
    if match[4]:
        found = _at_offset(typed, match[4])
    elif match[5]:
        found = _shown(clock.by_zone(by.job, _zone(match[5])), typed, shown)
    elif agent:
        raise Refused(400, "no_zone", f"The time {shown} does not say by whose clock. Write its "
                                      "offset or the name of its time zone behind it, as in "
                                      f"{shown} Europe/Berlin or {shown} +01:00. A time that "
                                      "somebody wrote in a chat is by their clock.")
    else:
        found = _shown(by, typed, shown)
    if found.at < now - PAST:
        raise Refused(400, "past", f"{said(found, by.job)} is past.")
    if found.at > now + AHEAD:
        raise Refused(400, "too_far", f"{said(found, by.job)} is more than a year ahead.")
    return found


def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_request", f"{sentence}.")


def _zone(name: str) -> str:
    try:
        return clock.checked(name)[0]
    except ValueError as no:
        raise _bad(f"There is no such time: {no}") from None


def _at_offset(typed: datetime, offset: str) -> Time:
    try:
        moment = datetime.fromisoformat(f"{typed.isoformat()}{offset.replace('Z', '+00:00')}")
    except ValueError:
        raise _bad(f"No clock is {offset} from UTC") from None
    return Time(moment.timestamp(), "UTC" if offset == "Z" else offset)


def _shown(by: clock.Clock, typed: datetime, shown: str) -> Time:
    """The one moment at which a clock shows a date and time."""
    if by.name is not None and not by.known:
        raise _bad(f"This computer does not know the rules of {by.name}. Write the time with its "
                   f"offset, as in {shown} +01:00")
    wall = int(typed.replace(tzinfo=timezone.utc).timestamp())
    moments, whose = by.moments(wall), by.name or "this computer's clock"
    if not moments:
        raise Refused(400, "no_such_time", f"{shown} is no time by {whose}: the clocks are put "
                                           "forward over it.")
    if len(moments) > 1:
        first, second = (f"{shown} {clock._signed(wall - moment)}" for moment in moments)
        raise Refused(400, "twice", f"{shown} comes twice by {whose}. Write {first} for the first "
                                    f"or {second} for the second.")
    return by_clock(by, float(moments[0]))


def by_clock(by: clock.Clock, at: float) -> Time:
    """A moment by a clock: by the name of its zone, or by its offset at that moment where it has
    none."""
    return Time(at, by.name or clock._signed(by.offset(at)))


def said(time: Time, job: str) -> str:
    """A time by the clock by which it was said, with its zone."""
    if time.zone[0] in "+-":
        zone = datetime.fromisoformat(f"1970-01-01T00:00{time.zone}").tzinfo
        return f"{datetime.fromtimestamp(time.at, zone).strftime('%A %Y-%m-%d %H:%M')} {time.zone}"
    by = clock.by_zone(job, time.zone)
    twice = f" ({clock._signed(by.offset(time.at))})" if by.twice(time.at) else ""
    return f"{by.at(time.at).strftime('%A %Y-%m-%d %H:%M')} {time.zone}{twice}"


def far(seconds: float) -> str:
    """How far off a time is, in its two largest units."""
    minutes = int(seconds / 60 + 0.5)
    if minutes < 1:
        return "now"
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    if days:
        minutes = 0
    return "in " + " and ".join(f"{count} {name}{'' if count == 1 else 's'}" for count, name in (
        (days, "day"), (hours, "hour"), (minutes, "minute")) if count)


# What waits for its time

class Later:
    """The times of the turns of one server. `store` is its records."""

    def __init__(self, store):
        self.store = store

    def hand_over(self, job: str, task: int | str, words: str | None, text: object,
                  way: str) -> dict:
        """Have the job's agent work a task at the time that the person typed. -> what waits, as
        `told` has it. A task whose turn waits already gets this time, and in the place of another
        one that it had. The rest is that of `Autopilot.hand_over`. Refused is what that refuses,
        and what `read` does."""
        pilot = self.store.autopilot
        with self.store.transaction() as db:
            now, number = self.store.clock(), pilot._task(job, task)["id"]
            time = read(clock.of(self.store, job), text, now)
            why = _why(job, YOU, time)
            waits = None if words else self._waits(job, number)
            if waits is None:
                turn = pilot.hand_over(job, number, words, way, why=why, db=db)
            else:
                turn = waits["id"]
                # `chat_of` is asked again, also where the chat was known.
                db.execute("UPDATE autopilot_turns SET chat = NULL, not_before = NULL WHERE id = ?",
                           (turn,))
                pilot.say(job, now, "put_off", number, why, turn=turn, db=db)
                changes.made(db, now, way, "task_put_off", job, str(number))
            self.put(db, job, turn, time, YOU, now)
        return next(one for one in self._waiting(job) if one["turn"] == turn)

    def put(self, db: sqlite3.Connection, job: str, turn: int, time: Time, who: str,
            now: float) -> None:
        """Have a turn that waits begin at this time and no sooner."""
        db.execute("INSERT OR REPLACE INTO autopilot_times (turn, job, at, zone, who, set_at) "
                   "VALUES (?, ?, ?, ?, ?, ?)", (turn, job, time.at, time.zone, who, now))

    def now(self, job: str, task: int | str, way: str) -> int:
        """Have a task not wait for its time. -> the number of its turn. Refused are 404 `no_task`,
        and 409 `not_later` for one that waits for none."""
        pilot = self.store.autopilot
        with self.store.transaction() as db:
            now, number = self.store.clock(), pilot._task(job, task)["id"]
            one = next((one for one in self.told(job) if one["task"] == number), None)
            if one is None:
                raise Refused(409, "not_later", f"Task {number} waits for no later time.")
            db.execute("DELETE FROM autopilot_times WHERE turn = ?", (one["turn"],))
            pilot.say(job, now, "goes_on", number, "you said that it does not have to wait for its "
                      "time", turn=one["turn"], db=db)
            changes.made(db, now, way, "task_now", job, str(number))
        return one["turn"]

    def not_yet(self, job: str, task: int) -> autopilot.NotYet | None:
        """Why a task is not worked now, where its time has not come."""
        turn = self._waits(job, task)
        row = turn and self.store._one("SELECT * FROM autopilot_times WHERE turn = ?",
                                       (turn["id"],))
        if not row or row["at"] <= self.store.clock():
            return None
        return autopilot.NotYet(_why(job, row["who"], Time(row["at"], row["zone"])), row["at"])

    def told(self, job: str) -> list[dict]:
        """What waits for its time, the earliest first: the `task` and its `turn`, `at` which moment
        it is due, the `zone` in which that was said, `who` wants it then, how the page `says` the
        time, and how `far` off it is."""
        now = self.store.clock()
        return [one for one in self._waiting(job) if one["at"] > now]

    def _waiting(self, job: str) -> list[dict]:
        now = self.store.clock()
        return [{**{key: row[key] for key in ("task", "turn", "at", "zone", "who")},
                 "says": said(Time(row["at"], row["zone"]), job), "far": far(row["at"] - now)}
                for row in self.store._all(
                    "SELECT l.*, u.task FROM autopilot_times l JOIN autopilot_turns u "
                    "ON u.id = l.turn WHERE l.job = ? AND u.state = 'waits' ORDER BY l.at, l.turn",
                    (job,))]

    def _waits(self, job: str, task: int) -> sqlite3.Row | None:
        return next((turn for turn in self.store.autopilot.waiting(job) if turn["task"] == task),
                    None)


def _why(job: str, who: str, time: Time) -> str:
    """Why a task waits for its time, for the log and for whoever shows the task."""
    return f"{_WANTS[who]} {said(time, job)}"
