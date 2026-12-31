"""The windows on the screen: which of them can be seen, which are left out of the recording, and
what a person is told about that.

Whoever has the pictures in hand asks the system for the windows of the moment, which is a look,
and judges each picture by it: the feeder of the screen on Windows and on X11, and the helper
application on a Mac. The rules are here, and `tests/front_cases.json` holds their answers for the
helper, which is not written in Python. Each system's own module has the look.

The feeder has every picture before it is encoded (`shared.feed_screen`), and a `Judge` says of each
whether it may be written. In the place of one that may not, the feeder writes a plain gray picture,
so the file goes on and says that something is missing.

The same looks tell which window is in front, and the judge hands that to a log
(`jobos.client.front_log`). Two more files lie beside it in the directory `front` of the state
directory:

    list.json   what is left out, for this system alone: {"apps": [names of applications],
                "titles": [words of titles], "keep_titles": whether the log keeps titles,
                "private": {name of a browser: {"ends": [...], "first": [...]}}}, by which its
                private windows are known (`is_private`, `undecided`). The names are in small
                letters, and the words as `comparable` gives them. The recorder and the command
                that changes the list write it, and every judge reads it. The one that an older
                JobOS has written has no `private`, and JobOS's own browsers count then. On a Mac
                `asked` has further browsers, of the same form. They say it to a screen reader
                alone, and count only while macOS lets the helper application hear that. `events`
                has the names of those that say it to an Apple Event. An older application looks at
                neither.
    now.json    what a judge knows at this moment. `jobos client status` reads it, and so does the
                judge of the next feeder. It names applications that are left out, so it stays on
                this computer.
"""

from __future__ import annotations

import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from jobos import files, own_files
from jobos.client import front_log
from jobos.client.recorder import shared


Box = tuple[int, int, int, int]
"""Left, top, width and height in pixels. On a desktop with several screens they are counted from
the corner of the main one as a rule, and what lies left of it or above it is below zero."""


@dataclass(frozen=True)
class Window:
    """A window in a look. A look has them from the one in front to the one farthest back, without
    those that are minimized or hidden."""

    app: str
    """What the system calls the application: a bundle identifier, the name of a program's file, or
    the class of a window. It is compared without regard to case. On Windows and on X11 the desktop
    itself and the task bar or the panels have none, and no name and no title. They are always in
    sight, so nothing on the list is to name them, and they cover what is behind them."""
    name: str
    """What a person calls it."""
    title: str
    """What stands in the title of the window, empty where the system does not tell it."""
    box: Box
    """Its place on the desktop. On a Mac that is counted in pixels of the recorded screen."""
    solid: bool
    """Whether nothing behind it shows through it. This is said only of a window of which it is
    known: a mistake here puts a password into the recording."""
    front: bool
    """Whether it takes what is typed."""
    mark: str | None = ""
    """What a browser says of its window beside the title, where the system has that: Windows has
    the identifier by which its task bar groups the window, and the name for screen readers. On a
    Mac it is the title that a screen reader hears, and for a browser that is asked by an Apple
    Event the word of the helper application: "private", "ordinary", or "perhaps private" where
    that is not known. None until there is an answer."""
    new: bool = field(default=False, compare=False)
    """Whether it came up less than `HOLD_SECONDS` ago, so that its browser may still have to say
    whether it is a private one."""
    late: bool = field(default=False, compare=False)
    """Whether the browser has not said it in that time. The window counts as a private one then
    until it does, for `DOUBT_SECONDS` at the most."""
    shows_more: bool = False
    """Whether it shows more than the windows of a look, such as cards of what was open earlier.
    Nobody can say what that is, so it is left out as soon as anything is."""
    number: int = field(default=0, compare=False)
    """By which the system tells it from every other window for as long as it is there. Where a look
    has a row for each name of a window, all of them have the same. A row that stands for no window
    of an application has 0."""


