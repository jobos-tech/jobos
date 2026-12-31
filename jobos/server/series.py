"""What the agent of a job does again and again, because the person wants it so.

"Every weekday at eight, put the numbers of yesterday into the sheet" is a series: a text, days of
the week, a time of the day and a time zone. One run of it is ahead at any time. That is a task
(`jobos.server.chores`), which is with the agent, waits for its time (`jobos.server.later`) and has
the text as the words of the person. They can have it worked now, move it or close it as any other.
The next run is filed once this one is over, is off the list, or nobody sees any more how it goes on
(`Series.look`). While it is at work it can still have to wait again: Hermes refuses a chat that the
person has open. So

- a run that still waits when the next one would be due stays, and that one is passed over;
- after a time in which the server was off comes one late run and no more;
- a question about one run does not hold up the next.

A run is worked where the one before it was (`Workstreams.goes_on`), and the agent is asked once
where a series belongs.

**When a run is due** says `next_run`. The time is that of the clock of the zone, so noon stays noon
when the clocks change. One that they skip moves on by the gap, and of one that they show twice it
is the first. There is one run on a day at the most, also where the person changes the time.

The person alone makes, changes and ends a series. An agent proposes one with its question.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from jobos.server import autopilot, changes, chores, clock, later
from jobos.server.refused import Refused

NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
"""The days of the week. A series has them by their numbers, from 1."""

EVERY = {"day": "1234567", "weekday": "12345"}
"""The words for several days."""

WAY = "series"
"""By which way a run was handed over, as its turn has it."""

ONE_RUN = ("The person has this done again and again, and this turn is for one run. JobOS gives "
           "out the next one by itself: leave nothing over for it.")
"""What the text of a turn says of a run. An agent that reads "every day" can take the days to come
for something that it has not finished."""

TABLES = """
CREATE TABLE IF NOT EXISTS autopilot_series (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    job      TEXT NOT NULL REFERENCES jobs(slug),
    text     TEXT NOT NULL,                             -- in the words of the person
    days     TEXT NOT NULL,                             -- 12345 for Monday to Friday
    time     TEXT NOT NULL,                             -- HH:MM
    zone     TEXT NOT NULL,                             -- empty for a clock that has no name
    task     INTEGER REFERENCES tasks(id),              -- the run that was filed last, its turn,
    turn     INTEGER REFERENCES autopilot_turns(id),    -- and at which moment it is due
    at       REAL,
    added_at REAL NOT NULL,
    ended_at REAL
);
"""

_TIME = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")

_ROWS = ("SELECT s.*, COALESCE(u.state = 'waits', 0) AS waits, l.at AS due "
         "FROM autopilot_series s LEFT JOIN autopilot_turns u ON u.id = s.turn "
         "LEFT JOIN autopilot_times l ON l.turn = u.id")
"""The series, each with whether its last run still waits, and for which moment."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


# When a run is due

def days_of(given: object) -> str:
    """The days that a person names: `day` for every day, `weekday` for Monday to Friday, or days of
    the week, each by its name or its first letters, three at least. Raises `Refused` for every
    other text."""
    words = re.split(r"[,\s]+", given.strip().lower()) if isinstance(given, str) else [""]
    if len(words) == 1 and words[0] in EVERY:
        return EVERY[words[0]]
    found = [next((str(number) for number, name in enumerate(NAMES, 1)
                   if len(word) > 2 and name.lower().startswith(word)), "") for word in words]
    if not all(found):
        raise autopilot._bad("What repeats does so every day, every weekday, or on days of the "
                             "week by their names, as in monday,thursday")
    return "".join(sorted(set(found)))


def every(days: str) -> str:
    """How the days of a series are said, behind the word every."""
    names = [NAMES[int(day) - 1] for day in days]
    return next((word for word, those in EVERY.items() if those == days), "") or \
        " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def next_run(by: clock.Clock, days: str, time: str, after: float) -> float:
    """The first moment after `after` at which the clock `by` shows this time on one of the days."""
    hour, minute = map(int, time.split(":"))
    # From the day before on: a time that was skipped at the end of a day is on the next one.
    for ahead in itertools.count(-1):
        day = by.date(after) + timedelta(days=ahead)
        if str(day.isoweekday()) in days:
            wall = int(datetime(day.year, day.month, day.day, hour, minute,
                                tzinfo=timezone.utc).timestamp())
            moments = by.moments(wall) or [wall - by.offset(wall - clock.FURTHEST)]
            if moments[0] > after:
                return float(moments[0])


