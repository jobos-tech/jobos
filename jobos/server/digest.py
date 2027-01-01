"""One text that says what stood on the recorded screens in a stretch of time, and when.

An hour of a screen has up to 240 pictures that were read, and they repeat most of their words.
`tell` makes one text of them, for an agent that is asked what was done and for a person:

    14:12:00 to 14:16:00  Mail - user@example.com
      = Inbox 12 | Re: Count of the north shelves
      + The photographs follow today.
    14:16:00 to 14:31:00  (no recording of the screen)

Who did what, it leaves to its reader. Where the computer kept a log of its windows
(`jobos.server.front`), the text begins with a row that says which applications were in front and
for how long, and an entry has the application and the title of its window:

    In front: Firefox 1 h 12 min, LibreOffice Calc 48 min, left out 3 min
    14:12:00 to 14:16:00  Firefox: Mail - user@example.com

The text is made of these:

- A *scene* is a run of pictures that show much the same (`_scenes`).
- The *desktop's own* lines stand there whatever window is in front, as a panel with its clock does
  (`_desktop`). They are told nowhere. A stretch of some minutes has too few windows to tell them
  by, so they are learned from the time around it as well, of which nothing else is used.
- A *row* is what stands side by side on the screen (`_rows`). So a menu is one row and not eight,
  and a table comes back in its rows.
- By the log a picture is one of the application that was in front when it was taken, and is told
  for the times in which that was in front while the picture stands (`_times`). So no words stand
  under the name of another application, and no name over a time of which the log has nothing.
- The *title* of a scene is that of the window that was in front for most of these times, with the
  application (`_window`). Without a log it is the topmost row of its first picture. That is mostly
  the title of a window, and on a Mac the bar of menus, which begins with the name of the
  application.
- An *entry* is what the text has under one title: a scene, with those of the same title that
  follow it (`_entries`). It ends where something was left out and where the log has nothing. Its
  rows are told in the order in which they were first seen (`_share`), first those that stood in its
  first picture, with the mark `=`, and then those that came later, with a `+`.
- Beside the words stand the times for which there are none, and the meetings (`_aside`). A time in
  which something was left out is one of them, and the plain pictures of it are no scene
  (`plain`).

The text has no more characters than its reader can take, however long the stretch is. So it always
covers the whole stretch and gets coarser with its length: `_part` says in what order the room is
given out. What is left out is counted where it would stand.

`stretches` says by the same rules what stands for each of many stretches of a day, in a few rows
for each.

Texts are compared as the search compares them (`notes.compared`). Everything here is a function of
its arguments: it reads no records, no file and no clock.
"""

from __future__ import annotations

import heapq
import itertools
import re
import time
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Iterator, NamedTuple

from jobos import ring
from jobos.server import front, notes
from jobos.server.screen_text import MOVED

ROOM = 12000
"""How many characters the text has at most where the caller names no other number."""

COMPUTERS = 6
"""How many computers are told at most."""

TITLE = 80
"""How many characters of a title are told at most."""

ROW = 200
"""How many characters of a row are told at most."""

SHARE = 120
"""How many characters each entry gets for its rows before any gets more."""

COUNT = 18
"""How many characters an entry sets aside for the row that counts what is left out of it: as many
as that row has with its line feed where it counts 99,999."""

EACH = 1000
"""How many characters the rows of one stretch of work have at most (`stretches`)."""

TOLD_FROM = 30
"""How many seconds a title stands in a stretch of work at least to be told there with its
minutes."""

APART = 60
"""How many seconds may lie between two pictures of one scene, and between two scenes of one
entry."""

NO_WORDS = "(no words)"
"""The title of a scene of which nothing says what was in front, and whose first picture has no
row."""

NOT_NAMED = "(left out)"
"""The title that the search gives a picture that was taken while something was left out."""

LEFT_OUT = "something that is not recorded could be seen"
"""What is said of time in which the recorder left something out at the person's word. Where the
whole picture is gray for that, the log says so whichever window is in front."""

COMING = "What is recorded now shows here within about ten minutes."
"""What is said where nothing has arrived yet of the time that a computer records now: it closes its
file every five minutes, and sends it then. The page has the same sentence."""

_BESIDE = re.compile(r"\s+[-\u2013\u2014|]\s+")
"""What stands between a title and the name of the application."""

_WORD = re.compile(r"[^\W\d_]{3}|[\u2e80-\u9fff\uac00-\ud7af]{2}")
"""What a line needs to stand for a time: three letters in a row, or two signs of a script that
writes a word with so many. The sign of a button is read as a line of its own and has neither."""

_DIGITS = re.compile(r"\d+")
_NO_LETTER = re.compile(r"[\W\d_]+")
_TIME_OF_DAY = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3])[:.][0-5]\d(?!\d)")

_TRANSCRIPTS = {"ready": "its transcript is ready",
                "running": "its transcript is being made",
                "waiting": "its transcript is not made yet",
                "failed": "its transcript could not be made",
                "unavailable": "no transcript can be made here"}
"""What is said of a meeting, by where its transcript stands (`meetings.shown`)."""


@dataclass
class _Row:
    """What stands side by side on a screen: the texts from left to right with ` | ` between them,
    the left and the top of the row, and which of the picture's lines it has, by their places."""

    text: str
    place: tuple[int, int]
    lines: list[int]
    mark: str = "+"

    @property
    def told(self) -> str:
        """The row as the text has it."""
        return f"  {self.mark} {_cut(self.text, ROW)}"


@dataclass
class _Part:
    """A time for which a picture is told. `turn` is that of its application in which the time lies
    (`front.turns`), and None where nobody noted one."""

    picture: dict
    begins: float
    ends: float
    turn: dict | None


