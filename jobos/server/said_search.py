"""Finding what was said in the meetings of a job, for the commands and for the owner's request

    GET  /v1/owner/jobs/<job>/said      when words were said in the job's meetings, the newest place
                                        first. The query has `words` and can have `start`, `end`,
                                        `client`, `limit` and `next`, as that of `search` has them
                                        (`jobos.server.text_api`)

The words are in the records, for each sound file of a meeting by themselves
(`jobos.server.hearing`). Of a meeting whose transcript was made as a whole they are in a file of
the archive (`jobos.server.transcribe`). Nothing of an answer is stored. What the search rests on:

- Only words that the server would show are searched (`transcribe.published`), and only while the
  records still have them when the answer is given (`search`). Of a meeting these are the ones that
  are there, also while recordings of it wait to be heard and while it may still be going on.
- A *place* is a stretch of talk of one meeting in which every word was said, by either side. It is
  made of the turns that have one of the words, each of which begins at most `TOGETHER` seconds
  after those before it ended (`_talks`).
- The meetings are gone through from the newest back, and no farther than the answer needs
  (`_in_order`). The lock of the records is held for the list of them, for the words of one meeting
  at a time, and not while a file is read.
- A year has more than a thousand transcripts, and most of them lack the word. To put one together
  takes several times as long as to go through the raw text of its words, so a meeting is passed
  over where that text shows that a word is nowhere in it (`_lacks`). Of a word without a character
  of ASCII it shows nothing, and every transcript is read for one.

Moments are in seconds since 1970, and those of a turn have hundredths of a second.
"""

from __future__ import annotations

import heapq
import itertools
import math
import re
from pathlib import Path
from typing import Collection, Iterable, Iterator

from jobos import files
from jobos.server import engines, notes, text_api, text_search, transcribe
from jobos.server.refused import Refused
from jobos.server.store import Store
from jobos.server.text_search import GIVEN, TextError

TOGETHER = 60
"""How many seconds after the turns before it have ended a turn begins at the most that is of one
place with them."""

TURNS = 3
"""How many turns are given of a place."""

THEN = 2
"""How many of the turns that came next are given after each of them."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/said")
_NEXT = re.compile(r"([0-9]{1,15}):(c_[0-9a-f]+):([0-9]{8}T[0-9]{4}-[0-9a-f]+)")

_PLAIN = re.compile(r"[!#-~]+")
"""What of a word stands in a transcript's file as it is: the visible characters of ASCII, but for
the quotation mark, before which JSON writes a backslash. It writes one before a backslash as well,
and a file that has two is read (`_ODD`)."""

_SHARP_S = b"\\u00df"

_ODD = re.compile(rb"\\(?:\\|u(?:0(?:1(?:30|49|7f)|37e)|1(?:e9[ae]|fef)|212a|fb0[0-6]))")
"""What keeps the raw text of a transcript from showing that it lacks a word: a backslash in what
was said, and each character of which `notes.compared` makes one of ASCII or several, such as the
ligature of f and i. The sharp s, which becomes a double s, is common and is replaced instead."""


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the request, and None for any other one. The listener has let it through its gate for
    the owner's addresses before, and a page key through to what `jobos.server.page` lets it
    read."""
    match = _ADDRESS.fullmatch(path)
    if method != "GET" or not match:
        return None
    service = handler.service
    job = service.store.job(match.group(1))["slug"]
    return 200, search(service.store, service.archive.root, job, service.settings,
                       *text_api.searched(query))