# The series

class Series:
    """What repeats on one server. `store` is its records."""

    def __init__(self, store):
        self.store = store

    def add(self, job: str, text: object, every: object, at: object, zone: object,
            way: str) -> dict:
        """Have the agent do what `text` says on these days at the time `at`, by the clock of the
        time zone or without one by that of the job. The first run is filed at once. -> the series,
        as `told` has it. Refused are 409 `off`, and 400 `bad_request` and 400 `too_long` for what
        cannot repeat."""
        with self.store.transaction() as db:
            self.store.autopilot._held_on(job)
            now = self.store.clock()
            new = {"text": _text(text), "days": days_of(every), "time": _time(at),
                   "zone": self._zone(job, zone)}
            number = db.execute("INSERT INTO autopilot_series (job, text, days, time, zone, "
                                "added_at) VALUES (?, ?, ?, ?, ?, ?)",
                                (job, *new.values(), now)).lastrowid
            one = self._found(job, number)
            self._said(db, one, way, "added", now)
            self._file(db, one, now)
        return self._one(job, number)

    def change(self, job: str, number: int | str, way: str, text: object = None,
               every: object = None, at: object = None, zone: object = None) -> dict:
        """Give a series what is given of a text, days, a time and a zone. That holds for the run
        ahead as well. One that is due keeps its time, and one that has begun goes on as it is. ->
        the series, as `told` has it. Refused are 404 `no_series`, 409 `ended`, and what `add`
        refuses of these."""
        with self.store.transaction() as db:
            now, before = self.store.clock(), self._found(job, number)
            given = {**({} if text is None else {"text": _text(text)}),
                     **({} if every is None else {"days": days_of(every)}),
                     **({} if at is None else {"time": _time(at)}),
                     **({} if zone is None else {"zone": self._zone(job, zone)})}
            if not given:
                raise autopilot._bad("Say what is to be different: the text, the days, the time or "
                                     "the time zone")
            one = {**before, **given}
            db.execute("UPDATE autopilot_series SET text = ?, days = ?, time = ?, zone = ? "
                       "WHERE id = ?", (one["text"], one["days"], one["time"], one["zone"],
                                        one["id"]))
            self._said(db, one, way, "changed", now)
            if one["waits"]:
                db.execute("UPDATE tasks SET text = ?, author = ? WHERE id = ?",
                           (one["text"], self._from(one), one["task"]))
                db.execute("UPDATE autopilot_turns SET words = ? WHERE id = ?",
                           (one["text"], one["turn"]))
                if one["due"] is not None and one["due"] > now:
                    self._due(db, one, now, now)
        return self._one(job, one["id"])

    def end(self, job: str, number: int | str, way: str) -> dict:
        """End a series. The run ahead is not needed then, and one that has begun goes on. -> the
        series, as `told` has it. Refused are 404 `no_series` and 409 `ended`."""
        with self.store.transaction() as db:
            now, one = self.store.clock(), self._found(job, number)
            db.execute("UPDATE autopilot_series SET ended_at = ? WHERE id = ?", (now, one["id"]))
            self._said(db, one, way, "ended", now)
            if one["waits"]:
                self.store.tasks.put(db, one["task"], "closed", now, why="dismissed")
        return self._one(job, one["id"])

    def look(self) -> None:
        """File the next run of every series that has none ahead and none at work, in each job whose
        autopilot is on. The server calls this again and again."""
        which = f"{_ROWS} WHERE s.ended_at IS NULL AND u.state IN ('over', 'unknown') ORDER BY s.id"
        if not self._on(self.store._all(which)):
            return
        with self.store.transaction() as db:
            for one in self._on(self.store._all(which)):
                self._file(db, one, self.store.clock())

    def beside(self, turn: sqlite3.Row) -> list[str]:
        """What the text of a turn says where its task is a run of a series, or nothing."""
        return [ONE_RUN] if self.store._one(
            "SELECT 1 FROM autopilot_turns WHERE task = ? AND way = ?", (turn["task"], WAY)) else []

    def told(self, job: str) -> list[dict]:
        """The series of a job, the first one at the beginning, also those that were `ended`: the
        number `id`, the `text`, the `days`, the `time` and the `zone`, how the page `says` these,
        when it was `added`, and the `task` of the run ahead with the moment at which that is
        `next` due. Both are None where no run waits."""
        return [{**{key: row[key] for key in ("id", "text", "days", "time", "zone")},
                 "says": self._says(row), "added": row["added_at"], "ended": row["ended_at"],
                 "task": row["task"] if row["waits"] else None,
                 "next": row["due"] if row["waits"] else None}
                for row in self.store._all(f"{_ROWS} WHERE s.job = ? ORDER BY s.id", (job,))]

    # The rows

    def _file(self, db, one, now: float) -> None:
        """File the next run of a series, on a later day than the last one was due."""
        pilot, job, since = self.store.autopilot, one["job"], now
        if one["at"] is not None:
            by = self._by(one)
            since = max(now, by.day(by.date(one["at"]))[1] - 1)
        task = chores.file(db, job, self._from(one), one["text"], now)
        turn = pilot._made(db, job, task, WAY, one["text"], now)
        if one["task"] is not None:
            self.store.workstreams.goes_on(db, job, task, one["task"], now)
        db.execute("UPDATE autopilot_series SET task = ?, turn = ? WHERE id = ?",
                   (task, turn, one["id"]))
        time = self._due(db, {**one, "turn": turn}, since, now)
        pilot.say(job, now, "handed_over", task, later._why(job, later.SERIES, time), turn=turn,
                  db=db)

    def _due(self, db, one, after: float, now: float) -> later.Time:
        """Have the run ahead wait for the first moment of the series after another one."""
        by = self._by(one)
        time = later.by_clock(by, next_run(by, one["days"], one["time"], after))
        self.store.later.put(db, one["job"], one["turn"], time, later.SERIES, now)
        db.execute("UPDATE autopilot_series SET at = ? WHERE id = ?", (time.at, one["id"]))
        return time

    def _on(self, rows: list) -> list:
        return [one for one in rows if self.store.autopilot.is_on(one["job"])]

    def _said(self, db, one, way: str, what: str, now: float) -> None:
        """Leave a line on a series in the log and in the record of changes."""
        says = "" if what == "ended" else f", {self._says(one)}"
        self.store.autopilot.say(one["job"], now, "series", None,
                                 f"you {what} number {one['id']}{says}", db=db)
        changes.made(db, now, way, f"series_{what}", one["job"], str(one["id"]))

    def _by(self, one) -> clock.Clock:
        return clock.by_zone(one["job"], one["zone"]) if one["zone"] else \
            clock.of(self.store, one["job"])

    def _zone(self, job: str, zone: object) -> str:
        """The name of a time zone as it is kept, or of the clock of the job where none is given.
        Raises `Refused` for one whose rules this computer does not know."""
        by = clock.of(self.store, job) if zone is None else clock.by_zone(job, later._zone(zone))
        if by.name is not None and not by.known:
            raise autopilot._bad(f"This computer does not know the rules of {by.name}, so it could "
                                 "not tell when a time comes there")
        return by.name or ""

    @staticmethod
    def _says(one) -> str:
        return f"every {every(one['days'])} at {one['time']} {one['zone']}".rstrip()

    def _from(self, one) -> str:
        """What stands in the place of the author of a run."""
        says = self._says(one)
        return says[0].upper() + says[1:]

    def _one(self, job: str, number: int) -> dict:
        return next(one for one in self.told(job) if one["id"] == number)

    def _found(self, job: str, number: int | str) -> dict:
        """The row of a series of a job that goes on, by its number."""
        text = str(number) if type(number) in (int, str) else ""
        row = self.store._one(f"{_ROWS} WHERE s.job = ? AND s.id = ?", (job, int(text))) \
            if re.fullmatch(r"[0-9]{1,18}", text) else None
        if row is None:
            raise Refused(404, "no_series", "Nothing of that number repeats in this job. `jobos "
                                            f"server autopilot {job} repeats` lists what does.")
        if row["ended_at"] is not None:
            raise Refused(409, "ended", f"Number {row['id']} was ended, and does not repeat any "
                                        "more.")
        return dict(row)


def _text(given: object) -> str:
    text = autopilot._typed(given, "What is repeated", autopilot.WORDS)
    if not text:
        raise autopilot._bad("What is repeated has a word at least")
    return text


def _time(given: object) -> str:
    match = _TIME.fullmatch(given.strip()) if isinstance(given, str) else None
    if match is None:
        raise autopilot._bad("The time at which something repeats is one of the day, as in 08:00")
    return f"{int(match[1]):02}:{match[2]}"
