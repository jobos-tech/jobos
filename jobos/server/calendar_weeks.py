"""The weeks of a job's calendar, as they were read off the screen.

JobOS has no access to anybody's calendar. The calendar stands on the recorded screen, and an agent
that can see reads a picture of it. What the agent says is held against the rules here
(`Weeks.keep`) and kept as one *reading*: the meetings with their times, the entries for whole days,
what could not be read, and which days and hours the picture showed at all.

**A week is kept as it was read once.** A new reading takes the place of the older one, and nothing
of the two is mixed: a meeting that was moved would stand there twice. A reading of a picture that
was taken earlier takes no place. The week of a reading, which its row is named by, is that of the
last day that the picture shows, because many calendars begin a week with the Sunday before. Such a
Sunday can be in two readings, and then the later picture counts.

**Four things are never taken for one another** (`Weeks.week`): a week that was read, one that was
read and has nothing in it, one that could not be read, with the reason, and one that nobody has
read. The last try that failed is kept beside what was read before, which it leaves as it is.

**A day and a time are held against the place of the block** (`_placed`). Many calendars write no
time into a meeting, and then its height on the grid alone tells it.

**What the picture did not show is said, and not guessed.** A week view shows some hours of a day,
and nothing on it hints at a meeting at another hour, so each day says which hours of it were seen.
An end that cannot be seen is not known. A meeting whose time the clock shows twice on its day, or
not at all, because the clocks change, is left out and named among what was left out.

The times on a screen are those of the job's clock (`jobos.server.clock`), unless the picture names
another one. A meeting is kept as the moments of its begin and its end, so it stays right when the
person sets another clock. But a zone that is set anew can also mean that the old one was wrong, and
then the moments are too. Nobody can tell the two apart, so a reading by the job's clock says that
the zone was changed since, and reminds of nothing. Neither does one that is older than a week
(`Weeks.coming`).

The words in a reading stood on the screen, and go as such words do:

- with the deletion of the time in which the picture was taken (`Weeks.take_out`), after which no
  reading of such a picture is taken either;
- after the days for which the words on the screens are kept (`Weeks.expire`);
- what is secret in them is left out before they are kept (`jobos.server.scrub`).
"""

from __future__ import annotations

import contextlib
import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from operator import itemgetter
from typing import Any, Callable, Iterable, Iterator

from jobos.server import clock, scrub
from jobos.server.notes import compared
from jobos.server.refused import Refused

HOUR, DAY = 3600, 24 * 3600

LEAST_DAYS = 4
"""How many days of a week a picture shows at the least. One of a single day would take the place of
the whole week."""

FURTHEST_DAYS = 300
"""How far a week can lie from the day of the picture. A model that takes the wrong year for a week
is a year off."""

SURE_SECONDS = 7 * DAY
"""How old a picture can be from which JobOS still reminds of a meeting."""

COMING_DAYS = 7
"""How far ahead `Weeks.coming` looks."""

OPEN_SECONDS = HOUR
"""For how long a meeting whose end is not known counts as one that goes on."""

ABOVE, BELOW = 1.3, 4
"""How many minutes above its time on the grid a meeting can lie on a picture, and how many below
it. A calendar draws a block on its line or up to three minutes below it, and a model sees where
that is to within about one. So a time that is five minutes off does not pass."""

INSET = 0.1
"""How far to the left of its column a block can lie, as a part of the width of the column. Of
several beside each other the others lie further to the right within it."""

FARTHEST = 1_000_000
"""The largest number that is a place on a picture, in whichever unit."""

NAMED = 5
"""How many of the meetings a refusal names whose place is another one."""

LONGEST = 300
"""How many characters are kept of a title and of a sentence."""

MOST = 200
"""How many meetings a reading has at the most, and how many things that were left out."""

BOUND = 4000
"""How many characters of a text are looked at. More than `LONGEST`, because what is secret in a
text is found before it is cut: nobody can tell half a key."""

