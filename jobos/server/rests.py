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

`given` is what an agent is given before it writes: the messages, the talk around them, and what is
known already. What it is not given it has to look up or cannot say.

What is secret in a chat stays in the records as it was read, and is not to go to an agent. So the
words of a chat leave here with a mark such as `[password left out]` in the place of each password
and key that `jobos.server.scrub` knows, and of each value that the person keeps in a secret
variable of the job. A quote with such a mark is found. The forms are those of the words on a
screen: `password: ...` is one, and so is `the password is ...` where what follows looks like a
password. `the password is sunshine` is none and goes out. `listed` does the same for the list of
tasks.
"""

from __future__ import annotations

import itertools
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from typing import Any, Collection, Iterable, Iterator

from jobos.server import (addressing, chores, clock, digest, matching, meetings, preparations,
                          promises, screen_text, scrub, statements, text_search, transcribe)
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

MOST = 20_000
"""How many characters `given` answers with at the most, counted as JSON."""

WORDS = 6_000
"""How many characters the messages of the tasks have together, which one message can have, and how
many those of the talk around them."""

EACH, BEFORE = 600, 25
"""How many characters one message of the talk has, and how many messages from before the first task
are given."""

LATEST = 3_000
"""How many characters the newest of the talk have as JSON before anything else that is known takes
room from them. Somebody can have answered there already."""

OPEN, KNOWN, CHANGED = 10, 8, 6
"""How many other tasks are given, how many statements and notes, and how many replies beside what
was sent."""

BACK, BACK_DAYS = 4, 14
"""How many earlier replies are given that the person sent back with a word, and for how many days
that word counts. It can be about the facts, and these change."""

SIDE, STYLE, LINE, NAME = 300, 500, 120, 80
"""How many characters are given of a quote and of each side of such a pair, of what the person says
about how they write, of what is asked in another task, and of a name or a title."""

SAID_OF_IT = ("author", "title", "whom", "what", "missing", "to_do", "note", "draft")
"""The texts that the list has of a task beside the words of its message: names, which others
choose, and what an agent or the person said of it."""

TELLING, LONG, ASKED = 8, 6, 50
"""How many words of a question the memory of the job is asked for, how many letters a word without
a digit has for it at the least, and how many answers to each are looked at."""

_PARTS = ("text", "quote", "files")
"""What can be read of a message, in the order in which it is given where not all of it can be."""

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

    @cached_property
    def _said(self) -> list[tuple[dict, dict]]:
        """The messages of the conversation, the newest first, each as it was read and as an agent
        is given it."""
        read = _messages(self.store, self.job, self.task)
        there = [message for message in read if not message["gone"]]
        return list(zip(there, _clean(read, secrets(self.store, self.job))))[::-1]

    def chat(self, thing: _Thing) -> dict:
        for part in _PARTS:
            for read, clean in self._said:
                there = _there(read[part], clean[part], thing.quote)
                if there is not None:
                    return {"message": read["id"], "at": read["at"], "quote": there}
        raise thing.not_there("chat", ([(number, clean[part])] for part in ("text", "quote")
                                       for number, (_, clean) in enumerate(self._said)),
                              {number: self.by.written(read["at"], "%Y-%m-%d %H:%M")
                               for number, (read, _) in enumerate(self._said)})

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
        if note["kind"] == preparations.KIND:
            raise thing.missing("that note is a draft for a meeting, and nobody has said what it "
                                "says")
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
                return meetings.told(
                    self.store, self.store.meeting(self.job, note["meeting"]))["began"]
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

    - `quote`: the passage in the words of the place itself, and of a statement its own quote. What
      is secret in a chat is left out of it;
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

_SHORT = re.compile(r"(?<=\.\w)\.[\"'\u2019\u201d)\]]*\s\W*")
"""The period of `p.m.` and what follows it. Behind that a sentence can begin as well, or go on."""

_WEEK = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_YEAR = ("January February March April May June July August September October November "
         "December").split()
_DAYS = {name.lower()[:letters] for name in (*_WEEK, *_YEAR) for letters in (3, 9)
         if name != "May"} | {"tues", "thur", "thurs", "sept"}
"""A day of the week or a month, by which a sentence goes on behind `p.m.`. `May` is none here: a
sentence begins with it as well."""

_OF_A_YEAR = re.compile(r"(?i)\b((?:" + "|".join(rf"{month}|{month[:3]}\b\.?" for month in _YEAR)
                        + r")(?:\s\d{1,2}(?:st|nd|rd|th)?)?,?\s)(\d{4})\b")
"""A year behind its month, as in `18 January 2027` and `January 18, 2027`."""

_LISTED = re.compile(r"(?m)^[ \t]*\d{1,2}[.)](?=[ \t])")
"""The number of an entry in a list."""

_AROUND = " .,;:!?\u2026()[]{}<>\"'`\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb*_-\u2013\u2014|/\\"
"""The signs that are no part of a number where they stand before it or behind it."""

_WAYS = ((re.compile(r"(?<=\d)[,.](?=\d{3}(?!\d))"), ""),           # 1,204 is 1204
         (re.compile(r"(?i)(?<=\d)(?:st|nd|rd|th)\b"), ""),         # the 13th is 13
         (re.compile(r"(?i)['\u2019]s\b"), ""),                     # Friday's is Friday
         (re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)"), " "))   # 5pm is 5 pm
"""What makes one of two ways to write the same thing."""

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()
_FIRSTS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
           "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBERS = {**{word: number for number, word in enumerate(_ONES)},
            **{word: number for number, word in enumerate(_FIRSTS, 1)},
            **{word: number for number, word in enumerate(_TENS, 2)},
            "twentieth": 20, "thirtieth": 30}
"""The numbers in words, as what was said in a meeting often has them. Those of `_TENS` count
tens."""


def _named(moment: datetime) -> str:
    """The ways in which a reply names the day or the time of a moment, as a pattern."""
    day, month = _WEEK[moment.weekday()], _YEAR[moment.month - 1]
    number, months = rf"{moment.day}(?:st|nd|rd|th)?", rf"(?:{month}|{month[:3]}\b\.?)"
    return "|".join((day, day[:3], rf"{number}\s(?:of\s)?{months}", rf"{months}\s{number}",
                     f"{moment:%Y-%m-%d}", f"{moment:%H:%M}",
                     f"{moment.hour % 12 or 12}:{moment:%M}"))


def _without(text: str, moments: Iterable[datetime], year: int) -> str:
    """A reply with small letters in the place of each day and time at which one of the things was
    on which it rests, and of `year` or the next one behind a month. A weekday counts by itself. A
    number of the day does so only beside its month, because `22 boxes` are no day."""
    named = [_named(moment) for moment in moments]
    text = _OF_A_YEAR.sub(lambda found: found[1] + ("x" * 4 if int(found[2]) - year in (0, 1)
                                                    else found[2]), text)
    return re.sub(rf"(?i)(?<![\w:.,-])(?:{'|'.join(named)})(?![\w:]|[.,-]\d)",
                  lambda found: "x" * len(found[0]), text) if named else text


def loose(text: str, texts: Iterable[str], moments: Iterable[datetime] = (),
          year: int | None = None) -> list[str]:
    """The words of a reply that stand in none of the `texts`, in their order and each once, as the
    reply has them.

    Two kinds of words are looked at: those with a digit in them, and those that begin with a
    capital and neither a sentence nor a line. In English these are numbers, times, days of the
    week, names and products. The first word of a sentence has a capital whatever it is, so a day
    that begins one is not looked at. Neither is the `I` of whoever writes. Behind `p.m.` a
    sentence can begin or go on, and only a day or a month is looked at there.

    A word with a digit goes from blank to blank, and all of it has to stand in one of the texts:
    `14:30` does not stand where `14:00` and `30 boxes` do. Words are compared as those of a quote
    are, and beyond that `1,204` is `1204`, `13th` is `13`, `5pm` is `5 pm`, `Friday's` is
    `Friday`, `the twenty-first` has a `21`, and `three hundred and eighty` is `380`. A mark at a
    word that only looks different would teach the person to pass over all of them. For the same
    reason the days and times of the `moments` count, which are those of what the reply rests on by
    the clock of the job, and with `year`, the one in which it is written, this year or the next
    behind a month. Where more than `LOOSE` words are left, only those with a digit are given."""
    if year is not None:
        text = _without(text, moments, year)
    held = [_compared(one) for one in texts]
    held += filter(None, map(_in_digits, held))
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
    short = {before.end() for before in _SHORT.finditer(text)}
    for run in re.finditer(r"\S+", text):
        if _has_digit(run[0]):
            yield run[0].strip(_AROUND)
            continue
        for word, first, last in statements._cut(run[0]):
            its = run[0][first:last]
            at = run.start() + first
            if (its[0].isupper() and at not in begins and word.partition("'")[0] != "i"
                    and (at not in short or word.partition("'")[0] in _DAYS)):
                yield its[:-2] if word.endswith("'s") else its


def _compared(text: str) -> list[str]:
    """The words of a text, each as it is compared, with one way to write a thing."""
    for way, one in _WAYS:
        text = way.sub(one, text)
    return statements.words(text)


def _in_digits(words: list[str]) -> list[str] | None:
    """The words of a text with each number below a million in digits, None where it has none in
    words."""
    found: list[str] = []
    at = 0
    while at < len(words):
        number, behind = _number(words, at, "thousand", 1000)
        found.append(words[at] if number is None else str(number))
        at = behind if number is not None else at + 1
    return found if found != words else None


def _number(words: list[str], at: int, large: str, size: int) -> tuple[int | None, int]:
    """The number in words that begins at this place of a text, None where none does, and the place
    behind it. `large` is the word for `size`, `thousand` or `hundred`: before it stands how many
    of them there are, and behind it what is over, with an `and` between them or without."""
    if words[at:at + 2] == ["a", large]:
        many, behind = 1, at + 1
    elif large == "thousand":
        many, behind = _number(words, at, "hundred", 100)
    else:
        many, behind = _below_a_hundred(words, at)
    if many is None or words[behind:behind + 1] != [large]:
        return many, behind
    behind += 1
    over = behind + (words[behind:behind + 1] == ["and"])
    rest, after = (_number(words, over, "hundred", 100) if large == "thousand" else
                   _below_a_hundred(words, over))
    return (many * size + rest, after) if rest else (many * size, behind)


def _below_a_hundred(words: list[str], at: int) -> tuple[int | None, int]:
    """As `_number`, of a number up to 99, as in `twenty-first`."""
    word, *more = words[at:at + 2] or [""]
    number = _NUMBERS.get(word)
    if word not in _TENS:
        return number, at + 1
    ones = _NUMBERS.get(more[0], 0) if more and more[0] not in _TENS else 0
    return (10 * number + ones, at + 2) if 0 < ones < 10 else (10 * number, at + 1)


def _has_digit(text: str) -> bool:
    return any(map(str.isdecimal, text))


def holds_a_secret(text: str, known: Collection[str] = ()) -> bool:
    """Whether a reply has something in it that is left out of the words of a chat before an agent
    is given them. `known` are the values of `secrets`."""
    lines = _lines(text)
    return scrub.cleaned(lines, known) != lines


def secrets(store: Store, job: str) -> list[str]:
    """The values of the secret variables of a job, in every environment of it, with the blanks of
    `_lines`. A job whose chats were read has a pairing, also after that has ended, and all of them
    give the same."""
    values = next((store.variables.secret(client.id) for client in store.clients()
                   if client.job == job), [])
    return [_BLANKS.sub(" ", value) for value in values]


def given(store: Store, root: Path, job: str, tasks: list[int], by: Clock,
          room: int = MOST) -> dict:
    """What an agent is given of these tasks before it writes a reply: what a person would have
    before him, in `room` characters. The numbers are of tasks of the job, one or more. The first
    says which conversation it is, and a task of another one is left out: nobody in this one may
    know of it, and no quote of it stands here. `by` is the clock of the job. `root` is taken as
    `look_up` takes it, and nothing is read there.

    - `tasks`: the messages that are to be answered, in the order in which they were sent, each with
      the `number` of its task. They have `WORDS` characters together. Of several long ones each is
      cut to an equal share. A promise stands there in the words of its statement, with what was
      said as the `quote` and, in the place of an author, with where it was `promised`. It has
      nothing under `said`.
    - `said`: the talk before and after them in the same order, each message with whether it is the
      person's `own`: the newest `BEFORE` from before the first task, and all from then on. Each has
      `EACH` characters and all together have `WORDS`. The oldest are left out first.
    - `open`: what else is open with these people, and then what the person has promised to
      anybody: `number`, `what` is asked or promised, `by` which day, and where it was `promised`.
    - `known`: the promises that are part of these tasks, and the statements and notes in which a
      word of the messages stands by which one can tell them (`_telling`): where a reply can have
      it `from`, the `id`, the `text` or the title of a note, a `quote`, and `at` which moment that
      was said, or the note last written.
    - `style`: what the person says about how they write.
    - `changed`: a `reply` that an agent wrote to another task, beside the `word` with which the
      person sent it back and the time `at` which they did, or beside what they `sent` in its place.
    - `person`, `job`, `chat` with its `title` and its `kind`, and `clock`, by whose clock the times
      are and what it shows now.
    - `seen`: the `id` of the newest message of the conversation. What is written after that one the
      agent was not given.

    A message has its `id`, its `author`, the time `at` which it was sent and its `text`, and where
    there is any `quote`, `files` and `images`, the number of its pictures. `cut` is there and true
    where something of these is left out.

    Where not all of it has room, the oldest of the talk goes first, then the last of what is under
    `changed`, `known` and `open`, and the newest talk (`LATEST`) after these. Each task is there
    with its number, however many they are and however small the `room` is. `MOST` holds for up to a
    hundred of them."""
    whole = [store.tasks.task(job, number) for number in tasks]
    place = [whole[0][key] for key in ("source", "conversation")]
    newest = store._one("SELECT MAX(id) AS id FROM messages WHERE job = ? AND source = ? "
                        "AND conversation = ? AND waiting = 0", (job, *place))["id"]
    known = secrets(store, job)
    asked = [{"number": one["id"], **_message(one["asked"] or _promise(one)),
              **(_promised(one, known, by) if promises.is_one(one) else
                 {"filed": one["author"]} if chores.is_one(one) else {})} for one in whole
             if [one["source"], one["conversation"]] == place]
    others = [one for one in _messages(store, job, whole[0])
              if one["id"] not in {its["id"] for its in asked}]
    said = _clean(sorted(asked + others, key=lambda one: one["id"]), known)
    asked = [one for one in said if "number" in one]
    [title] = _cleaned([whole[0]["title"]], known)
    settings, now = store.job_settings.all(job), by.written(store.clock(), _TIME)
    answer = {
        "tasks": [], "said": [], "open": [], "known": [],
        "style": _cut(settings.get("style") or "", STYLE), "changed": [],
        "person": ", also ".join(filter(None, [settings["person"],
                                               ", ".join(settings["others"])])),
        "job": job, "chat": {"title": _cut(title, NAME), "kind": whole[0]["kind"]},
        "clock": f"{by.said() or 'Times are the clock of the JobOS server.'} It is {now} now.",
        "seen": newest}
    talk = list(_talk(said, by))
    latest = sum(size <= LATEST for size in itertools.accumulate(map(_size, talk)))
    room -= _size(answer)
    for key, ones in (
            ("tasks", _asked(asked, room, by)),
            ("said", talk[:latest]),
            ("open", _open(store, job, tasks, {one["author"] for one in asked}, known, by)),
            ("known", _joined(whole, _known(store, job, " ".join(
                scrub.unmarked(one["text"]) for one in asked), by), by)),
            ("changed", _sent_back(store, job, place, tasks, known, by)
             + _changed(store, job, place, known)),
            ("said", talk[latest:])):
        for one in ones:
            if _size(one) > room and key != "tasks":
                break
            answer[key].append(one)
            room -= _size(one)
    answer["said"].reverse()
    return answer


def listed(store: Store, job: str, tasks: list[dict], most: int) -> list[dict]:
    """Tasks of a job, each as the list gives it, as an agent is given them: without what is secret
    in any of their texts, and with `most` characters of the message and of what the person wrote
    after it.

    A message is looked at whole and with those before it, as `given` looks at it, and cut then. A
    password can stand behind the message that names it, and the half of a key is no key by the
    rule. Nothing else of its chat is read, which can have thousands of messages.

    `promised` has one key more, `where`, which says that in words. The `message` of a promise is
    the time at which it was said, as the identifier of a message is the one at which that was
    sent. A plugin that knows no promise reads it as a time, and would end on another word with
    the whole list."""
    known, by = secrets(store, job), clock.of(store, job)
    return [_listed(store, job, task, known, most, by) for task in tasks]


def replies(store: Store, job: str, written: list[dict]) -> list[dict]:
    """The replies to a task of a job, each as the task gives it, without what is secret in its
    words and in what the person said of it. What an agent stores was held against that already.
    What another program stored was not, and neither was the person's own word. A text that holds
    nothing of that is given as it is, with its blanks."""
    known = secrets(store, job)

    def clean(text: str) -> str:
        return _cleaned([text], known)[0] if holds_a_secret(text, known) else text
    return [{**one, "text": clean(one["text"]),
             "back": one["back"] and {**one["back"], "word": clean(one["back"]["word"])}}
            for one in written]


def _listed(store: Store, job: str, task: dict, known: Collection[str], most: int,
            by: Clock) -> dict:
    row = store._one("SELECT * FROM tasks WHERE id = ?", (task["id"],))
    told = {**task, **{key: _cleaned([task[key]], known)[0] for key in SAID_OF_IT if task[key]},
            "text": _cut(_words(store, job, row, known), most)}
    for name in ("author", "title"):
        told[name] = _cut(told[name], NAME)
    if said := task.get("promised"):
        told["promised"] = {**said, "title": _title(said, known) or None,
                            "where": _promised(task, known, by)["promised"]}
        if promises.is_one(task):
            told["message"] = str(int(said["at"] * 1000))
    if task["own"]:
        wrote = _clean(_messages(store, job, row, row["own_message"]), known)
        # One that the person has deleted since is not among them.
        there = wrote and wrote[-1]["id"] == row["own_message"]
        told["own"] = {**task["own"], "text": _cut(wrote[-1]["text"], most) if there else ""}
    return told


def _words(store: Store, job: str, task: Any, known: Collection[str]) -> str:
    """The words of the message of a task as an agent is given them, in the version that the row
    `task` holds. They are looked at with those before them. Those of a promise are the words of its
    statement."""
    if promises.is_one(task):
        said = _promise(store.tasks.task(job, task["id"]))
        return _cleaned([said["text"]], known)[0]
    before = [one for one in _messages(store, job, task, task["message"])
              if one["id"] != task["message"]]
    asked = _message({**dict(task), "files": json.loads(task["files"]), "own": False, "sent": 0})
    return _clean([*before, asked], known)[-1]["text"]


_TIME = "%A %Y-%m-%d %H:%M"
"""A time with the day of the week, by which people name a day."""


def _size(value: Any) -> int:
    """How many characters a value has as JSON, with what stands between it and the next one."""
    return len(json.dumps(value, ensure_ascii=False)) + 2


def _length(message: dict) -> int:
    """How many characters can be read of a message."""
    return sum(len(message[part]) for part in _PARTS)


def _asked(messages: list[dict], room: int, by: Clock) -> list[dict]:
    """The messages of the tasks, in `WORDS` characters of what can be read of them, and in fewer
    where they need more than `room` as JSON, in which one sign can have six characters."""
    most = WORDS
    while True:
        shares = digest._parts([_length(message) for message in messages], most)
        told = [{"number": message["number"], **_told(message, share, by)}
                for message, share in zip(messages, shares)]
        if sum(map(_size, told)) <= room or not most:
            return told
        most //= 2


def _talk(said: list[dict], by: Clock) -> Iterator[dict]:
    """The messages of a conversation around those that have the `number` of a task, the newest
    first."""
    first = min(message["id"] for message in said if "number" in message)
    left, before = WORDS, 0
    for message in reversed(said):
        if "number" not in message:
            left -= min(EACH, _length(message))
            before += message["id"] < first
            if left < 0 or before > BEFORE:
                return
            yield {"own": message["own"], **_told(message, EACH, by)}


def _told(message: dict, room: int, by: Clock) -> dict:
    """A message as an agent is given it, with `room` characters of what can be read of it. A task
    that nobody wrote in a chat has in the place of the `author` where the person `promised` it, or
    for what JobOS `filed` it."""
    whose = {key: message[key] for key in ("promised", "filed") if key in message} or \
        {"author": _cut(message["author"], NAME)}
    told = {"id": message["id"], **whose, "at": by.written(message["at"], _TIME)}
    for part in _PARTS:
        text = _cut(message[part], room)
        room -= len(text)
        if text or part == "text":
            told[part] = text.split("\n") if part == "files" else text
        if text != message[part]:
            told["cut"] = True
    if message["images"]:
        told["images"] = message["images"]
    return told


def _open(store: Store, job: str, tasks: list[int], people: Iterable[str],
          known: Collection[str], by: Clock) -> list[dict]:
    """What is open beside the `tasks`, the newest first: with these people, and then what the
    person has promised. Nobody can tell to whom, and one of these can be what is asked now."""
    others = [task for task in store.tasks.tasks(job, "open") if task["id"] not in tasks]
    owed = [task for task in others if promises.is_one(task)]
    theirs = [task for task in others if not promises.is_one(task) and any(
        addressing.alike(person, name) for person in people
        for name in (task["author"], task["whom"]))]
    return [{"number": task["id"], "by": task["by"],
             "what": _cut(" ".join(_what(store, job, task, known).split()), LINE),
             **_promised(task, known, by)} for task in (*theirs[:OPEN], *owed[:OPEN])]


def _promised(task: dict, known: Collection[str], by: Clock) -> dict:
    """`promised`, where the person promised what a task is about, and that they have not checked it
    where that is so. Nothing for a task of which there is no such statement."""
    if not (said := task.get("promised")):
        return {}
    place = promises.where({**said, "title": _title(said, known)},
                           lambda moment: by.written(moment, _TIME))
    return {"promised": place if said["standing"] == "accepted" else
            f"{place}, not checked by the person"}


def _title(said: dict, known: Collection[str]) -> str:
    """The title of the document of a promise, without what is secret in it."""
    return _cut(_cleaned([said["title"] or ""], known)[0], NAME)


def _what(store: Store, job: str, task: dict, known: Collection[str]) -> str:
    """What is asked in a task, as an agent said it and else as the message has it, which is looked
    at with those before it. A promise is told by its own words."""
    if (told := task["what"] or task["to_do"]) and not promises.is_one(task):
        return _cleaned([told], known)[0]
    return _words(store, job, store._one("SELECT * FROM tasks WHERE id = ?", (task["id"],)), known)


def _telling(text: str) -> Iterator[list[str]]:
    """The words of a question by which one can tell what it is about, `TELLING` at the most: those
    with a digit and those in capitals, such as `OPS-311`. Where the memory of the job has none of
    them, it is the three longest of `LONG` letters or more, and what is as long as the third."""
    runs = [run.strip(_AROUND) for run in text.split()]
    words = [word for word in statements.words(text) if len(word) >= LONG]
    long = sorted(map(len, set(words)), reverse=True)[:3]
    for found in ([run for run in runs if _has_digit(run)
                   or run.isupper() and sum(map(str.isalpha, run)) > 1],
                  [word for word in words if len(word) >= long[-1]]):
        yield list(dict.fromkeys(found))[:TELLING]


def _known(store: Store, job: str, text: str, by: Clock) -> list[dict]:
    """The statements and the notes of the job in which a telling word of a question stands, those
    with the most of these words first and of several with as many the newest."""
    for words in _telling(text):
        found: dict[str, tuple[float, dict]] = {}
        times: Counter[str] = Counter()
        for word in words:
            wanted = statements.words(word)
            for one in store.statements.listed(job, [word], limit=ASKED)["statements"]:
                quote = one["quote"] or ""
                if statements.stands(wanted, statements.words(f"{one['text']}\n{quote}")):
                    times[one["id"]] += 1
                    found[one["id"]] = one["at"], _stated(one["id"], one)
            for note in store.notes.listed(job, [word], limit=ASKED, whole=True)[0]:
                if note["kind"] == preparations.KIND:
                    continue
                piece = statements._Piece(list(enumerate(note["text"].splitlines())))
                at = next(statements._each(wanted, piece.words), None)
                if at is not None or statements.stands(wanted, statements.words(note["title"])):
                    times[note["id"]] += 1
                    found.setdefault(note["id"], (note["changed"], {
                        "from": "note", "id": note["id"], "text": note["title"],
                        "quote": "" if at is None else piece.around(at, at)}))
        if found:
            first = sorted(found, key=lambda one: (-times[one], -found[one][0]))
            return [{**found[one][1], "at": by.written(found[one][0], _TIME)}
                    for one in first[:KNOWN]]
    return []


def _joined(whole: list[dict], known: list[dict], by: Clock) -> Iterable[dict]:
    """What is known, and before it the promises that are part of these tasks. The person or an
    agent has said that they are the same thing, which no word of the message has to show."""
    parts = [{**_stated(part["message"], part["promised"]),
              "at": by.written(part["promised"]["at"], _TIME)}
             for one in whole for part in one["parts"] if part.get("promised")]
    return {one["id"]: one for one in (*parts, *known)}.values()


def _stated(identifier: str, said: Any) -> dict:
    """A statement under `known`, without the moment at which it was made."""
    return {"from": "statement", "id": identifier, "text": said["text"],
            "quote": _cut(said["quote"] or "", SIDE)}


def said_of_replies(store: Store, job: str, place: Iterable[str],
                    but: Collection[int] = ()) -> list[dict]:
    """With which `word` the person sent earlier replies back, each with the `reply` and the moment
    `at` which they did: those of the conversation at `place` first and then the newest first. The
    replies to the tasks `but` are left out. What was said of several to choose from comes once."""
    rows = store._all(
        "SELECT MIN(id), task, text AS reply, back AS word, back_at AS at FROM drafts "
        "WHERE job = ? AND back != '' AND back_at > ? GROUP BY task, round "
        "ORDER BY (source, conversation) = (?, ?) DESC, back_at DESC",
        (job, store.clock() - BACK_DAYS * 86400, *place))
    return [{key: row[key] for key in ("reply", "word", "at")} for row in rows
            if row["task"] not in but][:BACK]


def _sent_back(store: Store, job: str, place: list[str], tasks: list[int],
               known: Collection[str], by: Clock) -> list[dict]:
    """`said_of_replies` as an agent is given it. What was said of the reply to one of `tasks` it is
    given by itself."""
    found = []
    for one in said_of_replies(store, job, place, tasks):
        reply, word = _cleaned([one["reply"], one["word"]], known)
        found.append({"reply": _cut(reply, SIDE), "word": _cut(word, SIDE),
                      "at": by.written(one["at"], _TIME)})
    return found


def _changed(store: Store, job: str, place: list[str], known: Collection[str]) -> list[dict]:
    """The replies of which the person changed more than the blanks before they sent them, those of
    the conversation at `place` first and then the newest first. One whose words went, by its age or
    because the person had it forgotten, is none of them, and neither is one where the message may
    not be the person's (`matching.teaches`)."""
    rows = store._all(
        "SELECT d.text AS reply, m.text AS sent FROM drafts d JOIN messages m ON m.job = d.job "
        "AND m.source = d.source AND m.conversation = d.sent_in AND m.id = d.sent_message "
        "WHERE d.job = ? AND d.state = 'sent' AND d.text != '' AND m.gone_at IS NULL "
        "ORDER BY (m.source, m.conversation) = (?, ?) DESC, m.id DESC", (job, *place))
    pairs = (dict(row) for row in rows if row["reply"].split() != row["sent"].split()
             and matching.teaches(row["reply"], row["sent"]))
    return [{side: _cut(text, SIDE) for side, text in zip(pair, _cleaned(pair.values(), known))}
            for pair in itertools.islice(pairs, CHANGED)]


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
    return text if len(text) <= most else (text[:max(0, most - 3)] + "...")[:most]


