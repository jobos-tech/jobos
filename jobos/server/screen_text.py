"""The words that stood on the recorded screens, as the server's records keep them.

Of each picture recording some pictures are chosen, and a recognizer reads the lines of text in
them. All that comes of one recording is one row of the table `screen_text`. The row belongs to the
delivery that was read: it goes in the transaction that takes the recording's own row out of the
records, and in the one that notes a delivery of other bytes under the same name. Where the server
deletes a recording's file for its age, the recording's row stays, and the words stay with it.

A key, the number of a card or a password can stand on a screen. Before anything is kept of a line,
a mark takes the place of what is secret in it (`scrub.cleaned`). Whoever reads the line sees the
mark, and no search finds a word of it (`searched`).

The row holds two things beside the numbers that say how far the reading is:

- `words`, every word of the recording once, as a search compares it (`searched`), so that a search
  opens only the recordings that have what it looks for;
- `seen`, the pictures and their lines, as JSON that is compressed with `zlib`:

      {"size": [1920, 1080],
       "lines": [["north-shelves-count.md - Notes", 760, 34, 270, 18], ...],
       "pictures": [[90204, 65000, 120310, [0, 1, 2, 7]], [150100, 120310, 180000, 2],
                    [205300, 180000, 240000, null], ...]}

A picture is the moment at which it was taken, the two ends of the stretch for which it stands, all
three in thousandths of a second from the recording's start, and its state: the numbers of its
lines where it was read, which are none for a screen without words; 1 or 2 where it waits for the
first go at the recording or for the second; and null where its reading failed. A line is its text
and its box, the left, the top, the width and the height in pixels of the recording. A line that
stands in several pictures is there once.

Which pictures are read is decided once for a delivery, with the first go at it, and kept here with
the first thing that is written of it. Every later go reads what is left of that choice.

`Texts.write` is the only thing that writes a row of what was read. `Texts.renew` leaves out of the
rows that are there what is secret by forms, or as the value of a variable, that were not known yet
when they were written. It does the same for the rows of any other table that has words of the
screens (`Texts.kept`). How the reading stands as a whole is no matter of one recording: `meta`
holds it, under the key `screen_text`, without any word that was read.
"""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
import threading
import zlib
from typing import Any, Callable, Collection, Iterable, Iterator, NamedTuple

from jobos import ring
from jobos.server import notes, scrub

WINDOW = 200
"""How many recordings `Texts.window` gives at a time."""

PAGE = 2000
"""How many recordings are listed for each time that the lock of the records is held."""

LATELY = 40
"""How many recordings `Texts.lately` gives: more than begin in a quarter of an hour, also where one
is closed every minute because somebody asks (`jobos.server.present`)."""

MOVED = 12
"""By how many pixels each side of a line's box may differ between two pictures in which it is taken
for the same line. Two pictures of a screen that stands still differ by some, and that is also the
width of a dot of the small copies by which the pictures are chosen."""

TRIES = 2
"""How often it is tried to get the pictures out of a recording before it is given up."""

RENEWED = 25
"""How many recordings `Texts.renew` goes over in one step."""

DAY = 24 * 3600

REACH = ring.PERIOD + ring.LATE_SECONDS
"""No recording holds a moment that lies further from its start than this."""

TABLES = """
CREATE TABLE IF NOT EXISTS screen_text (
    client  TEXT NOT NULL,
    name    TEXT NOT NULL,      -- of the picture recording, as in `segments`
    start   INTEGER NOT NULL,
    sha256  TEXT NOT NULL,      -- the delivery that was read
    go      INTEGER NOT NULL,   -- the go that is due: 1 or 2, and 0 when nothing waits
    waiting INTEGER NOT NULL,   -- chosen pictures that are not read yet
    failed  INTEGER NOT NULL,   -- chosen pictures whose reading failed
    tries   INTEGER NOT NULL,   -- how often its pictures could not be got out
    reason  TEXT,               -- why the recording was given up, NULL where it was not
    engine  TEXT NOT NULL,      -- the engine's name and its `model`
    read_at REAL NOT NULL,
    words   TEXT NOT NULL,      -- each word once, as the search compares it, a line feed between
    seen    BLOB NOT NULL,      -- the chosen pictures and their lines
    PRIMARY KEY (client, name),
    FOREIGN KEY (client, name) REFERENCES segments (client, name) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS screen_text_by_start ON screen_text (start);
"""

