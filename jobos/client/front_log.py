"""The log of the windows: which application was in front on this computer, from when on, and what
stood in the title of its window.

Whoever judges the pictures of the screen looks at the windows ten times a second anyway
(`jobos.client.recorder.front`) and hands each look to a `Log`. That writes a line when another
window is in front, into the directory `front` of the state directory:

    w-20260314T101500.jsonl

    {"at": 1773483300.4, "app": "firefox", "name": "Firefox", "title": "Mail - user@example.com"}
    {"at": 1773483361.0, "left_out": true}
    {"at": 1773483382.6, "app": "calc", "name": "LibreOffice Calc", "title": "shelves.ods"}
    {"at": 1773483448.0, "app": "calc", "name": "LibreOffice Calc", "title": "shelves.ods",
     "untouched": 1773483388.0}

A file is named by the second in which its first window came, in UTC, and covers one period of the
recording at the most. A window was in front until the next line, and the last one until the file
was last written: the time of the file is that of the last look, and is set once a second. So a
program that is ended without a warning leaves nothing open. What nobody could tell is in no file,
such as the time in which the computer slept.

**While something is left out of the recording, the line says so and nothing else.** Whoever calls
`Log.look` sees to it, because it has the list. What waits here until it has stood for a second is
dropped then, and has been in no file.

**The log says when nobody touches the computer.** With each look comes for how many seconds nobody
has touched a key or the mouse, where the system says it. Once that is a minute, there is a line
with the window that is in front and the moment of the last touch as `untouched`. So has every
line after it, until somebody touches the computer again: the next line has that moment, and null
as `untouched`, as every line has while somebody uses the computer. A line without that key is of a
system that does not say it. It is a time and nothing else. Which key it was, where the mouse went
and how often anybody did something is asked nowhere and written nowhere.

These lines name a window as every other one does, so that a JobOS from before, whose uploader can
still be running after an update, takes them for what they are to it. While no window is in front,
as on a bare desktop, such a time has a file of its own, whose lines have `at` and `untouched`
alone. Where the system stops saying it meanwhile, the line that ends such a time has `at` alone.
Of other times without a window there is no line.

The files wait here until the server has them (`jobos.client.run.send_windows`). `written` finds
them, and `entry` is what a request says of one.

`tests/front_log_cases.json` has looks and the files that come of them. The helper application of a
Mac, which is not written in Python, is held against the same table.
"""

from __future__ import annotations

import functools
import json
import os
import threading
import unicodedata
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from jobos import files, ring

STANDS_SECONDS = 1.0
"""How long a window has to be in front before it counts. One that is passed on the way to another
one, as with Alt+Tab, does not."""

TITLE_SECONDS = 3.0
"""How long another title has to stand in the window that is in front already. A clock or a counter
in a title would make a line each second otherwise. A look does not tell two windows of one
application apart, so this counts for the change from one of them to the other too."""

FRONT_SECONDS = 60.0
"""How long the last window in front counts as that while no window is, as when the task bar or the
desktop takes what is typed."""

UNTOUCHED_SECONDS = 60.0
"""How long nobody has touched a key or the mouse before the log says so. Whoever works makes
shorter breaks all the time, and nobody needs to know of them. It is also how long before the
beginning of a file the time can have begun of which it says so: what was longer ago, the file
before has said."""

LATE_SECONDS = 5.0
"""The longest time between two looks of which the log says something. The computer slept in a
longer one, or could not tell what was in front."""

LONGEST = 300
"""How many characters are kept of an application, and of its name."""

TITLE_LONGEST = 4000
"""How many characters of a title are kept and sent, which is as many as the server reads. It is the
server that shortens a title, after it has taken keys, the numbers of cards and passwords out of
it. Nobody can tell half a key for one, so of a title that was cut in the middle of a key here the
server would keep that half."""

FILE_BYTES = 64 * 1024
"""The size at which a file is full and another one begins. One request to the server holds several
of them."""

