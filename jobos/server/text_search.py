"""Questions about the words that stood on the recorded screens.

The words are in the server's records (`jobos.server.screen_text`), and nothing of an answer is
stored. Four functions answer:

- `search` finds the places at which words stood on a screen, the newest first.
- `reading` says what a stretch of time holds and what is missing in it, so that nobody takes an
  empty answer for "it was never on the screen".
- `progress` counts the recordings of a stretch by how far their reading is.
- `asked` gathers what the text of a stretch is made of (`digest.tell`).

What they rest on:

- A *picture* stands for a stretch of time. A recorder begins a file before it ends the one before,
  so two recordings of a pairing can both hold some seconds. Those count for the later one alone: a
  stretch ends at the latest where the next recording begins, and a picture that is left without
  one counts for nothing (`_backward`).
- A *place* is made of pictures of one pairing that were read, have every word, and follow each
  other. It ends at a picture that lacks a word and at one whose reading failed. It ends at a
  recording that has one of the words nowhere, that is not read or was given up, at a time that was
  deleted, and where no recording begins within `ring.LATE_SECONDS` after one that ended. A picture
  that still waits for its reading ends nothing (`_places`).
- Of a place its last picture is shown and no other. So it also ends at an earlier picture of
  *another window* that has a line with one of the words which the last one lacks: nobody would
  learn of that line. A line that stands in both, such as the button of a panel, holds nothing
  together and parts nothing, and one that grows while somebody types it stays in one window. The
  log says which window a picture shows (`front.window_of`), so without one nothing ends there.
- Asked for an *application*, the search takes a picture that was taken while another one was in
  front for one that lacks the words, and one of its own for the times in which it was in front
  (`front.of_picture`). A place ends where it was left. All that is told by the log of the windows
  (`front`), so of a time without a log nothing is found (`_while`).
- JobOS's own *page* is recorded like every window, with the words that somebody looks for in its
  field. A place shows it all the time or not at all, and `search` gives those that do behind all
  others. The log says which these are (`_own`), so without one there are none.
- A *computer* is all its pairings, under the one that stands for it (`timeline.computers`).

Each pairing is gone through from its newest recording back, and no farther than the answer needs.
The lock of the records is held for one statement at a time, because every delivery needs it as
well: for a window of recordings, whether they have the words or not, and for each recording that is
opened. So the records can change while a question is answered.

Moments are in seconds since 1970, and the pictures' have thousandths. A stretch goes from its
first moment up to its last, which is not part of it. No function here reads a clock.
"""

from __future__ import annotations

import functools
import heapq
import itertools
import math
import re
from typing import Callable, Collection, Iterable, Iterator

from jobos import ring
from jobos.server import (digest, engines, front, meetings, notes, screen_text, text_engines,
                          timeline, transcribe)
from jobos.server.screen_text import DAY, REACH, Texts
from jobos.server.store import Client, Store

GIVEN, MOST = 20, 100
"""How many places an answer has where the question does not say, and how many it can ask for."""

WORDS = 997
"""How many words a search has at the most. `Texts.window` asks for each of them in one expression,
and SQLite bounds the depth of an expression."""

LINES = 3
"""How many lines are given of a place."""

FEW = 3
"""How many places an answer has at the most for each to have the rows `around` its lines as well.
Where few are found the question is mostly about what stands there, and the line that answers it
need not have one of the words."""

ROWS, ROOM = 9, 900
"""How many rows these are at the most, and how many characters they have together."""

AROUND = 3600
"""How many seconds before and after a moment have the pictures from which the desktop's own lines
are learned, such as a panel (`digest`)."""

BACK_DAYS = 7
"""How many days back recordings are read where `screen_text.back_days` does not say."""

FOR_THE_CUT = ("said", "sound", "known", "lasted")
"""What `asked` has of a meeting for the cut of a day alone. No request answers with it."""

LATEST = 32_503_680_000
"""The beginning of the year 3000. Windows has no date for a moment much later than this."""

OWN = "own"
"""What `next` has or begins with once the places of JobOS's own page have their turn."""

_MARKS = re.compile(r"[\W_]+")
"""What does not count where two titles or two lines are held against each other. An editor marks
its title as long as the text is not saved, and one line of a screen is not read with the same
blanks and marks in every picture. Digits count: two files can differ in a number alone, and so can
two lines."""

_NEXT = re.compile(rf"{OWN}|(?:{OWN},)?c_[0-9a-f]+:[0-9]{{1,15}}(?:,c_[0-9a-f]+:[0-9]{{1,15}})*")


