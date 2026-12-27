"""Questions about the words that stood on the recorded screens.

The words are in the server's records (`jobos.server.screen_text`). `search` finds the places at
which words stood on a screen, the newest first. Nothing of an answer is stored.

- A *picture* stands for a stretch of time. The pictures of a pairing go by where their stretches
  begin. A recorder begins a file before it ends the one before, so two recordings can overlap by
  some seconds: a stretch ends at the latest where the next one begins, and a picture that is left
  without one counts for nothing (`_backward`).
- A *place* is made of pictures of one pairing that were read, have every word, and follow each
  other. It ends at a picture that lacks a word and at one whose reading failed. It ends at a
  recording that is not read or was given up, at a time that was deleted, and where no recording
  begins within `ring.LATE_SECONDS` after one that ended. A picture that still waits for its reading
  ends nothing (`_places`).

Each pairing is gone through from its newest recording back, and no farther than the answer needs.
The lock of the records is held for one statement at a time, because every delivery needs it as
well: for a window of recordings, whether they have the words or not, and for each recording that is
opened. So the records can change while a question is answered.

Moments are in seconds since 1970, and the pictures' have thousandths.
"""

from __future__ import annotations

import collections
import heapq
import itertools
import math
import re
from typing import Collection, Iterable, Iterator

from jobos import ring
from jobos.server import digest, notes, screen_text, timeline
from jobos.server.screen_text import REACH, Texts
from jobos.server.store import Store

GIVEN, MOST = 20, 100
"""How many places an answer has where the question does not say, and how many it can ask for."""

WORDS = 997
"""How many words a search has at the most. `Texts.window` asks for each of them in one expression,
and SQLite bounds the depth of an expression."""

LINES = 3
"""How many lines are given of a place."""

AROUND = 3600
"""How many seconds before and after a moment have the pictures from which the desktop's own lines
are learned, such as a panel (`digest`)."""

LATEST = 32_503_680_000
"""The beginning of the year 3000. Windows has no date for a moment much later than this."""

_NEXT = re.compile(r"c_[0-9a-f]+:[0-9]{1,15}(?:,c_[0-9a-f]+:[0-9]{1,15})*")


