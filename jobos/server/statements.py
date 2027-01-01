"""Statements: what was decided, promised or left open in a job, each in one sentence with the words
that it rests on.

These words are the statement's quote, and it stands in a source: in the transcript of a meeting or
in a document. The server looks for it there before it writes anything. That shows that the words
were said or written, and not that the sentence made of them is true, so what an agent wrote is
unread until the person has accepted it. A statement for a day is what the person says themselves.
There is nothing to look in for it, and it has no quote.

A quote is compared word by word (`words`), because whoever repeats what was said changes its commas
and capitals. What is compared are whole words: "able to ship" does not stand in "unable to ship".

- A word begins with a letter or a decimal digit and goes on over letters, decimal digits and the
  marks that follow them.
- An apostrophe between two letters belongs to the word, whichever of the three signs for it is
  written.
- A letter of a script that is written without spaces is a word by itself, with its marks.
- Every other sign ends a word and is not compared.
- Two words are the same without regard to case and to how an accented letter is written
  (`notes.compared`). The accent itself counts.

The words of a quote stand in the source one after the other, with no other word between them. In a
meeting they are said on one side and in one piece: in turns that follow each other with no turn of
the other side between them, each beginning at most `PIECE_SECONDS` after the end of the one before
(`place`). A document is one piece (`found`). What is kept as the quote is the source's own text.

Whoever reads a source is given a `wording` with its words, a text that stands for just these. A
request to write statements names it, and is refused where the source has other words by then. That
is asked in the transaction that writes. A deletion takes a transcript out of force in the
transaction that takes the recordings out, so nothing is written of words that went meanwhile.

A statement of a meeting keeps the pairing in whose sound its words were heard, and the stretch of
time. The identifier of a meeting can change, and so can its beginning and its end. So a statement
finds its meeting, and a deletion finds the statement, by the pairing and the time alone.

The time of a word is right where its recording was heard by itself (`jobos.server.hearing`). An
earlier JobOS made the transcript of a meeting as a whole. Its times run late, by as much as the
recordings before a word have more sound than the time in which they were made, and the records do
not say how much that was. So a statement from such a transcript also keeps the beginning of its
meeting (`earliest`). Its words were said at some moment from then on up to the time that the
transcript gives them, and it goes with every recording that began in between.
"""

from __future__ import annotations

import difflib
import functools
import hashlib
import math
import re
import secrets
import sqlite3
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import date
from itertools import accumulate
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple

from jobos import ring
from jobos.server import changes, promises, taking
from jobos.server.clock import Clock
from jobos.server.notes import NotesError, compared, is_day
from jobos.server.refused import Refused

KINDS = ("decision", "constraint", "commitment", "question", "action", "fact")

SOURCES = ("meeting", "document", "day")

WRITERS = ("pass", "chat", "mcp", "unattended")
"""Who a request can say that it is from: the daily pass, the agent in a chat, an agent over MCP, or
any other run. The person is none of them. A command of theirs says it (`Statements.write`), and no
request can."""

TEXT_LIMIT = 500
"""How many characters a statement has at the most."""

WHOSE_LIMIT = 80
"""How many characters the name of whoever a statement is about has at the most."""

AT_ONCE = 20
"""How many statements a request writes at the most."""

READ_MEETINGS = 8
"""How many meetings the daily pass is told to read in one run at the most."""

READ_SECONDS = 2 * 3600
"""How long these last together at the most."""

AGAIN_SECONDS = 12 * 3600
"""How long after a reading of which nothing could be taken the next one counts as that of another
day."""

QUOTE_WORDS = 3
"""How many words a quote has at least."""

QUOTE_LIMIT = 500
"""How many characters a quote has at the most, as it is given."""

PASSAGE_LIMIT = 1000
"""How many characters the source has at the most from the first word of a quote to its last. Where
it has more, other signs stand between the words than a quote leaves out."""

PIECE_SECONDS = 10
"""How many seconds lie at the most between two turns of one piece."""

OFF_SECONDS = 3.0
"""By how much the time that a transcript gives a word can be off: so far can the clock of a
recorder and the sound of one recording lie apart. That much counts to a quote on both sides where a
recording is deleted, and two moments of a meeting that are no further apart are one. In a
transcript that was made as a whole a word can be late by more, and early by no more than this."""

SHOWN = 200
"""How many characters of a source a refusal repeats at the most."""

SETTLE_SECONDS = 2
"""How long a removal waits for a program that reads the records and so keeps what went in their
log. The server answers nobody else meanwhile."""

_SPACELESS = ((0x0E00, 0x0EFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x3040, 0x30FF),
              (0x3400, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF))
"""The scripts that are written without spaces: Thai and Lao, Burmese, Khmer, Japanese and
Chinese."""

_APOSTROPHES = "'\u2019\u02bc"
"""The signs that are written as an apostrophe. Unicode counts the last one among the letters."""

_ONE_APOSTROPHE = str.maketrans(dict.fromkeys(_APOSTROPHES, "'"))

# A text is cut by the kinds of its signs (`_kind`), each of which stands as one letter: S for a
# letter that is a word by itself, L for any other, D for a digit, M for a mark, A for an
# apostrophe.
_WORD = re.compile("SM*|(?:LM*(?:A(?=L))?|DM*)+")


@functools.lru_cache(maxsize=1 << 14)
def _kind(sign: str) -> str:
    if sign in _APOSTROPHES:
        return "A"
    category = unicodedata.category(sign)
    if category[0] == "L":
        return "S" if any(first <= ord(sign) <= last for first, last in _SPACELESS) else "L"
    return "D" if category == "Nd" else "M" if category[0] == "M" else " "


def _cut(text: str) -> list[tuple[str, int, int]]:
    """The words of a text, each as it is compared, with the places of its first sign and behind
    its last."""
    return [(compared(text[word.start():word.end()]).translate(_ONE_APOSTROPHE), *word.span())
            for word in _WORD.finditer("".join(map(_kind, text)))]


def words(text: str) -> list[str]:
    """The words of a text, each as it is compared."""
    return [word for word, _, _ in _cut(text)]


def _each(quote: list[str], source: list[str]) -> Iterator[int]:
    """Every place at which the words `quote` stand in the words `source`, one after the other: the
    number of the first of them there. No words stand nowhere."""
    at = -1
    while quote:
        try:
            at = source.index(quote[0], at + 1)
        except ValueError:
            return
        if source[at:at + len(quote)] == quote:
            yield at


def stands(quote: list[str], source: list[str]) -> bool:
    """Whether the words `quote` stand in the words `source`, one after the other."""
    return next(_each(quote, source), None) is not None


def bad_quote(quote: str) -> str | None:
    """Why this can be no quote, whatever its source, in a sentence without its capital and its
    period. None for one that can."""
    if len(quote) > QUOTE_LIMIT:
        return f"the quote has {len(quote)} characters and may have {QUOTE_LIMIT}"
    if len(words(quote)) < QUOTE_WORDS:
        return "a quote has three words at least"
    return None


