"""The names of a day's work: pieces of work, each with a number, a title, its time, and a sentence
for each day on which it was worked on.

A piece goes on over as many days as it takes. Its time is kept in rows (`work_times`), and each row
is time that counts: whole minutes that one pairing recorded. A stretch with a gap inside is two
rows. So the length of anything is the sum of its rows, and no second number can differ from it. No
two rows of a job hold the same minute, which whoever writes one makes sure of in the transaction
that writes. A row without a piece is time that somebody took out of every piece, or that the daily
pass was shown and left without a name.

The day of a row and that of a sentence are worked out from their minutes by the clock of the job. A
job that gets another time zone keeps its hours, and some of them move to the day before or after,
as its recordings do.

A piece that was joined to another one counts to that one on every day and keeps its own rows, its
title and its sentences. Whoever reads follows `part_of` (`Work.rows`), so nothing has to be brought
back when the two are taken apart.

A title and a sentence say for which time they were given (`rests`). The time of a piece changes
afterward, and a name can still have come from what stood on the screen in a stretch that is in
another piece by now. A deletion goes by that (`gone_with`): it takes the time whose recordings go,
and what rests on it. A piece without a minute is taken out with its title, because no deletion
would find it afterward.

`Work.day`, `Work.hours` and `Work.piece` say what the time went to: that of a day, that of several,
and that of one piece. What has a row is given by its row. The rest is cut into stretches at each
question (`jobos.server.work_cut`) and kept nowhere, because the words of a day still change while
they are read. In every answer a *stretch* has

- `from`, `to` and `minutes`, which are those that count;
- `times`, the counted parts as `[client, from, to]`, and `clients`, the pairings that spoke for
  them, in the order in which they first did;
- `gaps`, what lies within it and does not count, as `[from, to, why]`. `why` is `not_recorded`,
  `deleted` or `still`, for time in which nothing happened;
- `untouched`, those of the gaps in which nothing happened because nobody touched the computer, as
  `[from, to]`. It is missing where there are none. In `gaps` they are `still`, a word that a JobOS
  on another computer knows also where it is older than this one (`_readable`).
"""

from __future__ import annotations

import json
import re
import sqlite3
from bisect import bisect_right
from datetime import date, timedelta
from itertools import pairwise
from typing import Iterable, Sequence

from jobos.server import digest, front, statements, text_search, timeline, work_cut
from jobos.server.clock import Clock
from jobos.server.notes import compared
from jobos.server.refused import Refused

HOLE, STILL = 60 * work_cut.NUMBERS.hole, 60 * work_cut.NUMBERS.still
"""From so many seconds on in which nothing counts, two rows of a piece are two stretches, and from
so many on in which nothing happened, these do not count."""

MOST_DAYS = 31
"""Of how many days the hours are given at once, and how many days of a piece, the newest."""

KNOWN_DAYS, KNOWN = 30, 30
"""A day can go on with the pieces that were worked on from so many days before it on, and so many
of them are given at the most."""

CORRECTED = 3
"""Of how many stretches that were taken out of a piece the head is given, the newest."""

OPEN_DAYS, OPEN_LEAST = 7, 15
"""So many days before a day are looked through for time without a name of which somebody can say
what it was, and one is given where that is so many minutes."""

OTHERS = 10
"""How many pieces are given where the words of a question fit several."""

LATEST = 2 ** 62
"""Later than every moment of the records."""

_NUMBER = re.compile(r"[0-9]{1,18}")
"""The number of a piece as somebody asks for it. A longer one is none that the records can hold."""

# Times are seconds since 1970. Those of a stretch are whole minutes. `rests` is a list of
# `[client, from, to]` as JSON. For the title that an agent gave these are the times of the entry
# with which it began the piece, for one that the person gave all that the piece had at that moment,
# and for a sentence the times of its piece on that day. The tables do not refer to each other with
# `REFERENCES`: what is left of them is written anew when something is taken out of the records.
TABLES = """
CREATE TABLE IF NOT EXISTS work (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,     -- which a person and an agent say
    job      TEXT NOT NULL REFERENCES jobs(slug),
    title    TEXT NOT NULL,
    was      TEXT,                                  -- an agent's title that the person replaced
    writer   TEXT NOT NULL,                         -- of the title: person, pass, chat or mcp
    rests    TEXT NOT NULL,
    part_of  INTEGER,                               -- the piece to which it was joined
    joined   TEXT,                                  -- who joined it or took it apart
    counts   INTEGER NOT NULL DEFAULT 1,            -- 0 for what is no work
    counted  TEXT,                                  -- who said that it is none, or that it is
    made     REAL NOT NULL,
    changed  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS work_times (
    job      TEXT NOT NULL REFERENCES jobs(slug),
    start    INTEGER NOT NULL,
    until    INTEGER NOT NULL,
    client   TEXT NOT NULL REFERENCES clients(id),  -- the pairing that spoke for these minutes
    work     INTEGER,                               -- NULL for time in no piece
    writer   TEXT NOT NULL,
    was      INTEGER,                               -- the piece out of which it was taken
    at       REAL NOT NULL,                         -- when it was written
    PRIMARY KEY (job, start)
);
CREATE TABLE IF NOT EXISTS work_sentences (
    work     INTEGER NOT NULL,
    at       INTEGER NOT NULL,                      -- the first minute of which it tells
    rests    TEXT NOT NULL,
    text     TEXT NOT NULL,
    writer   TEXT NOT NULL,
    written  REAL NOT NULL,
    PRIMARY KEY (work, at)
);
"""