class TextError(Exception):
    """A question that cannot be answered as it was asked. `code` is a stable word for the caller:
    `bad_query`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def search(store: Store, job: str, question: str, start: float | None = None,
           end: float | None = None, clients: Collection[str] | None = None, limit: int = GIVEN,
           after: str | None = None) -> dict:
    """The places at which every word of `question` stood on a screen of the job, the newest first
    and `limit` of them at the most.

    The words are what is left of the question when it is cut at its blanks. They are compared as
    the search of the notes compares them (`notes.compared`), and a word is found inside of a longer
    one. `start` and `end` narrow the search to the pictures whose stretches hold a moment between
    the two, and `clients` to these pairings.

    `places` has for each place

    - `client`, the pairing, and `from` and `to`, cut to what was asked;
    - `at`, the exact moment of its last picture;
    - `title`, that of the window in this picture (`digest.heading`);
    - `lines`, those of this picture that hold one of the words, without the ones that stand in the
      row of the title: the first `LINES` from the top, each with `text` and `box`, its left, top,
      width and height in the recorded picture;
    - `more_lines`, how many others there are.

    `next` is None where there is no older place. Otherwise it is a word that has the older ones
    given as `after`, together with the same question. It names the pairings of which a place was
    given, each with the `from` of the last one in thousandths of a second.

    A question without a word, one with more than `WORDS` and an `after` that is no such word are
    refused with `bad_query`.
    """
    words = [notes.compared(_kept(word)) for word in question.split()]
    if not words:
        raise TextError("bad_query", "a search needs a word that is looked for")
    if len(words) > WORDS:
        raise TextError("bad_query", f"a search takes {WORDS} words at the most")
    begun = _begun(after)
    first, last = (-math.inf if start is None else start), (math.inf if end is None else end)
    paired = [client for client in store.clients() if client.job == job]
    stands, gone = timeline.computers(paired), _deleted(store, job)
    found = heapq.merge(
        *(_places(store.screen_text, client.id, words, first,
                  min(last, begun.get(client.id, math.inf)), gone.get(client.id, []))
          for client in paired if clients is None or client.id in clients),
        key=lambda place: (-place["to"], place["client"]))
    # Whether there is an older one is told by the one after the last that is given.
    places = list(itertools.islice(found, limit + 1))
    given = places[:limit]
    begun.update((place["client"], place["from"]) for place in given)
    return {
        "places": [_shown(store.screen_text, job, place, words,
                          [one for one in stands if stands[one] == stands[place["client"]]])
                   for place in given],
        "next": ",".join(f"{client}:{round(1000 * at)}" for client, at in sorted(begun.items()))
                if len(places) > limit else None}


def _kept(word: str) -> str:
    """A word as the records can hold it. Half of a surrogate pair is no character: SQLite takes no
    text that has one, and `Texts` keeps a question mark in its place."""
    return word.encode("utf-8", "replace").decode()


def _begun(after: str | None) -> dict[str, float]:
    """For each pairing that `after` names the moment at which its last place began."""
    if after is None:
        return {}
    if not _NEXT.fullmatch(after):
        raise TextError("bad_query", "`next` is a word that an answer to the same search gave")
    return {client: int(at) / 1000 for client, at in (one.split(":") for one in after.split(","))}


def _deleted(store: Store, job: str) -> dict[str, list[tuple[int, int]]]:
    """For each pairing that lost recordings at a person's word the first and the last moment of
    what it lost, each time."""
    gone: dict[str, list[tuple[int, int]]] = {}
    for made in store.deletions(job):
        for client, (first, last) in made["removed"].items():
            gone.setdefault(client, []).append((first, last))
    return gone


def _shown(texts: Texts, job: str, place: dict, words: list[str], pairings: list[str]) -> dict:
    """A place as the answer has it. `pairings` are those of its computer."""
    picture, at = place["picture"], place["picture"]["at"]
    around = _read(texts, job, pairings, at - AROUND, at + AROUND)
    if not any(one["at"] == at for one in around):
        # The records have lost the picture since it was found.
        around = [picture]
    heading = digest.heading(around, at)
    lines = sorted((line for number, line in enumerate(picture["lines"])
                    if number not in heading["own"]
                    and any(word in notes.compared(line["text"]) for word in words)),
                   key=lambda line: (line["top"], line["left"]))
    return {"client": place["client"], "at": at, "from": place["from"], "to": place["to"],
            "title": heading["title"],
            "lines": [{"text": line["text"],
                       "box": [line[side] for side in ("left", "top", "width", "height")]}
                      for line in lines[:LINES]],
            "more_lines": len(lines[LINES:])}


# The places of one pairing

def _places(texts: Texts, client: str, words: list[str], first: float, until: float,
            gone: list[tuple[int, int]]) -> Iterator[dict]:
    """The places of a pairing between `first` and `until`, the newest first. Each has `picture`,
    its last one, beside `client`, `from` and `to`."""
    place = None
    rows = _rows(texts, client, words, first, until)
    for recording, picture in _backward(_opened(texts, client, rows, gone), until):
        if picture["to"] <= first:
            break
        if picture["state"] == "waiting":
            continue
        # One whose reading failed has no line, and so it lacks every word.
        shown = notes.compared("\n".join(line["text"] for line in picture["lines"]))
        there = all(word in shown for word in words)
        if place is not None and not (there and recording["run"] == place["run"]):
            yield place
            place = None
        if there:
            if place is None:
                place = {"client": client, "to": picture["to"], "picture": picture,
                         "run": recording["run"]}
            place["from"] = max(first, picture["from"])
    if place is not None:
        yield place


def _rows(texts: Texts, client: str, words: list[str], first: float,
          until: float) -> Iterator[dict]:
    """The picture recordings of a pairing that count for the time between `first` and `until`, the
    newest first, as `Texts.window` has them. These are the ones that can hold a moment of it, and
    those that can overlap with one of these: their last pictures end the stretches of its first
    ones. A window is asked for when the one before it is used up."""
    # A name says when its recording began, so the names before this one are those that count.
    before = ring.segment_name(ring.VIDEO, math.ceil(min(max(until, 0), LATEST)))
    while True:
        rows = texts.window(client, words, before)
        for row in rows:
            if row["start"] + 2 * REACH < first:
                return
            yield row
        if len(rows) < screen_text.WINDOW:
            return
        before = rows[-1]["name"]


def _opened(texts: Texts, client: str, rows: Iterable[dict],
            gone: list[tuple[int, int]]) -> Iterator[dict]:
    """The recordings of these rows, each with its `start`, its `pictures` and its `run`. Two that
    follow each other are of one run where a place can go on from the one to the other. `gone` are
    the stretches that the pairing lost to a deletion.

    A recording that is not opened has no picture here, and a run of its own. It lacks a word, so no
    place goes on over it.
    """
    run, newer = 0, None
    for row in _marked(rows):
        kept = texts.recording(client, row["name"]) if row["open"] else None
        goes_on = kept is not None and kept["state"] != "unread" and kept["reason"] is None
        if not (goes_on and newer is not None and _follows(kept, newer, gone)):
            run += 1
        newer = kept if goes_on else None
        yield {"start": row["start"], "pictures": [], **(kept or {}), "run": run}


def _marked(rows: Iterable[dict]) -> Iterator[dict]:
    """The rows, each with whether its recording is to be opened (`open`): those that have every
    word, and those that begin so near to one of these that their pictures can stand between its
    own."""
    held: collections.deque[dict] = collections.deque()
    has = math.inf      # when the last one began that has every word
    for row in rows:
        while held and held[0]["start"] - row["start"] > REACH:
            yield held.popleft()
        if row["has"]:
            has = row["start"]
            for newer in held:
                newer["open"] = True
        held.append({**row, "open": has - row["start"] <= REACH})
        while held and held[0]["open"]:
            yield held.popleft()
    yield from held


def _follows(older: dict, newer: dict, gone: list[tuple[int, int]]) -> bool:
    """Whether the one recording begins soon enough after the other ended, with nothing between the
    two that was deleted."""
    ended, begins = older["end"], newer["start"]
    return begins - ended <= ring.LATE_SECONDS and not any(
        max(first, ended) < min(last, begins) for first, last in gone)


# The pictures in the order of time

def _backward(recordings: Iterable[dict],
              until: float = math.inf) -> Iterator[tuple[dict, dict]]:
    """The pictures of these recordings from the last one back that begins before `until`, each with
    its recording. The recordings come by when they began, the newest first, and are taken one by
    one, as the next picture needs them.

    The pictures go by where their stretches begin, then by when they were taken, then by the name
    of the recording. A stretch that reaches into the next one, or beyond `until`, ends there.
    """
    held: list[tuple[dict, dict]] = []
    for recording in itertools.chain(recordings, [None]):
        # No picture of this recording begins later than this, and none of an older one.
        latest = -math.inf if recording is None else recording["start"] + REACH
        while held and held[-1][1]["from"] > latest:
            its, picture = held.pop()
            ends, until = min(picture["to"], until), min(picture["from"], until)
            if picture["from"] < ends:
                yield its, {**picture, "to": ends}
        if recording is not None:
            held += [(recording, picture) for picture in recording["pictures"]]
            held.sort(key=lambda one: (one[1]["from"], one[1]["at"], one[0]["name"],
                                       one[0]["client"]))


def _read(texts: Texts, job: str, pairings: Collection[str], start: float,
          end: float) -> list[dict]:
    """The pictures of one computer that were read and whose stretches hold a moment from `start` on
    and before `end`, in the order of time and in the form in which `digest` takes them. `pairings`
    are those of the computer."""
    kept = list(texts.read(job, start, end, pairings))
    pictures = [{"recording": [its["client"], its["name"]],
                 **{key: picture[key] for key in ("at", "from", "to", "lines")}}
                for its, picture in _backward(reversed(kept))
                if picture["state"] == "read" and picture["to"] > start and picture["from"] < end]
    return pictures[::-1]