def seen(windows: list[Window], screens: Sequence[Box]) -> list[Window]:
    """Those of which some part lies on one of the recorded screens and is not covered by solid
    windows before it. `windows` come from front to back, and `screens` are the places that the
    recorded ones have on the desktop."""
    return [one for place, one in enumerate(windows) if _shows(one, windows[:place], screens)]


def left_out(windows: list[Window], screens: Sequence[Box], listed: dict) -> list[Window]:
    """Those that can be seen and that the list names: by the application, by a word that is
    anywhere in the title, or as a private window of a browser. `listed` is what `front/list.json`
    holds.

    The list is asked first. As a rule no window is on it, and this then costs next to nothing with
    each picture."""
    return [one for place, one in enumerate(windows)
            if _is_listed(one, listed) and _shows(one, windows[:place], screens)]


def _is_listed(window: Window, listed: dict) -> bool:
    if window.shows_more:
        return any(listed.get(key) for key in NOTHING)
    return window.app.lower() in listed["apps"] or is_private(window, listed) \
        or window.late and _browser(window, listed) is not None or bool(caught_by(window, listed))


def comparable(text: str) -> str:
    """`text` in the one form in which titles and the words of the list are compared: in small
    letters, with a letter and its accent as one character, and with every kind of blank as the one
    that a person types. The look of a title tells none of these differences.

    Each letter is changed by itself. A whole text would get another small sigma at the end of a
    word than inside one, and neither `Front.swift` nor a word that is searched in another does
    that."""
    return "".join(map(str.lower, unicodedata.normalize("NFKC", text)))


def caught_by(window: Window, listed: dict) -> list[str]:
    """The words of the list that stand in the title of the window."""
    if not listed["titles"]:        # as a rule, and a look asks this of each window
        return []
    title = comparable(window.title)
    return [words for words in listed["titles"] if words in title]


DIRECTION = dict.fromkeys([0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)])
"""The marks for the direction of writing. With texts in Hebrew or Arabic, Edge puts some of them
around the title of its window and into it."""


def is_private(window: Window, listed: dict) -> bool:
    """Whether a browser says of its window that it is a private one.

    The browser is told by what the system calls it, and its private window by how the title ends,
    or what else the window says (`Window.mark`). An end is what the browser itself puts behind the
    title of the page, letter by letter and as a rule with its own name. So a page that is called
    "Private Browsing explained" makes no window a private one. Nor does one that is called as a
    private window ends, because the end of an ordinary window stands behind it, in Edge with the
    name of the profile, also where there is only one. Two kinds of ordinary windows have nothing
    there, and such a page makes them private: those of Firefox on a Mac, and those that Edge opens
    for a single page as an application."""
    known = _browser(window, listed)
    if known is None:
        return False
    # The title of such a window on a Mac is that of the page alone, and says nothing of it.
    said = [window.mark or ""] if known.get("asked") else [window.title, window.mark or ""]
    return any(one.translate(DIRECTION).endswith(tuple(known["ends"]))
               or one.translate(DIRECTION).startswith(tuple(known.get("starts", ())))
               for one in said)


def undecided(windows: list[Window], screens: Sequence[Box], listed: dict) -> bool:
    """Whether a window can be seen of which nobody knows yet if it is a private one."""
    return any(has_yet_to_say(one, listed) and _shows(one, windows[:place], screens)
               for place, one in enumerate(windows))


def has_yet_to_say(window: Window, listed: dict) -> bool:
    """Whether a browser has yet to say if its new window is a private one: it has not answered, or
    the title is one that every window of it has at first."""
    known = _browser(window, listed) if window.new else None
    return known is not None and (window.mark is None or window.title in known["first"])


def _browser(window: Window, listed: dict) -> dict | None:
    """What the list says of the browser whose window it is. None where private windows are not left
    out, and for every other application."""
    return listed.get("private", {}).get(window.app.lower())


def called(window: Window, listed: dict) -> str:
    """What a person reads of a window that is left out: the name of the application, and that it is
    a private window or is left out by its title, where that alone is the reason. By which words is
    not said: the icon shows this on the screen, and what stands there is recorded."""
    name = window.name or window.app
    if window.app.lower() in listed["apps"]:
        return name
    if is_private(window, listed):
        return f"{name} (private)"
    return by_title(window) if caught_by(window, listed) else name