class TextError(Exception):
    """A question that cannot be answered as it was asked. `code` is a stable word for the caller:
    `bad_query`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def search(store: Store, job: str, question: str, start: float | None = None,
           end: float | None = None, clients: Collection[str] | None = None, limit: int = GIVEN,
           after: str | None = None, app: str | None = None) -> dict:
    """The places at which every word of `question` stood on a screen of the job, the newest first
    and `limit` of them at the most. Those that show JobOS's own page come behind all others, the
    newest of them first.

    The words are what is left of the question when it is cut at its blanks. They are compared as
    the search of the notes compares them (`notes.compared`), and a word is found inside of a longer
    one. The mark that stands in the place of something secret has none (`screen_text.searched`).
    `start` and `end` narrow the search to the pictures whose stretches hold a moment between the
    two, `clients` to these pairings, and `app` to the pictures that were taken while an
    application with that in its name was in front.

    `places` has for each place

    - `client`, the pairing, and `from` and `to`, cut to what was asked;
    - `at`, the exact moment of its last picture, and `moment`, the same as text with its three
      decimals. The request `frame` takes that text as `at` and shows this picture. Where the next
      recording has a picture of the very same moment, it shows that one. The moment can lie before
      `from` or after `to`: a picture stands for as long as the screen looks so, also over a look
      into another application;
    - `size`, the width and the height of this picture as it was recorded. A `box` is in these
      measures, and `frame` can give the picture in others;
    - `title`, that of the window in this picture (`digest.heading`);
    - `lines`, those of this picture that hold one of the words, without the ones in a row that says
      no more than the title does: `LINES` of them, first those with the most of the words, and of
      those with as many the topmost. Each has `text` and `box`, its left, top, width and height in
      the recorded picture;
    - `more_lines`, how many others there are;
    - `around`, only where one answer has all places, and no more than `FEW` of them are not of
      JobOS's own page: what stands next to those lines on the screen, as the texts of some rows
      (`_around`). A place of that page has none, and neither has one at whose moment something was
      left out;
    - `own`, whether it shows JobOS's own page.

    `next` is None where there is no further place. Otherwise it is a word that has the further ones
    given as `after`, together with the same question. It names the pairings of which a place was
    given, each with the `from` of the last one in thousandths of a second. Once all others are
    given it begins with `OWN`, and is about the places of JobOS's own page alone.

    A question without a word, one with more than `WORDS` and an `after` that is no such word are
    refused with `bad_query`.
    """
    words = looked_for(question)
    behind, begun = _begun(after)
    if app is not None:
        front.having(app)       # refuses one without a letter, also where nothing is searched
    first, last = _ends(start, end)
    paired = [client for client in store.clients() if client.job == job]
    stands, gone = timeline.computers(paired), deleted(store, job)
    of_the_page = front.of_the_page(one["name"] for one in store.jobs())
    aside: list[dict] = []

    def places(own: bool, begun: dict[str, float]) -> Iterator[dict]:
        """Those that show JobOS's own page, or the others, from where each pairing has `begun`. As
        many of the other kind as an answer can need are put `aside` on the way."""
        for place in heapq.merge(
                *(_places(store.screen_text, client.id, words, first,
                          min(last, begun.get(client.id, math.inf)), gone.get(client.id, []),
                          _always if app is None else _while(store.front, client.id, app),
                          _in_front(store.front, client.id), of_the_page)
                  for client in paired if clients is None or client.id in clients),
                key=lambda place: (-place["to"], place["client"])):
            if place["own"] is own:
                yield place
            elif len(aside) <= limit:
                aside.append(place)

    # Whether there is a further one is told by the one after the last that is given.
    found = [] if behind else list(itertools.islice(places(False, begun), limit + 1))
    if len(found) <= limit and not behind:
        # All others are given. A search from the newest on has met the page's own on its way
        # through all of them. One that goes on from an earlier answer has not met the newest.
        behind, begun = True, {}
    if behind:
        found += itertools.islice(aside if after is None else places(True, begun),
                                  limit + 1 - len(found))
    given = found[:limit]
    begun.update((place["client"], place["from"]) for place in given if place["own"] is behind)
    onward = [OWN] if behind else []
    onward += [f"{client}:{round(1000 * at)}" for client, at in sorted(begun.items())]
    # A place is told in one way in all answers to a question, so the last of several has no more.
    few = (after is None and len(found) <= limit
           and sum(not place["own"] for place in given) <= FEW)
    return {
        "places": [_shown(store, job, place, words,
                          [one for one in stands if stands[one] == stands[place["client"]]], few)
                   for place in given],
        "next": ",".join(onward) if len(found) > limit else None}


def reading(store: Store, job: str, settings: dict, start: float | None = None,
            end: float | None = None, clients: Collection[str] | None = None,
            windows: bool = False, now: float | None = None) -> dict:
    """What the stretch from `start` to `end` holds of the screens of a job, or all that was ever
    recorded where neither is given. `clients` narrows it to these pairings.

    `engine` is what the words are read with, by the records, and None where nothing was read yet.
    `sentence` says what keeps them from being read: by the `settings` of the server, that the
    reading is turned off or that its engine is missing, and else what the server noted when the
    engine failed. It is None where nothing does.

    `computers` are all that were asked for, by their identifiers. Each has `client`; `skipped`,
    whether the settings leave its screens out; and six lists of stretches, each a pair of its ends,
    in the order of time and cut to what was asked (`_held`). `read_from` and `read_to` are the
    first and the last moment that was read whole or in part, None where nothing was. What is
    missing between the two, the lists say.

    With `windows` each computer has one more such list, `unnoted`: what was recorded and has no log
    of the windows (the function of that name). With `now`, the moment of the question, one that
    records then has `coming`, what of the stretch is recorded and not here yet (`_coming`).
    """
    state = store.screen_text.state()
    skipped = text_engines.skipped(settings, store.clients())
    computers = []
    for computer, pairings in _computers(store, job, clients):
        held = _held(store, job, pairings, start, end)
        if windows:
            held["unnoted"] = unnoted(store, job, pairings, start, end)
        read = [*held["read"], *held["in_part"]]
        held |= _coming(store, computer, pairings, start, end, now)
        computers.append({"client": computer.id, "skipped": computer.id in skipped, **held,
                          "read_from": min((begins for begins, _ in read), default=None),
                          "read_to": max((ends for _, ends in read), default=None)})
    return {"engine": state["engine"] if state else None,
            "sentence": _kept_from_reading(state, settings), "computers": computers}


def _kept_from_reading(state: dict | None, settings: dict) -> str | None:
    """What keeps the words from being read, by the settings and what the server noted (`reading`),
    and None where nothing does."""
    return text_engines.choose(settings)[1] or (state["sentence"] if state else None)


def progress(store: Store, job: str, settings: dict, now: float, start: float | None = None,
             end: float | None = None, clients: Collection[str] | None = None,
             windows: bool = False) -> dict:
    """How far the reading of a stretch is, in numbers: `reading` for the stretch, and `computers`,
    each with `client` and how many of its picture recordings there are. Where neither `start` nor
    `end` is given, it is about the days that are read by themselves, up to `now`. `windows` is for
    `reading`.

    `recordings` is all of them, and each is one of `read`, `in_part`, `waiting`, `passed_over` and
    `failed`. One is passed over that is not read and will not be: it began longer ago than
    `screen_text.back_days` or `keep_days` say, its file was deleted for its age, or its computer is
    not read. `wordless` is how many have no word on the pictures that were read.
    """
    back, keep = back_days(settings), _days(settings, "keep_days")
    if start is None and end is None:
        start = int(now) - DAY * back
    skipped = text_engines.skipped(settings, store.clients())
    computers = []
    for computer, pairings in _computers(store, job, clients):
        numbers = dict.fromkeys(("recordings", "read", "in_part", "waiting", "passed_over",
                                 "failed", "wordless"), 0)
        for one in store.screen_text.recordings(job, start, end, pairings):
            state = one["state"]
            if state == "unread":
                passed = (one["pruned"] or one["client"] in skipped
                          or one["start"] < now - DAY * min(back, keep or back))
                state = "passed_over" if passed else "waiting"
            numbers["recordings"] += 1
            numbers[state] += 1
            numbers["wordless"] += one["wordless"]
        computers.append({"client": computer.id, **numbers})
    return {"reading": reading(store, job, settings, start, end, clients, windows, now),
            "computers": computers}


def _waits(store: Store, job: str, settings: dict, now: float, start: float, end: float,
           pairings: list[str]) -> bool:
    """Whether recordings of a computer's screen in a stretch are still to be read."""
    if _kept_from_reading(store.screen_text.state(), settings) is not None:
        return False
    [numbers] = progress(store, job, settings, now, start, end, pairings)["computers"]
    return numbers["waiting"] > 0