NAMED = """
CREATE TRIGGER IF NOT EXISTS deletions_name_work BEFORE INSERT ON deletions
WHEN NEW.work IS NULL BEGIN
    SELECT RAISE(ABORT, 'this deletion does not say what it did with the names of the work');
END
"""
"""Ends every deletion that does not say how many pieces of work lost time, as `statements.NAMED`
does for the statements: a server that was started before there were names would leave them."""


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open, and the trigger on its deletions.
    Safe to run again."""
    # The trigger is no part of `TABLES`, because it has a semicolon within.
    for statement in (*filter(None, map(str.strip, TABLES.split(";"))), NAMED):
        connection.execute(statement)


# What the records hold

def pieces_of(db: sqlite3.Connection, job: str) -> dict[int, dict]:
    """The pieces of a job by their numbers: the row of each, without what its title rests on, and
    in `counts_to` the one to which its time counts. That is the last one to which `part_of` leads,
    or the piece itself."""
    pieces = {row["id"]: dict(row) for row in db.execute(
        "SELECT id, title, was, writer, part_of, counts FROM work WHERE job = ? ORDER BY id",
        (job,))}
    for piece in pieces.values():
        end = piece
        while end["part_of"] is not None:
            end = pieces[end["part_of"]]
        piece["counts_to"] = end["id"]
    return pieces


def _worked(db: sqlite3.Connection, job: str, pieces: dict[int, dict],
            before: int = LATEST) -> dict[int, tuple[int, int]]:
    """For each piece to which time counts how many seconds these are up to the moment `before`, and
    when the last of them ended."""
    found: dict[int, tuple[int, int]] = {}
    for row in db.execute(
            "SELECT work, SUM(until - start) AS seconds, MAX(until) AS last FROM "
            "(SELECT work, start, MIN(until, ?) AS until FROM work_times "
            "WHERE job = ? AND work IS NOT NULL AND start < ?) GROUP BY work",
            (before, job, before)):
        piece = pieces[row["work"]]["counts_to"]
        seconds, last = found.get(piece, (0, 0))
        found[piece] = seconds + row["seconds"], max(last, row["last"])
    return found


def _sentences(db: sqlite3.Connection, job: str, pieces: dict[int, dict]) -> list[dict]:
    """The sentences of a job in the order of the time of which they tell, each as the answers give
    it, and with the piece to which that time counts."""
    return [{"counts_to": pieces[row["work"]]["counts_to"], "piece": row["work"],
             "text": row["text"], "writer": row["writer"], "at": row["at"]}
            for row in db.execute(
                "SELECT s.work, s.text, s.writer, s.at FROM work_sentences s "
                "JOIN work w ON w.id = s.work WHERE w.job = ? ORDER BY s.at, s.work", (job,))]


def _taken_out(db: sqlite3.Connection, job: str,
               pieces: dict[int, dict]) -> dict[int, list[list[list]]]:
    """For each piece what was taken out of it, the newest first and `CORRECTED` at the most: the
    `times` that were taken out at once and have less than `HOLE` between them. What came back to
    the piece since is none of that."""
    found: dict[int, list[list[list]]] = {}
    before, ended = None, 0
    for row in db.execute("SELECT * FROM work_times WHERE job = ? AND was IS NOT NULL "
                          "ORDER BY at DESC, start", (job,)):
        # The piece can be gone by now, and with it what would be said of it.
        was = pieces[row["was"]]["counts_to"] if row["was"] in pieces else None
        now = pieces[row["work"]]["counts_to"] if row["work"] is not None else None
        if was is None or was == now:
            continue
        if before != (was, row["at"]) or row["start"] - ended >= HOLE:
            found.setdefault(was, []).append([])
        found[was][-1].append([row["client"], row["start"], row["until"]])
        before, ended = (was, row["at"]), row["until"]
    return {piece: those[:CORRECTED] for piece, those in found.items()}


# Rows as stretches

def _day(by: Clock, day: date) -> tuple[int, int]:
    """The first second of a day, and that of the next one. Refuses a day of which no recording can
    be, because some moment near it is none that a clock has."""
    if not 1970 < day.year < 9999:
        raise Refused(400, "bad_query", "a day of work is one of the years 1971 to 9998")
    return by.day(day)


def _within(rows: Iterable[dict], first: int, last: int) -> list[dict]:
    """What of these rows lies from `first` up to `last`."""
    return [{**row, "start": max(row["start"], first), "until": min(row["until"], last)}
            for row in rows if row["start"] < last and row["until"] > first]


def overlap(spans: Sequence[Sequence[int]], first: int, last: int) -> list[list[int]]:
    """What of the time from `first` up to `last` lies in these spans, which come in the order of
    time and have no moment in common."""
    at, found = bisect_right(spans, first, key=lambda span: span[1]), []
    while at < len(spans) and spans[at][0] < last:
        found.append([max(first, spans[at][0]), min(last, spans[at][1])])
        at += 1
    return found


def of_day(by: Clock, moment: int) -> tuple[date, int, int]:
    """The day in which a moment lies, with its first second and that of the next one."""
    day = by.date(moment)
    first, last = by.day(day)
    while moment >= last:       # the clock was put back over midnight, and shows that day again
        day += timedelta(days=1)
        first, last = by.day(day)
    return day, first, last


def _by_day(rows: Iterable[dict], by: Clock) -> dict[date, list[dict]]:
    """These rows, which come in the order of time, by the days on which they lie. One that goes
    over midnight, as after a change of the job's time zone, is parted there."""
    found: dict[date, list[dict]] = {}
    day, first, last = date.min, 0, 0
    for row in rows:
        start = row["start"]
        while start < row["until"]:
            if not first <= start < last:
                day, first, last = of_day(by, start)
            until = min(row["until"], last)
            found.setdefault(day, []).append({**row, "start": start, "until": until})
            start = until
    return found


