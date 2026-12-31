"""How the recorded time of a day is cut into stretches, each of which somebody can give a name.

`cut` is given the day as `text_search.asked` gathers it, and says from when to when each stretch
goes, how many minutes of it count, and what of the day does not count and why. It writes no name
and keeps nothing: the words of a day still change while it is looked at, because a recording is
read in two goes, so whoever asks again can be given another cut.

It goes by whole minutes, so that lengths add up. These are its rules:

1. A minute *was recorded* on a computer where the recordings of its screen hold half of it or more,
   and where a meeting goes on whose sound was recorded.
2. *Something happened* in a minute in which much of a screen became another, or in which a line
   came onto it that had not stood there for an hour, at a place that does not change by itself
   (`_happened`), and in every minute of a meeting. So a line that is read now in one way and now in
   the other is nothing that happens, nor is an advertisement. Digits do not count, so a clock is
   none either. Nor does a line change when something secret is left out of it (`_same`). By the log
   of the windows (`jobos.server.front`) something happened where another window or another title
   came to the front, and in every minute in which something was left out (`_Computer.used`). Where
   that log says that somebody touched the computer, digits do count (`_Figures`): whoever types
   figures into a table changes nothing else.
3. Minutes in which nothing happened do not count where `Numbers.still` or more of them follow each
   other. Where the words of the screen are not all read, nobody can say whether something did, and
   the minutes count. The log alone does not make them such a time either: whoever reads a long page
   changes no window. But it can show that something did happen there (`_in_doubt`). And it can say
   that **nobody touched the computer** for `Numbers.still` minutes or more. Then nothing happened
   on that computer, whatever changed on its screen and whether or not that is read
   (`_Computer.away`). A meeting goes before it, because whoever listens touches nothing.
4. One computer *speaks* for a minute, however many recorded it (`_speakers`): one that nobody
   touched only where that is so of all of them, and otherwise the one on whose screen the most
   changed, by the pictures and then by the windows. So a minute counts once, and it is known on
   whose recording it rests.
5. A gap of `Numbers.hole` minutes that do not count ends a stretch. A shorter one lies inside of
   it and is no part of its length.
6. A meeting is a stretch of its own, from the minute in which it began to the one by which its end
   is told (`meetings.lasted`). Where nobody knows when that was, it goes by the times that the
   records have for it, without the minutes that they add on both sides. What was heard beside it,
   as a talk before the call, is time like any other, in which something happened (`_listened`).
7. What is left is cut where the words become others (`_borders`), and where they end or begin.
   These are the words on the screen and those in the title of the window that was in front
   (`_titled`). So time that is not read yet stands by itself where the log does not have it either.
8. No stretch has more than `Numbers.long` minutes, as far as there are words by which to cut it
   (`_shortened`). There are none where the log alone has them and one window is all that it has.
9. A day has no more than `Numbers.most` stretches, as far as there are neighbors to put together
   (`_fewer`). What has less than `Numbers.short` minutes and stands alone counts, and is not listed
   as a stretch.

What has a name already is taken out before the fifth rule, and ends a stretch.

Everything here is a function of its arguments: it reads no records, no file and no clock. A minute
is known by its number, the moment at which it begins divided by sixty.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cached_property
from itertools import groupby, pairwise, product
from operator import itemgetter
from typing import Callable, Collection, Iterable, Iterator, NamedTuple, Sequence

from jobos import ring
from jobos.server import digest, meetings, notes, scrub
from jobos.server.screen_text import MOVED

MINUTE = 60

EDGE = 15
"""How many counted minutes lie at least between the ends of a stretch that is too long and the
place at which it is cut."""

_WORD = re.compile(r"[^\W\d_]{3,}")
"""A word that can tell what a screen is about. One of two letters stands on every screen."""

_ENDING = re.compile(r"(?<=\w)\.[a-z][a-z0-9]{1,4}(?!\w)")
"""The ending of the name of a file, in a title as it is compared."""

_NO_LETTER = re.compile(r"[\W\d_]+")
_NO_SIGN = re.compile(r"[\W_]+")
_DIGIT = re.compile(r"\d")
_NO_DIGIT = re.compile(r"\D+")


@dataclass(frozen=True)
class Numbers:
    """The numbers of the rules. They were chosen on invented days and stand here together, so that
    a measurement on real ones can change them.

    The three about new lines come from four days of a desktop at which hardly anybody sat. Another
    window changes more than a fifth of the lines, and an advertisement or a line that is read
    otherwise does not. An hour is long enough for a line to have been read in each of its ways, and
    short enough for what comes back after a long break to be new. What somebody writes goes on in
    the next row, so it is seldom new at one place in a quarter of the pictures of two hours."""

    still: int = 10         # minutes in which nothing happened, or in which nobody touched the
                            # computer, from which on they do not count
    alike: float = 0.9      # the share of the letters of a line in which it is the same one
    many: float = 1 / 5     # new lines among those of a picture, of which more tell by themselves
    around: int = 60        # minutes before a line in which it is looked for, and around its place
    moving: float = 1 / 4   # pictures with a new line at a place, from which on it moves by itself
    hole: int = 15          # minutes that do not count and end a stretch
    side: int = 10          # counted minutes on both sides of a place that are held to each other
    low: float = 1 / 3      # the share of common words below which the two sides are two things
    short: int = 5          # counted minutes that a stretch has at least
    long: int = 60          # counted minutes that a stretch has at most
    most: int = 40          # stretches that a day has at most


NUMBERS = Numbers()


def spoken(asked: dict) -> list[list]:
    """Every minute that was recorded, once: as `[client, from, to]` with the pairing that speaks
    for it, neighbors of one pairing together, in the order of time."""
    speakers = _speakers([_Computer(asked, given) for given in asked["computers"]])
    return _times({minute: one.client[minute] for minute, one in speakers.items()})


def recorded(asked: dict) -> set[tuple[str, int]]:
    """Every pairing with each minute that rests on its recording, as `(client, moment)`, whether
    or not its computer speaks for that minute."""
    return {(client, minute * MINUTE) for given in asked["computers"]
            for minute, client in _Computer(asked, given).client.items()}


def cut(asked: dict, named: Collection[tuple[int, int]] = (), numbers: Numbers = NUMBERS) -> dict:
    """The stretches of a day that have no name. `asked` is what `text_search.asked` gives for the
    whole of the day, and `named` the stretches of time that have one, as pairs of moments.

    `stretches` has them in the order of time, each with

    - `from` and `to`, and `minutes`, how many between the two count;
    - `times`, the parts that count, in the form of `spoken`, and `clients`, whose they are;
    - `gaps`, what lies between these parts, each as `[from, to, why]`;
    - `meeting`, the identifier of the meeting that it is, or None;
    - `words`, how the reading of its words stands: `read`; `in_part`, where some are missing;
      `none`, where no word stood on the screen; `unread` and `failed`, where that is why there are
      none. Of a meeting it says how it stands with what was spoken there;
    - `about`, which is True of a meeting of which nobody knows when it began or when it ended, so
      that its times are not exact, and which is not there otherwise;
    - `checked`, which is True where not all of its words are read and the log of the windows shows
      all the same that something happened in it at least once in `numbers.still` minutes. Without
      that key nobody can say so of a stretch whose words are missing;
    - `titled`, which is True where no word is known, the log says which window was in front, and no
      words are still to come. Whoever names the day can go by the windows then.

    `small` has what is too short to be listed, each as `[from, to, client]`, and `aside` what does
    not count between the first and the last minute that was recorded, each as `[from, to, why,
    client]`. Why is `not_recorded`, `deleted`, `untouched`, where nobody touched the computer or
    any other that was recorded then, or `still`, where nothing else happened. The client is
    the pairing that speaks for the first minute; before time that was not recorded it is the one of
    the minute before, and of deleted time the computer from which it was deleted.

    Of a part of a day `aside` is what it is of the whole day, except within `numbers.still` minutes
    of the ends of that part: nobody can see there for how long nothing had happened before.
    """
    computers = [_Computer(asked, given, numbers.still) for given in asked["computers"]]
    speakers = _speakers(computers)
    taken = {minute for begins, ends in named
             for minute in range(begins // MINUTE, ends // MINUTE)}
    still = _still(computers, speakers, taken, numbers)
    why = _not_counted(computers, speakers, still, taken)
    counted = _minutes({minute: one for minute, one in speakers.items()
                        if minute not in still and minute not in taken}, computers, numbers.still)
    parts: list[list[int]] = []
    small: list[int] = []
    for run in _runs(counted, taken, numbers.hole):
        if counted[run[0]].meeting is not None:
            parts.append(run)
        elif len(run) < numbers.short:
            small += run
        else:
            parts += _divided(run, speakers, numbers)
    return {"stretches": [_stretch(part, counted, why)
                          for part in _fewer(parts, speakers, numbers.most)],
            "small": [[begins, ends, counted[first].client]
                      for first, begins, ends in _together(small)],
            "aside": [[begins, ends, *why[first]]
                      for first, begins, ends in _together(why, lambda minute: why[minute][0])]}


def about(asked: dict, times: Iterable[list]) -> dict:
    """What `cut` says of a stretch, for time that has a name and so is in none: `meeting`,
    `words`, `about`, `checked` and `titled`. `times` are the parts of it that count, in the form of
    `spoken`, and `asked` holds them.

    Each minute is judged by the pairing that `times` has for it. Time of which one part is a
    meeting and another is not goes by the larger part. Where no recording is left, `words` is
    `none`."""
    computers = [_Computer(asked, given) for given in asked["computers"]]
    whose = {client: one for one in computers for client in one.client.values()}
    minutes = _minutes({minute: whose[client] for client, begins, ends in times if client in whose
                        for minute in range(begins // MINUTE, ends // MINUTE)
                        if minute in whose[client].client}, computers, NUMBERS.still).values()
    meeting = Counter(one.meeting for one in minutes).most_common(1)[0][0] if minutes else None
    return {"meeting": meeting, **_words([one for one in minutes if one.meeting == meeting])}


# The minutes of one computer

@dataclass(frozen=True)
class _Minute:
    """What one computer knows of a minute: the pairing on whose recording it rests, the meeting
    that goes on, how the reading of its words stands, and whether any word stood on the screen.
    `doubt` says that nobody can tell whether something happened in it (`_in_doubt`), `titled` that
    the log has a window for it and no picture has a word, `waits` that words are to come, and
    `about` that nobody knows exactly from when to when the meeting went."""

    client: str
    meeting: str | None
    reading: str
    written: bool = False
    doubt: bool = False
    titled: bool = False
    waits: bool = False
    about: bool = False


class _Computer:
    """One of the computers that `text_search.asked` gives, by its minutes.

    `client` has every minute that was recorded, with the pairing that recorded the most of it, and
    `meets` the meeting that goes on in one. `listened` has the minutes in which something was heard
    that the records count to a meeting. `reading` says how a minute stands whose words are not
    all read. `pictures` are also those from the time around what was asked, because they tell what
    stood on the screen before. `changes` counts them for each period of a recording: a picture is
    taken where something changed. `windows` are those of the log, also from the time around, and
    none where the computer has no log. `waits` says that words of its screen are still to be read.

    `away` has the minutes in which nobody touched a key or the mouse, of each such time that lasted
    for `still` minutes or more, without those of a meeting and those that were `listened` to. A
    minute in which it began or ended is none of them. `attended` has those in which somebody did,
    and the one after each, in which its effect can come onto the screen. Both are empty where the
    computer does not say it.
    """

    def __init__(self, asked: dict, given: dict, still: int = NUMBERS.still):
        self.given = given
        self.windows = given.get("windows") or []
        self.waits = given.get("waits", False)
        self.pictures = sorted([*given.get("around", ()), *given["pictures"]],
                               key=lambda picture: picture["from"])
        self.changes = Counter(int(picture["from"] // ring.PERIOD) for picture in self.pictures)
        self.reading = {minute: name for name in ("in_part", "failed", "unread")
                        for minute in _held(given[name])}
        parts: dict[int, Counter] = {}
        for client, begins, ends in given["pairings"]:
            for minute, seconds in _touched(begins, ends):
                parts.setdefault(minute, Counter())[client] += seconds
        self.client = {minute: by.most_common(1)[0][0] for minute, by in parts.items()
                       if 2 * by.total() >= MINUTE}
        self.meets: dict[int, dict] = {}
        self.listened: set[int] = set()
        for meeting in given["meetings"]:
            sound = _held(meeting["sound"])
            self.listened.update(minute for minute, _ in _touched(*_listened(meeting)))
            self.meets.update(
                (minute, meeting) for minute, _ in _touched(*_lasted(meeting))
                if asked["start"] <= minute * MINUTE < asked["end"]
                and (minute in sound or minute in self.client))
        self.client.update((minute, meeting["client"]) for minute, meeting in self.meets.items())
        self.away = {
            minute for begins, ends in given.get("untouched", ()) if ends - begins >= still * MINUTE
            for minute in range(math.ceil(begins / MINUTE), math.floor(ends / MINUTE))
            if minute not in self.meets and minute not in self.listened}
        self.attended = {minute + after for begins, ends in given.get("touched", ())
                         for minute, _ in _touched(begins, ends) for after in (0, 1)}

    def minute(self, number: int, doubt: bool) -> _Minute:
        meeting = self.meets.get(number)
        if meeting is not None:
            return _Minute(self.client[number], meeting["id"], _heard(meeting),
                           about=None in meeting["lasted"])
        lines = self.shown[number]["lines"] if number in self.shown else ()
        written = any(_WORD.search(notes.compared(line["text"])) for line in lines)
        reading = self.reading.get(number, "read")
        return _Minute(self.client[number], None, reading, written, doubt,
                       not written and bool(self.titles.get(number)),
                       self.waits and reading in ("unread", "in_part"))

    @cached_property
    def came(self) -> list[float]:
        """The moments at which another window came to the front by the log, or another title into
        the one that is there.

        A title is known again by its letters, as a line is, and by all of them: no recognizer has
        read it. What was in front before the first window of the log nobody knows, so that one is
        not known to be another."""
        found, before = [], None
        letters: dict[str | None, _Letters] = {}
        for window in self.windows:
            title = window["title"]
            if title not in letters:
                letters[title] = _letters(title or "")
            now = window["app"], window["name"], letters[title]
            if before is not None and not (
                    now[:2] == before[:2] and _same_title(now[2], before[2])):
                found.append(window["start"])
            before = now
        return found

    @cached_property
    def comings(self) -> Counter:
        """How many windows came (`came`) in each period of a recording."""
        return Counter(int(moment // ring.PERIOD) for moment in self.came)

    @cached_property
    def used(self) -> set[int]:
        """The minutes in which something happened as far as that is known without the words on the
        screen: those of a meeting, those in which something else was heard or another window came,
        and all in which something was left out. What came while nobody touched the computer came by
        itself."""
        return {*self.meets, *self.listened, *(int(moment // MINUTE) for moment in self.came),
                *(minute for window in self.windows if window["left_out"]
                  for minute, _ in _touched(window["start"], window["until"]))} - self.away

    @cached_property
    def shown(self) -> dict[int, dict]:
        """The picture that stands for each minute: the one that stood there for the longest time.

        What stood there for less is left out, because hardly anything comes to the front just when
        a minute begins. If the last seconds of the window before counted as well, its words would
        stand on both sides of every place between two minutes, and none would look like a border.
        """
        longest: dict[int, tuple[float, dict]] = {}
        for picture in self.pictures:
            for minute, seconds in _touched(picture["from"], picture["to"]):
                if minute not in longest or seconds > longest[minute][0]:
                    longest[minute] = seconds, picture
        return {minute: picture for minute, (_, picture) in longest.items()}

    @cached_property
    def titles(self) -> dict[int, frozenset[str]]:
        """The words of the window that stands for each minute by the log. As with the pictures
        (`shown`) it is the one that was there for the longest time, here in all of its parts,
        because somebody goes to and fro in a minute. One that was left out has no word."""
        lasted: dict[int, Counter] = {}
        known: dict[tuple, frozenset[str]] = {}
        for window in self.windows:
            one = window["name"], window["title"]
            if one not in known:
                known[one] = _titled(window)
            for minute, seconds in _touched(window["start"], window["until"]):
                lasted.setdefault(minute, Counter())[one] += seconds
        return {minute: known[there.most_common(1)[0][0]] for minute, there in lasted.items()}

    @cached_property
    def words(self) -> dict[int, frozenset[str]]:
        """The words of each minute: those of its window by the log (`titles`), and those on the
        screen, without those of the desktop's own lines, and without the marks in the place of what
        was left out. Where no other word stands on the screen it has these: on a computer that
        shows one window all day nothing tells the desktop's lines from those of the window."""
        is_own = digest.desktop(digest.filmed(self.pictures, self.windows))
        known: dict[str, list[str]] = {}    # by the text of a line, as most stand in many pictures

        def of(lines: Iterable[dict]) -> set[str]:
            found: set[str] = set()
            for line in lines:
                text = line["text"]
                if text not in known:
                    known[text] = _WORD.findall(notes.compared(scrub.unmarked(text)))
                found.update(known[text])
            return found

        words = {minute: of(line for line in picture["lines"] if not is_own(line))
                 or of(picture["lines"]) for minute, picture in self.shown.items()}
        for minute, title in self.titles.items():
            words.setdefault(minute, set()).update(title)
        return {minute: frozenset(found) for minute, found in words.items()}


