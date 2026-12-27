"""One text that says what stood on the recorded screens in a stretch of time, and when.

An hour of a screen has up to 240 pictures that were read, and they repeat most of their words.
`tell` makes one text of them, for an agent that is asked what was done and for a person:

    14:12:00 to 14:16:00  Mail - user@example.com
      = Inbox 12 | Re: Count of the north shelves
      + The photographs follow today.
    14:16:00 to 14:31:00  (no recording of the screen)

Who did what, it leaves to its reader. The text is made of these:

- A *scene* is a run of pictures that show much the same (`_scenes`).
- The *desktop's own* lines stand there whatever window is in front, as a panel with its clock does
  (`_desktop`). They are told nowhere.
- A *row* is what stands side by side on the screen (`_rows`). So a menu is one row and not eight,
  and a table comes back in its rows.
- The *title* of a scene is the topmost row of its first picture. That is mostly the title of a
  window, and on a Mac the bar of menus, which begins with the name of the application.
- An *entry* is what the text has under one title: a scene, with those of the same title that
  follow it (`_entries`). Its rows are told in the order in which they were first seen (`_share`),
  first those that stood in its first picture, with the mark `=`, and then those that came later,
  with a `+`.
- Beside the words stand the times for which there are none, and the meetings (`_aside`).

Texts are compared as the search compares them (`notes.compared`). Everything here is a function of
its arguments: it reads no records, no file and no clock.
"""

from __future__ import annotations

import heapq
import re
import time
from dataclasses import dataclass, field

from jobos import ring
from jobos.server import notes
from jobos.server.screen_text import MOVED

ROOM = 12000
"""How many characters the text is to have at most where the caller names no other number."""

APART = 60
"""How many seconds may lie between two pictures of one scene, and between two scenes of one
entry."""

NO_WORDS = "(no words)"
"""The title of a scene whose first picture has no row."""

_DIGITS = re.compile(r"\d+")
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


@dataclass
class _Entry:
    """What the text has under one title. `seen` are the entry's pictures, each with its rows, and
    `rows` is what is told of them. `told` has the places in `rows` by the texts of the rows as
    they are compared."""

    title: str
    begins: float
    ends: float
    seen: list[tuple[dict, list[_Row]]] = field(default_factory=list)
    rows: list[_Row] = field(default_factory=list)
    told: dict[str, int] = field(default_factory=dict)


def tell(asked: dict, room: int = ROOM) -> str:
    """What stood on the screens in the stretch that was asked about.

    `asked` has the stretch, from `start` to `end`; `now`, after which nothing is missing yet; and
    `offset`, the distance of the asker's clock from UTC in minutes. All moments are in seconds
    since 1970. `computers` are those that were asked for, each with

    - `name`;
    - `pictures`, those that were read and whose stretch holds a moment of what was asked, in the
      order of time and none reaching into the next: each with `recording`, `at`, `from`, `to` and
      `lines` (`screen_text.Texts.recording`);
    - `recorded`, `deleted`, `unread` and `failed`, each a list of stretches as pairs of their ends,
      in the order of time and cut to what was asked;
    - `meetings`, as `meetings.shown` gives them.

    With several computers each has its name as a heading. Nothing of `asked` is changed.

    The whole text is given, also where it has more than `room` characters.
    """
    computers = asked["computers"]
    entries = [_entries(computer["pictures"], asked["start"], asked["end"])
               for computer in computers]
    _share(entries)
    rows = []
    for computer, of_it in zip(computers, entries):
        if len(computers) > 1:
            rows.append(f"{computer['name']}:")
        rows += _written(asked, _aside(asked, computer), of_it)
    return "\n".join(rows)


def heading(pictures: list[dict], at: float) -> dict:
    """What the search says of the picture that was taken at `at`: `title`, the title of the scene
    in which it stands, and `own`, the places in its `lines` of those that stand in a row with the
    title's text.

    `pictures` are those of one computer around that moment, in the form and the order in which
    `tell` is given them, and one of them was taken at exactly `at`. The title is `(no words)` where
    the scene's first picture has no row, and `own` is empty where no row of the picture has the
    title's text. Nothing of `pictures` is changed.
    """
    scenes = _scenes(pictures)
    desktop = _desktop(scenes)
    scene, picture = next((scene, picture) for scene in scenes for picture in scene
                          if picture["at"] == at)
    title = _title(_rows(scene[0]["lines"], desktop))
    return {"title": title,
            "own": sorted(place for row in _rows(picture["lines"], desktop)
                          if notes.compared(row.text) == notes.compared(title)
                          for place in row.lines)}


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


def _near(one: tuple[int, ...], other: tuple[int, ...]) -> bool:
    """Whether two places are the same one: they differ by `MOVED` pixels at most in each number."""
    return all(abs(a - b) <= MOVED for a, b in zip(one, other))


def _placed(line: dict) -> tuple[str, tuple[int, int, int, int]]:
    """A line as it is known again from scene to scene: its text and the four sides of its box. In a
    line that holds a time of day the digits do not count, so that a clock stays the same line."""
    text = notes.compared(line["text"])
    if _TIME_OF_DAY.search(text):
        text = _DIGITS.sub("0", text)
    left, top = line["left"], line["top"]
    return text, (left, top, left + line["width"], top + line["height"])