def asked(store: Store, job: str, settings: dict, start: float, end: float, now: float,
          offset: int = 0, clients: Collection[str] | None = None, app: str | None = None) -> dict:
    """What `digest.tell` makes its text of, for the stretch from `start` to `end`: it says what is
    in it. `offset` is the asker's distance from UTC in minutes.

    The `meetings` of a computer are those that overlap the stretch, as `meetings.shown` gives them,
    without one that may still be going on.
    `around` has the pictures of the `AROUND` seconds before the stretch and after it. `windows` are
    those that were in front in the stretch and in the same time around it, and are missing where
    the computer has no log of all that. `untouched` are the times in all that in which nobody
    touched a key or the mouse, and `touched` those in which somebody did, at least once a minute,
    each as a pair of moments. Either is missing where it has none, and both where the computer
    does not say it. Beside the windows `waits` is there and True where recordings of the stretch
    are still to be read. `coming` is as `reading` has it.

    With `app` nothing is told but the pictures that were taken while an application with that in
    its name was in front. Each computer then has `unnoted` as well, what was recorded and has no
    log of the windows.

    More of it is for the cut of a day into stretches of work, which counts minutes: `in_part`, as
    `reading` has it; `pairings`, the stretches in which each pairing of the computer recorded the
    screen, as `[client, from, to]` in the order of time; and of each meeting `said`, the beginning
    of its first turn and the end of its last as a pair, None where there are no words; `sound`, the
    stretches in which its sound was recorded; `known`, the start and the end by which the records
    know it (`meetings.told`); and `lasted`, when it began and when it ended, None for what nobody
    knows (`meetings.lasted`).
    """
    if app is not None:
        front.having(app)       # refuses one without a letter, also for a job without computers
    missing = engines.choose(settings)[1]
    # The records give the meetings that begin in a stretch, so those of the day before are asked
    # for as well.
    there = [{**meetings.shown(told, missing), "said": _said(store, meeting),
              "sound": _sound(store, meeting), "known": [meeting["start"], meeting["end"]],
              "lasted": [*meetings.lasted(store, meeting, told["start"], told["end"])]}
             for meeting in store.meetings(job, start - DAY, end) if meeting["end"] > start
             for told in [meetings.told(store, meeting)]
             if told["end"] > start and told["start"] < end]
    computers = []
    for computer, pairings in _computers(store, job, clients):
        held = _held(store, job, pairings, start, end)
        pictures: list[dict] = []
        around: list[dict] = []
        windows = store.front.between(pairings, start - AROUND, end + AROUND)
        untouched, touched = store.front.touches(pairings, start - AROUND, end + AROUND)
        left_out = [window for window in windows if window["left_out"]]
        for picture in _read(store.screen_text, job, pairings, start - AROUND, end + AROUND):
            if picture["to"] > start and picture["from"] < end:
                pictures.append(picture)
            elif not digest.plain(picture, left_out):
                around.append(picture)
        computers.append({
            "client": computer.id, "name": computer.name,
            **{name: held[name] for name in ("recorded", "deleted", "unread", "in_part", "failed")},
            "pairings": _by_pairing(store, job, pairings, held["recorded"], start, end),
            "pictures": pictures, "around": around, **({"windows": windows} if windows else {}),
            **({"untouched": untouched} if untouched else {}),
            **({"touched": touched} if touched else {}),
            **_coming(store, computer, pairings, start, end, now),
            **({"waits": True} if windows and held["unread"]
               and _waits(store, job, settings, now, start, end, pairings) else {}),
            "meetings": [meeting for meeting in there if meeting["client"] in pairings],
            **({} if app is None else {"unnoted": unnoted(store, job, pairings, start, end)})})
    return {"start": start, "end": end, "now": now, "offset": offset, "computers": computers,
            **({} if app is None else {"application": app})}