TABLES = """
CREATE TABLE IF NOT EXISTS calendar_weeks (
    job      TEXT NOT NULL REFERENCES jobs(slug),
    week     TEXT NOT NULL,     -- the Monday of the week
    client   TEXT NOT NULL REFERENCES clients(id),  -- of whose screen the picture is
    picture  REAL NOT NULL,     -- the moment at which it was taken
    read_at  REAL NOT NULL,     -- the moment at which the reading came
    zone     TEXT,              -- whose clock the times on it are by: a time zone, an offset that
                                -- the picture named, NULL for this computer's own clock
    job_zone TEXT,              -- the time zone that the job had then, NULL where it had none
    days     TEXT NOT NULL,     -- a JSON list of the days on it, each with the moments from which
                                -- and up to which it shows the day
    meetings TEXT NOT NULL,     -- a JSON list: title, start and end, which is null where the
                                -- picture does not show it
    all_day  TEXT NOT NULL,     -- a JSON list: title, day and end_day
    left_out TEXT NOT NULL,     -- a JSON list: what, and its day or null
    PRIMARY KEY (job, week)
);
CREATE TABLE IF NOT EXISTS calendar_failures (
    job      TEXT NOT NULL REFERENCES jobs(slug),
    week     TEXT NOT NULL,
    client   TEXT NOT NULL REFERENCES clients(id),
    picture  REAL NOT NULL,
    tried_at REAL NOT NULL,
    reason   TEXT NOT NULL,     -- why the week could not be read from this picture
    PRIMARY KEY (job, week)
);
"""

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_CLOCK = r"[0-9]{1,2}(?:[:.][0-5][0-9])? ?"
_ONLY_A_TIME = re.compile(
    rf"(?:{_CLOCK}(?:[ap]\.?m?\.?)? ?[-\u2013] ?{_CLOCK}(?:[ap]\.?m?\.?)?|{_CLOCK}[ap]\.?m?\.?"
    r"|[0-9]{1,2}[:.][0-5][0-9]) ?(?:,|\.\.\.|\u2026|$)", re.IGNORECASE)
"""The second line of a block, such as "8am, https://...", which is all that is left of one whose
first line is cut off. A model can take it for the title."""

_EPOCH = date(1970, 1, 1)

_TIME = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])|(24):(00)")

_OFFSET = re.compile(r"(?:GMT|UTC)? ?(?:(?P<sign>[+\u2212\u2013-]) ?(?P<hours>0?[0-9]|1[0-4])"
                     r":?(?P<minutes>[0-5][0-9])?)?", re.IGNORECASE)
"""How a picture names the clock of its hours, as `GMT+01` in the corner of a grid."""


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def monday(day: date) -> date:
    """The first day of the week in which a day lies."""
    return day - timedelta(days=day.weekday())


def weekday(day: str) -> str:
    """What a day is called. Python's own names follow the language of the computer."""
    return WEEKDAYS[date.fromisoformat(day).weekday()]


@dataclass(frozen=True)
class _Reading:
    """One row of `calendar_weeks`."""

    week: str
    client: str
    picture: float
    read_at: float
    zone: str | None
    job_zone: str | None
    days: list[dict]
    meetings: list[dict]
    all_day: list[dict]
    left_out: list[dict]

    def seen(self, begins: float, ends: float) -> list[list[float]]:
        """What the picture shows of the time from `begins` up to `ends`."""
        cut = ([max(one["from"], begins), min(one["to"], ends)] for one in self.days)
        return [[first, last] for first, last in cut if first < last]

    def moved(self, by: clock.Clock) -> bool:
        """Whether the job had another time zone when this was read, by which its times were
        taken. A clock that the picture named holds whatever zone the job has."""
        return self.zone == self.job_zone != by.name