def _minutes(rows: Iterable[dict]) -> int:
    return sum(row["until"] - row["start"] for row in rows) // 60


def length(minutes: int) -> str:
    """So many minutes as a person reads them: `45 min`, `1 h 07 min`, `2 h`."""
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest:02} min" if rest else f"{hours} h"


def _state(row: dict, pieces: dict[int, dict]) -> str:
    """Under which of the sums of a day a row counts."""
    if row["counts_to"] is not None:
        return "work" if pieces[row["counts_to"]]["counts"] else "no_work"
    return "unnamed" if row["writer"] == "pass" else "out"


def _sums(rows: list[dict], pieces: dict[int, dict], cut: dict) -> dict[str, int]:
    """The minutes of a day by what they went to: those of its rows, and those that have none."""
    sums = dict.fromkeys(("work", "no_work", "unnamed", "out"), 0)
    for row in rows:
        sums[_state(row, pieces)] += _minutes([row])
    sums["unnamed"] += (sum(one["minutes"] for one in cut["stretches"])
                        + sum(until - start for start, until, *_ in cut["small"]) // 60)
    return sums


def _readable(holder: dict, name: str) -> dict:
    """A stretch or a day whose list `name` says what does not count, by the words of the cut, in
    the form in which it is given away. An older plugin on another computer looks each reason up
    in a table, so none may be there that this table does not have. Time in which nobody touched
    the computer is `still` in the list, and stands under `untouched` beside it."""
    untouched = [one[:2] for one in holder[name] if one[2] == "untouched"]
    if not untouched:
        return holder
    return {**holder, "untouched": untouched, name: [
        [*one[:2], "still" if one[2] == "untouched" else one[2], *one[3:]]
        for one in holder[name]]}


def _stretches(rows: list[dict], aside: list[list], apart: bool = False) -> list[dict]:
    """The stretches that these rows make: those of one piece, or with `apart` those of no piece.

    Two rows are one stretch where less than `HOLE` lies between them and nothing of that counts,
    by what the cut says is `aside`. With `apart` two rows of one computer that touch each other
    stay two: whoever left them out was shown two."""
    found: list[dict] = []
    for row in rows:
        start, until, client = row["start"], row["until"], row["client"]
        times = [client, start, until]
        if found:
            last, ended = found[-1], found[-1]["to"]
            gaps = [[max(begins, ended), min(ends, start), why]
                    for begins, ends, why, *_ in aside if begins < start and ends > ended]
            touches = start == ended and client == last["times"][-1][0]
            if (start - ended < HOLE and not (apart and touches)
                    and sum(ends - begins for begins, ends, _ in gaps) == start - ended):
                if touches:
                    last["times"][-1][2] = until
                else:
                    last["times"].append(times)
                last.update({"to": until, "minutes": last["minutes"] + _minutes([row]),
                             "clients": list(dict.fromkeys([*last["clients"], client])),
                             "gaps": last["gaps"] + gaps})
                continue
        found.append({"from": start, "to": until, "minutes": _minutes([row]),
                      "clients": [client], "times": [times], "gaps": []})
    return found


def _given(sentences: Iterable[dict], piece: int, first: int, last: int) -> list[dict]:
    """The sentences for the time from `first` up to `last` that counts to a piece."""
    return [{key: one[key] for key in ("piece", "text", "writer", "at")} for one in sentences
            if one["counts_to"] == piece and first <= one["at"] < last]


# What a deletion takes (`jobos.server.deletion`)

def _kept(row: dict, lost: list[list[int]]) -> list[dict]:
    """What is left of a row where this is lost of it."""
    ends = [row["start"], *(moment for span in lost for moment in span), row["until"]]
    return [{**row, "start": start, "until": until}
            for start, until in zip(ends[::2], ends[1::2]) if start < until]


def shorten(db: sqlite3.Connection, job: str, start: int, lost: list[list[int]]) -> None:
    """Take time out of the row of a job that begins at `start`. What is left of it, in one row or
    in several, is what it was."""
    row = dict(db.execute("SELECT * FROM work_times WHERE job = ? AND start = ?",
                          (job, start)).fetchone())
    db.execute("DELETE FROM work_times WHERE job = ? AND start = ?", (job, start))
    db.executemany(f"INSERT INTO work_times VALUES ({', '.join('?' * len(row))})",
                   [tuple(left.values()) for left in _kept(row, lost)])


def end(db: sqlite3.Connection, pieces: Iterable[int]) -> None:
    """Take out pieces of work of which no time is left, each with its title and its sentences. What
    was joined to one is a piece of its own again."""
    gone = [(piece,) for piece in pieces]
    db.executemany("UPDATE work SET part_of = NULL, joined = NULL WHERE part_of = ?", gone)
    db.executemany("DELETE FROM work_sentences WHERE work = ?", gone)
    db.executemany("DELETE FROM work WHERE id = ?", gone)


def gone_with(db: sqlite3.Connection, job: str, rows: list[dict], by: Clock) -> dict:
    """What the names of the work lose with the recordings `rows` of a job, the oldest first.

    Of each recording, of the screen or of the sound, every minute goes of which it may hold a
    moment (`statements.reaches`), out of the time for which its pairing spoke. A minute that was
    deleted in part goes whole, and the time of other pairings stays.

    A sentence goes where a minute goes on which it rests, also where the piece has other time on
    that day, and where that stretch was put into another piece since: nobody can say which half of
    a sentence came from which stretch. One of which no time of its day is left goes too, and so
    does a piece of which none is left at all.

    The answer has under `pieces` those that lose time or a sentence, or whose title was given for
    time that goes: `id`, `title`, `goes`, whether nothing of it is left, `rested`, whether its
    title was given for such time, `left`, the minutes that stay, and `days`, each day with the
    minutes that go. Then `minutes`, all that the pieces lose, and `sentences`, those that go, each
    as its piece and its `at`. `lost` is what is lost of the time of each pairing."""
    lost: dict[str, list[list[int]]] = {}
    for row in rows:
        first = row["start"] // 60 * 60
        last = int(statements.reaches(db, row)) // 60 * 60 + 60
        its = lost.setdefault(row["client"], [])
        if its and first <= its[-1][1]:
            its[-1][1] = max(its[-1][1], last)
        else:
            its.append([first, last])

    def rests(row: dict) -> bool:
        return any(overlap(lost.get(client, []), first, last)
                   for client, first, last in json.loads(row["rests"]))

    pieces = {row["id"]: {"id": row["id"], "title": row["title"], "goes": False,
                          "rested": rests(row), "left": 0, "days": []}
              for row in map(dict, db.execute("SELECT * FROM work WHERE job = ? ORDER BY id",
                                              (job,)))}
    goes: dict[int, list[dict]] = {}
    stays: dict[int, list[dict]] = {}
    for row in map(dict, db.execute("SELECT * FROM work_times WHERE job = ? AND work IS NOT NULL "
                                    "ORDER BY start", (job,))):
        spans = overlap(lost.get(row["client"], []), row["start"], row["until"])
        goes.setdefault(row["work"], []).extend(
            {**row, "start": first, "until": last} for first, last in spans)
        stays.setdefault(row["work"], []).extend(_kept(row, spans))
    without = {}        # for each piece the days on which it loses all of its time
    for number, piece in pieces.items():
        of_days, left = _by_day(goes.get(number, []), by), _by_day(stays.get(number, []), by)
        piece["days"] = [[str(day), _minutes(its)] for day, its in of_days.items()]
        piece["left"] = _minutes(stays.get(number, []))
        piece["goes"] = not left
        without[number] = of_days.keys() - left.keys()
    said = [[row["work"], row["at"]] for row in db.execute(
                "SELECT s.* FROM work_sentences s JOIN work w ON w.id = s.work WHERE w.job = ? "
                "ORDER BY s.at, s.work", (job,))
            if rests(row) or pieces[row["work"]]["goes"]
            or without[row["work"]] and of_day(by, row["at"])[0] in without[row["work"]]]
    speechless = {number for number, _ in said}
    touched = [piece for piece in pieces.values()
               if piece["days"] or piece["rested"] or piece["id"] in speechless]
    return {"pieces": touched, "sentences": said, "lost": lost,
            "minutes": sum(minutes for piece in touched for _, minutes in piece["days"])}


def take_out(db: sqlite3.Connection, job: str, gone: dict) -> None:
    """Take out what `gone_with` found, in the transaction that takes the rows of the recordings
    out. Time in no piece goes as well, whoever took it out or left it without a name.

    The title that a piece had before goes where it loses time or where its title rests on some
    that goes: nobody said for which time that one was given.

    The tables are written anew whatever was found in them. A name can have been taken back before,
    so that no row leads to it any more, and SQLite can still have left a copy of it."""
    for row in db.execute("SELECT start, until, client FROM work_times WHERE job = ?",
                          (job,)).fetchall():
        if spans := overlap(gone["lost"].get(row["client"], []), row["start"], row["until"]):
            shorten(db, job, row["start"], spans)
    db.executemany("DELETE FROM work_sentences WHERE work = ? AND at = ?", gone["sentences"])
    end(db, [piece["id"] for piece in gone["pieces"] if piece["goes"]])
    db.executemany("UPDATE work SET was = NULL WHERE id = ?",
                   [(piece["id"],) for piece in gone["pieces"] if piece["days"] or piece["rested"]])
    statements.write_anew(db, ("work", "work_times", "work_sentences"))


class Work:
    """The pieces of work of one server, asked for one job at a time. `store` is the server's
    records, whose one connection and lock everything here goes over.

    `db` is that connection within a transaction of `Store.transaction`. `by` is the clock of the
    job, `settings` are those of the server, and `now` is the moment of the question."""

    def __init__(self, store):
        self._store = store

    def rows(self, db: sqlite3.Connection, job: str, first: int, last: int) -> list[dict]:
        """The rows of time that hold a minute from `first` up to `last`, whole and the oldest
        first. Each has its `start`, its `until`, the `client`, the piece `work` that it belongs to,
        its `writer`, `was`, and in `counts_to` the piece to which it counts, None for time in
        none."""
        return self._rows(db, job, pieces_of(db, job), first, last)

    @staticmethod
    def _rows(db: sqlite3.Connection, job: str, pieces: dict[int, dict], first: int,
              last: int) -> list[dict]:
        return [{**dict(row), "counts_to": pieces[row["work"]]["counts_to"]
                 if row["work"] is not None else None}
                for row in db.execute(
                    "SELECT start, until, client, work, writer, was FROM work_times "
                    "WHERE job = ? AND start < ? AND until > ? ORDER BY start",
                    (job, last, first))]

    def one(self, db: sqlite3.Connection, job: str, piece: int) -> dict:
        """The row of a piece of work. Raises `Refused` with `no_piece` for a number that no piece
        of this job has."""
        try:
            row = db.execute("SELECT * FROM work WHERE job = ? AND id = ?", (job, piece)).fetchone()
        except OverflowError:       # a larger number than SQLite has
            row = None
        if row is None:
            raise Refused(404, "no_piece", f"This job has no piece of work {piece}. Its pieces are "
                                           "listed under `pieces`.")
        return dict(row)

    # What the time went to

    def day(self, job: str, day: date, by: Clock, settings: dict, now: float,
            words: int = 0) -> dict:
        """What a day went to. `words` is how many characters the rows of the screens may have
        together; with 0 there are none.

        The day is `day`, `from`, `to`, and `until`, the last moment of it of which this can know
        something. Its time stands in four lists, and each minute of it once:

        - `pieces`, in the order in which they were first worked on that day: `id`, `title`,
          `counts` (whether it is work), `writer` of the title, `minutes` of the day, `before`, the
          last earlier day with time of it, None for a new one, `sentences` and `stretches`. A piece
          that was joined to another has its time and its sentence there. A sentence has `piece`,
          whose it is, `text`, `writer` and `at`;
        - `unnamed`, the stretches that have no name. Each also has `meeting`, `words` (both as
          `work_cut.cut` has them), `left`, whether the daily pass was shown it and left it out,
          `head`, one line that says what it was, and `rows` of its screens. Where something was
          left out of the recording for half of it or more, it has no head and `left_out`, which is
          True (`digest.stretches`);
        - `small`, what the cut found too short for a stretch;
        - `out`, what somebody took out of every piece, as in `unnamed` but for `left`.

        `sums` has the minutes: `work` and `no_work` of the pieces, `unnamed` with those of `small`,
        and `out`. `aside` is what does not count and lies outside of all these stretches, and
        `untouched` are those times of it in which nobody touched the computer, as in a stretch.

        `known` are the pieces that the day can go on with (`_known`), and `open` the earlier days
        that still have something to name (`_open`). They are told also where this day has nothing
        without a name: on a free Saturday nothing else says that Friday has something left.
        `naming` is whether the daily pass may give names, and `reading` how far the words of the
        day are read (`text_search.reading`).

        Whoever asks for `words` is about to give names. What only he needs takes as long as the cut
        of several days: `open`, and in `known` what was taken out of a piece. Without `words` both
        are empty.
        """
        first, last = _day(by, day)
        week = [day - timedelta(days=back) for back in range(1, OPEN_DAYS + 1)]
        with self._store.transaction() as db:
            self._store.job(job)
            naming = self._store.job_settings.all(job)["name_work"]
            pieces = pieces_of(db, job)
            every = self._rows(db, job, pieces, by.day(week[-1])[0], last)
            sentences = _sentences(db, job, pieces)
            earlier = _worked(db, job, pieces, first)
            known = self._known(db, job, pieces, by, by.day(day - timedelta(days=KNOWN_DAYS))[0])
        rows = _within(every, first, last)
        asked, cut = self._seen(job, first, last, rows, settings, now)

        found = []
        for piece in dict.fromkeys(row["counts_to"] for row in rows):
            if piece is None:
                continue
            its = [row for row in rows if row["counts_to"] == piece]
            before = by.date(earlier[piece][1] - 1) if piece in earlier else None
            found.append({
                "id": piece, "title": pieces[piece]["title"],
                "counts": bool(pieces[piece]["counts"]), "writer": pieces[piece]["writer"],
                "minutes": _minutes(its), "before": before and str(before),
                "sentences": _given(sentences, piece, first, last),
                "stretches": _stretches(its, cut["aside"])})

        def in_none(state: str, **more) -> list[dict]:
            its = [row for row in rows if _state(row, pieces) == state]
            return [{**one, **work_cut.about(asked, one["times"]), **more}
                    for one in _stretches(its, cut["aside"], apart=True)]

        unnamed = sorted([*({**one, "left": False} for one in cut["stretches"]),
                          *in_none("unnamed", left=True)], key=lambda one: one["from"])
        unnamed = self._told(job, asked, unnamed, words)
        out = self._told(job, asked, in_none("out"))
        sums = _sums(rows, pieces, cut)
        inside = [(one["from"], one["to"])
                  for those in (*(piece["stretches"] for piece in found), unnamed, out)
                  for one in those]
        for piece in found:
            piece["stretches"] = [_readable(one, "gaps") for one in piece["stretches"]]
        unnamed, out = ([_readable(one, "gaps") for one in those] for those in (unnamed, out))
        return _readable({
            "day": str(day), "from": first, "to": last,
            "until": int(min(max(now, first), last)), "sums": sums, "pieces": found,
            "unnamed": unnamed, "out": out, "small": cut["small"],
            "aside": [one for one in cut["aside"]
                      if not any(begins <= one[0] and one[1] <= ends for begins, ends in inside)],
            "known": [{**piece, "out": self._heads(job, piece["out"], settings, now)
                       if words else []} for piece in known],
            "open": self._open(job, week, by, every, settings, now) if words else [],
            "naming": naming,
            "reading": text_search.reading(self._store, job, settings, first, last, now=now)},
            "aside")

    def hours(self, job: str, first: date, last: date, by: Clock, settings: dict,
              now: float) -> dict:
        """The hours of the days from `first` to `last`, `MOST_DAYS` at the most: `days`, and in the
        same order the minutes of each under `work`, `no_work`, `unnamed` and `out`, which are the
        `sums` of `day`.

        `pieces` are those with time on these days, the one with the most first and those that are
        no work last: `id`, `title`, `counts`, `minutes` and `sentences`, each with an entry for
        every day, and `sum`. `coming` is there, and True, where a computer records now and what
        it has recorded of these days is not here yet (`text_search.is_coming`)."""
        if last < first:
            raise Refused(400, "bad_query", "the last day is before the first")
        if (last - first).days >= MOST_DAYS:
            raise Refused(400, "bad_query",
                          f"the hours of {MOST_DAYS} days at the most are given at once")
        spans = {}
        for number in range((last - first).days + 1):
            day = first + timedelta(days=number)
            spans[str(day)] = _day(by, day)
        with self._store.transaction() as db:
            self._store.job(job)
            pieces = pieces_of(db, job)
            rows = self._rows(db, job, pieces, spans[str(first)][0], spans[str(last)][1])
            sentences = _sentences(db, job, pieces)
        found = {piece: {"id": piece, "title": pieces[piece]["title"],
                         "counts": bool(pieces[piece]["counts"]), "minutes": [], "sum": 0,
                         "sentences": []}
                 for piece in dict.fromkeys(row["counts_to"] for row in rows) if piece is not None}
        sums = []
        for begins, ends in spans.values():
            its = _within(rows, begins, ends)
            sums.append(_sums(its, pieces, self._bare(job, begins, ends, its, settings, now)))
            for piece, one in found.items():
                minutes = _minutes(row for row in its if row["counts_to"] == piece)
                one["minutes"].append(minutes)
                one["sum"] += minutes
                one["sentences"].append(_given(sentences, piece, begins, ends))
        return {"days": list(spans),
                "pieces": sorted(found.values(),
                                 key=lambda one: (not one["counts"], -one["sum"], one["id"])),
                **{name: [of_day[name] for of_day in sums]
                   for name in ("work", "no_work", "unnamed", "out")},
                **({"coming": True} if text_search.is_coming(
                    self._store, job, spans[str(first)][0], spans[str(last)][1], now) else {})}

    def piece(self, job: str, of: str, by: Clock, settings: dict, now: float) -> dict:
        """A piece of work, by its number or by words that all stand in one of its titles or, where
        no title has them, in one of its sentences. Words are compared as the search of the notes
        compares them. A piece that was joined to another is found as that one.

        `piece` has `id`, `title`, `was`, the title that an agent had given it before, `counts`,
        `writer`, `minutes`, all of them, `joined`, each piece that was joined to it with its `id`
        and its `title`, and `days`, the newest `MOST_DAYS` with time of it, the newest first: each
        with its `day`, `minutes`, `sentences` and `stretches`.

        `stopped` is its last stretch, with `at`, the beginning of its last minute, `client`, the
        computer that spoke for that minute, `head`, one line that says what stood on the screen,
        `sentence`, the last one for that day, and `film`: `kept`, or `not_kept` where the server
        has no picture of that moment any more.

        Where the words fit several pieces, both are None and `others` has them, the one that was
        worked on last first and `OTHERS` at the most, each with `id`, `title` and `last`, its last
        day. Where they fit none, that is empty too."""
        with self._store.transaction() as db:
            self._store.job(job)
            pieces = pieces_of(db, job)
            sentences = _sentences(db, job, pieces)
            worked = _worked(db, job, pieces)
            fit = self._meant(db, job, of, pieces, sentences)
            rows = self._rows(db, job, pieces, 0, LATEST) if len(fit) == 1 else []
        if len(fit) != 1:
            newest = sorted(fit, key=lambda one: -worked[one][1])
            return {"piece": None, "stopped": None, "others": [
                {"id": one, "title": pieces[one]["title"], "last": str(by.date(worked[one][1] - 1))}
                for one in newest[:OTHERS]]}
        [piece] = fit
        of_days = _by_day((row for row in rows if row["counts_to"] == piece), by)
        days = []
        for day in list(of_days)[:-MOST_DAYS - 1:-1]:
            its, span = of_days[day], by.day(day)
            aside = self._between(job, its, rows, span, settings, now)
            days.append({"day": str(day), "minutes": _minutes(its),
                         "sentences": _given(sentences, piece, *span),
                         "stretches": [_readable(one, "gaps")
                                       for one in _stretches(its, aside)]})
        one = pieces[piece]
        return {"piece": {"id": piece, "title": one["title"], "was": one["was"],
                          "counts": bool(one["counts"]), "writer": one["writer"],
                          "minutes": worked[piece][0] // 60,
                          "joined": [{"id": other["id"], "title": other["title"]}
                                     for other in pieces.values()
                                     if other["counts_to"] == piece and other["id"] != piece],
                          "days": days},
                "stopped": self._stopped(job, days[0], settings, now), "others": []}

    # What the answers are made of

    def _asked(self, job: str, first: int, last: int, settings: dict, now: float) -> dict:
        """What was recorded from `first` to `last`, as the cut and the heads take it."""
        return text_search.asked(self._store, job, settings, first, last, now)

    def _seen(self, job: str, first: int, last: int, rows: list[dict], settings: dict,
              now: float) -> tuple[dict, dict]:
        """What was recorded from `first` to `last`, and how that is cut where no row has it."""
        asked = self._asked(job, first, last, settings, now)
        return asked, work_cut.cut(asked, [(row["start"], row["until"]) for row in rows])

    def _bare(self, job: str, first: int, last: int, rows: list[dict], settings: dict, now: float,
              least: int = 1) -> dict:
        """How the time of a day is cut that has none of its `rows`. Where fewer than `least`
        minutes were recorded without one this gives nothing, because the cut takes the most of the
        time of a question about several days."""
        asked = self._asked(job, first, last, settings, now)
        named = [(row["start"], row["until"]) for row in rows]
        bare = sum(until - start
                   - sum(ends - begins for begins, ends in overlap(named, start, until))
                   for _, start, until in work_cut.spoken(asked))
        return work_cut.cut(asked, named) if bare >= 60 * least else {"stretches": [], "small": []}

    def _told(self, job: str, asked: dict, spans: list[dict], room: int = 0) -> list[dict]:
        """These stretches with the `head` and the `rows` of each. The head of a meeting is the
        title of its record, and a meeting without one has none."""
        told, of_the_page = [], front.of_the_page(one["name"] for one in self._store.jobs())
        for span, one in zip(spans, digest.stretches(asked, spans, room, of_the_page=of_the_page)):
            if span["meeting"] is not None:
                notes, _ = self._store.notes.listed(job, meeting=span["meeting"])
                one = {**one, "head": notes[0]["title"] if notes else None}
            told.append({**span, **one})
        return told

    def _known(self, db: sqlite3.Connection, job: str, pieces: dict[int, dict], by: Clock,
               since: int) -> list[dict]:
        """The pieces that were worked on from the moment `since` until now, the last one first and
        `KNOWN` at the most, with what was corrected about them: `id`, `title`, `was`, the title
        that an agent had given it before, `last`, its last day, `minutes`, all of them, `counts`,
        `writer`, `joined`, the titles of the pieces that were joined to it, and `out`, what was
        taken out of it (`_taken_out`), for which an answer has the `_heads`."""
        worked, taken = _worked(db, job, pieces), _taken_out(db, job, pieces)
        newest = sorted((piece for piece, (_, last) in worked.items() if last > since),
                        key=lambda piece: -worked[piece][1])
        return [{"id": piece, "title": pieces[piece]["title"], "was": pieces[piece]["was"],
                 "last": str(by.date(worked[piece][1] - 1)), "minutes": worked[piece][0] // 60,
                 "counts": bool(pieces[piece]["counts"]), "writer": pieces[piece]["writer"],
                 "joined": [one["title"] for one in pieces.values()
                            if one["counts_to"] == piece and one["id"] != piece],
                 "out": taken.get(piece, [])} for piece in newest[:KNOWN]]

    def _heads(self, job: str, taken: list[list[list]], settings: dict, now: float) -> list[str]:
        """What stood on the screen in these stretches. Nothing is said of one whose words are
        gone, and the same is said once."""
        heads = [self._head(job, times, settings, now) for times in taken]
        return list(dict.fromkeys(filter(None, heads)))

    def _head(self, job: str, times: list[list], settings: dict, now: float) -> str | None:
        """What stood on the screen in the time of some rows, in one line."""
        first, last = times[0][1], times[-1][2]
        asked = self._asked(job, first, last, settings, now)
        [one] = self._told(job, asked, [{
            "from": first, "to": last, "minutes": sum(ends - begins for _, begins, ends in times)
            // 60, "clients": list(dict.fromkeys(client for client, *_ in times)), "times": times,
            "gaps": [], **work_cut.about(asked, times)}])
        return one["head"]

    def _open(self, job: str, days: list[date], by: Clock, rows: list[dict], settings: dict,
              now: float) -> list[dict]:
        """Those of these days that have `OPEN_LEAST` minutes or more in stretches without a row
        that have words, or windows by which they can be named (`titled` in `work_cut.cut`), each
        with its `day` and these `minutes`. `rows` has the rows of all of them. A computer that was
        offline in the evening delivers later, and an evening goes on after the daily pass."""
        found = []
        for day in days:
            first, last = by.day(day)
            cut = self._bare(job, first, last, _within(rows, first, last), settings, now,
                             OPEN_LEAST)
            minutes = sum(one["minutes"] for one in cut["stretches"]
                          if one["words"] in ("read", "in_part") or one.get("titled"))
            if minutes >= OPEN_LEAST:
                found.append({"day": str(day), "minutes": minutes})
        return found

    def _between(self, job: str, its: list[dict], rows: list[dict], day: tuple[int, int],
                 settings: dict, now: float) -> list[list]:
        """What does not count between the rows `its` of a piece on one day, as far as two of them
        can be one stretch. `rows` has those of every piece, and `day` is from when to when it goes.

        Only that part of the day is looked at, because a piece can have been worked on for a month.
        It reaches `STILL` beyond the gaps, without which nobody can say whether they are a part of
        a time in which nothing happened."""
        near = [(one, other) for one, other in pairwise(its)
                if 0 < other["start"] - one["until"] < HOLE]
        if not near:
            return []
        first = max(day[0], near[0][0]["until"] - STILL)
        last = min(day[1], near[-1][1]["start"] + STILL)
        return self._seen(job, first, last, _within(rows, first, last), settings, now)[1]["aside"]

    def _stopped(self, job: str, day: dict, settings: dict, now: float) -> dict:
        """Where a piece was left, by the last of its days as the answer has it."""
        last = day["stretches"][-1]
        client, _, until = last["times"][-1]
        try:
            [file, *_] = timeline.holding(self._store, job, until - 60, [client])
            kept = file["pruned_at"] is None
        except timeline.TimelineError:
            kept = False
        return {**last, "at": until - 60, "client": client,
                "head": self._head(job, last["times"], settings, now),
                "sentence": day["sentences"][-1]["text"] if day["sentences"] else None,
                "film": "kept" if kept else "not_kept"}

    def _meant(self, db: sqlite3.Connection, job: str, of: str, pieces: dict[int, dict],
               sentences: list[dict]) -> set[int]:
        """The pieces that a question means, each as the one to which its time counts."""
        if _NUMBER.fullmatch(of.strip()):
            return {pieces[self.one(db, job, int(of))["id"]]["counts_to"]}
        words = [compared(word) for word in of.split()]
        if not words:
            raise Refused(400, "bad_query",
                          "a piece of work is asked for by its number or by words of its title")

        def has(text: str | None) -> bool:
            held = compared(text or "")
            return all(word in held for word in words)
        return ({one["counts_to"] for one in pieces.values()
                 if has(one["title"]) or has(one["was"])}
                or {one["counts_to"] for one in sentences if has(one["text"])})