def _said(store: Store, meeting: dict) -> list[float] | None:
    """When the first turn of a meeting begins, and when the last one to end does. None where it has
    no transcript yet, and where nobody said a word."""
    # The records lie in the server's data directory (`run.store_path`).
    document = transcribe.published(store, store.path.parent, meeting) or {}
    turns = document.get("turns")
    if not turns:
        return None
    return [min(turn["start"] for turn in turns), max(turn["end"] for turn in turns)]


def _sound(store: Store, meeting: dict) -> list[list[int]]:
    """The stretches of a meeting in which its sound was recorded."""
    files = store.segments(meeting["job"], meeting["start"], meeting["end"], ring.AUDIO)
    return _joined((file["start"], ring.period_end(file["start"]) if file["ended"] is None
                    else file["ended"]) for file in files if file["client"] == meeting["client"])


def _by_pairing(store: Store, job: str, pairings: list[str], recorded: list[list[float]],
                start: float, end: float) -> list[list]:
    """The stretches in which the pairings of one computer recorded its screen, each with its
    pairing. `recorded` are those of all of them together."""
    if len(pairings) == 1:
        return [[*pairings, *span] for span in recorded]
    return sorted(([pairing, *span] for pairing in pairings
                   for span in _held(store, job, [pairing], start, end)["recorded"]),
                  key=lambda one: (one[1:], one[0]))