class Weeks:
    """The calendars of every job. `store` is the server's records, whose one connection and lock
    everything here goes over."""

    def __init__(self, store):
        self._store = store

    # What an agent says of a picture.

    def keep(self, job: str, client: str, picture: float, said: dict) -> dict:
        """Take what an agent says of the picture of the pairing `client` at the moment `picture`,
        and return the week as it is kept then (`week`).

        `said` has `unreadable`, the sentence that says why the picture gave no week, and can have
        its `days`. Or it has all of these:

        - `days`: the dates of the days that the picture shows;
        - `from` and `to`: the first and the last hour that it shows of each, as `08:00`;
        - `meetings`: each with a `title`, a `day` and a `begin`, and with an `end` where the
          picture shows it. `end_day` is the day of the end where that is another one. An entry for
          whole days has `all_day` in the place of the times, and `end_day` for the last of several;
        - `lines`: two lines of the grid, each with its `hour` and its `y`, and `columns`: those at
          which two days begin, each with its `day` and its `x`. With them each meeting that has a
          time has its `top` and its `left`: where its block begins, in the units of `y` and `x`.
          They are held against the times and the days and not kept (`_placed`). A list from 00:00
          to 24:00 has no grid, and needs none of them;
        - `left_out`: what the picture shows and nobody could read, each a sentence, or `what` with
          the `day` on which it stands. It can be missing;
        - `zone`: the clock of these times, only where the picture names one.

        Raises `Refused` with a sentence for the agent: `bad_calendar` where something of this is
        wrong, after which nothing is kept, `older` where a later picture of the week was read
        already, and `deleted` where the time of the picture was deleted.
        """
        by = clock.of(self._store, job)
        if said.get("unreadable") not in (None, ""):
            return self._failed(job, client, picture, said, by)
        days = _days(said.get("days"), by.date(picture))
        begins, ends = _minutes(said.get("from"), "from"), _minutes(said.get("to"), "to", True)
        if begins >= ends:
            raise _bad("from is before to: they are the first and the last hour that the picture "
                       "shows of a day")
        zone, screen = _zone(said.get("zone"), by, picture, days)
        clean = _Texts(self._store.variables.secret(client))
        meetings, all_day, left_out = [], [], clean.left_out(said.get("left_out"), days)
        entries = [_Entry(number, one, clean, days, (begins, ends))
                   for number, one in enumerate(_listed(said.get("meetings"), "meetings"), 1)]
        if said.get("lines") is not None or (begins, ends) != (0, DAY // 60):
            _placed(said, [one for one in entries if not one.all_day], begins)
        for entry in entries:
            if entry.all_day:
                all_day.append(entry.whole())
            elif (start := screen.moments(_wall(entry.day, entry.begin))) and len(start) == 1:
                meetings.append({"title": entry.title, "start": start[0],
                                 "end": entry.until(screen)})
            else:
                shows = "shows that time twice" if start else "does not show that time"
                left_out.append({"what": f"\"{entry.title}\" at {_shown(entry.begin)}: the clock "
                                         f"{shows} on this day", "day": str(entry.day)})
        _once(meetings, all_day, screen)
        self._write(_Reading(
            str(monday(days[-1])), client, picture, self._store.clock(), zone, by.name,
            [{"day": str(day), "from": _edge(screen, day, begins)[0],
              "to": _edge(screen, day, ends)[-1]} for day in days],
            sorted(meetings, key=_in_time),
            sorted(all_day, key=lambda one: (one["day"], one["title"])), left_out), job)
        return self.week(job, days[-1])

    def _failed(self, job: str, client: str, picture: float, said: dict, by: clock.Clock) -> dict:
        """Keep that a picture gave no week, in the place of what an earlier picture failed at."""
        [reason] = _Texts(self._store.variables.secret(client)).cleaned([said["unreadable"]])
        if not reason:
            raise _bad("unreadable is a sentence that says why the picture gives no week")
        if said.get("meetings"):
            raise _bad("unreadable is for a picture that gives no week, and this one has meetings: "
                       "leave it out, and say in left_out what could not be read")
        day = by.date(picture)
        with contextlib.suppress(Refused):      # which days it shows is the least of it
            day = _days(said.get("days"), day)[-1]
        week = str(monday(day))
        with self._store.transaction() as db:
            self._allowed(client, picture)
            if not any(db.execute(f"SELECT 1 FROM {table} WHERE job = ? AND week = ? "
                                  "AND picture > ?", (job, week, picture)).fetchone()
                       for table in ("calendar_weeks", "calendar_failures")):
                db.execute("INSERT OR REPLACE INTO calendar_failures VALUES (?, ?, ?, ?, ?, ?)",
                           (job, week, client, picture, self._store.clock(), reason))
        return self.week(job, day)

    def _write(self, reading: _Reading, job: str) -> None:
        with self._store.transaction() as db:
            self._allowed(reading.client, reading.picture)
            if db.execute("SELECT 1 FROM calendar_weeks WHERE job = ? AND week = ? "
                          "AND picture > ?", (job, reading.week, reading.picture)).fetchone():
                raise Refused(409, "older", "a later picture of that week was read already, so "
                                            "nothing of this one is kept")
            for older in self._rows(job, reading.week, reading.week):
                for title, start, now in _moved(older, reading):
                    self._store.preparations.moved(db, job, title, start, now)
            db.execute(
                "INSERT OR REPLACE INTO calendar_weeks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job, reading.week, reading.client, reading.picture, reading.read_at, reading.zone,
                 reading.job_zone, *(json.dumps(one) for one in (
                     reading.days, reading.meetings, reading.all_day, reading.left_out))))
            db.execute("DELETE FROM calendar_failures WHERE job = ? AND week = ? AND picture <= ?",
                       (job, reading.week, reading.picture))

    def _allowed(self, client: str, picture: float) -> None:
        """Refuse a picture whose time was deleted. An agent looks at one for a minute, and the
        person can have deleted that time meanwhile. It is asked in the transaction that writes, so
        a deletion either is there by then or finds the row and takes it out."""
        # That module imports the records, which import this one.
        from jobos.server import deletion

        if any(first <= picture < last
               for first, last in deletion.passed_over(self._store, client)(picture)):
            raise Refused(409, "deleted", "what was recorded at the moment of this picture was "
                                          "deleted, so nothing of it is kept")

    # What was read.

    def _readings(self, job: str, first: date, last: date) -> list[_Reading]:
        """The readings that can show something of the days from `first` to `last`. One is of the
        week of its last day, and by another clock its days can reach over a midnight."""
        return self._rows(job, *(str(monday(day) + timedelta(days=apart))
                                 for day, apart in ((first, -7), (last, 7))))

    def _rows(self, job: str, first: str, last: str) -> list[_Reading]:
        """The readings of the weeks from one Monday up to another."""
        rows = self._store._all(
            "SELECT * FROM calendar_weeks WHERE job = ? AND week BETWEEN ? AND ?",
            (job, first, last))
        return [_Reading(*(row[key] for key in ("week", "client", "picture", "read_at", "zone",
                                                "job_zone")),
                         *(json.loads(row[key]) for key in ("days", "meetings", "all_day",
                                                            "left_out"))) for row in rows]

    def week(self, job: str, day: date) -> dict:
        """What is known of the week in which a day lies.

        `week` is its Monday, and `state` one of four words: `read`, `empty` for one that was read
        and has nothing in it, also nothing that could not be read, `failed` and `unread`. `days`
        has its seven days (`_of_day`). The rest is of the reading of this week and None without
        one: the moment of the `picture`, when it was read, the pairing `client` whose screen it
        was, the `zone` by whose clock its times were taken, `moved` where the job has another one
        since, and what was `left_out` that stands on no day. `failed` is the last try that failed,
        with its `reason`, its `picture` and when it was made, `tried_at`."""
        first, by = monday(day), clock.of(self._store, job)
        last = first + timedelta(days=6)
        readings = self._readings(job, first, last)
        days = [_of_day(by, readings, first + timedelta(days=number)) for number in range(7)]
        failed = self._store._one("SELECT reason, picture, tried_at FROM calendar_failures "
                                  "WHERE job = ? AND week = ?", (job, str(first)))
        own = next((one for one in readings if one.week == str(first)), None)
        left_out = [one["what"] for one in own.left_out if one["day"] is None] if own else []
        something = left_out or any(one["meetings"] or one["all_day"] or one["left_out"]
                                    for one in days)
        return {"week": str(first),
                "state": ("read" if something else "empty") if own else
                         "failed" if failed else "unread",
                "days": days,
                **{key: own and getattr(own, key)
                   for key in ("picture", "read_at", "client", "zone")},
                "moved": bool(own and own.moved(by)),
                "left_out": left_out,
                "failed": failed and dict(failed)}

    def day(self, job: str, day: date) -> dict:
        """What is known of one day (`_of_day`)."""
        return _of_day(clock.of(self._store, job), self._readings(job, day, day), day)

    def was_read(self, job: str) -> bool:
        """Whether any week of the job was read, as far as the records still have it."""
        return self._store._one("SELECT 1 FROM calendar_weeks WHERE job = ?", (job,)) is not None

    def last_picture(self, job: str) -> float:
        """The moment of the newest picture of a calendar that an agent of this job was given, also
        of one that gave no week, and of one read by itself of which the agent said nothing. 0.0
        where there was none."""
        kept = [self._store._one(f"SELECT MAX(picture) AS newest FROM {table} WHERE job = ?",
                                 (job,))["newest"]
                for table in ("calendar_weeks", "calendar_failures")]
        return max(0.0, self._itself(job)["picture"], *(one for one in kept if one is not None))

    def read_by_itself(self, job: str, day: str) -> int:
        """How many pictures of a calendar an agent was given on this day of the job without
        anybody having asked for it."""
        last = self._itself(job)
        return last["times"] if last["day"] == day else 0

    def reads_by_itself(self, job: str, day: str, picture: float) -> None:
        """Note that an agent is given this picture on this day without anybody having asked."""
        times = self.read_by_itself(job, day) + 1
        with self._store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (f"calendar_itself:{job}",
                        json.dumps({"day": day, "times": times, "picture": picture})))

    def _itself(self, job: str) -> dict:
        kept = self._store._one("SELECT value FROM meta WHERE key = ?", (f"calendar_itself:{job}",))
        return json.loads(kept["value"]) if kept else {"day": "", "times": 0, "picture": 0.0}

    def current(self, job: str, now: float) -> date:
        """The Monday of the week that is shown where nobody names one: that of today, and on a
        weekend the coming one once it was read."""
        today = clock.of(self._store, job).date(now)
        first = monday(today)
        coming = first + timedelta(days=7)
        if today.weekday() >= 5 and self._store._one(
                "SELECT 1 FROM calendar_weeks WHERE job = ? AND week = ?", (job, str(coming))):
            return coming
        return first

    def coming(self, job: str, now: float, days: int = COMING_DAYS,
               sure: bool = False) -> list[dict]:
        """The meetings that go on at a moment or begin within so many days after it, in the order
        of time: each with its `title`, its `start` and its `end`, None where that is not known, and
        the moment of the `picture` that shows it. What stands there for a whole day is no meeting.

        With `sure` only those are given of which JobOS may remind: from a picture that is not older
        than `SURE_SECONDS`, and read by the zone that the job still has."""
        by = clock.of(self._store, job)
        # A meeting that goes on can have begun yesterday.
        first, last = by.date(now - DAY), by.date(now + days * DAY)
        found = _standing(self._readings(job, first, last), by.day(first)[0], now + days * DAY)
        return [one for reading, one in found
                if now < (one["end"] or one["start"] + OPEN_SECONDS) and not (
                    sure and (reading.moved(by) or reading.picture < now - SURE_SECONDS))]

    # How it goes.

    def take_out(self, db: sqlite3.Connection, client: str, first: float, last: float) -> int:
        """Take every reading of a picture that was taken from `first` up to `last` on the screen of
        a pairing out of the records, in the transaction of the caller, and every try that failed.
        Returns how many weeks lost something."""
        return sum(db.execute(f"DELETE FROM {table} WHERE client = ? AND picture >= ? "
                              "AND picture < ?", (client, first, last)).rowcount
                   for table in ("calendar_weeks", "calendar_failures"))

    def would_go(self, db: sqlite3.Connection, client: str, first: float,
                 last: float) -> set[str]:
        """The weeks whose reading `take_out` would take."""
        return {week for week, in db.execute(
            "SELECT week FROM calendar_weeks WHERE client = ? AND picture >= ? AND picture < ?",
            (client, first, last))}

    def expire(self, keep_days: int) -> int:
        """Delete what was read from pictures that are older than `keep_days` days, 0 being no
        limit. Returns how many weeks lost something."""
        if not keep_days:
            return 0
        with self._store.transaction() as db:
            return sum(db.execute(f"DELETE FROM {table} WHERE picture < ?",
                                  (self._store.clock() - keep_days * DAY,)).rowcount
                       for table in ("calendar_weeks", "calendar_failures"))