def _titled(window: dict) -> frozenset[str]:
    """The words of a window of the log. They are those of its title, without the name of the
    application at its end and without the ending of a file: a title has few words, and what stands
    in every window of a program would make one thing of all that is done there. For the same reason
    the name of the application counts only where the title has no word, and then as one."""
    title = notes.compared(scrub.unmarked(digest.bare_title(window)))
    return frozenset(_WORD.findall(_ENDING.sub("", title))
                     or filter(None, [notes.compared(window["name"] or "")]))


def _touched(begins: float, ends: float) -> Iterator[tuple[int, float]]:
    """The minutes of which the time between two moments has a part, each with its seconds."""
    for minute in range(math.floor(begins / MINUTE), math.ceil(ends / MINUTE)):
        yield minute, min(ends, (minute + 1) * MINUTE) - max(begins, minute * MINUTE)


def _held(stretches: Iterable[list[float]]) -> set[int]:
    """The minutes of which these stretches of time hold half or more."""
    held: Counter = Counter()
    for begins, ends in stretches:
        for minute, seconds in _touched(begins, ends):
            held[minute] += seconds
    return {minute for minute, seconds in held.items() if 2 * seconds >= MINUTE}


def _lasted(meeting: dict) -> tuple[float, float]:
    """From when to when a meeting goes: its end is the minute by which everybody is told of it, so
    that this list says the same. What nobody knows of the two is where its sound began or ended
    (`_sounded`)."""
    began, ended = (known if known is not None else sound
                    for known, sound in zip(meeting["lasted"], _sounded(meeting)))
    return began, meetings.until(began, ended)