# What was asked for

def looked_for(question: str) -> list[str]:
    """The words of a question in the form in which they are compared. One without a word and one
    with more than `WORDS` are refused. The search in what was said takes its words from here too
    (`said_search`)."""
    words = [notes.compared(_kept(word)) for word in question.split()]
    if not words:
        raise TextError("bad_query", "a search needs a word that is looked for")
    if len(words) > WORDS:
        raise TextError("bad_query", f"a search takes {WORDS} words at the most")
    return words


def _kept(word: str) -> str:
    """A word as the records can hold it. Half of a surrogate pair is no character: SQLite takes no
    text that has one, and `Texts` keeps a question mark in its place."""
    return word.encode("utf-8", "replace").decode()


def _begun(after: str | None) -> tuple[bool, dict[str, float]]:
    """Whether by `after` the places of JobOS's own page have their turn, and for each pairing that
    it names the moment at which its last place began."""
    if after is None:
        return False, {}
    if not _NEXT.fullmatch(after):
        raise TextError("bad_query", "`next` is a word that an answer to the same search gave")
    parts = after.split(",")
    behind = parts[0] == OWN
    return behind, {client: int(at) / 1000
                    for client, at in (one.split(":") for one in parts[behind:])}


def back_days(settings: dict) -> int:
    """How many days back recordings are read by themselves."""
    return _days(settings, "back_days") or BACK_DAYS


def _days(settings: dict, key: str) -> int:
    """A number of days in the settings of the reading, 0 where it is not set or is none."""
    days = text_engines.options(settings).get(key)
    return days if type(days) is int and days > 0 else 0


def _computers(store: Store, job: str,
               clients: Collection[str] | None) -> list[tuple[Client, list[str]]]:
    """The computers of a job that were asked for, by their identifiers: for each the pairing that
    stands for it, and the identifiers of those of its pairings that were asked for."""
    paired = {client.id: client for client in store.clients() if client.job == job}
    together: dict[str, list[str]] = {}
    for client, computer in timeline.computers(paired.values()).items():
        if clients is None or client in clients:
            together.setdefault(computer, []).append(client)
    return [(paired[computer], together[computer]) for computer in sorted(together)]


# What a stretch holds

def _held(store: Store, job: str, pairings: list[str], start: float | None,
          end: float | None) -> dict[str, list[list[float]]]:
    """The stretches of one computer between `start` and `end`, by what became of them. Those of a
    list that lie no more than `ring.LATE_SECONDS` apart are one.

    `recorded`  its screen was recorded.
    `deleted`   what was recorded was deleted at a person's word, and nothing was recorded since.
    `read`, `in_part`, `unread`, `failed`
                how the reading of what was recorded stands (`Texts.recordings`). No two of these
                four overlap. The file of a period goes on for some seconds after the next one was
                begun, and those seconds count for the next one alone. A short recording that stands
                otherwise parts the ones beside it.
    """
    recordings = store.screen_text.recordings(job, start, end, pairings)
    gone = deleted(store, job)
    recorded = _joined((one["start"], one["end"]) for one in recordings)
    held = {"recorded": recorded,
            "deleted": _without(_joined(sorted(
                lost for pairing in pairings for lost in gone.get(pairing, []))), recorded),
            "read": [], "in_part": [], "unread": [], "failed": []}
    following = [*(one["start"] for one in recordings[1:]), math.inf]
    for state, those in itertools.groupby(zip(recordings, following),
                                          key=lambda one: one[0]["state"]):
        held[state] += _joined((one["start"], min(one["end"], begins)) for one, begins in those)
    return {name: _cut(stretches, *_ends(start, end)) for name, stretches in held.items()}


def _coming(store: Store, computer: Client, pairings: list[str], start: float | None,
            end: float | None, now: float | None) -> dict[str, list[list[float]]]:
    """Under `coming`, as a list of one stretch, what of the time between the two moments a computer
    has recorded that is not here yet at the moment `now` (`timeline.recorded_since`). Nothing
    where there is none, and where the pairing in force is none of these."""
    since = (timeline.recorded_since(store, computer, now)
             if now is not None and computer.id in pairings else None)
    coming = [] if since is None else _cut([[since, now]], *_ends(start, end))
    return {"coming": coming} if coming else {}


def is_coming(store: Store, job: str, start: float, end: float, now: float) -> bool:
    """Whether a computer of the job has recorded something of a stretch that is not here yet."""
    return any(_coming(store, computer, pairings, start, end, now)
               for computer, pairings in _computers(store, job, None))