def _moved(older: _Reading, newer: _Reading) -> Iterator[tuple[str, float, float]]:
    """The meetings that were moved between two readings of a week: the title of each, when it began
    before and when it does now.

    One was moved where of its title one meeting went and one came. Of two nobody can tell which.
    What stands at an hour that the other picture does not show has neither gone nor come."""
    went, came = (_only_on(one, other) for one, other in ((older, newer), (newer, older)))
    for title in went.keys() & came.keys():
        if len(went[title]) == len(came[title]) == 1:
            yield title, went[title][0], came[title][0]


def _only_on(one: _Reading, other: _Reading) -> dict[str, list[float]]:
    """When the meetings begin, by their title, that one reading has and another one does not have
    though it shows their hour."""
    there = {(compared(meeting["title"]), meeting["start"]) for meeting in other.meetings}
    found: dict[str, list[float]] = {}
    for meeting in one.meetings:
        title, start = compared(meeting["title"]), meeting["start"]
        if (title, start) not in there and other.seen(start, start + 1):
            found.setdefault(title, []).append(start)
    return found


def _standing(readings: list[_Reading], begins: float,
              ends: float) -> list[tuple[_Reading, dict]]:
    """The meetings that begin from `begins` up to `ends`, in the order of time: each with the
    `picture` that has it, beside its reading.

    A picture says what stands at the hours that it shows, so a meeting stands until a later one
    shows its hour without it."""
    found = [(one, {**meeting, "picture": one.picture})
             for one in readings for meeting in one.meetings
             if begins <= meeting["start"] < ends and not any(
                 other.picture > one.picture and other.seen(meeting["start"], meeting["start"] + 1)
                 for other in readings)]
    return sorted(found, key=lambda pair: _in_time(pair[1]))