def _messages(store: Store, job: str, task: Any, last: str | None = None) -> list[dict]:
    """The messages of the conversation of a task that are whole, the oldest first, each as
    `_message` has it. Those that their authors deleted are among them, for `_clean`. With `last`,
    the id of one of them, it is that one and the `BEFORE` before it."""
    until, most = ("9" * 13, -1) if last is None else (last, 1 + BEFORE)
    rows = store._all("SELECT * FROM messages WHERE job = ? AND source = ? "
                      "AND conversation = ? AND waiting = 0 AND id <= ? ORDER BY id DESC LIMIT ?",
                      (job, task["source"], task["conversation"], until, most))
    return [_message({**dict(row), "files": json.loads(row["files"])}) for row in reversed(rows)]


def _promise(task: dict) -> dict:
    """What a task that is a promise has in the place of a message: the words of its statement as
    they are now, the person's own. They are empty where the statement is gone."""
    said = task["promised"] or {"statement": task["message"], "text": "", "quote": "", "at": 0}
    return {"id": said["statement"], "author": "", "own": True, "sent": said["at"] * 1000,
            "text": said["text"], "quote": said["quote"] or "", "files": [], "images": 0}


def _message(said: dict) -> dict:
    """A message with the moment `at` which it was sent, with the names of its files as one text,
    each on its line, and with whether it is `gone`, which is deleted by its author. Its texts have
    the blanks and the line breaks of `_lines`."""
    texts = {**said, "files": "\n".join(said["files"])}
    return {**{key: said[key] for key in ("id", "author", "images")}, "own": bool(said["own"]),
            "at": said["sent"] / 1000, "gone": said.get("gone_at") is not None,
            **{part: "\n".join(_lines(texts[part])) for part in _PARTS}}