def search(store: Store, root: Path | str, job: str, settings: dict, question: str,
           start: float | None = None, end: float | None = None,
           clients: Collection[str] | None = None, limit: int = GIVEN,
           after: str | None = None) -> dict:
    """The places at which every word of `question` was said in a meeting of the job: `limit` of
    them at the most, by when they begin, the newest first. Of two that begin at once, that of the
    pairing with the smaller identifier comes first. `root` is the server's data directory.

    The words are cut and compared as `text_search.search` does it. `start` and `end` narrow the
    search to the turns that have a moment between the two, and `clients` to the meetings of these
    pairings.

    `places` has for each place

    - `client`, the pairing, and `meeting`, the identifier of the meeting;
    - `from` and `to`, when its first turn with a word begins, and when the last of them has ended;
    - `turns`, `TURNS` of these at the most in the order of time: those that bring a word which none
      before them had, then the earliest of the others. Each has `start`, `end`, `side` and `text`;
    - `more_turns`, how many others there are, and `at`, when the first one that is given begins;
    - `then`, what was said next: after each of `turns` the `THEN` turns of the meeting at the most
      that follow it, in the same form. They stand in the order of time, each once and none that is
      in `turns`. They need not have a word, and can lie after `end`. One that begins more than
      `TOGETHER` seconds after those before it ended is none of them;
    - `left_out`, how many turns lie between the first and the last of all these and are not given;
    - `then_missing`, None where no more than these came next. It is there where words are missing
      in which one more could have been said: `start` is from when on they are, and `waits` says
      whether they are still to come. Where that is so after several of `turns`, it is the last.

    `next` is None where there is no older place. Otherwise it is a word that has the older ones
    given as `after`, together with the same question. It names the last place that was given, so
    words that arrive meanwhile move none of the others.

    `missing` says what was not searched: of the `meetings` that overlap the stretch, how many are
    `without` a whole transcript, and in one `sentence` what the recognition of speech lacks by
    the `settings`, or else what it waits for (`hearing.Heard.held`), None where that is nothing.
    That a file is damaged is known when it is read, so one that the answer did not need is not
    among them. `in_part` says how many of those without have words all the same, because some of
    their recordings are heard and others wait. These words are searched. They count among those
    `without` for an asker who does not know of `in_part` and would take all for searched.

    `open` says how many others overlap the stretch that may still be going on. Those that have
    words are searched as well, and `open_until` has for each of them the moment up to which all
    of its words are there (`hearing.Heard.whole_until`), the earliest first. An asker who does
    not know of `open_until` takes all that are `open` for not searched yet.

    A question without a word, one with too many of them and an `after` that is no such word are
    refused with `bad_query`.
    """
    words, position = text_search.looked_for(question), _position(after)
    first, last = (-math.inf if start is None else start), (math.inf if end is None else end)

    def listed() -> dict[str, dict]:
        """The meetings that were asked for, by their identifiers, as the records have them now."""
        return {meeting["id"]: meeting for meeting in store.meetings(job, end=end, open=True)
                if meeting["end"] > first and (clients is None or meeting["client"] in clients)}

    while True:
        meetings = listed()
        going = {name for name, meeting in meetings.items() if meeting["open"]}
        without = {name for name, meeting in meetings.items()
                   if meeting["state"] != "ready" and not meeting["open"]}
        in_part = {name for name in without if meetings[name]["state"] in ("waiting", "running")
                   and store.heard.said_until(meetings[name]) is not None}
        until = {name: moment for name in going
                 if meetings[name]["state"] in ("waiting", "running", "ready")
                 and (moment := store.heard.whole_until(meetings[name])) is not None}
        there = [meeting for name, meeting in meetings.items()
                 if (name in until if meeting["open"] else name not in without or name in in_part)]
        read: dict[str, str] = {}
        try:
            # Whether there is an older one is told by the one after the last that is given.
            places = list(itertools.islice(_in_order(
                store, root, there, words, first, last, position, without, read), limit + 1))
        except Refused:
            continue
        # A person can have had something deleted since the list was made, also after its words were
        # read. Where the words that a place was found in are not there any more, nothing of them is
        # given, and the search begins anew. That goes by the words and not by the row of their
        # meeting: that of a call changes with every recording that arrives, is measured or heard,
        # and a search that began anew each time would end with the call.
        now = listed()
        if all(name in now and transcribe.has(store, root, now[name], read[name])
               for name in {place["meeting"] for place in places}):
            break
    given = places[:limit]
    return {"places": given, "next": _word(given[-1]) if len(places) > limit else None,
            "missing": {"meetings": len(meetings) - len(going), "without": len(without - going),
                        "in_part": len(in_part), "open": len(going),
                        "open_until": sorted(until[name] for name in until.keys() - without),
                        "sentence": engines.choose(settings)[1] or store.heard.held()}}