def _in_time(meeting: dict) -> tuple:
    return meeting["start"], meeting["end"] or 0, meeting["title"]


def _of_day(by: clock.Clock, readings: list[_Reading], day: date) -> dict:
    """What is known of a day: the moment of the `picture` that shows it, None where none does, the
    stretches of it that were `seen`, the entries for the whole day under `all_day`, the `meetings`
    that begin on it (`_standing`), and what was `left_out` of it.

    A week that is taken by another clock than the job's ends in the midst of a day, and the next
    one begins there. So several pictures can show a day. The latest one that has a column for it
    says what stands there for the whole day, and is its `picture`."""
    (begins, ends), on = by.day(day), str(day)
    showing = [one for one in readings if one.seen(begins, ends)]
    if not showing:
        return {"day": on, "picture": None, "seen": [], "all_day": [], "meetings": [],
                "left_out": []}
    whole = max(showing, key=lambda one: (any(column["day"] == on for column in one.days),
                                          one.picture))
    return {"day": on, "picture": whole.picture,
            "seen": _joined(part for one in showing for part in one.seen(begins, ends)),
            "all_day": [one for one in whole.all_day if one["day"] <= on <= one["end_day"]],
            "meetings": [one for _, one in _standing(readings, begins, ends)],
            "left_out": [one["what"] for one in whole.left_out if one["day"] == on]}


