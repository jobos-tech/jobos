"""Which window was in front of a recorded computer, as the server's records keep it.

A recorded computer notes each window that comes to the front: the moment, the application and the
title. It writes this log in files, one for each period as for its recordings. What one file says is
a *stretch* here. The table `front` has a row for each window of it, from the moment at which the
window came until the next one came or the stretch ended. No two rows of a pairing hold the same
moment, and a time of which nobody noted anything has no row. A row also has when its file was
begun, because the file that was begun last tells of a moment, in whatever order they come.

While something was open that is not recorded, the log says so and not what it was. Such a row has
no application, no name and no title.

Beside its windows a file can say when **nobody touched the computer**: from the last key or mouse
event before such a time to the next one after it, or to the end of the file. The table `touches`
has these times. It also has the time of every file whose computer says that at all, so that the
rest of it is known for time in which somebody was there. Which key it was, where the mouse went and
how often is nowhere, because the computer does not say it. Two files can both have the last minute
before the later one was begun, so what is kept of a pairing is put together when it is asked for.

A title is a word that stood on the screen, and goes as such a word does. The times without a touch
go with the windows, always in one transaction:

- The deletion of a stretch takes out the rows of that time and of every recording that goes with
  it, also of one that the server has not got (`jobos.server.deletion.around`). A row that reaches
  into the time of a picture that stays is cut there and keeps that part.
- A log that comes after the deletion brings nothing back (`Front.take`).
- The rows of a recording go that is turned away because of a deletion (`deletion.let_go`).
- The setting `screen_text.keep_days`, which limits for how long the words on the screens are kept,
  counts for the log as well (`Front.expire`).
- What is secret in it is left out before it is kept (`jobos.server.scrub`), and goes from the
  titles that were kept before (`Front.renewed`).
"""

from __future__ import annotations

import bisect
import math
import operator
import re
import sqlite3
from typing import Callable, Collection, Iterable, NamedTuple, Sequence

from jobos import ring
from jobos.server import notes, scrub
from jobos.server.refused import Refused

REACH = ring.PERIOD + ring.LATE_SECONDS
"""No row is longer than this many seconds, because no stretch counts for more (`Front.take`): it is
as long as a recording can be."""

BEFORE = 60
"""How many seconds before its file a time can have begun in which nobody touched the computer. A
computer says so once it has lasted for that long, and the file can have been begun meanwhile. What
lasts longer already has been said by the file before."""

NAMELESS = "not named"
"""What an application is called of which a computer sent an empty name."""

LONGEST = 300
"""How many characters are kept of an application, of its name and of a title."""

EXACT_SECONDS = 1
"""How long after its moment a picture can have been taken. A recording is named by the second in
which it was begun, and the moments of its pictures are counted from there. The log has tenths of a
second."""

DAY = 24 * 3600

TABLES = """
CREATE TABLE IF NOT EXISTS front (
    client TEXT NOT NULL REFERENCES clients(id),
    start  REAL NOT NULL,
    until  REAL NOT NULL,
    app    TEXT,        -- as the computer's system calls it, NULL for a time that was left out
    name   TEXT,        -- as a person calls it
    title  TEXT,        -- NULL where the computer keeps no titles
    begun  REAL NOT NULL,   -- when the file of the log was begun that says this
    PRIMARY KEY (client, start)
);
CREATE INDEX IF NOT EXISTS front_by_start ON front (start);
CREATE TABLE IF NOT EXISTS touches (
    client TEXT NOT NULL REFERENCES clients(id),
    nobody INTEGER NOT NULL,    -- 1 for a time from the last touch to the next one or to the end of
                                -- the file, 0 for the time of a file that says when that is so
    start  REAL NOT NULL,
    until  REAL NOT NULL,
    PRIMARY KEY (client, nobody, start)
);
CREATE INDEX IF NOT EXISTS touches_by_start ON touches (start);
"""

_PUT = ("INSERT INTO front (client, start, until, app, name, title, begun) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)")

_THERE = "client = ? AND start > ? AND start < ? AND until > ?"
"""The rows of a pairing that hold a moment of a time. They are looked for from the longest row
before its beginning on."""

_TOUCH = ("INSERT INTO touches (client, nobody, start, until) VALUES (?, ?, ?, ?) "
          "ON CONFLICT (client, nobody, start) DO UPDATE SET until = MAX(until, excluded.until)")

TITLES = ("SELECT start, client, title FROM front WHERE title IS NOT NULL "
          "AND (start, client) < (?, ?) ORDER BY start DESC, client DESC LIMIT ?")