def _desktop(scenes: list[list[dict]]) -> set[tuple[str, tuple[int, int, int, int]]]:
    """The desktop's own lines, as `_placed` gives them: those that stand at one place in at least
    three of four scenes. With fewer than four scenes nothing tells them from a window's lines.

    A line stands at the place of the first one that was seen with its text and near to it.
    """
    if len(scenes) < 4:
        return set()
    places: dict[str, list[tuple]] = {}
    for number, scene in enumerate(scenes):
        for text, box in dict.fromkeys(_placed(line) for picture in scene
                                       for line in picture["lines"]):
            known = places.setdefault(text, [])
            place = next((place for place in known if _near(place[0], box)), None)
            if place is None:
                known.append(place := (box, set(), set()))
            _, standing, lines = place
            standing.add(number)
            lines.add((text, box))
    return {line for known in places.values() for _, standing, lines in known
            if 4 * len(standing) >= 3 * len(scenes) for line in lines}


def _rows(lines: list[dict], desktop: set[tuple]) -> list[_Row]:
    """The rows of a picture from the top, without the desktop's own lines.

    A line belongs to the row before it where its top lies no farther below that of the row's first
    line than half the height of the smaller of the two.
    """
    rows: list[list[int]] = []
    for place in sorted(range(len(lines)),
                        key=lambda place: (lines[place]["top"], lines[place]["left"])):
        line = lines[place]
        if desktop and _placed(line) in desktop:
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
    """The title of a scene whose first picture has these rows."""
    return rows[0].text if rows else NO_WORDS


def _entries(pictures: list[dict], start: float, end: float) -> list[_Entry]:
    """The entries of one computer, cut to the stretch from `start` to `end`, before anything is
    told of them. A scene goes into the entry of the one before it where it has the same title and
    begins no more than `APART` seconds later."""
    scenes = _scenes(pictures)
    desktop = _desktop(scenes)
    entries: list[_Entry] = []
    for scene in scenes:
        seen = [(picture, _rows(picture["lines"], desktop)) for picture in scene]
        title, begins = _title(seen[0][1]), max(start, scene[0]["from"])
        if (not entries or begins - entries[-1].ends > APART
                or notes.compared(title) != notes.compared(entries[-1].title)):
            entries.append(_Entry(title, begins, begins))
        entries[-1].seen += seen
        entries[-1].ends = min(end, scene[-1]["to"])
    return entries


def _share(computers: list[list[_Entry]]) -> None:
    """Give the entries of all computers the rows that are told of them.

    A row is told once in the whole text, in the entry in which it was first seen, and one that is
    the entry's title is not told there. One that a shorter row of the entry has grown into
    (`_grown_from`) takes the place of that one and counts as one that came later. Nothing else is
    put together: two rows that differ in a number are two rows.
    """
    told: set[str] = set()
    views = heapq.merge(*([(picture, rows, entry) for entry in entries
                           for picture, rows in entry.seen] for entries in computers),
                        key=lambda view: (view[0]["from"], view[0]["at"]))
    for picture, rows, entry in views:
        texts = [notes.compared(row.text) for row in rows]
        for text, row in zip(texts, rows):
            if text in told or text == notes.compared(entry.title):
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


def _grown_from(entry: _Entry, row: _Row, text: str, texts: list[str]) -> str | None:
    """The row of the entry that `row` is, grown longer, as a sentence that is typed grows: `row`
    begins with the whole of it and stands where it stood. Of several it is the longest. One that
    still stands on the screen, among the `texts` of the same picture, has not grown."""
    for length in range(len(text) - 1, 0, -1):
        shorter = text[:length]
        if (shorter in entry.told and shorter not in texts
                and _near(row.place, entry.rows[entry.told[shorter]].place)):
            return shorter
    return None


# What is told beside the words

def _aside(asked: dict, computer: dict) -> list[tuple[float, float, str]]:
    """What is told of a computer beside its words, each with from when to when: the times without a
    recording, those that were deleted, those of which nothing was read, and the meetings.

    The next file of a recording can begin `ring.LATE_SECONDS` after the one before it ended, so
    only a longer time counts as one without a recording. The seconds that lie between a recording
    and a stretch that was deleted count by themselves.
    """
    start, end = asked["start"], min(asked["end"], asked["now"])
    found, at = [], start
    for begins, ends in sorted([*computer["recorded"], *computer["deleted"], [end, end]]):
        if min(begins, end) - at > ring.LATE_SECONDS:
            found.append((at, min(begins, end), "no recording of the screen"))
        at = max(at, ends)
    for kind, words in (("deleted", "deleted"), ("unread", "recorded, not read"),
                        ("failed", "recorded, could not be read")):
        found += [(begins, ends, words) for begins, ends in computer[kind]]
    return found + [(max(start, meeting["start"]), min(asked["end"], meeting["end"]),
                     f"a meeting, {meeting['id']}: {_TRANSCRIPTS[meeting['transcript']]}")
                    for meeting in computer["meetings"]]


# The text

def _written(asked: dict, aside: list[tuple[float, float, str]],
             entries: list[_Entry]) -> list[str]:
    """The rows of the text for one computer, in the order of time. Where the stretch has more than
    one day, the date stands before what is told first of each."""
    def local(moment: float, form: str) -> str:
        return time.strftime(form, time.gmtime(moment + 60 * asked["offset"]))

    several = local(asked["start"], "%Y-%m-%d") != local(asked["end"] - 1, "%Y-%m-%d")
    told = [(begins, ends, f"({words})", []) for begins, ends, words in aside]
    told += [(entry.begins, entry.ends, entry.title, entry.rows) for entry in entries]
    rows, day = [], None
    for begins, ends, title, below in sorted(told, key=lambda one: one[0]):
        if several and local(begins, "%Y-%m-%d") != day:
            day = local(begins, "%Y-%m-%d")
            rows.append(day)
        rows.append(f"{local(begins, '%H:%M:%S')} to {local(ends, '%H:%M:%S')}  {title}")
        rows += [f"  {mark} {row.text}" for mark in "=+" for row in below if row.mark == mark]
    return rows