def _joined(parts: Iterable[list[float]]) -> list[list[float]]:
    """These stretches in the order of time, with those as one that overlap or touch."""
    found: list[list[float]] = []
    for begins, ends in sorted(parts):
        if found and begins <= found[-1][1]:
            found[-1][1] = max(found[-1][1], ends)
        else:
            found.append([begins, ends])
    return found


# How what an agent says is read.


def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_calendar", sentence)


def _listed(given: Any, name: str) -> list:
    if not isinstance(given, list):
        raise _bad(f"{name} is a list, which can be empty")
    if len(given) > MOST:
        raise _bad(f"{name} has at most {MOST} entries")
    return given


def _day(given: Any, whose: str) -> date:
    try:
        return date.fromisoformat(given)
    except (TypeError, ValueError):
        raise _bad(f"{whose} is a day such as 2026-03-14") from None


def _days(given: Any, taken: date) -> list[date]:
    """The days that a picture shows which was taken on the day `taken`, in their order."""
    days = sorted({_day(one, "each of days") for one in _listed(given, "days")})
    if len(days) < LEAST_DAYS:
        raise _bad(f"a picture gives a week where it shows four days of one week at the least, and "
                   f"these are {len(days)}. If it shows no more, say so in unreadable")
    if (days[-1] - days[0]).days > 6:
        raise _bad(f"the days of one picture lie within seven days, and these go from {days[0]} to "
                   f"{days[-1]}")
    away = (days[-1] - taken).days
    if abs(away) > FURTHEST_DAYS:
        raise _bad(f"the days up to {days[-1]} are {abs(away)} days "
                   f"{'after' if away > 0 else 'before'} the picture: look at the year again")
    return days


def _place(given: Any) -> float | None:
    """A place on the picture, None for what is none."""
    is_number = isinstance(given, int | float) and not isinstance(given, bool)
    return given if is_number and abs(given) <= FARTHEST else None


def _minutes(given: Any, whose: str, last: bool = False) -> int:
    """A time of day in minutes. `24:00` is one for a `last` time alone."""
    found = _TIME.fullmatch(given.strip()) if isinstance(given, str) else None
    if found is None or found[3] and not last:
        raise _bad(f"{whose} is a time such as 09:30")
    return int(found[1] or found[3]) * 60 + int(found[2] or found[4])