def unnoted(store: Store, job: str, pairings: list[str], start: float | None,
            end: float | None) -> list[list[float]]:
    """What a computer with these pairings recorded of its screen between the two moments without a
    log of its windows, in the order of time and cut at both. None stands for no such end.

    A file of the log ends with its last write and the next one begins a moment later, and neither
    does so with its recording. So where the log goes on beside them, no more than
    `ring.LATE_SECONDS` without one are none. That is told by the whole recordings and those next
    to them, and not by the time that was asked for, which can be shorter itself."""
    first, last = _ends(start, end)
    recorded = _joined((one["start"], one["end"]) for one in store.screen_text.recordings(
        job, first - ring.LATE_SECONDS, last + ring.LATE_SECONDS, pairings))
    if not recorded:
        return []
    noted = _joined(store.front.noted(pairings, recorded[0][0], recorded[-1][1]))
    whole = {tuple(stretch) for stretch in recorded}
    return _cut([[begins, ends] for begins, ends in _without(recorded, noted)
                 if ends - begins > ring.LATE_SECONDS or (begins, ends) in whole], first, last)


def _ends(start: float | None, end: float | None) -> tuple[float, float]:
    """The two ends of what was asked for, where None stands for no end."""
    return (-math.inf if start is None else start), (math.inf if end is None else end)


def _cut(stretches: list[list[float]], first: float, last: float) -> list[list[float]]:
    """What of these stretches lies between the two moments."""
    return [[max(first, begins), min(last, ends)] for begins, ends in stretches
            if max(first, begins) < min(last, ends)]


def _joined(stretches: Iterable[tuple[int, int]]) -> list[list[int]]:
    """These stretches, which come by where they begin, with those as one that overlap or lie no
    more than `ring.LATE_SECONDS` apart."""
    found: list[list[int]] = []
    for begins, ends in stretches:
        if found and begins - found[-1][1] <= ring.LATE_SECONDS:
            found[-1][1] = max(found[-1][1], ends)
        else:
            found.append([begins, ends])
    return found


def _without(stretches: list[list[int]], others: list[list[int]]) -> list[list[int]]:
    """What is left of `stretches` where `others` are taken out. No two of a list overlap, and both
    are in the order of time, so each is gone through once."""
    left, at = [], 0
    for begins, ends in stretches:
        while at < len(others):
            first, last = others[at]
            if ends <= first:
                break
            left.append([begins, first])
            begins = max(begins, last)
            if ends < last:
                break               # the next stretch can lie in it as well
            at += 1
        left.append([begins, ends])
    return [[begins, ends] for begins, ends in left if begins < ends]


def deleted(store: Store, job: str) -> dict[str, list[tuple[int, int]]]:
    """For each pairing that lost recordings at a person's word the first and the last moment of
    what it lost, each time."""
    gone: dict[str, list[tuple[int, int]]] = {}
    for made in store.deletions(job):
        for client, (first, last) in made["removed"].items():
            gone.setdefault(client, []).append((first, last))
    return gone


def _shown(store: Store, job: str, place: dict, words: list[str], pairings: list[str],
           few: bool) -> dict:
    """A place as the answer has it. `pairings` are those of its computer, and `few` says whether
    the answer has so few places that each is told with what stands around its lines."""
    picture, at = place["picture"], place["picture"]["at"]
    windows = store.front.between(pairings, at - AROUND, at + AROUND)
    left_out = [window for window in windows if window["left_out"]]
    around = [one for one in _read(store.screen_text, job, pairings, at - AROUND, at + AROUND)
              if not digest.plain(one, left_out)]
    if not any(one["at"] == at for one in around):
        # The records have lost the picture since it was found.
        around = [picture]
    # Each pairing keeps a log of its own, by which its pictures go in `_while` too.
    heading = digest.heading(around, at, [window for window in windows
                                          if window["client"] == place["client"]])
    asked = set(words)

    def has(line: dict) -> int:
        """How many of the words stand in a line."""
        return sum(word in screen_text.searched(line["text"]) for word in asked)

    # A short word, such as the letter of a row, stands in most lines of a screen.
    lines = sorted((line for number, line in enumerate(picture["lines"])
                    if number not in heading["own"] and has(line)),
                   key=lambda line: (-has(line), line["top"], line["left"]))
    shown = {"client": place["client"], "at": at, "moment": f"{at:.3f}", "size": place["size"],
             "from": place["from"], "to": place["to"], "title": heading["title"],
             "lines": [{"text": line["text"],
                        "box": [line[side] for side in ("left", "top", "width", "height")]}
                       for line in lines[:LINES]],
             "more_lines": len(lines[LINES:]), "own": place["own"]}
    # Nothing tells which of the rows are of a window that is left out.
    if few and not place["own"] and heading["title"] != digest.NOT_NAMED:
        shown["around"] = _around(picture["lines"], lines[:LINES], heading["own"],
                                  digest.desktop(around))
    return shown