_KEY = "screen_text"
"""The key of `meta` under which it stands how the reading does."""

_FORMS = "screen_text_forms"
"""The key of `meta` under which it stands how far `Texts.renew` is."""

_BEFORE = ("SELECT start, client, name, seen FROM screen_text WHERE (start, client, name) < "
           "(?, ?, ?) ORDER BY start DESC, client DESC, name DESC LIMIT ?")
"""The statement of `Kept` for the recordings."""

_JOINED = "LEFT JOIN screen_text t ON t.client = s.client AND t.name = s.name"

# What `_stands` needs of a row. The columns do not tell a recording whose pictures have no words
# from one of which none was read yet, so `seen` comes along where there is no word.
_STANDS = "t.go, t.waiting, t.failed, t.reason, CASE WHEN t.words = '' THEN t.seen END AS bare"

_BOX = ("left", "top", "width", "height")


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def searched(text: str) -> str:
    """What the search looks through where a line, or several of them, read `text`: all of it but
    the marks, which are no words of the screen."""
    return notes.compared(scrub.unmarked(text))


def _packed(seen: dict) -> bytes:
    return zlib.compress(json.dumps(seen, ensure_ascii=False, separators=(",", ":")).encode())


def _opened(blob: bytes) -> dict:
    return json.loads(zlib.decompress(blob))


def _end(row: sqlite3.Row) -> int:
    """When a recording ended: when its computer said, or else with its period."""
    return ring.period_end(row["start"]) if row["ended"] is None else row["ended"]


def _stands(row: sqlite3.Row) -> tuple[str, bool]:
    """How the reading of a recording stands, by the columns `_STANDS`, and whether pictures of it
    were read and no word stood on them.

    It is `failed` where the recording was given up, and where nothing waits and a picture failed;
    `unread` where no picture was read; `in_part` where some were and some wait; and else `read`.
    """
    if row["go"] is None:
        return "unread", False
    any_read = row["bare"] is None or any(isinstance(state, list) for *_, state in
                                          _opened(row["bare"])["pictures"])
    wordless = any_read and row["bare"] is not None
    if row["reason"] is not None or (row["failed"] and not row["waiting"]):
        return "failed", wordless
    if not any_read:
        return "unread", False
    return "in_part" if row["waiting"] else "read", wordless


def _same_place(one: list[int], other: list[int]) -> bool:
    """Whether no side of the one box is more than `MOVED` pixels from that of the other."""
    (left, top, width, height), (its_left, its_top, its_width, its_height) = one, other
    return (abs(left - its_left) <= MOVED and abs(top - its_top) <= MOVED
            and abs(left + width - its_left - its_width) <= MOVED
            and abs(top + height - its_top - its_height) <= MOVED)


def _cleaned(found: list[dict], secret: Collection[str]) -> list[dict]:
    """The lines of one picture without what is secret in them, by its form or as one of the values
    `secret`. They are looked at together, because a key that is longer than its line goes on in the
    next one."""
    texts = scrub.cleaned([line["text"] for line in found], secret)
    return [{**line, "text": text} for line, text in zip(found, texts)]


def _numbered(found: list[dict], lines: list[list], by_text: dict[str, list[int]]) -> list[int]:
    """The numbers that the lines of one picture have in `lines`, to which those are added that are
    not there yet. `by_text` has the numbers of the lines of each text.

    A line is the first one there with its text and its place. No two lines of one picture are the
    same line: a table can have one word in two rows that are close to each other.
    """
    numbers: list[int] = []
    for line in found:
        # Half of a surrogate pair is no character, and SQLite takes no text that holds one.
        text = line["text"].encode("utf-8", "replace").decode()
        box = [line[side] for side in _BOX]
        same = by_text.setdefault(text, [])
        number = next((known for known in same if known not in numbers
                       and _same_place(lines[known][1:], box)), None)
        if number is None:
            number = len(lines)
            lines.append([text, *box])
            same.append(number)
        numbers.append(number)
    return numbers