def _shown(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def _wall(day: date, minutes: int) -> int:
    """A date and time in seconds as if it were UTC, as `Clock.moments` takes it."""
    return (day - _EPOCH).days * DAY + minutes * 60


def _edge(by: clock.Clock, day: date, minutes: int) -> list[int]:
    """The moments at which the hours of a day that a picture shows can begin or end: one, or two
    where the clock shows that time twice."""
    if minutes in (0, DAY // 60):
        return [by.day(day)[0 if minutes == 0 else 1]]
    wall = _wall(day, minutes)
    return by.moments(wall) or [wall - by.offset(wall - clock.FURTHEST)]


def _zone(named: Any, by: clock.Clock, picture: float,
          days: list[date]) -> tuple[str | None, clock.Clock]:
    """The clock of the times on a picture, and its name as it is kept.

    It is the job's where the picture names none. It is the job's as well where the offset that is
    named is one that the job's clock has in that week or had when the picture was taken: a grid
    goes by the clock with its change, also where its corner names one offset for the week."""
    is_known = by.known or by.name is None
    if named is None or named == "":
        if not is_known:
            raise Refused(409, "no_zone", f"this computer does not know the rules of {by.name}, "
                                          "the time zone of the job, so no meeting can be kept")
        return by.name, by
    found = _OFFSET.fullmatch(named.strip()) if isinstance(named, str) else None
    if found is None:
        try:
            name, known = clock.checked(str(named).strip())
        except ValueError:
            known = False
        if not known:
            raise _bad("zone is an offset such as GMT+01, or a name such as Region/City, and only "
                       "there where the picture names the clock of its hours")
        return name, clock.by_zone(by.job, name)
    offset = 60 * (60 * int(found["hours"] or 0) + int(found["minutes"] or 0))
    if found["sign"] and found["sign"] != "+":
        offset = -offset
    if is_known and offset in {by.offset(moment) for moment in (
            picture, by.day(days[0])[0], by.day(days[-1])[1])}:
        return by.name, by
    name = f"{'-' if offset < 0 else '+'}{_shown(abs(offset) // 60)}"
    return name, clock.Clock(by.job, name, True, lambda moment: offset)


class _Texts:
    """How a text of an agent is kept: on one line, without what cannot be printed, without what is
    `secret`, and not longer than `LONGEST`."""

    def __init__(self, secret: list[str]):
        self.secret = secret

    def cleaned(self, given: list[Any]) -> list[str]:
        """Each of these texts, and an empty one for what is none."""
        lines = (" ".join("".join(sign if sign.isprintable() else " " for sign in one[:BOUND])
                          .split()) if isinstance(one, str) else "" for one in given)
        # Each goes by itself: two in one call would count as two lines of one picture.
        return [scrub.cleaned([line], self.secret)[0][:LONGEST] for line in lines]

    def left_out(self, given: Any, days: list[date]) -> list[dict]:
        """What an agent says that it left out, each as `what` and its `day` or None."""
        found = []
        for one in [] if given is None else _listed(given, "left_out"):
            what, on = (one.get("what"), one.get("day")) if isinstance(one, dict) else (one, None)
            [what] = self.cleaned([what])
            if not what:
                raise _bad("each entry of left_out has a sentence, under what")
            day = None if on is None else _day(on, "day in left_out")
            if day is not None and day not in days:
                raise _bad(f"left_out names {day}: that is none of the days that the picture shows")
            found.append({"what": what, "day": day and str(day)})
        return found


class _Entry:
    """An entry of `meetings`, once every rule about it alone holds. Its times are in minutes."""

    def __init__(self, number: int, given: Any, clean: _Texts, days: list[date],
                 hours: tuple[int, int]):
        if not isinstance(given, dict):
            raise _bad(f"meeting {number} is none: each has a title, a day and its times")
        [self.title] = clean.cleaned([given.get("title")])
        if not self.title:
            raise _bad(f"meeting {number} has no title. What cannot be read is left out, and said "
                       "in left_out")
        name = f"\"{self.title}\""
        if _ONLY_A_TIME.match(self.title):
            raise _bad(f"{name} is a time and no title. Where the title of a block is cut off, "
                       "leave the block out, and say so in left_out")
        self.day = _day(given.get("day"), f"{name}: day")
        if self.day not in days:
            raise _bad(f"{name} on {self.day}: that is none of the days that the picture shows")
        last = given.get("end_day")
        self.end_day = self.day if last is None else _day(last, f"{name}: end_day")
        if self.end_day < self.day:
            raise _bad(f"{name}: end_day is before its day")
        self.all_day, self.begin, self.end = given.get("all_day", False), None, None
        if not isinstance(self.all_day, bool | None):
            raise _bad(f"{name}: all_day is true or false")
        self.last = days[-1]
        if self.all_day:
            if given.get("begin") is not None or given.get("end") is not None:
                raise _bad(f"{name} is said to last all day, and has a time")
            return
        self.top, self.left = given.get("top"), given.get("left")
        self.begin = _minutes(given.get("begin"), f"{name}: begin")
        if not hours[0] <= self.begin < hours[1]:
            raise _bad(f"{name} begins at {_shown(self.begin)}, and the picture shows the hours "
                       f"from {_shown(hours[0])} to {_shown(hours[1])}. One of the two is wrong")
        if given.get("end") is None:
            return
        self.end = _minutes(given["end"], f"{name}: end", True)
        if self.end == 0 and self.end_day == self.day:
            self.end = DAY // 60
        if _wall(self.end_day, self.end) <= _wall(self.day, self.begin):
            raise _bad(f"{name}: it ends at {_shown(self.end)}, and begins at "
                       f"{_shown(self.begin)}. One that ends on a later day has that as end_day")

    def whole(self) -> dict:
        """An entry for whole days, up to the last one that the picture shows."""
        return {"title": self.title, "day": str(self.day),
                "end_day": str(min(self.end_day, self.last))}

    def until(self, by: clock.Clock) -> int | None:
        """The moment of the end, None where it is not known: the picture does not show it, or the
        clock shows its time twice or not at all."""
        found = [] if self.end is None else by.moments(_wall(self.end_day, self.end))
        return found[0] if len(found) == 1 else None


def _placed(said: dict, entries: list[_Entry], begins: int) -> None:
    """Refuse a reading in which a meeting does not lie where its day and its time are on the grid.
    `begins` is the first time of a day that the picture shows.

    A model that sees very well where a block lies can still take its time for a rounder one, count
    on from the block above it, or be off by a column. So it says both, each for itself."""
    if not entries:
        return
    minute = _scale(said.get("lines"), "lines", "hour", "y", "further down",
                    lambda hour: _minutes(hour, "hour in lines", True))
    column = _scale(said.get("columns"), "columns", "day", "x", "further to the right",
                    lambda day: _day(day, "day in columns").toordinal())
    away = []
    for one in entries:
        top, left = _place(one.top), _place(one.left)
        if top is None or left is None:
            raise _bad(f"\"{one.title}\": top and left are numbers. They say where the block "
                       "begins, in the units of y in lines and of x in columns")
        lies = min(max(minute(top), 0), DAY // 60)
        in_time = -ABOVE <= lies - one.begin <= BELOW
        day = date.fromordinal(math.floor(min(max(column(left) + INSET, 1),
                                              date.max.toordinal())))
        if not in_time or day != one.day:
            # A model rounds what stands here to the nearest five minutes, so they are named.
            fits = one.begin if in_time else int((lies + ABOVE) // 5) * 5
            height = f" at {_shown(fits)}"
            if one.begin == begins < fits:
                # A grid that is scrolled can cut it off there, and then nobody sees its begin.
                height = ", but lower: leave it out if the upper edge of the grid cuts it off"
            away.append(f"\"{one.title}\" is said to begin on {one.day} at {_shown(one.begin)}, "
                        f"and its block lies on {day}{height}")
    if away:
        more = f"; and {len(away) - NAMED} more" if len(away) > NAMED else ""
        raise _bad(f"{'; '.join(away[:NAMED])}{more}. Look at each block again: in which column it "
                   "lies, and at which height. Leave out what you cannot settle, and say so in "
                   "left_out")


def _scale(given: Any, name: str, what: str, at: str, larger: str,
           read: Callable[[Any], int]) -> Callable[[float], float]:
    """What gives for a place on the picture the minute or the day that lies there, by two lines of
    the grid of which both are known."""
    two = [(read(one.get(what)), _place(one.get(at)))
           for one in (given if isinstance(given, list) else []) if isinstance(one, dict)]
    (first, begins), (last, ends) = sorted(two, key=itemgetter(0)) if len(two) == 2 else \
        ((0, None), (0, None))
    if begins is None or ends is None or first == last or begins >= ends:
        raise _bad(f"{name} has two lines of the grid, each with its {what} and its {at}. The "
                   f"later one lies {larger} and has the larger {at}")
    return lambda place: first + (place - begins) * (last - first) / (ends - begins)


def _once(meetings: list[dict], all_day: list[dict], by: clock.Clock) -> None:
    """Refuse a reading that has a meeting twice: with the same title and the same begin, whatever
    its end. A list beside the grid repeats what stands in it."""
    found: dict[tuple, str] = {}
    for one in (*meetings, *all_day):
        when = one.get("start") or one["day"]
        same = one["title"].casefold(), when
        if same in found:
            on = when if isinstance(when, str) else by.at(when).strftime("%Y-%m-%d at %H:%M")
            raise _bad(f"\"{found[same]}\" on {on} is there twice: give each meeting once, and "
                       "leave out what a list beside the calendar repeats")
        found[same] = one["title"]