LARGEST_BYTES = 3 * FILE_BYTES
"""A larger file is not one of the log. One that is nearly full can still get the lines of a second,
and a line with the longest title has up to 56 KB."""

QUIET_SECONDS = 10.0
"""How long ago a file was written last that nobody writes any more. That another one was begun
since does not tell it: the feeder of a period goes on for a moment beside that of the next."""

KEPT_DAYS = 30
"""For how many days a file waits for a server that does not take it."""

SUFFIX = ".jsonl"

LEFT_OUT = None, None, None
"""What `Log.look` is given, and what a line stands for, while something is left out."""


class Line(NamedTuple):
    """What a line says, before it is written: its moment, what is in front, None where no window
    is, whether the system says for how long nobody has touched the computer, and since when that
    is, None while somebody does."""

    at: float
    said: tuple[str | None, str | None, str | None] | None
    tells: bool
    untouched: float | None


def file_name(start: float) -> str:
    """The name of a file that begins in the second `start`. It is a recording's, with a letter and
    an ending of its own."""
    return Path(ring.segment_name("w", start)).stem + SUFFIX


@dataclass(frozen=True)
class Written:
    """A file of the log, as whoever has not written it finds it."""

    path: Path
    first: int
    """The second in which it begins, by its name."""
    last: float
    """When it was written last. A file that was copied or restored has the time of that, so it is
    no later than a file can end that begins in the second `first`."""

    def holds(self, first: float, last: float) -> bool:
        """Whether it may hold a moment from `first` up to, and not including, `last`."""
        return ring.may_hold(self.first, self.last, first, last)


def written(directory: Path | str) -> list[Written]:
    """The files of the log in `directory`, the oldest first. Every other file is passed over, and
    so is one that goes meanwhile."""
    found = []
    for path in Path(directory).glob("w-*" + SUFFIX):
        named = ring.parse_name(path.name.removesuffix(SUFFIX) + ".mkv")
        try:
            if named is not None:
                found.append(Written(path, named[1], min(path.stat().st_mtime, _until(named[1]))))
        except FileNotFoundError:
            pass
    return sorted(found, key=lambda one: one.first)


def _until(start: float) -> int:
    """The moment from which on nothing more goes into a file that begins at `start`."""
    return ring.period_end(int(start)) + ring.LATE_SECONDS


def entry(file: Written) -> dict:
    """What a request says of a file: from when to when it was written, and a row for each line,
    with the moment, the application, its name and the title. The last three are None where
    something was left out, whatever else the line has. A line that names what the one before it
    names is no row, nor is one of a time without a window, and neither is a last line without its
    line feed, at which the program was ended. `untouched` has the times in which nobody touched the
    computer, also where there are none, and is missing where no line says anything of it. It stands
    beside the rows, because a server from before takes no row with more in it than those four, and
    passes over what it does not know beside them.

    Raises `ValueError` where the file holds anything else than such lines, or more than a file of
    the log ever does, and `OSError` where it cannot be read."""
    if file.path.stat().st_size > LARGEST_BYTES:
        raise ValueError("it is too large")
    try:
        said = [json.loads(line) for line in file.path.read_bytes().split(b"\n")[:-1]]
        rows = [[one["at"], *(LEFT_OUT if one.get("left_out") else
                              (one["app"], one["name"], one.get("title")))]
                for one in said if set(one) - {"at", "untouched"}]
        last = max(file.first, round(file.last, 1))
        untouched = _untouched([(one["at"], one.get("untouched")) for one in said], last)
    except (LookupError, TypeError, ValueError):
        raise ValueError("it holds something else than lines of the log") from None
    return {"from": file.first, "to": last,
            "rows": [row for before, row in pairwise([[], *rows]) if row[1:] != before[1:]],
            **({"untouched": untouched} if any("untouched" in one for one in said) else {})}