def _sounded(meeting: dict) -> tuple[float, float]:
    """The periods of a meeting in which there was sound, as far as they were recorded. The records
    know it from a period before the first of them until a period after the last, and the time of
    its recordings has as much of that as there is one of."""
    added = meetings.PAD_PERIODS * ring.PERIOD
    first, last = meeting["known"]
    return max(meeting["start"], first + added), min(meeting["end"], last - added)


def _listened(meeting: dict) -> tuple[float, float]:
    """From when to when something was heard that the records count to a meeting: from its first
    word to its last, and without words where there was sound. That can be more than the meeting: a
    call has the time that its computer tells of it, whatever was played before."""
    return tuple(meeting["said"] or _sounded(meeting))


def _heard(meeting: dict) -> str:
    """How it stands with the words of a meeting, as it is said of those of a screen."""
    if meeting["said"] is not None:
        return "read"
    return {"ready": "none", "failed": "failed"}.get(meeting["transcript"], "unread")


# What happened

class _Letters(NamedTuple):
    """The letters by which a line is known again. `lacks` says that something secret was left out
    of the line, so that these are not all that it had."""

    text: str
    lacks: bool


_NO_LETTERS = _Letters("", False)


def _letters(text: str) -> _Letters:
    rest = scrub.unmarked(text)
    return _Letters(_NO_LETTER.sub("", notes.compared(rest)), rest != text)