def by_title(window: Window) -> str:
    """The same of one that is left out by its title."""
    return f"{window.name or window.app} (by its title)"


def _shows(window: Window, before: list[Window], screens: Sequence[Box]) -> bool:
    """Whether a pixel of `window` is on one of the screens and under none of the solid windows
    `before`. What is open of it is kept as rectangles, from which each of those takes its own away.
    """
    left, top, width, height = window.box
    parts = [(max(left, x), max(top, y), min(left + width, x + wide), min(top + height, y + high))
             for x, y, wide, high in screens]
    still_open = [part for part in parts if part[0] < part[2] and part[1] < part[3]]
    for one in before:
        if one.solid and still_open:
            still_open = [piece for part in still_open for piece in _without(part, one.box)]
    return bool(still_open)


def _without(part: tuple[int, int, int, int],
             box: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """What a box leaves of a rectangle: four rectangles at the most. A rectangle is written here by
    its left, top, right and bottom edge, and the last two lie just outside it."""
    left, top, right, bottom = part
    from_x, from_y, width, height = box
    to_x, to_y = from_x + width, from_y + height
    if from_x >= right or to_x <= left or from_y >= bottom or to_y <= top:
        return [part]
    above, below = max(top, from_y), min(bottom, to_y)
    return [piece for piece in ((left, top, right, above), (left, below, right, bottom),
                                (left, above, from_x, below), (to_x, above, right, below))
            if piece[0] < piece[2] and piece[1] < piece[3]]


def plain(width: int, height: int, bgr0: bool = False) -> bytes:
    """The picture that stands in the place of those that are left out: one dark gray, as the
    feeders deliver a picture (NV12 in the range from 16 to 235), with nothing written on it. The
    words of the screen are read from the pictures, and every search for a word on this one would
    find it.

    With `bgr0` it has the pixels of a screen, as the feeder of an X display delivers one: blue,
    green, red and a byte that nobody uses. The film has the same gray of both."""
    if bgr0:
        return b"\x25\x25\x25\0" * (width * height)
    return b"\x30" * (width * height) + b"\x80" * (width * height // 2)


LOOK_SECONDS = 0.1
"""How often the windows are looked at, whatever the feeder waits for meanwhile."""

LIST_SECONDS = 1.0
"""How often `list.json` is read, and so the longest time until a change of the list counts."""

SAY_SECONDS = 10.0
"""How often `now.json` is written although nothing in it has changed, and how long the windows
cannot be told before it says so."""

MISSED_SECONDS = 2.0
"""How long the windows may go without a look before a picture of that time counts as one that can
show anything (`Judge.missed`). A window that comes and goes within it is seen by nobody. Where 24
programs that never rest had the four processors of a Windows computer with two screens, the longest
time without a look was 1.3 seconds."""

OLD_SECONDS = 30.0
"""The age from which on `now.json` says nothing about the present."""


HOLD_SECONDS = 1.0
"""For how long the pictures wait at the most for a browser to say what its new window is. Firefox
on X11 took a tenth of a second to write it into the title, and Chrome on a slow computer with
Windows 0.4 seconds for its first answer."""

TITLE_SECONDS = 2.0
"""For how long a window stays left out in all once the words of the list have gone from its title.
On the way to the next page of a site Chrome puts the address of that one into the title at once,
and shows the old page until the new one is there. On X11 the film had the old page for 0.6 to 0.8
seconds where the title of the new one came 1.5 seconds later. Whoever leaves the site loses two
seconds of what they go to."""

DOUBT_SECONDS = 10.0
"""For how long after its first question a window is left out at the most while its browser does not
say what it is, because it hangs or the computer is busy. One that never answers would leave out
every picture for good otherwise."""


NOTHING = {"apps": frozenset(), "titles": (), "private": {}}
"""What a judge has of an empty `list.json`."""


def _own_browsers() -> dict:
    """What JobOS itself brings for `private`, for a list that has no word of it. An older JobOS
    wrote that one, whose recorder can go on after an update and start the feeder of the newer. It
    does not say that private windows are to be recorded."""
    from jobos.client import leave_out

    return leave_out.private_windows()


class Judge:
    """Whether a picture of the screen may be written.

    One rule decides it: a picture is written if the look that was made after it had arrived sees
    no window of the list, and if it was taken at least `gone_seconds` after the first look that did
    not see it any more. The first half is for a window that comes. The second is for one that goes:
    on a busy computer a picture arrives more than a second after it was taken, so when it arrives
    says nothing about what it shows. A window that was left out for its title and is still there is
    left out for `TITLE_SECONDS` in all once the words have gone from it (`after_the_words`).

    **What the last look had is there until the next one that does not have it.** The window went at
    some moment between the two, and more than a second can lie there where this process gets no
    turn. Counted from the last look that had it, `gone_seconds` could be over while it still stood
    there whole. At rest this costs a tenth of a second of the film each time.

    A look is made with each picture and, by a thread of the judge, ten times a second besides. The
    feeder can be waiting for a program or for the encoder while a window comes and goes, and that
    window is in the picture that arrives next. A second thread has the files, so that no look waits
    for the disk.

    **What cannot be told counts as something to leave out.** That is a look that fails, and a list
    that could not be read since this judge began. A person who has put a password manager on the
    list must not find it in the film because something else went wrong. With an empty list nothing
    is left out, whatever fails.

    **While a browser has yet to say whether its new window is a private one, the pictures wait**
    (`holds`). The film stands still then, for `HOLD_SECONDS` at the most with each window, and goes
    on with the newest picture or turns plain. So nothing is seen of a private window, and an
    ordinary one makes no plain picture. Where such a window has gone before that, nobody learns
    what it was. The pictures wait on until `gone_seconds` after the last look that had it, and none
    that was taken by then is written (`missed`).

    **The log says no more than the film shows** (`note`). While that is plain, it says that
    something was left out and names no window, and of a time in which nobody could tell the windows
    it says nothing.
    """

    def __init__(self, look, screens: Sequence[Box], directory: Path, clock=time.monotonic, *,
                 gone_seconds: float, idle: Callable[[], float | None] = lambda: None,
                 closer: bool = False):
        """`look()` gives the windows that are on the desktop, from front to back, as a list of
        `Window`. No two threads are in it at once. `screens` are the places of the recorded ones
        there, and `directory` is the one that is called `front`. `clock` is the one by which
        `allows` is told when a picture was taken. A window that is left out makes the whole
        picture plain, on whichever of the screens it can be seen.

        `gone_seconds` is how long a picture can still show a window after the first look that does
        not have it any more. A system draws a window for a while after it has taken it off its
        list, as while it fades out. How long differs from system to system, and the film stays
        plain for that time, so the module that has the look says it.

        `idle()` says for how many seconds nobody has touched a key or the mouse in this session,
        and None where the system does not tell it. It is asked with each look, for the log.

        With `closer` the look is given `concerns`. It is for a system on which it costs something
        to know of a window whether it can be seen."""
        self.look, self.screens, self.directory = look, screens, Path(directory)
        self.idle, self.closer = idle, closer
        self.clock, self.gone_seconds = clock, gone_seconds
        self.lock = threading.Lock()        # around a look and what it leaves in this object
        self.log = front_log.Log(self.directory)
        self.keep_titles = False            # until a list says so
        self.listed: dict | None = None     # None until a list could be read
        self.seen_at = float("-inf")        # until when a window of the list counts as there
        self.there = False                  # whether the last look had one, or could not tell
        self.words_at: dict[str, float] = {}    # until when one of an application, for its title
        self.worded: set[str] = set()       # the applications of which the last look had such a one
        self.plain = False                  # from then on until a picture may be written again
        self.unsure = False                 # whether that is because nobody could tell the windows
        self.held: dict[int, float] = {}    # the windows for which the pictures wait (`awaited`)
        self.open: set[int] = set()         # those of them that the last look had
        self.holding = False                # whether there were any when `allows` answered last
        self.names: list[str] = []          # the applications that the last look saw
        self.since: float | None = None     # when that began, None while nothing is left out
        self.failing: float | None = None   # since when the windows cannot be told
        self.error = ""                     # and why
        self.front: dict | None = None      # the application in front, and when it was last
        self.front_at = float("-inf")
        self.looked_at = clock()            # when the last look was made
        self.missed_at = float("-inf")      # when one came that was too late (`missed`)
        self.changed, self.ended = threading.Event(), threading.Event()
        # A feeder before this one can have been ended while it wrote the names of applications. The
        # recorder, which removes such files at its start, runs on for weeks.
        own_files.remove_unfinished(self.directory / "now.json", own_files.WRITE_SECONDS)
        self.read_list()
        self.take_over()
        self.threads = [threading.Thread(target=one, daemon=True)
                        for one in (self.watch, self.keep)]
        for thread in self.threads:
            thread.start()

    # What the feeder asks.

    def allows(self, taken: float) -> bool:
        """Whether a picture may be written that was not taken before the moment `taken`. Asked
        after the picture has arrived, also for one that is written again."""
        if self.listed != NOTHING:      # nobody pays for a look where nothing can be left out
            self.see()
        # The other thread can look at any moment, and learn that the window for which the pictures
        # wait is a private one, or that nobody will learn it any more. `see` notes either before it
        # lets the pictures go. Here it is the other way round, so one of the two always holds this
        # picture back.
        self.holding = bool(self.held)
        # A look that comes late has not seen what was there before it, so it allows no picture of
        # that time (`missed`).
        allowed = taken >= self.seen_at + self.gone_seconds and not self.missed(taken)
        if allowed:
            self.plain = False
        return allowed

    def gone(self) -> bool:
        """Whether no window of the list has been there for `gone_seconds`. If a picture is still
        not allowed then, it is time to start the program that grabs the screen anew."""
        return self.clock() >= self.seen_at + self.gone_seconds

    def missed(self, since: float) -> bool:
        """Whether a picture that was taken after the moment `since` can show a window of which
        nobody knows what it was, where anything is to be left out. Nothing else holds such a
        picture back.

        So it is where nobody looked for longer than `MISSED_SECONDS`. This process had no turn
        then. A window can have come and gone meanwhile, and stand in a picture that the grabbing
        program took, which had its turns. And so it is where a browser's new window has gone before
        it said whether it is a private one (`see`)."""
        with self.lock:
            self.see_to_the_time(self.clock())
            return self.listed != NOTHING and self.missed_at > since

    def see_to_the_time(self, now: float) -> None:
        """Note where the last look was made too long ago. Whoever comes first notes it, the feeder
        or the next look, and then the time without one is over."""
        if now - self.looked_at > MISSED_SECONDS:
            self.missed_at = self.looked_at = now

    def holds(self) -> bool:
        """Whether the picture of which `allows` was asked last has to wait, although it may be
        written."""
        return self.holding

    def wait(self) -> float:
        """How long the feeder may wait for a new picture: as long as ever, or a tenth of a second
        while something is left out or the pictures wait, so that the film comes back in time."""
        return shared.REPEAT_SECONDS if self.gone() and not self.held else LOOK_SECONDS

    def close(self) -> None:
        """End the threads of this judge."""
        self.ended.set()
        self.changed.set()
        for thread in self.threads:
            thread.join(5)
        self.write_log()

    # The looks.

    def watch(self) -> None:
        """The thread that looks ten times a second."""
        while True:
            self.see()
            if self.ended.wait(LOOK_SECONDS):
                return

    def see(self) -> None:
        """Look at the windows once."""
        with self.lock:
            names, front, error, windows = [], None, "", None
            listed, out, after = self.listed or NOTHING, [], []
            try:
                windows = self.look(self.concerns) if self.closer else self.look()
                out = left_out(windows, self.screens, listed)
                after = self.after_the_words(windows, out, listed)
                names = list(dict.fromkeys([*(called(one, listed) for one in out),
                                            *map(by_title, after)]))
                front = next(({"app": one.app, "name": one.name} for one in windows if one.front),
                             None)
            except Exception as failed:         # whatever it is, the windows cannot be told
                windows = None
                error = getattr(failed, "strerror", None) or str(failed) or type(failed).__name__
            if self.listed is None:
                error = f"the list {self.directory / 'list.json'} cannot be read"
            elif self.listed == NOTHING:
                error = ""
            now, before = self.clock(), (self.names, self.front, self.error)
            self.see_to_the_time(now)
            self.looked_at = now
            there = bool(out or error)
            if there or self.there:     # also the first look without it: it can have gone just now
                self.seen_at = now
            if after:
                last = max(self.words_at[one.app.lower()] for one in after)
                self.seen_at = max(self.seen_at, last + TITLE_SECONDS - self.gone_seconds)
            self.there = there
            if names or error:
                self.plain, self.unsure = True, not names
            self.since = None if not names else now if self.since is None else self.since
            self.failing = None if not error else now if self.failing is None else self.failing
            held = self.awaited(windows or [], listed, now)
            waits = {number: at for number, at in held.items() if now < at + self.gone_seconds}
            if waits != held:
                self.missed_at = now
            self.names, self.error, self.held = names, error, waits  # `held` last, for `allows`
            if front:
                self.front, self.front_at = front, now
            elif now - self.front_at > front_log.FRONT_SECONDS:
                self.front = None
            if self.note(windows, now) or (self.names, self.front, self.error) != before:
                self.changed.set()

    def concerns(self, window: Window) -> bool:
        """Whether a picture goes by it that this window can be seen: the list names it, its browser
        has yet to say whether it is a private one, or its application had a window left out for its
        title a moment ago."""
        listed = self.listed or NOTHING
        return (_is_listed(window, listed) or has_yet_to_say(window, listed)
                or window.app.lower() in self.words_at)

    def awaited(self, windows: list[Window], listed: dict, now: float) -> dict[int, float]:
        """The windows that a picture can show and of which nobody knows whether they are private
        ones: the number of each, and until when it counts as there, which is the first look that
        does not have it so. `windows` are those of the look that was made at the moment `now`.

        One that says that it is an ordinary one is none of them from that look on. One that has
        gone without a word still is, and so is one that is covered by now, unless it says just
        that. Those from before something was left out are forgotten, because no picture of that
        time is written anyway."""
        held = {number: at for number, at in self.held.items() if at > self.seen_at}
        if held:        # as a rule there is none, and then nothing is asked of the windows
            ordinary = {one.number for one in windows} - {
                one.number for one in windows
                if has_yet_to_say(one, listed) or _is_listed(one, listed)}
            held = {number: now if number in self.open else at for number, at in held.items()
                    if number not in ordinary}
        self.open = {one.number for place, one in enumerate(windows) if has_yet_to_say(one, listed)
                     and _shows(one, windows[:place], self.screens)}
        return held | dict.fromkeys(self.open, now)

    def after_the_words(self, windows: list[Window], out: list[Window],
                        listed: dict) -> list[Window]:
        """Those of `windows` that are left out although no words of the list are in their title any
        more, beside those in `out`. It is every one in sight of an application that had one left
        out for its title in the last `TITLE_SECONDS`, and not that window alone. These too count
        from the first look without the words."""
        before, self.worded = self.worded, {one.app.lower() for one in out
                                            if caught_by(one, listed)}
        if not listed["titles"]:
            return []
        now = self.clock()
        self.words_at.update(dict.fromkeys(before | self.worded, now))
        self.words_at = {app: at for app, at in self.words_at.items() if now - at < TITLE_SECONDS}
        return [one for one in left_out(windows, self.screens, {**NOTHING, "apps": self.words_at})
                if one not in out] if self.words_at else []

    def note(self, windows: list[Window] | None, now: float) -> bool:
        """Hand the window in front to the log. `windows` are those of the look that was made at
        the moment `now`, None where it failed. Returns whether the log has something to write."""
        plain = self.plain or now < self.seen_at + self.gone_seconds
        if windows is None or plain and self.unsure:
            self.log.lost()
            return False
        ahead = next((one for one in windows if one.front), None)
        # A window with two names is there once for each, and one of the two alone says that it is
        # in front.
        same = [one for one in windows if ahead and (one.name, one.title, one.box)
                == (ahead.name, ahead.title, ahead.box)]
        # One of the list can be in front and in no picture, and then the film goes on.
        if plain or any(_is_listed(one, self.listed) for one in same):
            return self.log.look(time.time(), front_log.LEFT_OUT, self.untouched())
        # So can one of a browser that has yet to say what it is, as on a screen that is not
        # recorded. Its title can be that of a private window.
        if undecided(windows, self.screens, self.listed) \
                or any(has_yet_to_say(one, self.listed) for one in same):
            return False
        return self.log.look(time.time(), ahead and (
            ahead.app, ahead.name, ahead.title if self.keep_titles else None), self.untouched())

    def untouched(self) -> float | None:
        """For how many seconds nobody has touched the computer. A system that fails to say it
        costs the log that time and nothing else."""
        try:
            return self.idle()
        except Exception:
            return None

    # The files.

    def keep(self) -> None:
        """The thread that takes up a change of the list, brings the log up to date once a second
        and with each new line, and writes `now.json` whenever something in it has changed and
        otherwise every `SAY_SECONDS`."""
        written, last = None, float("-inf")
        while not self.ended.is_set():
            self.changed.clear()
            self.read_list()
            told = self.told()
            lasting = {key: told[key] for key in ("front", "left_out", "error")}
            if lasting != written or self.clock() - last >= SAY_SECONDS:
                try:
                    shared.save(self.directory / "now.json", told)
                    written, last = lasting, self.clock()
                except OSError:
                    pass        # tried again in a second, with what is so by then
            self.write_log()
            self.changed.wait(LIST_SECONDS)

    def write_log(self) -> None:
        """Bring the files of the log up to date, as far as the disk takes them."""
        try:
            self.log.write()
        except OSError:
            pass                # what is not written yet is written the next time

    def read_list(self) -> None:
        """Take the list as `list.json` has it now. While that cannot be read, the last one that
        could counts on: a damaged list is not an empty one."""
        try:
            said = files.read_json(self.directory / "list.json")
            apps, titles = ([words.lower() for words in said[key]] for key in ("apps", "titles"))
            private = said["private"] if "private" in said else _own_browsers()
            private = {app: {"ends": tuple(filter(None, one["ends"])), "first": tuple(one["first"])}
                       for app, one in private.items()}
        except (OSError, LookupError, TypeError, AttributeError):
            return
        self.listed = {"apps": frozenset(apps), "titles": tuple(filter(None, titles)),
                       "private": private}
        self.keep_titles = said.get("keep_titles") is True

    def told(self) -> dict:
        """What `now.json` says at this moment. Its times are those of the wall clock."""
        with self.lock:
            now, wall = self.clock(), time.time()

            def at(moment):
                return None if moment is None or moment == float("-inf") else wall - (now - moment)
            lasts = self.failing is not None and now - self.failing >= SAY_SECONDS
            return {"at": wall, "front": self.front, "left_out": self.names,
                    "since": at(self.failing if lasts else self.since), "seen": at(self.seen_at),
                    "how": "plain", "error": self.error if lasts else ""}

    def take_over(self) -> None:
        """Take up from the feeder before this one when a window of the list was last seen, and
        since when there is one.

        That feeder may have ended while one was there. Then nobody has seen it go, and it counts as
        seen for as long as the file counts. What the file says of it stands until the first look
        of this feeder, which goes on from there. On X11 and on Windows a feeder serves one file,
        and the person is told for how long no picture was recorded (`watch.Watch`)."""
        left, now, wall = shared.read(self.directory / "now.json"), self.clock(), time.time()
        try:
            last = left["seen"]
            if left["left_out"] or left["error"]:
                last = left["at"] + OLD_SECONDS
                self.there = wall < last
            # A clock that was set back since makes it a moment that is still to come.
            self.seen_at = now - max(0.0, wall - last)
            if left["left_out"] and not left["error"] and wall - left["at"] < OLD_SECONDS:
                self.since, self.names = now - max(0.0, wall - left["since"]), left["left_out"]
        except (LookupError, TypeError):
            pass        # no feeder has written the file, or none has seen such a window


PROMISE = {
    "picture": "An application on this list is in no picture and in no word that JobOS takes from "
               "your screen, from the moment its window comes up until it has gone.",
    "sound": "The sound goes on, so that a call does not end because you look up a password; a "
             "call in an application on the list is recorded with the rest of the sound, so pause "
             "JobOS for it.",
    "sound_mac": "The sound of the application itself is left out too, and all other sound goes "
                 "on, so that a call does not end because you look up a password; the microphone "
                 "goes on as well, with your own voice and with what comes out of the "
                 "loudspeakers, so pause JobOS while you talk in such an application.",
    "sound_silent": "The sound goes on, so that a call does not end because you look up a "
                    "password, and is silent only while the application itself plays or listens.",
    "window": "JobOS goes by the application's own window: what another program shows of it, such "
              "as its name in the Dock or the task bar, a notification, a page in the browser or a "
              "text that you copied, is recorded, and what was recorded before stays.",
}
"""What is promised of an application that is left out, and what is not: the first sentence, the one
about the sound that is so on this system, and the last. A person reads the same words wherever they
meet the list."""

NO_WINDOWS = ("This desktop tells no program which windows are open, so JobOS leaves nothing out "
              "here: your password manager is recorded like everything else. Pause the recording "
              "before you open it: `jobos client pause --for 5m`.")
"""What is said on a desktop on which nothing can be left out."""

NOT_YET = ("This JobOS leaves nothing out on this system yet: your password manager is recorded "
           "like everything else. Pause the recording before you open it: `jobos client pause "
           "--for 5m`.")
"""What is said where JobOS could leave something out and does not do so yet."""

OLDER = ("The helper application is older than this JobOS and leaves nothing out of the picture. "
         "`jobos client helper build` builds it anew.")
"""What is said on a Mac where the application that has the pictures does not know the list."""

OLDER_PRIVATE = ("The helper application is older than this JobOS and records the private windows "
                 "of browsers. `jobos client helper build` builds it anew.")
"""What is said besides where it knows the list, and not by what a private window is known."""

PROMISED = ("cut", "apps", "plain")
"""The answers of a capture module by which something is left out. "apps" is "cut" without the
private windows of browsers."""


def sentences(how: str, tells: bool) -> list[str]:
    """What a person is told of leaving applications out: the three sentences of `PROMISE`, or the
    one that says that nothing is left out.

    `how` is the answer of the capture module (`shared.Capture.leaves_out`), and it alone decides
    whether anything is promised. `tells` is whether the desktop tells which windows are open, and
    is looked at only where nothing is left out."""
    if how == "older":
        return [OLDER]
    if how in PROMISED:
        # Where the picture is cut, the system leaves out the application, with its sound.
        return [PROMISE["picture"], PROMISE["sound" if how == "plain" else "sound_mac"],
                PROMISE["window"], *([OLDER_PRIVATE] if how == "apps" else [])]
    return [NOT_YET if tells else NO_WINDOWS]


def named(names: list[str]) -> str:
    """Names as a sentence has them: A, B and C."""
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def cannot_tell(reason: str) -> str:
    """What a person is told while nobody can tell which windows are open. A plain picture stands in
    the place of every one then, because a password manager can be among those windows."""
    return (f"JobOS cannot tell which windows are open ({reason}), so no picture is recorded. The "
            "sound goes on. `jobos client leave-out` says what is left out.")