@dataclass
class _Entry:
    """What the text has under one title. `window` is the title of its window by the log, as it is
    compared, and None without a log. `run` tells the time in which the entry can go on from any
    other (`_entries`). `seen` are the entry's pictures, each with its rows, and `rows` is what is
    told of them. `told` has the places in `rows` by the texts of the rows as they are compared."""

    title: str
    window: str | None
    run: tuple[bool, int]
    begins: float
    ends: float
    seen: list[tuple[dict, list[_Row]]] = field(default_factory=list)
    rows: list[_Row] = field(default_factory=list)
    told: dict[str, int] = field(default_factory=dict)


class _Title(NamedTuple):
    """What stood over a time in a stretch of work: the title of a scene, or that of a window by the
    log, which has the `name` of its application beside it and not at its end."""

    text: str
    name: str | None = None

    @property
    def known(self) -> tuple[str, str | None]:
        """By what it is known again."""
        return _known(notes.compared(self.text)), self.name

    @property
    def window(self) -> tuple[str, str | None]:
        """By what its window is known again, whose title can count the letters that are not read,
        or the pages: digits and marks are nothing then. A scene has no more than its title."""
        letters = "" if self.name is None else _NO_LETTER.sub("", notes.compared(self.text))
        return (letters, self.name) if letters else self.known

    def told(self, most: int) -> str:
        """The title and the application in so many characters at most. The application stays whole
        and the title gives way."""
        room = most - len(self.name or "") - 2
        if not (self.text and self.name) or room < 4:
            return _cut(self.name or self.text or front.NAMELESS, most)
        return f"{_cut(self.text, room)}, {self.name}"


_NOTHING = (_Title(NO_WORDS), _Title(LEFT_OUT), _Title("", ""))
"""What stands over a time by which nobody knows it again."""


class _View:
    """The pictures of one computer for `stretches`, and the windows of its log. `titled` has each
    picture with the title of its scene, also those from the time around what was asked, because a
    scene can go on from there."""

    def __init__(self, computer: dict):
        self._windows = computer.get("windows") or []
        scenes = _scenes(filmed(sorted([*computer.get("around", ()), *computer["pictures"]],
                                       key=lambda picture: picture["from"]), self._windows))
        self._desktop = _desktop(scenes)
        self.titled = [(picture, title) for scene in scenes
                       for title in [_worded_title(self._below(scene[0]))] for picture in scene]

    def rows(self, picture: dict) -> list[_Row]:
        """The rows of a picture without the desktop's own lines. On a computer that shows one
        window all day all of them seem to be the desktop's. Its rows are told but for the one with
        the clock, which is the panel."""
        if rows := _rows(picture["lines"], self._desktop):
            return rows
        rows = _rows(picture["lines"], {})
        return [row for row in rows if not _TIME_OF_DAY.search(row.text)] or rows

    def _below(self, picture: dict) -> list[_Row]:
        """The rows of a picture without the bar of the desktop, as a GNOME has it above its
        windows: the row with the date and the time. The signs in it are read as words, and each
        time as others, so they do not count among the desktop's own lines."""
        bar = {place for row in _rows(picture["lines"], {})
               if any(map(_is_clock, row.text.split(" | "))) for place in row.lines}
        return [row for row in self.rows(picture) if bar.isdisjoint(row.lines)]

    def between(self, begins: float, ends: float) -> Iterator[tuple[dict, str, float]]:
        """The pictures that stood there between two moments, each with its title and with the
        seconds that go by it, because the log does not say what was in front (`_unnoted`). What
        reaches only some seconds into that time stood there before it began, and is left out."""
        for picture, title in self.titled:
            first, last = max(begins, picture["from"]), min(ends, picture["to"])
            if last > first and 2 * (last - first) >= min(60, picture["to"] - picture["from"]):
                yield picture, title, self._unnoted(first, last)

    def _unnoted(self, first: float, last: float) -> float:
        """How many of these seconds the log does not have. The moments between two of its files are
        not among them."""
        noted = [(window["start"], window["until"])
                 for window in front.during(self._windows, first, last)]
        return sum(until - since for since, until in front.without(first, last, noted)
                   if not noted or until - since > ring.LATE_SECONDS)

    def in_front(self, begins: float, ends: float) -> Iterator[tuple[dict, float]]:
        """The windows that were in front between two moments by the log, each with its seconds."""
        for window in front.cut(front.during(self._windows, begins, ends), begins, ends):
            yield window, window["until"] - window["start"]


@dataclass
class _Timed:
    """What the text tells at its time: an entry, or something beside the words, for which `entry`
    is None. `head` is its row, and `below` are the rows that follow it. `until` is the time at
    which it ended, and `day` the date on which it began, or None where the stretch has one day."""

    begins: float
    lasted: float
    day: str | None
    until: str
    head: str
    entry: _Entry | None
    below: list[str] = field(default_factory=list)
    left_out: bool = False