def _figures(text: str) -> _Letters:
    """The same with the digits of a line. One without a digit has nothing here: what it tells, its
    letters tell."""
    rest = scrub.unmarked(text)
    signs = _NO_SIGN.sub("", notes.compared(rest))
    return _Letters(signs, rest != text) if _DIGIT.search(signs) else _NO_LETTERS


def _happened(pictures: list[dict], alike: float, asked: Collection[int],
              numbers: Numbers = NUMBERS, attended: Collection[int] = ()) -> set[int]:
    """Those of the minutes that are asked for in which a picture tells that something happened
    (`_Screen.tells`), and in the minutes that somebody `attended` a figure too (`_Figures.tells`).
    `pictures` are those of one computer in the order of time."""
    screen, figures = _Screen(pictures, alike, numbers), _Figures(pictures, alike, numbers)
    found: set[int] = set()
    for number, picture in enumerate(pictures):
        minute = int(picture["from"] // MINUTE)
        if minute in asked and minute not in found and (
                screen.tells(number) or minute in attended and figures.tells(number)):
            found.add(minute)
    return found


_Place = tuple[int, ...]
"""Where a line stands: the left, the top, the right and the bottom of its box."""

_Line = tuple[_Letters, _Place]

_Lines = dict[_Letters, list[_Place]]
"""The lines of a picture: by their letters the places at which they stand."""

_BOX = itemgetter("text", "left", "top", "width", "height")

_SQUARE = MOVED + 1
"""The side of the squares by which places are kept. What is near to a place lies in its square or
in one of the eight around it."""


class _Screen:
    """What each picture of a screen tells, beside the pictures of the hour around it. They are
    known by their numbers, and asked for in the order of time.

    To hold every new line to an hour of pictures would take minutes for a day. So it is noted once
    for each picture which lines came with it and which went, and at what place. A set of pictures
    is a number here, with the bit of each picture that is in it (`bits`)."""

    read = staticmethod(_letters)
    """By what a line is known again."""

    def __init__(self, pictures: list[dict], alike: float, numbers: Numbers):
        self.pictures = pictures
        self.alike = alike
        self.numbers = numbers
        self.begins = [picture["from"] for picture in pictures]
        self.bits: Sequence[int] = self.counted_by()
        self.follow = 0         # the pictures that have one before them without a time between
        self.others = 0         # the bits of these
        for number, (before, picture) in enumerate(pairwise(pictures), 1):
            if picture["from"] - before["to"] <= ring.LATE_SECONDS:
                self.follow |= 1 << number
                self.others |= 1 << self.bits[number]
        self.letters: dict[str, _Letters] = {}
        self.kept: dict[int, _Lines] = {}
        self.new: dict[int, tuple[list[_Line], float]] = {}
        self.noted = 1          # the first picture of which it is not noted what came and went
        self.came: dict[tuple[int, int], dict[tuple[int, int], int]] = {}
        self.going: deque[tuple[int, float, list[_Line]]] = deque()
        self.went: dict[int, dict[_Line, float]] = {}

    def counted_by(self) -> Sequence[int]:
        """The bit of each picture in a set of them. What has one bit counts once."""
        return range(len(self.pictures))

    def tells(self, number: int) -> bool:
        """Whether a picture tells that something happened: it is the first one after a time without
        any, or more than `many` of its lines are new beside the picture before, or one of them is
        that did not stand at its place in the `around` minutes before, and that place is none
        that moves by itself."""
        if not self.follow >> number & 1:
            return True
        new, share = self.beside(number)
        if not new or share > self.numbers.many:
            return bool(new)
        self.note(number)
        return any(not self.moves(place, number) and not self.stood(text, place, number)
                   for text, place in new)

    def lines(self, number: int) -> _Lines:
        """The lines of a picture that have a letter. Those of two pictures are kept."""
        if number not in self.kept:
            found: _Lines = {}
            for text, left, top, width, height in map(_BOX, self.pictures[number]["lines"]):
                letters = self.letters.get(text)
                if letters is None:
                    letters = self.letters[text] = self.read(text)
                if letters != _NO_LETTERS:
                    found.setdefault(letters, []).append((left, top, left + width, top + height))
            if len(self.kept) > 1:
                del self.kept[min(self.kept)]
            self.kept[number] = found
        return self.kept[number]

    def beside(self, number: int) -> tuple[list[_Line], float]:
        """The lines of a picture that are new beside the picture before, and their share of all."""
        if number not in self.new:
            before, here = self.lines(number - 1), self.lines(number)
            new = _differ(here, before, self.alike)
            self.new[number] = new, len(new) / max(1, sum(map(len, here.values())))
        return self.new[number]

    def around(self, number: int) -> tuple[int, int]:
        """The first picture that came in the time before this one, and the first one after the time
        that follows it."""
        at, time = self.begins[number], self.numbers.around * MINUTE
        return bisect_right(self.begins, at - time), bisect_left(self.begins, at + time)

    def note(self, number: int) -> None:
        """Note what came around a picture, and what went before it."""
        first, last = self.around(number)
        for other in range(max(first, self.noted), last):
            before, here = self.lines(other - 1), self.lines(other)
            self.going.append((other, self.pictures[other - 1]["to"], [
                (text, place) for text, places in before.items() if here.get(text) != places
                for place in places if place not in here.get(text, ())]))
            new = self.beside(other)[0] if self.follow >> other & 1 else ()
            for _, (left, top, *_) in new:
                there = self.came.setdefault((left // _SQUARE, top // _SQUARE), {})
                there[left, top] = there.get((left, top), 0) | 1 << self.bits[other]
        self.noted = max(self.noted, last)
        while self.going and self.going[0][0] <= number:
            _, until, lines = self.going.popleft()
            for line in lines:
                self.went.setdefault(line[1][1] // _SQUARE, {})[line] = until

    def moves(self, place: _Place, number: int) -> bool:
        """Whether a place moves by itself: in the time around a picture a line was new there in
        `moving` of the others or more. A place is known by where its line begins."""
        first, last = self.around(number)
        others = self.others & ~(1 << self.bits[number]) & (
            (2 << self.bits[last - 1]) - (1 << self.bits[first]))
        came, column, row = 0, place[0] // _SQUARE, place[1] // _SQUARE
        for square in product((column - 1, column, column + 1), (row - 1, row, row + 1)):
            for there, pictures in self.came.get(square, {}).items():
                if digest.near(there, place[:2]):
                    came |= pictures
        came = (came & others).bit_count()
        return came > 0 and came / others.bit_count() >= self.numbers.moving

    def stood(self, text: _Letters, place: _Place, number: int) -> bool:
        """Whether a line that is new in a picture stood at its place in the time before it."""
        since = self.begins[number] - self.numbers.around * MINUTE
        there: _Lines = {}
        row = place[1] // _SQUARE
        for near in (row - 1, row, row + 1):
            its = self.went[near] = {line: until for line, until in self.went.get(near, {}).items()
                                     if until > since}
            for other, stood in its:
                there.setdefault(other, []).append(stood)
        return not _is_new(text, place, there, self.alike)


class _Figures(_Screen):
    """The same for the lines that have a digit, which are known by their digits here as well.

    What keeps the clock out is that its place moves by itself. It is another one once a minute,
    and on a busy screen that is one picture of many. So the minutes are counted for a place, and
    not the pictures: it moves by itself where a figure was new in `moving` of the other minutes
    around. Nor does it count for how much of the screen is new. An empty desktop may show nothing
    but its clock."""

    read = staticmethod(_figures)

    def counted_by(self) -> Sequence[int]:
        minutes = [int(begins // MINUTE) for begins in self.begins]
        return [minute - minutes[0] for minute in minutes]

    def around(self, number: int) -> tuple[int, int]:
        """The same for whole minutes."""
        minute, time = self.begins[number] // MINUTE, self.numbers.around
        return (bisect_left(self.begins, (minute - time) * MINUTE),
                bisect_left(self.begins, (minute + time + 1) * MINUTE))

    def tells(self, number: int) -> bool:
        """Whether a picture that follows on another one tells by its figures that something
        happened."""
        if not self.beside(number)[0]:
            return False
        self.note(number)
        new = [(text, place) for text, place in self.beside(number)[0]
               if not self.moves(place, number)]
        return len(new) > self.numbers.many * len(self.pictures[number]["lines"]) or any(
            not self.stood(text, place, number) for text, place in new)


def _differ(lines: _Lines, before: _Lines, alike: float) -> list[_Line]:
    """The lines of a picture that are new beside those of the picture before."""
    return [(text, place) for text, places in lines.items() if before.get(text) != places
            for place in places if _is_new(text, place, before, alike)]


def _is_new(text: _Letters, place: _Place, before: _Lines, alike: float) -> bool:
    """Whether none of the lines of `before`, which are known by their letters, is this one: at the
    same place, with nearly the same letters. A recognizer reads a line that stands still in two
    ways now and then. Where all the letters are the same, one end of the line is enough, because a
    clock gets longer at ten."""
    left, top, right, bottom = place
    for there in before.get(text, ()):
        if abs(there[1] - top) <= MOVED and abs(there[3] - bottom) <= MOVED and (
                abs(there[0] - left) <= MOVED or abs(there[2] - right) <= MOVED):
            return False
    for other, places in before.items():
        for there in places:
            # Most lines stand in another row, and that is told soonest.
            if abs(there[1] - top) <= MOVED and digest.near(there, place) and _same(
                    other, text, alike):
                return False
    return True


def _same(one: _Letters, other: _Letters, alike: float) -> bool:
    """Whether two lines at one place have nearly the same letters. Of a line that lacks something
    only the letters that are left have to stand in the other one. When more is left out than
    before, the records are gone over one recording after the other (`screen_text.Texts.renew`), and
    until that is done one line can have its secret in a recording and lack it in the next.

    Where the digits count (`_figures`), each has to be the same: one of them can be all that
    somebody changes in a long row."""
    matches = SequenceMatcher(None, one.text, other.text, autojunk=False)
    if not (one.lacks or other.lacks):
        return (_NO_DIGIT.sub("", one.text) == _NO_DIGIT.sub("", other.text)
                and matches.ratio() >= alike)
    left = min(len(each.text) for each in (one, other) if each.lacks)
    return sum(block.size for block in matches.get_matching_blocks()) >= alike * left


def _same_title(one: _Letters, other: _Letters) -> bool:
    """Whether two titles are the same one."""
    return one == other or (one.lacks or other.lacks) and _same(one, other, 1.0)


# The minutes of the day

def _speakers(computers: list[_Computer]) -> dict[int, _Computer]:
    """The computer that speaks for each minute that was recorded, in the order of time. It is the
    one in whose meeting somebody speaks, and otherwise the one of which the most pictures were read
    in that period of the recordings. One that nobody touched (`_Computer.away`) stands behind every
    other, however much changed on it. Where as many were read of both, as on a server that reads
    none, it is the one on which the most windows came then. Of two that are equal it is the one
    that spoke for the minute before, and a meeting that two of them hear stays with the first."""
    found: dict[int, _Computer] = {}
    before = None
    for minute in sorted(set().union(*(one.client for one in computers))):
        there = [one for one in computers if minute in one.client]
        meeting = [one for one in there if minute in one.meets]
        if before not in meeting:
            period = minute * MINUTE // ring.PERIOD
            before = max(meeting or there, key=lambda one: (
                minute not in one.away, one.changes[period], one.comings[period], one is before))
        found[minute] = before
    return found


def _still(computers: list[_Computer], speakers: dict[int, _Computer], taken: set[int],
           numbers: Numbers) -> set[int]:
    """The minutes in which nothing happened, where `still` or more of them follow each other. One
    whose words are not all read is none of them, because nobody can say it of that one. In those in
    which nobody touched the computer that speaks nothing happened either, read or not.

    To hold one picture to another takes long. So that is done only for the minutes that have no
    name, and for `still` minutes on both sides of them: where nothing happened in all of these it
    is long enough, whatever was before."""
    near = {other for minute in speakers if minute not in taken
            for other in range(minute - numbers.still, minute + numbers.still + 1)}
    happened = set().union(*(
        _happened(one.pictures, numbers.alike, near - one.away, numbers, one.attended) | one.used
        for one in computers))
    away = {minute for minute, one in speakers.items() if minute in one.away}
    quiet = (minute for minute, one in speakers.items()
             if minute in away or minute in near and minute not in happened
             and minute not in one.reading)
    return _long(quiet, numbers.still) | away


def _long(minutes: Iterable[int], least: int) -> set[int]:
    """Those of these minutes, which come in the order of time, of which `least` or more follow
    each other."""
    runs = [range(begins // MINUTE, ends // MINUTE) for _, begins, ends in _together(minutes)]
    return {minute for run in runs if len(run) >= least for minute in run}


def _in_doubt(one: _Computer, computers: list[_Computer], still: int) -> set[int]:
    """The minutes of a computer of which nobody can say whether something happened. Their words are
    not all read, and the log of the windows does not say it either: it does not have half of the
    minute, or the minute is one of `still` or more in which no computer has another window."""
    if not (one.windows and one.reading):
        return set(one.reading)
    used = set().union(*(other.used for other in computers))
    noted = _held([window["start"], window["until"]] for window in one.windows)
    calm = _long(sorted((one.client.keys() & noted) - used), still)
    return {minute for minute in one.reading if minute in calm or minute not in used | noted}


def _minutes(whose: dict[int, _Computer], computers: list[_Computer],
             still: int) -> dict[int, _Minute]:
    """What the computer that speaks for each of these minutes knows of it."""
    doubt = {id(one): _in_doubt(one, computers, still) for one in computers}
    return {minute: one.minute(minute, minute in doubt[id(one)]) for minute, one in whose.items()}


def _not_counted(computers: list[_Computer], speakers: dict[int, _Computer], still: set[int],
                 taken: set[int]) -> dict[int, tuple[str, str]]:
    """For each minute between the first and the last recorded one that neither counts nor has a
    name: why it does not count, and the computer on which to look at it."""
    gone = {minute: one.given["client"] for one in computers
            for minute in _held(one.given["deleted"])}
    found: dict[int, tuple[str, str]] = {}
    client = ""
    for minute in range(min(speakers, default=0), max(speakers, default=-1) + 1):
        if minute in speakers:
            client = speakers[minute].client[minute]
        if minute in taken or (minute in speakers and minute not in still):
            continue
        found[minute] = (("untouched", client) if minute in speakers
                         and minute in speakers[minute].away
                         else ("still", client) if minute in still
                         else ("deleted", gone[minute]) if minute in gone
                         else ("not_recorded", client))
    return found


# From the minutes to the stretches

def _runs(counted: dict[int, _Minute], taken: set[int], hole: int) -> list[list[int]]:
    """The minutes that count, in runs that no word is needed to tell apart: one ends where a
    meeting begins or ends, at a gap that is long enough, but for one within a meeting, and at a
    minute that has a name."""
    runs: list[list[int]] = []
    for minute, one in counted.items():
        last = runs[-1][-1] if runs else None
        if (last is not None and counted[last].meeting == one.meeting
                and (minute - last <= hole or one.meeting is not None)
                and taken.isdisjoint(range(last + 1, minute))):
            runs[-1].append(minute)
        else:
            runs.append([minute])
    return runs


def _divided(run: list[int], speakers: dict[int, _Computer],
             numbers: Numbers) -> list[list[int]]:
    """A run, cut at its borders and then where it is too long. A place in it is the number of
    minutes before it. The words of a day take long to learn, so they are not asked for where no
    place lies far enough from both ends."""
    if len(run) < 2 * numbers.short:
        return [run]
    nothing: frozenset[str] = frozenset()
    words = {minute: speakers[minute].words.get(minute, nothing) for minute in run}
    alike = {place: share for place in range(1, len(run))
             if (share := _likeness(run, place, words, numbers.side)) is not None}

    def too_long(begins: int, ends: int) -> bool:
        """Whether a part is one, and has any other word than those of one title."""
        part = run[begins:ends]
        return len(part) > numbers.long and any(
            not words[one] == words[part[0]] == speakers[one].titles.get(one, nothing)
            for one in part)

    places = _shortened(_borders(alike, len(run), numbers), alike, len(run), too_long)
    return [run[begins:ends] for begins, ends in pairwise([0, *places, len(run)])]


def _likeness(run: list[int], place: int, words: dict[int, frozenset[str]],
              side: int) -> float | None:
    """How much the words before a place are those after it: the number of words that both sides
    have, as a share of those of the side that has fewer.

    Where one side has no word at all, the two have nothing in common, and it is said of the one
    place at which the words end or begin. None where there is nothing to hold to each other."""
    before = frozenset().union(*(words[one] for one in run[max(0, place - side):place]))
    after = frozenset().union(*(words[one] for one in run[place:place + side]))
    if before and after:
        return len(before & after) / min(len(before), len(after))
    return 0.0 if words[run[place - 1]] or words[run[place]] else None


def _borders(alike: dict[int, float], length: int, numbers: Numbers) -> list[int]:
    """The places at which the words of a run of so many minutes become others: those that are less
    alike than `low` and than every other within `short` minutes. The least alike comes first, and
    none lies nearer than that to another one or to an end."""
    chosen: list[int] = []
    for share, place in sorted((share, place) for place, share in alike.items()
                               if share < numbers.low):
        near = range(place - numbers.short + 1, place + numbers.short)
        if (numbers.short <= place <= length - numbers.short
                and all(alike.get(other, 1.0) >= share for other in near)
                and not any(other in near for other in chosen)):
            chosen.append(place)
    return sorted(chosen)


def _shortened(places: list[int], alike: dict[int, float], length: int,
               too_long: Callable[[int, int], bool]) -> list[int]:
    """These places in a run and more of them, so that no part of it is too long: such a part is cut
    where it is least alike, and of several such places at the one that is nearest to its middle. A
    part in which nothing is held to each other stays as it is."""
    begun, left = [], list(pairwise([0, *places, length]))
    while left:
        begins, ends = left.pop()
        within = range(begins + EDGE, ends - EDGE + 1) if too_long(begins, ends) else ()
        found = [(alike[place], abs(begins + ends - 2 * place), place)
                 for place in within if place in alike]
        if found:
            place = min(found)[2]
            left += [(begins, place), (place, ends)]
        else:
            begun.append(begins)
    return sorted(begun)[1:]


def _fewer(parts: list[list[int]], speakers: dict[int, _Computer], most: int) -> list[list[int]]:
    """The stretches of a day, with the two neighbors that are most alike put together until there
    are no more than `most`. Two are neighbors where nothing lies between them and none is a
    meeting."""
    if len(parts) <= most:
        return parts
    said = [frozenset().union(*(speakers[one].words.get(one, frozenset()) for one in part))
            for part in parts]
    while len(parts) > most:
        pairs = []
        for place, (one, other) in enumerate(pairwise(parts)):
            if (other[0] == one[-1] + 1
                    and not any(of[0] in speakers[of[0]].meets for of in (one, other))):
                fewer = min(len(said[place]), len(said[place + 1]))
                common = len(said[place] & said[place + 1])
                pairs.append((common / fewer if fewer else 0.0, -place))
        if not pairs:
            break
        place = -max(pairs)[1]
        parts[place:place + 2] = [parts[place] + parts[place + 1]]
        said[place:place + 2] = [said[place] | said[place + 1]]
    return parts


# What is said of them

def _together(minutes: Iterable[int], value: Callable[[int], object] = lambda minute: None
              ) -> Iterator[tuple[int, int, int]]:
    """From when to when these minutes go, which come in the order of time: those together that
    follow each other and have the same `value`. Each with the first of them."""
    for _, run in groupby(enumerate(minutes), lambda one: (one[1] - one[0], value(one[1]))):
        own = [minute for _, minute in run]
        yield own[0], own[0] * MINUTE, (own[-1] + 1) * MINUTE


def _times(clients: dict[int, str]) -> list[list]:
    """These minutes with their pairings as `[client, from, to]`."""
    return [[clients[first], begins, ends]
            for first, begins, ends in _together(clients, clients.__getitem__)]


def _stretch(part: list[int], counted: dict[int, _Minute],
             why: dict[int, tuple[str, str]]) -> dict:
    times = _times({minute: counted[minute].client for minute in part})
    gaps = {minute: why[minute][0] for minute in range(part[0], part[-1]) if minute in why}
    return {"from": times[0][1], "to": times[-1][2], "minutes": len(part),
            "clients": list(dict.fromkeys(client for client, _, _ in times)), "times": times,
            "gaps": [[begins, ends, gaps[first]]
                     for first, begins, ends in _together(gaps, gaps.__getitem__)],
            "meeting": counted[part[0]].meeting, **_words([counted[minute] for minute in part])}


def _words(minutes: list[_Minute]) -> dict:
    """What is said of the words of some minutes, which are all of one meeting or of none: `words`,
    and `about`, `checked` and `titled` where that is so."""
    words = _reading(minutes)
    missing = [one for one in minutes if one.reading != "read" and one.meeting is None]
    titled = (words not in ("read", "in_part") and any(one.titled for one in minutes)
              and not any(one.waits for one in minutes))
    return {"words": words, **({"about": True} if any(one.about for one in minutes) else {}),
            **({"checked": True} if missing and not any(one.doubt for one in missing) else {}),
            **({"titled": True} if titled else {})}


def _reading(minutes: list[_Minute]) -> str:
    """How the reading of the words of some minutes stands, which are all of one meeting or of
    none."""
    states = {one.reading for one in minutes}
    if minutes and minutes[0].meeting is not None:
        return minutes[0].reading
    if any(one.written for one in minutes):
        return "read" if states == {"read"} else "in_part"
    if states & {"unread", "in_part"}:
        return "unread"
    return "failed" if "failed" in states else "none"