def _untouched(lines: list[tuple[float, float | None]], last: float) -> list[list[float]]:
    """The times in which nobody touched the computer, by the moment of each line of a file and
    what it says of that, and the moment at which the file ended."""
    times, since = [], None
    for at, says in [*lines, (last, None)]:
        if since is None:
            since = says
        elif says is None:
            times.append([round(since, 1), at])
            since = None
    return times


class Log:
    """The files that one program writes. `look` and `lost` take what each look found, and wait for
    no disk, because a picture waits for them. `write` brings the files up to date. It is for a
    thread that has the time."""

    def __init__(self, directory: Path | str) -> None:
        self.directory = Path(directory)
        self.lock = threading.Lock()        # around everything below
        self.unfinished: list[_File] = []   # the files of which something is still to be written
        self.file: _File | None = None      # the last of them, while it goes on
        self.last = float("-inf")           # the moment of the last look
        self.shown: tuple | None = None     # the window in front, or the last one that was
        self.shown_at = float("-inf")       # when it was seen there last
        self.said: tuple | None = None      # what the last line says
        self.coming: tuple | None = None    # what is in front and in no line yet
        self.since = 0.0                    # and since when
        self.tells = False                  # whether the last look had how long nobody has
        self.untouched: float | None = None     # touched the computer, and since when that is

    # What a look found.

    def look(self, at: float, shown: tuple[str | None, str | None, str | None] | None,
             idle: float | None = None) -> bool:
        """Take the look at the moment `at` of the wall clock. `shown` is the application in front
        as the system calls it, its name and the title of its window, which is None where titles
        are not kept. It is `LEFT_OUT` while something is left out, and None while no window is in
        front. `idle` is for how many seconds nobody has touched a key or the mouse, and None where
        the system does not say it. Returns whether there is a line to write."""
        with self.lock:
            if not 0 <= at - self.last <= LATE_SECONDS:
                self._end()                 # the clock can have been set back as well
            self.last = at
            if shown is not None:
                self.shown, self.shown_at = _kept(shown), at
            elif self.shown is not None and at - self.shown_at > FRONT_SECONDS:
                self._end()
            turns = self._turns(at, idle)
            # Without a window there is nothing to say but that nobody touches the computer.
            goes_on = (self.said is not None or self.shown is None and self.untouched is not None
                       ) and (self.file is None or at >= self.file.until)
            if goes_on:
                self.file = None
            says = goes_on or turns and self.file is not None
            if says:
                touched = not goes_on and self.untouched is None
                self._line(at - (idle or 0) if touched else at, self.said)
            comes = self._counts(at)
            if comes:
                if self.said is None:
                    self.file = None        # it is of the time without a window
                self.said, self.coming = self.shown, None
                self._line(self.since, self.said)
            if self.file is not None:
                self.file.last = at
            if self.said is None and self.untouched is None:
                self.file = None
            return says or comes

    def lost(self) -> None:
        """Nobody can tell what is in front. The log says nothing of this time."""
        with self.lock:
            self._end()

    def _counts(self, at: float) -> bool:
        """Whether what is in front has stood for long enough to get a line."""
        if self.shown == self.said:         # also where nobody knows of a window
            self.coming = None
            return False
        # Where the title alone is another one, it has to stand itself. An application that has just
        # come counts from when it came, whatever its title is meanwhile.
        title_alone = self.said is not None and self.shown[:2] == self.said[:2]
        before, self.coming = self.coming, self.shown
        if before is None or (before != self.shown if title_alone
                              else before[:2] != self.shown[:2]):
            self.since = at
        return self.shown == LEFT_OUT or at - self.since >= (
            TITLE_SECONDS if title_alone else STANDS_SECONDS)

    def _turns(self, at: float, idle: float | None) -> bool:
        """Take for how long nobody has touched the computer. Returns whether a time begins or ends
        by that of which the log is to say so."""
        self.tells = idle is not None
        lasts = idle is not None and idle >= UNTOUCHED_SECONDS
        if lasts == (self.untouched is not None):
            return False
        self.untouched = at - idle if lasts else None
        return True

    def _line(self, at: float, said: tuple | None) -> None:
        if self.file is None:
            self.file = _File(at)
            self.unfinished.append(self.file)
        self.file.lines.append(Line(at, said, self.tells, self.untouched))

    def _end(self) -> None:
        """No window that was in front until now is known to be so any longer."""
        self.file = self.shown = self.said = self.coming = None

    # The files.

    def write(self) -> None:
        """Bring the files up to date: the lines that came since the last time, and the moment of
        the last look as the time of the file. Raises OSError where the disk does not take them.
        They are written the next time then."""
        while self.unfinished:
            with self.lock:
                file = self.unfinished[0]
                lines, last, goes_on = file.lines[:], file.last, file is self.file
            there = self._put(file, lines, last)
            with self.lock:
                del file.lines[:len(lines)]
                if not goes_on:
                    self.unfinished.remove(file)
                if file is self.file:
                    if there and file.size < FILE_BYTES:
                        return
                    self.file = None        # the next look begins another one

    def _put(self, file: _File, lines: list[Line], last: float) -> bool:
        """Write these lines to the end of a file. False where the file is there no more: with the
        deletion of a stretch goes the log of that time, and what was in front then does not come
        back with the next line."""
        if file.path is None:
            files.private_dir(self.directory)
            self._create(file)
        written = "".join(json.dumps(_told(file.first, line)) + "\n" for line in lines).encode()
        try:
            if written:
                with open(file.path, "r+b") as out:
                    out.seek(file.size)     # over a line of which a full disk took a part
                    out.write(written)
                file.size += len(written)
            os.utime(file.path, (last, last))
        except FileNotFoundError:
            return False
        return True

    def _create(self, file: _File) -> None:
        """Make the file, readable by its owner alone. Two feeders of the screen can begin one in
        the same second, where one takes over from the other. The later one gets the next name."""
        while file.path is None:
            path = self.directory / file_name(file.first)
            try:
                open(path, "xb", opener=lambda name, how: os.open(name, how, 0o600)).close()
            except FileExistsError:
                file.first = int(file.first) + 1
            else:
                file.path = path


