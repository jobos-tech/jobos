"""What a reply rests on: whether the words are there on which an agent says that its reply rests.

An agent that drafts a reply to a colleague names each thing that it has it from, with a quote. No
program can tell whether the reply is right. What one can tell is whether these words stand where
they are said to stand, and `look_up` does. A reply with a quote that is not there is refused.

A quote is compared word by word, by the rules of `jobos.server.statements`: case, signs and the
breaks of lines do not count, and every word does. It is looked for in one place alone, by where
the agent says that it has it from:

- `chat`: a message of the conversation in which the reply is to be sent, which is its words, what
  it quotes and the names of its files. A message that its author deleted is not there.
- `meeting`: the words of one meeting, also of one that is still going on.
- `screen`: a picture that stood on a screen within `NEAR` seconds of the time that is given.
- `note`: the text or the title of one note.
- `statement`: one statement, which has a quote of its own. It has not to be quoted again, and where
  it is, the words have to stand in it.

Everything is asked for the job of the reply. What another job has is not there, whoever says so.

A refusal says which of the things it is about, and what stands in the place where at least three
words in a row are those of the quote. An agent can put its quote right by that. It says what is the
case and asks for nothing, because an agent takes no request from an answer.

What an agent makes up it cannot quote, and it does not say so. `loose` finds the numbers and the
names in a reply that stand in nothing on which it rests, such as a day that was moved. They stop no
reply. The person is told of them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator

from jobos.server import digest, screen_text, scrub, statements, text_search, transcribe
from jobos.server.clock import Clock
from jobos.server.notes import NotesError
from jobos.server.refused import Refused
from jobos.server.store import Store, StoreError

KINDS = ("chat", "meeting", "screen", "note", "statement")
"""Where the words of a quote can stand."""

THINGS = 8
"""How many things a reply rests on at the most."""

NEAR = 2
"""How many seconds before and after the time that is given for a screen its pictures are looked
at."""

TITLE = 80
"""How many characters are kept of the title of a window."""

LOOSE = 6
"""Of how many loose words all are given. Where there are more, the language is one that writes its
nouns with a capital, and only those with a digit are."""

_ORDER = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")

_ROW = ("client", "at", "until", "side", "note", "statement", "message", "quote", "title",
        "earliest")
"""What is kept of a thing beside its number, its job and its kind."""


@dataclass(frozen=True)
class _Thing:
    """One of the things that a reply is said to rest on, by its number from 1. `identifier` and
    `quote` are empty where none was given that can be one, and `at` is None then."""

    number: int
    identifier: str
    quote: str
    at: float | None

    def refused(self, code: str, says: str) -> Refused:
        return Refused(400, code, f"The {_ORDER[self.number - 1]} thing that it rests on {says}.",
                       number=self.number)

    def missing(self, why: str) -> Refused:
        """The refusal of a thing whose place is not there."""
        return self.refused("not_there", f"is not there: {why}")

    def not_there(self, what: str, texts: Iterable[list[tuple[int, str]]],
                  when: dict[int, str] | None = None) -> Refused:
        """The refusal of a quote that stands in none of the `texts` of `what`. Each of them is a
        list of texts with their numbers, over whose borders a quote can go on. `when` has the time
        of each number, as it is written."""
        most = statements._most([statements._Piece(text) for text in texts if text], self.quote)
        if most is None:
            return self.refused("not_there", "is not there")
        number, words = most
        at = f" at {when[number]}" if when else ""
        return self.refused("not_there", f"is not there. The {what} has: \"{words}\"{at}")


@dataclass(frozen=True)
class _Records:
    """Where the things of one reply are looked for: the records of one job, and of its chats the
    one of the task. Each function has the name of a kind and gives what is kept of a thing."""

    store: Store
    root: Path
    job: str
    task: dict
    by: Clock

    def chat(self, thing: _Thing) -> dict:
        said = list(_messages(self.store, self.job, self.task))
        for part in ("text", "quote", "files"):
            for message in said:
                there = statements.found(message[part], thing.quote)
                if there is not None:
                    return {"message": message["id"], "at": message["at"], "quote": there[1]}
        raise thing.not_there("chat", ([(number, message[part])] for part in ("text", "quote")
                                       for number, message in enumerate(said)),
                              {number: self.by.written(message["at"], "%Y-%m-%d %H:%M")
                               for number, message in enumerate(said)})

    def meeting(self, thing: _Thing) -> dict:
        try:
            meeting = self.store.meeting(self.job, thing.identifier)
        except StoreError:
            raise thing.missing(f"{self.job} has no meeting of that id") from None
        document = transcribe.published(self.store, self.root, meeting, open=True) or {}
        turns = document.get("turns") or []
        if not turns:
            raise thing.missing("that meeting has no words now")
        there = statements.place(turns, thing.quote, thing.at)
        if there is None:
            raise thing.not_there(
                "meeting", ([(number, turns[number]["text"]) for number in numbers]
                            for numbers in statements._pieces(turns)),
                {number: self.by.written(turn["start"], "%H:%M")
                 for number, turn in enumerate(turns)})
        # A meeting is found again by a moment within it, and at its end another one can begin. A
        # transcript that says up to when its words go was made of the recordings one by one. One
        # that was made as a whole has times that run late (`statements`).
        return {"client": meeting["client"], "side": there.side, "quote": there.passage,
                "at": min(there.at, meeting["end"] - 0.01), "until": there.until,
                "earliest": None if "said_until" in document else meeting["start"]}

    def screen(self, thing: _Thing) -> dict:
        if thing.at is None:
            raise thing.refused("bad_request", "has no time: of a screen, `at` is one such as "
                                               "2026-03-14T10:17:30.204")
        pictures = list(self._pictures(thing.at))
        if not pictures:
            raise thing.missing("no words of a screen are kept of that time")
        for client, picture in pictures:
            for text in _readings(picture):
                there = statements.found(text, thing.quote)
                place = there and self._place(client, picture, there[1])
                if place:
                    title = None if place["title"] == digest.NO_WORDS else place["title"]
                    return {"client": client, "at": place["at"], "until": place["at"],
                            "title": title and _cut(title, TITLE), "quote": there[1]}
        lines = [[line["text"] for line in picture["lines"]] for _, picture in pictures]
        begins = [sum(map(len, lines[:number])) for number in range(len(lines))]
        raise thing.not_there("screen", (list(enumerate(texts, first))
                                         for first, texts in zip(begins, lines)),
                              {number: self.by.written(picture["at"], "%H:%M")
                               for first, (_, picture) in zip(begins, pictures)
                               for number in range(first, first + len(picture["lines"]))})

    def _pictures(self, at: float) -> Iterator[tuple[str, dict]]:
        """The pictures with their pairings that were read of what stood on a screen of the job
        within `NEAR` seconds of a moment, the one first that was taken nearest to it."""
        first, last = at - NEAR, at + NEAR
        yield from sorted(
            ((recording["client"], picture)
             for recording in self.store.screen_text.read(self.job, first, last)
             for picture in recording["pictures"]
             if picture["state"] == "read" and picture["from"] <= last and picture["to"] >= first),
            key=lambda one: abs(one[1]["at"] - at))

    def _place(self, client: str, picture: dict, passage: str) -> dict | None:
        """What the search says of a picture with these words: its moment and the title of its
        window. None where the picture counts for nothing, as one of the seconds that the next
        recording has too, and where nothing but a mark stands there.

        The search finds words, each wherever it stands on a picture and also inside of a longer
        one. So the picture was looked through before for the words one after the other. It takes a
        mark for no word, and a passage can begin or end within one."""
        shown = screen_text.searched("\n".join(line["text"] for line in picture["lines"]))
        asked = [word for word in screen_text.searched(passage).split() if word in shown]
        if not asked:
            return None
        found = text_search.search(self.store, self.job, " ".join(asked), picture["from"],
                                   picture["from"] + 0.001, [client], 1)["places"]
        return next((place for place in found if place["at"] == picture["at"]), None)

    def note(self, thing: _Thing) -> dict:
        try:
            note = self.store.notes.note(self.job, thing.identifier)
        except NotesError:
            raise thing.missing(f"{self.job} has no note of that id") from None
        texts = note["text"], note["title"]
        there = next(filter(None, (statements.found(text, thing.quote) for text in texts)), None)
        if there is None:
            raise thing.not_there("note", ([(0, text)] for text in texts))
        return {"note": note["id"], "quote": there[1], "at": self._time_of(note)}

    def _time_of(self, note: dict) -> float | None:
        """When the meeting began or the day of which a note is the record. None for another note,
        and where the records or the calendar do not have it."""
        try:
            if note["kind"] == "meeting":
                return self.store.meeting(self.job, note["meeting"])["start"]
            return self.by.day(date.fromisoformat(note["day"]))[0] if note["day"] else None
        except (StoreError, ValueError, OverflowError):
            return None

    def statement(self, thing: _Thing) -> dict:
        try:
            one = self.store.statements.one(self.job, thing.identifier)
        except Refused:
            raise thing.missing(f"{self.job} has no statement of that id") from None
        if one["withdrawn"] is not None:
            raise thing.missing("that statement was withdrawn")
        # One that the person made of a day rests on nothing, and is its own words.
        texts = one["quote"] or one["text"], one["text"]
        if statements.words(thing.quote) and not any(
                statements.found(text, thing.quote) for text in texts):
            raise thing.not_there("statement", ([(0, text)] for text in texts))
        return {"statement": one["id"], "quote": texts[0],
                **{key: one[key] for key in ("at", "until", "side")}}


def look_up(store: Store, root: Path, job: str, task: dict, given: list[dict],
            by: Clock) -> list[dict]:
    """What a reply to `task` rests on, as it stands where the writer of the reply says.

    `given` has up to `THINGS` things. Each says under `from` one of `KINDS`, and beside it the `id`
    of the meeting, the note or the statement, for a screen the time `at`, and the `quote`. The time
    is one by the clock `by` of the job, or in seconds since 1970. For a meeting it can be there as
    well, and says which one is meant of words that were said more than once. `root` is the server's
    data directory. Of `task` the `source` and the `conversation` are read.

    Returns a row for each thing in its order: its `number` from 1, `job` and `kind`, and what is
    kept of its kind, with None for what it has not:

    - `quote`: the passage in the words of the place itself, and of a statement its own quote;
    - `at` and `until`: the first moment of the words and the last, both the one of the picture for
      a screen, when a message was sent, and when the meeting or the day of a record began;
    - `client`, for a meeting and a screen: the pairing whose recording has the words;
    - `side`: who spoke;
    - `note`, `statement` and `message`: the identifier;
    - `title`: that of the window, for a screen alone. A note has its own for as long as it is
      there, and a copy would be one more place to delete it from;
    - `earliest`: the moment from which on the words can have been said, where the transcript was
      made of the meeting as a whole and its times run late.

    Raises `Refused` for the first thing that is not there (`not_there`) or cannot be looked up
    (`bad_request`), with its `number`, and for more than `THINGS` of them (`too_long`).
    """
    if not isinstance(given, list):
        raise Refused(400, "bad_request", "What the reply rests on is a list.")
    if len(given) > THINGS:
        raise Refused(400, "too_long",
                      f"The reply rests on {len(given)} things, and {THINGS} are the most.")
    records, rows = _Records(store, root, job, task, by), []
    for number, one in enumerate(given, 1):
        said = one if isinstance(one, dict) else {}
        kind = said.get("from")
        thing = _Thing(number, _text(said.get("id")), _text(said.get("quote")),
                       _moment(said.get("at"), by))
        if kind not in KINDS:
            raise thing.refused("bad_request", "is from no place that is known: `from` is "
                                               f"{', '.join(KINDS[:-1])} or {KINDS[-1]}")
        bad = None if kind == "statement" else statements.bad_quote(thing.quote)
        if bad is not None:
            raise thing.refused("bad_request", f"cannot be looked up: {bad}")
        rows.append({"number": number, "job": job, "kind": kind, **dict.fromkeys(_ROW),
                     **getattr(records, kind)(thing)})
    return rows


_BEGINS = re.compile(r"(?:\A|\n|(?<!\.\w)[.!?\u2026][\"'\u2019\u201d)\]]*\s)\W*")
"""What stands before the first word of a sentence or of a line. The period of `p.m.` ends none."""

_LISTED = re.compile(r"(?m)^[ \t]*\d{1,2}[.)](?=[ \t])")
"""The number of an entry in a list."""

_AROUND = " .,;:!?\u2026()[]{}<>\"'`\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb*_-\u2013\u2014|/\\"
"""The signs that are no part of a number where they stand before it or behind it."""

_WAYS = ((re.compile(r"(?<=\d)[,.](?=\d{3}(?!\d))"), ""),           # 1,204 is 1204
         (re.compile(r"(?i)(?<=\d)(?:st|nd|rd|th)\b"), ""),         # the 13th is 13
         (re.compile(r"(?i)['\u2019]s\b"), ""),                     # Friday's is Friday
         (re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)"), " "))   # 5pm is 5 pm
"""What makes one of two ways to write the same thing."""


def loose(text: str, texts: Iterable[str]) -> list[str]:
    """The words of a reply that stand in none of the `texts`, in their order and each once, as the
    reply has them.

    Two kinds of words are looked at: those with a digit in them, and those that begin with a
    capital and neither a sentence nor a line. In English these are numbers, times, days of the
    week, names and products. The first word of a sentence has a capital whatever it is, so a day
    that begins one is not looked at. Neither is the `I` of whoever writes.

    A word with a digit goes from blank to blank, and all of it has to stand in one of the texts:
    `14:30` does not stand where `14:00` and `30 boxes` do. Words are compared as those of a quote
    are, and beyond that `1,204` is `1204`, `13th` is `13`, `5pm` is `5 pm` and `Friday's` is
    `Friday`. A mark at a word that only looks different would teach the person to pass over all of
    them. Where more than `LOOSE` words are left, only those with a digit are given."""
    held = [_compared(one) for one in texts]
    found: dict[tuple[str, ...], str] = {}
    for word in _looked_at(_LISTED.sub("", text)):
        wanted = _compared(word)
        if not any(statements.stands(wanted, one) for one in held):
            found.setdefault(tuple(wanted), word)
    words = list(found.values())
    return words if len(words) <= LOOSE else [word for word in words if _has_digit(word)]


def _looked_at(text: str) -> Iterator[str]:
    """The words of a reply of which `loose` asks where they stand."""
    begins = {before.end() for before in _BEGINS.finditer(text)}
    for run in re.finditer(r"\S+", text):
        if _has_digit(run[0]):
            yield run[0].strip(_AROUND)
            continue
        for word, first, last in statements._cut(run[0]):
            its = run[0][first:last]
            if (its[0].isupper() and run.start() + first not in begins
                    and word.partition("'")[0] != "i"):
                yield its[:-2] if word.endswith("'s") else its


def _compared(text: str) -> list[str]:
    """The words of a text, each as it is compared, with one way to write a thing."""
    for way, one in _WAYS:
        text = way.sub(one, text)
    return statements.words(text)


def _has_digit(text: str) -> bool:
    return any(map(str.isdecimal, text))


def _text(value: Any) -> str:
    """A text that was given, as SQLite takes one. "" for everything else."""
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else ""


def _moment(value: Any, by: Clock) -> float | None:
    """The moment that was given, None where it is none."""
    try:
        return float(by.moment(str(value).strip()))
    except (ValueError, OverflowError):
        return None


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most - 3] + "..."


def _messages(store: Store, job: str, task: dict) -> Iterator[dict]:
    """The messages of the conversation of a task that are whole and that their authors did not
    delete, the newest first: `id`, `at`, when it was sent, and as texts its words, what it quotes
    and the names of its files."""
    for row in store._all("SELECT id, sent, text, quote, files FROM messages WHERE job = ? "
                          "AND source = ? AND conversation = ? AND waiting = 0 "
                          "AND gone_at IS NULL ORDER BY id DESC",
                          (job, task["source"], task["conversation"])):
        yield {"id": row["id"], "at": row["sent"] / 1000, "text": row["text"],
               "quote": row["quote"], "files": "\n".join(json.loads(row["files"]))}


def _readings(picture: dict) -> tuple[str, str]:
    """The lines of a picture as two texts, in which a quote can go on from one line to the next: in
    the order in which they were recognized, which follows a window, and in rows from the top, each
    from left to right, which is how the text of a day has them."""
    return ("\n".join(line["text"] for line in picture["lines"]),
            "\n".join(row.text for row in digest._rows(picture["lines"], {})))
