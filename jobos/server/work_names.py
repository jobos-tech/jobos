"""Who may give the time of a day its names, who may put it elsewhere, and what is refused in which
words.

`jobos.server.work` keeps the pieces of work and reads them, and this writes them. Who writes is one
of `WRITERS`:

- `person`, by a command or on the page: everything, also over what an agent wrote.
- `pass`, the daily pass that JobOS made: names for time that has none, while the setting
  `name_work` of the job is on. It changes nothing that is there, whoever wrote it. What it left
  without a name it can still name: a model can give its names in several calls, and the first of
  them says of all the rest that it was left.
- `chat` and `mcp`, an agent that the person talks to: the same without that setting, and changes
  to what an agent wrote. What the person did stays as it is.
- `unattended`, every other scheduled run: nothing.

Each function makes one change in one transaction, whole or not at all. The recordings are looked
at in that transaction too. A deletion that came between the two would find no name for the time
that it takes, and leave the one that is written afterward.

Time that is given to a piece has to be recorded, because a length that no recording shows could be
checked by nobody. It need not count yet: whoever puts a quarter of an hour into a piece in which
nothing happened on the screen says that he was reading.

A piece goes with its last minute, wherever that is put, and a sentence with the last minute of its
day. Neither would be found by a deletion later. So an agent cannot take that minute where the title
or the sentence is the person's.

Each change leaves a line in the record of changes (`jobos.server.changes`), with the number of a
piece or with a day, and never with a title or a sentence. `way` is the word for who asks. Where
everything is already as it is to be nothing is written and no line is left, so a request can be
sent again. What an agent wrote becomes the person's own where he says the same.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable

from jobos.server import changes, text_search, work, work_cut
from jobos.server.clock import Clock
from jobos.server.notes import compared
from jobos.server.refused import Refused
from jobos.server.store import Store

WRITERS = ("person", "pass", "chat", "mcp", "unattended")
"""Who can write a name, or ask to."""

NEW = 12
"""How many new pieces of work agents can begin for one day."""

TITLE_WORDS, TITLE_LIMIT, SENTENCE_LIMIT = 8, 60, 300
"""How many words and characters a title has at the most, and how many characters a sentence."""

MINUTE = 60

_ENTRY = {"times", "piece", "title", "sentence"}

_NO_TEXT = re.compile("[\0\ud800-\udfff]")
"""A NUL, and half of a surrogate pair, which JSON can spell and the records cannot hold."""


def name(store: Store, job: str, writer: str, day: date, names: list[dict], left: list[list],
         by: Clock, settings: dict, now: float, way: str) -> list[dict]:
    """Give time of a day the names that an agent has for it, and say what became of each.

    An entry of `names` has `times`, the parts that it is about as `[client, from, to]`, either
    `piece`, the number of the piece that they belong to, or `title` for a new one, and it can have
    `sentence`, what was done of that piece on this day. A sentence takes the place of the one that
    an agent wrote for the piece and the day before.

    `left` has the parts that the daily pass was shown and gave no name, in the same form. They are
    noted, so that they are not given to it again. What has a name by now, is not recorded any more
    or was not read is passed over, but for time that is named by its windows (`titled` in
    `work_cut.cut`).

    The answer has for each entry, at its place, `{"named": number}`, with `"new": True` for a piece
    that was begun, or `{"refused": code, "message": sentence}`. An entry that is refused leaves
    nothing and costs the others nothing. As a whole a request is refused with `naming_off`,
    `unattended` and `bad_work`."""
    _may_write(writer)
    with store.transaction() as db:
        store.job(job)
        if writer == "pass" and not store.job_settings.all(job)["name_work"]:
            raise Refused(403, "naming_off",
                          "The daily pass does not name the work of this job. "
                          f"`jobos server job set {job} --name-work on` has it do so.")
        change = _Change(store, db, job, writer, by, now, way)
        seen = change.look(day, settings)
        if not seen.has(left):
            raise _bad(f"`left` is a list of times, each `[client, from, to]`: whole minutes of "
                       f"{day}")
        if left and writer != "pass":
            raise _bad("Only the daily pass says what it left without a name.")
        answers: list[dict] = []
        named: set[int] = set()
        for entry in names:
            try:
                answers.append(change.name(entry, seen, named))
            except Refused as refused:
                answers.append({"refused": refused.code, "message": str(refused)})
        if named:
            change.note("work_named", day)
        change.leave(left, seen)
    return answers


def set_piece(store: Store, job: str, writer: str, piece: int, by: Clock, now: float, way: str, *,
              title: str | None = None, counts: bool | None = None, day: date | None = None,
              sentence: str | None = None) -> None:
    """Give a piece another `title`, say whether it `counts` as work, or give it another `sentence`
    for a `day`. An empty sentence takes the one away that is there."""
    _may_change(writer)
    if (title, counts, sentence) == (None, None, None) or (day is None) != (sentence is None):
        raise _bad("A piece of work is given another title, another sentence for a day, or is said "
                   "to be work or none.")
    with store.transaction() as db:
        store.job(job)
        change = _Change(store, db, job, writer, by, now, way)
        row = store.work.one(db, job, piece)
        if title is not None:
            change.rename(row, _title(title, writer))
        if counts is not None:
            change.count(row, counts)
        if sentence is not None:
            change.tell(piece, _Day(day, *by.day(day)), _sentence(sentence))


def join(store: Store, job: str, writer: str, piece: int, into: int | None, now: float,
         way: str) -> None:
    """Have a piece count to another one, `into`, on every day, or with None to itself again. What
    was joined to it goes with it."""
    _may_change(writer)
    with store.transaction() as db:
        store.job(job)
        row, end = store.work.one(db, job, piece), into
        while end is not None:
            if end == piece:
                raise _bad("A piece of work cannot be joined to itself." if into == piece else
                           f"Piece {into} is joined to {piece} already, so {piece} cannot be "
                           "joined to it.")
            end = store.work.one(db, job, end)["part_of"]
        if row["part_of"] == into and (writer != "person" or row["joined"] in (None, "person")):
            return
        if writer != "person" and row["joined"] == "person":
            raise _persons()
        db.execute("UPDATE work SET part_of = ?, joined = ?, changed = ? WHERE id = ?",
                   (into, writer, now, piece))
        changes.made(db, now, way, "work_parted" if into is None else "work_joined", job,
                     str(piece))


def put(store: Store, job: str, writer: str, times: list[tuple[int, int]], by: Clock,
        settings: dict, now: float, way: str, *, piece: int | None = None,
        title: str | None = None, out: bool = False, again: bool = False,
        sentence: str = "") -> tuple[int | None, list[dict]]:
    """Put time of one day into a `piece`, into a new one with a `title`, `out` of every piece, or
    `again` to what has no name, so that the daily pass can name it. `times` are its parts, each
    from one moment to another. Returns the piece that has the time then, and what other pieces lost
    by it.

    The person sees a list that was made before this, and somebody can have named a part of the time
    since. So each piece that lost some is told with its `id`, its `title`, the piece to which it
    `counts_to`, or itself, the `minutes` that it lost, and whether it has `ended`, because no time
    of it is left on any day. Those that have ended come first, and then the one that lost the most.

    With a `sentence` the piece says that of the day from now on. The one that it had went with its
    last minute there, so whoever gives the time back gives this back too.

    Time that the person takes out of a piece remembers it (`was`), because an agent is shown what
    he corrected."""
    _may_change(writer)
    if (piece is not None) + (title is not None) + bool(out) + bool(again) != 1:
        raise _bad("Time is put into one piece, into a new one with a title, out of every piece, "
                   "or again to what has no name.")
    if sentence and (out or again):
        raise _bad("Time that is put into no piece has no sentence.")
    if title is not None:
        title = _title(title, writer)
    moments = [moment for one in times for moment in one]
    with store.transaction() as db:
        store.job(job)
        change = _Change(store, db, job, writer, by, now, way)
        day, _, last = work.of_day(by, moments[0]) if moments else (date.min, 0, 0)
        if (not moments or moments[-1] > last or moments != sorted(moments)
                or any(first == until for first, until in times)
                or any(moment % MINUTE for moment in moments)):
            raise _bad("Time is put as the parts of one day, in their order, each from one whole "
                       "minute to a later one.")
        seen = change.look(day, settings)
        if piece is not None:
            store.work.one(db, job, piece)
        if title is not None:
            change.is_new(title)
            change.may_begin(seen)
        minutes, held = change.recorded(times, seen), change.held(seen)
        change.may_take(minutes, held, None if out else piece or 0)
        change.may_empty(minutes, held, piece, seen)
        if title is not None:
            piece = change.begin(title, minutes)
        before = work.pieces_of(db, job)
        lost = change.give(minutes, held, piece, seen, keep=not again)
        left = work.pieces_of(db, job)
        if lost and piece is not None:
            change.note("work_put", piece)
        elif set(lost) == {None}:
            change.note("work_left", day)
        else:
            for one in sorted(set(lost) - {None}):
                change.note("work_taken", one)
        if sentence := _sentence(sentence):
            change.tell(piece, seen, sentence)
    took = [{"id": one, "title": before[one]["title"], "counts_to": before[one]["counts_to"],
             "minutes": lost[one], "ended": one not in left}
            for one in lost if one not in (None, piece)]
    return piece, sorted(took, key=lambda one: (not one["ended"], -one["minutes"], one["id"]))


# What is refused before anybody looks at the records

def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_work", sentence)


def _persons(what: str = "this", way_on: str = "") -> Refused:
    return Refused(403, "persons",
                   f"The person has set {what} himself, and no agent changes it. He can do so in "
                   "the view Work of JobOS's page, or with `jobos server piece`."
                   + f" {way_on}" * bool(way_on))


def _not_recorded(first: str, until: str) -> Refused:
    return Refused(409, "not_recorded",
                   f"Nothing is recorded from {first} to {until}, or it was deleted since. JobOS "
                   "counts only what was recorded.")


def _may_write(writer: str) -> None:
    if writer not in WRITERS:
        raise _bad(f"writer is one of {', '.join(WRITERS)}")
    if writer == "unattended":
        raise Refused(403, "unattended",
                      "JobOS takes names from the person, from a chat and from its own daily pass. "
                      "This run is none of these, or Hermes did not say what it is, so nothing was "
                      "written")


def _may_change(writer: str) -> None:
    _may_write(writer)
    if writer == "pass":
        raise _bad("The daily pass gives names to time that has none, and changes nothing.")


def _title(given: str, writer: str) -> str:
    """A title as it is kept. Refuses what is none. Only an agent has a word `sentence` to be told
    of."""
    title = " ".join(given.split())
    if (not title or len(title) > TITLE_LIMIT or len(title.split()) > TITLE_WORDS
            or len(given.strip().splitlines()) > 1 or title[-1] in ".!?…"
            or _NO_TEXT.search(title)):
        shown = _NO_TEXT.sub("?", title[:TITLE_LIMIT] + "…" * (len(title) > TITLE_LIMIT))
        raise Refused(400, "bad_title",
                      f"`{shown}` is not a title. A title is two to eight words for what was "
                      "worked on, such as `Booking rules for returns`, without a period at its "
                      "end." + " What was done belongs into `sentence`." * (writer != "person"))
    return title


def _sentence(given: str) -> str:
    """A sentence as it is kept, an empty one for none. Refuses what is too long for one."""
    sentence, lines = " ".join(given.split()), len(given.strip().splitlines())
    if _NO_TEXT.search(sentence):
        raise Refused(400, "bad_sentence", "The sentence holds a NUL or half of a surrogate pair, "
                                           "which is no text.")
    if lines > 1 or len(sentence) > SENTENCE_LIMIT:
        much = (f"{lines} lines, and one is the most" if lines > 1 else
                f"{len(sentence)} characters, and {SENTENCE_LIMIT} are the most")
        raise Refused(400, "bad_sentence",
                      f"The sentence has {much}. Say in one what was done and where it stood.")
    return sentence


def _entry(given: Any, day: _Day,
           writer: str) -> tuple[list[list], int | None, str | None, str]:
    """An entry of an agent: its times, the piece or the title, and the sentence. A key whose value
    is None counts as one that is left out."""
    entry = ({key: value for key, value in given.items() if value is not None}
             if isinstance(given, dict) else {})
    times, piece, title = entry.get("times"), entry.get("piece"), entry.get("title")
    sentence = entry.get("sentence", "")
    if (times in (None, []) or not set(entry) <= _ENTRY or (piece is None) == (title is None)
            or type(piece) not in (int, type(None)) or not isinstance(title, str | None)
            or not isinstance(sentence, str)):
        raise _bad("Give either `piece` or `title` with the stretches that belong to it.")
    if not day.has(times):
        raise _bad(f"A time is `[client, from, to]`: whole minutes of {day.day}, in seconds since "
                   "1970.")
    return times, piece, title if title is None else _title(title, writer), _sentence(sentence)


# The change itself. A minute is known by the moment at which it begins.

@dataclass(frozen=True)
class _Day:
    """A day, which goes from `first` up to `last`. Where somebody has looked at what was recorded
    `asked` is what `text_search.asked` gives for it, and `spoken` has the pairing that speaks for
    each minute."""

    day: date
    first: int
    last: int
    asked: dict = field(default_factory=dict)
    spoken: dict[int, str] = field(default_factory=dict)

    def has(self, times: Any) -> bool:
        """Whether these are times of this day in the form in which an agent gives them."""
        return isinstance(times, list) and all(
            isinstance(one, list) and len(one) == 3 and isinstance(one[0], str)
            and type(one[1]) is type(one[2]) is int and self.first <= one[1] < one[2] <= self.last
            and one[1] % MINUTE == one[2] % MINUTE == 0 for one in times)


@dataclass(frozen=True)
class _Change:
    """A change of the names of a job, in the transaction `db` that makes it. Whatever is to be
    refused is asked for before the first word is written."""

    store: Store
    db: sqlite3.Connection
    job: str
    writer: str
    by: Clock
    now: float
    way: str

    def note(self, what: str, name: int | date) -> None:
        """Leave a line in the record of changes."""
        changes.made(self.db, self.now, self.way, what, self.job, str(name))

    def look(self, day: date, settings: dict) -> _Day:
        first, last = self.by.day(day)
        asked = text_search.asked(self.store, self.job, settings, first, last, self.now)
        return _Day(day, first, last, asked, {
            minute: client for client, begins, ends in work_cut.spoken(asked)
            for minute in range(begins, ends, MINUTE)})

    def held(self, day: _Day) -> dict[int, dict]:
        """The row that has each minute of a day, for those that have one."""
        return {minute: row
                for row in self.store.work.rows(self.db, self.job, day.first, day.last)
                for minute in range(row["start"], row["until"], MINUTE)}

    def _clock(self, moment: int) -> str:
        return self.by.written(moment, "%H:%M")

    # What is refused

    def recorded(self, times: Iterable[tuple[int, int]], day: _Day) -> dict[int, str]:
        """The minutes of these times, each with the pairing that speaks for it."""
        minutes = sorted({minute for first, until in times
                          for minute in range(first, until, MINUTE)})
        missing = _runs({minute: None for minute in minutes if minute not in day.spoken})
        if missing:
            _, first, until = missing[0]
            raise _not_recorded(self._clock(first), self._clock(until))
        return {minute: day.spoken[minute] for minute in minutes}

    def may_name(self, times: Iterable[list], day: _Day) -> None:
        """Refuses times, each `[client, from, to]`, of which that pairing has no recording. It had
        one when an agent was shown the words, and a person has deleted it since. Another computer
        can have recorded the same minutes and still have them."""
        has = work_cut.recorded(day.asked)
        for client, begins, ends in times:
            if gone := _runs({minute: None for minute in range(begins, ends, MINUTE)
                              if (client, minute) not in has}):
                raise _not_recorded(*map(self._clock, gone[0][1:]))

    def counted(self, piece: int, first: int, last: int) -> list[list]:
        """The time from `first` up to `last` that counts to a piece, as `[client, from, to]`: its
        own, and that of every one that was joined to it. What is said of the piece is said of all
        of it."""
        return [[row["client"], max(row["start"], first), min(row["until"], last)]
                for row in self.store.work.rows(self.db, self.job, first, last)
                if piece in (row["work"], row["counts_to"])]

    def may_take(self, minutes: dict[int, str], held: dict[int, dict], piece: int | None,
                 named: Iterable[int] = ()) -> None:
        """Refuses time that this writer may not put into a piece, or with None out of every one. A
        piece that is not there yet is 0. `named` are the minutes that this very request has given a
        name: a later entry of it could take the last of them out of the piece that it has just
        begun."""
        for minute in minutes:
            row = held.get(minute)
            if row is None:
                continue
            its_own = row["work"] is None and row["writer"] == "pass"
            if minute in named or self.writer == "pass" and not its_own:
                raise self._has_name(minute, row)
            his = self.writer != "person" and row["writer"] == "person"
            if his and not self._is_so(row, piece):
                raise _persons(f"the time from {self._clock(minute)}")

    def may_empty(self, minutes: dict[int, str], held: dict[int, dict], piece: int | None,
                  day: _Day) -> None:
        """Refuses an agent to put these minutes into a piece, or with None into none that is there,
        where another piece would lose its last time of the day and words of the person's with it:
        his sentence for that day, or his title, if the piece has no other day. What else he has
        said of a piece, that it is no work or that it is joined, goes with it."""
        if self.writer == "person":
            return
        # A row can go over midnight, and `held` has all of its minutes.
        stay = {row["work"] for minute, row in held.items()
                if day.first <= minute < day.last and minute not in minutes}
        for one in sorted({held[minute]["work"] for minute in minutes if minute in held}
                          - stay - {None, piece}):
            self.may_tell(one, day, "The sentence goes with the last time that the piece has on "
                                    "this day, so leave that time where it is.")
            if (self.store.work.one(self.db, self.job, one)["writer"] == "person"
                    and not self._has(one, 0, day.first)
                    and not self._has(one, day.last, work.LATEST)):
                raise _persons(f"the title of piece {one}", "The piece goes with the last of its "
                               "time, so leave that time where it is.")

    def may_tell(self, piece: int, day: _Day, way_on: str) -> None:
        """Refuses an agent what would take the person's sentence of a day from a piece. `way_on`
        is what it can do instead."""
        told = self.told(piece, day)
        if told and told["writer"] == "person" != self.writer:
            raise _persons(f"the sentence of piece {piece} for this day", way_on)

    def _has_name(self, minute: int, row: dict) -> Refused:
        if row["counts_to"] is not None:
            title = self.store.work.one(self.db, self.job, row["counts_to"])["title"]
            said = f"has a name by now: {row['counts_to']}, `{title}`"
        else:
            said = "was taken out of every piece"
        return Refused(409, "named", f"The time from {self._clock(minute)} {said}. Leave it out.")

    def is_new(self, title: str, piece: int | None = None) -> None:
        """Refuses a title that another piece has or had, for `piece` or for one that is begun. One
        that counts to the same piece as this one is no other. The number of the other one is in
        `piece` of the refusal too: a page and a command name it to the person each in its own
        way."""
        pieces = work.pieces_of(self.db, self.job)
        for number, other in pieces.items():
            now = _same(other["title"], title)
            if (piece is not None and other["counts_to"] == pieces[piece]["counts_to"]
                    or not (now or _same(other["was"], title))):
                continue
            if self.writer != "person":
                said = (f"Piece {number} has this title already: `{other['title']}`." if now else
                        f"Piece {number} had this title before, and is called `{other['title']}` "
                        "now.")
                way_on = "Give its number if this goes on with it, or another title."
            else:
                said = ("A piece with this title is there already." if now else
                        "A piece had this title before.")
                way_on = ("The time can be put into it." if piece is None else
                          "The two can be made one.")
            raise Refused(409, "title_known", f"{said} {way_on}", piece=number)

    def may_begin(self, day: _Day) -> None:
        """Refuses one more piece than agents can begin for a day. One that the person has renamed
        was still begun by an agent."""
        begun = [json.loads(row["rests"])[0][1] for row in self.db.execute(
            "SELECT rests FROM work WHERE job = ? AND (writer != 'person' OR was IS NOT NULL)",
            (self.job,))]
        if self.writer != "person" and sum(day.first <= one < day.last for one in begun) >= NEW:
            raise Refused(409, "too_many",
                          "Twelve new pieces of work were begun for this day already. Put what is "
                          "left into one of these or of the earlier ones, or leave it without a "
                          "name.")

    def told(self, piece: int, day: _Day) -> dict | None:
        """The sentence that a piece has for a day. There can be two of a day after a change of the
        job's time zone, and then it is the person's, which no agent changes."""
        row = self.db.execute("SELECT * FROM work_sentences WHERE work = ? AND at >= ? AND at < ? "
                              "ORDER BY writer = 'person' DESC, at",
                              (piece, day.first, day.last)).fetchone()
        return row and dict(row)

    # What is written

    def name(self, given: Any, day: _Day, named: set[int]) -> dict:
        """Write an entry of an agent, and say what became of it."""
        times, piece, title, sentence = _entry(given, day, self.writer)
        if piece is not None:
            self.store.work.one(self.db, self.job, piece)
        else:
            self.is_new(title)
            self.may_begin(day)
        minutes, held = self.recorded((one[1:] for one in times), day), self.held(day)
        self.may_name(times, day)
        self.may_take(minutes, held, piece or 0, named)
        self.may_empty(minutes, held, piece, day)
        if sentence and piece is not None:
            self.may_tell(piece, day, "Without `sentence` the time is taken.")
        new = {"new": True} if piece is None else {}
        if piece is None:
            piece = self.begin(title, minutes, times)
        self.give(minutes, held, piece, day)
        if sentence:
            self.say(piece, day, sentence, [*times, *self.counted(piece, day.first, day.last)])
        named.update(minutes)
        return {"named": piece, **new}

    def rename(self, row: dict, title: str) -> None:
        """Give a piece another title. It rests on all the time that counts to the piece, and on
        that for which the one before was given: it was made from that one. The one before is kept
        beside it, but not where some of its time was deleted: the deletion has told the person to
        give another title, so that these words go."""
        his = row["writer"] == "person"
        if title == row["title"] and (his or self.writer != "person"):
            return
        if his and self.writer != "person":
            raise _persons()
        self.is_new(title, row["id"])
        was = row["title"] if self.writer == "person" and not his else row["was"]
        rests, gone = json.loads(row["rests"]), text_search.deleted(self.store, self.job)
        # The minute in which a deletion ended counts, as it does for the deletion
        # (`work.gone_with`).
        lost = any(begins <= last and first < ends
                   for client, begins, ends in rests for first, last in gone.get(client, ()))
        if lost or _same(was, title):
            was = None
        self.db.execute(
            "UPDATE work SET title = ?, was = ?, writer = ?, rests = ?, changed = ? WHERE id = ?",
            (title, was, self.writer, _rests(self.counted(row["id"], 0, work.LATEST), rests),
             self.now, row["id"]))
        self.note("work_renamed", row["id"])

    def count(self, row: dict, counts: bool) -> None:
        """Say whether a piece is work."""
        if counts == bool(row["counts"]) and (self.writer != "person"
                                              or row["counted"] in (None, "person")):
            return
        if self.writer != "person" and row["counted"] == "person":
            raise _persons()
        self.db.execute("UPDATE work SET counts = ?, counted = ?, changed = ? WHERE id = ?",
                        (counts, self.writer, self.now, row["id"]))
        self.note("work_counted" if counts else "work_uncounted", row["id"])

    def tell(self, piece: int, day: _Day, sentence: str) -> None:
        """Give a piece another sentence for a day, or with an empty one none. Where it has no time
        of its own on that day the sentence is that of the first piece that was joined to it and has
        some, because it tells of that time and goes with it when the two are taken apart."""
        its = [row["work"] for row in self.store.work.rows(self.db, self.job, day.first, day.last)
               if piece in (row["work"], row["counts_to"])]
        if not its:
            raise _bad(f"Piece {piece} has no time on {day.day}, so there is nothing of which a "
                       "sentence could tell.")
        times = self.counted(piece, day.first, day.last)
        piece = piece if piece in its else its[0]
        told = self.told(piece, day) or {"text": "", "writer": self.writer}
        his = told["writer"] == "person"
        if sentence == told["text"] and (his or self.writer != "person"):
            return
        if his and self.writer != "person":
            raise _persons()
        self.say(piece, day, sentence, times)
        self.note("work_told", piece)

    def leave(self, left: list[list], day: _Day) -> None:
        """Note time that the daily pass left without a name, each part by itself."""
        for one in left:
            about = work_cut.about(day.asked, [one])
            if about["words"] == "unread" and not about.get("titled"):
                continue
            held = self.held(day)
            self.give({minute: day.spoken[minute] for minute in range(*one[1:], MINUTE)
                       if minute in day.spoken and minute not in held}, held, None, day)

    def begin(self, title: str, minutes: dict[int, str], shown: Iterable[list] = ()) -> int:
        """Begin a piece of work with a title that is given for these minutes."""
        return self.db.execute(
            "INSERT INTO work (job, title, writer, rests, made, changed) VALUES (?, ?, ?, ?, ?, ?)",
            (self.job, title, self.writer, _rests(_runs(minutes), shown), self.now,
             self.now)).lastrowid

    def say(self, piece: int, day: _Day, sentence: str, shown: Iterable[list] = ()) -> None:
        """Write the sentence of a piece for a day, in the place of the one that is there. It rests
        on all the time that the piece has on that day, because that is what it tells of. With an
        empty one there is none afterward."""
        its = [[row["client"], max(row["start"], day.first), min(row["until"], day.last)]
               for row in self.store.work.rows(self.db, self.job, day.first, day.last)
               if row["work"] == piece]
        self.db.execute("DELETE FROM work_sentences WHERE work = ? AND at >= ? AND at < ?",
                        (piece, day.first, day.last))
        if sentence:
            self.db.execute("INSERT INTO work_sentences VALUES (?, ?, ?, ?, ?, ?)",
                            (piece, its[0][1], _rests(its, shown), sentence, self.writer, self.now))

    def give(self, minutes: dict[int, str], held: dict[int, dict], piece: int | None, day: _Day,
             keep: bool = True) -> Counter[int | None]:
        """Have these minutes belong to a piece, or with None to none, and with `keep` off have no
        row at all. What a row keeps of its time stays as it was. The answer has how many minutes
        each piece loses, and None for minutes that were in none. It is empty where nothing
        changes."""
        changed = {minute: client for minute, client in minutes.items()
                   if (not self._is_so(held.get(minute), piece) if keep else minute in held)}
        spans = [span for _, *span in _runs(dict.fromkeys(changed))]
        rows = {held[minute]["start"]: held[minute] for minute in changed if minute in held}
        for row in rows.values():
            work.shorten(self.db, self.job, row["start"],
                         work.overlap(spans, row["start"], row["until"]))
        if keep:
            its = {minute: (client, self._taken_from(held.get(minute), piece))
                   for minute, client in changed.items()}
            self.db.executemany("INSERT INTO work_times VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                (self.job, first, until, client, piece, self.writer, was, self.now)
                for (client, was), first, until in _runs(its)])
        for lost in {row["work"] for row in rows.values()} - {None, piece}:
            self._lost_time(lost, day)
        return Counter(held[minute]["work"] if minute in held else None for minute in changed)

    def _is_so(self, row: dict | None, piece: int | None) -> bool:
        """Whether a minute is already where it is to be. Time that an agent put there can still
        become the person's own."""
        if row is None or row["work"] != piece:
            return False
        if self.writer == "person":
            return row["writer"] == "person"
        return piece is not None or row["writer"] != "pass"

    def _taken_from(self, row: dict | None, piece: int | None) -> int | None:
        """The piece out of which the person takes a minute: the one that an agent had put it into,
        however often he has put it elsewhere since."""
        if self.writer != "person" or row is None:
            return None
        was = row["was"] if row["writer"] == "person" else row["work"]
        return was if was != piece else None

    def _has(self, piece: int, first: int, last: int) -> bool:
        """Whether a piece has time of its own from `first` up to `last`."""
        return self.db.execute(
            "SELECT 1 FROM work_times WHERE job = ? AND work = ? AND start < ? AND until > ?",
            (self.job, piece, last, first)).fetchone() is not None

    def _lost_time(self, piece: int, day: _Day) -> None:
        """See to a piece of which time of a day was put elsewhere."""
        if not self._has(piece, 0, work.LATEST):
            work.end(self.db, [piece])
        elif not self._has(piece, day.first, day.last):
            self.db.execute("DELETE FROM work_sentences WHERE work = ? AND at >= ? AND at < ?",
                            (piece, day.first, day.last))


def _runs(minutes: dict[int, Any]) -> list[list]:
    """Minutes, which come in the order of time, as `[value, from, to]`: those together that follow
    each other and have the same value."""
    runs: list[list] = []
    for minute, value in minutes.items():
        if runs and runs[-1][0] == value and runs[-1][2] == minute:
            runs[-1][2] += MINUTE
        else:
            runs.append([value, minute, minute + MINUTE])
    return runs


def _same(title: str | None, other: str) -> bool:
    """Whether two titles have the same words, compared as the search compares them."""
    return compared(title or "").split() == compared(other).split()


def _rests(times: list[list], shown: Iterable[list]) -> str:
    """For which time a name is given, as the records keep it. `shown` is what the agent was shown.
    Another computer can speak for a part of it by now, because more of its pictures were read
    since, and the name rests on both: it came from the words on the first."""
    return json.dumps(sorted({tuple(one) for one in (*times, *shown)}, key=lambda one: one[1:]))