def tell(asked: dict, room: int = ROOM) -> str:
    """What stood on the screens in the stretch that was asked about, in `room` characters at most,
    counted on the whole text with its line feeds.

    `asked` has the stretch, from `start` to `end`; `now`, after which nothing is missing yet; and
    `offset`, the distance of the asker's clock from UTC in minutes. All moments are in seconds
    since 1970. Where the text is about one application, `application` is the part of a name by
    which that was asked for, and of the windows only its own are told and what was left out.
    `computers` are those that were asked for, each with

    - `name`;
    - `pictures`, those that were read and whose stretch holds a moment of what was asked, in the
      order of time and none reaching into the next: each with `recording`, `at`, `from`, `to` and
      `lines` (`screen_text.Texts.recording`). The desktop's own lines are learned from all of them,
      also in a text about one application;
    - `recorded`, `deleted`, `unread` and `failed`, each a list of stretches as pairs of their ends,
      in the order of time and cut to what was asked;
    - `meetings`, as `meetings.shown` gives them;
    - `windows`, those that were in front by the log, as `front.Front.between` gives them, also
      shortly before what was asked and after it: a picture that stands there can have been taken
      earlier or later. They are missing where the computer has no log of that time;
    - `unnoted`, what was recorded and has no log of the windows, as a list of stretches; it can be
      missing where the text is about every application;
    - `around`, which can be missing: those of its pictures that were read and whose stretches lie
      shortly before or after what was asked, in the form and the order of `pictures` and without
      the plain ones (`plain`). The desktop's own lines are learned from them as well, and nothing
      is told of them.

    With several computers each has its name as a heading and the same room. No more than
    `COMPUTERS` of them are told, those that were recorded for the longest time, and a last row
    counts the others. A room that is too small for the rows that count ends the text early, and one
    of a thousand characters for each computer that is told is large enough. Nothing of `asked` is
    changed.
    """
    longest = sorted(asked["computers"], key=lambda computer: -sum(
        ends - begins for begins, ends in computer["recorded"]))[:COMPUTERS]
    computers = [computer for computer in asked["computers"]
                 if any(computer is one for one in longest)]
    entries = [_entries(computer, asked["start"], asked["end"], asked.get("application"))
               for computer in computers]
    _share(entries)
    last, others = [], len(asked["computers"]) - len(computers)
    if others:
        last.append("(1 more computer: ask for it by its name)" if others == 1 else
                    f"({others} more computers: ask for one by its name)")
    # A line feed stands before the last row and between two computers.
    free = room - sum(len(row) + 1 for row in last) - (len(computers) - 1)
    text = "\n".join([*(_part(asked, computer, of_it, free // len(computers))
                        for computer, of_it in zip(computers, entries)), *last])
    while text and len(text) > room:
        text = text.rpartition("\n")[0]
    return text


def heading(pictures: list[dict], at: float, windows: list[dict] | None = None) -> dict:
    """What the search says of the picture that was taken at `at`: `title`, and `own`, the places in
    its `lines` of those in a row that says no more than the title does (`_is_title`).

    `pictures` are those of one computer around that moment, in the form and the order in which
    `tell` is given them, and one of them was taken at exactly `at`. `windows` are those of its log
    then, as `front.Front.between` gives them. The title is the picture's own and not that of its
    scene: two pictures are one scene by how much they have in common, and can be of two
    applications.

    By the log it is the window that was in front when the picture was taken, told as `tell` tells
    it, and `(left out)` where something was left out then: the topmost row can have the name of
    that, because a panel names every open window. Where nobody noted what was in front, the title
    is the topmost row. The desktop's own lines are none of it, which are learned from `pictures`.
    It is `(no words)`, and `own` is empty, where the picture has no other row. Nothing of
    `pictures` is changed.
    """
    picture = next(one for one in pictures if one["at"] == at)
    rows = _rows(picture["lines"], _desktop(_scenes(pictures)))
    window = front.window_of(picture, windows or [])
    if window is None:
        entry = _Entry(_title(rows), None, (False, 0), at, at)
    elif window["name"] is None:
        entry = _Entry(NOT_NAMED, "", (False, 0), at, at)
    else:
        told = _as_told(window["name"], window["title"])
        entry = _Entry(_over(told), notes.compared(told["title"]), (False, 0), at, at)
    return {"title": entry.title,
            "own": sorted(place for number, row in enumerate(rows)
                          if _is_title(entry, notes.compared(row.text), topmost=number == 0)
                          for place in row.lines)}


def stretches(asked: dict, spans: list[dict], room: int, each: int = EACH,
              of_the_page: Callable[[dict], bool] = lambda _: False) -> list[dict]:
    """What stands for stretches of work, such as `work_cut.cut` makes of a day: for each in its
    place the `head`, by which a person knows it again, and the `rows`, from which a reader can tell
    what was done.

    The head is the title that stood there for the longest time, in `TITLE` characters at most. By
    the log that is the window that was in front the longest, with its application and its minutes
    (`offer.docx, Word, 48 min`). The title of a scene can be the head where the log has nothing, or
    less of the time than the scenes without it (`_stands`). JobOS's own page, of which
    `of_the_page` knows the windows (`front.of_the_page`), is the head only where nothing else was
    in front for half a minute. The head is None where nothing is known, and of a meeting, whose
    record has a title that somebody gave it.

    Where something was left out for half of the time or more, `left_out` is there and True, and
    there is no head: a window from before or after would stand for that time. Of what was open
    nothing is told.

    The rows begin with the titles and their minutes, the longest first. Then comes what stood on
    the screens, as `tell` has it: a row is told once in the whole day, in the stretch in which it
    was first seen. All rows together have `room` characters at most and those of one stretch
    `each`, with a line feed for each row. With 0 there are none, and most of the work is saved.

    `asked` is what `tell` is given, and each computer has its `pairings` too. Of a span `times` and
    `meeting` are read. Only the time that counts is looked at, on the computer that speaks for it.
    The lines of its desktop are learned from the whole of `asked` in each call, so whoever has
    several spans asks for all of them at once.
    """
    spoken = {client for span in spans for client, *_ in span["times"]}
    views: dict[str, _View] = {}
    for computer in asked["computers"]:
        own = {client for client, *_ in computer["pairings"]}
        if not own.isdisjoint(spoken):
            views.update(dict.fromkeys(own, _View(computer)))
    seen = [[(views[client], *one) for client, begins, ends in span["times"] if client in views
             for one in views[client].between(begins, ends)] for span in spans]
    windows = [[one for client, begins, ends in span["times"] if client in views
                for one in views[client].in_front(begins, ends)] for span in spans]
    titles = [_lasting([*((_Title(title), seconds) for *_, title, seconds in those if seconds),
                        *((_titled(window), seconds) for window, seconds in its)])
              for those, its in zip(seen, windows)]
    pages = [{_titled(window).window for window, _ in its if of_the_page(window)}
             for its in windows]
    stand = [_stands(*one) for one in zip(spans, titles, windows, pages)]
    if not (room and each):
        return [{**one, "rows": []} for one in stand]
    entries = [_Entry("", None, (False, 0), 0, 0,
                      [(picture, view.rows(picture)) for view, picture, *_ in those])
               for those in seen]
    _share([entries])
    told = [([f"  {int(seconds + 30) // 60} min  {title.told(TITLE)}"
              for title, seconds in those.values() if seconds >= TOLD_FROM],
             _news(entry.rows, those, its)) for entry, those, its in zip(entries, titles, windows)]
    needs = [min(each, _length(first) + _length(row.told for row in rows)) for first, rows in told]
    return [{**head, "rows": _within(got, *one)}
            for head, one, got in zip(stand, told, _parts(needs, room))]


def _titled(window: dict) -> _Title:
    """What a window of the log stands for."""
    if window["left_out"]:
        return _Title(LEFT_OUT)
    return _Title(_on_one_row(bare_title(window)), _on_one_row(window["name"] or ""))


def _stands(span: dict, titles: dict[object, tuple[_Title, float]],
            windows: list[tuple[dict, float]], pages: set[tuple[str, str | None]]) -> dict:
    """The `head` of a stretch by what stood over it, the longest first, and `left_out`.

    A title from the screens is the topmost row there, such as the bar with the tabs of a browser.
    That stays the same from page to page, while the log has another title for each. So the titles
    from the screens count only where all of them have more of the time than the windows of the log
    have together.

    `pages` are the windows that showed JobOS's own page, as they are known again. Whoever looks at
    a recording does so beside their work, so the page is the head only where nothing else is told
    of the stretch."""
    if span["meeting"]:
        return {"head": None}
    left_out = sum(seconds for window, seconds in windows if window["left_out"])
    if 2 * left_out >= sum(ends - begins for _, begins, ends in span["times"]):
        return {"head": None, "left_out": True}
    sums: dict[object, tuple[_Title, float]] = {}
    for title, seconds in titles.values():
        if title not in _NOTHING:
            window = title.window
            longest, before = sums.get(window, (title, 0.0))
            sums[window] = longest, before + seconds
    every = list(sums.values())
    by_log = [one for one in every if one[0].name is not None]
    if 2 * sum(lasted for _, lasted in by_log) >= sum(lasted for _, lasted in every):
        every = by_log
    others = [one for one in every if one[0].window not in pages and one[1] >= TOLD_FROM]
    title, seconds = max(others or every, key=lambda one: one[1], default=(None, 0))
    if title is None or title.name is None:
        return {"head": title and _cut(title.text, TITLE)}
    # That module imports this one, so it is looked up when it is needed.
    from jobos.server.work import length

    lasted = length(max(1, int(seconds + 30) // 60))
    return {"head": f"{title.told(TITLE - len(lasted) - 2)}, {lasted}"}


def _news(rows: list[_Row], titles: Iterable[tuple[str, str | None]],
          windows: list[tuple[dict, float]]) -> list[_Row]:
    """The rows that say more than the titles of a stretch, which are given as they are known
    again. That of a window stands in its bar, with the name of the application behind it."""
    said = {text for text, _ in titles}
    said.update(_known(notes.compared(window["title"] or "")) for window, _ in windows)
    return [row for row in rows if said.isdisjoint(
        _known(notes.compared(text)) for text in (row.text, _worded(row.text) or row.text))]


def bare_title(window: dict) -> str:
    """The title of a window of the log without the name of its application, which most programs
    write behind it: `offer.docx - Word` by Microsoft Word is `offer.docx`, and a title that is that
    name alone is empty. The name can have a word more there, as in `Mozilla Firefox`."""
    title = window["title"] or ""
    beside = [*_BESIDE.finditer(title)]
    begins, ends = beside[-1].span() if beside else (0, 0)
    name, last = (set(notes.compared(text).split())
                  for text in (window["name"] or "", title[ends:]))
    its = last == name or beside and last and (
        last < name or name and name < last and len(last - name) == 1)
    return title[:begins] if its else title


def desktop(pictures: list[dict]) -> Callable[[dict], bool]:
    """What says of a line whether it is one of the desktop's own. They are learned from `pictures`,
    which are those of one computer in the order of time."""
    places = _desktop(_scenes(pictures))

    def is_own(line: dict) -> bool:
        text, box = _placed(line)
        return any(near(own, box) for own in places.get(text, ()))

    return is_own


def rows(lines: list[dict]) -> list[tuple[str, list[dict]]]:
    """These lines as they are read on the screen: the rows from the top, each as its text in `ROW`
    characters at the most, with ` | ` between what stands side by side, and its lines, the topmost
    first."""
    return [(_cut(row.text, ROW), [lines[place] for place in row.lines])
            for row in _rows(lines, {})]


# From the pictures to the entries

def _scenes(pictures: list[dict]) -> list[list[dict]]:
    """The pictures in runs that show much the same.

    A picture goes on with the scene of the one before it where the two are alike and no more than
    `APART` seconds lie between their stretches. Between two pictures of one recording more can lie:
    nothing is there but pictures that wait for their reading or could not be read.
    """
    scenes: list[list[dict]] = []
    before, shown = None, set()
    for picture in pictures:
        lines = {_DIGITS.sub("0", notes.compared(line["text"])) for line in picture["lines"]}
        if before is not None and (
                picture["recording"] == before["recording"]
                or picture["from"] - before["to"] <= APART) and _alike(shown, lines):
            scenes[-1].append(picture)
        else:
            scenes.append([picture])
        before, shown = picture, lines
    return scenes


def _alike(one: set[str], other: set[str]) -> bool:
    """Whether two pictures show much the same, by the different lines of each: those that are in
    both have at least half of the characters of the picture that has fewer. A picture without words
    is alike to another without words and to no other."""
    fewer = min(sum(map(len, one)), sum(map(len, other)))
    return 2 * sum(map(len, one & other)) >= fewer if fewer else one == other


def near(one: tuple[int, ...], other: tuple[int, ...]) -> bool:
    """Whether two places are the same one: they differ by `MOVED` pixels at most in each number."""
    return all(abs(a - b) <= MOVED for a, b in zip(one, other))


def _placed(line: dict) -> tuple[str, tuple[int, int, int, int]]:
    """A line as it is known again from scene to scene: its text and the four sides of its box. In a
    line that holds a time of day the digits do not count, so that a clock stays the same line."""
    left, top = line["left"], line["top"]
    return _known(notes.compared(line["text"])), (left, top, left + line["width"],
                                                  top + line["height"])


def _known(text: str) -> str:
    """A text that is compared already, without the digits where it holds a time of day."""
    return _DIGITS.sub("0", text) if _TIME_OF_DAY.search(text) else text


def _desktop(scenes: list[list[dict]]) -> dict[str, list[tuple[int, int, int, int]]]:
    """Where the desktop's own lines stand: for each text, as `_placed` gives it, the places that
    have a line with it in at least three of four scenes. With fewer than four scenes nothing tells
    the desktop's lines from a window's.

    A place is where the first line was seen that is near to no earlier place of its text, and a
    line that is near to several places counts for the first of them.
    """
    if len(scenes) < 4:
        return {}
    places: dict[str, list[tuple[tuple[int, int, int, int], set[int]]]] = {}
    for number, scene in enumerate(scenes):
        for text, box in dict.fromkeys(_placed(line) for picture in scene
                                       for line in picture["lines"]):
            known = places.setdefault(text, [])
            standing = next((standing for place, standing in known if near(place, box)), None)
            if standing is None:
                known.append((box, standing := set()))
            standing.add(number)
    return {text: [place for place, standing in known if 4 * len(standing) >= 3 * len(scenes)]
            for text, known in places.items()}


def _rows(lines: list[dict], desktop: dict[str, list[tuple[int, int, int, int]]]) -> list[_Row]:
    """The rows of a picture from the top, without the desktop's own lines.

    A line belongs to the row before it where its top lies no farther below that of the row's first
    line than half the height of the smaller of the two.
    """
    rows: list[list[int]] = []
    for place in sorted(range(len(lines)),
                        key=lambda place: (lines[place]["top"], lines[place]["left"])):
        line = lines[place]
        text, box = _placed(line)
        if any(near(own, box) for own in desktop.get(text, ())):
            continue
        first = lines[rows[-1][0]] if rows else None
        if first and 2 * (line["top"] - first["top"]) <= min(line["height"], first["height"]):
            rows[-1].append(place)
        else:
            rows.append([place])
    made = []
    for row in rows:
        across = [lines[place] for place in sorted(row, key=lambda place: lines[place]["left"])]
        made.append(_Row(" | ".join(line["text"] for line in across),
                         (across[0]["left"], lines[row[0]]["top"]), row))
    return made


def _title(rows: list[_Row]) -> str:
    """The title of a picture with these rows, and of a scene that begins with it."""
    return rows[0].text if rows else NO_WORDS


def _is_clock(part: str) -> bool:
    """Whether a part of a row is the clock of a desktop (`Fri Jan 1 12:20 AM`): a time of day, and
    beside it a day of the month in four words at the most. A call that counts its minutes has no
    such day."""
    beside, times = _TIME_OF_DAY.subn(" ", part)
    return times == 1 and len(beside.split()) <= 4 and any(
        1 <= int(number) <= 31 for number in _DIGITS.findall(beside))


def _worded(row: str) -> str:
    """A row without those of its parts in which no word stands."""
    return " | ".join(part for part in row.split(" | ") if _WORD.search(part))


def _worded_title(rows: list[_Row]) -> str:
    """The title of a scene for whoever is to know a time again by it: the topmost row in which a
    word stands. The log of the windows has better titles, and a computer can be without one, as a
    GNOME is until the login after JobOS was set up."""
    return next(filter(None, (_worded(row.text) for row in rows)), NO_WORDS)


def _window(windows: list[dict], parts: list[_Part]) -> dict | None:
    """The window that was in front for most of the time of these parts, which lie in one turn, as
    its name and its title are told. Of two alike it is the earlier one. None is given where nobody
    noted what was in front, and where something was left out."""
    turn = parts[0].turn
    if turn is None or turn["name"] is None:
        return None
    longest: dict[str | None, float] = {}
    for part in parts:
        for window in front.during(windows, part.begins, part.ends):
            lasted = min(part.ends, window["until"]) - max(part.begins, window["start"])
            longest[window["title"]] = longest.get(window["title"], 0) + lasted
    # In the moments between two files of the log no window is in front, though the application is.
    return _as_told(turn["name"], max(longest, key=longest.get, default=None))


def _as_told(name: str, title: str | None) -> dict:
    """The name of an application and the title of its window as they are told."""
    return {"name": _on_one_row(name) or front.NAMELESS, "title": _on_one_row(title or "")}


def _over(window: dict) -> str:
    """The title of what is told of a window: the application, and behind it the window's own."""
    return ": ".join(filter(None, (window["name"], window["title"])))


def _on_one_row(text: str) -> str:
    return " ".join(text.split())


def plain(picture: dict, left_out: list[dict]) -> bool:
    """Whether a picture is a plain one, as a computer records them in place of a screen of which
    something is left out: it has no words, and was taken in one of the windows `left_out` or stands
    for a time that is theirs for the most part. The log and the film can differ by a moment."""
    begins, ends = picture["from"], picture["to"]
    return not picture["lines"] and (
        any(one["start"] <= picture["at"] < one["until"] for one in left_out)
        or 2 * sum(max(0, min(ends, one["until"]) - max(begins, one["start"]))
                   for one in left_out) > ends - begins)


def filmed(pictures: list[dict], windows: list[dict]) -> list[dict]:
    """Those of the pictures of a computer that show its screen, by the `windows` of its log. The
    others are `plain`, and the desktop's own lines are learned without them: a line that stands
    everywhere else would seem to come and go."""
    left_out = [turn for turn in front.turns(windows) if turn["name"] is None]
    return [picture for picture in pictures if not plain(picture, left_out)]


def _times(picture: dict, turns: list[dict],
           its: Callable[[str | None], bool] | None) -> list[_Part]:
    """The times for which a picture is told. `turns` are those of its computer (`front.turns`), and
    `its` is given for the text about one application, and says whether a name is that one's.

    By the log a picture is one of its own application, for the times in which that was in front
    (`front.of_picture`). What nobody noted of the time for which it stands is told without a name,
    unless it is a moment between two files of the log. Where nobody noted what was in front when
    the picture was taken, all is told so for which it stands, but what was left out."""
    parts = [_Part(picture, *one) for one in front.of_picture(picture, turns)]
    if its is not None:
        return [part for part in parts if its(part.turn["name"])]
    begins, ends = picture["from"], picture["to"]
    known = [(turn["start"], turn["until"]) for turn in front.during(turns, begins, ends)
             if parts or turn["name"] is None]
    beside = [_Part(picture, since, until, None)
              for since, until in front.without(begins, ends, known)
              if not parts or until - since > ring.LATE_SECONDS]
    return sorted([*parts, *beside], key=lambda part: part.begins)


def _entries(computer: dict, start: float, end: float, application: str | None) -> list[_Entry]:
    """The entries of one computer, cut to the stretch from `start` to `end`, before anything is
    told of them. What a scene has of one turn of an application goes into the entry before it where
    it has the same title and begins no more than `APART` seconds later.

    No entry goes over a time that was left out, over one of which the log has nothing or, in the
    text about one application, over a visit to another one. What lies between these is a run.

    The desktop's own lines come from the scenes of the stretch and of the time around it, in one
    order of time: a window that stood there before the stretch began is one scene with what the
    stretch shows of it. A plain picture has none of these lines and teaches nothing.
    """
    pictures, windows = computer["pictures"], computer.get("windows") or []
    turns = front.turns(windows)
    left_out = [turn for turn in turns if turn["name"] is None]
    its = None if application is None else front.having(application)
    shown = [picture for picture in pictures if not plain(picture, left_out)]
    desktop = _desktop(_scenes(sorted([*(computer.get("around") or ()), *shown],
                                      key=lambda picture: picture["from"])))
    runs = front.joined(({**turn, "told": turn["name"] is not None and (
        its is None or its(turn["name"]))} for turn in turns), "told")
    entries: list[_Entry] = []
    # A plain picture looks like that of a film as far as its words go, so a scene can have both.
    for scene in _scenes(pictures):
        parts = [replace(part, begins=max(start, part.begins), ends=min(end, part.ends))
                 for picture in scene if not plain(picture, left_out)
                 for part in _times(picture, turns, its)
                 if max(start, part.begins) < min(end, part.ends)]
        for (_, run), those in itertools.groupby(parts, key=lambda part: (
                id(part.turn), (part.turn is None, front.begun(runs, part.begins)))):
            those = list(those)
            seen = [(picture, _rows(picture["lines"], desktop)) for picture, _ in
                    itertools.groupby(part.picture for part in those)]
            begins, window = those[0].begins, _window(windows, those)
            title = _title(seen[0][1]) if window is None else _over(window)
            if (not entries or run != entries[-1].run or begins - entries[-1].ends > APART
                    or notes.compared(title) != notes.compared(entries[-1].title)):
                entries.append(_Entry(title, window and notes.compared(window["title"]), run,
                                      begins, begins))
            entries[-1].seen += seen
            entries[-1].ends = those[-1].ends
    return entries


def _share(computers: list[list[_Entry]]) -> None:
    """Give the entries of all computers the rows that are told of them.

    A row is told once in the whole text, in the entry in which it was first seen, and one that is
    the entry's title is not told there (`_is_title`). One that a shorter row of the entry has
    grown into (`_grown_from`) takes the place of that one and counts as one that came later.
    Nothing else is put together: two rows that differ in a number are two rows.
    """
    told: set[str] = set()
    views = heapq.merge(*([(picture, rows, entry) for entry in entries
                           for picture, rows in entry.seen] for entries in computers),
                        key=lambda view: view[0]["from"])
    for picture, rows, entry in views:
        texts = [notes.compared(row.text) for row in rows]
        for place, (text, row) in enumerate(zip(texts, rows)):
            if text in told or _is_title(entry, text, topmost=place == 0):
                continue
            told.add(text)
            shorter = _grown_from(entry, row, text, texts)
            if shorter is None:
                row.mark = "=" if picture is entry.seen[0][0] else "+"
                entry.told[text] = len(entry.rows)
                entry.rows.append(row)
            else:
                entry.told[text] = entry.told.pop(shorter)
                entry.rows[entry.told[text]] = row


def _is_title(entry: _Entry, text: str, topmost: bool) -> bool:
    """Whether a row with this text says nothing that the title of the entry does not. By the log
    the title is that of the window. The topmost row of a screen is mostly the bar with that title,
    of which a browser shows a part, so that row is no news where the title has all of it."""
    if entry.window is None:
        return text == notes.compared(entry.title)
    return text == entry.window or topmost and text in entry.window


def _grown_from(entry: _Entry, row: _Row, text: str, texts: list[str]) -> str | None:
    """The row of the entry that `row` is, grown longer, as a sentence that is typed grows: `row`
    begins with the whole of it and stands where it stood. Of several it is the longest. One that
    still stands on the screen, among the `texts` of the same picture, has not grown."""
    for length in range(len(text) - 1, 0, -1):
        shorter = text[:length]
        if (shorter in entry.told and shorter not in texts
                and near(row.place, entry.rows[entry.told[shorter]].place)):
            return shorter
    return None


# What is told beside the words

def _aside(asked: dict, computer: dict, windows: list[dict]) -> list[tuple[float, float, str]]:
    """What is told of a computer beside its words, each with from when to when: the times without a
    recording, what is recorded now and has not arrived, those that were deleted, those of which
    nothing was read, those of the `windows` in which something was left out, and the meetings.

    The next file of a recording can begin `ring.LATE_SECONDS` after the one before it ended, so
    only a longer time counts as one without a recording, or as one that is recorded now. The
    seconds that lie between a recording and a stretch that was deleted count by themselves.
    """
    start, end = asked["start"], min(asked["end"], asked["now"])
    coming = computer.get("coming") or []
    found, at = [], start
    for begins, ends in sorted([*computer["recorded"], *computer["deleted"], *coming,
                                [end, end]]):
        if min(begins, end) - at > ring.LATE_SECONDS:
            found.append((at, min(begins, end), "no recording of the screen"))
        at = ends
    found += [(begins, ends, "being recorded now: it shows here within about ten minutes")
              for begins, ends in coming if ends - begins > ring.LATE_SECONDS]
    for kind, words in (("deleted", "deleted"), ("unread", "recorded, not read"),
                        ("failed", "recorded, could not be read")):
        found += [(begins, ends, words) for begins, ends in computer[kind]]
    found += [(window["start"], window["until"], "left out")
              for window in windows if window["left_out"]]
    # A meeting is given by the time of its recordings, and in some of that it had not begun yet.
    return found + [(max(start, meeting["began"]), min(asked["end"], meeting["ended"]),
                     f"a meeting, {meeting['id']}: {_TRANSCRIPTS[meeting['transcript']]}")
                    for meeting in computer["meetings"]
                    if meeting["ended"] > start and meeting["began"] < asked["end"]]


# The text and its room

def _part(asked: dict, computer: dict, entries: list[_Entry], room: int) -> str:
    """What the text has of one computer, in the order of time. Where the stretch has more than one
    day, the date stands before what is told first of each. The room is given out in this order:

    - A quarter of it at most goes to the rows beside the words, the longest stretches first.
    - Half of it at most goes to these and the heads of the entries together, with the name of the
      computer, the row that says what was in front (`_in_front`) and the dates. Where the heads
      need more, the entries that lasted the shortest are left out, one after the other, and of two
      alike the later one.
    - The rows of the entries get what is left (`_give_out`).

    What is left out has a row that counts it: at the top for the rows beside the words, and at its
    time for the entries. The room of these rows comes out of the same share.
    """
    several = _local(asked, asked["start"], "%Y-%m-%d") != _local(asked, asked["end"] - 1,
                                                                  "%Y-%m-%d")

    def timed(begins: float, ends: float, said: str, entry: _Entry | None = None) -> _Timed:
        since, until = _local(asked, begins, "%H:%M:%S"), _local(asked, ends, "%H:%M:%S")
        return _Timed(begins, ends - begins, _local(asked, begins, "%Y-%m-%d") if several else None,
                      until, f"{since} to {until}  {said}", entry)

    top = [f"{computer['name']}:"] if len(asked["computers"]) > 1 else []
    windows = front.cut(computer.get("windows") or (), asked["start"], asked["end"])
    if windows:
        top.append(_in_front(windows, asked.get("application"), bool(computer.get("unnoted"))))
    beside = sorted((timed(begins, ends, f"({words})")
                     for begins, ends, words in _aside(asked, computer, windows)),
                    key=lambda one: (-one.lasted, one.begins))
    told = _fitting([one.head for one in beside], room // 4)
    if told < len(beside):
        told = _fitting([one.head for one in beside],
                        room // 4 - len(_not_listed(len(beside))) - 1)
        top.append(_not_listed(len(beside) - told))

    heads = [timed(entry.begins, entry.ends, _cut(entry.title, TITLE), entry) for entry in entries]
    everything = sorted([*beside[:told], *heads], key=lambda one: one.begins)
    lasting = sorted(heads, key=lambda one: -one.lasted)
    # A head has 23 characters or more and a line feed. No half has room for more heads than this.
    most = max(0, room // 2 + 1) // 24
    for one in lasting[most:]:
        one.left_out = True
    del lasting[most:]
    while lasting and len("\n".join(_laid(top, everything))) > room // 2:
        lasting.pop().left_out = True

    _give_out([one for one in heads if not one.left_out],
              room - len("\n".join(_laid(top, everything))))
    return "\n".join(_laid(top, everything))


def _in_front(windows: list[dict], application: str | None, in_part: bool) -> str:
    """The row that says for how long each application was in front, in `ROW` characters at most:
    the longest first, then how many others there are, and what was left out at the end. Where the
    text is about an `application` that never was, it says that, and with `in_part` that the log
    does not have all of the time."""
    named, left_out = [], []
    its = None if application is None else front.having(application)
    for name, seconds, _ in front.lasting(windows):
        lasted = front.duration(seconds)
        if name is None:
            left_out.append(f"left out {lasted}")
        elif its is None or its(name):
            named.append(f"{_cut(_on_one_row(name) or front.NAMELESS, TITLE)} {lasted}")
    if not named and application is not None:
        named = [f'nothing with "{_cut(_on_one_row(application), TITLE)}" in its name'
                 f"{', as far as that is noted' if in_part else ''}"]
    for others in range(len(named) + 1):
        count = [f"{others} other{'' if others == 1 else 's'}"] if others else []
        row = f"In front: {', '.join([*named[:len(named) - others], *count, *left_out])}"
        if len(row) <= ROW:
            break
    return row


def _local(asked: dict, moment: float, form: str) -> str:
    """A moment by the clock of the one who asks."""
    return time.strftime(form, time.gmtime(moment + 60 * asked["offset"]))


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most - 3] + "..."


def _not_listed(number: int) -> str:
    """The row that counts what is left out of the rows beside the words."""
    if number == 1:
        return "(1 more time without words or with a meeting is not listed)"
    return f"({number} more times without words or with a meeting are not listed)"


def _more(number: int) -> str:
    """The row that counts what is left out of an entry."""
    return f"  {number} more row{'s' if number > 1 else ''}"


def _fitting(rows: list[str], room: int) -> int:
    """How many of the rows, from the first one on, `room` characters hold, each with a line
    feed."""
    for number, row in enumerate(rows):
        room -= len(row) + 1
        if room < 0:
            return number
    return len(rows)


def _lasting(titles: Iterable[tuple[_Title, float]]
             ) -> dict[tuple[str, str | None], tuple[_Title, float]]:
    """These titles by what they are known again by, each as it was first seen and with all of its
    seconds, the longest first."""
    found: dict[tuple[str, str | None], tuple[_Title, float]] = {}
    for title, seconds in titles:
        known = title.known
        first, before = found.get(known, (title, 0.0))
        found[known] = first, before + seconds
    return dict(sorted(found.items(), key=lambda one: -one[1][1]))


def _within(room: int, titles: list[str], rows: list[_Row]) -> list[str]:
    """What is told of one stretch of work in `room` characters. The titles have half of it, and
    more where the rows below them need less."""
    below = _length(row.told for row in rows)
    first = titles[:_fitting(titles, max(room // 2, room - below))]
    left = room - _length(first)
    return [*first, *(_chosen(rows, left) if left >= min(below, COUNT) else ())]


def _length(rows: Iterable[str]) -> int:
    """How many characters the rows have, each with a line feed."""
    return sum(len(row) + 1 for row in rows)


def _parts(needs: list[int], room: int) -> list[int]:
    """How much of `room` each gets of those that need so much: all of it where that is less than an
    equal part, and what is left goes to the others in equal parts."""
    gets = [0] * len(needs)
    for left, place in zip(range(len(needs), 0, -1),
                           sorted(range(len(needs)), key=lambda place: needs[place])):
        gets[place] = min(needs[place], room // left)
        room -= gets[place]
    return gets


def _laid(top: list[str], everything: list[_Timed]) -> list[str]:
    """The rows of a part: `top` first, and then what is told at its time. Entries that are left out
    one after the other are counted in one row."""
    rows, day, others = [*top], None, 0
    for one in everything:
        others = others + 1 if one.left_out else 0
        row = f"  ({others} shorter until {one.until})" if others else one.head
        if others > 1:
            rows[-1] = row
            continue
        if one.day != day:
            day = one.day
            rows.append(day)
        rows += [row, *one.below]
    return rows


def _give_out(entries: list[_Timed], room: int) -> None:
    """Give the entries the rows below their heads, in `room` characters for all of them.

    Each has the `COUNT` first of all. That is less than a head has, and the heads took no more than
    half of the room, so there is enough for all. Then, from the first entry on and as far as the
    room goes, each gets up to `SHARE` characters. What is left goes in equal parts to those that
    have more to tell.
    """
    needs = [sum(len(row.told) + 1 for row in one.entry.rows) for one in entries]
    gets = [min(need, COUNT) for need in needs]
    room -= sum(gets)
    for place, need in enumerate(needs):
        more = min(min(need, SHARE) - gets[place], room)
        gets[place] += more
        room -= more
    part, wants = 0, sorted(need - got for need, got in zip(needs, gets))
    for place, want in enumerate(wants):
        part = room // (len(wants) - place)
        if want > part:
            break
        room -= want
    for one, got in zip(entries, gets):
        one.below = _chosen(one.entry.rows, got + part)


def _chosen(rows: list[_Row], room: int) -> list[str]:
    """What is told of an entry in `room` characters: the rows that came later before those that
    stood there first, the longer before the shorter, and of two alike the later one. A row that
    does not fit is passed over. They stand in the order in which they were seen, those of the first
    picture first, and a last row counts those that are left out."""
    if sum(len(row.told) + 1 for row in rows) > room:
        room -= COUNT
    chosen = set()
    for place in sorted(range(len(rows)), key=lambda place: (
            rows[place].mark == "=", -len(rows[place].told), -place)):
        if len(rows[place].told) + 1 <= room:
            chosen.add(place)
            room -= len(rows[place].told) + 1
    told = [rows[place].told for mark in "=+" for place in sorted(chosen)
            if rows[place].mark == mark]
    return told if len(told) == len(rows) else [*told, _more(len(rows) - len(told))]