# The order of the places, and the word that goes on with them

def _key(place: dict) -> tuple[int, str, str]:
    """What the places are ordered by. No two have the same: those of one meeting lie apart. Two
    meetings of one pairing can both hold a moment, because the sound of the one can go on for some
    seconds where the other begins."""
    return -round(1000 * place["from"]), place["client"], place["meeting"]


def _word(place: dict) -> str:
    """The word that has what comes after this place given."""
    moment, client, meeting = _key(place)
    return f"{-moment}:{client}:{meeting}"


def _position(after: str | None) -> tuple[int, str, str] | None:
    """The key of the place that the word `after` names, None without one."""
    if after is None:
        return None
    named = _NEXT.fullmatch(after)
    if not named:
        raise TextError("bad_query", "`next` is a word that an answer to the same search gave")
    return -int(named[1]), named[2], named[3]


def _latest(meeting: dict) -> int:
    """A moment after which no turn of a meeting begins. Its sound can go on after its end, because
    a file can hold some seconds of the period after its own. That is far from doubling it."""
    return 2 * meeting["end"] - meeting["start"]


def _in_order(store: Store, root: Path | str, meetings: Iterable[dict], words: list[str],
              first: float, last: float, position: tuple[int, str, str] | None,
              without: set[str], read: dict[str, str]) -> Iterator[dict]:
    """The places of these meetings by their keys, those alone that come after `position`. A meeting
    is read when the next place can be one of its own. One that turns out to have no transcript to
    give is added to `without`, and `read` gets the wording of each whose words were read."""
    plain = [part.encode() for word in words for part in _PLAIN.findall(word)]
    found: list[tuple[tuple[int, str, str], dict]] = []
    for meeting in sorted(meetings, key=_latest, reverse=True):
        while found and -found[0][0][0] > 1000 * _latest(meeting):
            yield heapq.heappop(found)[1]
        if position is not None and 1000 * meeting["start"] > -position[0]:
            continue        # all of it comes before the position
        places = _places(store, root, meeting, words, plain, first, last, read)
        if places is None:
            without.add(meeting["id"])
            continue
        for place in places:
            if position is None or _key(place) > position:
                heapq.heappush(found, (_key(place), place))
    while found:
        yield heapq.heappop(found)[1]


# One meeting