def _around(lines: list[dict], given: list[dict], title: list[int],
            is_own: Callable[[dict], bool]) -> list[str]:
    """What stands next to the lines that are `given` of a picture: the rows that are nearest to one
    of them in height, from the top. They are `ROWS` at the most, and no more than have `ROOM`
    together. Of two that are as near the one below comes first, because a text goes on there. Where
    no line is given the words stand in the title alone, and the rows are those next to that.

    They are rows and not lines because a recognizer makes a line of every entry of a menu and of
    every cell of a table. A row with a given line is among them where it has another one too. The
    row of the `title`, of which the places are named, is not, and neither are the desktop's own
    lines. A window that stood there most of the time, as on a second screen, looks like the
    desktop. So where the given lines seem to be of the desktop as well, nothing is taken for it.
    """
    beside = given or [lines[number] for number in title]
    everything = all(map(is_own, beside))
    rows = digest.rows([line for number, line in enumerate(lines)
                        if number not in title and (everything or not is_own(line))])
    rows = [(text, of) for text, of in rows if any(line not in given for line in of)]

    def away(number: int) -> tuple[int, bool]:
        top = rows[number][1][0]["top"]
        return min((abs(top - line["top"]), top < line["top"]) for line in beside)

    near, room = [], ROOM
    for number in sorted(range(len(rows)), key=away)[:ROWS]:
        room -= len(rows[number][0])
        if room < 0:
            break
        near.append(number)
    return [rows[number][0] for number in sorted(near)]


# The places of one pairing

Times = Callable[[dict, dict], list[tuple[float, float, dict]]]
"""A function that says of a recording and one of its pictures for which times the picture counts,
as `front.of_picture` does. No time is given for one that does not."""


def _while(log: front.Front, client: str, app: str) -> Times:
    """The times for which the pictures of a pairing show an application with `app` in its name."""
    its = front.having(app)

    @functools.lru_cache(maxsize=2)     # Where two recordings overlap, their pictures take turns.
    def turns(start: float, end: float) -> list[dict]:
        # The log goes into a new file when the recording does. What lies between two files is told
        # by the windows on both sides (`front.joined`), so both are asked for.
        return front.turns(log.between([client], start - ring.LATE_SECONDS,
                                       end + ring.LATE_SECONDS))

    def times(recording: dict, picture: dict) -> list[tuple[float, float, dict]]:
        # A place has thousandths of a second, and so has the word with which a search goes on.
        parts = front.of_picture(picture, turns(recording["start"], recording["end"]))
        found = [(round(begins, 3), round(ends, 3), turn) for begins, ends, turn in parts
                 if its(turn["name"])]
        return [one for one in found if one[0] < one[1]]

    return times


def _in_front(log: front.Front, client: str) -> Callable[[dict, dict], dict | None]:
    """A function that says of a recording of a pairing and one of its pictures which window was in
    front when the picture was taken (`front.window_of`)."""
    @functools.lru_cache(maxsize=2)     # as in `_while`
    def windows(start: float, end: float) -> list[dict]:
        return log.between([client], start - ring.LATE_SECONDS, end + ring.LATE_SECONDS)

    return lambda recording, picture: front.window_of(
        picture, windows(recording["start"], recording["end"]))


def _always(_: dict, picture: dict) -> list[tuple[float, float, dict]]:
    """Where no application was asked for, a picture counts for all the time for which it stands."""
    return [(picture["from"], picture["to"], {"start": -math.inf, "until": math.inf})]