"""The next titles that are gone over for what is secret in them (`screen_text.Kept`)."""


class Stretch(NamedTuple):
    """What one file of the log says: from when to when it was written, in seconds since 1970, and
    its windows in the order in which they were noted, each as the moment at which it came, the
    application, its name and the title. The last three are None for one that was left out.
    `untouched` are the times in which nobody touched the computer, each from when to when, and
    None where the computer does not say it."""

    first: float
    last: float
    rows: list[tuple[float, str | None, str | None, str | None]]
    untouched: Sequence[tuple[float, float]] | None = None


def _cleaned(title: str | None, secret: Collection[str]) -> str | None:
    """A title without what is secret in it. Each goes by itself: two in one call would count as two
    lines of one picture."""
    return title and scrub.cleaned([title], secret)[0]


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def begun(windows: list[dict], at: float) -> int:
    """How many of these windows, or of these turns, had come to the front by a moment. They are in
    the order of time, so a long list is not gone through for each question."""
    return bisect.bisect_right(windows, at, key=operator.itemgetter("start"))


def during(windows: list[dict], first: float, last: float) -> list[dict]:
    """Those of these windows, or of these turns, that were in front at a moment from `first` up to
    `last`. They are one computer's and in the order of time. Where the logs of two pairings
    overlap, the window that came later counts."""
    there = windows[max(0, begun(windows, first) - 1):begun(windows, last)]
    return [window for window in there if window["start"] < last and first < window["until"]]


def cut(windows: Iterable[dict], first: float, last: float) -> list[dict]:
    """What of these windows lies between the two moments."""
    return [{**window, "start": max(window["start"], first), "until": min(window["until"], last)}
            for window in windows if window["start"] < last and first < window["until"]]