def _merged(seen: dict, read: Iterable) -> dict:
    """`seen` after what became of some of its pictures (`Texts.write` says how `read` has it).

    A line keeps its place in the order in which the lines came, and goes with the last picture
    that has it. So whoever merges the same thing again gets the same back.
    """
    lines, pictures = list(seen["lines"]), [list(picture) for picture in seen["pictures"]]
    by_text: dict[str, list[int]] = {}
    for number, (text, *_) in enumerate(lines):
        by_text.setdefault(text, []).append(number)
    chosen = {picture[0]: picture for picture in pictures}
    for at, what in read:
        if at in chosen:
            chosen[at][3] = _numbered(what, lines, by_text) if isinstance(what, list) else what
    held = sorted({number for *_, state in pictures if isinstance(state, list)
                   for number in state})
    now = {number: place for place, number in enumerate(held)}
    for picture in pictures:
        if isinstance(picture[3], list):
            picture[3] = [now[number] for number in picture[3]]
    return {"size": seen["size"], "lines": [lines[number] for number in held],
            "pictures": pictures}


def _words(seen: dict) -> str:
    """The column `words` of a row that has these pictures."""
    return "\n".join(dict.fromkeys(word for text, *_ in seen["lines"]
                                   for word in searched(text).split()))


class Kept(NamedTuple):
    """A table whose rows have words of the screens in them, for `Texts.renew`."""

    rows: str
    """The statement that gives the next rows, the newest first. A row begins with its key and has
    its `client`. The values of the statement are the key of the row that was the last one, and how
    many rows are wanted."""

    first: list
    """The key that lies before the newest row."""

    at_once: int
    """How many rows are gone over in one step."""

    renewed: Callable[[sqlite3.Row, Collection[str]], bool]
    """Leaves out of one row what is secret in it, given what is secret besides the forms, and
    returns whether that changed the row."""