def _places(texts: Texts, client: str, words: list[str], first: float, until: float,
            gone: list[tuple[int, int]], times: Times,
            in_front: Callable[[dict, dict], dict | None],
            of_the_page: Callable[[dict], bool]) -> Iterator[dict]:
    """The places of a pairing between `first` and `until`, the newest first. Each has `picture`,
    its last one, and the `size` of that, beside `client`, `from` and `to`. A picture counts for its
    `times`, and one that has none is one that lacks the words. `in_front` gives the window that a
    picture shows. All pictures of a place show JobOS's own page (`of_the_page`), or none does, and
    `own` says which. Its `window` and its `lines` with one of the words are those of the last one,
    so what ends a place is the same for a search that goes on from an earlier answer."""
    place = None
    rows = _rows(texts, client, words, first, until)
    for recording, picture in _backward(_opened(texts, client, rows, gone)):
        if picture["to"] <= first:
            break
        if picture["state"] == "waiting":
            continue
        # One whose reading failed has no line, and so it lacks every word.
        shown = screen_text.searched("\n".join(line["text"] for line in picture["lines"]))
        # What a picture shows is told by all the time for which it stands, also beyond `until`.
        there = times(recording, picture) if all(word in shown for word in words) else []
        there = [(begins, min(ends, until), turn) for begins, ends, turn in there if begins < until]
        window = in_front(recording, picture) if there else None
        page = window is not None and of_the_page(window)
        its = window and (window["name"],
                          _MARKS.sub("", screen_text.searched(window["title"] or "")))
        lines = {_MARKS.sub("", line) for line in shown.split("\n")
                 if any(word in line for word in words)} if there else set()
        if place is not None and not (
                there and recording["run"] == place["run"] and page == place["own"]
                and (None in (its, place["window"]) or its == place["window"]
                     or lines <= place["lines"])):
            yield place
            place = None
        for begins, ends, turn in reversed(there):
            if ends <= first:
                break
            # The application was left where one turn ended before the other began.
            if place is not None and turn["until"] < place["turn"]["start"]:
                yield place
                place = None
            if place is None:
                place = {"client": client, "to": ends, "picture": picture,
                         "size": recording["size"], "run": recording["run"], "own": page,
                         "window": its, "lines": lines}
            place["from"], place["turn"] = max(first, begins), turn
    if place is not None:
        yield place


def _rows(texts: Texts, client: str, words: list[str], first: float,
          until: float) -> Iterator[dict]:
    """The picture recordings of a pairing that can hold a moment between `first` and `until`, the
    newest first, as `Texts.window` has them. A window is asked for when the one before it is used
    up."""
    # A name says when its recording began, so the names before this one are those that count.
    before = ring.segment_name(ring.VIDEO, math.ceil(min(max(until, 0), LATEST)))
    while True:
        rows = texts.window(client, words, before)
        for row in rows:
            if row["start"] + REACH < first:
                return
            yield row
        if len(rows) < screen_text.WINDOW:
            return
        before = rows[-1]["name"]


def _opened(texts: Texts, client: str, rows: Iterable[dict],
            gone: list[tuple[int, int]]) -> Iterator[dict]:
    """The recordings of these rows, each with its `client`, its `start`, its `pictures` and its
    `run`. Two that follow each other are of one run where a place can go on from the one to the
    other. `gone` are the stretches that the pairing lost to a deletion.

    A recording that has one of the words nowhere is not opened, and neither is one that is not
    read. It has no picture here, and a run of its own, so no place goes on over it.
    """
    run, newer = 0, None
    for row in rows:
        kept = texts.recording(client, row["name"]) if row["has"] else None
        goes_on = kept is not None and kept["reason"] is None
        if not (goes_on and newer is not None and _follows(kept, newer, gone)):
            run += 1
        newer = kept if goes_on else None
        yield {"client": client, "start": row["start"], "pictures": [], **(kept or {}), "run": run}


def _follows(older: dict, newer: dict, gone: list[tuple[int, int]]) -> bool:
    """Whether the one recording begins soon enough after the other ended, with nothing between the
    two that was deleted."""
    ended, begins = older["end"], newer["start"]
    return begins - ended <= ring.LATE_SECONDS and not any(
        max(first, ended) < min(last, begins) for first, last in gone)


# The pictures in the order of time

def _backward(recordings: Iterable[dict]) -> Iterator[tuple[dict, dict]]:
    """The pictures of these recordings from the last one back, each with its recording. The
    recordings come by when they began, the newest first, and are taken one by one, as the next
    picture needs them.

    A recording counts up to where the next one of its pairing begins, so the seconds that both hold
    are the later one's alone. That is so for each pairing by itself, because two can have recorded
    at the same time. The pictures go by where their stretches begin, then by when they were taken,
    then by the name of the recording. A stretch that reaches into the next one ends there.
    """
    held: list[tuple[dict, dict]] = []
    until = math.inf                # where the picture after this one begins
    newer: dict[str, float] = {}    # for each pairing when its recording after this one began
    for recording in itertools.chain(recordings, [None]):
        # No picture of this recording begins later than this, and none of an older one.
        latest = -math.inf if recording is None else recording["start"] + REACH
        while held and held[-1][1]["from"] > latest:
            its, picture = held.pop()
            ends, until = min(picture["to"], until), min(picture["from"], until)
            if picture["from"] < ends:
                yield its, {**picture, "to": ends}
        if recording is not None:
            begins = newer.get(recording["client"], math.inf)
            newer[recording["client"]] = recording["start"]
            held += [(recording, {**picture, "to": min(picture["to"], begins)})
                     for picture in recording["pictures"] if picture["from"] < begins]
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