def _lines(text: str) -> list[str]:
    """The lines of a text, with one blank between two words. A page of the web has other blanks as
    well, and more than one, and behind those `scrub` finds no password."""
    return [_BLANKS.sub(" ", line) for line in text.splitlines()]


_BLANKS = re.compile(r"(?<=\S)\s+")
"""The blanks behind a word. Those at the beginning of a line are left as they are."""


def _clean(messages: list[dict], known: Collection[str]) -> list[dict]:
    """The messages of a conversation, the oldest first, as an agent is given them: without those
    that their authors deleted, and without what is secret in the others. A password can stand in
    the message behind the one that names it, so they are looked at as one text. The deleted ones
    are looked at with them, because a password is still one when its name was taken back."""
    texts = iter(_cleaned([message[part] for message in messages for part in _PARTS], known))
    clean = [{**message, **{part: next(texts) for part in _PARTS}} for message in messages]
    return [message for message in clean if not message["gone"]]


def _cleaned(texts: Iterable[str], known: Collection[str]) -> list[str]:
    """Texts that follow each other, with a mark in the place of what is secret in them. `known` are
    the values of `secrets`."""
    lines = list(map(_lines, texts))
    clean = iter(scrub.cleaned(itertools.chain(*lines), known))
    return ["\n".join(itertools.islice(clean, len(its))) for its in lines]


def _there(read: str, clean: str, quote: str) -> str | None:
    """The words of `clean` in which a quote stands, None where it does not. `clean` is the text
    `read` without what is secret in it, and has as many lines. A quote that has the password itself
    stands in `read` alone, and then its lines are kept as `clean` has them."""
    there = statements.found(clean, quote)
    if there is not None:
        return there[1]
    there = statements.found(read, quote) if read != clean else None
    if there is None:
        return None
    first = read.count("\n", 0, there[0])
    lines = clean.split("\n")[first:first + there[1].count("\n") + 1]
    return _cut("\n".join(lines), statements.PASSAGE_LIMIT)


def _readings(picture: dict) -> tuple[str, str]:
    """The lines of a picture as two texts, in which a quote can go on from one line to the next: in
    the order in which they were recognized, which follows a window, and in rows from the top, each
    from left to right, which is how the text of a day has them."""
    return ("\n".join(line["text"] for line in picture["lines"]),
            "\n".join(row.text for row in digest._rows(picture["lines"], {})))