def without(first: float, last: float,
            spans: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """What is left of the time from `first` up to `last` without these spans, in its order."""
    left = []
    for begins, ends in sorted(spans):
        if first < min(begins, last):
            left.append((first, min(begins, last)))
        first = max(first, ends)
    if first < last:
        left.append((first, last))
    return left


def joined(windows: Iterable[dict], *keys: str) -> list[dict]:
    """These windows, which are in the order of time, with every run of one computer's that are the
    same in `keys` made one.

    The log goes into a new file with every period, and each file begins with the window that is in
    front. So one that stays there is in all of them, and the moments between the last write of a
    file and the first of the next one are in none. Two windows follow each other where no more than
    `ring.LATE_SECONDS` lie between them, which is the rule for two recordings as well."""
    found: list[dict] = []
    last: dict[str, dict] = {}
    for window in windows:
        before = last.get(window["client"])
        if (before is not None and window["start"] - before["until"] <= ring.LATE_SECONDS
                and all(window[key] == before[key] for key in keys)):
            before["until"] = window["until"]
        else:
            last[window["client"]] = one = dict(window)
            found.append(one)
    return found


def turns(windows: Iterable[dict]) -> list[dict]:
    """The turns of the applications by these windows, which are in the order of time: from when to
    when each was in front, for as long as its windows follow each other, whatever their titles
    are. A time that was left out is a turn as well, without a name.

    One application is taken out of the turns, and never out of the windows before they are made
    turns: two of its windows with another one between them would follow each other then."""
    return joined(windows, "name")


def of_picture(picture: dict, every: list[dict]) -> list[tuple[float, float, dict]]:
    """The times for which a picture shows its application, in their order: each from when to when,
    and the turn in which it lies. `every` are the `turns` of the computer around the picture, which
    was taken `at` a moment and stands for the time from `from` up to `to`.

    A picture belongs to the application that was in front at the moment at which it was taken
    (`_at_picture`). Of the time for which it stands it has all in which that one was in front, and
    nothing of another one's. That can be several times: where somebody looked into another
    application and was back before the next picture was taken, the screen looked as it did before.

    There is nothing where nobody noted what was in front at that moment."""
    begins, ends = picture["from"], picture["to"]
    its = _at_picture(picture, every)
    return [] if its is None else [
        (max(begins, turn["start"]), min(ends, turn["until"]), turn)
        for turn in during(every, begins, ends) if turn["name"] == its["name"]]


def window_of(picture: dict, windows: list[dict]) -> dict | None:
    """The window that was in front when a picture was taken, of its application (`of_picture`). It
    has no name where something was left out then, and no title where the picture was taken between
    two files of the log that have two titles for the application. None is given where nobody noted
    what was in front."""
    its = _at_picture(picture, turns(windows))
    return its and (_at_picture(picture, [window for window in windows
                                          if window["name"] == its["name"]])
                    or {**its, "title": None})


def _at_picture(picture: dict, every: list[dict]) -> dict | None:
    """The one of these turns, or of these windows, that was in front when a picture was taken.

    The moment is known to `EXACT_SECONDS`. Where another one came to the front within them, the
    picture can be of either, and is of the one that was in front for longer while it stands. So the
    first picture of a recording is of the first window of the log that was begun with it. Where
    something was left out in these seconds, it is of the other one all the same.

    The last picture of a recording can have been taken after the next one began, which ends its
    stretch, or up to `EXACT_SECONDS` after the last write of the log. It is of the one that was in
    front until then."""
    begins, ends = picture["from"], picture["to"]
    at = min(picture["at"], ends)
    there = during(every, begins, ends)
    near = ([turn for turn in there if turn["start"] < at + EXACT_SECONDS and at < turn["until"]]
            or [turn for turn in there if 0 <= at - turn["until"] < EXACT_SECONDS])
    return max(near, default=None, key=lambda turn: (
        turn["name"] is not None, min(ends, turn["until"]) - max(begins, turn["start"])))


def lasting(windows: Iterable[dict]) -> list[tuple[str | None, float, int]]:
    """For how long each application was in front by these windows and how often it came there: its
    name, the seconds and the times. The longest is the first, and what was left out is the last,
    with None in the place of a name. An application came to the front once for each of its
    `turns`."""
    sums: dict[str | None, tuple[float, int]] = {}
    for turn in turns(windows):
        seconds, times = sums.get(turn["name"], (0, 0))
        sums[turn["name"]] = seconds + turn["until"] - turn["start"], times + 1
    return [(name, seconds, times) for name, (seconds, times) in sorted(
        sums.items(), key=lambda one: (one[0] is None, -one[1][0], one[0]))]


def duration(seconds: float) -> str:
    """How long something was in front: to the minute, and below one to the second."""
    whole = max(1, round(seconds))
    if whole < 60:
        return f"{whole} s"
    hours, minutes = divmod((whole + 30) // 60, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def having(app: str) -> Callable[[str | None], bool]:
    """A function that says of the name of an application whether it has `app` in it, whatever the
    case. What was left out has no name, so it is none. An `app` without a letter is refused."""
    part = notes.compared(app.strip())
    if not part:
        raise Refused(400, "bad_query", "an application is asked for by a part of its name")
    return lambda name: name is not None and part in notes.compared(name)


SIGNED_OUT = "JobOS: a day of recording"
"""The title of the server's page before anybody has signed in (`pagefiles/index.html`)."""

_BROWSER = re.compile("browser|chrom|edge|epiphany|firefox|opera|safari|vivaldi", re.IGNORECASE)
"""What a browser has in its name, or in what its system calls it."""


def of_the_page(jobs: Iterable[str]) -> Callable[[dict], bool]:
    """A function that says of a window whether a browser showed JobOS's own page in it. `jobs` are
    the names of the server's jobs.

    The page has the name of its job in every title, behind a word that the title of another page
    can begin with too, such as that of a forum in which somebody asks about JobOS. So the two count
    together. The page of a server with other jobs is not known, nor is a title with a name that a
    job had once."""
    begins = (SIGNED_OUT, *(f"JobOS: {name}, " for name in jobs))
    return lambda window: bool((window["title"] or "").startswith(begins)
                               and _BROWSER.search(f"{window['app']} {window['name']}"))


def named(windows: Iterable[dict], app: str) -> list[dict]:
    """Those of the windows, or of the turns, whose application has `app` in its name."""
    its = having(app)
    return [window for window in windows if its(window["name"])]


class Front:
    """The log of the windows of one server, asked for by the pairings of its computers. `store` is
    the server's records, whose one connection and lock everything here goes over."""

    def __init__(self, store):
        self._store = store

    def _ago(self, days: int) -> float:
        """The moment that lies `days` days back, and before every other one for 0, which is no
        limit."""
        return self._store.clock() - days * DAY if days else -math.inf

    def take(self, client: str, stretches: Iterable[Stretch], keep_days: int = 0) -> None:
        """Keep what these stretches of a pairing say, in the place of all that was kept of their
        time and was begun no later than they were. To take the same ones a second time changes
        nothing.

        Two times are passed over without a word: what lies around a stretch that was deleted
        (`deletion.passed_over`), and what is past `keep_days` (`expire`). What is kept of them
        stays as it is. The deletions are asked for in the transaction that writes the rows, so a
        deletion either is there by then, or finds the rows and takes them out.

        Two files of a computer can share the seconds in which the later one was begun. What the
        later one says of these counts, from its beginning on, also where it came first
        (`_begun_later`). So it is within a file whose computer had its clock set back: from the
        moment on that a window names, what was noted before it does not count.

        A time in which nobody touched the computer can have begun before its file (`BEFORE`), and
        so before a deletion that was asked for before that. What lies around a deleted stretch is
        passed over there as for a file that was begun when that time began.

        A stretch counts for `REACH` at the most. A computer that slept writes in the file that it
        had open once more when it wakes, and the window that was in front as it fell asleep was
        not in front until then. It is not cut by the end of the period in which it begins: a file
        that was begun a moment before its period would lose nearly all that it says.
        """
        # That module imports the records, which import this one, so it is looked up when it is
        # needed.
        from jobos.server import deletion

        # What is kept of a text is settled before the transaction, for whose lock every delivery
        # waits. A title is cleaned before it is cut, because nobody can tell half a key.
        secret = self._store.variables.secret(client)
        taken = [(first, min(last, first + REACH),
                  [(at, *(text and text[:LONGEST] for text in (app, name, _cleaned(title, secret))))
                   for at, app, name, title in rows], untouched)
                 for first, last, rows, untouched in sorted(stretches,
                                                            key=lambda stretch: stretch.first)]
        with self._store.transaction() as db:
            passed = deletion.passed_over(self._store, client)
            for first, last, rows, untouched in taken:
                past = -math.inf, self._ago(keep_days)
                said = [] if untouched is None else [
                    (0, first, last), *((1, since, until) for since, until in untouched)]
                for nobody, since, until in said:
                    for begins, ends in without(max(since, first - BEFORE), min(until, last),
                                                [past, *passed(min(since, first))]):
                        db.execute(_TOUCH, (client, nobody, begins, ends))
                for begins, ends in without(first, last, [
                        past, *passed(first),
                        *self._begun_later(db, client, first, last)]):
                    self._windows_out(db, client, begins, ends)
                    for at, *window in reversed(rows):
                        start = max(at, begins)
                        if start < ends:
                            db.execute(_PUT, (client, start, ends, *window, first))
                            ends = start

    def _begun_later(self, db: sqlite3.Connection, client: str, first: float,
                     last: float) -> list[tuple[float, float]]:
        """The times of which the files tell that are kept of a pairing and were begun after `first`
        and before `last`. Each goes from the beginning of its file, which can lie before the first
        window of it, to the end of the last one that is left. Some can lie behind `last`."""
        return [tuple(row) for row in db.execute(
            "SELECT begun, MAX(until) FROM front WHERE client = ? AND start > ? AND start < ? "
            "AND begun > ? GROUP BY begun", (client, first, last + REACH, first))]

    def expire(self, keep_days: int) -> int:
        """Delete every row that is past `keep_days`: its window came longer ago than that many
        days, 0 being no limit. Returns of how many windows."""
        with self._store.transaction() as db:
            db.execute("DELETE FROM touches WHERE start < ?", (self._ago(keep_days),))
            return db.execute("DELETE FROM front WHERE start < ?",
                              (self._ago(keep_days),)).rowcount

    def take_out(self, db: sqlite3.Connection, client: str, first: float, last: float) -> int:
        """Take what was kept of a pairing from `first` up to `last` out of the records, in the
        transaction of the caller. A row that reaches out of that time keeps what lies outside.
        Returns how many windows were in front in it."""
        its = client, first - REACH - BEFORE, last, first
        rests = db.execute(f"SELECT nobody, start, until FROM touches WHERE {_THERE}",
                           its).fetchall()
        db.execute(f"DELETE FROM touches WHERE {_THERE}", its)
        for nobody, start, until in rests:
            for begins, ends in ((start, first), (last, until)):
                if begins < ends:
                    db.execute(_TOUCH, (client, nobody, begins, ends))
        return self._windows_out(db, client, first, last)

    def would_go(self, db: sqlite3.Connection, client: str, first: float,
                 last: float) -> set[tuple[str, float]]:
        """What `take_out` would take or cut of a pairing: each window that was in front, and each
        time in which nobody touched the computer, by its kind and its beginning."""
        return {(kind, start) for kind, start in db.execute(
            f"SELECT 'window', start FROM front WHERE {_THERE} UNION ALL "
            f"SELECT 'nobody', start FROM touches WHERE {_THERE} AND nobody = 1",
            (client, first - REACH, last, first, client, first - REACH - BEFORE, last, first))}

    def _windows_out(self, db: sqlite3.Connection, client: str, first: float, last: float) -> int:
        """The same for the windows alone, whose place others take."""
        its = client, first - REACH, last, first
        cut = db.execute(f"SELECT * FROM front WHERE {_THERE} AND (start < ? OR until > ?)",
                         (*its, first, last)).fetchall()
        gone = db.execute(f"DELETE FROM front WHERE {_THERE}", its).rowcount
        secret = self._store.variables.secret(client) if cut else []
        for _, start, until, app, name, title, begun in cut:
            # The later part has another beginning, and `Texts.renew` can have been there already.
            title = _cleaned(title, secret)
            for begins, ends in ((start, first), (last, until)):
                if begins < ends:
                    db.execute(_PUT, (client, begins, ends, app, name, title, begun))
        return gone

    def renewed(self, row: sqlite3.Row, secret: Collection[str]) -> bool:
        """Leave out of a title that is kept (`TITLES`) what is secret in it. Returns whether that
        changed it. One that was taken anew since it was read stays as it came."""
        title = _cleaned(row["title"], secret)
        if title == row["title"]:
            return False
        with self._store.transaction() as db:
            return db.execute(
                "UPDATE front SET title = ? WHERE client = ? AND start = ? AND title = ?",
                (title, row["client"], row["start"], row["title"])).rowcount == 1

    def between(self, clients: Collection[str], start: float, end: float) -> list[dict]:
        """The windows that were in front of the computers of these pairings from `start` up to
        `end`, in the order of time and cut at both, so that their lengths can be added up: each
        with `client`, `start`, `until`, `app`, `name`, `title` and `left_out`. One that stayed in
        front over the end of a file of the log is one window (`joined`). Whether a pairing exists,
        and of which job it is, is for the caller to know."""
        rows = self._rows("client, start, until, app, name, title", clients, start, end)
        return joined(cut(({**dict(row), "left_out": row["app"] is None} for row in rows),
                          start, end), "app", "name", "title")

    def touches(self, clients: Collection[str], start: float, end: float,
                ) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
        """The times from `start` up to `end` in which nobody touched the computer of these
        pairings, and those in which somebody did, at least once a minute. Both are in their order
        and cut at both ends, and no two of one kind meet. Of a computer that does not say it there
        are none of either."""
        told: list[tuple[float, float]] = []
        nobody: list[tuple[float, float]] = []
        for kind, since, until in self._rows("nobody, start, until", clients, start, end,
                                             "touches", BEFORE):
            found = nobody if kind else told
            since, until = max(since, start), min(until, end)
            if found and since <= found[-1][1]:
                since, before = found.pop()
                until = max(before, until)
            found.append((since, until))
        return nobody, [part for one in told for part in without(*one, nobody)]

    def noted(self, clients: Collection[str], start: float,
              end: float) -> list[tuple[float, float]]:
        """The times of which the log of these pairings says something, be it that something was
        left out: one for each window that was in front between `start` and `end`, not cut at the
        two, in the order in which they begin."""
        return [tuple(row) for row in self._rows("start, until", clients, start, end)]

    def names(self, clients: Collection[str], start: float | None = None,
              end: float | None = None) -> list[str]:
        """What the applications are called that were in front of the computers of these pairings
        from `start` up to `end`, in the order of their names. None stands for no such end. Names
        that differ in nothing but their case are one, because `having` finds each by the other."""
        rows = self._rows("DISTINCT name", clients, -math.inf if start is None else start,
                          math.inf if end is None else end, order="name")
        # What was left out has no name. Of names that are one the first is kept.
        names = {notes.compared(row["name"]): row["name"]
                 for row in reversed(rows) if row["name"] is not None}
        return [names[compared] for compared in sorted(names)]

    def has(self, clients: Collection[str]) -> bool:
        """Whether there is a log of the computer of any of these pairings, of whatever time."""
        return bool(self._store._all(
            f"SELECT 1 FROM front WHERE client IN ({', '.join('?' * len(clients))}) LIMIT 1",
            tuple(clients)))

    def _rows(self, what: str, clients: Collection[str], start: float, end: float,
              table: str = "front", more: float = 0,
              order: str = "start, client") -> list[sqlite3.Row]:
        """The rows of a table that hold a moment of a time. None is longer than `REACH` and
        `more`."""
        return self._store._all(
            f"SELECT {what} FROM {table} WHERE client IN ({', '.join('?' * len(clients))}) "
            f"AND start > ? AND start < ? AND until > ? ORDER BY {order}",
            (*clients, start - REACH - more, end, start))