class _File:
    """One file, as the program that writes it knows it."""

    def __init__(self, first: float) -> None:
        self.first = self.last = first              # the first line's moment and the last look's
        self.until = _until(first)
        self.lines: list[Line] = []                 # those that are not in the file yet
        self.path: Path | None = None               # None until it is made
        self.size = 0                               # of all lines that are in it


def _told(first: float, line: Line) -> dict:
    """A line as it is written into the file that begins at `first`."""
    at = round(max(line.at, first), 1)
    since = {"untouched": None if line.untouched is None
             else round(max(line.untouched, first - UNTOUCHED_SECONDS), 1)} if line.tells else {}
    if line.said is None:
        return {"at": at, **since}
    if line.said == LEFT_OUT:
        return {"at": at, "left_out": True, **since}
    app, name, title = line.said
    return {"at": at, "app": app, "name": name, **({} if title is None else {"title": title}),
            **since}


@functools.lru_cache(maxsize=8)
def _kept(shown: tuple) -> tuple:
    """What the log keeps of a window. Where the system does not say which application it is of, it
    can be one that is left out, so its title is not kept."""
    if shown == LEFT_OUT:
        return LEFT_OUT
    app, name, title = (text and _words(text, longest) for text, longest in
                        zip(shown, (LONGEST, LONGEST, TITLE_LONGEST)))
    return app, name or app, title if app else None


def _words(text: str, longest: int) -> str:
    """A text without what has no width, such as the mark that Edge has in its own name, with a
    blank in the place of each line feed, and with no more than `longest` characters."""
    kinds = ((one, unicodedata.category(one)) for one in text)
    return "".join(" " if kind[0] == "Z" or one in "\t\n\v\f\r\x85" else one
                   for one, kind in kinds
                   if kind not in ("Cc", "Cf", "Cs") or one in "\t\n\v\f\r\x85")[:longest]