class _Piece:
    """Texts in which a quote can go on from one to the next: a document, or turns of a meeting.
    They stand in `text` with a line break between two of them, and have the numbers that `texts`
    gives them."""

    def __init__(self, texts: list[tuple[int, str]]):
        self.numbers = [number for number, _ in texts]
        self.text = "\n".join(text for _, text in texts)
        self._nexts = list(accumulate(len(text) + 1 for _, text in texts))
        cut = _cut(self.text)
        self.words = [word for word, _, _ in cut]
        self._spans = [(first, last) for _, first, last in cut]

    def number(self, word: int) -> int:
        """The number of the text that has a word."""
        return self.numbers[bisect_right(self._nexts, self._spans[word][0])]

    def begins(self, word: int) -> int:
        return self._spans[word][0]

    def passage(self, first: int, last: int) -> str:
        """The text from one word to another, both included."""
        return self.text[self._spans[first][0]:self._spans[last][1]]

    def around(self, first: int, last: int) -> str:
        """The text that has these words, which are of one text, on one line and in at most `SHOWN`
        characters. Of a longer one it is the part around them, which begins and ends with a
        word."""
        index = self.numbers.index(self.number(first))
        begin, end = (self._nexts[index - 1] if index else 0), self._nexts[index] - 1
        if end - begin > SHOWN:
            start, stop = self._spans[first][0], self._spans[last][1]
            room = max(0, SHOWN - (stop - start))       # for what stands before and behind them
            begin = max(begin, min(start - room // 2, end - SHOWN))
            begin = next(one for one, _ in self._spans if one >= begin)
            most = min(end, begin + SHOWN)
            end = max((one for _, one in self._spans if begin < one <= most), default=most)
        return " ".join(self.text[begin:end].split())


def _goes_on(before: dict, turn: dict) -> bool:
    """Whether a quote can go on from a turn to the next one of the transcript."""
    return before["side"] == turn["side"] and turn["start"] - before["end"] <= PIECE_SECONDS


def _pieces(turns: list[dict]) -> list[list[int]]:
    """The turns of a transcript, by their numbers, as the pieces in which a quote can stand."""
    pieces: list[list[int]] = []
    for number, turn in enumerate(turns):
        if number and _goes_on(turns[number - 1], turn):
            pieces[-1].append(number)
        else:
            pieces.append([number])
    return pieces


def _cut_turns(turns: list[dict], numbers: list[int]) -> _Piece:
    return _Piece([(number, turns[number]["text"]) for number in numbers])


class Place(NamedTuple):
    """Where a quote stands in a meeting."""

    turn: int
    """The turn in which it begins, by its number among all turns of the transcript, from 0."""

    side: str

    at: float
    """The moment at which that turn begins."""

    until: float
    """The moment by which every turn that has a word of it is over."""

    passage: str
    """The transcript's own text from its first word to its last, with a line break between two
    turns."""


def place(turns: list[dict], quote: str, near: float | None = None,
          side: str | None = None) -> Place | None:
    """Where a quote stands in the turns of a transcript, None where it does not. Of several places
    the first counts, and with `near` the one whose turn begins nearest to that moment. With `side`
    only the turns of that side are looked through."""
    wanted, there = words(quote), []
    for numbers in _pieces(turns):
        if side not in (None, turns[numbers[0]]["side"]):
            continue
        piece = _cut_turns(turns, numbers)
        for first in _each(wanted, piece.words):
            last = first + len(wanted) - 1
            passage = piece.passage(first, last)
            if len(passage) <= PASSAGE_LIMIT:
                begins, ends = piece.number(first), piece.number(last)
                there.append(Place(begins, turns[begins]["side"], turns[begins]["start"],
                                   max(turn["end"] for turn in turns[begins:ends + 1]), passage))
    return min(there, key=lambda one: 0 if near is None else abs(one.at - near), default=None)


def latest(meeting: dict, turns: list[dict]) -> float:
    """The latest moment by which a place of a meeting is named. A turn can begin behind the end of
    its meeting: the last recording can have some seconds more of sound than its period, and a
    transcript that was made as a whole runs late."""
    return max([meeting["end"], *(turn["start"] for turn in turns)])


def found(text: str, quote: str) -> tuple[int, str] | None:
    """Where a quote stands in the text of a document: the place of its first character, counted
    from 0, and the text's own words from its first to its last. The first of several places counts.
    None where it does not stand there."""
    piece, wanted = _Piece([(0, text)]), words(quote)
    for first in _each(wanted, piece.words):
        passage = piece.passage(first, first + len(wanted) - 1)
        if len(passage) <= PASSAGE_LIMIT:
            return piece.begins(first), passage
    return None


# What a refusal says. An agent can put a quote right by it without reading the source again.

def _most(pieces: list[_Piece], quote: str) -> tuple[int, str] | None:
    """The text that has most of a quote, by its number, and what it says (`_Piece.around`): the one
    with the most words of the longest run of the quote that a piece has. The first of several
    counts. None where no run has `QUOTE_WORDS` words."""
    matcher = difflib.SequenceMatcher(None, "", words(quote), autojunk=False)
    longest, held = 0, None
    for piece in pieces:
        matcher.set_seq1(piece.words)
        run = matcher.find_longest_match()
        if run.size >= max(QUOTE_WORDS, longest + 1):
            longest, held = run.size, (piece, range(run.a, run.a + run.size))
    if held is None:
        return None
    piece, run = held
    [(number, _)] = Counter(map(piece.number, run)).most_common(1)
    its = [word for word in run if piece.number(word) == number]
    return number, piece.around(its[0], its[-1])


def _apart(turns: list[dict], quote: str, side: str | None) -> int | None:
    """The turn in which a quote begins whose words follow each other on one side of a meeting, but
    not in one piece, by its number. None where they do not, and the first of several."""
    wanted, there = words(quote), []
    piece_of = {number: index for index, numbers in enumerate(_pieces(turns)) for number in numbers}
    for one in {turn["side"] for turn in turns} if side is None else {side}:
        whole = _cut_turns(turns, [number for number, turn in enumerate(turns)
                                   if turn["side"] == one])
        there += [whole.number(first) for first in _each(wanted, whole.words)
                  if piece_of[whole.number(first)]
                  != piece_of[whole.number(first + len(wanted) - 1)]]
    return min(there, default=None)


def no_quote_in_meeting(identifier: str, turns: list[dict], quote: str, when: Clock,
                        side: str | None = None) -> Refused:
    """The refusal of a quote that `place` does not find in the turns of the meeting `identifier`,
    with its times on the clock `when`."""
    def at(turn: int) -> str:
        return when.written(turns[turn]["start"], "%H:%M:%S")

    other = place(turns, quote)
    if other is not None:
        says = (f"these words stand in the meeting {identifier} at {at(other.turn)} on the side "
                f"{other.side}, and not on the side {side}")
    elif (apart := _apart(turns, quote, side)) is not None:
        says = (f"these words stand in the meeting {identifier} at {at(apart)}, but not in one "
                f"piece: the other side speaks between them, or more than {PIECE_SECONDS} seconds "
                "pass. Quote one piece")
    else:
        most = _most([_cut_turns(turns, numbers) for numbers in _pieces(turns)], quote)
        has = f', whose transcript has "{most[1]}" at {at(most[0])}' if most else ""
        says = (f"this quote does not stand in the meeting {identifier}{has}. Quote the words as "
                "the transcript has them, without leaving any out")
    return Refused(422, "no_quote", says)


def no_quote_in_document(identifier: str, text: str, quote: str) -> Refused:
    """The refusal of a quote that `found` does not find in the text of the document
    `identifier`."""
    most = _most([_Piece([(0, text)])], quote)
    has = f', which has "{most[1]}"' if most else ""
    return Refused(422, "no_quote",
                   f"this quote does not stand in the document {identifier}{has}. Quote the words "
                   "as the document has them, without leaving any out")


# The tables. Times are seconds since 1970 by the server's clock. `meeting` is the identifier that
# the meeting had when the statement was written, and is never looked for. `place` is the number of
# the turn in which the quote began then, or for a document the place of its first character. It
# moves with what goes or comes before the quote, so it is not compared. `earliest` is the beginning
# of the meeting where its transcript was made as a whole, whose times are late, and NULL for every
# other statement. `accepted` is when the person first stood by the statement. A row of
# `statement_changes` has what a statement was before a change. One of `statement_readings` says
# that a meeting was read whole for statements, and in `refused` on how many days nothing of that
# could be taken, 0 once something was.
TABLES = """
CREATE TABLE IF NOT EXISTS statements (
    job       TEXT NOT NULL,
    id        TEXT NOT NULL,
    kind      TEXT NOT NULL,
    whose     TEXT NOT NULL,
    source    TEXT NOT NULL,
    meeting   TEXT,
    client    TEXT,
    note      TEXT,
    wording   TEXT,
    place     INTEGER,
    side      TEXT,
    day       TEXT,
    at        REAL NOT NULL,
    until     REAL,
    earliest  REAL,
    writer    TEXT NOT NULL,
    recorded  REAL NOT NULL,
    changed   REAL NOT NULL,
    accepted  REAL,
    withdrawn REAL,
    quote     TEXT,
    text      TEXT NOT NULL,
    PRIMARY KEY (job, id)
);
CREATE INDEX IF NOT EXISTS statements_by_job_at ON statements (job, at, id);
CREATE TABLE IF NOT EXISTS statement_changes (
    job       TEXT NOT NULL,
    statement TEXT NOT NULL,
    at        REAL NOT NULL,
    what      TEXT NOT NULL,
    kind      TEXT NOT NULL,
    whose     TEXT NOT NULL,
    text      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS statement_changes_by_statement ON statement_changes (job, statement);
CREATE TABLE IF NOT EXISTS statement_readings (
    job     TEXT NOT NULL,
    client  TEXT NOT NULL,
    first   INTEGER NOT NULL,
    last    INTEGER NOT NULL,
    wording TEXT NOT NULL,
    at      REAL NOT NULL,
    refused INTEGER NOT NULL,
    PRIMARY KEY (job, client, wording)
);
"""


NAMED = """
CREATE TRIGGER IF NOT EXISTS deletions_name_statements BEFORE INSERT ON deletions
WHEN NEW.statements IS NULL BEGIN
    SELECT RAISE(ABORT, 'this deletion does not say what it did with the statements');
END
"""
"""Ends every deletion that does not say how many statements it took. A server that was started
before there were statements can still have the records open. It knows none, and would leave those
whose words were heard in the recordings that it deletes. The entry is the first thing that a
deletion writes, so nothing goes then, no row and no file."""


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open, and the trigger on its deletions.
    Safe to run again."""
    # The trigger is no part of `TABLES`, because it has a semicolon within.
    for statement in (*filter(None, map(str.strip, TABLES.split(";"))), NAMED):
        connection.execute(statement)


# What a deletion takes (`jobos.server.deletion`).

def reaches(db: sqlite3.Connection, row: dict) -> float:
    """The last moment of which a recording may hold words: the second in which it ended, or the end
    of the sound in which its words were heard, where that is later. The recording is dated by the
    clock of its computer. Where that was set back meanwhile, the sound goes on behind the end."""
    ended = (ring.period_end(row["start"]) + ring.LATE_SECONDS if row["ended"] is None
             else row["ended"])
    heard = db.execute("SELECT seconds FROM heard WHERE client = ? AND name = ?",
                       (row["client"], row["name"])).fetchone()
    return max(ended, row["start"] + (heard and heard["seconds"] or 0))


def losing(db: sqlite3.Connection, rows: Iterable[dict], track: str) -> Callable[..., bool]:
    """What tells whether words go with the recordings of `track` among `rows`, the oldest first."""
    of: dict[str, list[dict]] = {}
    for row in rows:
        if row["track"] == track:
            of.setdefault(row["client"], []).append(row)
    # When these recordings of a pairing began, and beside each beginning the last moment that this
    # one or one before it reaches.
    times = {client: ([row["start"] for row in its],
                      list(accumulate((reaches(db, row) for row in its), max)))
             for client, its in of.items()}

    def lost(client: str, first: float, last: float, earliest: float | None = None) -> bool:
        """Whether one of these recordings may hold a moment from `first` up to `last`, or began
        from `earliest` on up to `last`."""
        starts, reached = times.get(client, ([], []))
        before = bisect_left(starts, last)      # so many of them began before that
        return before > 0 and (reached[before - 1] >= first
                               or earliest is not None and starts[before - 1] >= earliest)

    return lost


def around(client: str, at: float, until: float,
           earliest: float | None) -> tuple[str, float, float, float | None]:
    """What `losing` is asked of a quote: its pairing, and its stretch with the seconds on both
    sides by which its time can be off."""
    return (client, math.floor(at) - OFF_SECONDS, math.floor(until) + 1 + OFF_SECONDS, earliest)


def gone_with(db: sqlite3.Connection, job: str, rows: list[dict], left: list[dict]) -> dict:
    """What goes with the recordings `rows` of a job, the oldest first: under `statements` each one
    with its `id`, `kind` and `text`, in the order of their times, and under `readings` each with
    its `client` and `wording`. `left` is the meetings that are left then.

    A statement goes where the sound of its pairing loses a recording that may hold a moment of its
    quote (`reaches`), to which `OFF_SECONDS` count on both sides. One whose words can have been
    said earlier (`earliest`) also goes with every recording that began from then on up to the end
    of the quote.

    That a meeting was read goes where such a recording may hold a moment of it and no meeting is
    left in its time. One that lost a part stays read: the statements whose words are left are still
    there.
    """
    lost = losing(db, rows, ring.AUDIO)
    return {
        "statements": [
            {key: one[key] for key in ("id", "kind", "text")} for one in db.execute(
                "SELECT * FROM statements WHERE job = ? AND source = 'meeting' ORDER BY at, id",
                (job,))
            if lost(*around(one["client"], one["at"], one["until"], one["earliest"]))],
        "readings": [
            {key: one[key] for key in ("client", "wording")} for one in db.execute(
                "SELECT * FROM statement_readings WHERE job = ?", (job,))
            if lost(one["client"], one["first"], one["last"])
            and not any(_is_of(one, meeting) for meeting in left)]}


def take_out(db: sqlite3.Connection, job: str, gone: dict) -> None:
    """Take out what `gone_with` found, with what the statements were before, in the transaction
    that takes the rows of the recordings out."""
    db.executemany("DELETE FROM statement_readings WHERE job = ? AND client = ? AND wording = ?",
                   [(job, one["client"], one["wording"]) for one in gone["readings"]])
    _remove(db, job, [one["id"] for one in gone["statements"]])


def _remove(db: sqlite3.Connection, job: str, identifiers: list[str]) -> None:
    """Take statements out for good, each with what it was before."""
    if not identifiers:
        return
    gone = [(job, identifier) for identifier in identifiers]
    db.executemany("DELETE FROM statements WHERE job = ? AND id = ?", gone)
    db.executemany("DELETE FROM statement_changes WHERE job = ? AND statement = ?", gone)
    write_anew(db, ("statements", "statement_changes", "statement_readings"))


def write_anew(db: sqlite3.Connection, tables: Iterable[str]) -> None:
    """Write every row of these tables anew, so that nothing is left of a row that was deleted or
    changed. What went is in the log of the records alone then, until `Store.settle` empties it.

    SQLite overwrites the row that it deletes (`secure_delete`). It also moves rows from page to
    page when others come and go, and what it leaves of a moved one in the unused part of a page is
    overwritten by nothing. When a whole table is emptied, each of its pages is overwritten."""
    for table in tables:
        rows = db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        db.execute(f"DELETE FROM {table}")
        for row in rows:
            db.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", tuple(row))


def _is_of(reading: sqlite3.Row, meeting: dict) -> bool:
    """Whether a meeting was read then, as it is now: one of the same pairing, at a time that both
    have. Its identifier can be another one by now."""
    return (reading["client"] == meeting["client"] and reading["first"] < meeting["end"]
            and reading["last"] > meeting["start"])


# What a request holds. A key whose value is None counts as one that is left out.

_REQUEST = ("writer", *SOURCES, "wording", "whole", "statements")
_STATEMENT = ("kind", "text", "whose", "quote", "at", "side", "day")

_NO_TEXT = re.compile("[\0\ud800-\udfff]")
"""A NUL, and half of a surrogate pair, which JSON can spell and the file of the records cannot
hold."""

_NO_DAY = "day is a date that exists, written YYYY-MM-DD"
_NO_MOMENT = "at is a moment within the meeting, and side is me or them"


def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_statement", sentence)


def _taken(given: dict, what: str, takes: tuple[str, ...]) -> dict:
    """What was given for `what`, a request or a statement, without the keys that are None."""
    for key in given:
        if key not in takes:
            raise _bad(f"{what} has no key {key}: it takes {', '.join(takes)}")
    given = {key: value for key, value in given.items() if value is not None}
    for key, value in given.items():
        if key in ("whole", "statements", "at"):
            continue
        if not isinstance(value, str):
            raise _bad(f"{key} has to be text")
        if _NO_TEXT.search(value):
            raise _bad(f"{key} holds a NUL or half of a surrogate pair, which is no text")
    return given


@dataclass(frozen=True)
class _Request:
    writer: str
    source: str             # one of SOURCES
    name: str               # the identifier of the meeting or of the document, or the day
    wording: str | None     # None for a day
    whole: bool
    statements: list


def _request(body: dict, person: bool) -> _Request:
    """The request that `body` makes, held to every rule that needs no look at the records."""
    given = _taken(body, "a request", _REQUEST[1:] if person else _REQUEST)
    writer = "person" if person else given.get("writer")
    if not person and writer not in WRITERS:
        raise _bad(f"writer is one of {', '.join(WRITERS)}")
    if writer == "unattended":
        raise Refused(403, "unattended",
                      "JobOS takes statements from the person, from a chat and from its own daily "
                      "pass. This run is none of these, or Hermes did not say what it is, so "
                      "nothing was written")
    named = [source for source in SOURCES if source in given]
    if len(named) != 1:
        raise _bad("a request has one source: a meeting, a document or a day")
    [source] = named
    if source != "meeting" and writer == "pass":
        raise _bad("the daily pass writes statements of meetings and of nothing else")
    if source != "meeting" and writer == "mcp":
        raise _bad("over MCP a statement is taken from a meeting and from nothing else")
    if source == "day" and not is_day(given["day"]):
        raise _bad(_NO_DAY)
    if source != "day" and "wording" not in given:
        raise _bad("a request from a meeting or a document names the wording that was read")
    whole = given.get("whole", False)
    if not isinstance(whole, bool):
        raise _bad("whole is true or false")
    if whole and source != "meeting":
        raise _bad("only a meeting is read whole")
    whole = whole or writer == "pass"       # the daily pass reads no meeting otherwise
    statements, least = given.get("statements", []), 0 if whole else 1
    if not isinstance(statements, list) or not least <= len(statements) <= AT_ONCE:
        raise _bad(f"a request writes 1 to {AT_ONCE} statements, or none where the whole meeting "
                   "was read and nothing in it is one")
    return _Request(writer, source, given[source], given.get("wording"), whole, statements)


def _said(given: dict) -> dict:
    """The kind, the text and whose it is, those of them that are given, as they are kept."""
    said = {key: " ".join(given[key].split()) for key in ("kind", "text", "whose") if key in given}
    if "kind" in given and given["kind"] not in KINDS:
        raise _bad(f"kind is one of {', '.join(KINDS)}")
    if said.get("text") == "":
        raise _bad("the text is empty")
    for key, name, most in (("text", "the text", TEXT_LIMIT), ("whose", "whose", WHOSE_LIMIT)):
        if len(said.get(key, "")) > most:
            raise _bad(f"{name} has {len(said[key])} characters and may have {most}")
    return said


def _checked(given: Any, source: str, rates: bool = False) -> dict:
    """A statement of a request from this kind of source, held to every rule that needs no look at
    the source. With `rates` it may also have what `taking.SAID` names, for which nothing is
    refused, and has that as `rated`."""
    if not isinstance(given, dict):
        raise _bad("a statement is an object with kind and text")
    rated = {key: given[key] for key in taking.SAID if key in given} if rates else {}
    given = _taken({key: value for key, value in given.items() if key not in rated},
                   "a statement", _STATEMENT) | {"rated": rated}
    for key in ("kind", "text"):
        if key not in given:
            raise _bad(f"a statement needs {key}")
    given = {"whose": "", **given, **_said(given)}
    if source == "day" and "quote" in given:
        raise _bad("a statement for a day has no quote: there is nothing to hold it against")
    if source != "day":
        if "quote" not in given:
            raise _bad("a statement from a meeting or a document needs its quote")
        wrong = bad_quote(given["quote"])
        if wrong:
            raise _bad(wrong)
    if given.get("side", "me") not in ("me", "them") or (
            source != "meeting" and ("at" in given or "side" in given)):
        raise _bad(_NO_MOMENT)
    if "day" in given and source != "document":
        raise _bad("only a statement from a document has a day of its own")
    if "day" in given and not is_day(given["day"]):
        raise _bad(_NO_DAY)
    return given


# The sources. One is read when it is made, under the wording that the request names. `columns` is
# what a row of its statements says of it, `find` looks for the quote of a statement, and `same`
# says whether the source still has the words that were read, for the transaction that writes.

def wording_of(text: str) -> str:
    """Which words a document has, as `transcribe.wording` says it of a transcript."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _begins(when: Clock, day: str) -> int:
    """The moment at which a day begins."""
    try:
        return when.day(date.fromisoformat(day))[0]
    except (ValueError, OverflowError):     # the first and the last day of the calendar
        raise _bad(_NO_DAY) from None


class _Meeting:
    def __init__(self, store, job: str, asked: _Request, root: Path, when: Clock):
        from jobos.server import transcribe     # which imports the records, and they this module

        self._store, self._job, self._asked, self._root, self._when = store, job, asked, root, when
        self.meeting = store.meeting(job, asked.name)
        self._turns = transcribe.read_as(store, root, self.meeting, asked.wording)
        if self._turns is None:
            now = store.meeting(job, asked.name)
            raise self.other() if transcribe.wording(store, root, now) else _no_transcript(now)
        # A transcript of which the records have no words was made as a whole.
        whole = store.heard.wording(self.meeting) is None
        self.columns = {"meeting": asked.name, "client": self.meeting["client"],
                        "wording": asked.wording,
                        "earliest": self.meeting["start"] if whole else None}

    def find(self, given: dict) -> dict:
        near, side, quote = given.get("at"), given.get("side"), given["quote"]
        if near is not None and not (
                isinstance(near, (int, float))
                and self.meeting["start"] <= near <= latest(self.meeting, self._turns)):
            raise _bad(_NO_MOMENT)
        there = place(self._turns, quote, near, side)
        if there is None:
            raise no_quote_in_meeting(self._asked.name, self._turns, quote, self._when, side)
        # A statement finds its meeting by `at`, and at that end another one can begin.
        return {"place": there.turn, "side": there.side,
                "at": min(there.at, self.meeting["end"] - 0.01),
                "until": there.until, "quote": there.passage}

    def same(self) -> bool:
        from jobos.server import transcribe

        row = self._store._one("SELECT * FROM meetings WHERE job = ? AND id = ?",
                               (self._job, self._asked.name))
        return row is not None and (
            transcribe.wording(self._store, self._root, dict(row)) == self._asked.wording)

    def other(self) -> Refused:
        return Refused(409, "other_words",
                       f"the transcript of the meeting {self._asked.name} was made again since it "
                       "was read. Read it again, and quote it as it is now")


def _no_transcript(meeting: dict) -> Refused:
    """The refusal of a meeting whose words are not given now. Those of one that may still be going
    on are not, whatever there is of its transcript. Whoever quotes them has read them so far, so
    the refusal does not say that there is no transcript."""
    if meeting["open"]:
        return Refused(409, "no_transcript", f"the meeting {meeting['id']} may still be going on, "
                                             "and its words can be quoted once it is over")
    why = {"waiting": "it waits for one", "running": "one is being made",
           "ready": "what is kept of it cannot be read"}.get(meeting["state"], meeting["reason"])
    return Refused(409, "no_transcript", f"the meeting {meeting['id']} has no transcript now, so "
                                         f"its words cannot be quoted: {why}")


class _Document:
    def __init__(self, store, job: str, asked: _Request, root: Path, when: Clock):
        self._store, self._job, self._asked, self._when = store, job, asked, when
        self._note = self._now()
        if wording_of(self._note["text"]) != asked.wording:
            raise self.other()
        self.columns = {"note": asked.name, "wording": asked.wording}

    def _now(self) -> dict:
        note = self._store.notes.note(self._job, self._asked.name)
        if note["kind"] != "document":
            raise NotesError("other_kind", f"the note {note['id']} is of the kind {note['kind']} "
                                           "and not of the kind document")
        return note

    def find(self, given: dict) -> dict:
        there, day = found(self._note["text"], given["quote"]), given.get("day")
        if there is None:
            raise no_quote_in_document(self._asked.name, self._note["text"], given["quote"])
        return {"place": there[0], "quote": there[1],
                "at": self._note["created"] if day is None else _begins(self._when, day)}

    def same(self) -> bool:
        return self._now()["text"] == self._note["text"]

    def other(self) -> Refused:
        return Refused(409, "other_words",
                       f"the document {self._asked.name} was changed since it was read. Read it "
                       "again, and quote it as it is now")


class _Day:
    def __init__(self, store, job: str, asked: _Request, root: Path, when: Clock):
        self.columns = {"day": asked.name}
        self._at = _begins(when, asked.name)

    def find(self, given: dict) -> dict:
        return {"at": self._at}

    def same(self) -> bool:
        return True


_READ = {"meeting": _Meeting, "document": _Document, "day": _Day}


_COLUMNS = ("job", "id", "kind", "whose", "source", "meeting", "client", "note", "wording", "place",
            "side", "day", "at", "until", "earliest", "writer", "recorded", "changed", "accepted",
            "withdrawn", "quote", "text")

_SAME = """
SELECT * FROM statements AS held
WHERE job = :job AND at >= :at - :off AND COALESCE(earliest, at - :off) <= :at
AND source = :source AND client IS :client AND note IS :note AND day IS :day
AND side IS :side AND quote IS :quote
AND ((kind, whose, text) = (:kind, :whose, :text) OR EXISTS (
    SELECT 1 FROM statement_changes AS was WHERE was.job = held.job AND was.statement = held.id
    AND (was.kind, was.whose, was.text) = (:kind, :whose, :text)))
ORDER BY recorded, id
"""
"""The statements that are the same as another one, as they are now or were before the person
corrected them. Neither the wording nor the place is compared. Both are others once something else
in the source went or came, and what the person withdrew would come back beside itself then. Two
places are told apart without them: in a meeting by the moment and the side, and of a document it is
always the first place of a quote that counts.

`off` is by how many seconds the moment may be another one: `OFF_SECONDS` in a meeting, and none for
a document or a day. The words of a statement that has an `earliest` can turn out to have been said
at any moment from then on, once the recordings of its meeting are heard one by one."""


class Statements:
    """The statements of one server, asked for one job at a time. `store` is the server's records,
    whose one connection and lock everything here goes over. Whether a job exists is for the caller
    to know.

    A statement is given as a dictionary: `id`, `standing` (`accepted` or `unread`), `kind`, `text`,
    `whose` and `writer`; `source` with `meeting`, `client` and `began`, with `document` and
    `title`, or with `day`; `source_now`; `at`, `until`, `side` and `quote`; and `recorded`,
    `changed`, `accepted`, `withdrawn` and `corrected`. `meeting` is the identifier that the meeting
    of that time has now, or the one that it had where there is none any more. `source_now` is
    `same`, `changed` where the source has other words now or none that are given, `gone`, or None
    for a day. `corrected` is when the person corrected it last, or None.
    """

    def __init__(self, store):
        self._store = store

    # Writing

    def write(self, job: str, body: dict, root: Path, when: Clock, person: bool = False) -> dict:
        """Write statements that rest on one source, and note that a meeting was read.

        `body` has the `writer`, one of `WRITERS`; `meeting`, `document` or `day`; for the first two
        the `wording` that was read; the `statements`; and `whole` where the whole meeting was read
        for statements and these are all of them. Each has its `kind`, `text` and `quote`, and
        `whose` where it names somebody. One of the daily pass can also have what the autopilot is
        told of a promise (`taking.SAID`). `at` and `side` say which place of a meeting is meant
        where the same words were said more than once, and `day` from which day on a statement of a
        document holds. With `person` it is the person who writes, which only a command can say: the
        body names no writer then, and what is written is accepted. `root` is the server's data
        directory, and `when` the clock of the job.

        Returns `answers`, one for each statement in their order: `written` or `there` with the
        statement, or `refused` with `error` and `message`. `there` is one that was written before,
        and is given as it is now. Where the person writes what an agent has written, that one is
        `there` and is accepted by it. One that was withdrawn stays withdrawn, whoever writes it
        again. One that is refused costs the others nothing.

        The whole request is refused, and nothing of it is written, with `bad_statement`,
        `unattended`, `no_meeting`, `no_transcript`, `no_note` or `other_kind`; with `other_words`
        where the source has not the words any more that were read, also where they went while the
        quotes were looked for; and with `reading_off` for the daily pass while the setting
        `read_meetings` of the job is off.
        """
        asked = _request(body, person)
        source = _READ[asked.source](self._store, job, asked, root, when)
        drafts: list[dict | Refused] = []
        for given in asked.statements:
            try:
                given = _checked(given, asked.source, rates=asked.writer == "pass")
                drafts.append({**given, **source.find(given)})
            except Refused as refused:
                drafts.append(refused)
        now = self._store.clock()
        row = {**dict.fromkeys(_COLUMNS), "job": job, "source": asked.source, **source.columns,
               "writer": asked.writer, "recorded": now, "changed": now,
               "accepted": now if person else None}
        with self._store.transaction() as db:
            if not source.same():
                raise source.other()
            if asked.writer == "pass" and not self._store.job_settings.all(job)["read_meetings"]:
                raise Refused(409, "reading_off",
                              f"the daily pass reads no meetings of {job} for statements: that is "
                              "a setting of the job, and it is off")
            answers = [{"refused": {"error": draft.code, "message": str(draft)}}
                       if isinstance(draft, Refused) else self._put(db, {**row, **draft})
                       for draft in drafts]
            if asked.whole:
                self._note(db, job, source.meeting, asked.wording, now,
                           bool(answers) and all("refused" in answer for answer in answers))
        return {"answers": answers}

    def _put(self, db: sqlite3.Connection, row: dict) -> dict:
        """Write a statement where it is not there already, and answer with the one that is. The
        person accepts an unread one by writing it. What was `rated` of a new one goes with the line
        that it has on the list, if it is a promise of the person."""
        rated = row.pop("rated")
        off = OFF_SECONDS if row["source"] == "meeting" else 0
        there = db.execute(_SAME, {**row, "off": off}).fetchone()
        if there is None:
            row = {**row, "id": self._free(db, row["job"])}
            db.execute(f"INSERT INTO statements ({', '.join(_COLUMNS)}) "
                       f"VALUES ({', '.join('?' * len(_COLUMNS))})",
                       [row[column] for column in _COLUMNS])
            promises.follow(self._store.tasks, db, row["job"], row["id"], row["recorded"])
            for line in promises.lines_of(db, row["job"], [row["id"]]) if rated else ():
                self._store.taking.judged(db, row["job"], line, rated, row["recorded"])
        elif row["accepted"] and there["accepted"] is None and there["withdrawn"] is None:
            self._change(db, there, row["recorded"], "command", "accepted",
                         accepted=row["accepted"])
        return {"there" if there else "written": self._now(row["job"], (there or row)["id"])}

    @staticmethod
    def _free(db: sqlite3.Connection, job: str) -> str:
        """An identifier that no statement of the job has: `s_` and twelve hexadecimal digits."""
        while True:
            identifier = "s_" + secrets.token_hex(6)
            if db.execute("SELECT 1 FROM statements WHERE job = ? AND id = ?",
                          (job, identifier)).fetchone() is None:
                return identifier

    @staticmethod
    def _note(db: sqlite3.Connection, job: str, meeting: dict, wording: str, now: float,
              refused: bool) -> None:
        """Note that a meeting was read whole. `refused` says that nothing which that gave could be
        taken. One of which something was taken once stays read, whatever comes of it later."""
        held = db.execute("SELECT at, refused FROM statement_readings WHERE job = ? AND client = ? "
                          "AND wording = ?", (job, meeting["client"], wording)).fetchone()
        if refused and held and (not held["refused"] or now - held["at"] <= AGAIN_SECONDS):
            return
        days = (held["refused"] if held else 0) + 1 if refused else 0
        db.execute("INSERT OR REPLACE INTO statement_readings (job, client, first, last, wording, "
                   "at, refused) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (job, meeting["client"], meeting["start"], meeting["end"], wording, now, days))

    # What the person does with one. Each change leaves a line in the record of changes
    # (`jobos.server.changes`), with the identifier of the statement and none of its words, and
    # `way` is the word for who asks. A statement that is already as it is to be is not changed and
    # leaves none, so a request can be sent again.

    def accept(self, job: str, identifiers: list[str], way: str) -> list[str]:
        """Accept these statements. Returns the identifiers of those that were unread. One that is
        accepted already, that is withdrawn or that is not there is passed over."""
        now = self._store.clock()
        with self._store.transaction() as db:
            accepted = [identifier for identifier in dict.fromkeys(identifiers) if db.execute(
                "UPDATE statements SET accepted = ?, changed = ? WHERE job = ? AND id = ? "
                "AND accepted IS NULL AND withdrawn IS NULL", (now, now, job, identifier)).rowcount]
            if len(accepted) == 1:
                changes.made(db, now, way, "statement_accepted", job, accepted[0])
            elif accepted:
                changes.made(db, now, way, "statements_accepted", job, str(len(accepted)))
        return accepted

    def correct(self, job: str, identifier: str, body: dict, way: str) -> dict:
        """Give a statement another `kind`, `text` or `whose`, those of them that `body` has, and
        accept it. Its quote, its source and its times stay. Returns it as it is now. Where it has
        all of this already, it is accepted and nothing else. One that is withdrawn stays so."""
        said = _said(_taken(body, "a correction", ("kind", "text", "whose")))
        if not said:
            raise _bad("there is nothing to correct: give a text, a kind or whose it is")
        now = self._store.clock()
        with self._store.transaction() as db:
            row = self._row(job, identifier)
            accepted = now if row["accepted"] is None else row["accepted"]
            if any(row[key] != value for key, value in said.items()):
                self._change(db, row, now, way, "corrected", accepted=accepted, **said)
            elif row["accepted"] is None:
                self._change(db, row, now, way, "accepted", accepted=accepted)
            return self._now(job, identifier)

    def withdraw(self, job: str, identifier: str, way: str) -> dict:
        """Take a statement out of every list, and keep it. Returns it as it is now."""
        now = self._store.clock()
        with self._store.transaction() as db:
            row = self._row(job, identifier)
            if row["withdrawn"] is None:
                self._change(db, row, now, way, "withdrawn", withdrawn=now)
            return self._now(job, identifier)

    def restore(self, job: str, identifier: str, way: str) -> dict:
        """Bring back a statement that was withdrawn, accepted or unread as it is. Returns it as it
        is now."""
        now = self._store.clock()
        with self._store.transaction() as db:
            row = self._row(job, identifier)
            if row["withdrawn"] is not None:
                self._change(db, row, now, way, "restored", withdrawn=None)
            return self._now(job, identifier)

    def _change(self, db: sqlite3.Connection, row: sqlite3.Row, now: float, way: str, what: str,
                **to: Any) -> None:
        """Write the columns `to` of a statement, and that it was `accepted`, `corrected`,
        `withdrawn` or `restored`. What it was before is kept with that. An accepting is not noted
        there, because `accepted` says when it was. The line that a promise has among the tasks goes
        with it (`jobos.server.promises`)."""
        columns = ", ".join(f"{column} = ?" for column in to)
        db.execute(f"UPDATE statements SET {columns}, changed = ? WHERE job = ? AND id = ?",
                   (*to.values(), now, row["job"], row["id"]))
        if what != "accepted":
            db.execute("INSERT INTO statement_changes (job, statement, at, what, kind, whose, "
                       "text) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (row["job"], row["id"], now, what, row["kind"], row["whose"], row["text"]))
        promises.follow(self._store.tasks, db, row["job"], row["id"], now)
        changes.made(db, now, way, f"statement_{what}", row["job"], row["id"])

    def remove(self, job: str, identifier: str) -> dict:
        """Remove a statement for good, with what it was before. Returns it as it was, with what
        went because it rests on it: the words of replies to colleagues, and what was prepared for
        a meeting (`forgetting.removed`). Only a command can do it, so it leaves no line. Nothing of
        the statement can be read in the files of the records then, once their log is emptied
        (`Store.settle`)."""
        from jobos.server import forgetting     # which imports this module

        with self._store.transaction() as db:
            shown = self._now(job, identifier)
            _remove(db, job, [identifier])
            replied = forgetting.removed(self._store, db, job, stated=[identifier])
        self._store.settle(SETTLE_SECONDS)
        return {**shown, **replied}

    # Reading

    def _row(self, job: str, identifier: str) -> sqlite3.Row:
        row = self._store._one("SELECT * FROM statements WHERE job = ? AND id = ?",
                               (job, identifier))
        if row is None:
            raise Refused(404, "no_statement", f"the job {job} has no statement {identifier}")
        return row

    def _now(self, job: str, identifier: str) -> dict:
        """A statement as it is given."""
        return self._shown(job, [self._row(job, identifier)])[0]

    def one(self, job: str, identifier: str) -> dict:
        """A statement of the job. `changes` has what was done with it, the oldest first: `at` and
        `what`, and the `kind`, `whose` and `text` that it had before."""
        return {**self._now(job, identifier), "changes": [dict(row) for row in self._store._all(
            "SELECT at, what, kind, whose, text FROM statement_changes WHERE job = ? "
            "AND statement = ? ORDER BY rowid", (job, identifier))]}

    def every(self, job: str, withdrawn: bool = False) -> list[dict]:
        """The statements of the job, the newest by their `at` first, and with `withdrawn` also
        those that were withdrawn."""
        only = "" if withdrawn else "AND withdrawn IS NULL "
        return self._shown(job, self._store._all(
            f"SELECT * FROM statements WHERE job = ? {only}ORDER BY at DESC, id DESC", (job,)))

    def listed(self, job: str, words: Iterable[str] = (), kind: str | None = None,
               whose: str | None = None, standing: str | None = None, meeting: dict | None = None,
               document: str | None = None, since: float | None = None, withdrawn: bool = False,
               before: tuple[float, str] | None = None, limit: int | None = None) -> dict:
        """The statements of the job that match, the newest by their `at` first: `statements`,
        `limit` of them at the most, whether there are `more`, and `counts`.

        A statement matches if every one of `words` occurs in its text, in its quote or in the name
        of whose it is, compared as the notes are (`notes.compared`). `whose` is that name, `kind`
        and `standing` are what they are in a statement, `meeting` is one of the job's meetings, and
        `document` the identifier of a note. `since` leaves out what was neither recorded nor
        changed at that moment or later. One that was withdrawn is given with `withdrawn` alone.
        `before` is the `at` and the `id` of a statement, and only those that come behind it are
        given.

        `counts` has for each kind, and for `unread`, how many match whatever `kind`, `standing`,
        `before` and `limit` say. A kind that is none of `KINDS`, which a later JobOS can have
        written, is there where a statement has it.
        """
        query, values = "SELECT * FROM statements WHERE job = ?", [job]
        if not withdrawn:
            query += " AND withdrawn IS NULL"
        if meeting is not None:
            query += " AND client = ? AND at >= ? AND at < ?"
            values += [meeting["client"], meeting["start"], meeting["end"]]
        for condition, value in (("note = ?", document), ("max(recorded, changed) >= ?", since)):
            if value is not None:
                query += f" AND {condition}"
                values.append(value)
        words = [compared(word) for word in words]
        whose = None if whose is None else compared(whose)
        counts = dict.fromkeys((*KINDS, "unread"), 0)
        found: list[sqlite3.Row] = []
        more = False
        with self._store._lock:
            # In the order of the index `statements_by_job_at`, so nothing is sorted, and a row that
            # is not given is dropped before the next one is read.
            rows = self._store._connection.execute(query + " ORDER BY at DESC, id DESC", values)
            try:
                for row in rows:
                    held = [compared(row[key] or "") for key in ("text", "quote", "whose")]
                    if whose not in (None, held[2]) or not all(
                            any(word in one for one in held) for word in words):
                        continue
                    its = "unread" if row["accepted"] is None else "accepted"
                    counts[row["kind"]] = counts.get(row["kind"], 0) + 1
                    counts["unread"] += its == "unread"
                    if (kind not in (None, row["kind"]) or standing not in (None, its)
                            or before is not None and (row["at"], row["id"]) >= before):
                        continue
                    if limit is not None and len(found) == limit:
                        more = True
                    else:
                        found.append(row)
            finally:
                rows.close()
        return {"statements": self._shown(job, found), "more": more, "counts": counts}

    def held(self, job: str) -> dict:
        """What the memory of the job holds: how many `statements` and how many of them are
        `unread`, from how many `meetings`, `documents` and `days`, and how many were `withdrawn`.
        These are in no other number."""
        return dict(self._store._one("""
            SELECT count(*) - count(withdrawn) AS statements,
                   count(CASE WHEN withdrawn IS NULL AND accepted IS NULL THEN 1 END) AS unread,
                   count(withdrawn) AS withdrawn,
                   count(DISTINCT CASE WHEN withdrawn IS NULL THEN meeting END) AS meetings,
                   count(DISTINCT CASE WHEN withdrawn IS NULL THEN note END) AS documents,
                   count(DISTINCT CASE WHEN withdrawn IS NULL AND source = 'day' THEN day END)
                       AS days
            FROM (SELECT source, note, day, accepted, withdrawn, coalesce(
                      (SELECT CASE WHEN "end" > held.at THEN id END FROM meetings AS last
                       WHERE last.job = held.job AND last.client = held.client
                       AND last.start <= held.at ORDER BY last.start DESC LIMIT 1),
                      held.meeting) AS meeting
                  FROM statements AS held WHERE job = ?)
            """, (job,)))

    def document(self, job: str, identifier: str) -> dict:
        """The document that a statement quotes, as it is now: its `title` and its `text`, both
        None where it is gone, and `source_now`. `first` and `last` are the places in the text
        between which the quote stands, and None where it is not the text that was quoted."""
        row = self._row(job, identifier)
        if row["source"] != "document":
            raise Refused(409, "other_kind", f"{identifier} is from no document, and only the "
                                             "passage of a document is given here")
        note = self._store._one("SELECT title, text FROM notes WHERE job = ? AND id = ?",
                                (job, row["note"]))
        if note is None:
            return {"title": None, "text": None, "first": None, "last": None, "source_now": "gone"}
        if wording_of(note["text"]) != row["wording"]:
            return {**dict(note), "first": None, "last": None, "source_now": "changed"}
        return {**dict(note), "first": row["place"], "last": row["place"] + len(row["quote"]),
                "source_now": "same"}

    def _shown(self, job: str, rows: Iterable[sqlite3.Row]) -> list[dict]:
        """Statements as they are given."""
        from jobos.server import meetings, transcribe

        corrected = {row["statement"]: row["at"] for row in self._store._all(
            "SELECT statement, at FROM statement_changes WHERE job = ? AND what = 'corrected' "
            "ORDER BY rowid", (job,))}

        @functools.cache
        def document(identifier: str) -> tuple[str | None, str | None]:
            """The title and the wording that a document has now, None twice where it is gone."""
            note = self._store._one("SELECT title, text FROM notes WHERE job = ? AND id = ?",
                                    (job, identifier))
            return (note["title"], wording_of(note["text"])) if note else (None, None)

        shown: list[dict] = []
        wordings: dict[str, str | None] = {}
        began: dict[str, int] = {}
        for row in rows:
            meeting = title = now = None
            if row["source"] == "meeting":
                meeting = self._store._one(
                    "SELECT * FROM meetings WHERE job = ? AND client = ? AND start <= ? "
                    'AND "end" > ?', (job, row["client"], row["at"], row["at"]))
                if meeting is not None and meeting["id"] not in wordings:
                    # The records lie in the server's data directory (`run.store_path`).
                    wordings[meeting["id"]] = transcribe.wording(
                        self._store, self._store.path.parent, dict(meeting))
                    began[meeting["id"]] = meetings.told(self._store, dict(meeting))["began"]
                now = ("gone" if meeting is None else
                       "same" if wordings[meeting["id"]] == row["wording"] else "changed")
            elif row["source"] == "document":
                title, wording = document(row["note"])
                now = ("gone" if wording is None else
                       "same" if wording == row["wording"] else "changed")
            shown.append({
                "id": row["id"], "standing": "unread" if row["accepted"] is None else "accepted",
                "kind": row["kind"], "text": row["text"], "whose": row["whose"],
                "writer": row["writer"], "source": row["source"],
                "meeting": meeting["id"] if meeting else row["meeting"], "client": row["client"],
                "began": began[meeting["id"]] if meeting else None,
                "document": row["note"], "title": title, "day": row["day"], "source_now": now,
                "at": row["at"], "until": row["until"], "side": row["side"], "quote": row["quote"],
                "recorded": row["recorded"], "changed": row["changed"],
                "accepted": row["accepted"], "withdrawn": row["withdrawn"],
                "corrected": corrected.get(row["id"])})
        return shown

    def marked(self, job: str, meetings: list[dict]) -> list[dict]:
        """The job's `meetings`, as `Notes.marked` gives them, each with what is known of its
        statements in two more keys.

        `statements` is `none` where nobody has read the meeting for statements, `read` where the
        words that it has now were read, `older` where others were, and `refused` where nothing that
        a reading gave could be taken.

        `to_read` says whether the daily pass is to read it. While the setting `read_meetings` of
        the job is on, that is a meeting whose first words were said after it was turned on
        (`_first_words`), whose words are given and whose record is current. One that was read is
        not read again, and one of which nothing could be taken is read once more, on another day.
        Of all these it is the `READ_MEETINGS` shortest, and no more of them than last
        `READ_SECONDS` together, so that a run comes to an end.
        """
        # A list can have hundreds of meetings and as many readings. Most of the meetings were read
        # with the words that they have now, and a pairing has one reading of a wording, so that one
        # is looked up. Any other meeting is held against those readings of its pairing alone that
        # begin before its end and not too early to reach it.
        read: dict[tuple[str, str], sqlite3.Row] = {}
        readings: dict[str, tuple[list[int], list[sqlite3.Row]]] = {}
        longest = 0
        for one in self._store._all("SELECT client, first, last, wording, at, refused "
                                    "FROM statement_readings WHERE job = ? ORDER BY first", (job,)):
            client, first, last, wording, _, refused = one
            if not refused:
                read[client, wording] = one
            firsts, its = readings.setdefault(client, ([], []))
            firsts.append(first)
            its.append(one)
            longest = max(longest, last - first)
        settings, now = self._store.job_settings, self._store.clock()
        on = settings.changed(job, "read_meetings") if settings.all(job)["read_meetings"] else None
        marked, waiting = [], []
        for meeting in meetings:
            one = read.get((meeting["client"], meeting["wording"]))
            if one is not None and _is_of(one, meeting):
                marked.append({**meeting, "statements": "read", "to_read": False})
                continue
            its = []
            if meeting["client"] in readings:
                firsts, its = readings[meeting["client"]]
                its = [one for one in its[bisect_right(firsts, meeting["start"] - longest):
                                          bisect_left(firsts, meeting["end"])]
                       if _is_of(one, meeting)]
            state = ("none" if not its else "refused" if all(one["refused"] for one in its) else
                     "older")
            marked.append({**meeting, "statements": state, "to_read": False})
            # A meeting that goes on, or of which a file waits to be heard, has a wording as well,
            # for its words so far.
            whole = meeting.get("transcript", "ready") == "ready" and not meeting.get("so_far")
            # Words are looked up only of a meeting that was going on when the setting was turned
            # on. No word lies before the start of its meeting.
            if (on is not None and meeting["end"] > on and meeting["record"] == "current"
                    and meeting["wording"] is not None and whole
                    and (state == "none" or state == "refused"
                         and sum(one["refused"] for one in its) == 1
                         and now - its[0]["at"] > AGAIN_SECONDS)
                    and (meeting["start"] > on or self._first_words(job, meeting) > on)):
                waiting.append(marked[-1])

        def length(meeting: dict) -> int:
            return meeting["end"] - meeting["start"]

        left = READ_SECONDS
        for meeting in sorted(waiting, key=length)[:READ_MEETINGS]:
            left -= length(meeting)
            meeting["to_read"] = left >= 0
        return marked

    def _first_words(self, job: str, meeting: dict) -> float:
        """The moment at which the first words of a meeting were said. A meeting begins with a quiet
        period, so that is some minutes after its start.

        Its start stands for it where nobody said a word, and where the transcript was made as a
        whole. The times of such a one run late, and it is from before there was the setting that
        this is asked for."""
        kept = self._store.heard.transcript({**meeting, "job": job, "sound": meeting.get("input")})
        return kept["turns"][0]["start"] if kept and kept["turns"] else meeting["start"]