class Texts:
    """What is kept of the words on the screens of one server.

    `connection` is the server's own connection to its SQLite file, and `lock` is the lock that
    guards it. The lock is held for a statement and not while what came of it is opened, because
    every delivery needs it as well.

    A recording is given with its times in seconds since 1970. Whether a job exists is for the
    caller to know. `variables` are those of the jobs (`variables.Variables`), of which the secret
    ones are left out of the words.
    """

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 clock: Callable[[], float], variables):
        self._connection = connection
        self._lock = lock
        self.clock = clock
        self._variables = variables
        # What `renew` goes over, one after the other, each under the name that `meta` has for it.
        # A table of another module that has words of the screens in it is one more entry.
        self.kept = {"screen_text": Kept(_BEFORE, [math.inf, "", ""], RENEWED, self._renewed)}

    @contextlib.contextmanager
    def _write(self):
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException:
                # As in the notes: the connection is the whole server's, and must not stay inside
                # a transaction that failed. The first error is the one to raise.
                with contextlib.suppress(sqlite3.Error):
                    if self._connection.in_transaction:
                        self._connection.execute("ROLLBACK")
                raise

    def _all(self, query: str, values: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(query, values).fetchall()

    def _one(self, query: str, values: tuple | list = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._connection.execute(query, values).fetchone()

    def _ago(self, days: int) -> float:
        """The moment that lies `days` days back, and before every other one for 0, which is no
        limit. A recording that began before it is past the limit of that many days."""
        return self.clock() - days * DAY if days else -math.inf

    # What the search and the agent's tools ask

    def window(self, client: str, words: list[str], before: str | None = None) -> list[dict]:
        """The next `WINDOW` picture recordings of a pairing, the newest first, of those whose
        names come before `before`: each with `name`, `start`, `end`, `state` and `has`, whether
        its words have every one of `words`, which are compared already. One statement, whatever
        matches. A list of fewer than `WINDOW` is the last.

        `before` is the last name of the window before this one. SQLite bounds the depth of an
        expression, and refuses this question with a thousand words.
        """
        has = " AND instr(t.words, ?)" * len(words)
        # The names of a track go by its letter and then by their time. The `.` comes right after
        # the hyphen that follows the letter, so this is where the names of the track end.
        rows = self._all(
            f"SELECT s.name, s.start, s.ended, {_STANDS}, t.name IS NOT NULL{has} AS has "
            f"FROM segments s {_JOINED} WHERE s.client = ? AND s.name > ? AND s.name < ? "
            "ORDER BY s.name DESC LIMIT ?",
            [*words, client, f"{ring.VIDEO}-", before or f"{ring.VIDEO}.", WINDOW])
        return [{"name": row["name"], "start": row["start"], "end": _end(row),
                 "state": _stands(row)[0], "has": bool(row["has"])} for row in rows]

    def lately(self, client: str) -> list[dict]:
        """The last `LATELY` picture recordings of a pairing, the newest first: each with `name`,
        `start`, `end` and `waits`, whether the first go at it is still to come or under way."""
        rows = self._all(
            "SELECT s.name, s.start, s.ended, COALESCE(t.go, 1) = 1 AS waits "
            f"FROM segments s {_JOINED} WHERE s.client = ? AND s.name > ? AND s.name < ? "
            "ORDER BY s.name DESC LIMIT ?",
            [client, f"{ring.VIDEO}-", f"{ring.VIDEO}.", LATELY])      # as in `window`
        return [{"name": row["name"], "start": row["start"], "end": _end(row),
                 "waits": bool(row["waits"])} for row in rows]

    def recording(self, client: str, name: str) -> dict | None:
        """What is kept of one recording, opened after the records' lock is given back. None where
        nothing is kept of it, or not any more.

        It has `client`, `name`, `start`, `end`, `state`, `reason`, `engine`, `size` and
        `pictures`, every chosen one in the order of time. A picture has `at`, the moment at which
        it was taken, `from` and `to`, its `state`, `read`, `waiting` or `failed`, and its `lines`,
        each with `text`, `left`, `top`, `width` and `height`. The box of a line can be up to
        `MOVED` pixels off. `size` is None and there is no picture where none was chosen yet.
        """
        row = self._row({"client": client, "name": name})
        if row is None:
            return None
        start, seen = row["start"], _opened(row["seen"])
        pictures = []
        for at, begins, ends, state in seen["pictures"]:
            read = isinstance(state, list)
            pictures.append({
                "at": start + at / 1000, "from": start + begins / 1000, "to": start + ends / 1000,
                "state": "read" if read else "failed" if state is None else "waiting",
                "lines": [dict(zip(("text", *_BOX), seen["lines"][number]))
                          for number in (state if read else ())]})
        return {"client": client, "name": name, "start": start, "end": _end(row),
                "state": _stands(row)[0], "reason": row["reason"], "engine": row["engine"],
                "size": seen["size"], "pictures": pictures}

    def _row(self, begun: dict) -> sqlite3.Row | None:
        return self._one(
            "SELECT t.*, s.ended, CASE WHEN t.words = '' THEN t.seen END AS bare "
            "FROM screen_text t JOIN segments s ON s.client = t.client AND s.name = t.name "
            "WHERE t.client = ? AND t.name = ?", (begun["client"], begun["name"]))

    def read(self, job: str, start: float, end: float,
             clients: Collection[str] | None = None) -> Iterator[dict]:
        """`recording` for each one that may hold a moment of `[start, end)`, the oldest first and
        one at a time: a day has hundreds. `clients` narrows it to these pairings."""
        for row in self._listed(job, start - REACH, end, clients):
            # An end that a computer reports is a whole second, and the recording can have gone on
            # to the end of that second.
            if row["go"] is not None and ring.may_hold(row["start"], row["ended"],
                                                       math.floor(start), end):
                kept = self.recording(row["client"], row["name"])
                if kept is not None:
                    yield kept

    def recordings(self, job: str, start: float | None = None, end: float | None = None,
                   clients: Collection[str] | None = None) -> list[dict]:
        """The picture recordings that overlap the stretch, the oldest first, without their words:
        `client`, `name`, `start`, `end`, `state`, `wordless` and `pruned`. `PAGE` rows are read
        for each time that the records' lock is held.

        `wordless` is one of which pictures were read and had no word on them, and `pruned` one
        whose file the server deleted for its age.
        """
        first, last = (-math.inf if start is None else start), (math.inf if end is None else end)
        found = []
        for row in self._listed(job, first - REACH, last, clients):
            if _end(row) > first:
                state, wordless = _stands(row)
                found.append({"client": row["client"], "name": row["name"], "start": row["start"],
                              "end": _end(row), "state": state, "wordless": wordless,
                              "pruned": row["pruned_at"] is not None})
        return found

    def _listed(self, job: str, first: float, last: float,
                clients: Collection[str] | None) -> Iterator[sqlite3.Row]:
        """The picture recordings of the job that began from `first` on and before `last`, the
        oldest first, `PAGE` of them for each time that the lock is held."""
        narrowed = "" if clients is None else f"AND s.client IN ({_marks(clients)}) "
        after = (first, "", "")
        while True:
            rows = self._all(
                f"SELECT s.client, s.name, s.start, s.ended, s.pruned_at, {_STANDS} "
                f"FROM segments s {_JOINED} WHERE s.job = ? AND s.start >= ? AND s.start < ? "
                f"AND s.track = ? {narrowed}AND (s.start, s.client, s.name) > (?, ?, ?) "
                "ORDER BY s.start, s.client, s.name LIMIT ?",
                [job, after[0], last, ring.VIDEO, *(clients or ()), *after, PAGE])
            yield from rows
            if len(rows) < PAGE:
                return
            after = tuple(rows[-1][key] for key in ("start", "client", "name"))

    def with_words(self, db: sqlite3.Connection, rows: list[dict]) -> int:
        """Of how many of these recordings, as rows of `segments`, words were read. A picture on
        which no word stood gives none. `db` is the connection of the caller's transaction."""
        return sum(db.execute(
            "SELECT EXISTS (SELECT 1 FROM screen_text WHERE client = ? AND name = ? "
            "AND words != '')", (row["client"], row["name"])).fetchone()[0] for row in rows)

    def source(self, job: str, at: float,
               clients: Collection[str] | None = None) -> tuple[str, str] | None:
        """The pairing and the name of the recording of which a picture was read at exactly `at`,
        to the thousandth of a second. None where there is none.

        It is looked for in the recordings that began in the `REACH` seconds up to then, and
        whatever end their computers reported. Of several it is the one that began last: at the
        moment of its picture that picture takes the place of the others.
        """
        found = None
        for row in self._listed(job, at - REACH, at + 0.001, clients):
            kept = self.recording(row["client"], row["name"]) if row["go"] is not None else None
            if kept is not None and any(
                    picture["state"] == "read"
                    and round(picture["at"] * 1000) == round(at * 1000)
                    for picture in kept["pictures"]):
                found = row["client"], row["name"]
        return found

    def has_words(self) -> bool:
        """Whether anything is kept of what an engine has read."""
        return self._one("SELECT 1 FROM screen_text LIMIT 1") is not None

    def state(self) -> dict | None:
        """How the reading stands: `engine`, the name of the engine with its model, `sentence`,
        which says why nothing is read and is None where the reading works, and `since`, when it
        began to work or ceased to. None where it never began."""
        row = self._one("SELECT value FROM meta WHERE key = ?", (_KEY,))
        return json.loads(row["value"]) if row is not None else None

    # What the reading itself asks and writes

    def note_state(self, engine: str | None, sentence: str | None = None) -> bool:
        """Note how the reading stands (`state`). Returns whether that is news. Where it is none,
        nothing is written. One sentence that takes the place of another leaves `since` as it is:
        the words are not read since the first."""
        was = self.state()
        if was is not None and (was["engine"], was["sentence"]) == (engine, sentence):
            return False
        goes_on = was is not None and (was["sentence"] is None) == (sentence is None)
        now = {"engine": engine, "sentence": sentence,
               "since": was["since"] if goes_on else self.clock()}
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (_KEY, json.dumps(now)))
        return True

    def due(self, go: int, back_days: int, keep_days: int = 0, skipped: Collection[str] = (),
            before: Collection[tuple[str, str]] = ()) -> dict | None:
        """The newest picture recording that waits for this go, 1 or 2: of every job, but of none
        of the pairings in `skipped`. None where none waits. One of those in `before`, each a
        pairing's identifier and the name of a recording, goes before all others.

        It is one that began in the last `back_days` days, is not past `keep_days` (`write`), has
        its file and was not given up. It is given with `client`, `name`, `job`, `start`, `ended`,
        `sha256` and `chosen`: the pictures that wait for this go, each as `[at, from, to]` in
        thousandths of a second from its start, or None where the choice is still to be made.
        """
        first = f"(s.client, s.name) IN (VALUES {', '.join(['(?, ?)'] * len(before))}) DESC, "
        # Asked job by job, the index of the recordings by job and start leads to the last days.
        row = self._one(
            "SELECT s.client, s.name, s.job, s.start, s.ended, s.sha256, t.seen "
            "FROM jobs j CROSS JOIN segments s ON s.job = j.slug AND s.start >= ? "
            f"{_JOINED} WHERE s.track = ? AND s.pruned_at IS NULL AND COALESCE(t.go, 1) = ? "
            f"AND s.client NOT IN ({_marks(skipped)}) "
            f"ORDER BY {first if before else ''}s.start DESC, s.client, s.name LIMIT 1",
            [max(self._ago(back_days), self._ago(keep_days)), ring.VIDEO, go, *skipped,
             *(value for one in before for value in one)])
        if row is None:
            return None
        found = dict(row)
        seen = found.pop("seen")
        pictures = _opened(seen)["pictures"] if seen is not None else []
        waiting = [picture[:3] for picture in pictures if picture[3] == go]
        return {**found, "chosen": waiting or None}

    def write(self, begun: dict, engine: str, keep_days: int = 0, *,
              size: list[int] | None = None, chosen: Iterable = (), read: Iterable = (),
              failure: str | None = None) -> bool:
        """Take over what a go at a recording has come to. Returns False, and writes nothing, where
        the records do not have the recording any more as the delivery that was begun, and where
        it is past `keep_days`: it began longer ago than that many days, 0 being no limit. Both
        are asked in the transaction that writes.

        `begun` is the recording as `due` gave it, of which `client`, `name` and `sha256` count
        here. `engine` is the name of the engine with its model. The others say what is new, and
        each can be left out:

        `size` and `chosen`  the width and the height of the pictures, and the choice of them,
                             each as `[at, from, to, go]`, in thousandths of a second from the
                             recording's start and with the go for which it waits. They count
                             where no choice is kept yet.
        `read`               what became of pictures, each as `[at, what]`: its lines as an engine
                             gives them, a list that is empty for a screen without words; None
                             where its reading failed; or 2 where it is left for the second go. A
                             moment that was not chosen is passed over.
        `failure`            the sentence that says why the pictures could not be got out. It is
                             counted, and the recording is given up with it at the `TRIES`th time.
                             What still waited has failed then.

        What is secret in a line of `read` is not kept, and a mark stands in its place.

        To write the same thing a second time changes nothing, except that a failure is counted
        each time.
        """
        # Every delivery waits for the lock of the records, so the lines are looked at before it.
        secret = self._variables.secret(begun["client"])
        read = [[at, _cleaned(what, secret) if isinstance(what, list) else what]
                for at, what in read]
        with self._write() as db:
            there = db.execute(
                "SELECT start FROM segments WHERE client = ? AND name = ? AND sha256 = ?",
                (begun["client"], begun["name"], begun["sha256"])).fetchone()
            if there is None or there["start"] < self._ago(keep_days):
                return False
            row = self._row(begun)
            was = _opened(row["seen"]) if row is not None else None
            seen = was or {"size": None, "lines": [], "pictures": []}
            if not seen["pictures"]:
                seen = {"size": size, "lines": [], "pictures": chosen}
            seen = _merged(seen, read)
            tries, reason = (row["tries"], row["reason"]) if row is not None else (0, None)
            if failure is not None:
                tries += 1
                if tries >= TRIES:
                    reason = failure
                    seen = _merged(seen, [[at, None] for at, _, _, state in seen["pictures"]
                                          if state in (1, 2)])
            states = [state for *_, state in seen["pictures"]]
            waiting = [state for state in states if state in (1, 2)]
            now: dict[str, Any] = {
                "client": begun["client"], "name": begun["name"], "start": there["start"],
                "sha256": begun["sha256"],
                # Before the choice is made, the first go is due with nothing that waits yet.
                "go": 0 if reason is not None else min(waiting, default=0 if states else 1),
                "waiting": len(waiting), "failed": states.count(None), "tries": tries,
                "reason": reason, "engine": engine, "words": _words(seen)}
            if seen != was or any(row[key] != value for key, value in now.items()):
                now |= {"read_at": self.clock(), "seen": _packed(seen)}
                db.execute(f"INSERT OR REPLACE INTO screen_text ({', '.join(now)}) "
                           f"VALUES ({_marks(now)})", list(now.values()))
        return True

    def renew(self) -> int:
        """Go over the next rows of a table in `kept` whose words were kept before the present forms
        (`scrub.FORMS`) or before the last change to a secret variable, the newest first, and leave
        out what is secret now. Returns how many rows that changed.

        How far it is stands in `meta` for each table, so a server that ended goes on from there,
        and a table that is not named there is gone over whole. What a row had before can be read
        in the log of the records until that is emptied (`Store.settle`).
        """
        revision = self._variables.secret_revision()
        row = self._one("SELECT value FROM meta WHERE key = ?", (_FORMS,))
        noted = json.loads(row["value"]) if row is not None else {}
        # A variable that was removed takes its revision with it, and brings no word back.
        goes_on = noted.get("forms") == scrub.FORMS and noted.get("variables", 0) >= revision
        places = noted.get("places", {}) if goes_on else {}
        name = next((name for name, table in self.kept.items()
                     if places.get(name, table.first) is not None), None)
        if name is None:
            return 0
        table = self.kept[name]
        rows = self._all(table.rows, (*places.get(name, table.first), table.at_once))
        secret = {client: self._variables.secret(client)
                  for client in {row["client"] for row in rows}}
        changed = sum(table.renewed(row, secret[row["client"]]) for row in rows)
        more = len(rows) == table.at_once
        places[name] = [*rows[-1]][:len(table.first)] if more else None
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (_FORMS, json.dumps({"forms": scrub.FORMS, "variables": revision,
                                            "places": places})))
        return changed

    def _renewed(self, row: sqlite3.Row, secret: Collection[str]) -> bool:
        """Leave out of one row what is secret in it. Returns whether that changed it."""
        try:
            was = _opened(row["seen"])
        except (zlib.error, ValueError):
            return False        # it is damaged, and nobody can read it
        seen = _merged(was, [
            [at, _cleaned([dict(zip(("text", *_BOX), was["lines"][number])) for number in state],
                          secret)]
            for at, _, _, state in was["pictures"] if isinstance(state, list)])
        if seen == was:
            return False
        with self._write() as db:
            # The row is the one that was read, or it went with its recording: what was read is
            # written by the thread that calls this, and by no other.
            return db.execute(
                "UPDATE screen_text SET words = ?, seen = ? WHERE client = ? AND name = ?",
                (_words(seen), _packed(seen), row["client"], row["name"])).rowcount == 1

    def expire(self, keep_days: int) -> int:
        """Delete what is kept of every recording that is past `keep_days`. Returns of how many."""
        with self._write() as db:
            return db.execute("DELETE FROM screen_text WHERE start < ?",
                              (self._ago(keep_days),)).rowcount


def _marks(values: Collection) -> str:
    """A question mark for each value, for a list in a statement."""
    return ", ".join("?" * len(values))