def _places(store: Store, root: Path | str, meeting: dict, words: list[str], plain: list[bytes],
            first: float, last: float, read: dict[str, str]) -> list[dict] | None:
    """The places of a meeting in the words of it that are there, None where it has none to give:
    the records have no words of it, and there is no file, the system refuses it, it is damaged or
    of other sound. `Refused` where its words are others by the time they are read.

    They are asked for by their wording, which stands for just these. So `read` says of the words
    of every place whether the records still have them (`transcribe.has`)."""
    try:
        if plain and _lacks(store, root, meeting, plain):
            return []
        named = transcribe.wording(store, root, meeting, True)
        document = named and transcribe.published(store, root, meeting, True, named=named)
        if not document:
            return None
        read[meeting["id"]] = named
        turns, holes = document.get("turns") or [], _holes(meeting, document)
        return [_place(meeting, turns, talk, holes) for talk in _talks(turns, words, first, last)]
    except Refused:
        raise
    except (OSError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
        # All but the first are raised for a file in which somebody left something else than turns.
        return None


def _lacks(store: Store, root: Path | str, meeting: dict, plain: list[bytes]) -> bool:
    """Whether the raw text of a transcript shows that one of these parts of the words that are
    looked for is nowhere in it. `plain` are parts of ASCII alone (`_PLAIN`).

    That text is what the records have of the meeting's words, also where the transcript has a file
    that is older than they are. Where they have nothing, it is the file, which then has to show
    that it is whole and of the sound of the meeting.

    Both are JSON as Python writes it: every visible character of ASCII as itself, and those beyond
    ASCII as `\\uXXXX`. So where a turn has such a part, the raw text has it as well, in small
    letters or in capitals, unless the comparison makes one of its characters of another one
    (`_ODD`). A transcript that has one of those is not judged, and neither is a file that was
    written in another way.
    """
    heard = store.heard.raw(meeting)
    if heard is not None:
        raw = heard.encode()
    else:
        path, _ = transcribe.kept(root, meeting["job"], meeting["id"])
        raw = files.patiently(path.read_bytes)
        if not (raw.isascii() and raw.endswith(b"\n}\n")
                and f'"input": "{meeting["sound"]}"'.encode() in raw):
            return False
    text = raw.lower()
    shown = text.replace(_SHARP_S, b"ss")
    return any(part not in shown for part in plain) and not _ODD.search(text)


def _talks(turns: list[dict], words: list[str], first: float,
           last: float) -> list[list[tuple[int, set[str]]]]:
    """The stretches of talk in which every word was said between `first` and `last`: of each the
    turns that have one of the words, by their places in `turns`, with the words that they have."""
    talks: list[list[tuple[int, set[str]]]] = []
    ended = -math.inf
    for number, turn in enumerate(turns):
        if turn["end"] <= first or turn["start"] >= last:
            continue
        text = notes.compared(turn["text"])
        has = {word for word in words if word in text}
        if not has:
            continue
        # JSON can hold a time that is no moment, and a place that begins at none has no order.
        if not (math.isfinite(turn["start"]) and math.isfinite(turn["end"])):
            raise ValueError("a turn has a time that is no moment")
        if turn["start"] - ended > TOGETHER:
            talks.append([])
        talks[-1].append((number, has))
        # The beginning counts too: a file that somebody changed can have a turn end before it.
        ended = max(ended, turn["start"], turn["end"])
    return [talk for talk in talks if set().union(*(has for _, has in talk)) == set(words)]


def _holes(meeting: dict, document: dict) -> list[dict]:
    """The stretches of a meeting whose words are not in its transcript, in the order of time, each
    with its `start`, its `end` and whether it `waits` to be made into words. What a meeting that
    may still be going on, or of which the last recordings wait, has after its words is one too."""
    holes = list(document.get("missing") or ())
    if meeting["open"] or meeting["state"] != "ready" and document["said_until"] < meeting["end"]:
        holes.append({"start": document["said_until"], "end": math.inf, "waits": True})
    return holes


def _next(turns: list[dict], number: int, holes: list[dict]) -> tuple[range, dict | None]:
    """The places in `turns` of those that came next after the one at `number`, as `then` has them,
    and the hole in which there can be another one, None where there is none."""
    ended, after = max(turns[number]["start"], turns[number]["end"]), number + 1
    hole = next((hole for hole in holes if hole["end"] > ended), None)
    for turn in turns[after:after + THEN]:
        if (not (math.isfinite(turn["start"]) and math.isfinite(turn["end"]))
                or turn["start"] - ended > TOGETHER or hole and turn["start"] >= hole["start"]):
            break
        after += 1
        ended = max(ended, turn["start"], turn["end"])
    full = after > number + THEN or not hole or hole["start"] - ended > TOGETHER
    return range(number + 1, after), None if full else hole


def _place(meeting: dict, turns: list[dict], talk: list[tuple[int, set[str]]],
           holes: list[dict]) -> dict:
    """A stretch of talk as the answer has it."""
    bring, others, known = [], [], set()
    for number, has in talk:
        (others if has <= known else bring).append(number)
        known |= has
    given, shown, hole = sorted([*bring, *others][:TURNS]), set(), None
    for number in given:
        then, missing = _next(turns, number, holes)
        shown |= {number, *then}
        hole = missing or hole

    def told(numbers: Iterable[int]) -> list[dict]:
        return [{key: turns[number][key] for key in ("start", "end", "side", "text")}
                for number in sorted(numbers)]

    said = [turns[number] for number, _ in talk]
    return {"client": meeting["client"], "meeting": meeting["id"], "from": said[0]["start"],
            "to": max(turn["end"] for turn in said), "at": turns[given[0]]["start"],
            "turns": told(given), "more_turns": len(talk) - len(given),
            "left_out": max(shown) - min(shown) + 1 - len(shown),
            "then": told(shown.difference(given)),
            "then_missing": hole and {key: hole[key] for key in ("start", "waits")}}
